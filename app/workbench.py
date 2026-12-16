"""🧪 Auto Performance Workbench: plan, environment check, preparation and restore of an automated elbencho test.

The user picks clients, protocols (NFSv3, NFSv4, S3), target areas (read / write throughput, read / write IOPS) with a
target each, and a time budget per protocol. BEGIN shows the plan; Start runs:

    check the environment -> start elbencho services -> for each protocol: mount + read-ahead + dataset folder,
    tune (rounds, see TUNING) -> restore the protocol -> stop the services

Every client runs `elbencho --service` on the workbench's own port; the first client (the coordinator) also sends the
benchmark commands with --hostsfile, so one elbencho run drives every client and reports one total.

Safety:
  * Every change made on a client is written to a ledger file (results/.workbench-state.json) before the next step.
    Restore undoes the ledger in reverse, so a stop, a failure or an app restart never leaves a mount behind.
  * Only what the workbench made is undone: its own mount points (the check refuses a path that is already mounted
    or a folder that isn't empty), its own dataset folder inside its own mount, its own port.
  * The dataset folder is deleted only while its mount point really is mounted (never a local directory).
"""
from __future__ import annotations

import asyncio
import copy
import json
import re
import shlex
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Awaitable, Callable

from .config import TemplateError, render_section
from .ssh import BOLD, CYAN, DIM, GREEN, RED, RESET, YELLOW, crlf

PROTOS = {"nfs3": "NFSv3", "nfs4": "NFSv4", "s3": "S3"}
VIEW_KEY = {"nfs3": "NFS", "nfs4": "NFS4", "s3": "S3"}          # how the VMS names them in view.protocols
MOUNT_SECTION = {"nfs3": "mount", "nfs4": "mount_nfs4"}
AREAS = {"read_tp": ("Read throughput", "GB/s"), "write_tp": ("Write throughput", "GB/s"),
         "read_iops": ("Read IOPS", "IOPS"), "write_iops": ("Write IOPS", "IOPS")}
HOSTS = "$HOME/.vast-test-bench/workbench.hosts"
DATA_DIR = "vast-bench-{proto}"                                  # inside the protocol's mount point
MP_RE = re.compile(r"^/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)+$")
BUCKET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,62}$")
SYSTEM_DIRS = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var")
TUNING_READY = False          # step 2 (the tuning rounds) is not built yet: each protocol pauses for the user instead

DEFAULTS: dict[str, Any] = {
    "clients": [],                 # client names; the first is the coordinator
    "port": 1619,                  # elbencho service port (S3 presets use 1617)
    "round_seconds": 60,
    "protocols": {
        "nfs3": {"enabled": True, "path": "/mnt/vast-bench-nfs3", "read_ahead_kb": 16384, "budget_min": 15},
        "nfs4": {"enabled": False, "path": "/mnt/vast-bench-nfs4", "read_ahead_kb": 16384, "budget_min": 15},
        "s3": {"enabled": False, "bucket": "", "budget_min": 15},
    },
    "targets": {"read_tp": {"on": True, "value": None}, "write_tp": {"on": True, "value": None},
                "read_iops": {"on": False, "value": None}, "write_iops": {"on": False, "value": None}},
}


# ---------------------------------------------------------------- settings

def merged(raw: dict | None) -> dict:
    out = copy.deepcopy(DEFAULTS)
    raw = raw if isinstance(raw, dict) else {}
    for k in ("clients", "port", "round_seconds"):
        if k in raw:
            out[k] = raw[k]
    for p in PROTOS:
        out["protocols"][p].update({k: v for k, v in ((raw.get("protocols") or {}).get(p) or {}).items()
                                    if k in out["protocols"][p]})
    for a in AREAS:
        out["targets"][a].update({k: v for k, v in ((raw.get("targets") or {}).get(a) or {}).items() if k in ("on", "value")})
    return out


def _num(v: Any, name: str, lo: float, hi: float, whole: bool = False) -> float | int:
    try:
        n = float(str(v).replace(",", "").strip())
    except ValueError:
        raise ValueError(f"{name}: '{v}' is not a number")
    if not lo <= n <= hi:
        raise ValueError(f"{name}: {lo:g} to {hi:g}")
    if whole:
        if n != int(n):
            raise ValueError(f"{name}: a whole number")
        return int(n)
    return n


def validate(raw: dict) -> dict:
    """Settings from the page -> clean settings. Raises ValueError with every problem, one per line."""
    s, errs = merged(raw), []

    def chk(fn):
        try:
            return fn()
        except ValueError as e:
            errs.append(str(e))
            return None

    s["clients"] = [str(c) for c in dict.fromkeys(s["clients"] or []) if str(c).strip()]
    if not s["clients"]:
        errs.append("Tick at least one client")
    s["port"] = chk(lambda: _num(s["port"], "elbencho port", 1024, 65535, True)) or DEFAULTS["port"]
    s["round_seconds"] = chk(lambda: _num(s["round_seconds"], "Round length (s)", 15, 3600, True)) or DEFAULTS["round_seconds"]
    on = [p for p in PROTOS if s["protocols"][p].get("enabled")]
    if not on:
        errs.append("Tick at least one protocol")
    paths = {}
    for p in on:
        c, name = s["protocols"][p], PROTOS[p]
        c["budget_min"] = chk(lambda: _num(c["budget_min"], f"{name} time budget (minutes)", 1, 1440, True)) or 15
        if p == "s3":
            c["bucket"] = str(c.get("bucket") or "").strip()
            if c["bucket"] and not BUCKET_RE.match(c["bucket"]):
                errs.append(f"S3 bucket: '{c['bucket']}' is not a bucket name")
            continue
        c["path"] = str(c.get("path") or "").strip().rstrip("/")
        if not MP_RE.match(c["path"]) or ".." in c["path"].split("/"):
            errs.append(f"{name} path on the clients: an absolute path with at least two levels, such as /mnt/vast-bench-{p}")
        elif c["path"].startswith(SYSTEM_DIRS) and not c["path"].startswith("/var/tmp/"):
            errs.append(f"{name} path on the clients: {c['path']} is inside a system folder - use a path under /mnt")
        elif c["path"] in paths.values():
            errs.append(f"{name} path on the clients: NFSv3 and NFSv4 need different paths")
        paths[p] = c["path"]
        c["read_ahead_kb"] = chk(lambda: _num(c["read_ahead_kb"], f"{name} read-ahead (KB)", 0, 1048576, True))
    areas = [a for a in AREAS if s["targets"][a].get("on")]
    if not areas:
        errs.append("Tick at least one target area")
    for a in areas:
        t, (label, unit) = s["targets"][a], AREAS[a]
        if t.get("value") in (None, ""):
            errs.append(f"{label}: set a target in {unit}")
        else:
            t["value"] = chk(lambda: _num(t["value"], f"{label} target ({unit})", 0.001, 1e9, unit == "IOPS"))
    if errs:
        raise ValueError("\n".join(errs))
    return s


def enabled(s: dict) -> list[str]:
    return [p for p in PROTOS if s["protocols"][p].get("enabled")]


def areas(s: dict) -> list[str]:
    return [a for a in AREAS if s["targets"][a].get("on")]


def fmt_target(a: str, v: Any) -> str:
    unit = AREAS[a][1]
    return f"{v:,.0f} IOPS" if unit == "IOPS" else f"{float(v):g} GB/s"


def fmt_bytes(n: float | None) -> str:
    if n is None:
        return "?"
    for u in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(n) < 1000 or u == "PB":
            return f"{n:,.1f} {u}" if u not in ("B", "KB") else f"{n:,.0f} {u}"
        n /= 1000
    return str(n)


# ---------------------------------------------------------------- client commands

def facts_script(port: int, mount_points: list[str], vip: str | None, s3_port: int | None) -> str:
    """One read-only script: every line it prints is @@WB|key|value..."""
    lines = [
        'echo "@@WB|nproc|$(nproc 2>/dev/null)"',
        "echo \"@@WB|mem|$(awk '/MemTotal/{print $2*1024}' /proc/meminfo 2>/dev/null)\"",
        'echo "@@WB|numa|$(ls -d /sys/devices/system/node/node[0-9]* 2>/dev/null | wc -l)"',
        "echo \"@@WB|cpu|$(awk -F: '/model name/{sub(/^ +/,\"\",$2); print $2; exit}' /proc/cpuinfo 2>/dev/null)\"",
        'echo "@@WB|kernel|$(uname -r)"',
        'if command -v elbencho >/dev/null 2>&1; then echo "@@WB|elbencho|$(elbencho --version 2>&1 | head -1)"; '
        'H=$(elbencho --help-all 2>&1); for f in timelimit livecsv liveint hostsfile; do '
        'echo "$H" | grep -q -- "--$f" && echo "@@WB|flag|$f"; done; else echo "@@WB|elbencho|"; fi',
        f'echo "@@WB|port|$( (ss -ltnH 2>/dev/null || netstat -ltn 2>/dev/null) | awk \'{{print $4}}\' | grep -c ":{int(port)}$")"',
        "V=$(dpkg-query -W -f='${Version}\\n' 'vastnfs*' 2>/dev/null | grep -v '^$' | head -1); "
        "[ -z \"$V\" ] && V=$(rpm -q --qf '%{VERSION}' vastnfs 2>/dev/null | grep -v 'not installed'); echo \"@@WB|vastnfs|$V\"",
    ]
    for mp in mount_points:
        q = shlex.quote(mp)
        lines.append(f'M={q}; S=$(findmnt -n -o SOURCE,FSTYPE -M "$M" 2>/dev/null | head -1); E=0; N=1; '
                     f'if [ -d "$M" ]; then E=1; [ -z "$(ls -A "$M" 2>/dev/null)" ] || N=0; elif [ -e "$M" ]; then E=2; fi; '
                     f'echo "@@WB|mp|$M|$S|$E|$N"')
    if vip:
        v = shlex.quote(vip)
        lines.append(f"D=$(ip -o route get {v} 2>/dev/null | sed -n 's/.* dev \\([^ ]*\\).*/\\1/p'); "
                     'echo "@@WB|route|$D|$(cat /sys/class/net/$D/speed 2>/dev/null)|$(cat /sys/class/net/$D/mtu 2>/dev/null)"')
        for p in ([2049] if mount_points else []) + ([s3_port] if s3_port else []):
            lines.append(f"timeout 3 bash -c '</dev/tcp/'{v}'/{int(p)}' >/dev/null 2>&1 && echo \"@@WB|tcp|{int(p)}|ok\" "
                         f"|| echo \"@@WB|tcp|{int(p)}|fail\"")
    lines.append('for d in /sys/class/net/*; do n=${d##*/}; [ "$n" = lo ] && continue; [ -e "$d/device" ] || [ -e "$d/bonding" ] || continue; '
                 'echo "@@WB|nic|$n|$(cat $d/operstate 2>/dev/null)|$(cat $d/speed 2>/dev/null)"; done')
    return "\n".join(lines)


def parse_facts(out: str) -> dict:
    f: dict[str, Any] = {"flags": [], "mps": {}, "nics": [], "tcp": {}}
    for line in out.splitlines():
        if not line.startswith("@@WB|"):
            continue
        parts = line.strip().split("|")[1:]
        k, rest = parts[0], parts[1:]
        if k == "flag":
            f["flags"].append(rest[0])
        elif k == "mp" and len(rest) >= 4:
            f["mps"][rest[0]] = {"source": rest[1].strip(), "exists": rest[2], "empty": rest[3] == "1"}
        elif k == "nic" and len(rest) >= 3:
            f["nics"].append({"dev": rest[0], "state": rest[1], "speed": _int(rest[2])})
        elif k == "route" and len(rest) >= 2:
            f["route"] = {"dev": rest[0], "speed": _int(rest[1]), "mtu": _int(rest[2]) if len(rest) > 2 else None}
        elif k == "tcp" and len(rest) >= 2:
            f["tcp"][rest[0]] = rest[1] == "ok"
        elif k in ("nproc", "numa", "port"):
            f[k] = _int(rest[0] if rest else "")
        elif k == "mem":
            f[k] = _int(rest[0] if rest else "")
        else:
            f[k] = "|".join(rest).strip()
    return f


def _int(v: str) -> int | None:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None          # /sys/class/net/*/speed is -1 when unknown


def service_cmd(port: int) -> str:
    return f"elbencho --service --port {int(port)} </dev/null >/dev/null 2>&1 && echo 'elbencho service started on port {int(port)}'"


def quit_cmd(port: int) -> str:
    return f"elbencho --quit --hosts 127.0.0.1:{int(port)} >/dev/null 2>&1; echo 'elbencho service on port {int(port)} stopped'"


def write_file_cmd(path: str) -> str:
    return f'umask 077; mkdir -p "$HOME/.vast-test-bench" && cat > "{path}"'


def read_ahead_get(mp: str) -> str:
    return f'cat /sys/class/bdi/$(mountpoint -d {shlex.quote(mp)})/read_ahead_kb'


def read_ahead_set(mp: str, kb: int) -> str:
    q = shlex.quote(mp)
    return (f'DEV=$(mountpoint -d {q}) && echo {int(kb)} > /sys/class/bdi/$DEV/read_ahead_kb && '
            f'echo "read_ahead_kb for $DEV = $(cat /sys/class/bdi/$DEV/read_ahead_kb)"')


def unmount_cmd(mp: str) -> str:
    q = shlex.quote(mp)
    return (f'if ! mountpoint -q {q}; then echo "{mp} is not mounted"; exit 0; fi; '
            f'umount {q} 2>/dev/null || umount -f {q} 2>/dev/null || umount -l {q}; '
            f'mountpoint -q {q} && {{ echo "{mp} is still mounted"; exit 1; }}; echo "{mp} unmounted"')


def data_dir(mp: str, proto: str) -> str:
    return f"{mp.rstrip('/')}/{DATA_DIR.format(proto=proto)}"


def mkdata_cmd(mp: str, proto: str) -> str:
    d, q = data_dir(mp, proto), shlex.quote(mp)
    return (f'mountpoint -q {q} || {{ echo "{mp} is not mounted"; exit 1; }}; '
            f'mkdir -p {shlex.quote(d)} && chmod 0777 {shlex.quote(d)} && echo "dataset folder {d} ready"')


def rmdata_cmd(mp: str, proto: str) -> str:
    """Only while the mount point really is mounted, and only the workbench's own folder in it."""
    d, q = data_dir(mp, proto), shlex.quote(mp)
    return (f'mountpoint -q {q} || {{ echo "{mp} is not mounted - nothing deleted (the dataset is on the VAST view, '
            f'mount it again to delete it)"; exit 1; }}; '
            f'if [ -d {shlex.quote(d)} ]; then echo "deleting {d} ($(du -sh {shlex.quote(d)} 2>/dev/null | cut -f1))"; '
            f'rm -rf -- {shlex.quote(d)} && echo "deleted"; else echo "nothing to delete: {d} does not exist"; fi')


# ---------------------------------------------------------------- the workbench

class Deps:
    """What the workbench needs from the app (main.py), so this module doesn't import it."""
    def __init__(self, *, sessions: Callable[[], list], sh: Callable[..., Awaitable[tuple[int, str]]],
                 ctx_for: Callable[[Any, int], dict], cfg: Callable[[], dict], outputs: Callable[[], dict],
                 vip_ips: Callable[[], list], vms: Callable[[], Any], cluster_info: Callable[[Any], Awaitable[dict]],
                 expected: Callable[[], dict], results_dir: Callable[[], Path]):
        self.sessions, self.sh, self.ctx_for, self.cfg, self.outputs = sessions, sh, ctx_for, cfg, outputs
        self.vip_ips, self.vms, self.cluster_info, self.expected, self.results_dir = vip_ips, vms, cluster_info, expected, results_dir


ACTIVE = ("checking", "preparing", "tuning", "restoring")


class Workbench:
    def __init__(self, deps: Deps):
        self.d = deps
        self.phase = "idle"       # idle | planned | checking | check_failed | preparing | tuning | restoring | done | stopped | failed
        self.settings: dict = merged(self._load("settings"))
        self.plan: dict | None = None
        self.checks: list[dict] = []
        self.facts: dict = {}           # client name -> facts
        self.cluster: dict = {}
        self.events: list[dict] = []
        self.seq = 0
        self.stage: dict = {}           # {name, proto?, area?, ends_at?}
        self.ledger: list[dict] = self._load("state").get("ledger") or []
        self.error = ""
        self.task: asyncio.Task | None = None
        self._next = asyncio.Event()
        self._stop = False
        self._busy: list = []

    # ---- persistence

    def _file(self, kind: str) -> Path:
        return self.d.results_dir() / f".workbench-{kind}.json"

    def _load(self, kind: str) -> dict:
        try:
            v = json.loads(self._file(kind).read_text())
            return v if isinstance(v, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_ledger(self) -> None:
        p = self._file("state")
        if self.ledger:
            p.write_text(json.dumps({"ledger": self.ledger, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, indent=1))
        else:
            p.unlink(missing_ok=True)

    def save_settings(self, s: dict) -> None:
        self.settings = s
        self._file("settings").write_text(json.dumps(s, indent=1))

    # ---- log

    def log(self, msg: str, lvl: str = "info") -> None:
        self.seq += 1
        self.events.append({"i": self.seq, "t": time.time(), "lvl": lvl, "msg": msg})
        if len(self.events) > 3000:
            del self.events[:500]

    @property
    def active(self) -> bool:
        return self.phase in ACTIVE

    def view(self, since: int = 0) -> dict:
        return {"phase": self.phase, "settings": self.settings, "plan": self.plan, "checks": self.checks,
                "facts": self.facts, "cluster": self.cluster, "stage": self.stage, "error": self.error,
                "events": [e for e in self.events if e["i"] > since], "seq": self.seq,
                "ledger": [{k: v for k, v in e.items() if k != "id"} for e in self.ledger],
                "leftover": bool(self.ledger) and not self.active, "tuning_ready": TUNING_READY,
                "coordinator": (self.settings.get("clients") or [None])[0],
                "realistic": self.cluster.get("realistic") or {}}

    # ---- sessions

    def _sessions_for(self, names: list[str]) -> tuple[list, list[str]]:
        """Connected console per client name (in the order given); and the names without one."""
        by: dict[str, Any] = {}
        for s in self.d.sessions():
            n = s.client.get("name")
            if s.status == "connected" and (n not in by or (s.selected and not by[n].selected)):
                by[n] = s
        return [by[n] for n in names if n in by], [n for n in names if n not in by]

    def _session_by_host(self, host: str):
        for s in self.d.sessions():
            if s.client.get("host") == host and s.status == "connected":
                return s
        return None

    async def _run(self, s, cmd: str, display: str | None = None, sudo: bool = False, input: str | None = None,
                   timeout: float = 120, quiet: bool = False) -> tuple[int, str]:
        """Run a command on a client (sudo when needed), echoed to that client's console like a preset."""
        remote, inp = cmd, input
        if sudo and s.use_sudo:
            # Like the preset runner: send the password only when sudo asks for one. With NOPASSWD sudo
            # doesn't read stdin, the command ends at once and writing the password fails (BrokenPipeError).
            if getattr(s, "sudo_nopasswd", None) is None:
                nrc, _ = await self.d.sh(s, "sudo -n true", timeout=15)
                s.sudo_nopasswd = nrc == 0
            if s.sudo_nopasswd:
                remote = f"sudo -n bash -c {shlex.quote(cmd)}"
            else:
                remote = f"sudo -S -p '' bash -c {shlex.quote(cmd)}"
                inp = (s.client.get("password") or "") + "\n" + (input or "")
        if not quiet:
            who = f"{s.client['username']}@{s.client['host']}"
            await s.emit(f"\r\n{YELLOW}[Workbench]{RESET} {GREEN}{who}{RESET}$ {BOLD}{crlf(s.mask(display or cmd))}{RESET}"
                         f"{DIM}{'  (sudo)' if sudo and s.use_sudo else ''}{RESET}\r\n")
        rc, out = await self.d.sh(s, remote, input=inp, timeout=timeout)
        out = "\n".join(ln for ln in out.splitlines() if ln.strip() != "[sudo] password:")
        if not quiet:
            if out:
                await s.emit(crlf(out) + "\r\n")
            await s.emit(f"{GREEN}✓{RESET}\r\n" if rc == 0 else f"{RED}✖ exit {rc}{RESET}\r\n")
        return rc, out

    # ---- plan (no SSH)

    def _mount(self, proto: str, s, idx: int) -> dict:
        """The protocol's mount section from the config, with the workbench's mount point and read-ahead."""
        cfg, c = self.d.cfg(), self.settings["protocols"][proto]
        name = MOUNT_SECTION[proto]
        sec = {**(cfg.get(name) or {}), "mount_point": c["path"], "read_ahead_kb": c["read_ahead_kb"]}
        if s is None:   # plan with no console open: render for the coordinator's config entry
            coord = (self.settings.get("clients") or [""])[0]
            entry = next((c for c in cfg.get("clients") or [] if isinstance(c, dict) and c.get("name") == coord),
                         {"name": coord})
            s = SimpleNamespace(client=dict(entry))
        return render_section(sec, self.d.ctx_for(s, idx), name)

    def make_plan(self, s: dict) -> dict:
        self.save_settings(s)
        sessions, missing = self._sessions_for(s["clients"])
        coord = s["clients"][0]
        ar = areas(s)
        out: dict[str, Any] = {"clients": s["clients"], "coordinator": coord, "missing": missing, "port": s["port"],
                               "round_seconds": s["round_seconds"], "protocols": [], "steps": [], "notes": [],
                               "total_min": 0}
        steps = out["steps"]
        steps.append({"what": "Check the environment", "detail": "consoles, sudo, elbencho on every client, the elbencho port, "
                      "mount points, VIP reachability; VMS, view protocols, quota, QoS"})
        steps.append({"what": f"Start elbencho --service on {len(s['clients'])} client{'s' if len(s['clients']) != 1 else ''}",
                      "detail": f"port {s['port']}; {coord} (coordinator) sends the commands with --hostsfile"})
        outputs = self.d.outputs()
        view = outputs.get("view") if isinstance(outputs.get("view"), dict) else {}
        for p in enabled(s):
            c = s["protocols"][p]
            per_area = c["budget_min"] / max(1, len(ar))
            pr: dict[str, Any] = {"proto": p, "name": PROTOS[p], "budget_min": c["budget_min"],
                                  "areas": [{"area": a, "label": AREAS[a][0], "target": s["targets"][a]["value"],
                                             "target_text": fmt_target(a, s["targets"][a]["value"]),
                                             "minutes": round(per_area, 1)} for a in ar]}
            if p == "s3":
                pr["bucket"] = c.get("bucket") or view.get("bucket") or ""
                steps.append({"proto": p, "what": f"S3: use bucket {pr['bucket'] or '(the view bucket)'}",
                              "detail": "the onboarded S3 user's keys; endpoints: the tenant VIP pool"})
            else:
                try:
                    m = self._mount(p, sessions[0] if sessions else None, 0)
                    pr["mount_command"], pr["options"] = str(m.get("command", "")), str(m.get("options", ""))
                except TemplateError as e:
                    pr["mount_error"] = str(e)
                pr.update(path=c["path"], read_ahead_kb=c["read_ahead_kb"])
                steps.append({"proto": p, "what": f"{PROTOS[p]}: mount the view at {c['path']} on every client",
                              "detail": pr.get("mount_command") or pr.get("mount_error", "")})
                steps.append({"proto": p, "what": f"{PROTOS[p]}: set read-ahead to {c['read_ahead_kb']} KB",
                              "detail": "the original value is restored at the end"})
                steps.append({"proto": p, "what": f"{PROTOS[p]}: create the dataset folder",
                              "detail": data_dir(c["path"], p)})
            for a in pr["areas"]:
                steps.append({"proto": p, "what": f"{PROTOS[p]}: tune {a['label'].lower()} to {a['target_text']}",
                              "detail": f"about {a['minutes']:g} min, rounds of {s['round_seconds']} s"})
            steps.append({"proto": p, "what": f"{PROTOS[p]}: clean up",
                          "detail": "delete the dataset" + ("" if p == "s3" else ", restore read-ahead, unmount")})
            out["protocols"].append(pr)
            out["total_min"] += c["budget_min"]
        steps.append({"what": "Stop the elbencho services and remove the hostsfile", "detail": ""})
        steps.append({"what": "Results", "detail": "best result per protocol and area, against the target; report on request"})
        if missing:
            out["notes"].append(f"Not connected: {', '.join(missing)} - open their consoles in tab ② before Start")
        out["notes"].append("A remount (e.g. a higher nconnect) is asked for before it happens.")
        out["notes"].append("Stop & restore at any time: the services stop, the dataset is deleted, read-ahead is restored "
                            "and the workbench's mounts are unmounted.")
        self.plan = out
        self.phase = "planned"
        self.checks, self.facts, self.error, self.stage = [], {}, "", {}
        return out

    # ---- check

    def _row(self, group: str, item: str, status: str, detail: str = "") -> dict:
        r = {"group": group, "item": item, "status": status, "detail": detail}
        self.checks.append(r)
        lvl = {"ok": "ok", "warn": "warn", "fail": "err"}.get(status, "info")
        self.log(f"{group} · {item}: {detail}" if detail else f"{group} · {item}", lvl)
        return r

    async def check(self) -> bool:
        """Read-only checks. True when nothing failed."""
        s = self.settings
        self.checks, self.facts, self.cluster = [], {}, {}
        self.stage = {"name": "check"}
        self.log("Checking the environment", "step")
        sessions, missing = self._sessions_for(s["clients"])
        for n in missing:
            self._row(n, "Console", "fail", "not connected - open its console in tab ② (Clients · Mount · Performance)")
        hosts = [x.client["host"] for x in sessions]
        if len(set(hosts)) != len(hosts):
            self._row("Clients", "Duplicates", "fail", "two of the ticked clients are the same host")
        for x in sessions:
            if x.busy and x not in self._busy:
                self._row(x.client["name"], "Console", "fail", "a preset is running on it - wait for it to finish")
        nfs = [p for p in enabled(s) if p != "s3"]
        ips = self.d.vip_ips()
        vip = ips[0] if ips else None
        s3_port = None
        if "s3" in enabled(s):
            ep = self._s3_endpoint()
            m = re.match(r"^(https?)://[^/:]+(?::(\d+))?", ep or "")
            s3_port = int(m.group(2)) if m and m.group(2) else (443 if m and m.group(1) == "https" else 80)

        # clients, in parallel
        script = facts_script(s["port"], [s["protocols"][p]["path"] for p in nfs], vip, s3_port)

        async def probe(x) -> tuple[Any, dict, str]:
            rc, out = await self._run(x, script, display="workbench check: cores, memory, NICs, elbencho, port, mount points, VIPs",
                                      timeout=60)
            f = parse_facts(out)
            sudo = "n/a"                     # S3 only, or root (no sudo needed)
            if nfs and x.use_sudo:
                src, sout = await self._run(x, "true", display="workbench check: sudo", sudo=True, timeout=30)
                sudo = "ok" if src == 0 else (sout.strip().splitlines() or ["sudo failed"])[-1]
            return x, f, sudo

        results = await asyncio.gather(*(probe(x) for x in sessions), return_exceptions=True)
        versions: dict[str, str] = {}
        for res in results:
            if isinstance(res, BaseException):
                self._row("Clients", "Check", "fail", f"{type(res).__name__}: {res}")
                continue
            x, f, sudo = res
            n = x.client["name"]
            self.facts[n] = {**f, "host": x.client["host"]}
            self._row(n, "Console", "ok", f"{x.client['username']}@{x.client['host']}")
            if sudo not in ("ok", "n/a"):
                self._row(n, "sudo", "fail", f"needed to mount and set read-ahead: {sudo}")
            elif sudo == "ok":
                self._row(n, "sudo", "ok", "works")
            if not f.get("elbencho"):
                self._row(n, "elbencho", "fail", "not installed - tab ② → Packages → Install missing")
            else:
                versions[n] = f["elbencho"]
                self._row(n, "elbencho", "ok", f["elbencho"])
                if "timelimit" not in f["flags"]:
                    self._row(n, "elbencho --timelimit", "fail", "this elbencho has no --timelimit: the tuning rounds need it "
                                                                "(update elbencho)")
                if "livecsv" not in f["flags"]:
                    self._row(n, "elbencho --livecsv", "warn", "no live client statistics: the live chart shows the cluster only")
            if f.get("port"):
                self._row(n, f"Port {s['port']}", "fail", "in use (another elbencho service?) - pick another workbench port")
            else:
                self._row(n, f"Port {s['port']}", "ok", "free")
            cores = f.get("nproc")
            self._row(n, "CPU", "ok" if cores else "warn",
                      f"{cores or '?'} cores, {f.get('numa') or '?'} NUMA node(s)" + (f" · {f['cpu']}" if f.get("cpu") else ""))
            self._row(n, "Memory", "ok" if f.get("mem") else "warn", fmt_bytes(f.get("mem")))
            r = f.get("route") or {}
            if vip and r.get("dev"):
                sp = r.get("speed")
                self._row(n, "Data NIC", "ok" if sp else "warn",
                          f"{r['dev']} → {vip}" + (f" at {sp / 1000:g} Gb/s" if sp else " (speed unknown)"))
            elif vip:
                self._row(n, "Data NIC", "warn", f"no route to {vip} found")
            for port, ok in f["tcp"].items():
                what = "NFS (2049)" if port == "2049" else f"S3 ({port})"
                self._row(n, f"VIP {what}", "ok" if ok else "fail", f"{vip}:{port} " + ("reachable" if ok else "not reachable"))
            for p in nfs:
                mp = s["protocols"][p]["path"]
                st = f["mps"].get(mp) or {}
                if st.get("source"):
                    self._row(n, f"{PROTOS[p]} path", "fail", f"{mp} is already mounted ({st['source']}) - unmount it or pick another path")
                elif st.get("exists") == "2":
                    self._row(n, f"{PROTOS[p]} path", "fail", f"{mp} exists and is not a folder")
                elif st.get("exists") == "1" and not st.get("empty"):
                    self._row(n, f"{PROTOS[p]} path", "fail", f"{mp} is a folder with files in it - mounting over it would hide them; pick another path")
                else:
                    self._row(n, f"{PROTOS[p]} path", "ok", f"{mp} " + ("(empty folder)" if st.get("exists") == "1" else "(will be created)"))
                try:
                    opts = str(self._mount(p, x, sessions.index(x)).get("options", ""))
                    self.cluster.setdefault("mount_opts", {})[p] = opts
                except TemplateError as e:
                    self._row(n, f"{PROTOS[p]} mount", "fail", str(e))
                    continue
                if re.search(r"remoteports|spread_", opts) and not f.get("vastnfs"):
                    self._row(n, f"{PROTOS[p]} mount", "fail", "the mount options use VAST multipath (remoteports / spread_*), "
                                                              "but the VAST NFS driver is not installed")
        if len(set(versions.values())) > 1:
            self._row("Clients", "elbencho versions", "warn", "differ: " + "; ".join(f"{k} {v}" for k, v in versions.items()))

        await self._check_vms(vip)
        self._estimate()
        failed = [r for r in self.checks if r["status"] == "fail"]
        self.log(f"Check: {len(failed)} problem(s) to fix" if failed else "Check passed", "err" if failed else "ok")
        return not failed

    def _s3_endpoint(self) -> str:
        ips = self.d.vip_ips()
        return f"http://{ips[0]}" if ips else ""

    async def _check_vms(self, vip: str | None) -> None:
        s, G = self.settings, "VMS"
        client = self.d.vms()
        try:
            info = await self.d.cluster_info(client)
        except Exception as e:  # noqa: BLE001
            info = {"error": f"{type(e).__name__}: {e}"}
        self.cluster = {**self.cluster, **info}   # keep what the client checks stored (mount_opts)
        if info.get("error") or not info.get("name"):
            self._row(G, "Connection", "fail", info.get("error") or "the VMS did not answer GET /clusters/")
            return
        self._row(G, "Connection", "ok", f"{info['name']} · {info.get('version') or ''}".strip(" ·"))
        hw = info.get("hw") or {}
        parts = [f"{hw['eboxes']} EBoxes" if hw.get("eboxes") else f"{hw.get('cnodes') or info.get('cnodes') or '?'} CNodes",
                 f"{hw['dnodes']} DNodes" if hw.get("dnodes") else ""]
        if hw.get("fe_speed"):
            parts.append(f"front-end {hw.get('fe_ports') or '?'} × {hw['fe_speed']} Gb per node")
        self._row(G, "Cluster", "ok", " · ".join(p for p in parts if p))
        ips = self.d.vip_ips()
        self._row(G, "VIP pool", "ok" if ips else "fail", f"{len(ips)} VIPs ({ips[0]} … {ips[-1]})" if ips
                  else "no tenant VIPs - run onboarding (tab ①) first")
        out = self.d.outputs()
        obj = lambda k: out.get(k) if isinstance(out.get(k), dict) else {}  # noqa: E731
        view = obj("view")
        if not view.get("id"):
            self._row(G, "View", "fail", "no view - run onboarding (tab ①) first")
            return
        try:
            r = await client.request("GET", f"/views/{view['id']}/")
            v = r["body"] if r["ok"] and isinstance(r["body"], dict) else None
        except Exception as e:  # noqa: BLE001
            v, r = None, {"status": type(e).__name__}
        if not v:
            self._row(G, "View", "fail", f"GET /views/{view['id']}/ failed ({r.get('status')})")
            return
        protos = [str(x).upper() for x in v.get("protocols") or []]
        self._row(G, "View", "ok", f"{v.get('path') or view.get('path')} · protocols {' + '.join(protos) or 'none'}")
        for p in enabled(s):
            if VIEW_KEY[p] not in protos:
                self._row(G, f"{PROTOS[p]} on the view", "fail", f"{PROTOS[p]} is not enabled on the view - enable it in the VMS "
                                                                 "or untick it")
        if "s3" in enabled(s):
            keys = obj("s3_keys")
            self._row(G, "S3 keys", "ok" if keys.get("access_key") and keys.get("secret_key") else "fail",
                      "the onboarded S3 user's keys" if keys.get("access_key") else "no S3 keys - run onboarding")
            bucket = s["protocols"]["s3"].get("bucket") or v.get("bucket") or view.get("bucket")
            self._row(G, "S3 bucket", "ok" if bucket else "fail", bucket or "the view has no bucket - set one")
        q = obj("quota")
        if q.get("id"):
            try:
                r = await client.request("GET", f"/quotas/{q['id']}/")
                qb = r["body"] if r["ok"] and isinstance(r["body"], dict) else {}
            except Exception:  # noqa: BLE001
                qb = {}
            hard, used = qb.get("hard_limit"), qb.get("used_capacity")
            if hard:
                free = hard - (used or 0)
                self.cluster["quota_free"] = free
                self._row(G, "Quota", "ok" if free > 0 else "fail",
                          f"hard limit {fmt_bytes(hard)}, used {fmt_bytes(used or 0)}, free {fmt_bytes(free)}")
            else:
                self._row(G, "Quota", "ok", "no hard limit")
        pol_id = v.get("qos_policy_id")
        if pol_id:
            try:
                r = await client.request("GET", f"/qospolicies/{pol_id}/")
                pol = r["body"] if r["ok"] and isinstance(r["body"], dict) else {}
            except Exception:  # noqa: BLE001
                pol = {}
            st = pol.get("static_limits") or {}
            lim = [f"{k} {st[f]:,}" for k, f in (("read MB/s", "max_reads_bw_mbps"), ("write MB/s", "max_writes_bw_mbps"),
                                                  ("read IOPS", "max_reads_iops"), ("write IOPS", "max_writes_iops")) if st.get(f)]
            self.cluster["qos"] = st
            self._row(G, "QoS", "warn" if lim else "ok",
                      f"policy {pol.get('name') or pol_id} limits " + ", ".join(lim) + " - targets above these can't be reached "
                      "(Tenants tab → QoS switch)" if lim else f"policy {pol.get('name') or pol_id}: no limits")
        else:
            self._row(G, "QoS", "ok", "no QoS policy on the view")

    def _estimate(self) -> None:
        """What the hardware allows, against the targets (throughput only: there is no simple IOPS ceiling)."""
        s, G = self.settings, "Estimate"
        speeds = [(f.get("route") or {}).get("speed") for f in self.facts.values()]
        known = [x for x in speeds if x]
        client_gbs = sum(known) / 8 / 1000 if known else None      # Mb/s -> GB/s
        if client_gbs:
            self._row(G, "Clients' network", "ok", f"{client_gbs:,.1f} GB/s ({len(known)} client data NIC(s)"
                      f"{'' if len(known) == len(speeds) else f'; {len(speeds) - len(known)} unknown'})")
        hw = self.cluster.get("hw") or {}
        nodes = hw.get("eboxes") or hw.get("cnodes")
        fe = (nodes or 0) * (hw.get("fe_ports") or 0) * (hw.get("fe_speed") or 0) / 8
        if fe:
            self._row(G, "Cluster front-end network", "ok", f"{fe:,.0f} GB/s ({nodes} × {hw['fe_ports']} × {hw['fe_speed']} Gb; "
                      "an upper bound, real throughput is lower)")
        exp = self.d.expected() or {}
        qos = self.cluster.get("qos") or {}
        real: dict[str, Any] = {}
        for a, qk, ek in (("read_tp", "max_reads_bw_mbps", "read_gbps"), ("write_tp", "max_writes_bw_mbps", "write_gbps")):
            if a not in areas(s):
                continue
            t = float(s["targets"][a]["value"])
            label = AREAS[a][0]
            if exp.get(ek):
                self._row(G, f"{label}: expected", "ok", f"{float(exp[ek]):g} GB/s (Performance report settings"
                          + (f": {exp['basis']}" if exp.get("basis") else "") + ")")
            r = self._realistic(a, client_gbs, fe, exp.get(ek), qos.get(qk))
            if not r:
                self._row(G, f"{label} target", "ok", f"{t:g} GB/s (no network speeds to compare with)")
                continue
            real[a] = r
            why = ", ".join(f"{c['name']} {c['gbs']:,.1f}" for c in r["caps"])
            if t > r["value"]:
                self._row(G, f"{label} target", "warn", f"{t:g} GB/s is above the realistic {r['value']:g} GB/s - "
                          f"limited by the {r['limit']}. Ceilings in GB/s: {why}")
            else:
                self._row(G, f"{label} target", "ok", f"{t:g} GB/s is within the realistic {r['value']:g} GB/s "
                          f"(limited by the {r['limit']}). Ceilings in GB/s: {why}")
        self.cluster["realistic"] = real
        mem = sum(f.get("mem") or 0 for f in self.facts.values())
        if mem:
            size = max(2 * mem, 64 * 10**9 * max(1, len(self.facts)))
            self.cluster["dataset_bytes"] = size
            free = self.cluster.get("quota_free")
            ok = free is None or size * len([p for p in enabled(s)]) <= free
            self._row(G, "Read dataset", "ok" if ok else "warn",
                      f"about {fmt_bytes(size)} per protocol (twice the clients' memory, at least 64 GB per client)"
                      + ("" if ok else f" - more than the quota's free {fmt_bytes(free)} for {len(enabled(s))} protocol(s)"))

    # Realistic share of the line rate that NFS / S3 over TCP reaches with large sequential I/O.
    # Read: VAST quotes ~11 GB/s on one 100 Gb NIC with nconnect and 174 GB/s on 8 x 200 Gb (both ~87-88 %).
    # Write: lower (the client copies and acknowledges every byte) - 75 % is a working assumption.
    # MTU 1500 costs ~4 % more than MTU 9000 (1460/1538 vs 8960/9038 bytes on the wire).
    # A plain mount (one TCP connection, no nconnect / VAST multipath) stops at ~2.5 GB/s per client.
    EFF = {"read_tp": 0.88, "write_tp": 0.75}
    SINGLE_TCP_GBS = 2.5

    def _realistic(self, area: str, client_gbs: float | None, fe: float, expected: Any, qos_mbps: Any) -> dict | None:
        """The highest target worth asking for: the lowest of the clients, the cluster network, the
        Performance report's expected figure and QoS, each with what NFS over TCP really gets out of it."""
        eff = self.EFF[area]
        mtus = [(f.get("route") or {}).get("mtu") for f in self.facts.values()]
        small_mtu = any(m and m < 9000 for m in mtus)
        caps: list[dict] = []
        if client_gbs:
            c = client_gbs * eff * (0.96 if small_mtu else 1)
            nfs = [p for p in enabled(self.settings) if p != "s3"]
            opts = " ".join((self.cluster.get("mount_opts") or {}).get(p, "") for p in nfs)
            single = nfs and not re.search(r"nconnect|remoteports|spread_", opts)
            if single:
                c = min(c, self.SINGLE_TCP_GBS * len(self.facts))
            note = "; ".join(x for x in ("MTU under 9000" if small_mtu else "",
                                         "one TCP connection per mount: add nconnect or VAST multipath" if single else "") if x)
            caps.append({"name": "clients' network", "gbs": c, "note": note})
        if fe:
            caps.append({"name": "cluster front-end network", "gbs": fe * eff})
        if expected:
            caps.append({"name": "cluster's expected performance", "gbs": float(expected)})
        if qos_mbps:
            caps.append({"name": "QoS limit", "gbs": float(qos_mbps) / 1000})
        if not caps or not client_gbs:
            return None
        low = min(caps, key=lambda c: c["gbs"])
        v = low["gbs"]
        v = (int(v * 2) / 2) if v < 10 else float(int(v))      # round down: 0.5 GB/s steps under 10, else 1
        return {"value": max(v, 0.5), "limit": low["name"] + (f" ({low['note']})" if low.get("note") else ""), "caps": caps}

    # ---- flow

    def start_check(self) -> None:
        """Check the environment only (read-only); Start runs the test afterwards."""
        if self.active:
            raise RuntimeError("The workbench is already running")
        if self.phase not in ("planned", "checked", "check_failed", "done", "stopped", "failed"):
            raise RuntimeError("Make the plan first")
        self.error = ""
        self.phase = "checking"
        self.task = asyncio.create_task(self._check_task())

    async def _check_task(self) -> None:
        try:
            ok = await self.check()
            self.phase = "checked" if ok else "check_failed"
        except asyncio.CancelledError:
            self.phase = "planned"
            self.log("Check stopped", "warn")
        except Exception as e:  # noqa: BLE001
            self.error = f"The check failed: {type(e).__name__}: {e}"
            self.phase = "check_failed"
        self.stage = {}

    def start(self) -> None:
        if self.active:
            raise RuntimeError("The workbench is already running")
        if self.phase not in ("planned", "checked", "check_failed"):
            raise RuntimeError("Check the environment first")
        if self.ledger:
            raise RuntimeError("The last test left changes on the clients - Restore them first")
        self._stop = False
        self.error = ""
        self.phase = "checking"
        self.task = asyncio.create_task(self._flow())

    def next(self) -> None:
        """Move on from the current protocol (step 1: the tuning pause)."""
        self._next.set()

    async def stop(self) -> None:
        """Stop now and restore everything."""
        if not self.active:
            if self.ledger:
                self.start_restore()
            return
        self._stop = True
        self.log("Stop requested: stopping and restoring the clients", "warn")
        self._next.set()
        if self.task and self.phase in ("tuning", "preparing", "checking"):
            self.task.cancel()

    def _claim(self, sessions: list) -> None:
        for x in sessions:
            if not x.busy:
                x.busy = True
                self._busy.append(x)

    def _release(self) -> None:
        for x in self._busy:
            x.busy = False
        self._busy = []

    async def _flow(self) -> None:
        s = self.settings
        try:
            ok = await self.check()
            if not ok:
                self.phase = "check_failed"
                self.stage = {}
                return
            sessions, missing = self._sessions_for(s["clients"])
            if missing:
                raise RuntimeError(f"Not connected: {', '.join(missing)}")
            self._claim(sessions)
            self.phase = "preparing"
            await self._prepare_common(sessions)
            for p in enabled(s):
                if self._stop:
                    break
                self.phase = "preparing"
                self.stage = {"name": "prepare", "proto": p}
                self.log(f"{PROTOS[p]}: preparing", "step")
                if p != "s3":
                    await self._prepare_nfs(p, sessions)
                self.phase = "tuning"
                await self._tune(p, sessions)
                self.phase = "restoring"
                self.stage = {"name": "restore", "proto": p}
                self.log(f"{PROTOS[p]}: cleaning up", "step")
                await self._restore(lambda e, p=p: e.get("proto") == p)
            self.phase = "restoring"
            self.stage = {"name": "restore"}
            await self._restore(lambda e: True)
            self.phase = "stopped" if self._stop else "done"
            self.log("Stopped - the clients are restored" if self._stop else "Finished - the clients are restored",
                     "warn" if self._stop else "ok")
        except asyncio.CancelledError:
            self.phase = "restoring"
            self.stage = {"name": "restore"}
            await self._restore(lambda e: True)
            self.phase = "stopped"
            self.log("Stopped - the clients are restored" if not self.ledger else
                     "Stopped - some changes could not be undone (see the log): Restore clients to try again", "warn")
        except Exception as e:  # noqa: BLE001
            self.error = f"{type(e).__name__}: {e}" if not isinstance(e, RuntimeError) else str(e)
            self.log(f"Failed: {self.error}", "err")
            self.phase = "restoring"
            await self._restore(lambda e: True)
            self.phase = "failed"
        finally:
            self.stage = {} if self.phase != "check_failed" else self.stage
            self._release()
            self.task = None

    # ---- preparation (each change goes into the ledger first)

    def _add(self, **entry) -> dict:
        entry["id"] = f"{time.time():.6f}"
        self.ledger.append(entry)
        self._save_ledger()
        return entry

    def _drop(self, entry: dict) -> None:
        self.ledger = [e for e in self.ledger if e.get("id") != entry.get("id")]
        self._save_ledger()

    async def _must(self, s, cmd: str, what: str, **kw) -> str:
        rc, out = await self._run(s, cmd, **kw)
        if rc != 0:
            raise RuntimeError(f"{s.client['name']}: {what} failed: {(out.strip().splitlines() or ['exit ' + str(rc)])[-1]}")
        return out

    async def _prepare_common(self, sessions: list) -> None:
        s = self.settings
        port = s["port"]
        self.stage = {"name": "services"}
        self.log(f"Starting elbencho --service on port {port} on {len(sessions)} client(s)", "step")

        async def one(x):
            e = self._add(kind="service", client=x.client["name"], host=x.client["host"], port=port)
            try:
                await self._must(x, service_cmd(port), "starting the elbencho service")
            except Exception:
                self._drop(e)      # nothing to stop
                raise
        await asyncio.gather(*(one(x) for x in sessions))
        coord = sessions[0]
        self._add(kind="hostsfile", client=coord.client["name"], host=coord.client["host"], path=HOSTS)
        text = "".join(f"{x.client['host']}:{port}\n" for x in sessions)
        await self._must(coord, write_file_cmd(HOSTS), "writing the hostsfile", input=text,
                         display=f"write {HOSTS}: " + " ".join(f"{x.client['host']}:{port}" for x in sessions))
        self.log(f"Services running; {coord.client['name']} coordinates", "ok")

    async def _prepare_nfs(self, p: str, sessions: list) -> None:
        c = self.settings["protocols"][p]
        mp, name = c["path"], PROTOS[p]

        async def one(i: int, x):
            n = x.client["name"]
            m = self._mount(p, x, i)
            st = (self.facts.get(n, {}).get("mps") or {}).get(mp) or {}
            if st.get("exists") != "1":
                self._add(kind="mkdir", proto=p, client=n, host=x.client["host"], path=mp)
                await self._must(x, f"mkdir -p {shlex.quote(mp)}", f"creating {mp}", sudo=True)
            self._add(kind="mount", proto=p, client=n, host=x.client["host"], path=mp)
            await self._must(x, str(m["command"]), f"mounting {name}", sudo=True, timeout=120)
            out = await self._must(x, f"findmnt -n -o SOURCE,FSTYPE,OPTIONS -M {shlex.quote(mp)}", "checking the mount")
            fstype = (out.split() + ["", ""])[1]
            want = "nfs4" if p == "nfs4" else "nfs"
            if fstype != want:
                raise RuntimeError(f"{n}: {mp} is mounted as {fstype or 'nothing'}, not {name}")
            rc, orig = await self._run(x, read_ahead_get(mp), display=f"read-ahead of {mp} now")
            orig_kb = _int(orig.strip().splitlines()[-1]) if rc == 0 and orig.strip() else None
            if orig_kb is not None:
                self._add(kind="read_ahead", proto=p, client=n, host=x.client["host"], path=mp, original=orig_kb)
            await self._must(x, read_ahead_set(mp, c["read_ahead_kb"]), "setting read-ahead", sudo=True)

        await asyncio.gather(*(one(i, x) for i, x in enumerate(sessions)))
        self.log(f"{name}: mounted at {mp} on {len(sessions)} client(s), read-ahead {c['read_ahead_kb']} KB", "ok")
        coord = sessions[0]
        self._add(kind="dataset", proto=p, client=coord.client["name"], host=coord.client["host"], path=mp)
        await self._must(coord, mkdata_cmd(mp, p), "creating the dataset folder", sudo=True)

    async def _tune(self, p: str, sessions: list) -> None:
        budget = self.settings["protocols"][p]["budget_min"] * 60
        self.stage = {"name": "tune", "proto": p, "ends_at": time.time() + budget}
        if not TUNING_READY:
            self.log(f"{PROTOS[p]}: ready. The tuning rounds come with the next update - "
                     + ("check the mounts in the consoles, then " if p != "s3" else "")
                     + "click Next protocol (or Stop & restore)", "warn")
            self._next.clear()
            try:
                await asyncio.wait_for(self._next.wait(), timeout=budget)
            except asyncio.TimeoutError:
                self.log(f"{PROTOS[p]}: time budget used", "info")
            return

    # ---- restore

    def start_restore(self) -> None:
        """Undo everything in the ledger, in the background (deleting a dataset can take a while)."""
        if self.active:
            raise RuntimeError("The workbench is running - use Stop & restore")
        if not self.ledger:
            return
        self.phase, self.stage, self.error = "restoring", {"name": "restore"}, ""
        self.task = asyncio.create_task(self._restore_task())

    async def _restore_task(self) -> None:
        try:
            await self._restore(lambda e: True)
        except Exception as e:  # noqa: BLE001
            self.log(f"Restore failed: {type(e).__name__}: {e}", "err")
        finally:
            self.phase = "done" if not self.ledger else "failed"
            if self.ledger:
                self.error = "Some changes could not be undone - see the log, then Restore clients again"
            self.stage = {}
            self.task = None

    async def _restore(self, pick: Callable[[dict], bool]) -> None:
        todo = [e for e in reversed(self.ledger) if pick(e)]
        if not todo:
            return
        self.log(f"Restoring: {len(todo)} change(s) to undo", "step")
        # one client's steps in order (read-ahead, unmount, rmdir); clients in parallel
        by: dict[str, list[dict]] = {}
        for e in todo:
            by.setdefault(e["host"], []).append(e)

        async def client(host: str, entries: list[dict]) -> None:
            x = self._session_by_host(host)
            if x is None:
                self.log(f"{entries[0]['client']}: not connected - open its console in tab ② and click Restore clients", "err")
                return
            for e in entries:
                try:
                    if await self._undo(x, e):
                        self._drop(e)
                except Exception as ex:  # noqa: BLE001
                    self.log(f"{e['client']}: undoing {e['kind']} failed: {ex}", "err")

        await asyncio.gather(*(client(h, es) for h, es in by.items()))
        left = [e for e in self.ledger if pick(e)]
        self.log("Restored" if not left else f"{len(left)} change(s) could not be undone", "ok" if not left else "err")

    async def _undo(self, x, e: dict) -> bool:
        k, mp = e["kind"], e.get("path", "")
        if k == "service":
            rc, _ = await self._run(x, quit_cmd(e["port"]))
            return rc == 0
        if k == "hostsfile":
            rc, _ = await self._run(x, f'rm -f "{e["path"]}"', display=f"remove {e['path']}")
            return rc == 0
        if k == "dataset":
            rc, out = await self._run(x, rmdata_cmd(mp, e["proto"]), sudo=True, timeout=3600)
            if rc != 0:
                self.log(f"{e['client']}: dataset not deleted: {(out.strip().splitlines() or [''])[-1]}", "err")
            return rc == 0
        if k == "read_ahead":
            q = shlex.quote(mp)
            rc, _ = await self._run(x, f"mountpoint -q {q} || {{ echo 'not mounted: nothing to restore'; exit 0; }}; "
                                       + read_ahead_set(mp, e["original"]), sudo=True)
            return rc == 0
        if k == "mount":
            rc, out = await self._run(x, unmount_cmd(mp), sudo=True, timeout=120)
            if rc != 0:
                self.log(f"{e['client']}: {mp} not unmounted: {(out.strip().splitlines() or [''])[-1]}", "err")
            return rc == 0
        if k == "mkdir":
            q = shlex.quote(mp)
            await self._run(x, f"mountpoint -q {q} && {{ echo '{mp} is still mounted'; exit 1; }}; rmdir {q} 2>/dev/null; "
                               f"[ -e {q} ] && echo '{mp} kept (not empty)' || echo '{mp} removed'", sudo=True)
            return True
        return True
