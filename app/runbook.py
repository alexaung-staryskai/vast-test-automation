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

from . import cmdhelp as ch
from . import testfiles as tf

PROTOS = {"nfs3": "NFSv3", "nfs4": "NFSv4", "s3": "S3"}
AREAS = {"write_tp": "write throughput", "read_tp": "read throughput", "write_iops": "write IOPS",
         "read_iops": "read IOPS"}
ORDER = ("write_tp", "read_tp", "write_iops", "read_iops")
HOSTS = "$HOME/.vast-test-bench/workbench.hosts"
DATA_DIR = tf.S3_PREFIX                     # S3 objects' prefix; NFS test folders come from app/testfiles.py
FILES_RE = re.compile(r"""(?:^|\s)'?(/[^\s'"]+)/[A-Za-z_]*(?:\{1\.\.\d+\}|\d+)'?(?:\s|$)""")
FIO_DIR_RE = re.compile(r"--directory='?(/[^\s']+)/fio-")
VPC_DIR_RE = re.compile(r"--dir '?(/[^\s']+?)/?'?(?:\s|$)")
VPC_ENV_RE = re.compile(r"\. \S*vperfcheck-s3\.env && rm -f \S*vperfcheck-s3\.env && ")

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

TOOLS = ("elbencho", "fio", "vperfcheck")
TOOL_RES = (("vperfcheck", re.compile(r"vperfcheck\.sh")),
            ("fio", re.compile(r"(?:^|[\s;&|(])fio\s+--")),
            ("elbencho", re.compile(r"(?:^|[\s;&|(/])elbencho\s+(?!--service|--quit)")))
BEST_MEANS = {
    "elbencho": "the median of the rounds at the settings the tuner kept",
    "fio": "the median of the timed fio runs of the same command (fio does not tune)",
    "vperfcheck": "the result of one vperfcheck run of VAST's standard profile (vperfcheck does not tune)",
}


def tool_of(cmd: str) -> str | None:
    """2.1.26: which benchmark tool a command runs (None for a mount, a service start and the like)."""
    for name, rx in TOOL_RES:
        if rx.search(cmd or ""):
            return name
    return None


def log_check(tool: str, command: str, r: dict, rows: list[dict]) -> dict:
    """2.1.26: compare the goal's tool and command with the app's command log of the runs that measured it.
    state: ok (the log shows the same tool), mismatch (another tool, or the command is not the run's tool),
    none (the log has no benchmark command for this goal)."""
    ids = {x for x in [r.get("run_id"), *(r.get("run_ids") or [])] if x}
    mine = [x for x in rows if ids and x.get("run_id") in ids]
    if not any(tool_of(x.get("command") or "") for x in mine):
        w = r.get("window") or [r.get("started"), r.get("finished")]
        a, b = _ts(w[0]) if w else None, _ts(w[-1]) if w else None
        if a and b:
            mine = [x for x in rows if a - 1 <= x.get("t", 0) <= b + 1]
    logged = sorted({t for t in (tool_of(x.get("command") or "") for x in mine) if t})
    recorded = tool_of(command)
    out = {"state": "ok", "logged": logged, "recorded": recorded or ""}
    if recorded and recorded != tool:
        out["state"] = "mismatch"
        out["why"] = f"the recorded command runs {recorded}"
    elif logged and tool not in logged:
        out["state"] = "mismatch"
        out["why"] = f"the app's command log shows {' and '.join(logged)} for it"
    elif not logged:
        out["state"] = "none"
    return out


def vpc_hand_command(cmd: str) -> str:
    """A recorded vperfcheck run as a person runs it by hand: the S3 keys come from the export lines (not the app's
    short-lived file), and the test files are laid out first (--prep auto), so the section works on its own."""
    cmd = VPC_ENV_RE.sub("", cmd or "")
    if cmd and "./vperfcheck.sh" in cmd and " --prep " not in cmd:
        cmd = re.sub(r"(--dir \S+)", r"\1 --prep auto", cmd, count=1)
    return cmd


def test_dir(cmd: str, mp: str, proto: str) -> str:
    """The folder the goal's files are in: taken from its recorded command, so an older run keeps its own folder
    (vast-bench-<protocol> before 2.1.23); otherwise where the app puts them today."""
    for rx in (FIO_DIR_RE, VPC_DIR_RE, FILES_RE):
        m = rx.search(cmd or "")
        if m and (not mp or m.group(1).startswith(mp.rstrip("/") + "/")):
            return m.group(1)
    return tf.data_dir(mp, proto) if mp else f"<mount point>/{tf.TEST_DIR}/{proto}"


def _below(mp: str, d: str) -> list[str]:
    """The folders from just below the mount point down to d: each needs to be writable by every user."""
    if not mp or not d.startswith(mp.rstrip("/") + "/"):
        return [d]
    parts = d[len(mp.rstrip("/")) + 1:].split("/")
    return [f"{mp.rstrip('/')}/{'/'.join(parts[:i + 1])}" for i in range(len(parts))]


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
    if out["tool"] == "elbencho" and not out["port"]:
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
    if area and area.startswith("read") and not out["dataset"] and out["tool"] == "elbencho":
        lab = f"Workbench {pname} dataset (write)"
        ds = [x for x in win if lab in (x.get("source") or "") and "elbencho" in (x.get("command") or "")]
        if ds:
            # the round's own result file keeps the command as it ran; the log may have hidden part of it
            f = round_file(ds[-1]["run_id"]) if round_file and ds[-1].get("run_id") else None
            cmds = [c.get("command") for cl in (f or {}).get("clients") or [] for c in cl.get("commands") or [] if c.get("command")]
            out["dataset"], out["dataset_src"] = mask(cmds[0] if cmds else ds[-1]["command"]), "log"
    if out["tool"] == "vperfcheck":
        out["command"] = vpc_hand_command(out["command"])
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
    if p in ("nfs3", "nfs4"):
        out["data_dir"] = test_dir(out["command"] or out["dataset"], out["path"], p)
    out["log_check"] = log_check(out["tool"], out["command"], r, rows)
    return out


# ---------------------------------------------------------------- picking the goals

def done(r: dict) -> bool:
    return r.get("status") == "done" and r.get("value") is not None


def tool(run: dict) -> str:
    return run.get("tool") or "elbencho"


def best_per_goal(runs: list[dict]) -> list[tuple[dict, dict]]:
    """Across every run: for each test tool, protocol and area, the run with the highest steady figure. 2.1.26: per
    tool, so a runbook never mixes an elbencho write with a fio read (each tool keeps its own best read and write)."""
    top: dict[tuple, tuple[dict, dict]] = {}
    for run in runs:
        for r in run.get("results") or []:
            if not done(r):
                continue
            k = (tool(run), r.get("protocol"), r.get("area"))
            if k not in top or float(r["value"]) > float(top[k][1]["value"]):
                top[k] = (run, r)
    return _ordered(list(top.values()))


def _ordered(items: list[tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    pos = {p: i for i, p in enumerate(PROTOS)}
    return sorted(items, key=lambda x: (TOOLS.index(tool(x[0])) if tool(x[0]) in TOOLS else 9,
                                        pos.get(x[1].get("protocol"), 9),
                                        ORDER.index(x[1]["area"]) if x[1].get("area") in ORDER else 9))


# ---------------------------------------------------------------- the text

HIDDEN = "********"


def _code(lines: list[str], rows: list | None = None, intro: str = "") -> list[str]:
    """A box to paste and, under it (2.1.20), a table of what each parameter does (rows from cmdhelp)."""
    out = ["```bash", *lines, "```", ""]
    if rows:
        out += ([intro, ""] if intro else []) + ch.table(rows)
    if any(HIDDEN in ln for ln in lines):
        out += ["> Part of this command was hidden in the app's command log because it matched a saved password, so "
                f"it shows as {HIDDEN}. Put the real text back before you run it.", ""]
    return out


def _same(d: dict) -> bool:
    return len(set(d.values())) <= 1


TUNED = ("-t", "-b", "--iodepth", "--direct", "--rand", "rw", "bs", "iodepth", "numjobs")


def _ctx(r: dict, f: dict) -> dict:
    """What the tables say about where values came from: the tuner, the plan's manual settings, or each machine."""
    mode = r.get("elbencho_mode") or f.get("mode") or ""
    if f["tool"] in ("fio", "vperfcheck"):
        return {"s3": f["proto"] == "s3"}
    note = {"auto": "The tuner picked this value (the settings it kept gave the steady figure).",
            "manual": "From the plan's manual elbencho settings (no tuning)."}.get(
        mode, "Picked by the tuner, or set in the plan's manual elbencho settings.")
    return {"tuned": ("-t", "-b", "--iodepth", "--direct", "--rand"), "tuned_note": note, "s3": f["proto"] == "s3"}


def _mount_opts(cmd: str) -> dict:
    w = ch._words(cmd)
    out = {}
    for i, x in enumerate(w):
        if x == "-o" and i + 1 < len(w):
            for o in w[i + 1].split(","):
                k, _, v = o.partition("=")
                out[k] = v
    rest = [x for i, x in enumerate(w) if not x.startswith("-") and (i == 0 or w[i - 1] not in ("-o", "-t"))
            and x not in ("sudo", "mount")]
    if len(rest) >= 2:
        out["server:/export"] = rest[-2]
    return out


def _per_machine(mounts: dict, ctx: dict) -> list:
    """One table for every machine's mount: the first machine's rows, and the values that differ named per machine."""
    names = list(mounts)
    opts = {n: _mount_opts(c) for n, c in mounts.items()}
    keys = {k for o in opts.values() for k in o}
    differs = {k: "Differs per machine: " + "; ".join(f"{n} = {opts[n].get(k) or '(not set)'}" for n in names) + "."
               for k in keys if len({opts[n].get(k) for n in names}) > 1}
    rows = ch.mount_rows(mounts[names[0]], {**ctx, "differs": {("server" if k == "server:/export" else k): v
                                                               for k, v in differs.items()}})
    return [(pn, "(per machine)" if (pn in differs) else v, m) for pn, v, m in rows]


def _goal_md(k: int, run: dict, r: dict, f: dict) -> list[str]:
    p, area = r["protocol"], r["area"]
    pname, aname = PROTOS.get(p, p), AREAS.get(area, area)
    reading = area.startswith("read")
    tgt = r.get("target")
    state = ("met" if r.get("reached") else "below goal") if tgt else ""
    figword = "result" if f["tool"] == "vperfcheck" else "steady figure"
    out = [f"## {k}. {pname} {aname} with {f['tool']}: {fig(area, r['value'])} ({figword})", ""]
    facts_l = [f"- **Run:** {run.get('plan_name') or 'test plan'}, started {_when(run.get('started'))} (run {run.get('run_id', '-')})",
               f"- **Test tool:** {f['tool']}, as this run used it"]
    if tgt:
        pct = float(r["value"]) / float(tgt) * 100 if tgt else 0
        facts_l.append(f"- **Goal:** {fig(area, tgt)}, {state} ({pct:.0f} % of the goal)")
    sr = r.get("steady_rounds")
    spread = f", rounds varied by {_num(r.get('spread_pct'), 1)} %" if r.get("spread_pct") is not None else ""
    if f["tool"] == "fio":
        facts_l.append(f"- **Steady figure:** {fig(area, r['value'])}, the median of {sr or 1} fio run(s) of the same command{spread.replace('rounds', 'runs')}")
    elif f["tool"] == "vperfcheck":
        facts_l.append(f"- **Result:** {fig(area, r['value'])}, one vperfcheck run of VAST's `{r.get('profile') or 'standard'}` "
                       "profile, the total of all machines")
    else:
        facts_l.append(f"- **Steady figure:** {fig(area, r['value'])}, the median of {sr or 1} round(s) at the kept settings{spread}")
    if r.get("best") is not None:
        facts_l.append(f"- **Best single {'run' if f['tool'] == 'fio' else 'round'}:** {fig(area, r['best'])} "
                       f"(for information only; one {'run' if f['tool'] == 'fio' else 'round'} can be lucky)")
    if f["tool"] == "elbencho":
        facts_l.append(f"- **elbencho settings kept:** {cfg_words(r.get('settings'))}")
    who = ", ".join(f"{m['name']}" + (f" ({m['host']})" if m["host"] else "") for m in f["machines"]) or "not recorded"
    facts_l.append(f"- **Machines:** {who}" + (f"; {f['coordinator']} is the coordinator" if f["tool"] != "fio" and f["coordinator"] else ""))
    src = {"recorded": "recorded with this run", "log": "taken from the app's command log for this run (the run is older than 2.1.19)"}
    srcs = {s for s in (f["mount_src"], f["setup_src"]) if s}
    if srcs:
        facts_l.append(f"- **Where the commands come from:** " + "; ".join(sorted({src[s] for s in srcs})))
    lc = f.get("log_check") or {}
    if lc.get("state") == "ok":
        facts_l.append(f"- **Checked against the app's command log:** it shows {f['tool']} for this goal, the same tool "
                       "as the commands below")
    elif lc.get("state") == "none":
        facts_l.append("- **Checked against the app's command log:** the log has no benchmark command for this goal "
                       "(it may have been cleared), so the tool could not be checked")
    out += facts_l + [""]
    if lc.get("state") == "mismatch":
        out += [f"> **Check before you run this:** this goal was measured with {f['tool']}, but {lc.get('why')}. "
                "The commands below may not be the ones that gave this figure. Compare them with Logs in the app "
                "before you repeat the test.", ""]
    step = 0

    def head(text: str) -> None:
        nonlocal step
        step += 1
        out.extend([f"### Step {step}. {text}", ""])

    ctx = _ctx(r, f)
    mp = f["path"]
    if p in ("nfs3", "nfs4"):
        head("Mount the VAST view on each machine")
        if not f["mounts"]:
            out += ["Mount command: **not recorded** for this run. Use the mount command from Network and mounts in "
                    "the app, and check it against the plan before you compare figures.", ""]
        else:
            if mp:
                c0 = f"sudo mkdir -p {shlex.quote(mp)}"
                out += ["Make the mount point first (once per machine):", ""] + _code([c0], ch.explain(c0))
            if _same(f["mounts"]) and len(f["mounts"]) > 0:
                c1 = next(iter(f["mounts"].values()))
                out += [f"Run on every machine ({', '.join(f['mounts'])}):", ""] + _code([c1], ch.explain(c1, ctx))
            else:
                names = list(f["mounts"])
                for j, (name, cmd) in enumerate(f["mounts"].items()):
                    last = j == len(names) - 1
                    out += [f"Run on **{name}** (the machines' commands differ, for example in the address or the "
                            "data ports they use):", ""] + _code([cmd], _per_machine(f["mounts"], ctx) if last else None,
                                                                 "What the parameters mean (for every machine):")
            out += ["Check it worked: `findmnt " + (shlex.quote(mp) if mp else "<mount point>") + "` shows the mount with these options.", ""]
        head("Make the test folder (on one machine, once)")
        d = f.get("data_dir") or test_dir("", mp, p)
        q = shlex.quote if mp else (lambda x: x)
        c2 = (f"mountpoint {q(mp) if mp else '<mount point>'} && sudo mkdir -p {q(d)} && "
              f"sudo chmod 0777 {' '.join(q(x) for x in _below(mp, d))}")
        out += [f"The test files go in this folder on the VAST view. Make it right after mounting, on any one machine "
                f"(the others see it through the mount), before any {f['tool']} "
                "command. Keeping them in their own folder means the clean-up at the end deletes only this folder, "
                "never the rest of the view.", ""] + _code([c2], ch.explain(c2))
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
                              f"cat /sys/class/bdi/$(mountpoint -d {mpq})/read_ahead_kb"], ch.readahead_rows(mp or "<mount point>", v))
            out += ["The last line prints the read-ahead in KB. It goes back to the system's own value when you "
                    "unmount.", ""]
    if p == "s3":
        head(f"Give {'vperfcheck' if f['tool'] == 'vperfcheck' else 'elbencho'} the S3 keys (on the coordinator)")
        out += ["Use the access key and secret key of the S3 user the app onboarded. They are not written in this "
                "runbook on purpose.", ""]
        ex = ["export AWS_ACCESS_KEY_ID='<your S3 access key>'", "export AWS_SECRET_ACCESS_KEY='<your S3 secret key>'"]
        if f["tool"] == "vperfcheck":
            ex.append("export AWS_ENDPOINT_URL_S3='<the cluster S3 addresses>'")
        out += _code(ex, [row for x in ex for row in ch.explain(x)])
        bk = re.search(r"(?:^|\s)'?([a-z0-9][a-z0-9.-]{1,61}[a-z0-9])/" + re.escape(DATA_DIR.format(proto="s3")) + "/",
                       f["command"] or f["dataset"] or "")
        out += [(f"The bucket `{bk.group(1)}`" if bk else "The bucket") + " must already exist. The app made it when it "
                "set up the site's S3 user; elbencho writes into it but does not make it. The objects go under "
                f"`{DATA_DIR.format(proto='s3')}/` in the bucket, which needs no step of its own.", ""]

    if f["tool"] == "vperfcheck":
        head(f"Check that vperfcheck is ready (on {f['coordinator'] or 'the first machine'})")
        out += ["vperfcheck has to be installed on the shared VAST view (the folder after `cd` below), and this machine "
                "has to sign in to every other machine over SSH with no password, because vperfcheck starts the test "
                "on them itself. In the app, the VAST health check screen does both: Install vperfcheck, then Set up "
                "SSH trust, then Pre-check.", ""]
        head(f"Run vperfcheck (on {f['coordinator'] or 'the first machine'})")
        if not f["command"]:
            out += ["vperfcheck command: **not recorded** for this run.", ""]
        else:
            out += [f"It runs the `{r.get('profile') or 'profile'}` profile on every machine at once and lays the test "
                    "files out first (`--prep auto`), so it takes longer than its `--time`.", ""]
            out += _code([f["command"]], ch.explain(f["command"]))
            if not area.endswith("iops"):
                mib = float(r["value"]) * 1e9 / 1048576
                out += [f"Expect about **{fig(area, r['value'])}** in total: vperfcheck's summary shows throughput in "
                        f"MiB/s, so look for about {_num(mib, 0)} MiB/s.", ""]
            else:
                out += [f"Expect about **{fig(area, r['value'])}** in vperfcheck's summary.", ""]
        return out
    if f["tool"] == "fio":
        if reading:
            out += ["fio lays the read files down in the same command (it writes them first when they are missing).", ""]
        head("Run fio on every machine at the same time")
        if not f["command"]:
            out += ["fio command: **not recorded** for this run.", ""]
        else:
            ms = f["machines"] or [{"name": "<machine>"}]
            for j, m in enumerate(ms):
                cm = f["command"].replace("${client.name}", m["name"])
                out += [f"On **{m['name']}**:", ""] + _code([cm], ch.explain(cm, ctx) if j == len(ms) - 1 else None,
                                                             "What the parameters mean (only the folder differs per machine):"
                                                             if len(ms) > 1 else "")
            out += ["Start them within a second or two of each other: the figure is the sum of every machine.", ""]
    else:
        head("Start the elbencho service on every machine")
        if f["port"]:
            out += _code([f"elbencho --service --port {f['port']}"], ch.service_rows(f["port"]))
            head(f"List the machines on the coordinator ({f['coordinator'] or 'the first machine'})")
            out += _code(['mkdir -p "$HOME/.vast-test-bench"', f'cat > "{HOSTS}" <<\'EOF\'', *f["hosts"], "EOF"],
                         ch.hostsfile_rows(HOSTS, f["hosts"]))
        else:
            out += ["Port and hostsfile: **not recorded** for this run. Start `elbencho --service --port <port>` on "
                    "every machine and list them as host:port lines in the hostsfile the command below names.", ""]
        if reading:
            head("Write the files the reads use (on the coordinator, once)")
            if f["dataset"]:
                out += ["This writes the whole dataset once, with no time limit, so it takes a while:", ""] + \
                    _code([f["dataset"]], ch.explain(f["dataset"], {**ctx, "tuned": ()}))
            else:
                out += ["Dataset write: **not recorded** for this run. Run the write command of this runbook first "
                        "without `--timelimit` and `--infloop`, so every file is written in full.", ""]
            out += ["Wait until the cluster is idle before the read (the app waits about 30 s per TB written, then "
                    "for the cluster's figures to drop).", ""]
        head(f"Run the {aname} test (on the coordinator)")
        if f["command"]:
            out += _code([f["command"]], ch.explain(f["command"], ctx))
            if not area.endswith("iops"):
                mib = float(r["value"]) * 1e9 / 1048576
                out += [f"Expect about **{fig(area, r['value'])}** in total: elbencho shows throughput in MiB/s, so "
                        f"look for about {_num(mib, 0)} MiB/s on the total line.", ""]
            else:
                out += [f"Expect about **{fig(area, r['value'])}** on the total line.", ""]
        else:
            out += ["elbencho command: **not recorded** for this run.", ""]
    if f["tool"] == "elbencho" and r.get("best_command") and r.get("best_command") != r.get("command") and r.get("best") is not None:
        bc = S3_NOTE_RE.sub("", mask(r["best_command"]))
        out += [f"For information, the best single round ({fig(area, r['best'])}) ran with {cfg_words(r.get('best_cfg'))}:", ""]
        out += _code([bc], ch.explain(bc, {**ctx, "tuned": ()}))
    return out


def _cleanup_md(items: list[tuple[dict, dict, dict]], label: str = "") -> list[str]:
    out = [f"## Clean up when you are done{label}", ""]
    ports = sorted({f["port"] for _, _, f in items if f.get("port")})
    if ports:
        out += ["Stop the elbencho service on every machine:", ""]
        out += _code([f"elbencho --quit --hosts 127.0.0.1:{pt}" for pt in ports],
                     [("elbencho", "", "The benchmark tool."), ("--quit", "", ch.ELB["--quit"][1]),
                      ("--hosts", ", ".join(f"127.0.0.1:{pt}" for pt in ports),
                       "This machine's own elbencho service (127.0.0.1 is the machine itself) and its port.")])
    by_mp: dict[tuple[str, str], list[str]] = {}
    for _, _, f in items:
        if f.get("path") and f["proto"] in ("nfs3", "nfs4"):
            ds = by_mp.setdefault((f["proto"], f["path"]), [])
            d = f.get("data_dir") or tf.data_dir(f["path"], f["proto"])
            if d not in ds:
                ds.append(d)
    for (proto, mp), ds in sorted(by_mp.items()):
        out += [f"When you no longer need the test files ({PROTOS[proto]}), delete them on one machine, then unmount "
                f"on every machine. Only the test folder is deleted, never the rest of the view:", ""]
        cl = [f"mountpoint {shlex.quote(mp)} && rm -rf {shlex.quote(d)}" for d in ds]
        ups: list[str] = []
        for d in ds:               # the folders above the test files, deepest first, while empty (benchmark-test-files)
            for x in reversed(_below(mp, d)[:-1]):
                if f"/{tf.TEST_DIR}" in x and x not in ups:
                    ups.append(x)
        cl += [f"rmdir --ignore-fail-on-non-empty {shlex.quote(x)}" for x in sorted(ups, key=len, reverse=True)]
        cl.append(f"sudo umount {shlex.quote(mp)}")
        rows = []
        for c in cl:
            for r in ch.explain(c):
                if r not in rows:
                    rows.append(r)
        out += _code(cl, rows)
    return out


def render(title: str, site: str, items: list[tuple[dict, dict, dict]], missing: list[str], scope: str) -> str:
    """items: (run, goal result, facts). missing: sentences for a read or a write that is not in the runbook."""
    tools = list(dict.fromkeys(f["tool"] for _, _, f in items))
    out = [f"# {title}", "",
           f"Site: {site or '-'} · made by VAST Test Bench", ""]
    if len(tools) == 1:
        out += [f"Test tool: **{tools[0]}**. What **best** means here: each goal's figure is "
                f"{BEST_MEANS.get(tools[0], BEST_MEANS['elbencho'])}. That is the figure the report uses and the one "
                "to repeat." + (" The best single round is shown for information only." if tools[0] == "elbencho" else
                                " The best single run is shown for information only." if tools[0] == "fio" else ""), ""]
    elif tools:
        out += [f"These runs used {len(tools)} test tools ({', '.join(tools)}). Their figures are not measured the same "
                "way, so each tool has its own part with its own best write and read, and each part's commands are "
                "the ones its own runs recorded. What **best** means:", ""]
        out += [f"- **{t}:** {BEST_MEANS.get(t, BEST_MEANS['elbencho'])}" for t in tools] + [""]
    if scope == "site":
        out += ["Each goal below comes from the run with the highest figure for it on this site"
                + (" with that test tool" if len(tools) > 1 else "") + ", so read and write can come from different "
                "runs.", ""]
    out += ["How to use it: go through the steps of a goal in order and paste each box into a terminal on the machine "
            "it names. Commands with `sudo` need an account that may use sudo.", ""]
    if items:
        out += ["| Goal | Test tool | Figure | Best single round or run | Run |", "|---|---|---|---|---|"]
        for run, r, f in items:
            out.append(f"| {PROTOS.get(r['protocol'], r['protocol'])} {AREAS.get(r['area'], r['area'])} | {f['tool']} | "
                       f"{fig(r['area'], r['value'])} | {fig(r['area'], r.get('best'))} | "
                       f"{run.get('plan_name') or '-'}, {_when(run.get('started'))} |")
        out.append("")
    for m in missing:
        out += [f"> {m}", ""]
    k = 0
    for n, t in enumerate(tools, 1):
        part = [x for x in items if x[2]["tool"] == t]
        if len(tools) > 1:
            out += [f"## Part {n} of {len(tools)}: the {t} runs", "",
                    f"Every goal in this part was measured with {t}. Run its steps on their own; do not mix them with "
                    "the other part's commands.", ""]
            if scope == "site":
                for kind in ("write", "read"):
                    if not any(r["area"].startswith(kind) for _, r, _ in part):
                        out += [f"> No {kind} goal has been measured with {t} on this site, so this part has no "
                                f"{kind} steps.", ""]
        for run, r, f in part:
            k += 1
            out += _goal_md(k, run, r, f)
        out += _cleanup_md(part, f" with {t}" if len(tools) > 1 else "")
    return mask("\n".join(out).rstrip()) + "\n"     # once more over the whole text: no key leaves the app


def missing_lines(chosen: list[dict], all_runs: list[dict], tool_name: str | None = None) -> list[str]:
    """When the chosen goals have no read (or no write): say so, and name the best one on the site if there is one.
    2.1.26: only a run of the same test tool (tool_name), so the advice never sends a fio run to an elbencho runbook."""
    out = []
    if tool_name:
        all_runs = [x for x in all_runs if tool(x) == tool_name]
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
                       f"{_when(run.get('started'))}" + (f" with {tool_name}" if tool_name else "") + ": export that run's runbook, or use Runbook of the best runs.")
        else:
            out.append(f"This run has no measured {word} goal, and no run on this site has measured one yet"
                       + (f" with {tool_name}." if tool_name else "."))
    return out


# ---------------------------------------------------------------- one source for the reports (2.1.21)

def blocks(md: str) -> list[tuple]:
    """The runbook's own Markdown as blocks, for the Word and PowerPoint reports (so they never differ from the
    exported file): ("h1"|"h2"|"h3"|"p"|"quote", text), ("bullets", [text]), ("code", [lines]),
    ("table", head, rows). Inline **bold** and `code` stay in the text; spans() splits them."""
    out: list[tuple] = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        if ln.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append(("code", lines[i + 1:j]))
            i = j + 1
            continue
        if ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            body = [r for r in rows[1:] if not all(re.fullmatch(r":?-+:?", c.strip()) for c in r)]
            out.append(("table", rows[0], body))
            continue
        m = re.match(r"(#{1,3}) (.*)", ln)
        if m:
            out.append(({1: "h1", 2: "h2", 3: "h3"}[len(m.group(1))], m.group(2)))
            i += 1
            continue
        if ln.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(lines[i][2:])
                i += 1
            out.append(("bullets", items))
            continue
        if ln.startswith("> "):
            out.append(("quote", ln[2:]))
            i += 1
            continue
        para = [ln]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"(#{1,3} |- |> |\||```)", lines[i]):
            para.append(lines[i])
            i += 1
        out.append(("p", " ".join(para)))
    return out


def _cells(line: str) -> list[str]:
    parts = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return [plain(p.strip()) for p in parts]


def plain(s: str) -> str:
    """A table cell or heading as plain text: no backticks, no escaped pipes, no ** marks."""
    return s.replace("\\|", "|").replace("**", "").replace("`", "")


def spans(text: str) -> list[tuple[str, str]]:
    """Inline parts of a line: [(text, "" | "b" | "code")]."""
    out = []
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            out.append((part[2:-2], "b"))
        elif part.startswith("`") and part.endswith("`"):
            out.append((part[1:-1], "code"))
        else:
            out.append((part, ""))
    return out
