"""Test plans (v2): each site keeps several named plans; a plan is a list of goals plus the steps around them.

A plan:
  {id, name, note, tool: "elbencho" | "fio", steps: {env_check: bool, vperfcheck: bool},
   goals: [{id, name, protocol: nfs3|nfs4|s3, area: read_tp|write_tp|read_iops|write_iops, target, minutes}],
   settings: {clients: [names], round_seconds, cooldown: {...}, nfs3: {path, read_ahead_kb, nconnect, spread},
              nfs4: {...}, s3: {bucket}},
   created, updated, runs: [plan run, newest last]}

Running a plan (PlanRunner): 1. environment check (the workbench's check), 2. vperfcheck (VAST's health check),
3. the goals: elbencho goals go to the Auto Performance Workbench with per-protocol goals (target and time per goal);
fio goals run as fixed fio runs on the site's mounts, one goal after another. Each goal's result is the steady
figure (the median of the rounds with the best settings) next to the best single round.
"""
from __future__ import annotations

import asyncio
import copy
import re
import secrets
import statistics
import time
from pathlib import Path
from typing import Any, Callable

import yaml

from . import fio as fiom
from . import workbench as wbm

AREAS = wbm.AREAS
PROTOS = wbm.PROTOS
TOOLS = ("elbencho", "fio")
MAX_RUNS_KEPT = 20
NAME_RE = re.compile(r"^[^\x00-\x1f<>]{1,80}$")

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
        errs.append("Tool: elbencho or fio")
    p["tool"] = tool
    st = raw.get("steps") or {}
    p["steps"] = {"env_check": bool(st.get("env_check", True)), "vperfcheck": bool(st.get("vperfcheck", False))}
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
        if proto == "s3" and area == "write_iops":
            errs.append(f"{where}: S3 write IOPS is not tested (small-object PUTs need their own dataset)")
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
    clients = [str(c) for c in dict.fromkeys(s.get("clients") or []) if str(c).strip()]
    out_s: dict[str, Any] = {"clients": clients}
    try:
        out_s["round_seconds"] = _num(s.get("round_seconds", 60), "Round length (s)", 15, 3600, True)
    except ValueError as e:
        errs.append(str(e))
        out_s["round_seconds"] = 60
    cd = dict(wbm.DEFAULTS["cooldown"])
    cd.update({k: v for k, v in (s.get("cooldown") or {}).items() if k in cd})
    out_s["cooldown"] = cd
    for proto in ("nfs3", "nfs4"):
        d = dict(wbm.DEFAULTS["protocols"][proto])
        d.update({k: v for k, v in (s.get(proto) or {}).items() if k in ("path", "read_ahead_kb", "nconnect", "spread")})
        out_s[proto] = {k: d[k] for k in ("path", "read_ahead_kb", "nconnect", "spread")}
    out_s["s3"] = {"bucket": str((s.get("s3") or {}).get("bucket") or "")}
    p["settings"] = out_s
    if errs:
        raise ValueError("\n".join(errs))
    return p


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
            c.update({k: v for k, v in (s.get(proto) or {}).items() if k in ("path", "read_ahead_kb", "nconnect", "spread")})
        else:
            c["bucket"] = (s.get("s3") or {}).get("bucket", "")
        c["goals"] = {g["area"]: {"target": g["target"], "minutes": g["minutes"]} for g in gs}
        raw["protocols"][proto] = c
    return raw


def steady(rounds: list[dict], proto: str, area: str, best_cfg: dict | None) -> dict:
    """The steady figure: the median of the finished rounds that used the best settings (2 or more), and their count."""
    vals = [r["value"] for r in rounds if r.get("proto") == proto and r.get("area") == area and r.get("value") is not None
            and r.get("status", "done") == "done" and (best_cfg is None or r.get("cfg") == best_cfg)]
    if not vals:
        return {"value": None, "n": 0}
    return {"value": round(statistics.median(vals), 3 if unit(area) != "IOPS" else 0), "n": len(vals),
            "spread_pct": round((max(vals) - min(vals)) / max(vals) * 100, 1) if len(vals) > 1 and max(vals) else 0.0}


class PlanStore:
    """plans.yaml in the site folder."""

    def __init__(self, site: Path):
        self.path = site / "plans.yaml"

    def load(self) -> list[dict]:
        try:
            data = yaml.safe_load(self.path.read_text()) or {}
        except FileNotFoundError:
            return []
        plans = data.get("plans") if isinstance(data, dict) else None
        return [p for p in plans or [] if isinstance(p, dict) and p.get("id")]

    def save(self, plans: list[dict]) -> None:
        tmp = self.path.with_suffix(".yaml.tmp")
        tmp.write_text("# VAST Test Bench test plans for this site (version 2). Edit in the app.\n"
                       + yaml.safe_dump({"plans": plans}, sort_keys=False, allow_unicode=True))
        tmp.replace(self.path)

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.load() if p["id"] == pid), None)

    def upsert(self, plan: dict) -> dict:
        plans = self.load()
        old = next((p for p in plans if p["id"] == plan.get("id")), None)
        if old:
            plan = {**old, **plan, "id": old["id"], "created": old.get("created"), "updated": now_iso(),
                    "runs": old.get("runs") or []}
            plans = [plan if p["id"] == old["id"] else p for p in plans]
        else:
            plan = {**plan, "id": secrets.token_hex(5), "created": now_iso(), "updated": now_iso(), "runs": []}
            plans.append(plan)
        self.save(plans)
        return plan

    def delete(self, pid: str) -> bool:
        plans = self.load()
        keep = [p for p in plans if p["id"] != pid]
        if len(keep) == len(plans):
            return False
        self.save(keep)
        return True

    def put_run(self, pid: str, run: dict) -> None:
        plans = self.load()
        for p in plans:
            if p["id"] == pid:
                runs = [r for r in p.get("runs") or [] if r.get("run_id") != run["run_id"]] + [run]
                p["runs"] = runs[-MAX_RUNS_KEPT:]
        self.save(plans)


class PlanRunner:
    """Runs one plan at a time for the open site. deps (from main.py):
    wb() -> Workbench; store() -> PlanStore; start_group(group, session_ids) -> run; runs() -> {run_id: run};
    vperfcheck(coordinator_sid, host_sids) -> awaitable run; sessions_for(names) -> (sessions, missing)."""

    def __init__(self, deps: dict[str, Callable]):
        self.d = deps
        self.run: dict | None = None
        self.task: asyncio.Task | None = None
        self._stop = False

    @property
    def active(self) -> bool:
        return bool(self.task and not self.task.done())

    def view(self) -> dict | None:
        return copy.deepcopy(self.run) if self.run else None

    def start(self, plan: dict, only: list[str] | None = None) -> dict:
        if self.active:
            raise RuntimeError("A test plan is running - stop it first")
        wb = self.d["wb"]()
        if wb.active:
            raise RuntimeError("The workbench is running a test - wait for it or stop it first")
        if not plan["settings"].get("clients"):
            raise RuntimeError("Pick the client machines for this plan first (Plan settings)")
        goals = [g for g in plan["goals"] if not only or g["id"] in only]
        if not goals:
            raise RuntimeError("No goals to run")
        steps = []
        if plan["steps"].get("env_check"):
            steps.append({"key": "env_check", "name": "Environment check", "status": "pending", "detail": ""})
        if plan["steps"].get("vperfcheck"):
            steps.append({"key": "vperfcheck", "name": "VAST health check (vperfcheck)", "status": "pending", "detail": ""})
        steps.append({"key": "goals", "name": f"Goals with {plan['tool']}", "status": "pending", "detail": ""})
        self.run = {"run_id": time.strftime("%Y%m%d-%H%M%S") + "-plan", "plan_id": plan["id"], "plan_name": plan["name"],
                    "tool": plan["tool"], "status": "running", "started": now_iso(), "finished": None, "steps": steps,
                    "results": [{"goal_id": g["id"], "name": g["name"], "protocol": g["protocol"], "area": g["area"],
                                 "target": g["target"], "unit": unit(g["area"]), "minutes": g["minutes"], "status": "pending",
                                 "value": None, "best": None, "reached": None} for g in goals],
                    "error": "", "log": []}
        self._stop = False
        self.task = asyncio.create_task(self._flow(plan, goals))
        return self.view()

    async def stop(self) -> None:
        self._stop = True
        wb = self.d["wb"]()
        if wb.active:
            await wb.stop()

    def _say(self, msg: str) -> None:
        """A line for the live run screen (kept short: the last 300 lines)."""
        log = self.run.setdefault("log", [])
        log.append({"t": now_iso(), "msg": msg})
        del log[:-300]

    def _step(self, key: str, status: str, detail: str = "") -> None:
        for s in self.run["steps"]:
            if s["key"] == key:
                if s["status"] != status or (detail and detail != s["detail"]):
                    self._say(f"{s['name']}: {status}" + (f" - {detail}" if detail else ""))
                s["status"], s["detail"] = status, detail or s["detail"]

    async def _wait(self, cond: Callable[[], bool], timeout: float = 24 * 3600) -> None:
        end = time.time() + timeout
        while not cond() and time.time() < end:
            await asyncio.sleep(1)

    async def _flow(self, plan: dict, goals: list[dict]) -> None:
        wb = self.d["wb"]()
        try:
            sub = {**plan, "goals": goals}
            raw = workbench_settings(sub)
            if plan["tool"] == "fio":       # the check still needs one protocol and area to look at
                raw["protocols"]["s3"]["enabled"] = False
            settings = wbm.validate(raw)
            if plan["steps"].get("env_check"):
                self._step("env_check", "running")
                wb.make_plan(settings)
                wb.start_check()
                await self._wait(lambda: wb.phase not in ("checking",))
                fails = [c for c in wb.checks if c["status"] == "fail"]
                warns = [c for c in wb.checks if c["status"] == "warn"]
                if fails or wb.phase == "check_failed":
                    self._step("env_check", "failed", f"{len(fails)} problem(s) to fix: "
                               + "; ".join(f"{c['item']}: {c['detail']}" for c in fails[:3]))
                    raise RuntimeError("The environment check found problems - fix them, then run the plan again")
                self._step("env_check", "warn" if warns else "ok",
                           f"{len(wb.checks)} checks, {len(warns)} warning(s)" if wb.checks else "passed")
            if self._stop:
                raise asyncio.CancelledError
            if plan["steps"].get("vperfcheck"):
                self._step("vperfcheck", "running")
                sessions, missing = self.d["sessions_for"](plan["settings"]["clients"])
                if missing or not sessions:
                    self._step("vperfcheck", "failed", f"not connected: {', '.join(missing)}")
                    raise RuntimeError(f"Open the consoles of {', '.join(missing)} first")
                r = await self.d["vperfcheck"](sessions[0].id, [x.id for x in sessions])
                rid = r["run_id"]
                self._step("vperfcheck", "running", f"run {rid}")
                await self._wait(lambda: self.d["runs"]().get(rid, {}).get("status") != "running")
                vr = self.d["runs"]().get(rid) or {}
                self._step("vperfcheck", "ok" if vr.get("status") == "done" else "failed",
                           f"{vr.get('status', '?')} · see Results for run {rid}")
                for s in self.run["steps"]:
                    if s["key"] == "vperfcheck":
                        s["run_id"] = rid
            if self._stop:
                raise asyncio.CancelledError
            self._step("goals", "running")
            if plan["tool"] == "elbencho":
                await self._elbencho(settings)
            else:
                await self._fio(plan, goals)
            res = self.run["results"]
            ok = [r for r in res if r["status"] == "done"]
            self._step("goals", "ok" if len(ok) == len(res) else "warn" if ok else "failed",
                       f"{len(ok)} of {len(res)} goal(s) measured, {sum(1 for r in res if r.get('reached'))} reached")
            if not ok and not self._stop:
                first = next((r.get("error") for r in res if r.get("error")), "")
                raise RuntimeError("No goal could be measured" + (f": {first}" if first else ""))
            self.run["status"] = "stopped" if self._stop else "done"
        except asyncio.CancelledError:
            self.run["status"] = "stopped"
        except Exception as e:  # noqa: BLE001
            self.run["status"] = "failed"
            self.run["error"] = str(e) if isinstance(e, (RuntimeError, ValueError)) else f"{type(e).__name__}: {e}"
            for s in self.run["steps"]:
                if s["status"] in ("pending", "running"):
                    s["status"] = "failed" if s["status"] == "running" else "skipped"
        finally:
            self.run["finished"] = now_iso()
            for r in self.run["results"]:
                if r["status"] in ("pending", "running"):
                    r["status"] = "skipped" if self.run["status"] != "done" else r["status"]
            try:
                self.d["store"]().put_run(plan["id"], self.run)
            except Exception:  # noqa: BLE001 - the run stays in memory
                pass

    async def _elbencho(self, settings: dict) -> None:
        wb = self.d["wb"]()
        wb.rounds, wb.results = [], {}
        wb.make_plan(settings)
        wb.start()
        for r in self.run["results"]:
            r["status"] = "running"
        while wb.active:
            self._collect(wb)
            await asyncio.sleep(2)
        self._collect(wb, final=True)
        if wb.phase == "failed":
            raise RuntimeError(f"The test failed: {wb.error}")

    def _collect(self, wb: Any, final: bool = False) -> None:
        for r in self.run["results"]:
            res = (wb.results.get(r["protocol"]) or {}).get(r["area"])
            if not res:
                if final:
                    r["status"] = "skipped"
                continue
            best = res.get("best") or {}
            st = steady(wb.rounds, r["protocol"], r["area"], best.get("cfg"))
            r.update(best=best.get("value"), value=st["value"] if st["n"] >= 2 else best.get("value"),
                     steady_rounds=st["n"], spread_pct=st.get("spread_pct"), rounds=res.get("rounds"),
                     settings=best.get("cfg"), command=best.get("command"), limit=res.get("limit") or "",
                     run_id=best.get("run_id"))
            r["reached"] = bool(r["value"] is not None and r["target"] and r["value"] >= float(r["target"]))
            if final:
                r["status"] = "done" if r["value"] is not None else "skipped"

    async def _fio(self, plan: dict, goals: list[dict]) -> None:
        sessions, missing = self.d["sessions_for"](plan["settings"]["clients"])
        if missing or not sessions:
            raise RuntimeError(f"Open the consoles of {', '.join(missing) or 'the clients'} first (Machines and software)")
        for g in goals:
            if self._stop:
                break
            r = next(x for x in self.run["results"] if x["goal_id"] == g["id"])
            r["status"] = "running"
            self._say(f"fio: {g['name']} for {g['minutes']} min on {len(sessions)} machine(s)")
            section = "mount" if g["protocol"] == "nfs3" else "mount_nfs4"
            mp = self.d["mount_point"](section) if "mount_point" in self.d else ""
            mp = mp or "${" + section + ".mount_point}"
            folder = f"{mp}/vast-bench-fio/${{client.name}}"
            check = {"run": f'mountpoint -q "{mp}" || {{ echo "{mp} is not mounted - mount it in Network and mounts"; exit 1; }}',
                     "display": f"check that {mp} is mounted"}
            cmds = [check, {"run": fiom.command(g["area"], folder, g["minutes"]), "display": f"fio: {g['name']}"}]
            if g["area"].startswith("read"):
                # read goals need data first: a short write lays it down (not counted)
                lay = fiom.command("write_tp" if g["area"] == "read_tp" else "write_tp", folder, 1)
                cmds.insert(1, {"run": lay, "display": "fio: lay down the data to read"})
            cmds.append({"run": fiom.cleanup_command(folder), "display": "fio: delete the test files"})
            group = {"id": "fio", "label": f"fio {g['name']}", "parse": "fio", "commands": cmds,
                     "delay_between_commands_seconds": 0, "command_timeout_seconds": int(g["minutes"] * 60) + 900}
            run = self.d["start_group"](group, [x.id for x in sessions])
            rid = run["run_id"]
            r["run_id"] = rid
            await self._wait(lambda: self.d["runs"]().get(rid, {}).get("status") == "running" and not self._stop, 0)
            await self._wait(lambda: self.d["runs"]().get(rid, {}).get("status") != "running")
            done = self.d["runs"]().get(rid) or {}
            # the goal's figure: the timed fio (the second-to-last command's result per client, summed)
            total = 0.0
            got = False
            lats = []
            for c in done.get("clients") or []:
                res = [x.get("fio") for x in c.get("commands") or [] if x.get("fio")]
                if res:
                    v = fiom.value(g["area"], res[-1])
                    if v is not None:
                        total += v
                        got = True
                    lat = res[-1].get(("read" if g["area"].startswith("read") else "write") + "_lat_ms")
                    if lat is not None:
                        lats.append(lat)
            if lats:
                r["lat_ms"] = round(sum(lats) / len(lats), 3)
            if not got:
                errs = [x.get("error") or (x.get("output") or "")[-200:] for c in done.get("clients") or []
                        for x in c.get("commands") or [] if x.get("error") or x.get("exit_code") not in (0, None)]
                r["error"] = (errs[0] if errs else done.get("error") or "no fio result").strip()
            r.update(value=round(total, 3 if unit(g["area"]) != "IOPS" else 0) if got else None, best=None,
                     command=fiom.command(g["area"], folder, g["minutes"]),
                     status="done" if got and done.get("status") == "done" else "failed")
            r["reached"] = bool(got and r["target"] and r["value"] >= float(r["target"]))
            self._say(f"fio: {g['name']} " + (f"measured {r['value']} {unit(g['area'])}" + (" - target reached" if r["reached"] else " - below target")
                                              if got else f"gave no figure: {r.get('error', '')}"))
