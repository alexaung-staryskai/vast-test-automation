"""Results by test plan (2.1.26): one plan run, or the best run of each goal, as the phases it went through.

For the Results page: pick a plan, see the best result per goal against its target, then every phase in the order it
ran (environment check, VAST health check, mount, read-ahead, services, each round / timed run / profile run, read
files, cool-down, settle wait, clean-up), each with its commands and their output per machine.

Where the data comes from (each phase says which, as `source`):
- "snapshot"   the run's own record, saved when the run ended (results/plan-runs/<run id>.json, from 2.1.26 on): its
               full log, the command log rows of the run and the tuner's reasons. Shown as "recorded with the run".
- "record"     what the plan record (plans.yaml) keeps with the run: the mounts and services since 2.1.19.
- "round_file" an SSH run group's own result file (results/<run id>.json): elbencho rounds, fio runs, vperfcheck runs.
- "journal"    the command log (results/.command-log.jsonl, since 2.1.14; about 20 MB plus one older file), matched
               by the plan's name and the run's time window.
- "run_log"    the plan's own log lines (cool-down, settle wait).
When a phase was not kept, the phase says so in `note` and the run lists it in `missing` - nothing is made up.

assemble() is pure: it gets the plan, its runs and loaders for the files, the journal and the snapshots, so the tests
can feed it fixtures. main.py wires it to the open site's results folder.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import fio as fiom

SNAP_DIR = "plan-runs"          # results/plan-runs/<plan run id>.json (Logs never lists or cleans this folder)
LIST_OUT = 4000                 # characters of each output in the page's list (full text on demand)
SNAP_OUT_TOTAL = 20_000_000     # characters of output a snapshot keeps in all (then each output is clipped)
SNAP_ROWS = 6000                # command log rows a snapshot keeps at most
SNAP_LOG = 50_000               # log lines a snapshot keeps at most
JOURNAL_FILES = (".command-log.1.jsonl", ".command-log.jsonl")
GAP_S = 20                      # set-up rows of one kind more than this apart are separate phases
PROTOS = {"nfs3": "NFSv3", "nfs4": "NFSv4", "s3": "S3"}
AREAS = {"read_tp": "Read throughput", "write_tp": "Write throughput", "read_iops": "Read IOPS", "write_iops": "Write IOPS"}
UNITS = {"read_tp": "GB/s", "write_tp": "GB/s", "read_iops": "IOPS", "write_iops": "IOPS"}
PLAN_GROUPS = ("workbench", "fio", "fio-cleanup", "vperfcheck", "vperfcheck-cleanup")

# command log rows that only watch a round (live figures, CPU, port counters): hidden from the phase lists
NOISE_RE = re.compile(r"workbench-live\.csv|head -1 /proc/stat|/sys/class/net/|/sys/class/infiniband|port_(?:xmit|rcv)_data")
CLEANUP_RE = re.compile(r"\bumount\b|elbencho --quit|rm -f \S*workbench\.hosts|nothing to restore|\brmdir\b|"
                        r"delete the \S+ files|rm -rf ")
SERVICE_RE = re.compile(r"elbencho --service|cat > \S*workbench\.hosts|workbench\.hosts\"?\s*$")
MOUNT_RE = re.compile(r"(?:^|[\s;&(])mount\s+(?:-t\s|-o\s)|^mkdir -p /\S+$|\bfindmnt\b|is not mounted\"?; exit 1; \}; mkdir|"
                      r"^create /|^mountpoint -q /\S+$")
RA_RE = re.compile(r"read_ahead_kb")
RA_SET_RE = re.compile(r"echo\s+(\d+)\s*>\s*/sys/class/bdi/\$DEV/read_ahead_kb")
VPC_SETUP_RE = re.compile(r"vperfcheck|command -v (?:jq|aws)|ssh -n -o BatchMode|ssh-keygen|authorized_keys")
COOL_RE = re.compile(r"^Cool-down (\d+) s(?: \((.*)\))?")
SETTLE_START_RE = re.compile(r"^Waiting for the cluster to settle")
SETTLED_RE = re.compile(r"^Cluster settled: waited (\d+) s")
FIO_RUN_RE = re.compile(r"\(run (\d+) of (\d+)\)")
STAMP_RE = re.compile(r"^(\d{8}-\d{6})-(.+)$")

SOURCE_LABEL = {"snapshot": "recorded with the run", "record": "recorded with the run", "round_file": "round file",
                "run_file": "run file", "journal": "command log", "run_log": "run log", "none": "not kept"}


# ---------------------------------------------------------------- small helpers

def ts(v: Any) -> float | None:
    """ISO time (with +0800 or +08:00), epoch seconds or None -> epoch seconds."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("Z", "+00:00")
    if re.search(r"[+-]\d{4}$", s):
        s = s[:-2] + ":" + s[-2:]
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def _stamp_ts(stem: str) -> float | None:
    m = STAMP_RE.match(stem)
    if not m:
        return None
    try:
        return time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S"))
    except ValueError:
        return None


def noise(r: dict) -> bool:
    """A command that only watches a round (live figures, CPU, port counters), not a step of the test."""
    cmd = r.get("command") or ""
    return "@@PT|" in cmd or (bool(NOISE_RE.search(cmd)) and "@@WB|" not in cmd and len(cmd) < 600)


def _plain(cmd: str) -> str:
    c = (cmd or "").strip()
    return c[5:] if c.startswith("sudo ") else c


def _clip(text: str, n: int = LIST_OUT) -> tuple[str, bool]:
    text = text or ""
    if len(text) <= n:
        return text, False
    half = n // 2
    return text[:half] + f"\n… ({len(text) - n:,} characters not shown here) …\n" + text[-half:], True


def goal_label(r: dict) -> str:
    return r.get("name") or f"{PROTOS.get(r.get('protocol'), r.get('protocol') or '')} {AREAS.get(r.get('area'), '')}".strip()


def _gbs(mib: Any) -> float | None:
    try:
        return round(float(mib) * 1048576 / 1e9, 3)
    except (TypeError, ValueError):
        return None


def source_prefix(plan_name: str) -> str:
    return f"Test plan: {plan_name}"


def _mine(source: str, prefix: str) -> bool:
    return source == prefix or source.startswith(prefix + " · ")


# ---------------------------------------------------------------- reading the command log

def read_journal(results_dir: Path, plan_name: str, t0: float, t1: float, slack: float = 5) -> tuple[list[dict], float | None]:
    """The command log rows of a plan run: its source names the plan and its time is in the run's window. Also the
    time of the oldest row the log still holds (None: no command log). Reads line by line; only lines that name the
    plan are parsed."""
    prefix = source_prefix(plan_name)
    needle = json.dumps(prefix, ensure_ascii=False)[1:-1]
    rows: list[dict] = []
    oldest: float | None = None
    for name in JOURNAL_FILES:
        p = Path(results_dir) / name
        try:
            fh = p.open(encoding="utf-8")
        except OSError:
            continue
        with fh:
            first = True
            for ln in fh:
                if first:
                    first = False
                    try:
                        t = float(json.loads(ln).get("t") or 0)
                        oldest = t if oldest is None else min(oldest, t)
                    except (ValueError, TypeError, AttributeError):
                        pass
                if needle not in ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                t = r.get("t") or 0
                if t0 - slack <= t <= t1 + slack and _mine(str(r.get("source") or ""), prefix):
                    r.pop("_t0", None)
                    rows.append(r)
    rows.sort(key=lambda r: r.get("t") or 0)
    return rows, oldest


def list_plan_files(results_dir: Path, t0: float, t1: float, slack: float = 5) -> list[str]:
    """Result files (run ids) of the plan's own run groups that started in the window (by the name's time stamp)."""
    out = []
    try:
        names = os.listdir(results_dir)
    except OSError:
        return out
    for n in names:
        if not n.endswith(".json") or n.startswith("."):
            continue
        stem = n[:-5]
        m = STAMP_RE.match(stem)
        if not m or m.group(2) not in PLAN_GROUPS:
            continue
        t = _stamp_ts(stem)
        if t is not None and t0 - slack <= t <= t1 + slack:
            out.append(stem)
    return sorted(out)


def load_result_file(results_dir: Path, run_id: str) -> dict | None:
    if not run_id or "/" in run_id or "\\" in run_id or run_id.startswith("."):
        return None
    try:
        return json.loads((Path(results_dir) / f"{run_id}.json").read_text())
    except (OSError, ValueError):
        return None


def snapshot_path(results_dir: Path, run_id: str) -> Path:
    return Path(results_dir) / SNAP_DIR / f"{re.sub(r'[^\w.-]+', '-', run_id)}.json"


def load_snapshot(results_dir: Path, run_id: str) -> dict | None:
    try:
        return json.loads(snapshot_path(results_dir, run_id).read_text())
    except (OSError, ValueError):
        return None


def referenced_files(run: dict) -> set[str]:
    """Every result file (run id) a plan run names: the health check's, each goal's kept round or run, fio's runs."""
    ids: set[str] = set()
    for s in run.get("steps") or []:
        if s.get("run_id"):
            ids.add(str(s["run_id"]))
    for r in run.get("results") or []:
        for k in ("run_id",):
            if r.get(k):
                ids.add(str(r[k]))
        for x in r.get("run_ids") or []:
            if x:
                ids.add(str(x))
    return ids


def kept_files(results_dir: Path, runs: list[dict]) -> set[str]:
    """2.1.26: the result files the Logs clean-up must leave alone: every file a kept plan run refers to, the files
    its snapshot lists and the plan's own run groups in its time window (fio runs, lay-down, clean-up, rounds)."""
    keep: set[str] = set()
    for run in runs:
        keep |= referenced_files(run)
        snap = load_snapshot(results_dir, run.get("run_id") or "")
        if snap:
            keep |= set(snap.get("files") or [])
        a, b = ts(run.get("started")), ts(run.get("finished"))
        if a and b:
            keep |= set(list_plan_files(results_dir, a, b))
    return keep


# ---------------------------------------------------------------- the snapshot saved when a run ends

def save_snapshot(results_dir: Path, plan: dict, run: dict, log_all: list[dict] | None = None,
                  wb: dict | None = None) -> Path | None:
    """Keep what a plan run did, with the run (from 2.1.26 on): its full log, the command log rows of the run (commands
    and outputs; rows that only watch a round are left out), the tuner's rounds and reasons in the run's window, and
    the result files it used. Bounded: at most SNAP_ROWS rows and about 20 MB of output."""
    rid = run.get("run_id")
    if not rid:
        return None
    t0 = ts(run.get("started")) or time.time()
    t1 = ts(run.get("finished")) or time.time()
    rows, _ = read_journal(Path(results_dir), run.get("plan_name") or plan.get("name") or "", t0, t1)
    hidden = sum(1 for r in rows if noise(r))
    rows = [r for r in rows if not noise(r)]
    if len(rows) > SNAP_ROWS:
        hidden += len(rows) - SNAP_ROWS
        rows = rows[:SNAP_ROWS]
    total = 0
    for r in rows:
        out = r.get("output") or ""
        if total + len(out) > SNAP_OUT_TOTAL:
            r["output"], _ = _clip(out, 2000)
        total += len(r.get("output") or "")
    files = referenced_files(run) | {str(r["run_id"]) for r in rows if r.get("run_id")}
    files |= set(list_plan_files(Path(results_dir), t0, t1))
    w_rounds, w_events = [], []
    if wb:
        for x in wb.get("rounds") or []:
            if (x.get("start") or 0) >= t0 - 5 and (x.get("start") or 0) <= t1 + 5:
                w_rounds.append({k: x.get(k) for k in ("n", "proto", "area", "label", "cfg", "command", "start", "end", "value",
                                                       "status", "run_id", "kind", "limit", "lat")})
        for e in wb.get("events") or []:
            if t0 - 5 <= (e.get("t") or 0) <= t1 + 5:
                w_events.append({"t": e.get("t"), "lvl": e.get("lvl"), "msg": e.get("msg")})
    log = list(log_all if log_all is not None else run.get("log") or [])[-SNAP_LOG:]
    doc = {"version": 1, "saved_at": time.time(), "run_id": rid, "plan_id": run.get("plan_id"),
           "plan_name": run.get("plan_name"), "tool": run.get("tool"), "started": run.get("started"),
           "finished": run.get("finished"), "status": run.get("status"), "log": log, "journal": rows,
           "journal_hidden": hidden, "rounds": w_rounds, "events": w_events, "files": sorted(files),
           "plan_settings": {k: (plan.get("settings") or {}).get(k) for k in ("clients", "cooldown", "round_seconds")}}
    p = snapshot_path(Path(results_dir), rid)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False))
    tmp.replace(p)
    return p


# ---------------------------------------------------------------- turning rows and files into phases

def _cmd_row(machine: str, command: str, output: str, exit_code: Any, secs: Any = None, error: str = "",
             ref: dict | None = None, t: float | None = None) -> dict:
    out, cut = _clip(output or "")
    return {"machine": machine or "", "command": command or "", "output": out, "truncated": cut,
            "exit_code": exit_code, "secs": secs, "error": error or "", "ref": ref, "t": t}


def _row_cmd(r: dict, src: str) -> dict:
    return _cmd_row(r.get("client") or "", r.get("command") or "", r.get("output") or "", r.get("exit"),
                    r.get("secs"), r.get("error") or "", {"kind": src, "id": r.get("id"), "t": r.get("t")}, r.get("t"))


def _file_cmds(f: dict) -> list[dict]:
    out = []
    for c in f.get("clients") or []:
        for i, x in enumerate(c.get("commands") or []):
            out.append(_cmd_row(c.get("client") or "", x.get("command") or "", x.get("output") or "", x.get("exit_code"),
                                x.get("duration_s"), x.get("error") or "",
                                {"kind": "file", "file": f.get("run_id"), "client": c.get("client"), "i": i},
                                ts(x.get("started_at"))))
        if not c.get("commands") and c.get("error"):
            out.append(_cmd_row(c.get("client") or "", "", "", None, None, c.get("error"), None, None))
    return out


def _status_of(cmds: list[dict]) -> str:
    """failed when the last command on any machine failed (an earlier failed check that the next command recovers
    from is not a failure)."""
    last: dict[str, dict] = {}
    for c in cmds:
        if c.get("exit_code") is None and not c.get("error"):
            continue
        last[c.get("machine") or ""] = c
    bad = [c for c in last.values() if (c.get("exit_code") not in (0, None)) or (c.get("error") and c.get("exit_code") is None)]
    return "failed" if bad else "ok"


def _fail_line(cmds: list[dict]) -> tuple[str, str]:
    for c in reversed(cmds):
        if c.get("exit_code") not in (0, None) or c.get("error"):
            msg = (c.get("error") or "").strip() or next((ln.strip() for ln in reversed((c.get("output") or "").splitlines())
                                                         if ln.strip()), "") or f"exit {c.get('exit_code')}"
            return c.get("machine") or "", msg[:400]
    return "", ""


def _classify(r: dict) -> str:
    cmd = _plain(r.get("command") or "")
    src = str(r.get("source") or "")
    if "environment check" in src or "site checks" in src:
        return "env_check"
    if CLEANUP_RE.search(cmd):
        return "cleanup"
    if SERVICE_RE.search(cmd):
        return "services"
    if RA_RE.search(cmd):
        return "readahead"
    if MOUNT_RE.search(cmd):
        return "mount"
    if "vperfcheck/results/" in cmd:
        return "vpc_collect"
    if VPC_SETUP_RE.search(cmd):
        return "vpc_setup"
    if "@@WB|" in cmd:
        return "setup"
    return ""


def _proto_of(r: dict) -> str | None:
    st = r.get("stage") or {}
    for k, v in PROTOS.items():
        if st.get("protocol") == v:
            return k
    cmd = r.get("command") or ""
    m = re.search(r"vers=(\d)", cmd)
    if m:
        return "nfs4" if m.group(1) == "4" else "nfs3"
    if re.search(r"vast-bench-nfs4|/nfs4\b", cmd):
        return "nfs4"
    if re.search(r"vast-bench-nfs3|/nfs3\b", cmd):
        return "nfs3"
    return None


def _file_value(f: dict, area: str, profile: str | None = None) -> float | None:
    if not f:
        return None
    if (f.get("group") or "").startswith("fio") or any(x.get("fio") for c in f.get("clients") or [] for x in c.get("commands") or []):
        try:
            v = fiom.goal_figure(area, f.get("clients") or [], len(f.get("clients") or []), 0).get("value")
            if v is not None:
                return v
        except Exception:  # noqa: BLE001
            pass
    op = "READ" if area.startswith("read") else "WRITE"
    rows = f.get("summary") or []
    if profile and any(x.get("profile") for x in rows):
        rows = [x for x in rows if x.get("profile") == profile] or rows
    row = next((x for x in rows if x.get("operation") == op), rows[-1] if rows else None)
    if not row:
        return None
    tot = row.get("totals_last_done") or {}
    if area.endswith("iops"):
        return tot.get("IOPS")
    return _gbs(tot.get("Throughput MiB/s"))


def _phase(key: str, name: str, **kw: Any) -> dict:
    p = {"key": key, "name": name, "detail": "", "status": "ok", "started": None, "finished": None, "secs": None,
         "machines": 0, "source": "none", "note": "", "commands": [], "items": [], "proto": None, "goal_id": None,
         "hidden": 0}
    p.update(kw)
    return p


def _finish(p: dict) -> dict:
    cmds = p["commands"] + [c for it in p["items"] for c in it.get("commands") or []]
    tt = [c["t"] for c in cmds if c.get("t")]
    if tt and not p.get("started"):
        p["started"] = min(tt)
    if tt and not p.get("finished"):
        end = [c["t"] + float(c.get("secs") or 0) for c in cmds if c.get("t")]
        p["finished"] = max(end)
    if p.get("started") and p.get("finished") and p["secs"] is None:
        p["secs"] = round(max(0.0, p["finished"] - p["started"]), 1)
    if not p.get("machines"):
        p["machines"] = len({c["machine"] for c in cmds if c.get("machine")})
    return p


def _cfg_text(c: dict | None) -> str:
    if not c:
        return ""
    bits = []
    if c.get("threads") is not None:
        bits.append(f"{c['threads']} threads")
    if c.get("block"):
        bits.append(f"block {c['block']}")
    if c.get("iodepth") is not None:
        bits.append(f"depth {c['iodepth']}")
    return ", ".join(bits)


def _mount_detail(cmds: list[dict]) -> str:
    for c in cmds:
        m = re.search(r"mount\s+-t\s+nfs\s+-o\s+(\S+)\s+\S+\s+(\S+)", c.get("command") or "")
        if m:
            opts = m.group(1)
            bits = [m.group(2)]
            if "proto=rdma" in opts:
                bits.append("RDMA")
            nc = re.search(r"nconnect=(\d+)", opts)
            if nc:
                bits.append(f"{nc.group(1)} connections")
            return " · ".join(bits)
    return ""


def _cleanup_detail(cmds: list[dict]) -> str:
    text = " ".join(c.get("command") or "" for c in cmds)
    bits = []
    if re.search(r"delete the \S+ files|rm -rf ", text):
        bits.append("test files deleted")
    if re.search(r"\bumount\b", text):
        bits.append("unmounted")
    if "nothing to restore" in text or re.search(r"read_ahead_kb", text):
        bits.append("read-ahead put back")
    if "elbencho --quit" in text:
        bits.append("elbencho service stopped")
    return ", ".join(bits)


# ---------------------------------------------------------------- one run

def run_phases(run: dict, *, load_file: Callable[[str], dict | None], journal: tuple[list[dict], float | None] | None,
               snapshot: dict | None, file_ids: list[str] | None = None, wb_live: dict | None = None,
               best_goals: dict | None = None) -> dict:
    """The phases of one plan run, in the order they ran. journal: (rows, oldest row time) or None when there is no
    command log; snapshot: the run's saved record or None; file_ids: more result files in the run's window."""
    tool = run.get("tool") or ""
    t0, t1 = ts(run.get("started")), ts(run.get("finished"))
    missing: list[str] = []
    notes: list[str] = list(run.get("notes") or [])
    # ---- command log rows: from the snapshot, else the command log
    if snapshot and snapshot.get("journal") is not None:
        rows, jsrc, hidden = list(snapshot.get("journal") or []), "snapshot", int(snapshot.get("journal_hidden") or 0)
    else:
        rows, oldest = journal if journal else ([], None)
        jsrc, hidden = "journal", sum(1 for r in rows if noise(r))
        rows = [r for r in rows if not noise(r)]
        if not rows:
            if journal is None or oldest is None:
                missing.append("There is no command log on this site, so set-up and clean-up commands (mount, read-ahead, "
                               "services) are not kept for this run.")
            elif t1 and oldest > t1:
                missing.append("The command log no longer holds this run (it keeps about 20 MB and one older file): "
                               "set-up and clean-up commands are not kept.")
            else:
                missing.append("This run is older than the command log (2.1.14), or the log holds nothing for it: "
                               "set-up and clean-up commands were not recorded.")
    # ---- result files
    ids = set(referenced_files(run)) | {str(r["run_id"]) for r in rows if r.get("run_id")} | set(file_ids or [])
    if snapshot:
        ids |= set(snapshot.get("files") or [])
    files: dict[str, dict] = {}
    gone: set[str] = set()
    for rid in sorted(ids):
        f = load_file(rid)
        if f is None:
            gone.add(rid)
            continue
        g = f.get("group") or (STAMP_RE.match(rid).group(2) if STAMP_RE.match(rid) else "")
        if g and g not in PLAN_GROUPS and rid not in referenced_files(run):
            continue
        files[rid] = f
    loose = [r for r in rows if not r.get("run_id")]
    by_group_rows: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("run_id"):
            by_group_rows.setdefault(str(r["run_id"]), []).append(r)

    phases: list[dict] = []
    log = list((snapshot or {}).get("log") or run.get("log") or [])

    # ---- the plan's steps before the goals
    for s in run.get("steps") or []:
        if s.get("key") == "env_check":
            mine = [r for r in loose if _classify(r) == "env_check"]
            p = _phase("env_check", "Environment check", detail=s.get("detail") or "", status=s.get("status") or "ok",
                       source=jsrc if mine else "run_log", commands=[_row_cmd(r, jsrc) for r in mine])
            if not mine:
                p["note"] = "The checks' commands are not kept for this run; the result line is from the run log."
                p["started"] = t0
            phases.append(_finish(p))
        elif s.get("key") == "vperfcheck":
            f = files.get(str(s.get("run_id") or ""))
            p = _phase("vperfcheck", "VAST health check (vperfcheck)", detail=s.get("detail") or "",
                       status=s.get("status") or "ok", source="round_file" if f else "run_log",
                       commands=_file_cmds(f) if f else [], file=s.get("run_id"))
            if f:
                p["started"], p["finished"] = ts(f.get("started_at")), ts(f.get("finished_at"))
            elif s.get("run_id"):
                p["note"] = "Its result file is no longer kept: a clean-up on Logs removed it."
            if not p.get("started"):
                p["started"] = (t0 or 0) + 0.1
            phases.append(_finish(p))

    # ---- loose command log rows grouped by kind (and protocol)
    groups: dict[tuple, list[dict]] = {}
    other: list[dict] = []
    # 2.1.26: commands the plan ran inside one of its own steps (vperfcheck's set-up and clean-up) carry the step's
    # name in their source, so they group under that step, with the name Live run gave it
    stepnames = {str(s.get("name")): str(s.get("key")) for s in run.get("steps") or []
                 if str(s.get("key") or "").startswith("vpc_") or s.get("key") == "vperfcheck"}
    for r in loose:
        sfx = str(r.get("source") or "").split(" · ", 1)
        k = (stepnames.get(sfx[1]) if len(sfx) == 2 else None) or _classify(r)
        if k == "env_check":
            continue
        if not k:
            other.append(r)
            continue
        proto = _proto_of(r) if k in ("mount", "readahead", "cleanup") else None
        groups.setdefault((k, proto), []).append(r)
    names = {"services": "Start the elbencho service", "mount": "Mount", "readahead": "Read-ahead",
             "cleanup": "Clean up and put the machines back", "vpc_setup": "Get vperfcheck ready",
             "vpc_collect": "Collect the vperfcheck results",
             "setup": "Look at the machines"}
    names.update({k: n for n, k in stepnames.items()})
    # the same kind of step done again later (a remount for the spread comparison, the clean-up of each protocol)
    # is a phase of its own, at its own time
    clusters: list[tuple[tuple, list[dict]]] = []
    for key, rs in groups.items():
        rs = sorted(rs, key=lambda r: r.get("t") or 0)
        cur = [rs[0]]
        for r in rs[1:]:
            prev = cur[-1]
            if (r.get("t") or 0) - ((prev.get("t") or 0) + float(prev.get("secs") or 0)) > GAP_S \
                    and not str(key[0]).startswith("vpc_"):     # a step of the run is one phase, however long
                clusters.append((key, cur))
                cur = []
            cur.append(r)
        clusters.append((key, cur))
    for (k, proto), rs in clusters:
        cmds = [_row_cmd(r, jsrc) for r in rs]
        p = _phase(k, names.get(k, k), proto=proto, source=jsrc, commands=cmds)
        if k == "mount":
            p["detail"] = _mount_detail(cmds)
            if not any(re.search(r"(?:^|[\s;&(])mount\s+-", c["command"]) for c in cmds):
                p["name"] = "Check the folder"
        elif k == "readahead":
            m = next((RA_SET_RE.search(c["command"]) for c in cmds if RA_SET_RE.search(c["command"])), None)
            p["detail"] = f"{m.group(1)} KB" if m else ""
        elif k == "services":
            m = next((re.search(r"--port (\d+)", c["command"]) for c in cmds if re.search(r"--port (\d+)", c["command"])), None)
            p["detail"] = f"port {m.group(1)}" if m else ""
        elif k == "cleanup":
            p["detail"] = _cleanup_detail(cmds)
        p["status"] = _status_of(cmds)
        phases.append(_finish(p))

    # ---- mounts and services from the plan record (2.1.19+) when the logs hold none
    have = {(p["key"], p.get("proto")) for p in phases}
    for r in run.get("results") or []:
        mts = r.get("mounts") or {}
        if mts and not any(k in ("mount", "vpc_mount") for k, _ in have) and r.get("protocol") in ("nfs3", "nfs4"):
            cmds = [_cmd_row(m, (v or {}).get("command") or "", "", None) for m, v in mts.items() if (v or {}).get("command")]
            if cmds:
                p = _phase("mount", "Mount", proto=r["protocol"], source="record", commands=cmds,
                           detail=_mount_detail(cmds), note="The command is recorded with the run; its output is not kept.")
                p["started"] = ts(r.get("started")) or t0
                phases.append(_finish(p))
                ra = {m: (v or {}).get("read_ahead_kb") for m, v in mts.items() if (v or {}).get("read_ahead_kb")}
                if ra and not any(k == "readahead" for k, _ in have):
                    p2 = _phase("readahead", "Read-ahead", proto=r["protocol"], source="record",
                                detail=f"{next(iter(ra.values()))} KB on {len(ra)} machine(s)", machines=len(ra),
                                note="Recorded with the run; the command's output is not kept.")
                    p2["started"] = p["started"]
                    phases.append(p2)
                have |= {("mount", r["protocol"]), ("readahead", r["protocol"])}
        su = r.get("setup") or {}
        if su.get("port") and not any(k == "services" for k, _ in have):
            p = _phase("services", "Start the elbencho service", source="record", detail=f"port {su['port']}",
                       machines=len(su.get("machines") or su.get("hosts") or []),
                       note="Recorded with the run; the commands' output is not kept.")
            p["started"] = (t0 or 0) + 0.5
            phases.append(p)
            have.add(("services", None))

    # ---- result files: dataset writes, fio lay-down, clean-up runs, rounds and runs of each goal
    used: set[str] = set()
    goal_items: dict[str, list[dict]] = {}
    results = run.get("results") or []

    def goal_for(f: dict, rid: str) -> dict | None:
        for r in results:
            if rid in (r.get("run_ids") or []) or rid == r.get("run_id"):
                return r
        wbk = f.get("workbench") or {}
        if wbk.get("area") and wbk.get("area") != "dataset":
            return next((r for r in results if r.get("protocol") == wbk.get("proto") and r.get("area") == wbk.get("area")), None)
        lab = f.get("label") or ""
        return next((r for r in results if r.get("name") and f" {r['name']} (run " in f" {lab}"), None)

    for rid in sorted(files, key=lambda x: (ts(files[x].get("started_at")) or 0, x)):
        f = files[rid]
        g = f.get("group") or ""
        lab = f.get("label") or ""
        wbk = f.get("workbench") or {}
        if rid in {str(s.get("run_id")) for s in run.get("steps") or [] if s.get("run_id")}:
            continue
        cmds = _file_cmds(f)
        st = "ok" if f.get("status") == "done" else ("stopped" if f.get("status") == "stopped" else "failed")
        if wbk.get("area") == "dataset" or "dataset (write)" in lab:
            p = _phase("dataset", "Write the read files", proto=wbk.get("proto") or f.get("protocol"), source="round_file",
                       commands=cmds, status=st, file=rid)
            p["started"], p["finished"] = ts(f.get("started_at")), ts(f.get("finished_at"))
            phases.append(_finish(p))
        elif "lay down" in lab:
            p = _phase("laydown", "Lay down the read files", source="run_file", commands=cmds, status=st, file=rid,
                       detail="fio writes them once")
            p["started"], p["finished"] = ts(f.get("started_at")), ts(f.get("finished_at"))
            phases.append(_finish(p))
        elif g.endswith("-cleanup") or "delete the test files" in lab:
            p = _phase("cleanup_files", "Delete the test files", source="run_file", commands=cmds, status=st, file=rid)
            p["started"], p["finished"] = ts(f.get("started_at")), ts(f.get("finished_at"))
            phases.append(_finish(p))
        else:
            r = goal_for(f, rid)
            if r is None:
                p = _phase("other", lab or rid, source="round_file", commands=cmds, status=st, file=rid)
                p["started"], p["finished"] = ts(f.get("started_at")), ts(f.get("finished_at"))
                phases.append(_finish(p))
                continue
            item = {"file": rid, "commands": cmds, "status": st, "started": ts(f.get("started_at")),
                    "finished": ts(f.get("finished_at")), "value": _file_value(f, r.get("area") or "", r.get("profile")),
                    "source": "run_file" if tool != "elbencho" else "round_file", "why": []}
            if wbk:
                item.update(kind="round", n=wbk.get("round"), cfg=wbk.get("cfg"), label=wbk.get("label") or lab,
                            round_kind=wbk.get("kind") or "", name=f"Round {wbk.get('round')}",
                            detail=_cfg_text(wbk.get("cfg")))
            elif tool == "vperfcheck" or g == "vperfcheck":
                item.update(kind="profile", name=r.get("profile") or lab, label=lab)
            else:
                m = FIO_RUN_RE.search(lab)
                item.update(kind="run", n=int(m.group(1)) if m else None, of=int(m.group(2)) if m else None,
                            name=f"Run {m.group(1)} of {m.group(2)}" if m else lab, label=lab)
            goal_items.setdefault(r["goal_id"], []).append(item)
        used.add(rid)

    # ---- group rows whose result file is gone: their commands from the command log
    for rid, rs in by_group_rows.items():
        if rid in files or rid in {str(s.get("run_id")) for s in run.get("steps") or []}:
            continue
        seen, cmds = set(), []
        for r in rs:
            k = (r.get("client"), _plain(r.get("command") or ""))
            if k in seen:
                continue
            seen.add(k)
            cmds.append(_row_cmd(r, jsrc))
        src = str(rs[0].get("source") or "")
        lab = src.split("· Run: ", 1)[1] if "· Run: " in src else rid
        stage = rs[0].get("stage") or {}
        r = next((x for x in results if rid in (x.get("run_ids") or []) or rid == x.get("run_id")), None)
        if r is None and stage.get("goal"):
            r = next((x for x in results if AREAS.get(x.get("area")) == stage.get("goal")
                      and PROTOS.get(x.get("protocol")) == stage.get("protocol")), None)
        if r is None and "(run " in lab:
            r = next((x for x in results if x.get("name") and x["name"] in lab), None)
        if r is None:
            key = "dataset" if "dataset" in lab else "laydown" if "lay down" in lab else \
                "cleanup_files" if "delete the" in lab else "other"
            p = _phase(key, {"dataset": "Write the read files", "laydown": "Lay down the read files",
                             "cleanup_files": "Delete the test files"}.get(key, lab), source=jsrc, commands=cmds,
                       status=_status_of(cmds), note="Its result file is no longer kept; the commands come from the "
                                                      "command log (outputs up to 16,000 characters).")
            phases.append(_finish(p))
            continue
        m = FIO_RUN_RE.search(lab)
        item = {"file": rid, "commands": cmds, "status": _status_of(cmds), "source": jsrc, "value": None, "why": [],
                "started": min((c["t"] for c in cmds if c.get("t")), default=None), "finished": None, "label": lab,
                "note": "Its result file is no longer kept; the commands come from the command log."}
        if stage.get("round"):
            item.update(kind="round", n=stage.get("round"), name=f"Round {stage.get('round')}")
        elif m:
            item.update(kind="run", n=int(m.group(1)), of=int(m.group(2)), name=f"Run {m.group(1)} of {m.group(2)}")
        else:
            item.update(kind="profile" if tool == "vperfcheck" else "run", name=lab)
        goal_items.setdefault(r["goal_id"], []).append(item)

    # ---- the tuner's rounds and reasons (snapshot, else the live workbench for the latest run)
    w_rounds = list((snapshot or {}).get("rounds") or [])
    w_events = list((snapshot or {}).get("events") or [])
    wsrc = "snapshot" if (w_rounds or w_events) else None
    if not wsrc and wb_live and t0:
        end = (t1 or time.time()) + 5
        w_rounds = [x for x in wb_live.get("rounds") or [] if t0 - 5 <= (x.get("start") or 0) <= end]
        w_events = [e for e in wb_live.get("events") or [] if t0 - 5 <= (e.get("t") or 0) <= end]
        wsrc = "live" if (w_rounds or w_events) else None
    if tool == "elbencho":
        for x in w_rounds:
            if x.get("area") == "dataset":
                continue
            r = next((y for y in results if y.get("protocol") == x.get("proto") and y.get("area") == x.get("area")), None)
            if not r:
                continue
            items = goal_items.setdefault(r["goal_id"], [])
            it = next((i for i in items if i.get("n") == x.get("n") or (x.get("run_id") and i.get("file") == x.get("run_id"))), None)
            if it is None:
                it = {"kind": "round", "n": x.get("n"), "name": f"Round {x.get('n')}", "file": x.get("run_id"),
                      "commands": [_cmd_row("", x.get("command") or "", "", None)] if x.get("command") else [],
                      "status": "ok" if x.get("status") in ("done", None) else x.get("status"), "source": "snapshot",
                      "started": x.get("start"), "finished": x.get("end"), "value": x.get("value"), "why": [],
                      "note": "no longer kept: the round's file was removed by a clean-up on Logs (its command is "
                              "recorded with the run)."}
                items.append(it)
            it.setdefault("cfg", x.get("cfg"))
            it["detail"] = it.get("detail") or _cfg_text(x.get("cfg"))
            if it.get("value") is None:
                it["value"] = x.get("value")
            it["round_kind"] = it.get("round_kind") or x.get("kind") or ""
            it["limit"] = x.get("limit") or ""
        rounds_sorted = sorted([x for x in w_rounds if x.get("start")], key=lambda x: x["start"])
        for e in w_events:
            if e.get("lvl") != "why" and not str(e.get("msg") or "").startswith("Why"):
                continue
            prev = [x for x in rounds_sorted if x["start"] <= (e.get("t") or 0)]
            if not prev:
                continue
            x = prev[-1]
            r = next((y for y in results if y.get("protocol") == x.get("proto") and y.get("area") == x.get("area")), None)
            if not r:
                continue
            it = next((i for i in goal_items.get(r["goal_id"], []) if i.get("n") == x.get("n")), None)
            if it is not None:
                it.setdefault("why", []).append(re.sub(r"^Why\s*·\s*", "", str(e.get("msg") or "")))
        log = log + [{"t": e.get("t"), "msg": e.get("msg")} for e in w_events if e.get("lvl") != "why"]
        if not wsrc and any(r.get("status") == "done" for r in results):
            missing.append("Why the tuner kept these settings: kept only for the latest elbencho run, until the app "
                           "restarts (saved with the run from 2.1.26 on).")

    # ---- each goal: its rounds, timed runs or profile run
    for r in results:
        items = goal_items.get(r.get("goal_id"), [])
        items.sort(key=lambda i: (i.get("n") if i.get("n") is not None else 1e9, i.get("started") or 0))
        kept_n = r.get("kept_round")
        for it in items:
            if tool == "elbencho":
                it["kept"] = bool(kept_n is not None and it.get("n") == kept_n) or \
                    (kept_n is None and bool(it.get("file")) and it.get("file") == r.get("run_id"))
                it["same"] = bool(not it["kept"] and r.get("settings") and it.get("cfg") == r.get("settings")
                                  and it.get("status") == "ok")
            else:
                it["kept"] = bool(it.get("file") and it.get("file") == r.get("run_id") and tool == "vperfcheck")
            it["items"] = []
            it["machines"] = len({c["machine"] for c in it.get("commands") or [] if c.get("machine")})
            if it.get("started") and it.get("finished"):
                it["secs"] = round(it["finished"] - it["started"], 1)
        st = r.get("status")
        status = {"done": "ok" if r.get("reached") or not r.get("target") else "warn", "failed": "failed",
                  "stopped": "stopped", "running": "stopped"}.get(st, "not_started" if not items else "stopped")
        if st == "skipped" and items:
            status = "stopped"
        src = items[0]["source"] if items else ("record" if r.get("command") else "none")
        p = _phase("goal", goal_label(r), goal_id=r.get("goal_id"), proto=r.get("protocol"), area=r.get("area"),
                   status=status, source=src, items=items, value=r.get("value"), target=r.get("target"),
                   unit=r.get("unit") or UNITS.get(r.get("area"), ""), minutes=r.get("minutes"), tool=tool,
                   error=r.get("error") or "", profile=r.get("profile"))
        if items:
            p["started"] = min((i["started"] for i in items if i.get("started")), default=ts(r.get("started")))
            p["finished"] = max((i.get("finished") or i.get("started") or 0 for i in items), default=None) or None
        else:
            p["started"] = ts((r.get("window") or [None])[0]) or ts(r.get("started"))
            p["finished"] = ts((r.get("window") or [None, None])[1]) or ts(r.get("finished"))
        if not items and st == "done":
            if r.get("command"):
                p["commands"] = [_cmd_row("", r["command"], "", None)]
            p["note"] = ("no longer kept: the round files of this goal were removed by a clean-up on Logs. The kept "
                         "command is recorded with the run; its output is not." if r.get("command") else
                         "no longer kept: the result files of this goal were removed by a clean-up on Logs.")
        if best_goals is not None and (r.get("protocol"), r.get("area")) in best_goals and \
                best_goals[(r.get("protocol"), r.get("area"))] != run.get("run_id"):
            p["other_best"] = best_goals[(r.get("protocol"), r.get("area"))]
        phases.append(_finish(p))

    # ---- vperfcheck's result reading belongs to the profile run it reads
    coll = [p for p in phases if p["key"] == "vpc_collect"]
    its = sorted([(i.get("started") or 0, i) for p in phases if p["key"] == "goal" for i in p.get("items") or []
                  if i.get("started")], key=lambda x: x[0])
    for cp in coll:
        left = []
        for c in cp["commands"]:
            prev = [i for s0, i in its if s0 <= (c.get("t") or 0)]
            if prev:
                prev[-1]["commands"].append(c)
            else:
                left.append(c)
        if left:
            cp["commands"] = left
            cp["started"] = cp["finished"] = cp["secs"] = None
            _finish(cp)
        else:
            phases.remove(cp)

    # ---- cool-down and settle wait from the run log
    settle_at = None
    for ln in log:
        msg, t = str(ln.get("msg") or ""), ts(ln.get("t"))
        m = COOL_RE.match(msg)
        if m and t:
            p = _phase("cool", "Cool-down", detail=f"{m.group(1)} s" + (f" ({m.group(2)})" if m.group(2) else ""),
                       source="run_log", started=t, finished=t + int(m.group(1)), secs=float(m.group(1)))
            phases.append(p)
        elif SETTLE_START_RE.match(msg) and t:
            settle_at = t
        elif SETTLED_RE.match(msg) and t:
            w = int(SETTLED_RE.match(msg).group(1))
            p = _phase("settle", "Settle wait", detail=msg.split(";")[0].replace("Cluster settled: ", ""),
                       source="run_log", started=settle_at or t - w, finished=t, secs=float(w))
            phases.append(p)
            settle_at = None
    if tool == "elbencho" and not wsrc and not any(p["key"] in ("cool", "settle") for p in phases):
        missing.append("Cool-down and settle wait are not in this run's log (the tuner kept them in its own log; saved "
                       "with the run from 2.1.26 on).")

    # ---- whatever is left of the command log rows: by time, set-up before the goals, else clean-up
    if other:
        goal_start = min((p["started"] for p in phases if p["key"] == "goal" and p.get("started")), default=None)
        before = [r for r in other if goal_start is None or (r.get("t") or 0) < goal_start]
        after = [r for r in other if r not in before]
        for key, rs in (("setup", before), ("other_after", after)):
            if rs:
                cmds = [_row_cmd(r, jsrc) for r in rs]
                p = _phase(key, "Look at the machines" if key == "setup" else "Other commands", source=jsrc,
                           commands=cmds, status=_status_of(cmds))
                phases.append(_finish(p))

    # ---- 2.1.26: one phase per step of the run: a run group of a step (its result file) joins the step's phase
    for vp in [p for p in phases if str(p["key"]).startswith("vpc_")]:
        same = [p for p in phases if p is not vp and p["key"] != "goal" and p.get("name") == vp.get("name")]
        for o in same:
            vp["commands"] = sorted((vp.get("commands") or []) + (o.get("commands") or []), key=lambda c: c.get("t") or 0)
            phases.remove(o)
        if same:
            vp["status"] = _status_of(vp["commands"])
            vp["started"] = min((c["t"] for c in vp["commands"] if c.get("t")), default=vp.get("started"))
            vp["machines"] = len({c.get("machine") for c in vp["commands"]}) or vp.get("machines")

    # ---- order: by start time; goals that never started go before the clean-up
    first_clean = min((p["started"] for p in phases if p["key"] in ("cleanup", "cleanup_files") and p.get("started")),
                      default=None)
    big = 1e18

    def order(p: dict) -> tuple:
        s = p.get("started")
        if s is None:
            s = (first_clean - 0.001) if (p["key"] == "goal" and first_clean) else big
        return (s,)
    phases.sort(key=order)
    hid = hidden
    for p in phases:
        p["source_label"] = SOURCE_LABEL.get(p["source"], p["source"])
        for it in p.get("items") or []:
            it["source_label"] = SOURCE_LABEL.get(it.get("source"), it.get("source"))

    # ---- what went wrong, or when it stopped
    fail = None
    if run.get("status") == "failed":
        fp = next((p for p in phases if p["status"] == "failed" and p["key"] not in ("cleanup", "other_after")), None)
        if fp is None:
            fp = next((p for p in phases for it in p.get("items") or [] if it.get("status") == "failed"), None)
        machine, msg = ("", "")
        if fp:
            cmds = fp["commands"] + [c for it in fp.get("items") or [] for c in it.get("commands") or []]
            machine, msg = _fail_line(cmds)
            fp["failing"] = True
        fail = {"phase": fp["name"] if fp else "", "key": fp["key"] if fp else "", "proto": fp.get("proto") if fp else None,
                "machine": machine, "message": msg or run.get("error") or "", "error": run.get("error") or "",
                "measured": any(r.get("status") == "done" for r in results)}
    stop = None
    if run.get("status") == "stopped":
        at = next((ts(ln.get("t")) for ln in log if str(ln.get("msg") or "").startswith("Stop pressed")), None) or t1
        during, item = None, None
        for p in phases:
            if p.get("started") and at and p["started"] <= at and p["key"] not in ("cleanup", "cleanup_files", "other_after"):
                during = p
        if during:
            its = [i for i in during.get("items") or [] if i.get("started") and i["started"] <= (at or 0)]
            item = its[-1] if its else None
            if item and item.get("status") == "ok" and during["key"] == "goal":
                pass
        stop = {"at": at, "phase": during["name"] if during else "", "key": during["key"] if during else "",
                "proto": during.get("proto") if during else None, "item": item.get("name") if item else "",
                "measured": [goal_label(r) for r in results if r.get("status") == "done"],
                "not_finished": [goal_label(r) for r in results if r.get("status") != "done"]}
    gone_used = sorted(x for x in gone if x)
    if gone_used:
        missing.append("Some result files of this run are no longer kept (removed by a clean-up on Logs before "
                       "2.1.26): their output is not kept.")
    return {"run_id": run.get("run_id"), "started": run.get("started"), "finished": run.get("finished"),
            "status": run.get("status"), "tool": tool, "error": run.get("error") or "", "phases": phases,
            "missing": missing, "notes": notes, "fail": fail, "stop": stop, "hidden": hid,
            "kept": "snapshot" if snapshot else ("journal" if rows else "files" if files else "record"),
            "goals": [r.get("goal_id") for r in results]}


# ---------------------------------------------------------------- a plan: picker, best per goal, parts

def _met(run: dict) -> tuple[int, int]:
    res = run.get("results") or []
    return sum(1 for r in res if r.get("reached")), len(res)


def _done(r: dict) -> bool:
    return r.get("status") == "done" and r.get("value") is not None


def best_per_goal(runs: list[dict]) -> dict[tuple, tuple[dict, dict]]:
    """For each protocol and area of the plan: the run with the highest steady figure."""
    top: dict[tuple, tuple[dict, dict]] = {}
    for run in runs:
        for r in run.get("results") or []:
            if not _done(r):
                continue
            k = (r.get("protocol"), r.get("area"))
            try:
                if k not in top or float(r["value"]) > float(top[k][1]["value"]):
                    top[k] = (run, r)
            except (TypeError, ValueError):
                continue
    return top


def picker(runs: list[dict]) -> list[dict]:
    out = []
    for run in sorted(runs, key=lambda x: ts(x.get("started")) or 0, reverse=True):
        m, n = _met(run)
        out.append({"run_id": run.get("run_id"), "started": run.get("started"), "finished": run.get("finished"),
                    "status": run.get("status"), "tool": run.get("tool"), "met": m, "total": n,
                    "figures": [{"name": goal_label(r), "area": r.get("area"), "value": r.get("value"),
                                 "unit": r.get("unit") or UNITS.get(r.get("area"), ""), "reached": r.get("reached")}
                                for r in run.get("results") or [] if _done(r)]})
    return out


def _best_row(run: dict, r: dict) -> dict:
    return {"goal_id": r.get("goal_id"), "name": goal_label(r), "protocol": r.get("protocol"), "area": r.get("area"),
            "unit": r.get("unit") or UNITS.get(r.get("area"), ""), "value": r.get("value"), "target": r.get("target"),
            "reached": r.get("reached"), "status": r.get("status"), "steady_rounds": r.get("steady_rounds"),
            "spread_pct": r.get("spread_pct"), "best_single": r.get("best"), "consistent": r.get("consistent"),
            "repeat": r.get("repeat"), "tool": run.get("tool"), "run_id": run.get("run_id"),
            "run_started": run.get("started"), "error": r.get("error") or "", "minutes": r.get("minutes"),
            "limit": r.get("limit") or "", "profile": r.get("profile"), "lat": r.get("lat"), "lat_ms": r.get("lat_ms")}


def assemble(plan: dict, runs: list[dict], pick: str = "", *, load_file: Callable[[str], dict | None],
             read_journal: Callable[[dict], tuple[list[dict], float | None] | None],
             load_snapshot: Callable[[str], dict | None], list_files: Callable[[dict], list[str]] | None = None,
             wb_live: dict | None = None, mask: Callable[[str], str] | None = None) -> dict:
    """The Results page for one plan. pick: "" or "best" (the best run of each goal), or a run id.
    read_journal(run) -> (rows, oldest) or None; list_files(run) -> run ids of result files in the run's window."""
    runs = [r for r in runs if r.get("run_id")]
    by_id = {r["run_id"]: r for r in runs}
    newest = max(runs, key=lambda x: ts(x.get("started")) or 0, default=None)
    top = best_per_goal(runs)
    pk = pick if pick in by_id else "best"
    if pk == "best":
        if top:
            use = {}
            for k, (run, _r) in top.items():
                use.setdefault(run["run_id"], []).append(k)
            part_runs = sorted(use, key=lambda rid: ts(by_id[rid].get("started")) or 0)
            best = [_best_row(by_id[top[k][0]["run_id"]], top[k][1]) for k in _goal_order(plan, top)]
        else:
            part_runs = [newest["run_id"]] if newest else []
            best = [_best_row(newest, r) for r in (newest or {}).get("results") or []] if newest else []
    else:
        part_runs = [pk]
        best = [_best_row(by_id[pk], r) for r in by_id[pk].get("results") or []]
    best_goals = {k: v[0]["run_id"] for k, v in top.items()} if pk == "best" and len(part_runs) > 1 else None
    # goals not measured in any run still show (from the newest run), so a goal never drops out of the table
    if pk == "best" and newest:
        have = {(b["protocol"], b["area"]) for b in best}
        for r in newest.get("results") or []:
            if (r.get("protocol"), r.get("area")) not in have:
                best.append(_best_row(newest, r))
    parts = []
    for rid in part_runs:
        run = by_id[rid]
        j = read_journal(run)
        snap = load_snapshot(rid)
        part = run_phases(run, load_file=load_file, journal=j, snapshot=snap,
                          file_ids=list_files(run) if list_files else None,
                          wb_live=wb_live if newest and rid == newest["run_id"] else None, best_goals=best_goals)
        if best_goals:
            part["best_for"] = [goal_label(r) for r in run.get("results") or []
                                if best_goals.get((r.get("protocol"), r.get("area"))) == rid]
        parts.append(part)
    met = sum(1 for b in best if b.get("reached"))
    out = {"plan": {"id": plan.get("id"), "name": plan.get("name"), "tool": plan.get("tool"),
                    "deleted": bool(plan.get("deleted")), "clients": (plan.get("settings") or {}).get("clients") or []},
           "pick": pk, "runs": picker(runs), "best": best, "met": met, "total": len(best), "parts": parts,
           "split": len(parts) > 1, "best_runs": part_runs if pk == "best" else [pk]}
    if mask:
        _mask_all(out, mask)
    return out


def _goal_order(plan: dict, top: dict) -> list[tuple]:
    order = [(g.get("protocol"), g.get("area")) for g in plan.get("goals") or []]
    ks = [k for k in order if k in top]
    return ks + [k for k in top if k not in ks]


def _mask_all(node: Any, mask: Callable[[str], str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, str) and k in ("command", "output", "error", "message", "detail", "label"):
                node[k] = mask(v)
            else:
                _mask_all(v, mask)
    elif isinstance(node, list):
        for x in node:
            _mask_all(x, mask)


# ---------------------------------------------------------------- full output and the download

def full_output(ref: dict, *, load_file: Callable[[str], dict | None], snapshot: dict | None,
                journal_rows: Callable[[float], list[dict]] | None) -> str | None:
    """The whole output of one command, by the ref the page got with it."""
    kind = ref.get("kind")
    if kind == "file":
        f = load_file(str(ref.get("file") or ""))
        if not f:
            return None
        for c in f.get("clients") or []:
            if c.get("client") == ref.get("client"):
                try:
                    return (c.get("commands") or [])[int(ref.get("i") or 0)].get("output") or ""
                except (IndexError, ValueError, TypeError):
                    return None
        return None
    if kind in ("snapshot", "journal"):
        rid = ref.get("id")
        pool = (snapshot or {}).get("journal") or [] if kind == "snapshot" else (journal_rows(float(ref.get("t") or 0)) if journal_rows else [])
        row = next((r for r in pool if r.get("id") == rid), None)
        return (row.get("output") or "") if row else None
    return None


def as_text(page: dict) -> str:
    """The page as plain text: every phase, its commands and their output (for the zip)."""
    L = [f"Test plan: {page['plan'].get('name')} ({page['plan'].get('tool')})", ""]
    L.append("Best result per goal")
    for b in page.get("best") or []:
        L.append(f"  {b['name']}: {b.get('value')} {b.get('unit')} (target {b.get('target')}) "
                 f"{'met' if b.get('reached') else 'below' if b.get('status') == 'done' else b.get('status')}"
                 f" - run {b.get('run_id')}")
    for part in page.get("parts") or []:
        L += ["", "=" * 100, f"Run {part['run_id']}  status={part['status']}  started={part['started']}  "
                             f"finished={part['finished']}", "=" * 100]
        if part.get("fail"):
            f = part["fail"]
            L.append(f"Failed at: {f.get('phase')} on {f.get('machine') or '?'}: {f.get('message')}")
        if part.get("stop"):
            L.append(f"Stopped during: {part['stop'].get('phase')} {part['stop'].get('item') or ''}")
        for m in part.get("missing") or []:
            L.append(f"Not kept: {m}")
        for i, p in enumerate(part.get("phases") or [], 1):
            L += ["", f"[{i}] {p['name']}{' ' + PROTOS.get(p.get('proto'), '') if p.get('proto') else ''} - {p['status']}"
                      f" - {p.get('detail') or ''} ({p.get('source_label')})"]
            if p.get("note"):
                L.append(f"    {p['note']}")
            blocks = [(None, p.get("commands") or [])] + [(it, it.get("commands") or []) for it in p.get("items") or []]
            for it, cmds in blocks:
                if it is not None:
                    L.append(f"  - {it.get('name')} {it.get('detail') or ''} value={it.get('value')}"
                             f"{' (kept)' if it.get('kept') else ''}")
                    for w in it.get("why") or []:
                        L.append(f"      why: {w}")
                for c in cmds:
                    L.append(f"    [{c.get('machine') or '-'}] $ {c.get('command')}")
                    L.append(f"      exit={c.get('exit_code')} secs={c.get('secs')}")
                    for ln in (c.get("output") or "").splitlines():
                        L.append("      " + ln)
    return "\n".join(L) + "\n"
