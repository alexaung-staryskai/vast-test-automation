"""Runbook of a test plan run (2.1.19): the steps that gave the best read and the best write, to repeat them by hand.

"Best" is the goal's steady figure: the median of the rounds at the settings the tuner kept (what the report uses).
The best single round is shown for information only. The commands are the ones that ran:

- runs from 2.1.19 keep each machine's mount command, its read-ahead, the elbencho services (port and hostsfile) and
  the dataset write with the kept round;
- older runs (2.1.14 to 2.1.18) get them from the site's command log (every command the app ran on a machine, with
  its time), between the run's start and the kept round;
- anything neither has is written as "not recorded" - never rebuilt from today's settings.

Secrets are never written: S3 keys become placeholders, and the command log already masks passwords.
"""
from __future__ import annotations

import re
import shlex
from datetime import datetime
from typing import Any, Callable, Iterable

PROTOS = {"nfs3": "NFSv3", "nfs4": "NFSv4", "s3": "S3"}
AREAS = {"write_tp": "write throughput", "read_tp": "read throughput", "write_iops": "write IOPS",
         "read_iops": "read IOPS"}
ORDER = ("write_tp", "read_tp", "write_iops", "read_iops")
HOSTS = "$HOME/.vast-test-bench/workbench.hosts"
DATA_DIR = "vast-bench-{proto}"

RA_RE = re.compile(r"echo\s+(\d+)\s*>\s*/sys/class/bdi/\$DEV/read_ahead_kb")
MOUNT_RE = re.compile(r"(?:^|[\s;&(])(?:sudo\s+)?mount\s+(?:-t\s+nfs|-o\s)")
SERVICE_RE = re.compile(r"elbencho\s+--service\s+--port\s+(\d+)")
S3_NOTE_RE = re.compile(r"\s+\(S3 keys [^)]*\)\s*$")
SECRET_RES = [
    (re.compile(r"\b(AWS_SECRET_ACCESS_KEY|AWS_ACCESS_KEY_ID|AWS_SESSION_TOKEN)=(?!'<)(\S+)"), r"\1='<hidden>'"),
    (re.compile(r"(--s3(?:key|secret|sessiontoken))(\s+|=)(?!'<)(\S+)"), r"\1\2'<hidden>'"),
    (re.compile(r"\b(password|passwd|secret)=(?!'?<)([^\s,]+)", re.I), r"\1=<hidden>"),
]


def mask(text: str) -> str:
    """Anything that looks like a key or a password becomes <hidden>."""
    out = str(text or "")
    for rx, sub in SECRET_RES:
        out = rx.sub(sub, out)
    return out


def _ts(iso: Any) -> float | None:
    if not iso:
        return None
    if isinstance(iso, (int, float)):
        return float(iso)
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _when(iso: Any) -> str:
    t = _ts(iso)
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "unknown time"


def _num(v: Any, d: int = 1) -> str:
    try:
        return f"{float(v):,.{d}f}"
    except (TypeError, ValueError):
        return "-"


def fig(area: str, v: Any) -> str:
    if v is None:
        return "-"
    return f"{_num(v, 0)} IOPS" if area.endswith("iops") else f"{_num(v, 1)} GB/s"


def cfg_words(c: dict | None) -> str:
    if not c:
        return "not recorded"
    out = []
    if c.get("threads") is not None:
        out.append(f"{c['threads']} threads per machine")
    if c.get("block"):
        out.append(f"block size {c['block']}")
    if c.get("iodepth") is not None:
        out.append(f"queue depth {c['iodepth']}")
    if c.get("direct") is not None:
        out.append("direct I/O" if c["direct"] else "buffered I/O")
    if c.get("rand") is not None:
        out.append("random offsets" if c["rand"] else "sequential")
    return ", ".join(out) or "not recorded"


def _proto_of(cmd: str) -> str | None:
    if re.search(r"-t\s+nfs4\b|\bvers=4", cmd):
        return "nfs4"
    if re.search(r"\b(?:nfs)?vers=3\b", cmd):
        return "nfs3"
    return None


def _mount_path(cmd: str) -> str:
    """The mount point: the mount command's last word."""
    try:
        words = shlex.split(cmd)
    except ValueError:
        words = cmd.split()
    return words[-1] if words and words[-1].startswith("/") else ""


def _plain(cmd: str) -> str:
    """A command as a person types it, with sudo (mounting needs root)."""
    cmd = mask(cmd).strip()
    return cmd if not cmd or cmd.startswith("sudo ") else "sudo " + cmd


# ---------------------------------------------------------------- what ran (recorded, or from the command log)

def facts(run: dict, r: dict, log_rows: Iterable[dict], round_file: Callable[[str], dict | None] | None = None,
          hosts: dict | None = None) -> dict:
    """Everything one goal's runbook needs: mounts, read-ahead, services, dataset write, the kept command, and where
    each came from ("recorded", "log" or "")."""
    p, area = r.get("protocol"), r.get("area")
    pname = PROTOS.get(p, p or "")
    out: dict[str, Any] = {"proto": p, "area": area, "machines": [], "mounts": {}, "mount_src": "",
                           "ra": {}, "ra_src": "", "port": None, "hosts": [], "coordinator": "", "setup_src": "",
                           "dataset": mask(r.get("dataset_command") or ""), "dataset_src": "recorded" if r.get("dataset_command") else "",
                           "path": "", "command": mask(r.get("command") or ""), "tool": run.get("tool") or "elbencho"}
    hosts = hosts or {}
    rec = r.get("mounts") or {}
    if rec:
        out["mount_src"] = out["ra_src"] = "recorded"
        for name, m in rec.items():
            out["mounts"][name] = _plain(m.get("command") or "")
            if m.get("read_ahead_kb") is not None:
                out["ra"][name] = int(m["read_ahead_kb"])
            out["path"] = out["path"] or m.get("path") or _mount_path(m.get("command") or "")
            if m.get("host"):
                hosts.setdefault(name, m["host"])
    setup = r.get("setup") or {}
    if setup:
        out.update(port=setup.get("port"), hosts=list(setup.get("hosts") or []), coordinator=setup.get("coordinator") or "",
                   setup_src="recorded")
        for m in setup.get("machines") or []:
            hosts.setdefault(m.get("name"), m.get("host"))

    rows = sorted(log_rows or [], key=lambda x: x.get("t", 0))
    t0 = (_ts(run.get("started")) or 0) - 5
    t_end = _ts(run.get("finished")) or (rows[-1]["t"] + 1 if rows else 0)
    rid = r.get("run_id")
    t_round = next((x["t"] for x in rows if rid and x.get("run_id") == rid), None)
    if t_round is None and rid and round_file:
        f = round_file(rid) or {}
        t_round = _ts(f.get("started_at") or f.get("started"))
    if t_round is None and r.get("window"):
        t_round = _ts(r["window"][0])
    if t_round is None:
        t_round = t_end
    win = [x for x in rows if t0 <= x.get("t", 0) <= t_round + 1 and x.get("exit") in (0, None)]
    nfs_goals = {g.get("protocol") for g in run.get("results") or [] if g.get("protocol") in ("nfs3", "nfs4")}

    def mine(x: dict, cmd: str) -> bool:
        sp = (x.get("stage") or {}).get("protocol")
        if sp:
            return sp == pname
        guess = _proto_of(cmd)
        return guess == p if guess else nfs_goals == {p}

    if p in ("nfs3", "nfs4") and not out["mounts"]:
        for x in win:
            cmd = x.get("command") or ""
            if MOUNT_RE.search(cmd) and "umount" not in cmd and mine(x, cmd) and x.get("client"):
                out["mounts"][x["client"]] = _plain(cmd)
                out["mount_src"] = "log"
                out["path"] = _mount_path(cmd.replace("sudo ", "", 1)) or out["path"]
                if x.get("host"):
                    hosts.setdefault(x["client"], x["host"])
    if p in ("nfs3", "nfs4") and not out["ra"]:
        for x in win:
            m = RA_RE.search(x.get("command") or "")
            if m and x.get("client") and mine(x, x.get("command") or ""):
                out["ra"][x["client"]] = int(m.group(1))
                out["ra_src"] = "log"
    if out["tool"] != "fio" and not out["port"]:
        svc = [x for x in win if SERVICE_RE.search(x.get("command") or "")]
        if svc:
            port = int(SERVICE_RE.search(svc[-1]["command"]).group(1))
            names = list(dict.fromkeys(x.get("client") for x in svc if x.get("client")))
            for x in svc:
                if x.get("host"):
                    hosts.setdefault(x.get("client"), x["host"])
            out.update(port=port, hosts=[f"{hosts.get(n, n)}:{port}" for n in names], setup_src="log")
            coord = next((x.get("client") for x in rows if rid and x.get("run_id") == rid), "")
            out["coordinator"] = coord or (names[0] if names else "")
    if area and area.startswith("read") and not out["dataset"] and out["tool"] != "fio":
        lab = f"Workbench {pname} dataset (write)"
        ds = [x for x in win if lab in (x.get("source") or "") and "elbencho" in (x.get("command") or "")]
        if ds:
            # the round's own result file keeps the command as it ran; the log may have hidden part of it
            f = round_file(ds[-1]["run_id"]) if round_file and ds[-1].get("run_id") else None
            cmds = [c.get("command") for cl in (f or {}).get("clients") or [] for c in cl.get("commands") or [] if c.get("command")]
            out["dataset"], out["dataset_src"] = mask(cmds[0] if cmds else ds[-1]["command"]), "log"
    if p == "s3":
        out["command"] = S3_NOTE_RE.sub("", out["command"])
        out["dataset"] = S3_NOTE_RE.sub("", out["dataset"])
    order = {n: i for i, n in enumerate(run.get("clients") or [])}
    out["mounts"] = dict(sorted(out["mounts"].items(), key=lambda kv: order.get(kv[0], 99)))
    out["ra"] = dict(sorted(out["ra"].items(), key=lambda kv: order.get(kv[0], 99)))
    names = list(out["mounts"])
    machines = list(dict.fromkeys(list(run.get("clients") or []) + names))
    out["machines"] = [{"name": n, "host": hosts.get(n, "")} for n in machines]
    if not out["coordinator"] and machines:
        out["coordinator"] = machines[0]
    if not out["path"] and out["mounts"]:
        out["path"] = _mount_path(next(iter(out["mounts"].values())).replace("sudo ", "", 1))
    return out


# ---------------------------------------------------------------- picking the goals

def done(r: dict) -> bool:
    return r.get("status") == "done" and r.get("value") is not None


def best_per_goal(runs: list[dict]) -> list[tuple[dict, dict]]:
    """Across every run: for each protocol and area, the run with the highest steady figure."""
    top: dict[tuple, tuple[dict, dict]] = {}
    for run in runs:
        for r in run.get("results") or []:
            if not done(r):
                continue
            k = (r.get("protocol"), r.get("area"))
            if k not in top or float(r["value"]) > float(top[k][1]["value"]):
                top[k] = (run, r)
    return _ordered(list(top.values()))


def _ordered(items: list[tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    pos = {p: i for i, p in enumerate(PROTOS)}
    return sorted(items, key=lambda x: (pos.get(x[1].get("protocol"), 9),
                                        ORDER.index(x[1]["area"]) if x[1].get("area") in ORDER else 9))


# ---------------------------------------------------------------- the text

HIDDEN = "********"


def _code(lines: list[str]) -> list[str]:
    out = ["```bash", *lines, "```", ""]
    if any(HIDDEN in ln for ln in lines):
        out += ["> Part of this command was hidden in the app's command log because it matched a saved password, so "
                f"it shows as {HIDDEN}. Put the real text back before you run it.", ""]
    return out


def _same(d: dict) -> bool:
    return len(set(d.values())) <= 1


def _goal_md(k: int, run: dict, r: dict, f: dict) -> list[str]:
    p, area = r["protocol"], r["area"]
    pname, aname = PROTOS.get(p, p), AREAS.get(area, area)
    reading = area.startswith("read")
    tgt = r.get("target")
    state = ("met" if r.get("reached") else "below goal") if tgt else ""
    out = [f"## {k}. {pname} {aname}: {fig(area, r['value'])} (steady figure)", ""]
    facts_l = [f"- **Run:** {run.get('plan_name') or 'test plan'}, started {_when(run.get('started'))} (run {run.get('run_id', '-')})"]
    if tgt:
        pct = float(r["value"]) / float(tgt) * 100 if tgt else 0
        facts_l.append(f"- **Goal:** {fig(area, tgt)}, {state} ({pct:.0f} % of the goal)")
    sr = r.get("steady_rounds")
    spread = f", rounds varied by {_num(r.get('spread_pct'), 1)} %" if r.get("spread_pct") is not None else ""
    if f["tool"] == "fio":
        facts_l.append(f"- **Steady figure:** {fig(area, r['value'])}, the median of {sr or 1} fio run(s) of the same command{spread.replace('rounds', 'runs')}")
    else:
        facts_l.append(f"- **Steady figure:** {fig(area, r['value'])}, the median of {sr or 1} round(s) at the kept settings{spread}")
    if r.get("best") is not None:
        facts_l.append(f"- **Best single {'run' if f['tool'] == 'fio' else 'round'}:** {fig(area, r['best'])} "
                       f"(for information only; one {'run' if f['tool'] == 'fio' else 'round'} can be lucky)")
    if f["tool"] != "fio":
        facts_l.append(f"- **elbencho settings kept:** {cfg_words(r.get('settings'))}")
    who = ", ".join(f"{m['name']}" + (f" ({m['host']})" if m["host"] else "") for m in f["machines"]) or "not recorded"
    facts_l.append(f"- **Machines:** {who}" + (f"; {f['coordinator']} is the coordinator" if f["tool"] != "fio" and f["coordinator"] else ""))
    src = {"recorded": "recorded with this run", "log": "taken from the app's command log for this run (the run is older than 2.1.19)"}
    srcs = {s for s in (f["mount_src"], f["setup_src"]) if s}
    if srcs:
        facts_l.append(f"- **Where the commands come from:** " + "; ".join(sorted({src[s] for s in srcs})))
    out += facts_l + [""]
    step = 0

    def head(text: str) -> None:
        nonlocal step
        step += 1
        out.extend([f"### Step {step}. {text}", ""])

    mp = f["path"]
    if p in ("nfs3", "nfs4"):
        head("Mount the VAST view on each machine")
        if not f["mounts"]:
            out += ["Mount command: **not recorded** for this run. Use the mount command from Network and mounts in "
                    "the app, and check it against the plan before you compare figures.", ""]
        else:
            if mp:
                out += ["Make the mount point first (once per machine):", ""] + _code([f"sudo mkdir -p {shlex.quote(mp)}"])
            if _same(f["mounts"]) and len(f["mounts"]) > 0:
                out += [f"Run on every machine ({', '.join(f['mounts'])}):", ""] + _code([next(iter(f["mounts"].values()))])
            else:
                for name, cmd in f["mounts"].items():
                    out += [f"Run on **{name}** (the machines' commands differ, for example in the address or the "
                            "data ports they use):", ""] + _code([cmd])
            out += ["Check it worked: `findmnt " + (shlex.quote(mp) if mp else "<mount point>") + "` shows the mount with these options.", ""]
        head("Set read-ahead on each machine")
        if not f["ra"]:
            out += ["Read-ahead: **not recorded** for this run (runs before 2.1.19 keep it only in the command log, "
                    "and the log has no entry for this run).", ""]
        else:
            vals = sorted(set(f["ra"].values()))
            mpq = shlex.quote(mp) if mp else "<mount point>"
            for v in vals:
                who = [n for n, x in f["ra"].items() if x == v]
                lead = f"Run on every machine ({', '.join(who)})" if len(vals) == 1 else f"Run on {', '.join(who)}"
                out += [f"{lead}: read-ahead **{v} KB**", ""]
                out += _code([f"sudo bash -c 'DEV=$(mountpoint -d {mpq}) && echo {v} > /sys/class/bdi/$DEV/read_ahead_kb'",
                              f"cat /sys/class/bdi/$(mountpoint -d {mpq})/read_ahead_kb"])
            out += ["The last line prints the read-ahead in KB. It goes back to the system's own value when you "
                    "unmount.", ""]
    if p == "s3":
        head("Give elbencho the S3 keys (on the coordinator)")
        out += ["Use the access key and secret key of the S3 user the app onboarded. They are not written in this "
                "runbook on purpose.", ""]
        out += _code(["export AWS_ACCESS_KEY_ID='<your S3 access key>'", "export AWS_SECRET_ACCESS_KEY='<your S3 secret key>'"])

    if f["tool"] == "fio":
        if reading:
            out += ["fio lays the read files down in the same command (it writes them first when they are missing).", ""]
        head("Run fio on every machine at the same time")
        if not f["command"]:
            out += ["fio command: **not recorded** for this run.", ""]
        else:
            for m in f["machines"] or [{"name": "<machine>"}]:
                out += [f"On **{m['name']}**:", ""] + _code([f["command"].replace("${client.name}", m["name"])])
            out += ["Start them within a second or two of each other: the figure is the sum of every machine.", ""]
    else:
        head("Start the elbencho service on every machine")
        if f["port"]:
            out += _code([f"elbencho --service --port {f['port']}"])
            head(f"List the machines on the coordinator ({f['coordinator'] or 'the first machine'})")
            out += _code(['mkdir -p "$HOME/.vast-test-bench"', f'cat > "{HOSTS}" <<\'EOF\'', *f["hosts"], "EOF"])
        else:
            out += ["Port and hostsfile: **not recorded** for this run. Start `elbencho --service --port <port>` on "
                    "every machine and list them as host:port lines in the hostsfile the command below names.", ""]
        if reading:
            head("Write the files the reads use (on the coordinator, once)")
            if mp and p != "s3":
                d = f"{mp.rstrip('/')}/{DATA_DIR.format(proto=p)}"
                out += _code([f"sudo mkdir -p {shlex.quote(d)} && sudo chmod 0777 {shlex.quote(d)}"])
            if f["dataset"]:
                out += ["This writes the whole dataset once, with no time limit, so it takes a while:", ""] + _code([f["dataset"]])
            else:
                out += ["Dataset write: **not recorded** for this run. Run the write command of this runbook first "
                        "without `--timelimit` and `--infloop`, so every file is written in full.", ""]
            out += ["Wait until the cluster is idle before the read (the app waits about 30 s per TB written, then "
                    "for the cluster's figures to drop).", ""]
        head(f"Run the {aname} test (on the coordinator)")
        if f["command"]:
            out += _code([f["command"]])
            if not area.endswith("iops"):
                mib = float(r["value"]) * 1e9 / 1048576
                out += [f"Expect about **{fig(area, r['value'])}** in total: elbencho shows throughput in MiB/s, so "
                        f"look for about {_num(mib, 0)} MiB/s on the total line.", ""]
            else:
                out += [f"Expect about **{fig(area, r['value'])}** on the total line.", ""]
        else:
            out += ["elbencho command: **not recorded** for this run.", ""]
    if r.get("best_command") and r.get("best_command") != r.get("command") and r.get("best") is not None:
        bc = S3_NOTE_RE.sub("", mask(r["best_command"]))
        out += [f"For information, the best single round ({fig(area, r['best'])}) ran with {cfg_words(r.get('best_cfg'))}:", ""]
        out += _code([bc])
    return out


def _cleanup_md(items: list[tuple[dict, dict, dict]]) -> list[str]:
    out = ["## Clean up when you are done", ""]
    ports = sorted({f["port"] for _, _, f in items if f.get("port")})
    if ports:
        out += ["Stop the elbencho service on every machine:", ""]
        out += _code([f"elbencho --quit --hosts 127.0.0.1:{pt}" for pt in ports])
    paths = sorted({(f["proto"], f["path"]) for _, _, f in items if f.get("path") and f["proto"] in ("nfs3", "nfs4")})
    for proto, mp in paths:
        d = f"{mp.rstrip('/')}/{DATA_DIR.format(proto=proto)}"
        out += [f"When you no longer need the test files ({PROTOS[proto]}), delete them on one machine, then unmount "
                f"on every machine:", ""]
        out += _code([f"rm -rf {shlex.quote(d)}", f"sudo umount {shlex.quote(mp)}"])
    return out


def render(title: str, site: str, items: list[tuple[dict, dict, dict]], missing: list[str], scope: str) -> str:
    """items: (run, goal result, facts). missing: sentences for a read or a write that is not in the runbook."""
    out = [f"# {title}", "",
           f"Site: {site or '-'} · made by VAST Test Bench", "",
           "What **best** means here: each goal's **steady figure**, the median of the rounds at the settings the "
           "tuner kept. That is the figure the report uses and the one to repeat. The best single round is shown "
           "for information only.", ""]
    if scope == "site":
        out += ["Each goal below comes from the run with the highest steady figure for it on this site, so read and "
                "write can come from different runs.", ""]
    out += ["How to use it: go through the steps of a goal in order and paste each box into a terminal on the machine "
            "it names. Commands with `sudo` need an account that may use sudo.", ""]
    if items:
        out += ["| Goal | Steady figure | Best single round | Run |", "|---|---|---|---|"]
        for run, r, _ in items:
            out.append(f"| {PROTOS.get(r['protocol'], r['protocol'])} {AREAS.get(r['area'], r['area'])} | "
                       f"{fig(r['area'], r['value'])} | {fig(r['area'], r.get('best'))} | "
                       f"{run.get('plan_name') or '-'}, {_when(run.get('started'))} |")
        out.append("")
    for m in missing:
        out += [f"> {m}", ""]
    for k, (run, r, f) in enumerate(items, 1):
        out += _goal_md(k, run, r, f)
    if items:
        out += _cleanup_md(items)
    return mask("\n".join(out).rstrip()) + "\n"     # once more over the whole text: no key leaves the app


def missing_lines(chosen: list[dict], all_runs: list[dict]) -> list[str]:
    """When the chosen goals have no read (or no write): say so, and name the best one on the site if there is one."""
    out = []
    best = {(r.get("protocol"), r.get("area")): (run, r) for run, r in best_per_goal(all_runs)}
    for kind, word in (("read", "read"), ("write", "write")):
        if any(r.get("area", "").startswith(kind) for r in chosen):
            continue
        others = [(run, r) for (p, a), (run, r) in best.items() if a and a.startswith(kind)]
        if others:
            run, r = max(others, key=lambda x: float(x[1]["value"]))
            out.append(f"This run has no measured {word} goal. The best {word} on this site is "
                       f"{PROTOS.get(r['protocol'], r['protocol'])} {AREAS.get(r['area'], r['area'])} "
                       f"{fig(r['area'], r['value'])} from {run.get('plan_name') or 'a test plan'} on "
                       f"{_when(run.get('started'))}: export that run's runbook, or use Runbook of the best runs.")
        else:
            out.append(f"This run has no measured {word} goal, and no run on this site has measured one yet.")
    return out
