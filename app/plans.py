"""Test plans (v2): each site keeps several named plans; a plan is a list of goals plus the steps around them.

A plan:
  {id, name, note, tool: "elbencho" | "fio", steps: {env_check: bool, vperfcheck: bool},
   goals: [{id, name, protocol: nfs3|nfs4|s3, area: read_tp|write_tp|read_iops|write_iops, target, minutes}],
   settings: {clients: [names], round_seconds, cooldown: {...}, nfs3: {path, read_ahead_kb, nconnect, spread},
              nfs4: {...}, s3: {bucket}},
   created, updated, runs: [plan run, newest last]}

Running a plan (PlanRunner): 1. environment check (the workbench's check), 2. vperfcheck (VAST's health check),
3. the goals: elbencho goals go to the Auto Performance Workbench with per-protocol goals (target and time per goal);
fio goals run as fixed timed fio runs on the plan's own mount (mounted and restored like the workbench does), in
VAST's order, with the plan's cool-downs; the read data is laid down in full first (see fio.py). An elbencho goal's
result is the steady figure (the median of the kept settings' rounds) next to the best single round; a fio goal's
is its timed run. Stop stops the running SSH run by its run id and the clean-up still runs. A deleted plan's runs
are kept under deleted_plans in plans.yaml.
"""
from __future__ import annotations

import asyncio
import copy
import re
import secrets
import shlex
import statistics
import threading
import time
from pathlib import Path
from typing import Any, Callable

import yaml

from . import fio as fiom
from . import testfiles as tf
from . import workbench as wbm

AREAS = wbm.AREAS
PROTOS = wbm.PROTOS
TOOLS = ("elbencho", "fio", "vperfcheck")
FIXED_TOOLS = ("fio", "vperfcheck")   # no tuning and no rounds: one figure per goal
MAX_RUNS_KEPT = 20
MAX_DELETED_KEPT = 50          # deleted plans whose runs stay for Results
NAME_RE = re.compile(r"^[^\x00-\x1f<>]{1,80}$")
RUNNING_MSG = "A test plan is running. Stop it on the Live run screen first."
# fio runs the goals in VAST's order: sequential write, sequential read, random read, random write (small random
# writes fragment the files that the big reads use)
FIO_ORDER = ("write_tp", "read_tp", "read_iops", "write_iops")
FIO_IGNORES = [f"settings.{k}" for k in fiom.IGNORED_SETTINGS]   # plan settings a fio plan does not use
# vperfcheck (2.1.25): VAST's own standard profiles, one per goal. S3 has no write IOPS profile.
VPC_PROFILE = {("file", "write_tp"): "file-write-bw", ("file", "read_tp"): "file-read-bw",
               ("file", "write_iops"): "file-write-iops", ("file", "read_iops"): "file-read-iops",
               ("s3", "write_tp"): "s3-write-bw", ("s3", "read_tp"): "s3-read-bw", ("s3", "read_iops"): "s3-read-iops"}
VPC_IGNORES = ["settings.round_seconds", "settings.elbencho", "settings.nfs3.spread_ab", "settings.s3.bucket"]
VPC_SETUP_STEPS = (("vpc_folder", "Make the folder {mp}"), ("vpc_check", "Check it"),
                   ("vpc_mount", "Mount the test area's view"), ("vpc_install", "Install vperfcheck"),
                   ("vpc_trust", "SSH sign-in between the machines"))
FIO_ROUNDS = 3                 # fio: each goal's time is split into this many timed runs; the figure is their median
START_LEAD_S = 8               # fio: every client waits for the same start second, this far ahead


class Stopped(Exception):
    """Stop was pressed: the flow ends, clean-up still runs."""


_TRUE = {"true", "yes", "on", "1"}
_FALSE = {"false", "no", "off", "0", ""}


def vpc_profile(proto: str, area: str) -> str | None:
    """The vperfcheck profile that measures this goal, or None when vperfcheck has none."""
    return VPC_PROFILE.get(("s3" if proto == "s3" else "file", area))


def strict_bool(v: Any, what: str) -> bool:
    """True/False, 1/0 or the words true/false, yes/no, on/off. 'false' is False (bool('false') would be True)."""
    if isinstance(v, bool):
        return v
    if v is None:
        return False
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    if isinstance(v, str) and v.strip().lower() in _TRUE | _FALSE:
        return v.strip().lower() in _TRUE
    raise ValueError(f"{what}: true or false")

STARTERS = [
    {"key": "throughput", "name": "Throughput baseline", "note": "Big-file read and write speed over NFSv3",
     "goals": [{"protocol": "nfs3", "area": "write_tp", "minutes": 10}, {"protocol": "nfs3", "area": "read_tp", "minutes": 10}]},
    {"key": "iops", "name": "Small random I/O (IOPS)", "note": "4 KiB random reads and writes over NFSv3",
     "goals": [{"protocol": "nfs3", "area": "write_iops", "minutes": 8}, {"protocol": "nfs3", "area": "read_iops", "minutes": 8}]},
    {"key": "full", "name": "Full acceptance test", "note": "Throughput and IOPS over NFSv3, then S3 throughput",
     "goals": [{"protocol": "nfs3", "area": "write_tp", "minutes": 10}, {"protocol": "nfs3", "area": "read_tp", "minutes": 10},
               {"protocol": "nfs3", "area": "write_iops", "minutes": 8}, {"protocol": "nfs3", "area": "read_iops", "minutes": 8},
               {"protocol": "s3", "area": "write_tp", "minutes": 10}, {"protocol": "s3", "area": "read_tp", "minutes": 10}]},
    {"key": "protocols", "name": "NFSv3 against NFSv4", "note": "The same read and write goals over both NFS versions",
     "goals": [{"protocol": "nfs3", "area": "write_tp", "minutes": 8}, {"protocol": "nfs3", "area": "read_tp", "minutes": 8},
               {"protocol": "nfs4", "area": "write_tp", "minutes": 8}, {"protocol": "nfs4", "area": "read_tp", "minutes": 8}]},
]


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def goal_name(g: dict) -> str:
    label = AREAS.get(g.get("area"), (str(g.get("area")),))[0].lower().replace("iops", "IOPS")
    return f"{PROTOS.get(g.get('protocol'), g.get('protocol'))} {label}"


def unit(area: str) -> str:
    return AREAS[area][1]


def _num(v: Any, what: str, lo: float, hi: float, whole: bool = False) -> float | int:
    return wbm._num(v, what, lo, hi, whole)


def validate(raw: dict, expected: dict | None = None) -> dict:
    """A plan from the page -> a clean plan. Raises ValueError with every problem, one per line.
    expected: {read_gbps, write_gbps} from the report settings, used when a throughput goal has no target."""
    errs: list[str] = []
    p: dict[str, Any] = {}
    name = str(raw.get("name") or "").strip()
    if not name or not NAME_RE.match(name):
        errs.append("Plan name: 1 to 80 characters")
    p["name"] = name
    p["note"] = str(raw.get("note") or "").strip()[:300]
    tool = str(raw.get("tool") or "elbencho")
    if tool not in TOOLS:
        errs.append("Tool: elbencho, fio or vperfcheck")
    p["tool"] = tool
    st = raw.get("steps") or {}
    if not isinstance(st, dict):
        errs.append("Steps: a list of on/off switches")
        st = {}
    p["steps"] = {}
    for k, label, dflt in (("env_check", "Environment check step", True), ("vperfcheck", "vperfcheck step", False)):
        try:
            p["steps"][k] = strict_bool(st.get(k, dflt), label)
        except ValueError as e:
            errs.append(str(e))
            p["steps"][k] = dflt
    if tool == "vperfcheck":
        p["steps"]["vperfcheck"] = False     # the goals are vperfcheck runs: no separate health check step
    if not isinstance(raw.get("goals") or [], list):
        errs.append("Goals: a list of goals")
        raw = {**raw, "goals": []}
    goals = []
    seen = set()
    for i, g in enumerate(raw.get("goals") or [], 1):
        if not isinstance(g, dict):
            continue
        proto, area = str(g.get("protocol") or ""), str(g.get("area") or "")
        where = f"Goal {i}"
        if proto not in PROTOS:
            errs.append(f"{where}: protocol nfs3, nfs4 or s3")
            continue
        if area not in AREAS:
            errs.append(f"{where}: test area read_tp, write_tp, read_iops or write_iops")
            continue
        if (proto, area) in seen:
            errs.append(f"{where}: {goal_name(g)} is in the plan twice")
            continue
        seen.add((proto, area))
        if tool == "fio" and proto == "s3":
            errs.append(f"{where}: fio does not test S3 - use elbencho for S3 goals")
        if tool == "vperfcheck" and not vpc_profile(proto, area):
            errs.append(f"{where}: vperfcheck has no profile for {goal_name(g)} - use elbencho for that goal")
        label, u = AREAS[area]
        tgt = g.get("target")
        if tgt in (None, "") and expected and area in ("read_tp", "write_tp"):
            tgt = expected.get("read_gbps" if area == "read_tp" else "write_gbps")
        try:
            tgt = _num(tgt, f"{where} target ({u})", 0.001, 1e9, u == "IOPS") if tgt not in (None, "") else None
        except ValueError as e:
            errs.append(str(e))
            tgt = None
        if tgt is None:
            errs.append(f"{where}: set a target in {u} for {goal_name(g)}")
        try:
            mins = _num(g.get("minutes", 10), f"{where} time (minutes)", 1, 1440, True)
        except ValueError as e:
            errs.append(str(e))
            mins = 10
        goals.append({"id": str(g.get("id") or secrets.token_hex(4)), "protocol": proto, "area": area,
                      "name": str(g.get("name") or goal_name(g))[:80], "target": tgt, "minutes": mins})
    if not goals:
        errs.append("Add at least one goal")
    p["goals"] = goals
    s = raw.get("settings") or {}
    if not isinstance(s, dict):
        errs.append("Plan settings: not readable - open the plan again and save it")
        s = {}
    p["settings"] = settings_clean(s, errs)
    if errs:
        raise ValueError("\n".join(errs))
    return p


def _dict(v: Any, what: str, errs: list[str]) -> dict:
    if v in (None, ""):
        return {}
    if not isinstance(v, dict):
        errs.append(f"{what}: not readable - set it again")
        return {}
    return v


def settings_clean(s: dict, errs: list[str]) -> dict:
    """The plan settings, checked the way the run will use them (so a bad value is refused when the plan is saved,
    not when it runs). Adds one line per problem to errs."""
    cl = s.get("clients") or []
    if not isinstance(cl, list):
        errs.append("Client machines: a list of client names")
        cl = []
    clients = [str(c).strip() for c in dict.fromkeys(str(c) for c in cl) if str(c).strip()]
    out_s: dict[str, Any] = {"clients": clients}
    try:
        out_s["round_seconds"] = _num(s.get("round_seconds", 60), "Round length (s)", 15, 3600, True)
    except ValueError as e:
        errs.append(str(e))
        out_s["round_seconds"] = 60
    cd = dict(wbm.DEFAULTS["cooldown"])
    names = {"round": "Cool-down between rounds (s)", "rw": "Cool-down between writing and reading (s)",
             "proto": "Cool-down between protocols (s)",
             "settle_max": "Longest wait for the cluster to settle before reads (s)"}
    for k, v in _dict(s.get("cooldown"), "Cool-downs", errs).items():
        if k not in cd:
            continue
        try:
            cd[k] = _num(v, names.get(k, f"Cool-down {k} (s)"), 0, 3600, True)
        except ValueError as e:
            errs.append(str(e))
    out_s["cooldown"] = cd
    paths: dict[str, str] = {}
    for proto in ("nfs3", "nfs4"):
        name = PROTOS[proto]
        d = dict(wbm.DEFAULTS["protocols"][proto])
        d.update({k: v for k, v in _dict(s.get(proto), f"{name} settings", errs).items()
                  if k in ("path", "read_ahead_kb", "nconnect", "spread", "spread_ab", "spread_rw")})
        path = str(d.get("path") or "").strip().rstrip("/") or wbm.DEFAULTS["protocols"][proto]["path"]
        if not wbm.MP_RE.match(path) or ".." in path.split("/"):
            errs.append(f"{name} mount point: an absolute path with at least two levels, letters, digits, . _ and - "
                        f"only, such as /mnt/vast-bench-{proto}")
        elif path.startswith(wbm.SYSTEM_DIRS) and not path.startswith("/var/tmp/"):
            errs.append(f"{name} mount point: {path} is inside a system folder - use a path under /mnt")
        elif path in paths.values():
            errs.append(f"{name} mount point: NFSv3 and NFSv4 need different paths")
        paths[proto] = path
        ra = d.get("read_ahead_kb")
        try:
            ra = _num(ra, f"{name} read-ahead (KB)", 1, 1048576, True)
        except ValueError as e:
            errs.append(str(e))
        nc = d.get("nconnect")
        if nc in (None, ""):
            nc = None
        else:
            try:
                if isinstance(nc, bool):
                    raise ValueError(f"{name} nconnect: '{nc}' is not a number")
                nc = _num(nc, f"{name} nconnect", 1, 64, True)
            except ValueError as e:
                errs.append(str(e))
        try:
            spread = strict_bool(d.get("spread"), f"{name} spread over every VIP")
        except ValueError as e:
            errs.append(str(e))
            spread = False
        out_s[proto] = {"path": path, "read_ahead_kb": ra, "nconnect": nc, "spread": spread}
        if proto == "nfs3":
            try:
                out_s[proto]["spread_ab"] = strict_bool(d.get("spread_ab"), "Compare with and without "
                                                        "spread_reads,spread_writes")
            except ValueError as e:
                errs.append(str(e))
                out_s[proto]["spread_ab"] = False
            rw = d.get("spread_rw")
            try:
                out_s[proto]["spread_rw"] = None if rw in (None, "") else strict_bool(rw, "spread_reads,spread_writes")
            except ValueError as e:
                errs.append(str(e))
                out_s[proto]["spread_rw"] = None
    out_s["s3"] = {"bucket": str(_dict(s.get("s3"), "S3 settings", errs).get("bucket") or "")}
    out_s["elbencho"] = wbm.elb_clean(_dict(s.get("elbencho"), "elbencho settings", errs), errs)
    out_s["vperfcheck"] = vpc_options_clean(_dict(s.get("vperfcheck"), "vperfcheck options", errs), errs)
    return out_s


VPC_OPT_RE = {"prep_size": (re.compile(r"^\d+[kKmMgGtT]?$"), "Set size: a number with k, m, g or t, such as 100g"),
              "threads": (re.compile(r"^\d{1,4}$"), "Threads per machine: a whole number"),
              "block": (re.compile(r"^\d+[kKmMgG]?$"), "Block size: a number with k, m or g, such as 1m"),
              "iodepth": (re.compile(r"^\d{1,4}$"), "I/O depth: a whole number"),
              "extra": (re.compile(r"^[A-Za-z0-9 =,._:/+-]{0,200}$"),
                        "Extra elbencho options: letters, digits, spaces and - = , . _ : / + only")}


def vpc_options_clean(d: dict, errs: list[str]) -> dict:
    """2.1.26: the old VAST health check page's options, kept with a vperfcheck plan (empty = vperfcheck's default)."""
    prep = str(d.get("prep") or "auto")
    if prep not in ("auto", "keep", "size"):
        errs.append("Test files: auto, keep or size")
        prep = "auto"
    out: dict[str, Any] = {"prep": prep}
    for k, (rx, msg) in VPC_OPT_RE.items():
        v = str(d.get(k) or "").strip()
        if v and not rx.match(v):
            errs.append(msg)
            v = ""
        out[k] = v
    if prep == "size" and not out["prep_size"]:
        errs.append("Test files: give the set size, such as 100g")
    return out


VPC_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def vpc_mount_point(tenant: str) -> str:
    """2.1.26 (Alex): vperfcheck mounts the test area's view at /mnt/<tenant name>_vperf by itself. Characters a path
    can't hold become a dash."""
    name = VPC_SAFE_RE.sub("-", str(tenant or "").strip()).strip("-.") or "vast"
    return f"/mnt/{name}_vperf"


def check_advice_input(plan: Any) -> dict:
    """POST /api/v2/advice: the plan's shape, so a wrong body gives a clear 422 and never a 500."""
    if plan in (None, ""):
        return {}
    if not isinstance(plan, dict):
        raise ValueError("plan: an object with tool, goals and settings")
    errs: list[str] = []
    if not isinstance(plan.get("goals") or [], list) or not all(isinstance(g, dict) for g in plan.get("goals") or []):
        errs.append("plan.goals: a list of goals")
    s = plan.get("settings") or {}
    if not isinstance(s, dict):
        errs.append("plan.settings: an object")
    else:
        for k in ("nfs3", "nfs4", "s3", "cooldown", "elbencho"):
            if s.get(k) not in (None, "") and not isinstance(s.get(k), dict):
                errs.append(f"plan.settings.{k}: an object")
        if not isinstance(s.get("clients") or [], list):
            errs.append("plan.settings.clients: a list of client names")
        if s.get("round_seconds") not in (None, ""):
            try:
                _num(s.get("round_seconds"), "plan.settings.round_seconds", 1, 86400)
            except ValueError as e:
                errs.append(str(e))
        for p in ("nfs3", "nfs4"):
            ra = (s.get(p) or {}).get("read_ahead_kb") if isinstance(s.get(p), dict) else None
            if ra not in (None, ""):
                try:
                    _num(ra, f"plan.settings.{p}.read_ahead_kb", 0, 1048576, True)
                except ValueError as e:
                    errs.append(str(e))
    if plan.get("tool") not in (None, "") and plan.get("tool") not in TOOLS:
        errs.append("plan.tool: elbencho, fio or vperfcheck")
    if errs:
        raise ValueError("\n".join(errs))
    return plan


def workbench_settings(plan: dict) -> dict:
    """The Auto Performance Workbench settings that run this plan's elbencho goals."""
    s = plan["settings"]
    raw: dict[str, Any] = {"clients": s.get("clients") or [], "round_seconds": s.get("round_seconds", 60),
                           "cooldown": s.get("cooldown") or {}, "protocols": {},
                           "targets": {a: {"on": False, "value": None} for a in AREAS}}
    for proto in PROTOS:
        gs = [g for g in plan["goals"] if g["protocol"] == proto]
        c: dict[str, Any] = {"enabled": bool(gs)}
        if proto != "s3":
            c.update({k: v for k, v in (s.get(proto) or {}).items()
                      if k in ("path", "read_ahead_kb", "nconnect", "spread", "spread_ab", "spread_rw")})
        else:
            c["bucket"] = (s.get("s3") or {}).get("bucket", "")
        c["goals"] = {g["area"]: {"target": g["target"], "minutes": g["minutes"]} for g in gs}
        raw["protocols"][proto] = c
    raw["elbencho"] = dict(s.get("elbencho") or {"mode": "auto"})
    return raw


OUTLIER_PCT = 20.0      # 2.1.17: a round this far (%) from the median of the other rounds at the same settings
CONSISTENT_PCT = 10.0   # the rounds counted for a steady figure agree within this (% of the highest)


def steady(rounds: list[dict], proto: str, area: str, best_cfg: dict | None) -> dict:
    """The steady figure: the median of the finished rounds that used the tuner's kept settings (best_cfg) and only
    those, so a dropped setting is never the reported figure. The tuner runs the kept settings at least 3 times;
    with fewer than 3 such rounds the figure is "not confirmed": spread_pct is None (not 0.0) and repeat is False.
    Without kept settings there is no steady figure."""
    none = {"value": None, "n": 0, "spread_pct": None, "repeat": False, "outliers": [], "consistent": False}
    if not best_cfg:
        return none
    rows = [r for r in rounds if r.get("proto") == proto and r.get("area") == area and r.get("value") is not None
            and r.get("status", "done") == "done" and r.get("cfg") == best_cfg]
    if not rows:
        return none
    # 2.1.17: with 4 or more rounds, a round more than OUTLIER_PCT % from the median of the others is left out, as
    # long as at least 3 rounds stay and no more than a third are left out
    out = []
    if len(rows) >= 4:
        for r in rows:
            m = statistics.median([x["value"] for x in rows if x is not r])
            if m and abs(r["value"] - m) / m * 100 > OUTLIER_PCT:
                out.append({"n": r.get("n"), "value": r["value"], "off_pct": round(abs(r["value"] - m) / m * 100, 1)})
        if len(rows) - len(out) < 3 or len(out) > len(rows) // 3:
            out = []
    gone = {o["n"] for o in out}
    vals = [r["value"] for r in rows if r.get("n") not in gone or r.get("n") is None]
    n = len(vals)
    spread = round((max(vals) - min(vals)) / max(vals) * 100, 1) if n >= 3 and max(vals) else None
    return {"value": round(statistics.median(vals), 3 if unit(area) != "IOPS" else 0), "n": n,
            "spread_pct": spread, "repeat": n >= 3, "outliers": out,
            "consistent": spread is not None and spread <= CONSISTENT_PCT}


def steady_lat(rounds: list[dict], proto: str, area: str, best_cfg: dict | None) -> dict | None:
    """The goal's latency, from the same rounds as its steady figure: the median of each latency figure
    (microseconds) over the finished rounds with the kept settings."""
    if not best_cfg:
        return None
    lats = [r["lat"] for r in rounds if r.get("proto") == proto and r.get("area") == area and r.get("lat")
            and r.get("status", "done") == "done" and r.get("cfg") == best_cfg]
    if not lats:
        return None
    return {k: round(statistics.median([x[k] for x in lats if k in x]), 1) for k in {k for x in lats for k in x}}


def fio_steady(vals: list[float], area: str) -> dict:
    """A fio goal's figure: the median of its timed runs; the spread (lowest to highest, as % of the highest) only
    with 3 or more runs, like the elbencho steady figure."""
    vals = [float(v) for v in vals if v is not None]
    if not vals:
        return {"value": None, "best": None, "n": 0, "spread_pct": None}
    n = len(vals)
    spread = round((max(vals) - min(vals)) / max(vals) * 100, 1) if n >= 3 and max(vals) else None
    return {"value": round(statistics.median(vals), 3 if unit(area) != "IOPS" else 0),
            "best": round(max(vals), 3 if unit(area) != "IOPS" else 0), "n": n, "spread_pct": spread}


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    """One lock per plans.yaml: the endpoints (thread pool) and the plan runner (event loop) both rewrite it."""
    key = str(path.resolve()) if path.parent.exists() else str(path)
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def _iso(ts: float) -> str:
    return _colon(time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts)))


def _colon(s: Any) -> Any:
    """2026-12-17T10:00:00+0800 -> ...+08:00 (Python 3.10's fromisoformat reads only the second form)."""
    if isinstance(s, str) and re.search(r"[+-]\d{4}$", s):
        return s[:-2] + ":" + s[-2:]
    return s


def check_hint(c: dict) -> str:
    """A next step for an environment check failure that doesn't say what to do."""
    item, detail = str(c.get("item") or ""), str(c.get("detail") or "")
    if item == "View" and "404" in detail:
        return (" (the test area is missing on the cluster, for example after a cluster reset: run the setup steps "
                "again on Cluster connection)")
    return ""


class PlanStore:
    """plans.yaml in the site folder: {plans: [...], deleted_plans: [{id, name, tool, deleted, runs}]}.
    A deleted plan's runs stay under deleted_plans so Results can still show them."""

    def __init__(self, site: Path):
        self.path = site / "plans.yaml"
        self.lock = _lock_for(self.path)

    def _read(self) -> dict:
        try:
            # 2.1.26: the C loader where PyYAML has it (about 10 times faster on a site with many runs; same result)
            data = yaml.load(self.path.read_text(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)) or {}
        except FileNotFoundError:
            return {}
        return data if isinstance(data, dict) else {}

    def load(self) -> list[dict]:
        with self.lock:
            plans = self._read().get("plans")
        return [p for p in plans or [] if isinstance(p, dict) and p.get("id")]

    def load_deleted(self) -> list[dict]:
        """Deleted plans that had runs: {id, name, tool, deleted, runs}, newest deletion last."""
        with self.lock:
            dels = self._read().get("deleted_plans")
        return [p for p in dels or [] if isinstance(p, dict) and p.get("id")]

    def _write(self, plans: list[dict], deleted: list[dict] | None = None) -> None:
        with self.lock:
            if deleted is None:
                deleted = self.load_deleted()
            body: dict[str, Any] = {"plans": plans}
            if deleted:
                body["deleted_plans"] = deleted[-MAX_DELETED_KEPT:]
            tmp = self.path.with_suffix(".yaml.tmp")
            tmp.write_text("# VAST Test Bench test plans for this site (version 2). Edit in the app.\n"
                           + yaml.safe_dump(body, sort_keys=False, allow_unicode=True))
            tmp.replace(self.path)

    def save(self, plans: list[dict]) -> None:
        self._write(plans)

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.load() if p["id"] == pid), None)

    def upsert(self, plan: dict) -> dict:
        with self.lock:
            plans = self.load()
            old = next((p for p in plans if p["id"] == plan.get("id")), None)
            if old:
                plan = {**old, **plan, "id": old["id"], "created": old.get("created"), "updated": now_iso(),
                        "runs": old.get("runs") or []}
                plans = [plan if p["id"] == old["id"] else p for p in plans]
            else:
                plan = {**plan, "id": secrets.token_hex(5), "created": now_iso(), "updated": now_iso(), "runs": []}
                plans.append(plan)
            self._write(plans)
        return plan

    def delete(self, pid: str) -> bool:
        """Remove the plan; its runs move to deleted_plans (Results keeps showing them)."""
        with self.lock:
            plans = self.load()
            gone = next((p for p in plans if p["id"] == pid), None)
            if gone is None:
                return False
            keep = [p for p in plans if p["id"] != pid]
            deleted = self.load_deleted()
            if gone.get("runs"):
                deleted = [d for d in deleted if d["id"] != pid] + [
                    {"id": pid, "name": gone.get("name"), "tool": gone.get("tool"), "deleted": now_iso(),
                     "runs": gone.get("runs") or []}]
            self._write(keep, deleted)
        return True

    def put_run(self, pid: str, run: dict) -> None:
        with self.lock:
            plans = self.load()
            deleted = self.load_deleted()
            hit = False
            for p in plans:
                if p["id"] == pid:
                    runs = [r for r in p.get("runs") or [] if r.get("run_id") != run["run_id"]] + [run]
                    p["runs"] = runs[-MAX_RUNS_KEPT:]
                    hit = True
                    sab = run.get("spread_ab") or {}
                    if sab.get("winner") in ("with", "without"):   # the next run mounts the faster way
                        st = p.setdefault("settings", {})
                        st["nfs3"] = {**(st.get("nfs3") or {}), "spread_rw": sab["winner"] == "with"}
            if not hit:   # the plan was deleted while it ran (refused by the app, but keep the result anyway)
                d = next((x for x in deleted if x["id"] == pid), None)
                if d is None:
                    d = {"id": pid, "name": run.get("plan_name"), "tool": run.get("tool"), "deleted": now_iso(), "runs": []}
                    deleted.append(d)
                d["runs"] = [r for r in d.get("runs") or [] if r.get("run_id") != run["run_id"]] + [run]
            self._write(plans, deleted)

    def all_runs(self) -> list[dict]:
        """Every kept plan run, of current and deleted plans (each with plan_id, plan_name, plan_deleted)."""
        out = []
        for p in self.load():
            out += [{**r, "plan_id": p["id"], "plan_name": r.get("plan_name") or p.get("name"), "plan_deleted": False}
                    for r in p.get("runs") or []]
        for p in self.load_deleted():
            out += [{**r, "plan_id": p["id"], "plan_name": r.get("plan_name") or p.get("name"), "plan_deleted": True}
                    for r in p.get("runs") or []]
        return out


class PlanRunner:
    """Runs one plan at a time for the open site. deps (from main.py):
    wb() -> Workbench; store() -> PlanStore; start_group(group, session_ids) -> run; runs() -> {run_id: run};
    vperfcheck(coordinator_sid, host_sids) -> awaitable run; sessions_for(names) -> (sessions, missing);
    stop_run(run_id, session_ids) -> awaitable (stops a running SSH run); stop_vperfcheck(coordinator_sid, host_sids)."""

    def __init__(self, deps: dict[str, Callable]):
        self.d = deps
        self.run: dict | None = None
        self.task: asyncio.Task | None = None
        self._stop = False
        self._cur: dict | None = None      # the SSH run (fio, vperfcheck) going on now: Stop stops it by its run id
        self._stop_stage: dict = {}
        self._log_all: list[dict] = []     # 2.1.26: the whole log of the run, saved with it when it ends

    @property
    def active(self) -> bool:
        return bool(self.task and not self.task.done())

    def view(self) -> dict | None:
        if self.run and self.run.get("status") == "running" and not self.active:
            # the flow ended without setting an end state (it should never happen): show it as failed, so the
            # screens don't show the plan as running for ever
            self.run["status"] = "failed"
            self.run["error"] = self.run.get("error") or "The run ended without a result. See Logs for what ran."
            self.run["finished"] = self.run.get("finished") or now_iso()
            self._end_marks()
        return copy.deepcopy(self.run) if self.run else None

    def start(self, plan: dict, only: list[str] | None = None) -> dict:
        if self.active:
            raise RuntimeError(RUNNING_MSG)
        wb = self.d["wb"]()
        if wb.active:
            raise RuntimeError("The Auto Performance Workbench is running a test - wait for it or stop it first")
        if getattr(wb, "ledger", None):
            raise RuntimeError("The last test left changes on the clients (mounts or test data) - "
                               "use Restore clients first, then run the plan again")
        if not plan["settings"].get("clients"):
            raise RuntimeError("Pick the client machines for this plan first (Plan settings)")
        goals = [g for g in plan["goals"] if not only or g["id"] in only]
        if not goals:
            raise RuntimeError("No goals to run: pick at least one goal")
        if "sessions_for" in self.d:
            sessions, _ = self.d["sessions_for"](plan["settings"]["clients"])
            busy = [x.client.get("name") for x in sessions if getattr(x, "busy", False)]
            if busy:
                raise RuntimeError(f"These clients are running another test (vperfcheck or a preset): {', '.join(busy)}. "
                                   "Wait for it to finish or stop it first")
        steps = []
        if plan["steps"].get("env_check"):
            steps.append({"key": "env_check", "name": "Environment check", "status": "pending", "detail": ""})
        vmp = self.d["vpc_mount_point"]() if "vpc_mount_point" in self.d else "/mnt/vast_vperf"
        uses_vpc = plan["tool"] == "vperfcheck" or plan["steps"].get("vperfcheck")
        if uses_vpc:
            steps += [{"key": k, "name": n.format(mp=vmp), "status": "pending", "detail": ""} for k, n in VPC_SETUP_STEPS]
        if plan["steps"].get("vperfcheck") and plan["tool"] != "vperfcheck":
            steps.append({"key": "vperfcheck", "name": "VAST health check (vperfcheck)", "status": "pending", "detail": ""})
            steps.append({"key": "vpc_cleanup", "name": f"Clean up: delete the test files, unmount {vmp}",
                          "status": "pending", "detail": ""})
        steps.append({"key": "goals", "name": f"Goals with {plan['tool']}", "status": "pending", "detail": ""})
        if plan["tool"] == "vperfcheck":
            steps.append({"key": "vpc_cleanup", "name": f"Clean up: delete the test files, unmount {vmp}",
                          "status": "pending", "detail": ""})
        self.run = {"run_id": time.strftime("%Y%m%d-%H%M%S") + "-plan", "plan_id": plan["id"], "plan_name": plan["name"],
                    **({"vpc_mount_point": vmp} if uses_vpc else {}),
                    "tool": plan["tool"], "status": "running", "started": now_iso(), "finished": None, "steps": steps,
                    "clients": list(plan["settings"].get("clients") or []),
                    "results": [{"goal_id": g["id"], "name": g["name"], "protocol": g["protocol"], "area": g["area"],
                                 "target": g["target"], "unit": unit(g["area"]), "minutes": g["minutes"], "status": "pending",
                                 "value": None, "best": None, "reached": None} for g in goals],
                    "error": "", "log": [], "notes": []}
        if plan["tool"] == "fio":
            self.run["ignored_settings"] = list(FIO_IGNORES)
        elif plan["tool"] == "vperfcheck":
            self.run["ignored_settings"] = list(VPC_IGNORES)
        self._stop = False
        self._cur = None
        self._stop_stage = {}
        self._log_all = []
        self.task = asyncio.create_task(self._flow(plan, goals))
        return self.view()

    async def stop(self) -> None:
        """Stop now: the running test (workbench round, fio goal or vperfcheck) is stopped, then the flow cleans up
        (test files deleted, mounts and read-ahead restored). Raises RuntimeError when no plan is running."""
        if not self.active:
            raise RuntimeError("No test plan is running")
        if self._stop:
            return
        self._stop = True
        self._say("Stop pressed: stopping the running test, then cleaning up")
        wb = self.d["wb"]()
        self._stop_stage = dict(getattr(wb, "stage", None) or {})
        try:
            if wb.active:
                await wb.stop()
        except Exception as e:  # noqa: BLE001
            self._say(f"Stopping the workbench failed: {e}")
        await self.stop_current()

    def _say(self, msg: str) -> None:
        """A line for the live run screen (kept short: the last 300 lines). 2.1.26: every line also goes to the
        run's whole log (bounded at 50,000 lines), which is saved with the run when it ends."""
        log = self.run.setdefault("log", [])
        line = {"t": now_iso(), "msg": msg}
        log.append(line)
        del log[:-300]
        full = self.__dict__.setdefault("_log_all", [])
        full.append(line)
        del full[:-50000]

    def _note(self, msg: str) -> None:
        """Something the tester should know about the figures (shown with the results), also in the log."""
        notes = self.run.setdefault("notes", [])
        if msg not in notes:
            notes.append(msg)
        self._say(msg)

    def _step(self, key: str, status: str, detail: str = "") -> None:
        if key.startswith("vpc_") or key == "vperfcheck":
            # 2.1.26: the commands of vperfcheck's set-up steps carry the step's name (Results groups them by it)
            from . import journal
            base = f"Test plan: {self.run.get('plan_name', '')}"
            name = next((s["name"] for s in self.run["steps"] if s["key"] == key), "")
            journal.SOURCE.set(f"{base} · {name}" if status == "running" and name else base)
        for s in self.run["steps"]:
            if s["key"] == key:
                if s["status"] != status or (detail and detail != s["detail"]):
                    self._say(f"{s['name']}: {status}" + (f" - {detail}" if detail else ""))
                s["status"], s["detail"] = status, detail or s["detail"]

    async def _wait(self, cond: Callable[[], bool], timeout: float = 24 * 3600) -> None:
        end = time.time() + timeout
        while not cond() and time.time() < end:
            await asyncio.sleep(1)

    async def _cool(self, secs: Any, why: str) -> None:
        """Idle time between goals so the cluster settles (Stop ends it at once)."""
        try:
            secs = int(secs or 0)
        except (TypeError, ValueError):
            secs = 0
        if secs <= 0 or self._stop:
            return
        self._say(f"Cool-down {secs} s ({why})")
        self.run["cool_until"] = time.time() + secs
        try:
            end = time.time() + secs
            while time.time() < end and not self._stop:
                await asyncio.sleep(min(1.0, max(0.0, end - time.time())))
        finally:
            self.run.pop("cool_until", None)

    async def _group(self, group: dict, sids: list[str]) -> dict:
        """Start an SSH run group on the clients and wait for it to end. Stop stops it by its run id."""
        if self._stop:
            raise Stopped()
        try:
            run = self.d["start_group"](group, sids)
        except ValueError as e:
            raise RuntimeError(f"Could not start {group.get('label', 'the test')}: {e}")
        rid = run["run_id"]
        self._cur = {"kind": group.get("id"), "run_id": rid, "sids": list(sids)}
        try:
            if self._stop and "stop_run" in self.d:    # Stop came while this run was starting
                await self.d["stop_run"](rid, sids)
            await self._wait(lambda: self.d["runs"]().get(rid, {}).get("status") != "running")
        finally:
            self._cur = None
        return {**(self.d["runs"]().get(rid) or {}), "run_id": rid}

    def _end_marks(self) -> None:
        """After a stop or a failure: what was running shows stopped (or failed), what never started shows skipped."""
        stopped = self.run["status"] == "stopped"
        for s in self.run["steps"]:
            if s["status"] == "running":
                s["status"] = "stopped" if stopped else "failed"
            elif s["status"] == "pending":
                s["status"] = "skipped"
        for r in self.run["results"]:
            if r["status"] == "running":
                r["status"] = "stopped" if stopped else "failed"
                if stopped:
                    r["reached"] = None
            elif r["status"] == "pending":
                r["status"] = "skipped"
                r["not_started"] = True

    async def _flow(self, plan: dict, goals: list[dict]) -> None:
        from . import journal
        journal.SOURCE.set(f"Test plan: {plan['name']}")
        wb = self.d["wb"]()
        try:
            sub = {**plan, "goals": goals}
            raw = workbench_settings(sub)
            if plan["tool"] == "fio":       # the check still needs one protocol and area to look at
                raw["protocols"]["s3"]["enabled"] = False
            settings = wbm.validate(raw)
            if plan["steps"].get("env_check"):
                self._step("env_check", "running")
                wb.tool = plan["tool"]  # the check's advice speaks for this plan's tool
                wb.make_plan(settings)
                wb.start_check()
                await self._wait(lambda: wb.phase not in ("checking",))
                if self._stop:              # Stop cancelled the check: its rows are not a verdict
                    self._step("env_check", "stopped")
                    raise Stopped()
                fails = [c for c in wb.checks if c["status"] == "fail"]
                warns = [c for c in wb.checks if c["status"] == "warn"]
                if fails or wb.phase == "check_failed":
                    self._step("env_check", "failed", f"{len(fails)} problem(s) to fix: "
                               + "; ".join(f"{c['item']}: {c['detail']}" + check_hint(c) for c in fails[:3]))
                    raise RuntimeError("The environment check found problems - fix them, then run the plan again"
                                       + next((check_hint(c) for c in fails if check_hint(c)), ""))
                self._step("env_check", "warn" if warns else "ok",
                           f"{len(wb.checks)} checks, {len(warns)} warning(s)" if wb.checks else "passed")
            if self._stop:
                raise Stopped()
            if plan["steps"].get("vperfcheck") and plan["tool"] != "vperfcheck":
                await self._health_check(plan, goals, settings)
            if self._stop:
                raise Stopped()
            if plan["tool"] != "vperfcheck":       # vperfcheck sets itself up first: _vpc marks the goals running
                self._step("goals", "running")
            if plan["tool"] == "elbencho":
                await self._elbencho(settings)
            elif plan["tool"] == "vperfcheck":
                await self._vpc(plan, goals, settings)
            else:
                await self._fio(plan, goals, settings)
            if self._stop:
                raise Stopped()
            res = self.run["results"]
            ok = [r for r in res if r["status"] == "done"]
            self._step("goals", "ok" if len(ok) == len(res) else "warn" if ok else "failed",
                       f"{len(ok)} of {len(res)} goal(s) measured, {sum(1 for r in res if r.get('reached'))} reached")
            if not ok:
                first = next((r.get("error") for r in res if r.get("error")), "")
                raise RuntimeError("No goal could be measured" + (f": {first}" if first else ""))
            self.run["status"] = "done"
        except (Stopped, asyncio.CancelledError):
            self.run["status"] = "stopped"
            self._end_marks()
        except Exception as e:  # noqa: BLE001
            if self._stop:
                self.run["status"] = "stopped"
            else:
                self.run["status"] = "failed"
                self.run["error"] = str(e) if isinstance(e, (RuntimeError, ValueError)) else f"{type(e).__name__}: {e}"
            self._end_marks()
        finally:
            self.run["finished"] = now_iso()
            for r in self.run["results"]:
                if r["status"] in ("pending", "running"):
                    r["status"] = "skipped" if self.run["status"] != "done" else r["status"]
            try:
                self.d["store"]().put_run(plan["id"], self.run)
            except Exception:  # noqa: BLE001 - the run stays in memory
                pass
            # 2.1.26: keep more with each run (full log, its command log rows, the tuner's reasons): Results reads it
            snap = self.d.get("snapshot")
            if snap:
                try:
                    res = snap(plan, self.run, list(self.__dict__.get("_log_all") or []))
                    if asyncio.iscoroutine(res) or isinstance(res, asyncio.Future):
                        await res
                except Exception:  # noqa: BLE001 - the run is saved; only its extra record is missing
                    pass

    async def stop_current(self) -> None:
        cur = getattr(self, "_cur", None) or {}
        try:
            if cur.get("run_id") and "stop_run" in self.d:
                await self.d["stop_run"](cur["run_id"], cur.get("sids") or [])
            if cur.get("kind") == "vperfcheck" and "stop_vperfcheck" in self.d:
                await self.d["stop_vperfcheck"](cur["coord"], cur.get("hosts") or [])
        except Exception as e:  # noqa: BLE001
            self._say(f"Stopping failed: {e}")

    async def _elbencho(self, settings: dict) -> None:
        wb = self.d["wb"]()
        wb.rounds, wb.results, wb.spread_ab = [], {}, None
        wb.tool = "elbencho"
        wb.make_plan(settings)
        wb.start()
        # the workbench tunes one goal at a time: each goal waits until the workbench's stage names it (_collect)
        for r in self.run["results"]:
            r["status"] = "pending"
        while wb.active:
            self._collect(wb)
            await asyncio.sleep(2)
        self._collect(wb, final=True)
        if getattr(wb, "spread_ab", None):
            self.run["spread_ab"] = wb.spread_ab
        for r in self.run["results"]:          # each goal's time window (for the cluster's own figures in reports)
            ts = [x for x in wb.rounds if x.get("proto") == r["protocol"] and x.get("area") == r["area"]]
            if ts:
                a = min((x.get("start") or 0) for x in ts)
                b = max((x.get("end") or x.get("start") or 0) for x in ts)
                if a and b:
                    r["window"] = [_iso(a), _iso(b)]
        if self._stop:
            st = self._stop_stage
            for r in self.run["results"]:
                if r["status"] in ("running", "pending") or (st.get("proto") == r["protocol"] and st.get("area") == r["area"]):
                    r["status"], r["reached"] = "stopped", None
            raise Stopped()
        if wb.phase == "failed":
            raise RuntimeError(f"The test failed: {wb.error}")

    def _collect(self, wb: Any, final: bool = False) -> None:
        stage = getattr(wb, "stage", None) or {}
        cur = (stage.get("proto"), stage.get("area")) if stage.get("proto") and stage.get("area") else None
        for r in self.run["results"]:
            res = (wb.results.get(r["protocol"]) or {}).get(r["area"])
            if not final and cur:
                # only the goal the workbench is on runs; one it has left with a result is done
                if (r["protocol"], r["area"]) == cur:
                    r["status"] = "running"
                elif r["status"] == "running":
                    r["status"] = "done" if res else "pending"
            if not res:
                if final:
                    r["status"] = "skipped"
                continue
            best = res.get("best") or {}
            kept = res.get("kept") or {}        # the tuner's kept settings (never a dropped one)
            st = steady(wb.rounds, r["protocol"], r["area"], kept.get("cfg"))
            r.update(consistent=st.get("consistent"), outliers=st.get("outliers") or [])
            r.update(best=best.get("value"), value=st["value"], steady_rounds=st["n"], spread_pct=st["spread_pct"],
                     repeat=st["repeat"], rounds=res.get("rounds"), settings=kept.get("cfg"),
                     command=kept.get("command"), limit=kept.get("limit") or res.get("limit") or "",
                     run_id=kept.get("run_id"), buffered=res.get("buffered"), dataset=res.get("dataset"))
            r["lat"] = steady_lat(wb.rounds, r["protocol"], r["area"], kept.get("cfg")) or kept.get("lat") or best.get("lat")
            if res.get("spread_ab"):
                r["spread_ab"] = res["spread_ab"]
            # 2.1.19: what the runbook needs - the mounts and services the kept round ran with, the dataset write
            r.update(mounts=kept.get("mount") or None, setup=kept.get("setup") or None, kept_round=kept.get("n"),
                     dataset_command=(getattr(wb, "dataset_cmds", None) or {}).get(r["protocol"]),
                     best_command=best.get("command"), best_cfg=best.get("cfg"), best_round=best.get("n"),
                     elbencho_mode="manual" if wbm.manual(getattr(wb, "settings", None) or {}) else "auto")
            r["reached"] = bool(r["value"] is not None and r["target"] and r["value"] >= float(r["target"]))
            if final:
                r["status"] = "done" if r["value"] is not None else "skipped"

    async def _fio(self, plan: dict, goals: list[dict], settings: dict) -> None:
        """fio goals, protocol by protocol: mount with the plan's settings (as the workbench does: mount point,
        read-ahead, nconnect, multipath), lay the read data down once in full, run each goal as one timed run that
        starts on every client together, cool down between goals, then always delete the test files and restore."""
        wb = self.d["wb"]()
        names = plan["settings"]["clients"]
        sessions, missing = self.d["sessions_for"](names)
        if missing or not sessions:
            raise RuntimeError(f"Open the consoles of {', '.join(missing) or 'the clients'} first (Machines and software)")
        sids = [x.id for x in sessions]
        cd = plan["settings"].get("cooldown") or {}
        facts = getattr(wb, "facts", None) or {}
        ds = fiom.dataset_mib([(facts.get(n) or {}).get("mem") for n in names],
                              (getattr(wb, "cluster", None) or {}).get("quota_free"))
        self.run["dataset"] = {"per_client_gib": round(ds["mib"] / 1024, 1), "basis": ds["basis"], "note": ds["note"]}
        if ds["basis"] != "ram":
            self._note(f"fio data: {ds['note']}")
        else:
            self._say(f"fio data: {ds['note']}")
        protos = list(dict.fromkeys(g["protocol"] for g in goals))
        ordered = [g for p in protos for a in FIO_ORDER for g in goals if g["protocol"] == p and g["area"] == a]
        if [g["id"] for g in ordered] != [g["id"] for g in goals]:
            self._note("fio runs the goals in VAST's order: sequential write, sequential read, random read, random "
                       "write (small random writes would fragment the files the big reads use)")
        wb.save_settings(settings)          # the plan's mount settings, for the mounts below (keeps the check's facts)
        for pi, proto in enumerate(protos):
            if self._stop:
                break
            if pi:
                await self._cool(cd.get("proto"), "between protocols")
            mp = plan["settings"][proto]["path"]
            folder = f"{wbm.data_dir(mp, proto)}/fio-${{client.name}}"
            try:
                self._say(f"{PROTOS[proto]}: mounting {mp} on {len(sessions)} client(s) with the plan's settings")
                await wb._prepare_nfs(proto, sessions)
                laid, prev = False, None
                for g in [x for x in ordered if x["protocol"] == proto]:
                    if self._stop:
                        break
                    r = next(x for x in self.run["results"] if x["goal_id"] == g["id"])
                    reading = g["area"].startswith("read")
                    if reading and not laid:
                        if prev:
                            await self._cool(cd.get("round"), "between goals")
                        laid = await self._lay_down(g, r, mp, folder, ds["mib"], sids)
                        if not laid:
                            prev = "write"
                            continue
                        await self._cool(cd.get("rw"), "between writing and reading")
                    elif prev:
                        rw = prev == "write" and reading
                        await self._cool(cd.get("rw") if rw else cd.get("round"),
                                         "between writing and reading" if rw else "between goals")
                    await self._fio_goal(g, r, mp, folder, ds["mib"], sids)
                    prev = "read" if reading else "write"
            finally:
                await self._fio_cleanup(proto, mp, folder, sids)

    def _mounted(self, mp: str) -> str:
        q = shlex.quote(mp)
        return f'mountpoint -q {q} || {{ echo "{mp} is not mounted"; exit 1; }}; '

    async def _lay_down(self, g: dict, r: dict, mp: str, folder: str, mib: int, sids: list[str]) -> bool:
        """Write the read data once, in full (size-based). Its result is never a goal's figure."""
        gib = round(mib / 1024, 1)
        self._say(f"fio: laying down the data to read: {gib:g} GiB per client, every file written in full (not counted)")
        r["status"] = "running"
        cmd = fiom.lay_down_command(folder, mib)
        group = {"id": "fio", "label": "fio lay down the data to read", "parse": "fio",
                 "commands": [{"run": self._mounted(mp) + cmd, "display": f"fio: lay down the data to read ({gib:g} GiB "
                                                                          f"per client): {cmd}"}],
                 "delay_between_commands_seconds": 0,
                 "command_timeout_seconds": int(max(1800, mib * fiom.MiB / 100e6 + 900))}
        done = await self._group(group, sids)
        if self._stop:
            raise Stopped()
        bad = [c.get("client") for c in done.get("clients") or [] if c.get("status") != "ok"]
        if done.get("status") != "done" or bad or len(done.get("clients") or []) < len(sids):
            errs = [x.get("error") or (x.get("output") or "")[-200:] for c in done.get("clients") or []
                    for x in c.get("commands") or [] if x.get("error") or x.get("exit_code") not in (0, None)]
            err = (errs[0] if errs else done.get("error") or "").strip()
            r.update(status="failed", value=None, reached=None,
                     error=f"laying down the read data failed on {', '.join(b for b in bad if b) or 'a client'}"
                           + (f": {err}" if err else ""))
            self._say(f"fio: {g['name']} not measured: {r['error']}")
            return False
        self._say("fio: the read data is laid down")
        return True

    async def _fio_goal(self, g: dict, r: dict, mp: str, folder: str, mib: int, sids: list[str]) -> None:
        """FIO_ROUNDS timed runs of the goal (its minutes split between them, at least 30 s each); the goal's figure is
        their median, with the spread between the lowest and the highest, like an elbencho goal's steady figure."""
        r["status"] = "running"
        r["started"] = now_iso()
        n = FIO_ROUNDS
        per = max(0.5, float(g["minutes"]) / n)
        plain = fiom.command(g["area"], folder, per, size_mib=mib)
        self._say(f"fio: {g['name']} - {n} runs of {per:g} min on {len(sids)} machine(s), all starting together; "
                  "the figure is their median")
        vals, lats, runs, err = [], [], [], ""
        for i in range(n):
            start_at = int(time.time()) + START_LEAD_S
            cmd = fiom.command(g["area"], folder, per, size_mib=mib, start_at=start_at)
            group = {"id": "fio", "label": f"fio {g['name']} (run {i + 1} of {n})", "parse": "fio",
                     "commands": [{"run": self._mounted(mp) + cmd, "display": f"fio: {g['name']}, run {i + 1} of {n} "
                                                                              f"(every client starts at the same second): {plain}"}],
                     "delay_between_commands_seconds": 0,
                     "command_timeout_seconds": int(per * 60) + START_LEAD_S + fiom.BARRIER_MAX_S + 900}
            done = await self._group(group, sids)
            runs.append(done.get("run_id"))
            if self._stop:
                break
            fig = fiom.goal_figure(g["area"], done.get("clients") or [], len(sids), 0)
            if fig["value"] is None:
                err = fig["error"] or done.get("error") or "no fio result"
                self._say(f"fio: {g['name']} run {i + 1} gave no figure: {err}")
                continue
            vals.append(fig["value"])
            if fig.get("lat_ms") is not None:
                lats.append(fig["lat_ms"])
            self._say(f"fio: {g['name']} run {i + 1} of {n}: {fig['value']} {unit(g['area'])}")
        r["finished"] = now_iso()
        r["window"] = [r["started"], r["finished"]]
        r["run_id"] = runs[-1] if runs else None
        r["run_ids"] = [x for x in runs if x]
        r["command"] = plain
        r["dataset_gib"] = round(mib / 1024, 1)
        r["mounts"] = copy.deepcopy((getattr(self.d["wb"](), "mounts", None) or {}).get(g["protocol"])) or None
        if self._stop:
            r.update(status="stopped", value=None, best=None, reached=None)
            raise Stopped()
        fig = fio_steady(vals, g["area"])
        got = fig["value"] is not None
        r.update(value=fig["value"], best=fig["best"], lat_ms=statistics.median(lats) if lats else None,
                 steady_rounds=fig["n"], spread_pct=fig["spread_pct"], repeat=fig["n"] >= 3, rounds_values=vals,
                 status="done" if got else "failed")
        if not got:
            r["error"] = err or "no fio result"
        r["reached"] = bool(got and r["target"] and r["value"] >= float(r["target"]))
        self._say(f"fio: {g['name']} " + (f"median of {fig['n']} runs {r['value']} {unit(g['area'])}"
                                          + (f" (spread {fig['spread_pct']}%)" if fig["spread_pct"] is not None else "")
                                          + (" - target reached" if r["reached"] else " - below target")
                                          if got else f"gave no figure: {r.get('error', '')}"))

    # ------------------------------------------------------------ vperfcheck as the plan's tool (2.1.25)

    async def _vpc(self, plan: dict, goals: list[dict], settings: dict) -> None:
        """vperfcheck goals (2.1.26, Alex's design): the run sets itself up first - makes /mnt/<tenant>_vperf on every
        machine, checks it is empty or already holds this test area, mounts the view there with the plan's settings,
        installs vperfcheck on the view if it is missing and sets up SSH sign-in from the first machine if it can't
        yet. Then each goal is one vperfcheck run of the goal's profile on every machine at once. At the end (also
        after Stop or a failure) the test files are deleted and the folder unmounted; vperfcheck stays installed on
        the view for next time. S3 goals use the same mount for vperfcheck itself."""
        names = plan["settings"]["clients"]
        sessions, missing = self.d["sessions_for"](names)
        if missing or not sessions:
            raise RuntimeError(f"Open the consoles of {', '.join(missing) or 'the clients'} first (Machines and software)")
        coord, hosts = sessions[0].id, [x.id for x in sessions]
        protos = list(dict.fromkeys(g["protocol"] for g in goals))
        mp = self.run["vpc_mount_point"]
        opts = plan["settings"].get("vperfcheck") or {}
        cd = plan["settings"].get("cooldown") or {}
        ordered = [g for p in protos for a in FIO_ORDER for g in goals if g["protocol"] == p and g["area"] == a]
        first, mounted, folder = True, None, ""
        try:
            for pi, proto in enumerate(protos):
                if self._stop:
                    break
                if pi:
                    await self._cool(cd.get("proto"), "between protocols")
                want = proto if proto != "s3" else (mounted or next((p for p in protos if p != "s3"), "nfs3"))
                if mounted and mounted != want:
                    await self._vpc_cleanup(mounted, folder, coord, final=False)
                    mounted = None
                if not mounted:
                    mounted = want            # set first: a set-up that fails half way is cleaned up too
                    await self._vpc_setup(settings, sessions, want, first)
                folder = f"{tf.data_dir(mp, proto)}/vperfcheck" if proto != "s3" else folder
                self._step("goals", "running")
                prep = {"keep": "keep", "size": "size"}.get(opts.get("prep"), "auto")
                try:
                    for g in [x for x in ordered if x["protocol"] == proto]:
                        if self._stop:
                            break
                        if not first:
                            await self._cool(cd.get("round"), "between goals")
                        first = False
                        r = next(x for x in self.run["results"] if x["goal_id"] == g["id"])
                        await self._vpc_goal(g, r, proto, folder if proto != "s3" else "", prep, coord, hosts, opts)
                        if r.get("status") == "done":
                            prep = "keep"         # the dataset is laid out: the next profiles reuse it
                except Stopped:
                    raise
                except Exception as e:  # noqa: BLE001 - one protocol failing doesn't stop the others
                    for r in self.run["results"]:
                        if r["protocol"] == proto and r["status"] in ("pending", "running"):
                            r.update(status="failed", error=str(e))
                    self._note(f"{PROTOS[proto]}: {e}")
        finally:
            if mounted:
                await self._vpc_cleanup(mounted, folder, coord)
            else:
                self._step("vpc_cleanup", "ok", "nothing was mounted, nothing to clean up")
        if "s3" in protos:
            self._note("S3: vperfcheck's test objects stay in the bucket under its prefix (vperfcheck by default), "
                       "so the next vperfcheck S3 run can reuse them")

    async def _health_check(self, plan: dict, goals: list[dict], settings: dict) -> None:
        """The VAST health check step on an elbencho or fio plan (2.1.26): the same automatic set-up as a vperfcheck
        plan, vperfcheck's default profiles once, then delete its test files and unmount, before the plan's goals."""
        wb = self.d["wb"]()
        sessions, missing = self.d["sessions_for"](plan["settings"]["clients"])
        if missing or not sessions:
            self._step("vperfcheck", "failed", f"not connected: {', '.join(missing)}")
            raise RuntimeError(f"Open the consoles of {', '.join(missing)} first (Machines and software)")
        coord, hosts = sessions[0].id, [x.id for x in sessions]
        mp = self.run["vpc_mount_point"]
        proto = next((g["protocol"] for g in goals if g["protocol"] != "s3"), "nfs3")
        prev = getattr(wb, "settings", None)
        folder = f"{tf.data_dir(mp, proto)}/vperfcheck"
        try:
            await self._vpc_setup(settings, sessions, proto, True)
            self._step("vperfcheck", "running")
            r = await self.d["vperfcheck"](coord, hosts, folder, mp.rstrip("/") + "/vperfcheck", mp)
            rid = r["run_id"]
            for s in self.run["steps"]:
                if s["key"] == "vperfcheck":
                    s["run_id"] = rid
            self._cur = {"kind": "vperfcheck", "run_id": rid, "sids": [coord], "coord": coord, "hosts": hosts}
            try:
                if self._stop:
                    await self.stop_current()
                self._step("vperfcheck", "running", f"run {rid}")
                await self._wait(lambda: self.d["runs"]().get(rid, {}).get("status") != "running")
            finally:
                self._cur = None
            if self._stop:
                self._step("vperfcheck", "stopped", f"see Results for run {rid}")
                raise Stopped()
            vr = self.d["runs"]().get(rid) or {}
            self._step("vperfcheck", "ok" if vr.get("status") == "done" else "failed",
                       f"{vr.get('status', '?')} · see Results for run {rid}")
        finally:
            await self._vpc_cleanup(proto, folder, coord)
            if prev is not None:
                wb.settings = prev

    def _vpc_fail(self, key: str, detail: str, msg: str) -> None:
        self._step(key, "failed", detail)
        raise RuntimeError(msg)

    async def _vpc_setup(self, settings: dict, sessions: list, proto: str, first: bool) -> None:
        """Make the folder, check it, mount it (with `proto`'s plan settings), and on the first call install
        vperfcheck and set up SSH sign-in, each only where needed. Each is a step of the run with its state."""
        wb = self.d["wb"]()
        mp = self.run["vpc_mount_point"]
        q = shlex.quote(mp)
        export = self.d["vpc_export"]() if "vpc_export" in self.d else ""
        if self._stop:
            raise Stopped()
        # check
        self._step("vpc_check", "running")
        check = (f'if mountpoint -q {q}; then echo "MOUNTED $(findmnt -n -o SOURCE -M {q})"; '
                 f'elif [ -d {q} ]; then if [ -z "$(ls -A {q} 2>/dev/null)" ]; then echo EMPTY; else echo FILES; fi; '
                 f'else echo MISSING; fi')
        existed, found = {}, []
        for x in sessions:
            n = x.client["name"]
            rc, out = await wb._run(x, check, display=f"check {mp}")
            line = (out.strip().splitlines() or [""])[-1].strip()
            if line.startswith("MOUNTED"):
                src = line[len("MOUNTED"):].strip()
                if export and src.split(":", 1)[-1].rstrip("/") == export.rstrip("/"):
                    await wb._must(x, f"umount {q}", f"unmounting {mp} (left mounted by an earlier run)", sudo=True,
                                   timeout=120)
                    existed[n] = True
                    found.append(f"{n}: already mounted with this test area (mounted again with this plan's settings)")
                    continue
                self._vpc_fail("vpc_check", f"{mp} is mounted with another view on {n}: {src}",
                               f"{mp} is mounted with another view ({src}) on {n}, so the test won't use it. Unmount "
                               f"it on {n} (or rename this site's test area), then run the plan again")
            elif line == "FILES":
                self._vpc_fail("vpc_check", f"{mp} on {n} holds other files",
                               f"{mp} on {n} holds other files, so the test won't use it. Empty it or remove it on "
                               f"{n}, then run the plan again")
            elif line == "EMPTY":
                existed[n] = True
            elif line != "MISSING":
                self._vpc_fail("vpc_check", f"could not check {mp} on {n}: {out.strip()[-200:]}",
                               f"Could not check {mp} on {n}: {out.strip()[-200:]}")
        made = [x.client["name"] for x in sessions if not existed.get(x.client["name"])]
        self._step("vpc_check", "ok", "; ".join(found) or ("empty and not mounted" + (" on every machine" if len(sessions) > 1 else "")))
        # folder and mount (the workbench's mount: plan options, nconnect, ports, read-ahead; undone by Restore)
        for x in sessions:
            f = wb.facts.setdefault(x.client["name"], {})
            mps = f.setdefault("mps", {})
            mps[mp] = {"exists": "1"} if existed.get(x.client["name"]) else {}
        self._step("vpc_folder", "running")
        self._step("vpc_mount", "running", f"{PROTOS[proto]} on {len(sessions)} machine(s)")
        settings = copy.deepcopy(settings)
        settings["protocols"][proto]["path"] = mp       # one mount point for vperfcheck, whatever the protocol
        wb.save_settings(settings)
        try:
            await wb._prepare_nfs(proto, sessions)
        except Exception as e:  # noqa: BLE001
            self._step("vpc_folder", "ok", ("made on " + ", ".join(made)) if made else "already there")
            self._vpc_fail("vpc_mount", str(e), f"Mounting {mp} failed: {e}")
        nc = ((settings.get("protocols") or {}).get(proto) or {}).get("nconnect")
        self._step("vpc_folder", "ok", ("made on " + ", ".join(made)) if made else "already there on every machine")
        self._step("vpc_mount", "ok", f"{len(sessions)} of {len(sessions)} · {PROTOS[proto]}"
                   + (f" · {nc} connections per mount" if nc else ""))
        if not first:
            return
        coord = sessions[0]
        install = mp.rstrip("/") + "/vperfcheck"
        if self._stop:
            raise Stopped()
        self._step("vpc_install", "running", f"in {install} on {coord.client['name']}")
        ok, detail = await self.d["vpc_install"](coord.id, install, mp)
        if not ok:
            self._vpc_fail("vpc_install", detail, f"Installing vperfcheck failed: {detail}")
        self._step("vpc_install", "ok", detail)
        if self._stop:
            raise Stopped()
        self._step("vpc_trust", "running")
        ok, detail = await self.d["vpc_trust"](coord.id, [x.id for x in sessions])
        if not ok:
            self._vpc_fail("vpc_trust", detail, f"SSH sign-in between the machines failed: {detail}")
        self._step("vpc_trust", "ok", detail)

    async def _vpc_cleanup(self, proto: str, folder: str, coord: str, final: bool = True) -> None:
        """Delete the test files and unmount the folder (and remove it where the run made it)."""
        mp = self.run["vpc_mount_point"]
        wb = self.d["wb"]()
        if not any(e.get("proto") == proto for e in getattr(wb, "ledger", None) or []):
            if final:
                self._step("vpc_cleanup", "ok", "nothing was mounted or made, so nothing to clean up")
            return
        self._step("vpc_cleanup", "running")
        await self._fio_cleanup(proto, mp, folder or f"{tf.data_dir(mp, proto)}/vperfcheck", [coord], what="vperfcheck")
        left = bool(getattr(wb, "ledger", None))
        if final or left:
            self._step("vpc_cleanup", "warn" if left else "ok",
                       "some changes could not be undone: use Restore clients" if left
                       else f"test files deleted, {mp} unmounted; vperfcheck stays installed on the view")

    async def _vpc_goal(self, g: dict, r: dict, proto: str, folder: str, prep: str, coord: str, hosts: list[str],
                        opts: dict | None = None) -> None:
        prof = vpc_profile(proto, g["area"])
        minutes = max(0.5, float(g["minutes"]))
        tm = f"{int(round(minutes * 60))}s"
        r.update(status="running", started=now_iso(), profile=prof)
        self._say(f"vperfcheck: {g['name']} - profile {prof} for {tm} on {len(hosts)} machine(s)"
                  + (", laying the dataset out first" if prep == "auto" else ""))
        mp = self.run.get("vpc_mount_point") or ""
        run = await self.d["vpc_goal"](coord, hosts, "s3" if proto == "s3" else "file", folder, prof, tm, prep,
                                       mp.rstrip("/") + "/vperfcheck" if mp else None, mp or None, opts or {})
        rid = run["run_id"]
        r["run_id"] = rid
        self._cur = {"kind": "vperfcheck", "run_id": rid, "sids": [coord], "coord": coord, "hosts": hosts}
        try:
            if self._stop:
                await self.stop_current()
            await self._wait(lambda: self.d["runs"]().get(rid, {}).get("status") != "running")
        finally:
            self._cur = None
        if self._stop:
            raise Stopped()
        vr = self.d["runs"]().get(rid) or {}
        info = vr.get("vperfcheck") or {}
        r["command"] = info.get("command") or ""
        rows = [x for x in vr.get("summary") or [] if x.get("profile") == prof]
        row = rows[-1] if rows else None
        tot = (row or {}).get("totals_last_done") or {}
        val = None
        if g["area"].endswith("_tp") and tot.get("Throughput MiB/s") is not None:
            val = round(float(tot["Throughput MiB/s"]) * 1048576 / 1e9, 2)
        elif g["area"].endswith("_iops") and tot.get("IOPS") is not None:
            val = round(float(tot["IOPS"]))
        if val is None:
            err = next((c.get("error") or (c.get("output") or "")[-300:] for cl in vr.get("clients") or []
                        for c in cl.get("commands") or [] if c.get("exit_code") not in (0, None) or c.get("error")), "")
            r.update(status="failed", error=f"vperfcheck gave no result for {prof}" + (f": {err.strip()}" if err else
                                                                                      " - see Logs for its output"))
            self._say(f"vperfcheck: {g['name']} not measured: {r['error']}")
            return
        if proto != "s3":
            r["mounts"] = copy.deepcopy((getattr(self.d["wb"](), "mounts", None) or {}).get(proto)) or None
        bs = (row or {}).get("block_size")
        r.update(status="done", value=val, best=None, steady_rounds=1, finished=now_iso(),
                 reached=(val >= float(r["target"])) if r.get("target") else None,
                 settings={"threads": int((row or {}).get("threads") or 0) or None, "block": _bytes_txt(bs)},
                 lat=(row or {}).get("lat"))
        self._say(f"vperfcheck: {g['name']}: {val:g} {r['unit']}")

    async def _fio_cleanup(self, proto: str, mp: str, folder: str, sids: list[str], what: str = "fio") -> None:
        """Always: delete the fio files, then undo the mount and read-ahead (also after a failure or Stop)."""
        wb = self.d["wb"]()
        self._say(f"{PROTOS[proto]}: deleting the {what} test files and restoring the clients")
        try:
            run = self.d["start_group"]({"id": f"{what}-cleanup", "label": f"{what} delete the test files", "sudo": True,
                                         "commands": [{"run": self._mounted(mp) + fiom.cleanup_command(folder),
                                                       "display": f"{what}: delete the test files ({folder})"}],
                                         "delay_between_commands_seconds": 0, "command_timeout_seconds": 3600}, sids)
            rid = run["run_id"]
            await self._wait(lambda: self.d["runs"]().get(rid, {}).get("status") != "running", 3700)
            if (self.d["runs"]().get(rid) or {}).get("status") != "done":
                self._note(f"{PROTOS[proto]}: some {what} test files may be left in {folder} - see the console")
        except Exception as e:  # noqa: BLE001
            self._note(f"{PROTOS[proto]}: the {what} test files were not deleted ({e}) - the restore below deletes the "
                       f"test folder")
        try:
            await wb._restore(lambda e, p=proto: e.get("proto") == p)
        except Exception as e:  # noqa: BLE001
            self._note(f"{PROTOS[proto]}: restoring the clients failed ({e}) - use Restore clients")
        if getattr(wb, "ledger", None):
            self._note(f"{PROTOS[proto]}: some changes on the clients could not be undone - use Restore clients")


# ---------------------------------------------------------------- reports

def _bytes_txt(b: Any) -> str | None:
    """1048576 -> "1m", 4096 -> "4k" (the way elbencho writes block sizes)."""
    try:
        n = int(float(b))
    except (TypeError, ValueError):
        return None
    for unit, size in (("g", 1024 ** 3), ("m", 1024 ** 2), ("k", 1024)):
        if n and n % size == 0:
            return f"{n // size}{unit}"
    return str(n) if n else None


def _block_bytes(b: Any, default: int) -> int:
    m = re.fullmatch(r"(\d+)([kmg]?)", str(b or "").strip().lower())
    if not m:
        return default
    return int(m.group(1)) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2)]


def report_runs(plan_runs: list[dict]) -> list[dict]:
    """Plan runs -> run records the performance report reads (one per measured goal). The figure is the goal's
    steady figure (value: the median of the kept settings' rounds for elbencho, the timed run for fio), never the
    best single round."""
    out = []
    for run in plan_runs:
        for r in run.get("results") or []:
            v = r.get("value")
            if r.get("status") != "done" or v is None or r.get("area") not in AREAS:
                continue
            area = r["area"]
            op = "READ" if area.startswith("read") else "WRITE"
            iops_goal = area.endswith("iops")
            dflt = 4096 if iops_goal else 1024 ** 2
            bs = _block_bytes((r.get("settings") or {}).get("block"), dflt) if run.get("tool") != "fio" else dflt
            if iops_goal:
                iops = float(v)
                mib_s = iops * bs / 1024 ** 2
            else:
                mib_s = float(v) * 1e9 / 1024 ** 2
                iops = float(v) * 1e9 / bs
            tot = {"Throughput MiB/s": round(mib_s, 1), "IOPS": round(iops)}
            row = {"command_index": 1, "operation": op, "clients": list(run.get("clients") or []),
                   "command": r.get("command") or "", "totals_first_done": tot, "totals_last_done": tot,
                   "profile": f"{run.get('tool', '')} {r.get('name') or goal_name(r)}".strip()}
            if r.get("lat_ms") is not None:
                row["lat"] = {"avg": float(r["lat_ms"]) * 1000}
            if r.get("window"):
                row["window"] = [_colon(x) for x in r["window"]]
            out.append({"run_id": f"{run.get('run_id')}-{r.get('goal_id')}", "group": "plan",
                        "label": f"{run.get('plan_name') or 'Test plan'}: {r.get('name') or goal_name(r)}",
                        "status": "done", "started_at": _colon(r.get("started") or run.get("started")),
                        "finished_at": _colon(r.get("finished") or run.get("finished")), "protocol": r.get("protocol"),
                        "plan_run_id": run.get("run_id"), "tool": run.get("tool"), "steady_rounds": r.get("steady_rounds"),
                        "spread_pct": r.get("spread_pct"), "target": r.get("target"), "reached": r.get("reached"),
                        "vars": {}, "clients": [], "summary": [row]})
    return out
