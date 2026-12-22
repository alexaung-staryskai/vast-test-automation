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
import math
import re
import shlex
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Awaitable, Callable

from .config import TemplateError, render_section
from . import elbencho as elbm
from . import advisor
from . import journal
from . import localports as lpm
from . import elbencho_s3 as s3parts
from . import testfiles as tf
from .ssh import BOLD, CYAN, DIM, GREEN, RED, RESET, YELLOW, crlf

PROTOS = {"nfs3": "NFSv3", "nfs4": "NFSv4", "s3": "S3"}
VIEW_KEY = {"nfs3": "NFS", "nfs4": "NFS4", "s3": "S3"}          # how the VMS names them in view.protocols
MOUNT_SECTION = {"nfs3": "mount", "nfs4": "mount_nfs4"}
AREAS = {"read_tp": ("Read throughput", "GB/s"), "write_tp": ("Write throughput", "GB/s"),
         "read_iops": ("Read IOPS", "IOPS"), "write_iops": ("Write IOPS", "IOPS")}
HOSTS = "$HOME/.vast-test-bench/workbench.hosts"
DATA_DIR = tf.S3_PREFIX          # S3 only: the objects' prefix in the bucket (NFS folders: app/testfiles.py)
S3_SMALL = "vast-bench-s3-small/"   # S3 write IOPS: 4 KiB objects under their own prefix, deleted after the test
S3_SMALL_PER_THREAD = 2000          # objects each thread writes (again and again until the round's time is up)
MP_RE = re.compile(r"^/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)+$")
BUCKET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,62}$")
SYSTEM_DIRS = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var")
TUNING_READY = True
LIVE = "$HOME/.vast-test-bench/workbench-live.csv"          # elbencho --livecsv on the coordinator
S3ENV = "$HOME/.vast-test-bench/workbench-s3.env"           # S3 keys for one round: read and deleted at once
GiB = 1024 ** 3
# VAST fio guide order: sequential write, sequential read, random read, random write - random 4 KiB writes would
# fragment the files that the throughput read uses, so write IOPS goes last.
AREA_ORDER = ("write_tp", "read_tp", "read_iops", "write_iops")
IMPROVE = 1.03                # a change is kept when it is at least 3 % better
AB_ROUNDS = advisor.CONFIRM_ROUNDS + 1   # spread_reads,spread_writes comparison: rounds with the other setting

DEFAULTS: dict[str, Any] = {
    "clients": [],                 # client names; the first is the coordinator
    "port": 1619,                  # elbencho service port (S3 presets use 1617)
    "round_seconds": 60,
    # idle seconds: between rounds, between the write and the read areas, between protocols;
    # settle_max (2.1.17): the longest wait for the cluster to settle before reads that follow writes (0 = off: rw only)
    "cooldown": {"round": 0, "rw": 30, "proto": 30, "settle_max": 600},
    "protocols": {
        # nconnect: None = as in the mount settings (Clients · Mount); spread: add VAST multipath over every VIP
        # spread_ab: also measure the kept settings with and without spread_reads,spread_writes (NFSv3 only);
        # spread_rw: None = as the mount gives it, True/False = the faster setting a comparison found
        "nfs3": {"enabled": True, "path": "/mnt/vast-bench-nfs3", "read_ahead_kb": 16384, "budget_min": 15,
                 "nconnect": None, "spread": False, "spread_ab": False, "spread_rw": None, "goals": {}},
        "nfs4": {"enabled": False, "path": "/mnt/vast-bench-nfs4", "read_ahead_kb": 16384, "budget_min": 15,
                 "nconnect": None, "spread": False, "goals": {}},
        "s3": {"enabled": False, "bucket": "", "budget_min": 15, "goals": {}},
    },
    "targets": {"read_tp": {"on": True, "value": None}, "write_tp": {"on": True, "value": None},
                "read_iops": {"on": False, "value": None}, "write_iops": {"on": False, "value": None}},
    # elbencho settings: auto = the workbench picks and tunes them per goal; manual = these, as they are
    "elbencho": {"mode": "auto"},
}

# manual elbencho settings (a test plan's "elbencho settings" card): what each field starts at
ELB_MANUAL = {"iodepth": 4, "size_g": 40, "block": "1m", "threads": 256, "direct": True, "rand": False,
              "files": 100, "prefix": "file", "blockvarpct": 100,
              "auto_files": 0}       # 2.1.17: files in Auto mode's dataset; 0 = automatic (16, or 8 per client)
BLOCK_RE = re.compile(r"^(\d+)([kmKM])$")
PREFIX_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")


def block_bytes(b: str) -> int:
    m = BLOCK_RE.match(str(b or "").strip())
    return int(m.group(1)) * (1024 if m.group(2).lower() == "k" else 1024 ** 2) if m else 0


def elb_clean(raw: Any, errs: list[str]) -> dict:
    """The elbencho settings, checked. Auto keeps only the mode; manual keeps every field (defaults fill gaps)."""
    raw = raw if isinstance(raw, dict) else {}
    mode = str(raw.get("mode") or "auto").strip().lower()
    if mode not in ("auto", "manual"):
        errs.append("elbencho settings: auto or manual")
        mode = "auto"
    out: dict[str, Any] = {"mode": mode}
    for k, v in ELB_MANUAL.items():         # kept in auto mode too, so switching back to manual keeps the values
        out[k] = raw.get(k, v)
    if raw.get("size_g") in (None, "") and raw.get("size") not in (None, ""):
        out["size_g"] = re.sub(r"(?i)\s*gi?b?$", "", str(raw["size"]))

    def num(k, name, lo, hi):
        try:
            out[k] = _num(out[k], name, lo, hi, True)
        except ValueError as e:
            if mode == "manual":
                errs.append(str(e))
            out[k] = ELB_MANUAL[k]
    num("iodepth", "elbencho --iodepth (I/Os in flight per thread)", 1, 1024)
    num("size_g", "elbencho --size (GiB per file)", 1, 65536)
    num("threads", "elbencho --threads (threads per client)", 1, 4096)
    num("files", "elbencho number of files", 1, 100000)
    num("blockvarpct", "elbencho --blockvarpct (%)", 0, 100)
    try:
        out["auto_files"] = _num(out["auto_files"] if out["auto_files"] not in (None, "") else 0,
                                 "Files in the dataset (Auto)", 0, 4096, True)
    except ValueError as e:
        errs.append(str(e))
        out["auto_files"] = 0
    b = str(out["block"] or "").strip().lower()
    if not block_bytes(b) or not 4096 <= block_bytes(b) <= 1024 ** 3:
        if mode == "manual":
            errs.append(f"elbencho -b (block size): '{out['block']}' - a size such as 4k, 1m or 16m (4k to 1024m)")
        b = ELB_MANUAL["block"]
    out["block"] = b
    for k in ("direct", "rand"):
        v = out[k]
        out[k] = v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "on", "1")
    pre = str(out["prefix"] or "").strip()
    if not PREFIX_RE.match(pre):
        if mode == "manual":
            errs.append("elbencho file name: 1 to 40 letters, digits, . _ or - (such as file, for file1 to file100)")
        pre = ELB_MANUAL["prefix"]
    out["prefix"] = pre
    return out


def manual(s: dict) -> dict | None:
    """The plan's manual elbencho settings, or None in auto mode."""
    e = s.get("elbencho") or {}
    return e if e.get("mode") == "manual" else None


def spread_opts(o: str, on: bool) -> str:
    """Mount options with spread_reads,spread_writes added (on) or taken out (off)."""
    parts = [x for x in str(o or "").split(",") if x and x not in ("spread_reads", "spread_writes")]
    return ",".join(parts + (["spread_reads", "spread_writes"] if on else []))


# ---------------------------------------------------------------- settings

def merged(raw: dict | None) -> dict:
    out = copy.deepcopy(DEFAULTS)
    raw = raw if isinstance(raw, dict) else {}
    for k in ("clients", "port", "round_seconds"):
        if k in raw:
            out[k] = raw[k]
    out["cooldown"].update({k: v for k, v in (raw.get("cooldown") or {}).items() if k in out["cooldown"]})
    for p in PROTOS:
        out["protocols"][p].update({k: v for k, v in ((raw.get("protocols") or {}).get(p) or {}).items()
                                    if k in out["protocols"][p]})
    for a in AREAS:
        out["targets"][a].update({k: v for k, v in ((raw.get("targets") or {}).get(a) or {}).items() if k in ("on", "value")})
    if isinstance(raw.get("elbencho"), dict):
        out["elbencho"] = dict(raw["elbencho"])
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
    for k, name in (("round", "Cool-down between rounds (s)"), ("rw", "Cool-down between write and read (s)"),
                    ("proto", "Cool-down between protocols (s)"),
                    ("settle_max", "Longest wait for the cluster to settle before reads (s)")):
        v = chk(lambda: _num(s["cooldown"][k], name, 0, 3600, True))
        s["cooldown"][k] = v if v is not None else DEFAULTS["cooldown"][k]
    on = [p for p in PROTOS if s["protocols"][p].get("enabled")]
    if not on:
        errs.append("Tick at least one protocol")
    paths = {}
    for p in on:
        c, name = s["protocols"][p], PROTOS[p]
        goals = c.get("goals") if isinstance(c.get("goals"), dict) else {}
        clean: dict[str, dict] = {}
        for a, g in goals.items():
            if a not in AREAS or not isinstance(g, dict):
                errs.append(f"{name} goal '{a}': not a test area (read_tp, write_tp, read_iops, write_iops)")
                continue
            label, unit = AREAS[a]
            tv = chk(lambda: _num(g.get("target"), f"{name} {label} goal ({unit})", 0.001, 1e9, unit == "IOPS"))
            mv = chk(lambda: _num(g.get("minutes", 15), f"{name} {label} goal time (minutes)", 1, 1440, True))
            if tv is not None and mv is not None:
                clean[a] = {"target": tv, "minutes": mv}
        c["goals"] = clean
        if clean:
            c["budget_min"] = sum(g["minutes"] for g in clean.values())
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
        c["nconnect"] = None if c.get("nconnect") in (None, "") else chk(lambda: _num(c["nconnect"], f"{name} nconnect", 1, 64, True))
        c["spread"] = bool(c.get("spread"))
        if p == "nfs3":
            c["spread_ab"] = bool(c.get("spread_ab"))
            c["spread_rw"] = None if c.get("spread_rw") in (None, "") else bool(c.get("spread_rw"))
    s["elbencho"] = elb_clean(s.get("elbencho"), errs)
    need_global = [p for p in on if not s["protocols"][p].get("goals")]
    areas = [a for a in AREAS if s["targets"][a].get("on")] if need_global else []
    if need_global and not areas:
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
    """Every area that any enabled protocol tests (a protocol's own goals, or the global targets)."""
    out = [a for a in AREAS if s["targets"][a].get("on")] if any(
        not s["protocols"][p].get("goals") for p in enabled(s)) else []
    for p in enabled(s):
        out += [a for a in (s["protocols"][p].get("goals") or {}) if a not in out]
    return [a for a in AREAS if a in out]


def p_areas(s: dict, p: str) -> list[str]:
    """The areas one protocol tests: its goals (a test plan) or, without goals, the global targets."""
    g = s["protocols"][p].get("goals") or {}
    return [a for a in AREAS if a in g] if g else [a for a in AREAS if s["targets"][a].get("on")]


def target_for(s: dict, p: str, a: str) -> Any:
    g = (s["protocols"].get(p, {}).get("goals") or {}).get(a)
    if g:
        return g.get("target")
    return (s["targets"].get(a) or {}).get("value")


def minutes_for(s: dict, p: str, a: str) -> float | None:
    g = (s["protocols"].get(p, {}).get("goals") or {}).get(a)
    return float(g["minutes"]) if g and g.get("minutes") else None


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


SETTLE_S_PER_TB = 30          # before reads: at least 30 s per TB written since the last wait (then VMS near idle)
SETTLE_IDLE_GBS = 0.5         # "near idle" on the cluster: under 0.5 GB/s ...
SETTLE_IDLE_IOPS = 2000       # ... and under 2,000 IOPS, for SETTLE_IDLE_S in a row
SETTLE_IDLE_S = 20
PORT_IDLE_SHARE = 0.10        # a data port with under 10 % of its machine's busiest port carries "almost nothing"


def ports_script(devs: list[str]) -> str:
    """Byte counters of these network ports, read-only: RDMA traffic from the port's InfiniBand counters (the
    kernel's own counters miss it), else the kernel's. Prints @@PT|dev|ib|rcv|xmit (4-byte words) or
    @@PT|dev|net|rx|tx (bytes)."""
    lines = []
    for d in devs:
        q = shlex.quote(d)
        lines.append(f'd={q}; ib=$(ls /sys/class/net/$d/device/infiniband 2>/dev/null | head -1); '
                     'if [ -n "$ib" ]; then p=$(ls /sys/class/infiniband/$ib/ports 2>/dev/null | head -1); '
                     'c=/sys/class/infiniband/$ib/ports/$p/counters; '
                     'echo "@@PT|$d|ib|$(cat $c/port_rcv_data 2>/dev/null)|$(cat $c/port_xmit_data 2>/dev/null)"; '
                     'else s=/sys/class/net/$d/statistics; '
                     'echo "@@PT|$d|net|$(cat $s/rx_bytes 2>/dev/null)|$(cat $s/tx_bytes 2>/dev/null)"; fi')
    return "; ".join(lines) if lines else "true"


def parse_ports(out: str) -> dict:
    """dev -> (received bytes, sent bytes)."""
    res = {}
    for ln in out.splitlines():
        p = ln.strip().split("|")
        if len(p) == 5 and p[0] == "@@PT" and p[3].isdigit() and p[4].isdigit():
            k = 4 if p[2] == "ib" else 1
            res[p[1]] = (int(p[3]) * k, int(p[4]) * k)
    return res


def port_rates(a: dict, b: dict, secs: float, write: bool) -> dict:
    """dev -> GB/s in the round's direction (sent for writes, received for reads)."""
    if secs <= 0:
        return {}
    i = 1 if write else 0
    return {d: round(max(0, b[d][i] - a[d][i]) / secs / 1e9, 2) for d in b if d in a}


def idle_ports(rates: dict, devs: list[str]) -> list[str]:
    """The data ports that carried almost nothing while another port of the same machine carried real traffic."""
    top = max(rates.values() or [0])
    if top < 1.0:
        return []
    return [d for d in devs if d in rates and rates[d] < PORT_IDLE_SHARE * top]


def mount_spread(opts: str) -> dict:
    """Whether a mount's options carry spread_reads and spread_writes (VAST NFS driver)."""
    o = str(opts or "").split(",")
    return {"reads": "spread_reads" in o, "writes": "spread_writes" in o}


def lat_text(us: float | None) -> str:
    """Microseconds as people read them: 850 µs, 1.48 ms, 1.2 s."""
    if us is None:
        return "-"
    if us < 1000:
        return f"{us:.0f} µs"
    if us < 1e6:
        return f"{us / 1000:.2f} ms"
    return f"{us / 1e6:.2f} s"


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
        'H=$(elbencho --help-all 2>&1); for f in timelimit livecsv liveint hostsfile infloop blockvarpct latpercent9s; do '
        'echo "$H" | grep -q -- "--$f" && echo "@@WB|flag|$f"; done; else echo "@@WB|elbencho|"; fi',
        f'echo "@@WB|port|$( (ss -ltnH 2>/dev/null || netstat -ltn 2>/dev/null) | awk \'{{print $4}}\' | grep -c ":{int(port)}$")"',
        "V=$(dpkg-query -W -f='${Version}\\n' 'vastnfs*' 2>/dev/null | grep -v '^$' | head -1); "
        "[ -z \"$V\" ] && V=$(rpm -q --qf '%{VERSION}' vastnfs 2>/dev/null | grep -v 'not installed'); echo \"@@WB|vastnfs|$V\"",        # RDMA: devices under /sys/class/infiniband, and whether the NFS RDMA module is loaded or loadable
        'echo "@@WB|rdma|$(ls /sys/class/infiniband 2>/dev/null | wc -l)|$( (lsmod 2>/dev/null | grep -Eq \'^(rpcrdma|xprtrdma)\' && echo loaded) || '
        '(modinfo rpcrdma >/dev/null 2>&1 && echo available) || echo missing)"',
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
                 "A=$(ip -o -4 addr show dev \"$n\" 2>/dev/null | awk '{print $4}' | tr '\\n' ' '); "
                 'echo "@@WB|nic|$n|$(cat $d/operstate 2>/dev/null)|$(cat $d/speed 2>/dev/null)|$A"; done')
    lines.append('echo "@@WB|arp|$(sysctl -n net.ipv4.conf.all.arp_ignore 2>/dev/null)|$(sysctl -n net.ipv4.conf.all.arp_announce 2>/dev/null)'
                 '|$(sysctl -n net.ipv4.conf.all.rp_filter 2>/dev/null)"')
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
            nic = {"dev": rest[0], "state": rest[1], "speed": _int(rest[2])}
            if len(rest) > 3:
                nic["addrs"] = [a for a in rest[3].split() if a]
            f["nics"].append(nic)
        elif k == "arp" and len(rest) >= 3:
            f["sysctl"] = {"arp_ignore": _int(rest[0]), "arp_announce": _int(rest[1]), "rp_filter": _int(rest[2])}
        elif k == "route" and len(rest) >= 2:
            f["route"] = {"dev": rest[0], "speed": _int(rest[1]), "mtu": _int(rest[2]) if len(rest) > 2 else None}
        elif k == "tcp" and len(rest) >= 2:
            f["tcp"][rest[0]] = rest[1] == "ok"
        elif k == "rdma" and len(rest) >= 2:
            f["rdma"] = {"devices": _int(rest[0]) or 0, "module": rest[1].strip() or "missing"}
        elif k in ("nproc", "numa", "port"):
            f[k] = _int(rest[0] if rest else "")
        elif k == "mem":
            f[k] = _int(rest[0] if rest else "")
        else:
            f[k] = "|".join(rest).strip()
    return f


def _float(v: Any) -> float | None:
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def _int(v: str) -> int | None:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None          # /sys/class/net/*/speed is -1 when unknown


def path_script(vip: str | None) -> str:
    """Which tools are there, the data card's MTU and the path MTU to the first VIP. Read-only."""
    v = shlex.quote(vip) if vip else ""
    lines = [
        'echo "@@NP|iperf3|$(command -v iperf3 >/dev/null 2>&1 && echo 1 || echo 0)"',
        'echo "@@NP|tracepath|$(command -v tracepath >/dev/null 2>&1 && echo 1 || echo 0)"',
    ]
    if vip:
        lines += [
            f'D=$(ip -o route get {v} 2>/dev/null | sed -n "s/.* dev \\([^ ]*\\).*/\\1/p"); '
            '[ -n "$D" ] && echo "@@NP|mtu|$(cat /sys/class/net/$D/mtu 2>/dev/null)"',
            f'command -v tracepath >/dev/null 2>&1 && timeout 20 tracepath -n -m 8 {v} 2>/dev/null | '
            'grep -o "pmtu [0-9]*" | tail -1 | sed "s/pmtu /@@NP|pmtu|/"',
        ]
    return "; ".join(lines) + "; true"


def parse_path(out: str) -> dict:
    f: dict[str, Any] = {}
    for line in out.splitlines():
        if not line.startswith("@@NP|"):
            continue
        parts = line.strip().split("|")[1:]
        if len(parts) < 2:
            continue
        k, v = parts[0], parts[1]
        if k in ("iperf3", "tracepath"):
            f[k] = v == "1"
        elif k in ("mtu", "pmtu"):
            f[k] = _int(v)
    return f


def iperf_server_cmd(port: int) -> str:
    return (f"(timeout 30 iperf3 -s -1 -p {int(port)} >/dev/null 2>&1 &) ; "
            f"echo 'iperf3 server listening on port {int(port)}'")


def iperf_client_cmd(host: str, port: int) -> str:
    return f"timeout 30 iperf3 -c {shlex.quote(host)} -p {int(port)} -t 5 -P 4 -f g 2>&1 | tail -4"


def parse_iperf(out: str) -> float | None:
    """The receiver's total in Gbit/s from iperf3 -f g output."""
    best = None
    for line in out.splitlines():
        m = re.search(r"([\d.]+)\s+Gbits/sec.*receiver", line)
        if m:
            v = float(m.group(1))
            best = v if "[SUM]" in line or best is None else best
    return best


def s3small_delete_cmd(endpoint: str, bucket: str, threads: int) -> str:
    """Delete every small object the S3 write IOPS rounds could have written (missing ones are fine)."""
    return (f"elbencho -F --nodelerr -t {int(threads)} -n 1 -N {S3_SMALL_PER_THREAD} --s3objprefix {S3_SMALL} "
            f"--s3endpoints {shlex.quote(endpoint)} {shlex.quote(bucket)}")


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


def dataset_layout(want_bytes: int, n_clients: int, files: int = 0) -> tuple[int, int]:
    """(files or objects, GiB each) of the read dataset: the plan's number of files, else at least 16 and 8 per
    client; whole GiB each."""
    files = int(files) if files else max(16, 8 * n_clients)
    return files, max(1, math.ceil(want_bytes / files / GiB))


def s3_parts_note(files: int, size_g: int, block: str) -> str:
    """The environment check's line on the S3 dataset's upload parts."""
    fit = s3parts.fit_block(block, size_g * GiB)
    n = s3parts.part_count(size_g * GiB, s3parts.size_bytes(fit))
    if fit == block:
        return (f"{files} objects of {size_g} GiB, uploaded in {n:,} parts of {block} each; S3 allows "
                f"{s3parts.S3_MAX_PARTS:,} parts per object")
    return (f"{files} objects of {size_g} GiB would need more than {s3parts.S3_MAX_PARTS:,} parts of {block} each, "
            f"more than S3 allows, so S3 writes use {fit} parts ({n:,} per object). Write tuning skips block sizes "
            f"that are too small for these objects")


def data_dir(mp: str, proto: str) -> str:
    return tf.data_dir(mp, proto)


def mkdata_cmd(mp: str, proto: str) -> str:
    d, q = data_dir(mp, proto), shlex.quote(mp)
    return (f'mountpoint -q {q} || {{ echo "{mp} is not mounted"; exit 1; }}; '
            f'{tf.make_cmd(mp, proto)} && echo "dataset folder {d} ready"')


def rmdata_cmd(mp: str, proto: str) -> str:
    """Only while the mount point really is mounted, and only the workbench's own folders in it: this protocol's
    folder, the folder older versions used (vast-bench-<protocol>), and benchmark-test-files itself only if empty."""
    q = shlex.quote(mp)
    out = (f'mountpoint -q {q} || {{ echo "{mp} is not mounted - nothing deleted (the dataset is on the VAST view, '
           f'mount it again to delete it)"; exit 1; }}; rc=0; ')
    for d in tf.owned_dirs(mp, proto):
        dq = shlex.quote(d)
        out += (f'if [ -d {dq} ]; then echo "deleting {d} ($(du -sh {dq} 2>/dev/null | cut -f1))"; '
                f'rm -rf -- {dq} && echo "deleted" || rc=1; else echo "nothing to delete: {d} does not exist"; fi; ')
    r = shlex.quote(tf.root(mp))
    return out + f'rmdir {r} 2>/dev/null; [ "$rc" = 0 ]'


# ---------------------------------------------------------------- the workbench

class Deps:
    """What the workbench needs from the app (main.py), so this module doesn't import it."""
    def __init__(self, *, sessions: Callable[[], list], sh: Callable[..., Awaitable[tuple[int, str]]],
                 ctx_for: Callable[[Any, int], dict], cfg: Callable[[], dict], outputs: Callable[[], dict],
                 vip_ips: Callable[[], list], vms: Callable[[], Any], cluster_info: Callable[[Any], Awaitable[dict]],
                 expected: Callable[[], dict], results_dir: Callable[[], Path],
                 start_run: Callable[[dict, list], dict] | None = None,
                 cluster_samples: Callable[[float, float], Awaitable[list]] | None = None,
                 s3: Callable[[], dict] | None = None):
        self.sessions, self.sh, self.ctx_for, self.cfg, self.outputs = sessions, sh, ctx_for, cfg, outputs
        self.vip_ips, self.vms, self.cluster_info, self.expected, self.results_dir = vip_ips, vms, cluster_info, expected, results_dir
        self.start_run, self.cluster_samples, self.s3 = start_run, cluster_samples, s3


ACTIVE = ("checking", "preparing", "tuning", "restoring")


class Workbench:
    def __init__(self, deps: Deps):
        self.d = deps
        self.phase = "idle"       # idle | planned | checking | check_failed | preparing | tuning | restoring | done | stopped | failed
        self.settings: dict = merged(self._load("settings"))
        self.plan: dict | None = None
        self.site_only = False   # a whole-site check (no plan): no goal rows, the workbench settings are put back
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
        self._skip = ""                 # "area" | "protocol": move on after the current round
        self._busy: list = []
        self.series: list[dict] = []    # live points {i, t, src: client|cluster, bw (GB/s), iops}
        self.sseq = 0
        self.rounds: list[dict] = []    # one per elbencho round (chart markers, the rounds table)
        self.results: dict = {}         # proto -> area -> {target, best (round), reached, limit}
        self.proposal: dict | None = None
        self._decision = asyncio.Event()
        self._opts: dict[str, str] = {}  # proto -> mount options after an approved remount
        # 2.1.19: what each round ran with, for the runbook: proto -> machine -> {command, path, read_ahead_kb, options}
        self.mounts: dict[str, dict] = {}
        self.setup: dict = {}           # elbencho services: port, coordinator, hosts (host:port), hostsfile
        self.dataset_cmds: dict[str, str] = {}   # proto -> the dataset write (the files the reads use)
        self._written: dict[str, float] = {}   # bytes written per protocol since the last settle wait
        self.spread_ab: dict | None = None   # NFSv3 with/without spread_reads,spread_writes (a plan setting)
        self._cooled = 0.0              # seconds spent cooling down (not taken from the budgets)
        last = self._load("last")       # the last finished test: its rounds stay for the report after a restart
        if last.get("rounds"):
            self.rounds, self.results, self.plan = last["rounds"], last.get("results") or {}, last.get("plan")
            self.phase = last.get("phase") or "done"
        self.checked_at = ""            # when the last environment check finished (its facts feed new plans' advice)
        self.path: dict = {"rows": [], "at": "", "running": False}   # the network path check (tracepath, iperf3)
        self._path_task: asyncio.Task | None = None
        # live progress of the read-only checks, for the screens: {"env"|"path": {started, finished, done, total,
        # step, machines: {name: waiting|running|ok|warn|fail}}}
        self.progress: dict[str, dict] = {}
        saved = self._load("facts")     # the last environment check, kept across restarts
        if not self.facts and isinstance(saved.get("facts"), dict):
            self.facts, self.cluster = saved["facts"], saved.get("cluster") or {}
            self.checks = saved.get("checks") or []
            self.checked_at = saved.get("at") or ""
        if isinstance(saved.get("path"), dict):
            self.path = {**saved["path"], "running": False}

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

    def _save_facts(self) -> None:
        """Keep what the last checks found, so the advice for new plans can use it after a restart."""
        try:
            self._file("facts").write_text(json.dumps({"facts": self.facts, "cluster": self.cluster, "checks": self.checks,
                                                       "at": self.checked_at, "path": {**self.path, "running": False}}, indent=1))
        except OSError:
            pass

    def _src(self, phase: str, coro):
        """Run coro with the command log saying who started its commands: the plan (when a plan started this) or the
        workbench, the phase, and the protocol, goal and round at that moment."""
        base = journal._source("")[0] or "Automatic test"

        async def go():
            journal.SOURCE.set(lambda: {"source": f"{base} · {phase}", "stage": {
                k: v for k, v in (("protocol", PROTOS.get(self.stage.get("proto"), "")),
                                  ("goal", AREAS.get(self.stage.get("area"), ("",))[0] if self.stage.get("area") else ""),
                                  ("round", self.stage.get("round"))) if v}})
            return await coro
        return go()

    def save_settings(self, s: dict) -> None:
        self.settings = s
        self._file("settings").write_text(json.dumps(s, indent=1))

    # ---- log

    def log(self, msg: str, lvl: str = "info") -> None:
        self.seq += 1
        self.events.append({"i": self.seq, "t": time.time(), "lvl": lvl, "msg": msg})
        if len(self.events) > 3000:
            del self.events[:500]

    # ---- progress of the read-only checks

    def _prog_start(self, key: str, names: list[str], total: int, step: str = "") -> dict:
        self.progress[key] = {"started": time.time(), "finished": None, "done": 0, "total": max(int(total), 1),
                              "step": step, "machines": {n: "waiting" for n in names}}
        return self.progress[key]

    def _prog(self, key: str, step: str | None = None, done: int = 0, machine: str | None = None,
              state: str | None = None) -> None:
        pr = self.progress.get(key)
        if not pr:
            return
        if step is not None:
            pr["step"] = step
        if done:
            pr["done"] = min(pr["total"], pr["done"] + done)
        if machine is not None and state and machine in pr["machines"]:
            old = pr["machines"].get(machine)
            # a machine's state only gets worse once it has a result (ok -> warn -> fail)
            rank = {"ok": 1, "warn": 2, "fail": 3}
            if old in rank and state in rank and rank[state] < rank[old]:
                return
            pr["machines"][machine] = state

    def _prog_end(self, key: str) -> None:
        pr = self.progress.get(key)
        if not pr:
            return
        pr["finished"] = time.time()
        pr["done"] = pr["total"]
        pr["step"] = ""
        for n, st in pr["machines"].items():
            if st in ("waiting", "running"):
                pr["machines"][n] = "skipped"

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
                "realistic": self.cluster.get("realistic") or {}, "suggest": self.cluster.get("suggest") or {},
                "advice": self.cluster.get("advice") or [], "checked_at": self.checked_at,
                "path": self.path, "progress": self.progress, "now": time.time(),
                "rounds": self.rounds, "results": self.results, "proposal": self.proposal, "skip": self._skip}

    def series_since(self, since: int) -> dict:
        return {"points": [x for x in self.series if x["i"] > since], "sseq": self.sseq}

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

    def _options(self, proto: str) -> str:
        """The mount options: an approved remount's, else the mount settings' with the workbench's nconnect and
        VAST multipath (remoteports over every VIP) on top."""
        if self._opts.get(proto):
            return self._opts[proto]
        c = self.settings["protocols"][proto]
        o = str((self.d.cfg().get(MOUNT_SECTION[proto]) or {}).get("options", "") or "")
        if c.get("nconnect"):
            o = re.sub(r"nconnect=[^,]*", f"nconnect={int(c['nconnect'])}", o) if "nconnect=" in o \
                else (o + ("," if o else "") + f"nconnect={int(c['nconnect'])}")
        ips = self.d.vip_ips()
        if c.get("spread"):
            if len(ips) > 1 and "remoteports" not in o:
                o += ("," if o else "") + f"remoteports={ips[0]}-{ips[-1]}"
            # NFSv3 only: let one file's reads and writes use every connection (VAST multipath)
            if proto == "nfs3" and "remoteports" in o and "spread_reads" not in o:
                o += ",spread_reads,spread_writes"
        if proto == "nfs3" and c.get("spread_rw") is not None:     # the faster setting a comparison found
            o = spread_opts(o, bool(c["spread_rw"]))
        return o

    def _mount(self, proto: str, s, idx: int) -> dict:
        """The protocol's mount section from the config, with the workbench's mount point and read-ahead."""
        cfg, c = self.d.cfg(), self.settings["protocols"][proto]
        name = MOUNT_SECTION[proto]
        sec = {**(cfg.get(name) or {}), "mount_point": c["path"], "read_ahead_kb": c["read_ahead_kb"]}
        sec["options"] = self._options(proto)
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
            par = p_areas(s, p)
            per_area = c["budget_min"] / max(1, len(par))
            pr: dict[str, Any] = {"proto": p, "name": PROTOS[p], "budget_min": c["budget_min"],
                                  "areas": [{"area": a, "label": AREAS[a][0], "target": target_for(s, p, a),
                                             "target_text": fmt_target(a, target_for(s, p, a)),
                                             "minutes": round(minutes_for(s, p, a) or per_area, 1)} for a in par]}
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
            steps.append({"proto": p, "what": f"{PROTOS[p]}: write the dataset",
                          "detail": "large shared " + ("objects" if p == "s3" else "files") + ": about 4 TB per DBox or "
                                    "twice the clients' memory (at least 64 GB per client), whichever is larger, written "
                                    "in full once before the goals' clock starts; it also counts as the first write round"})
            ar_order = [x for x in AREA_ORDER if any(a["area"] == x for a in pr["areas"])]
            man = manual(s)
            for a in sorted(pr["areas"], key=lambda a: ar_order.index(a["area"])):
                if man:
                    steps.append({"proto": p, "what": f"{PROTOS[p]}: measure {a['label'].lower()} against {a['target_text']}",
                                  "detail": f"the plan's manual elbencho settings, as they are: about {a['minutes']:g} min, "
                                            "the median of the rounds is the result"})
                    continue
                steps.append({"proto": p, "what": f"{PROTOS[p]}: tune {a['label'].lower()} to {a['target_text']}",
                              "detail": f"about {a['minutes']:g} min (about {advisor.rounds_for(a['minutes'], s['round_seconds'])} "
                                        f"rounds of {s['round_seconds']} s): threads"
                                        + (", queue depth" if p != "s3" else "") + (", block size" if a["area"].endswith("_tp") else "")
                                        + (", one buffered read round shown apart" if a["area"] == "read_tp" and p != "s3" else "")
                                        + f"; then the kept settings at least {advisor.CONFIRM_ROUNDS} more times - the "
                                          "result is the median of those rounds"})
            if p == "nfs3" and c.get("spread_ab"):
                ab_min = len(pr["areas"]) * AB_ROUNDS * (s["round_seconds"] + advisor.ROUND_OVERHEAD_S) / 60
                pr["spread_ab_min"] = round(ab_min, 1)
                steps.append({"proto": p, "what": f"{PROTOS[p]}: compare with and without spread_reads,spread_writes",
                              "detail": f"remount with the other setting, then each goal's kept settings "
                                        f"{AB_ROUNDS} more times (about {ab_min:.0f} min, not taken from the "
                                        "goals' time); the faster setting (at least 3 % on average) is kept for the "
                                        "plan's next run"})
                out["total_min"] += ab_min
            steps.append({"proto": p, "what": f"{PROTOS[p]}: clean up",
                          "detail": "delete the dataset" + ("" if p == "s3" else ", restore read-ahead, unmount")})
            out["protocols"].append(pr)
            out["total_min"] += c["budget_min"]
        cd = s["cooldown"]
        out["notes"].append(f"Cool-down: {cd['round']} s between rounds, {cd['rw']} s between write and read, "
                            f"{cd['proto']} s between protocols - none of it is taken from a protocol's budget "
                            "(the budget's clock stops while cooling down).")
        rw = any(a.startswith("write") for a in ar) and any(a.startswith("read") for a in ar)
        cool = sum(int(s["protocols"][p]["budget_min"] * 60 / s["round_seconds"]) * cd["round"] + (cd["rw"] if rw else 0)
                   for p in enabled(s))
        out["total_min"] = round(out["total_min"] + (cool + cd["proto"] * max(0, len(enabled(s)) - 1)) / 60, 1)
        steps.append({"what": "Stop the elbencho services and remove the hostsfile", "detail": ""})
        steps.append({"what": "Results", "detail": "best result per protocol and area, against the target; report on request"})
        if missing:
            out["notes"].append(f"Not connected: {', '.join(missing)} - connect them on Get ready › Machines before Start")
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
        # one step per machine, then one for the cluster
        self._prog_start("env", list(s["clients"]), len(sessions) + 1,
                         f"Reading the machines (0 of {len(sessions)} done)" if sessions else "Reading the cluster")
        for n in missing:
            self._row(n, "Console", "fail", "not connected - connect it on Get ready › Machines")
            self._prog("env", machine=n, state="fail")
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

        probed = [0]

        async def probe(x) -> tuple[Any, dict, str]:
            self._prog("env", machine=x.client["name"], state="running")
            try:
                return await _probe(x)
            finally:
                probed[0] += 1
                self._prog("env", done=1, step=f"Reading the machines ({probed[0]} of {len(sessions)} done)")

        async def _probe(x) -> tuple[Any, dict, str]:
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
                self._row(n, "elbencho", "fail", "not installed - Get ready › Machines › Missing packages › Install")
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
                m = re.search(r"nconnect=(\d+)", opts)
                if m and int(m.group(1)) > 16 and not f.get("vastnfs"):
                    self._row(n, f"{PROTOS[p]} mount", "fail", f"nconnect={m.group(1)}: the Linux NFS client allows at most 16 "
                                                              "(more needs the VAST NFS driver)")
                if re.search(r"remoteports|spread_", opts) and not f.get("vastnfs"):
                    self._row(n, f"{PROTOS[p]} mount", "fail", "the mount options use VAST multipath (remoteports / spread_*), "
                                                              "but the VAST NFS driver is not installed")
                self._check_localports(n, p, x, f, opts)
        if len(set(versions.values())) > 1:
            self._row("Clients", "elbencho versions", "warn", "differ: " + "; ".join(f"{k} {v}" for k, v in versions.items()))
        for x in sessions:
            n = x.client["name"]
            mine = [r["status"] for r in self.checks if r["group"] == n]
            self._prog("env", machine=n, state="fail" if "fail" in mine else "warn" if "warn" in mine else "ok")

        self._prog("env", step="Reading the cluster")
        try:
            await self._check_vms(vip)
        finally:
            self._prog("env", done=1)
        self._estimate()
        self._suggest()
        self._advise()
        self._prog_end("env")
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
                  else "no tenant VIPs - set up the test area first (Get ready › Test area)")
        out = self.d.outputs()
        obj = lambda k: out.get(k) if isinstance(out.get(k), dict) else {}  # noqa: E731
        view = obj("view")
        if not view.get("id"):
            self._row(G, "View", "fail", "no view - set up the test area first (Get ready › Test area)")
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
                      "(Get ready › Test area › Speed limits)" if lim else f"policy {pol.get('name') or pol_id}: no limits")
        else:
            self._row(G, "QoS", "ok", "no QoS policy on the view")

    def _check_localports(self, n: str, p: str, x, f: dict, opts: str) -> None:
        """2.1.11: localports= sends a mount's connections out of every data port of the machine."""
        sec = self.d.cfg().get(MOUNT_SECTION[p]) or {}
        item = f"{PROTOS[p]} data ports"
        ports = lpm.data_ports(f.get("nics") or [], (f.get("route") or {}).get("dev"), x.client.get("host"))
        if not lpm.enabled(sec):
            if len(ports) >= 2 and f.get("vastnfs"):
                self._row(n, item, "warn", f"{len(ports)} data ports ({', '.join(q['dev'] for q in ports)}), but the mount uses "
                          "only one: turn on localports (Get ready › Network and mounts › Mount settings) to use them all")
            return
        spec = str(self.d.ctx_for(x, 0).get("client", {}).get("localports") or "").strip()
        if not f.get("vastnfs"):
            self._row(n, item, "fail", "localports is on, but the VAST NFS driver is not installed: install it "
                      "(Machines › Missing packages) or turn localports off")
            return
        if not spec:
            seen = lpm.suggest(f.get("nics") or [], (f.get("route") or {}).get("dev"), x.client.get("host"))
            if seen:
                self._row(n, item, "ok", f"no ports saved: they are found right before each mount (now {seen})")
            else:
                self._row(n, item, "warn", "no ports saved, and the check sees fewer than two data ports: the mount will "
                          "look again right before mounting and goes without localports if it finds fewer than two")
            for note in lpm.arp_notes(f.get("sysctl") or {}):
                self._row(n, f"{PROTOS[p]} data ports (ARP)", "warn", note + " - localports needs it over TCP and RDMA alike")
            return
        try:
            want = lpm.parse_spec(spec)
        except ValueError as e:
            self._row(n, item, "fail", f"localports={spec}: {e}")
            return
        have_ip = {a.split("/")[0]: q["dev"] for q in f.get("nics") or [] for a in q.get("addrs") or []}
        have_dev = {q["dev"]: q for q in f.get("nics") or []}
        known = any("addrs" in q for q in f.get("nics") or [])
        missing = [w for w in want if (w not in have_ip if re.fullmatch(r"[\d.]+", w) else w not in have_dev)] if known else []
        if missing:
            self._row(n, item, "fail", f"localports={spec}: {', '.join(missing)} is not on this machine; the mount would "
                      "fail - check the addresses under Network and mounts › Data ports")
            return
        # an interface name with no address, or one that is down, fails the mount (VAST NFS driver docs)
        idle = [w for w in want if w in have_dev and (not have_dev[w].get("addrs") or have_dev[w].get("state") == "down")] if known else []
        if idle:
            self._row(n, item, "fail", f"localports={spec}: {', '.join(idle)} has no IPv4 address or is down; the mount "
                      "would fail - bring it up with an address, or list another port")
            return
        if len(want) < 2:
            self._row(n, item, "warn", f"localports={spec} names one port: it only helps with two or more data ports")
        else:
            self._row(n, item, "ok", f"localports={spec} ({len(want)} ports)")
        for note in lpm.arp_notes(f.get("sysctl") or {}):                 # every transport, RDMA too
            self._row(n, f"{PROTOS[p]} data ports (ARP)", "warn", note + " - localports needs it over TCP and RDMA alike")
        if "proto=rdma" not in opts:
            for note in lpm.tcp_notes(f.get("sysctl") or {}) or ["make sure each port has a routing rule"]:
                self._row(n, f"{PROTOS[p]} data ports (TCP)", "warn" if note.startswith("the strict") else "info",
                          note + "; over TCP, localports also needs policy-based (source) routing on the machine, "
                          "see the VAST NFS driver guide")

    def _estimate(self) -> None:
        """What the hardware allows, against the targets (throughput only: there is no simple IOPS ceiling)."""
        s, G = self.settings, "Estimate"
        cfg = self.d.cfg()
        lp_on = any(lpm.enabled(cfg.get(MOUNT_SECTION[p]) or {}) for p in enabled(s) if p in MOUNT_SECTION)
        entry = {c.get("name"): c for c in cfg.get("clients") or [] if isinstance(c, dict)}
        speeds, ports_used, more = [], 0, 0
        for name, f in self.facts.items():
            sp = (f.get("route") or {}).get("speed")
            n_ports = max(1, lpm.count((entry.get(name) or {}).get("localports") or "")) if lp_on and f.get("vastnfs") else 1
            n_data = len(lpm.data_ports(f.get("nics") or [], (f.get("route") or {}).get("dev"), (entry.get(name) or {}).get("host")))
            if n_ports == 1 and n_data >= 2:
                more += 1
            speeds.append(sp * n_ports if sp else None)
            ports_used += n_ports if sp else 0
        known = [x for x in speeds if x]
        client_gbs = sum(known) / 8 / 1000 if known else None      # Mb/s -> GB/s
        if client_gbs:
            self._row(G, "Clients' network", "ok", f"{client_gbs:,.1f} GB/s ({ports_used} client data port(s) in use"
                      f"{'' if len(known) == len(speeds) else f'; {len(speeds) - len(known)} unknown'})"
                      + (f"; {more} machine(s) have a second data port the mount does not use: localports would add it"
                         if more else ""))
        hw = self.cluster.get("hw") or {}
        nodes = hw.get("eboxes") or hw.get("cnodes")
        fe = (nodes or 0) * (hw.get("fe_ports") or 0) * (hw.get("fe_speed") or 0) / 8
        if fe:
            self._row(G, "Cluster front-end network", "ok", f"{fe:,.0f} GB/s ({nodes} × {hw['fe_ports']} × {hw['fe_speed']} Gb; "
                      "an upper bound, real throughput is lower)")
        exp = self.d.expected() or {}
        qos = self.cluster.get("qos") or {}
        self.cluster["estimate"] = {"client_gbs": client_gbs, "nics": len(known), "fe_gbs": fe or None,
                                    "fe_text": f"{nodes} × {hw.get('fe_ports')} × {hw.get('fe_speed')} Gb" if fe else "",
                                    "expected": {k: exp.get(k) for k in ("read_gbps", "write_gbps", "basis")}}
        real: dict[str, Any] = {}
        for a, qk, ek in (("read_tp", "max_reads_bw_mbps", "read_gbps"), ("write_tp", "max_writes_bw_mbps", "write_gbps")):
            if a not in areas(s):
                continue
            t = max(float(target_for(s, p, a)) for p in enabled(s) if a in p_areas(s, p))
            label = AREAS[a][0]
            if exp.get(ek):
                self._row(G, f"{label}: expected", "ok", f"{float(exp[ek]):g} GB/s (Performance report settings"
                          + (f": {exp['basis']}" if exp.get("basis") else "") + ")")
            r = self._realistic(a, client_gbs, fe, exp.get(ek), qos.get(qk))
            if getattr(self, "site_only", False):   # no plan, so no goal to compare: keep the ceiling only
                if r:
                    real[a] = r
                continue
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
        # the read dataset: from memory, DBoxes, the realistic write speed and the quota only - never from the goals'
        # minutes or from which goals run, so re-running one goal writes the same dataset
        mem = sum(f.get("mem") or 0 for f in self.facts.values())
        wr = self._realistic("write_tp", client_gbs, fe, exp.get("write_gbps"), qos.get("max_writes_bw_mbps"))
        ds = advisor.dataset_plan(mem, hw.get("dboxes") or hw.get("eboxes"), len(self.facts) or len(s["clients"]),
                                  wr["value"] if wr else None, self.cluster.get("quota_free"), len(enabled(s)))
        self.cluster["dataset"] = ds
        self.cluster["dataset_bytes"] = ds["bytes"]
        why = ("about 4 TB per DBox" if ds["target"] > ds["floor"] else "twice the clients' memory, at least 64 GB per client")
        self._row(G, "Read dataset", "warn" if ds["capped_by"] else "ok",
                  f"{fmt_bytes(ds['bytes'])} per protocol ({why}); written once before the goals start, in about "
                  f"{ds['write_min']:g} min that the goals' minutes don't pay for" + (f". {ds['warning']}" if ds["warning"] else ""))
        if "s3" in enabled(s):
            files, size_g = dataset_layout(int(ds["bytes"]), len(self.facts) or len(s["clients"]))
            self._row(G, "S3 upload part size", "ok", s3_parts_note(files, size_g, self._start_cfg("s3", "write_tp")["block"]))

    def _advise(self) -> None:
        """Best-practice advice for this plan and environment, each with a reason and its source (advisor.py)."""
        s = self.settings
        goals = [{"protocol": p, "area": a, "target": target_for(s, p, a), "minutes": minutes_for(s, p, a)}
                 for p in enabled(s) for a in p_areas(s, p)]
        ctx = {"tool": getattr(self, "tool", None) or "elbencho", "goals": goals, "round_seconds": s["round_seconds"], "facts": self.facts,
               "client_names": list(s.get("clients") or []),
               "cluster": self.cluster, "mount_opts": self.cluster.get("mount_opts") or {},
               "localports": {p: lpm.enabled(self.d.cfg().get(sec) or {}) for p, sec in MOUNT_SECTION.items()},
               "read_ahead_kb": {p: s["protocols"][p].get("read_ahead_kb") for p in ("nfs3", "nfs4")},
               "vip_count": len(self.d.vip_ips() or []), "clients": len(s["clients"])}
        try:
            self.cluster["advice"] = advisor.advise(ctx)
        except Exception as e:  # noqa: BLE001 - advice must never stop a test
            self.cluster["advice"] = []
            self.log(f"Advice: {type(e).__name__}: {e}", "warn")

    def _suggest(self) -> None:
        """nconnect, VAST multipath and read-ahead for each NFS protocol, from what the check found.
        - nconnect: the advisor's one rule (advisor.nconnect_for): about 8 per 100 Gb on TCP, 2 per 100 Gb (at
          least 8) on RDMA, never above the client's maximum (16 for the Linux NFS client, 64 for the VAST NFS driver).
        - multipath: a plain nconnect mount talks to one VIP, so one CNode; the VAST NFS driver's remoteports spreads
          the connections over every VIP in the pool, and on NFSv3 spread_reads/spread_writes spread one file's I/O.
        - read-ahead: VAST suggests 4096 KB and up to 15360 KB for streaming reads; Linux's default since 5.4 is
          128 KB. Only the buffered read round (shown apart) uses it: every goal figure is direct I/O."""
        s, out = self.settings, {}
        self.cluster["suggest"] = out
        if not self.facts:
            return
        speeds = [(f.get("route") or {}).get("speed") for f in self.facts.values()]
        known = [x for x in speeds if x]
        nic = min(known) / 1000 if known else None                    # Mb/s -> Gb/s, the slowest client
        vast = bool(self.facts) and all(f.get("vastnfs") for f in self.facts.values())
        ips = self.d.vip_ips()
        hw = self.cluster.get("hw") or {}
        nodes = hw.get("eboxes") or hw.get("cnodes") or self.cluster.get("cnodes")
        nclients = len(self.facts)
        for p in [x for x in enabled(s) if x != "s3"]:
            c = s["protocols"][p]
            opts = (self.cluster.get("mount_opts") or {}).get(p, "")
            m = re.search(r"nconnect=(\d+)", opts)
            cur_nc = int(m.group(1)) if m else 1
            level, nc, nc_why = advisor.nconnect_verdict(cur_nc, nic, vast, "proto=rdma" in opts)
            if level == "ok":
                nc, nc_why = cur_nc, "already enough: " + nc_why
            cur_sp = bool(re.search(r"remoteports|spread_", opts))
            if cur_sp and p == "nfs3" and vast and "spread_reads" not in opts:
                cur_sp, sp, sp_why = False, True, ("remoteports already spreads the connections over the VIPs; "
                                                   "spread_reads and spread_writes also spread one file's I/O over them")
            elif cur_sp:
                sp, sp_why = True, "the mount options already spread the connections over the VIPs"
            elif vast and len(ips) > 1:
                sp, sp_why = True, (f"one mount talks to one VIP, so one CNode; remoteports={ips[0]}-{ips[-1]} spreads every "
                                    f"client's connections over all {len(ips)} VIPs" + (f" and {nodes} CNodes" if nodes else ""))
            elif not vast and nodes and nclients < nodes:
                sp, sp_why = False, (f"without the VAST NFS driver each mount uses one VIP, so {nclients} client(s) reach at "
                                     f"most {nclients} of the {nodes} CNodes - install the VAST NFS client (vastnfs) to "
                                     "spread them")
            elif not vast:
                sp, sp_why = False, "needs the VAST NFS driver (not installed on every client)"
            else:
                sp, sp_why = False, "the VIP pool has a single VIP"
            m = re.search(r"rsize=(\d+)", opts)
            rsize_kb = int(m.group(1)) // 1024 if m else 1024
            if "read_tp" in areas(s):
                ra = max(4096, min(15360, nc * rsize_kb))
                ra_why = (f"VAST suggests 4096 KB and up to 15360 KB for streaming reads; {nc} connection(s) × one "
                          f"{rsize_kb} KB read each keeps every connection busy on sequential buffered reads (Linux's "
                          "default is 128 KB). Only the buffered read round, shown apart, uses it")
                if ra <= c["read_ahead_kb"] <= 65536:
                    ra, ra_why = c["read_ahead_kb"], (f"already enough: at least {nc} × {rsize_kb} KB for {nc} connection(s), "
                                                      "and within VAST's useful maximum of 65536 KB")
            else:
                ra = c["read_ahead_kb"]
                ra_why = "no read-throughput target: only that area's buffered round uses read-ahead (the rest is direct I/O)"
            out[p] = {"nconnect": {"cur": cur_nc, "value": nc, "why": nc_why, "set": c.get("nconnect")},
                      "spread": {"cur": cur_sp, "value": sp, "why": sp_why, "possible": vast and len(ips) > 1,
                                 "option": (f"remoteports={ips[0]}-{ips[-1]}" + (",spread_reads,spread_writes"
                                                                                  if p == "nfs3" else "")) if ips else ""},
                      "read_ahead": {"cur": c["read_ahead_kb"], "value": ra, "why": ra_why},
                      "vastnfs": vast}
            diff = [f"nconnect {cur_nc} → {nc}" if nc != cur_nc else "",
                    "spread over all VIPs" if sp and not cur_sp else "",
                    f"read-ahead {c['read_ahead_kb']} → {ra} KB" if ra != c["read_ahead_kb"] else ""]
            diff = [x for x in diff if x]
            self.log(f"Suggestion · {PROTOS[p]}: " + (", ".join(diff) if diff else "the mount settings already fit this environment"),
                     "warn" if diff else "ok")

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

    # ---- network path check (tracepath for the path MTU, iperf3 between the machines)

    IPERF_PORT = 5299

    def start_path_check(self, names: list[str]) -> None:
        if self.active or (self._path_task and not self._path_task.done()):
            raise RuntimeError("A check or a test is running - wait for it to finish")
        self.path = {"rows": [], "at": "", "running": True, "clients": list(names)}
        self._prog_start("path", list(names), max(1, 2 * len(names) - 1), "Starting")
        self._path_task = asyncio.create_task(self._src("site checks", self._path_wrap(names)))

    async def _path_wrap(self, names: list[str]) -> None:
        try:
            await self.path_check(names)
        except Exception as e:  # noqa: BLE001
            self.path["rows"].append({"group": "Network path", "item": "Check", "status": "fail",
                                      "detail": f"{type(e).__name__}: {e}"})
        self._prog_end("path")
        self.path["running"] = False
        self.path["at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self._save_facts()

    def _prow(self, group: str, item: str, status: str, detail: str = "", **extra) -> None:
        self.path["rows"].append({"group": group, "item": item, "status": status, "detail": detail, **extra})
        self._prog("path", machine=group, state=status if status in ("ok", "warn", "fail") else None)
        self.log(f"Network path · {group} · {item}: {detail}", {"ok": "ok", "warn": "warn", "fail": "err"}.get(status, "info"))

    async def path_check(self, names: list[str]) -> None:
        """Read-only: path MTU to the first VIP (tracepath) and TCP throughput from each machine to the first one (iperf3)."""
        sessions, missing = self._sessions_for(names)
        if "path" not in self.progress or self.progress["path"].get("finished"):
            self._prog_start("path", list(names), max(1, 2 * len(sessions) - 1))
        # tracepath on each machine, then iperf3 from each other machine to the first one
        self.progress["path"]["total"] = max(1, len(sessions) + max(0, len(sessions) - 1))
        for n in missing:
            self._prow(n, "Console", "fail", "not connected - connect it on Get ready › Machines")
        if not sessions:
            return
        ips = self.d.vip_ips()
        vip = ips[0] if ips else None
        tools: dict[str, dict] = {}
        for x in sessions:
            n = x.client["name"]
            self._prog("path", step=f"Path MTU from {n}", machine=n, state="running")
            script = path_script(vip)
            rc, out = await self._run(x, script, display=f"network path check: tools, MTU, path MTU to {vip or 'the VIPs'}", timeout=45)
            f = parse_path(out)
            tools[n] = f
            nic = (self.facts.get(n) or {}).get("route") or {}
            mtu = f.get("mtu") or nic.get("mtu")
            if not vip:
                self._prow(n, "Path MTU", "warn", "no tenant VIPs yet - set up the test area first")
            elif not f.get("tracepath"):
                self._prow(n, "Path MTU", "warn", "tracepath is not installed (package iputils-tracepath or iputils)")
            elif f.get("pmtu"):
                pm = f["pmtu"]
                low = mtu and pm < mtu
                self._prow(n, "Path MTU", "warn" if low else "ok",
                           f"{pm} bytes to {vip}" + (f", but the card uses {mtu}: a switch on the way has a smaller MTU, "
                                                     "so large packets are split or dropped" if low else
                                                     (f" (the card uses {mtu})" if mtu else "")), pmtu=pm, mtu=mtu)
            else:
                self._prow(n, "Path MTU", "warn", f"tracepath found no path MTU to {vip}")
            self._prog("path", done=1)
        # iperf3: the first machine listens, every other one sends for 5 seconds
        server = sessions[0]
        sname, shost = server.client["name"], server.client["host"]
        if len(sessions) < 2:
            self._prow(sname, "iperf3", "warn", "needs two machines: add another one to measure the network between them")
            return
        lacking = [n for n, f in tools.items() if not f.get("iperf3")]
        if lacking:
            for n in lacking:
                self._prog("path", machine=n, state="warn")
            self._prow("Machines", "iperf3", "warn", "not installed on " + ", ".join(lacking) +
                       " - Get ready › Machines › Missing packages can install it")
            return
        for x in sessions[1:]:
            n = x.client["name"]
            self._prog("path", step=f"Speed from {n} to {sname} (iperf3, 5 seconds)", machine=n, state="running")
            await self._run(server, iperf_server_cmd(self.IPERF_PORT), display=f"iperf3 server on {sname} (one test, then it stops)",
                            timeout=20)
            await asyncio.sleep(0.5)
            rc, out = await self._run(x, iperf_client_cmd(shost, self.IPERF_PORT),
                                      display=f"iperf3 from {n} to {sname} for 5 seconds", timeout=40)
            gbps = parse_iperf(out)
            nic = (self.facts.get(n) or {}).get("route") or {}
            line = (nic.get("speed") or 0) / 1000
            self._prog("path", done=1)
            if gbps is None:
                self._prow(n, "iperf3", "fail", f"no result from {n} to {sname}: " + ((out.strip().splitlines() or ["?"])[-1])[:160]
                           + f" - check that a firewall on {sname} lets TCP port {self.IPERF_PORT} in")
                continue
            share = gbps / line if line else None
            status = "ok" if share is None or share >= 0.6 else "warn"
            detail = f"{gbps:.1f} Gb/s from {n} to {sname}" + (
                f" ({share:.0%} of the {line:g} Gb/s card)" if share is not None else " (card speed unknown: run the environment check)")
            if status == "warn":
                detail += " - below 60% of the card: check the switch ports, MTU and the card's driver before testing"
            self._prow(n, "iperf3", status, detail, gbps=round(gbps, 2), line_gbps=line or None)

    def start_check(self) -> None:
        """Check the environment only (read-only); Start runs the test afterwards."""
        if self.active:
            raise RuntimeError("The workbench is already running")
        if self.phase not in ("planned", "checked", "check_failed", "done", "stopped", "failed"):
            raise RuntimeError("Make the plan first")
        self.error = ""
        self.phase = "checking"
        self.task = asyncio.create_task(self._src("environment check", self._check_task()))

    async def _check_task(self) -> None:
        try:
            ok = await self.check()
            self.phase = "checked" if ok else "check_failed"
            self.checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
            self._save_facts()
        except asyncio.CancelledError:
            self.phase = "planned"
            self.log("Check stopped", "warn")
        except Exception as e:  # noqa: BLE001
            self.error = f"The check failed: {type(e).__name__}: {e}"
            self.phase = "check_failed"
        self._prog_end("env")
        self.stage = {}

    def start(self) -> None:
        if self.active:
            raise RuntimeError("The workbench is already running")
        if self.phase not in ("planned", "checked", "check_failed"):
            raise RuntimeError("Check the environment first")
        if self.ledger:
            raise RuntimeError("The last test left changes on the clients - Restore them first")
        self._stop = False
        self._skip = ""
        self.error = ""
        self.series, self.sseq, self.rounds, self.results, self.proposal, self._opts = [], 0, [], {}, None, {}
        self.mounts, self.setup, self.dataset_cmds = {}, {}, {}
        self.spread_ab = None
        self.phase = "checking"
        self.task = asyncio.create_task(self._src("test run", self._flow()))

    def next(self, what: str = "protocol") -> None:
        """Move on after the current round: to the next target area, or to the next protocol."""
        self._skip = "protocol" if what == "protocol" else ("protocol" if self._skip == "protocol" else "area")
        self.log(f"Moving on to the next {'protocol' if self._skip == 'protocol' else 'target area'} after this round", "info")
        self._next.set()

    def decide(self, pid: str, approve: bool) -> None:
        if not self.proposal or self.proposal.get("id") != pid:
            raise RuntimeError("That proposal is no longer open")
        self.proposal["decision"] = "approved" if approve else "skipped"
        self._decision.set()

    async def stop(self) -> None:
        """Stop now and restore everything."""
        if not self.active:
            if self.ledger:
                self.start_restore()
            return
        self._stop = True
        self.log("Stop requested: stopping and restoring the clients", "warn")
        self._next.set()
        self._decision.set()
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
            for i, p in enumerate(enabled(s)):
                if self._stop:
                    break
                if i:
                    self._skip = ""
                    await self._cool(s["cooldown"]["proto"], "between protocols")
                self.phase = "preparing"
                self.stage = {"name": "prepare", "proto": p}
                self.log(f"{PROTOS[p]}: preparing", "step")
                if p != "s3":
                    await self._prepare_nfs(p, sessions)
                self.phase = "tuning"
                self._skip = ""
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
            if self.rounds:
                try:
                    self._file("last").write_text(json.dumps({"phase": self.phase, "plan": self.plan, "rounds": self.rounds,
                                                              "results": self.results, "saved_at": time.time()}, indent=1))
                except OSError:
                    pass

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
        self.setup = {"port": port, "coordinator": coord.client["name"], "hostsfile": HOSTS,
                      "hosts": [f"{x.client['host']}:{port}" for x in sessions],
                      "machines": [{"name": x.client["name"], "host": x.client["host"]} for x in sessions]}
        self.log(f"Services running; {coord.client['name']} coordinates", "ok")

    async def _auto_localports(self, p: str, sessions: list) -> None:
        """2.1.12: localports on and no ports saved for a machine: find them right before mounting (read-only) and log
        the three commands and what was picked. Ports saved on Data ports win."""
        sec = self.d.cfg().get(MOUNT_SECTION[p]) or {}
        if not lpm.enabled(sec):
            many = [n for n, f in self.facts.items()
                    if len(lpm.data_ports(f.get("nics") or [], (f.get("route") or {}).get("dev"))) >= 2]
            if many:
                self.log(f"{PROTOS[p]}: localports is off, so each machine sends from one data port although "
                         f"{', '.join(many)} {'has' if len(many) == 1 else 'have'} two or more - turn it on under "
                         f"Network and mounts › {PROTOS[p]} mount (Use every data port of each machine)", "warn")
            return
        ips = self.d.vip_ips() or []
        rdma = "proto=rdma" in self._options(p)
        saved = {c.get("name"): c.get("localports") for c in self.d.cfg().get("clients") or [] if isinstance(c, dict)}
        for x in sessions:
            n = x.client["name"]
            if saved.get(getattr(x, "origin", None) or n):
                self.log(f"{n}: localports={saved[getattr(x, 'origin', None) or n]} (saved on Data ports)", "info")
                continue
            d = await lpm.detect_for(x, self.d.sh, ips[0] if ips else None, rdma)
            for ln in lpm.detect_log(d).splitlines():
                self.log(f"{n}: {ln}", "info")
            if not d["spec"]:
                self.log(f"{n}: fewer than two data ports found - mounting without localports", "warn")

    def _data_ports(self, name: str) -> list[str]:
        """The machine's data ports, the route's first: what the per-port traffic check reads."""
        f = self.facts.get(name) or {}
        return [n["dev"] for n in lpm.data_ports(f.get("nics") or [], (f.get("route") or {}).get("dev"))
                if n.get("dev")][:8]

    async def _port_counters(self, sessions: list) -> dict:
        """name -> dev -> (rx, tx) bytes, read on every machine at the same time (best effort)."""
        async def one(x):
            devs = self._data_ports(x.client["name"])
            if not devs:
                return x.client["name"], {}
            try:
                rc, out = await self.d.sh(x, ports_script(devs), timeout=15)
            except Exception:  # noqa: BLE001
                return x.client["name"], {}
            return x.client["name"], parse_ports(out) if rc == 0 else {}
        return dict(await asyncio.gather(*(one(x) for x in sessions)))

    async def _prepare_nfs(self, p: str, sessions: list) -> None:
        c = self.settings["protocols"][p]
        mp, name = c["path"], PROTOS[p]
        await self._auto_localports(p, sessions)
        self.__dict__.setdefault("mounts", {})[p] = {}

        async def one(i: int, x):
            n = x.client["name"]
            m = self._mount(p, x, i)
            st = (self.facts.get(n, {}).get("mps") or {}).get(mp) or {}
            if st.get("exists") != "1":
                self._add(kind="mkdir", proto=p, client=n, host=x.client["host"], path=mp)
                await self._must(x, f"mkdir -p {shlex.quote(mp)}", f"creating {mp}", sudo=True)
            self._add(kind="mount", proto=p, client=n, host=x.client["host"], path=mp)
            self.log(f"{n} · mount: {m['command']}", "step")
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
            self._mounted_as(p, x, str(m["command"]), mp, c["read_ahead_kb"])

        await asyncio.gather(*(one(i, x) for i, x in enumerate(sessions)))
        self.log(f"{name}: mounted at {mp} on {len(sessions)} client(s), read-ahead {c['read_ahead_kb']} KB", "ok")
        coord = sessions[0]
        self._add(kind="dataset", proto=p, client=coord.client["name"], host=coord.client["host"], path=mp)
        await self._must(coord, mkdata_cmd(mp, p), "creating the dataset folder", sudo=True)

    # ---- tuning (step 2)

    # Cool-downs do not use up the budget: deadlines live on a clock that stops while cooling down.
    def _deadline(self, secs: float) -> float:
        return time.time() - self._cooled + secs

    def _left(self, end: float) -> float:
        return end + self._cooled - time.time()

    async def _cool(self, secs: float, why: str) -> None:
        """Idle time: nothing runs, so the cluster can settle (write buffer, caches). Stop / Next end it early."""
        secs = int(secs)
        if secs <= 0 or self._stop:
            return
        self.log(f"Cool-down {secs} s ({why})", "info")
        prev = dict(self.stage)
        self.stage = {**prev, "cool_until": time.time() + secs}
        t0 = time.time()
        try:
            end = time.time() + secs
            while time.time() < end and not self._stop and not self._skip:
                await asyncio.sleep(min(1, end - time.time()))
        finally:
            took = time.time() - t0
            self._cooled += took            # the budget's clock stood still meanwhile
            self.stage = {k: v for k, v in self.stage.items() if k != "cool_until"}
            if self.stage.get("ends_at"):
                self.stage["ends_at"] += took

    async def _settle(self, p: str) -> None:
        """2.1.17: before reads that follow writes. Waits at least SETTLE_S_PER_TB per TB written since the last
        wait (the cluster moves new writes from its write buffer to flash in the background, and the VMS front-end
        figures don't show that move), then until the VMS shows the cluster near idle (no test runs meanwhile), at most
        the plan's settle_max seconds. Without VMS figures: the plan's write-to-read cool-down."""
        cd = self.settings["cooldown"]
        base, mx = int(cd.get("rw") or 0), int(cd.get("settle_max", 600) or 0)
        wr = self.__dict__.setdefault("_written", {})
        written = wr.get(p, 0.0)
        wr[p] = 0.0
        if mx <= 0:
            return await self._cool(base, "between write and read")
        tb = written / 1e12
        floor = min(mx, max(base, int(SETTLE_S_PER_TB * tb)))
        if not self.d.cluster_samples:
            self.log("The cluster's live figures are not available here, so the wait before reads is the plan's "
                     f"write-to-read cool-down ({base} s)", "info")
            return await self._cool(base, "between write and read")
        self.log(f"Waiting for the cluster to settle before reads: {tb:,.1f} TB were written since the last wait, so at "
                 f"least {floor} s, then until VMS shows the cluster near idle (under {SETTLE_IDLE_GBS:g} GB/s and "
                 f"{SETTLE_IDLE_IOPS:,} IOPS for {SETTLE_IDLE_S} s); at most {mx} s", "step")
        prev = dict(self.stage)
        t0 = time.time()
        self.stage = {**prev, "cool_until": t0 + mx, "settle": {"min_until": t0 + floor, "bw": None, "iops": None}}
        idle_since, last, fails, ok_once, why = None, None, 0, False, ""
        try:
            while not self._stop and not self._skip:
                now = time.time()
                try:
                    smp = [x for x in await self.d.cluster_samples(now - 40, now) if x.get("ts")]
                    if smp:
                        ok_once = True
                        s = smp[-1]
                        last = ((s.get("rd_bw") or 0) + (s.get("wr_bw") or 0),
                                (s.get("rd_iops") or 0) + (s.get("wr_iops") or 0))
                        idle = last[0] / 1e9 < SETTLE_IDLE_GBS and last[1] < SETTLE_IDLE_IOPS
                        idle_since = (idle_since or now) if idle else None
                        self.stage["settle"] = {**self.stage.get("settle", {}), "bw": round(last[0] / 1e9, 2),
                                                "iops": round(last[1]), "idle_s": round(now - idle_since) if idle_since else 0}
                except Exception as e:  # noqa: BLE001
                    fails += 1
                    if fails >= 3 and not ok_once:
                        why = f"{type(e).__name__}"
                        break
                if now - t0 >= floor and idle_since and now - idle_since >= SETTLE_IDLE_S:
                    break
                if now - t0 >= mx:
                    break
                await asyncio.sleep(5)
        finally:
            took = time.time() - t0
            self._cooled += took
            self.stage = {k: v for k, v in self.stage.items() if k not in ("cool_until", "settle")}
            if self.stage.get("ends_at"):
                self.stage["ends_at"] += took
        if why:
            self.log(f"The cluster's live figures could not be read ({why}: {fails} tries) - waiting the plan's "
                     f"write-to-read cool-down instead", "warn")
            return await self._cool(max(0, base - int(took)), "between write and read")
        seen = f"{last[0] / 1e9:.2f} GB/s and {last[1]:,.0f} IOPS on the cluster (VMS)" if last else "no VMS figures"
        if self._stop or self._skip:
            return
        if idle_since and time.time() - idle_since >= SETTLE_IDLE_S:
            self.log(f"Cluster settled: waited {took:.0f} s before reads; last {seen}", "ok")
        else:
            self.log(f"Waited the longest {took:.0f} s before reads; the cluster still showed {seen}, so other work on "
                     "it may lower the reads", "warn")

    def _dataset(self, p: str, n_clients: int) -> dict:
        """Large shared files (objects for S3): any thread count on any client can read them. Manual elbencho
        settings: the plan's number of files and size per file."""
        m = manual(self.settings)
        if m:
            b = m["files"] * m["size_g"] * GiB
            free = self.cluster.get("quota_free")
            return {"files": m["files"], "size_g": m["size_g"], "bytes": b, "target": b, "capped_by": "manual",
                    "warning": (f"the plan's elbencho settings need {fmt_bytes(b)}, more than the {fmt_bytes(free)} "
                                "free under the test area's space limit" if free and b > free else ""),
                    "prefix": m["prefix"]}
        hw = self.cluster.get("hw") or {}
        plan = self.cluster.get("dataset") or advisor.dataset_plan(
            None, hw.get("dboxes") or hw.get("eboxes"), n_clients, None, self.cluster.get("quota_free"),
            len(enabled(self.settings)))
        auto_files = int((self.settings.get("elbencho") or {}).get("auto_files") or 0)
        files, size_g = dataset_layout(int(plan["bytes"]), n_clients, auto_files)
        return {"files": files, "size_g": size_g, "bytes": files * size_g * GiB, "target": plan["target"],
                "capped_by": plan.get("capped_by"), "warning": plan.get("warning") or ""}

    def _s3_fit(self, p: str, area: str, cfg: dict, ds: dict | None) -> dict:
        """S3 writes of the large dataset objects: a block size that uploads each object in 10,000 parts or fewer
        (the S3 limit; elbencho stops before it starts otherwise). Reads are ranged GETs with no part limit."""
        if p != "s3" or not ds or area == "write_iops" or not (area.startswith("write") or area == "dataset"):
            return cfg
        b = s3parts.fit_block(cfg["block"], ds["size_g"] * GiB)
        return cfg if b == cfg["block"] else {**cfg, "block": b}

    def _start_cfg(self, p: str, area: str) -> dict:
        cores = min([f.get("nproc") or 16 for f in self.facts.values()] or [16])
        m = manual(self.settings)
        if m and not (p == "s3" and area == "write_iops"):
            return {"threads": m["threads"], "iodepth": m["iodepth"], "block": m["block"],
                    "rand": bool(m["rand"]) and area != "dataset", "direct": bool(m["direct"]) and p != "s3"}
        if p == "s3" and area == "write_iops":       # small-object PUTs: many threads, one 4 KiB object per request
            return {"threads": max(32, min(128, cores)), "iodepth": 1, "block": "4k", "rand": False, "direct": False}
        if area.endswith("iops"):
            return {"threads": max(16, min(64, cores // 2)), "iodepth": 1 if p == "s3" else 8, "block": "4k",
                    "rand": True, "direct": p != "s3"}
        return {"threads": max(8, min(64, cores // 4)) if p != "s3" else 64, "iodepth": 1,
                "block": "16m" if p == "s3" else "1m", "rand": False, "direct": p != "s3"}

    def _max_threads(self) -> int:
        cores = min([f.get("nproc") or 16 for f in self.facts.values()] or [16])
        return max(16, min(512, cores * 2))

    def _cmd(self, p: str, area: str, cfg: dict, ds: dict, timelimit: int | None, s3: dict | None) -> tuple[str, str]:
        """(command, what the console shows). Runs on the coordinator; the services do the I/O."""
        s = self.settings
        write = area.startswith("write") or area == "dataset"
        flags = set.intersection(*[set(f.get("flags") or []) for f in self.facts.values()]) if self.facts else set()
        parts = ["elbencho", f'--hostsfile "{HOSTS}"', f"--port {s['port']}", "--nolive"]
        if "livecsv" in flags:
            parts += [f'--livecsv "{LIVE}"', "--liveint 1000"]
        block = self._s3_fit(p, area, cfg, ds)["block"]
        parts += ["-w" if write else "-r", f"-t {cfg['threads']}", f"-b {block}", f"-s {ds['size_g']}g"]
        if cfg.get("iodepth", 1) > 1:
            parts.append(f"--iodepth {cfg['iodepth']}")
        if cfg.get("direct") and p != "s3":
            parts.append("--direct")
        if cfg.get("rand"):
            parts.append("--rand")
        m = manual(s)
        if write and "blockvarpct" in flags:
            # new random data in every block, so compression and deduplication can't make the writes smaller
            parts.append(f"--blockvarpct {m['blockvarpct'] if m else 100}")
        elif write and self.facts and not getattr(self, "_bvp_said", False):
            self._bvp_said = True
            self.log("elbencho on these machines does not list --blockvarpct, so the writes run without it "
                     "(elbencho's own default applies); a newer elbencho adds it", "warn")
        lat = []
        if "latpercent9s" in flags:
            # 2.1.15: latency of every read and write: min / average / max and the percentiles up to p99.9
            lat = [elbm.LAT_FLAGS]
            parts += lat
        elif self.facts and not getattr(self, "_lat_said", False):
            self._lat_said = True
            self.log("elbencho on these machines does not list --latpercent9s, so the rounds run without latency "
                     "figures; a newer elbencho adds it", "warn")
        if timelimit:
            parts.append(f"--timelimit {int(timelimit)}")
            if "infloop" in flags:
                parts.append("--infloop")        # restart from the beginning until the time is up
        if p == "s3" and area == "write_iops":
            # its own dataset: 4 KiB objects, S3_SMALL_PER_THREAD per thread, under their own prefix
            small = ["elbencho"] + parts[1:parts.index("-w")] + [
                "-w", f"-t {cfg['threads']}", "-n 1", f"-N {S3_SMALL_PER_THREAD}", "-s 4k", "-b 4k",
                *([f"--blockvarpct {m['blockvarpct'] if m else 100}"] if "blockvarpct" in flags else []), *lat,
                f"--s3objprefix {S3_SMALL}", f"--s3endpoints {shlex.quote(s3['endpoint'])}"]
            if timelimit:
                small.append(f"--timelimit {int(timelimit)}")
                if "infloop" in flags:
                    small.append("--infloop")
            cmd = " ".join(small + [shlex.quote(s3["bucket"])])
            return f'. "{S3ENV}" && rm -f "{S3ENV}" && {cmd}', cmd + "   (S3 keys from the onboarded S3 user, via the environment)"
        if p == "s3":
            parts.append(f"--s3endpoints {shlex.quote(s3['endpoint'])}")
            target = f"{s3['bucket']}/{tf.S3_PREFIX}/f[1-{ds['files']}]"
            cmd = " ".join(parts + [shlex.quote(target)])
            return f'. "{S3ENV}" && rm -f "{S3ENV}" && {cmd}', cmd + "   (S3 keys from the onboarded S3 user, via the environment)"
        d = data_dir(s["protocols"][p]["path"], p)
        pre = ds.get("prefix") or "f"
        files = " ".join(shlex.quote(f"{d}/{pre}{i}") for i in range(1, ds["files"] + 1))
        return " ".join(parts + [files]), " ".join(parts + [f"{shlex.quote(d)}/{pre}{{1..{ds['files']}}}"])

    async def _cpu(self, sessions: list) -> dict:
        """name -> (busy, total) jiffies from /proc/stat."""
        async def one(x):
            rc, out = await self.d.sh(x, "head -1 /proc/stat", timeout=15)
            v = [int(n) for n in out.split()[1:] if n.isdigit()] if rc == 0 else []
            return x.client["name"], ((sum(v) - v[3] - (v[4] if len(v) > 4 else 0)), sum(v)) if len(v) >= 4 else None
        return dict(await asyncio.gather(*(one(x) for x in sessions)))

    async def _live_poll(self, coord, state: dict, t0: float, unit_bw: bool) -> None:
        """New lines of elbencho's --livecsv: the clients' total throughput / IOPS while the round runs."""
        rc, out = await self.d.sh(coord, f'tail -n +{state["n"] + 1} "{LIVE}" 2>/dev/null', timeout=15)
        if rc != 0 or not out.strip():
            return
        lines = out.splitlines()
        state["n"] += len(lines)
        for line in lines:
            cols = [c.strip() for c in line.split(",")]
            if not state.get("hdr") or cols == state["hdr"]:
                if any("MiB/s" in c for c in cols):
                    state["hdr"] = cols
                continue
            row = dict(zip(state["hdr"], cols))
            rank = next((v for k, v in row.items() if k.lower() in ("rank", "service")), "")
            if rank and rank.lower() not in ("total", "all", "*"):
                continue
            mib = next((_float(v) for k, v in row.items() if "MiB/s" in k), None)
            iops = next((_float(v) for k, v in row.items() if k.strip().upper() == "IOPS"), None)
            ms = next((_float(v) for k, v in row.items() if "runtime" in k.lower() or "elapsed" in k.lower()), None)
            if mib is None and iops is None:
                continue
            self._point("client", (t0 + ms / 1000) if ms is not None else time.time(),
                        (mib or 0) * 1048576 / 1e9, iops or 0)

    def _point(self, src: str, t: float, bw: float, iops: float) -> None:
        self.sseq += 1
        self.series.append({"i": self.sseq, "t": round(t, 2), "src": src, "bw": round(bw, 3), "iops": round(iops)})
        if len(self.series) > 20000:
            del self.series[:2000]

    async def _cluster_loop(self) -> None:
        """VMS analytics (10 s samples) for the whole tuning phase."""
        if not self.d.cluster_samples:
            return
        seen: set = set()
        fails = 0
        while True:
            try:
                now = time.time()
                got = await self.d.cluster_samples(now - 60, now)
                if fails:
                    self.log(f"Cluster live figures are back (they could not be read {fails} time(s) before)", "ok")
                    fails = 0
                for smp in got:
                    if smp["t"] in seen:
                        continue
                    seen.add(smp["t"])
                    bw = (smp.get("rd_bw") or 0) + (smp.get("wr_bw") or 0)
                    iops = (smp.get("rd_iops") or 0) + (smp.get("wr_iops") or 0)
                    self._point("cluster", smp["ts"], bw / 1e9, iops)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                fails += 1
                if fails == 1:
                    why = ("the laptop could not open a connection to the VMS in time - a network problem between "
                           "this laptop and the VMS (VPN, firewall, a busy management network), not the cluster's "
                           "load" if "ConnectTimeout" in type(e).__name__ or "ConnectError" in type(e).__name__
                           else f"{e}".strip() or "no answer")
                    self.log(f"Cluster live figures not available: {type(e).__name__} - {why}. Trying again every "
                             "10 s; the log says when they are back", "warn")
            await asyncio.sleep(10)

    async def _round(self, p: str, area: str, cfg: dict, sessions: list, ds: dict, timelimit: int | None,
                     label: str, s3: dict | None) -> dict | None:
        """One elbencho run from the coordinator, saved as a performance run. Returns the round, or None if it failed.
        self._kind, set just before the call: "baseline" (a goal's first measurement), "spread_ab" (a round of the
        spread_reads,spread_writes comparison) or ""."""
        coord = sessions[0]
        kind, self._kind = getattr(self, "_kind", ""), ""
        spread = mount_spread(self._options(p)) if p != "s3" else None
        cmd, display = self._cmd(p, area, cfg, ds, timelimit, s3)
        n = len(self.rounds) + 1
        rd: dict[str, Any] = {"n": n, "proto": p, "area": area, "label": label, "cfg": dict(cfg), "command": display,
                              "start": time.time(), "end": None, "value": None, "gbs": None, "iops": None,
                              "status": "running", "limit": "", "run_id": None, "lat": None,
                              "kind": kind, "spread": spread,
                              "target": target_for(self.settings, p, area),
                              "mount": copy.deepcopy((getattr(self, "mounts", None) or {}).get(p) or {}) if p != "s3" else {},
                              "setup": copy.deepcopy(getattr(self, "setup", None) or {})}
        if area == "dataset":
            self.__dict__.setdefault("dataset_cmds", {})[p] = display
        self.rounds.append(rd)
        self.stage = {**self.stage, "area": area, "round": n}
        await self.d.sh(coord, f'rm -f "{LIVE}"', timeout=15)
        if p == "s3":
            await self.d.sh(coord, write_file_cmd(S3ENV),
                            input=f"export AWS_ACCESS_KEY_ID={shlex.quote(s3['access'])}\n"
                                  f"export AWS_SECRET_ACCESS_KEY={shlex.quote(s3['secret'])}\n", timeout=15)
        cpu0 = await self._cpu(sessions)
        pc0 = await self._port_counters(sessions) if p != "s3" else {}
        pt0 = time.time()

        async def post(run: dict) -> None:
            run["workbench"] = {"proto": p, "area": area, "round": n, "label": label, "cfg": dict(cfg),
                                "kind": rd.get("kind") or "", "spread": spread,
                                "target": rd["target"], "clients": [x.client["name"] for x in sessions],
                                "mounts": rd.get("mount") or {}, "setup": rd.get("setup") or {}}
            for row in run.get("summary") or []:
                row["clients"] = [x.client["name"] for x in sessions]    # elbencho already added the services up

        group = {"id": "workbench", "label": f"Workbench {PROTOS[p]} {label}", "results": True, "proto": p,
                 "sudo": False, "delay_between_commands_seconds": 0,
                 "command_timeout_seconds": (int(timelimit) + 600) if timelimit else 6 * 3600, "post": post,
                 "per_session": {coord.id: [{"run": cmd, "display": display}]}}
        coord.busy = False                      # the run claims it
        try:
            run = self.d.start_run(group, [coord.id])
        except Exception as e:  # noqa: BLE001
            coord.busy = True
            rd.update(status="failed", end=time.time(), limit=f"could not start: {e}")
            raise RuntimeError(f"Round {n} could not start: {e}")
        rd["run_id"] = run["run_id"]
        self.log(f"Round {n} · {PROTOS[p]} {label}: {display}", "step")
        live = {"n": 0}
        try:
            while run["status"] == "running":
                await asyncio.sleep(2)
                try:
                    await self._live_poll(coord, live, rd["start"], True)
                except Exception:  # noqa: BLE001
                    pass
        except asyncio.CancelledError:
            # Stop: end elbencho now (Ctrl-C to the run; quitting the services in the restore ends their work too)
            try:
                if coord.active_proc:
                    coord.active_proc.stdin.write("\x03")
                await self.d.sh(coord, "pkill -INT -f 'workbench.hosts' 2>/dev/null; true", timeout=15)
                for _ in range(15):
                    if run["status"] != "running":
                        break
                    await asyncio.sleep(1)
            finally:
                rd.update(status="stopped", end=time.time())
                coord.busy = True
            raise
        coord.busy = True
        if coord not in self._busy:
            self._busy.append(coord)
        rd["end"] = time.time()
        cpu1 = await self._cpu(sessions)
        if pc0:
            pc1 = await self._port_counters(sessions)
            secs = time.time() - pt0
            wr = area.startswith("write") or area == "dataset"
            rd["ports"] = {n: port_rates(pc0.get(n) or {}, pc1.get(n) or {}, secs, wr) for n in pc1 if pc1.get(n)}
        rd["cpu"] = {k: round(100 * (cpu1[k][0] - cpu0[k][0]) / max(1, cpu1[k][1] - cpu0[k][1]))
                     for k in cpu1 if cpu0.get(k) and cpu1.get(k)}
        op = "WRITE" if (area.startswith("write") or area == "dataset") else "READ"
        row = next((r for r in run.get("summary") or [] if r["operation"] == op), None)
        if run["status"] != "done" or not row:
            err = run.get("error") or next((c.get("error") for c in run.get("clients") or [] if c.get("error")), "") \
                or "elbencho printed no result"
            rd.update(status="failed", limit=str(err)[:300])
            self.log(f"Round {n} failed: {err}", "err")
            return None
        tot = {**row.get("totals_first_done", {}), **{k: v for k, v in row.get("totals_last_done", {}).items() if v}}
        mib, iops = tot.get("Throughput MiB/s") or 0, tot.get("IOPS") or 0
        rd.update(status="done", gbs=round(mib * 1048576 / 1e9, 3), iops=round(iops))
        rd["value"] = rd["iops"] if area.endswith("iops") else rd["gbs"]
        rd["lat"] = row.get("latency")
        if area.startswith("write") or area == "dataset":
            wr = self.__dict__.setdefault("_written", {})
            wr[p] = wr.get(p, 0) + rd["gbs"] * 1e9 * max(0.0, rd["end"] - rd["start"])
        self._port_notes(p, rd)
        rd["limit"] = self._diagnose(p, area, rd, len(sessions))
        if not live["n"]:          # no live CSV: draw the round as a plateau at its average
            for tt in (rd["start"], rd["end"]):
                self._point("client", tt, rd["gbs"], rd["iops"])
        shown = fmt_target(area, rd["value"]) if area in AREAS else f"{rd['gbs']:g} GB/s"
        lt = rd.get("lat") or {}
        pts = rd.get("ports") or {}
        self.log(f"Round {n}: {shown}"
                 + ("".join(f" · {c}: " + ", ".join(f"{d} {v:g} GB/s" for d, v in r.items()) for c, r in pts.items() if r)
                    if pts else "")
                 + (f" · latency average {lat_text(lt.get('avg'))}, p99 {lat_text(lt.get('p99'))}" if lt.get("avg") is not None else "")
                 + (f" · CPU {max(rd['cpu'].values())} %" if rd.get("cpu") else "") + f" · {rd['limit']}", "ok")
        return rd

    def _port_notes(self, p: str, rd: dict) -> None:
        """Warn (once per machine and protocol) when a data port carried almost nothing in a round with real traffic."""
        said = self.__dict__.setdefault("_ports_said", set())
        for name, rates in (rd.get("ports") or {}).items():
            devs = self._data_ports(name)
            idle = idle_ports(rates, devs)
            if not idle or (p, name) in said:
                continue
            said.add((p, name))
            busy = max(rates, key=rates.get)
            self.log(f"{name}: data port {', '.join(idle)} carried almost nothing in round {rd['n']} "
                     f"({', '.join(f'{d} {rates[d]:g} GB/s' for d in devs if d in rates)}) - this machine sends and "
                     f"receives through {busy} only, so it tops out at one port's speed. Check that localports lists "
                     "every data port (Network and mounts › Data ports), that ARP is set there, and that each port is "
                     "up with an address on the data network", "warn")

    def _diagnose(self, p: str, area: str, rd: dict, n: int) -> str:
        """What most likely limits this round. Measured limits first (each data port's traffic, client CPU, QoS);
        a comparison with the cluster's expected figure is called an estimate, never a measurement."""
        qos = self.cluster.get("qos") or {}
        cpu = max((rd.get("cpu") or {}).values() or [0])
        if area.endswith("iops"):
            qk = "max_reads_iops" if area.startswith("read") else "max_writes_iops"
            if advisor.qos_limited(rd["iops"], qos.get(qk)):
                return "QoS limit"
            if cpu >= 85:
                return f"client CPU ({cpu} %)"
            return "nothing saturated yet (client CPU, network, QoS, cluster) - more parallelism may help"
        qk = "max_reads_bw_mbps" if area.startswith("read") else "max_writes_bw_mbps"
        if qos.get(qk) and advisor.qos_limited(rd["gbs"], qos[qk] / 1000):
            return "QoS limit"
        for name, rates in (rd.get("ports") or {}).items():       # measured: a data port near its line speed
            nics = {q.get("dev"): q for q in (self.facts.get(name) or {}).get("nics") or []}
            for d, v in sorted(rates.items(), key=lambda kv: -kv[1]):
                sp = (nics.get(d) or {}).get("speed")
                if sp and v >= 0.85 * sp / 8000:
                    idle = idle_ports(rates, self._data_ports(name))
                    return (f"{name}'s data port {d} ({v:g} of {sp / 8000:g} GB/s, measured)"
                            + (f" - {', '.join(idle)} carried almost nothing" if idle else ""))
        speeds = [(f.get("route") or {}).get("speed") for f in self.facts.values()]
        nic = min([x for x in speeds if x] or [0]) / 8000        # GB/s of the slowest client NIC
        if nic and rd["gbs"] / max(1, n) >= 0.85 * nic and not rd.get("ports"):
            return f"clients' network ({rd['gbs'] / max(1, n):.1f} of {nic:g} GB/s per client)"
        if cpu >= 85:
            return f"client CPU ({cpu} %)"
        exp = self.d.expected() or {}
        e = exp.get("read_gbps" if area.startswith("read") else "write_gbps")
        if e and 0.9 * float(e) <= rd["gbs"] <= 1.1 * float(e):
            return (f"probably the cluster: at {rd['gbs'] / float(e) * 100:.0f} % of its expected {float(e):g} GB/s "
                    "(an estimate from the Performance report settings, not measured)")
        if e and rd["gbs"] > 1.1 * float(e):
            return (f"nothing saturated yet - already {rd['gbs'] / float(e) * 100:.0f} % of the expected "
                    f"{float(e):g} GB/s (the Performance report's expected figure is too low)")
        return "nothing saturated yet (client CPU, network, QoS, cluster) - more parallelism may help"

    async def _tune(self, p: str, sessions: list) -> None:
        s = self.settings
        budget = s["protocols"][p]["budget_min"] * 60
        self.stage = {"name": "tune", "proto": p}
        todo = [a for a in AREA_ORDER if a in p_areas(s, p)]
        s3 = None
        if p == "s3":
            s3 = self.d.s3() if self.d.s3 else None
            if not s3 or not s3.get("access") or not s3.get("secret") or not s3.get("bucket"):
                raise RuntimeError("S3: no keys or bucket - run onboarding (it creates the S3 user, keys and bucket)")
            for x in sessions[:1]:
                x.extra_secrets.add(s3["secret"])
        ds = self._dataset(p, len(sessions))
        self._ds = ds
        man = manual(s)
        if man:
            free = self.cluster.get("quota_free")
            if free and ds["bytes"] > free:
                raise RuntimeError(f"{PROTOS[p]}: the plan's elbencho settings need {fmt_bytes(ds['bytes'])} "
                                   f"({ds['files']} files × {ds['size_g']} GiB) but only {fmt_bytes(free)} is free under "
                                   "the test area's space limit - use fewer or smaller files in the plan's elbencho "
                                   "settings, or raise the limit")
            self.log(f"{PROTOS[p]}: manual elbencho settings - {man['threads']} threads per client "
                     f"({man['threads'] * len(sessions)} in total on {len(sessions)} client"
                     f"{'s' if len(sessions) != 1 else ''}), queue depth {man['iodepth']}, block size {man['block']}, "
                     f"{'direct I/O' if man['direct'] else 'buffered I/O'}, {'random' if man['rand'] else 'sequential'}"
                     f" offsets; no tuning", "step")
        self.results.setdefault(p, {})
        cl = asyncio.create_task(self._cluster_loop())
        try:
            # the read dataset: written once, in full (no time limit), before any read; its size comes from memory,
            # DBoxes and the quota only, and its time is not taken from the goals' minutes
            self.log(f"{PROTOS[p]}: writing the dataset - {ds['files']} {'objects' if p == 's3' else 'files'} of "
                     f"{ds['size_g']} GiB ({fmt_bytes(ds['bytes'])})", "step")
            if ds.get("warning"):
                self.log(f"{PROTOS[p]}: {ds['warning']}", "warn")
            coord = sessions[0]
            if p == "s3":       # NFS: the dataset folder's ledger entry (made when preparing) deletes the files
                self._add(kind="s3data", proto=p, client=coord.client["name"], host=coord.client["host"],
                          files=ds["files"], size_g=ds["size_g"], bucket=s3["bucket"])
                if "write_iops" in todo:     # the small objects of the write IOPS rounds: deleted with the rest
                    self._add(kind="s3small", proto=p, client=coord.client["name"], host=coord.client["host"],
                              bucket=s3["bucket"], threads=self._max_threads())
            wcfg = self._s3_fit(p, "dataset", self._start_cfg(p, "dataset"), ds)
            if wcfg["block"] != self._start_cfg(p, "write_tp")["block"]:
                self.log(f"Why · block size {wcfg['block']}: each {ds['size_g']} GiB object must be uploaded in "
                         f"{s3parts.S3_MAX_PARTS:,} parts or fewer (the S3 limit), so the parts are at least "
                         f"{wcfg['block']}", "why")
            first = await self._round(p, "dataset", wcfg, sessions, ds, None, "dataset (write)", s3)
            if first is None:
                raise RuntimeError(f"{PROTOS[p]}: writing the dataset failed - see the coordinator's console")
            if "write_tp" in todo and not man:
                first["area"] = "write_tp"
                first["value"] = first["gbs"]
                first["kind"] = "baseline"          # the dataset write is write throughput's first measurement
                self._result(p, "write_tp", first)
            # the protocol's clock starts after the dataset is written
            end = self._deadline(budget)
            self.stage = {"name": "tune", "proto": p, "ends_at": time.time() + budget}
            for k, a in enumerate(todo):
                if self._stop or self._skip == "protocol":
                    break
                self._skip = "" if self._skip == "area" else self._skip
                last = self.rounds[-1]["area"] if self.rounds and self.rounds[-1].get("proto") == p else ""
                if last and last != a:          # the same area: its first trial does the between-rounds cool-down
                    switch = (last.startswith("write") or last == "dataset") and a.startswith("read")
                    if switch:
                        await self._settle(p)
                    else:
                        await self._cool(s["cooldown"]["round"], "between areas")
                share = self._left(end) / max(1, len(todo) - k)
                if minutes_for(s, p, a):        # a test plan's goal has its own time
                    share = minutes_for(s, p, a) * 60
                await self._tune_area(p, a, sessions, ds, self._deadline(share), s3,
                                      seed=first if a == "write_tp" and not man else None)
            if p == "nfs3" and s["protocols"][p].get("spread_ab") and not self._stop and self._skip != "protocol":
                self._skip = ""
                await self._spread_ab(p, sessions, ds, todo)
        finally:
            cl.cancel()
            if s3:
                for x in sessions[:1]:
                    x.extra_secrets.discard(s3["secret"])
        self.log(f"{PROTOS[p]}: tuning finished", "ok")

    def _result(self, p: str, a: str, rd: dict) -> dict:
        """Count a round of an area; "best" is the highest single round (for information only - the goal's figure is
        the steady figure at the kept settings, see _keep)."""
        r = self.results.setdefault(p, {}).setdefault(a, {"target": target_for(self.settings, p, a), "best": None,
                                                          "kept": None, "reached": False, "limit": "", "rounds": 0})
        ds = getattr(self, "_ds", None) or {}
        if ds and not r.get("dataset"):
            r["dataset"] = {"bytes": ds.get("bytes"), "target": ds.get("target"), "capped_by": ds.get("capped_by")}
        r["rounds"] += 1
        if rd.get("value") is not None and (r["best"] is None or rd["value"] > r["best"]["value"]):
            r["best"] = {k: rd.get(k) for k in ("n", "value", "gbs", "iops", "cfg", "command", "limit", "run_id", "lat",
                                                "mount", "setup")}
        return r

    def _keep(self, p: str, a: str, rd: dict, cfg: dict | None = None) -> None:
        """The tuner's kept settings for an area (what the steady figure is made from)."""
        r = self._result_entry(p, a)
        r["kept"] = {"n": rd.get("n"), "value": rd.get("value"), "cfg": dict(cfg or rd["cfg"]),
                     "command": rd.get("command"), "limit": rd.get("limit") or "", "run_id": rd.get("run_id"),
                     "lat": rd.get("lat"), "mount": rd.get("mount"), "setup": rd.get("setup")}
        r["limit"] = r["kept"]["limit"] or r["limit"]

    def _result_entry(self, p: str, a: str) -> dict:
        return self.results.setdefault(p, {}).setdefault(a, {"target": target_for(self.settings, p, a), "best": None,
                                                             "kept": None, "reached": False, "limit": "", "rounds": 0})

    def _client_mem(self) -> float | None:
        """The smallest client's memory (bytes), or None when the check did not find it."""
        mems = [f.get("mem") for f in self.facts.values() if f.get("mem")]
        return min(mems) if mems else None

    @staticmethod
    def _change(old: dict, new: dict) -> str:
        """What changed between two settings, in words: "threads 16 → 32", "block size 1m → 4m"."""
        names = (("threads", "threads"), ("iodepth", "queue depth"), ("block", "block size"), ("nconnect", "nconnect"))
        out = [f"{label} {old.get(k)} → {new.get(k)}" for k, label in names if new.get(k) != old.get(k)]
        if new.get("direct") != old.get("direct"):
            out.append("buffered reads (no --direct)" if not new.get("direct") else "direct I/O")
        return ", ".join(out)

    async def _tune_area(self, p: str, a: str, sessions: list, ds: dict, end: float, s3: dict | None,
                         seed: dict | None = None) -> None:
        """Hill-climb: threads, then queue depth, then block size, each change kept when it is at least 3 % better;
        then the kept settings at least CONFIRM_ROUNDS more times (time for them is set aside), so the goal's figure
        is the median of 3 or more rounds at the kept settings. Buffered reads (NFS read throughput) are tried only on
        a dataset of at least twice the clients' memory, and shown apart: the goal's figure is always direct I/O."""
        rs = int(self.settings["round_seconds"])
        label = AREAS[a][0].lower()
        u = AREAS[a][1]
        tgt = target_for(self.settings, p, a)
        self.log(f"{PROTOS[p]} {AREAS[a][0]}: tuning until about {time.strftime('%H:%M', time.localtime(time.time() + self._left(end)))}"
                 + (" plus cool-downs" if self.settings['cooldown']['round'] else "")
                 + (f", target {fmt_target(a, tgt)}" if tgt else ""), "step")
        best: dict | None = seed
        best_cfg = self._s3_fit(p, a, dict(seed["cfg"]) if seed else self._start_cfg(p, a), ds)
        confirm_s = advisor.CONFIRM_ROUNDS * (rs + advisor.ROUND_OVERHEAD_S)
        mem = self._client_mem()
        man = manual(self.settings)
        warned: list[int] = []

        def can(reserve: bool = True) -> bool:
            """Time for one more round; while exploring, the confirmation rounds' time stays set aside."""
            if self._stop or self._skip:
                return False
            return self._left(end) >= rs * 0.6 + 15 + (confirm_s if reserve else 0)

        async def trial(cfg: dict, kind: str, change: str, force: bool = False) -> dict | None:
            if self._stop or self._skip or (not force and not can(kind not in ("baseline", "confirm"))):
                return None
            if not advisor.fits_memory(cfg, mem) and man:
                if not warned:
                    warned.append(1)
                    self.log(f"{cfg['threads']} threads × queue depth {cfg.get('iodepth', 1)} × {cfg['block']} blocks "
                             f"need about {advisor.io_memory(cfg) / GiB:,.0f} GiB of buffers per client, more than a "
                             f"quarter of the smallest client's memory ({fmt_bytes(mem)}); the plan's manual settings "
                             "run anyway", "warn")
            elif not advisor.fits_memory(cfg, mem):
                gib = advisor.io_memory(cfg) / GiB
                self.log(f"Why · {change}: skipped - {cfg['threads']} threads × queue depth {cfg.get('iodepth', 1)} × "
                         f"{cfg['block']} blocks need about {gib:,.0f} GiB of buffers per client, more than a quarter "
                         f"of the smallest client's memory ({fmt_bytes(mem)})", "why")
                return None
            if self.rounds and self.rounds[-1].get("proto") == p and self.rounds[-1].get("status") == "done" \
                    and self.rounds[-1].get("area") == a:
                await self._cool(self.settings["cooldown"]["round"], "between rounds")
                if self._stop or self._skip or (not force and not can(kind not in ("baseline", "confirm"))):
                    return None
            tl = rs if force else int(max(10, min(rs, self._left(end) - 15)))
            self._kind = "baseline" if kind == "baseline" else ""      # read by _round
            rd = await self._round(p, a, cfg, sessions, ds, tl, f"{label} · t={cfg['threads']} qd={cfg['iodepth']} "
                                   f"b={cfg['block']}{'' if cfg.get('direct') or p == 's3' else ' buffered'}", s3)
            if rd:
                self._result(p, a, rd)
                prev = best["value"] if best else None
                kept = (kind in ("load", "block") and rd.get("value") is not None and prev is not None
                        and rd["value"] >= prev * IMPROVE)
                self.log("Why · " + advisor.round_reason(prev, rd.get("value"), u, change, kept, kind), "why")
            return rd

        def better(rd: dict | None) -> bool:
            return bool(rd and rd.get("value") is not None and (best is None or rd["value"] >= best["value"] * IMPROVE))

        def where(cfg: dict) -> str:
            return f"threads {cfg['threads']}, queue depth {cfg.get('iodepth', 1)}, block size {cfg['block']}"

        if best is None:
            best = await trial(best_cfg, "baseline", f"baseline ({where(best_cfg)})", force=bool(man))
            if best is None:
                return
        else:       # write throughput: the dataset write is the baseline
            self.log("Why · " + advisor.round_reason(None, best.get("value"), u,
                                                     f"baseline: the dataset write ({where(best_cfg)})", False,
                                                     "baseline"), "why")
        self._keep(p, a, best, best_cfg)
        if man:
            self.log("Why · manual elbencho settings: the plan's settings are measured as they are (no tuning of "
                     "threads, queue depth or block size)", "why")
        # 1. threads: up while it helps; down once if the first step up did not help
        start_threads = best_cfg["threads"]
        while not man and can() and best_cfg["threads"] * 2 <= self._max_threads():
            c = {**best_cfg, "threads": best_cfg["threads"] * 2}
            rd = await trial(c, "load", self._change(best_cfg, c))
            if not better(rd):
                break
            best, best_cfg = rd, c
            self._keep(p, a, best, best_cfg)
        if not man and can() and best_cfg["threads"] == start_threads and start_threads > 8:
            c = {**best_cfg, "threads": start_threads // 2}
            rd = await trial(c, "load", self._change(best_cfg, c))
            if better(rd):
                best, best_cfg = rd, c
                self._keep(p, a, best, best_cfg)
        # 2. queue depth (async I/O; not for S3)
        if p != "s3" and not man:
            while can() and best_cfg["iodepth"] * 2 <= 64:
                c = {**best_cfg, "iodepth": best_cfg["iodepth"] * 2}
                rd = await trial(c, "load", self._change(best_cfg, c))
                if not better(rd):
                    break
                best, best_cfg = rd, c
                self._keep(p, a, best, best_cfg)
        # 3. block size (throughput only); large to small: small writes fragment the files that later rounds read
        if a.endswith("_tp") and not man:
            for b in (["64m", "4m"] if p == "s3" else ["16m", "4m", "256k"]):
                if not can() or b == best_cfg["block"]:
                    continue
                if self._s3_fit(p, a, {**best_cfg, "block": b}, ds)["block"] != b:
                    self.log(f"Why · block size {b}: skipped - each {ds['size_g']} GiB object would need more than "
                             f"{s3parts.S3_MAX_PARTS:,} parts, more than S3 allows", "why")
                    continue
                c = {**best_cfg, "block": b}
                rd = await trial(c, "block", self._change(best_cfg, c))
                if better(rd):
                    best, best_cfg = rd, c
                    self._keep(p, a, best, best_cfg)
        # 4. buffered reads (page cache + read-ahead), NFS read throughput: shown apart, never the goal's figure,
        #    and only when the dataset is at least twice the clients' memory (else the page cache could serve it)
        if p != "s3" and a == "read_tp" and not man and can():
            total_mem = sum(f.get("mem") or 0 for f in self.facts.values())
            if total_mem and ds["bytes"] >= 2 * total_mem:
                c = {**best_cfg, "direct": False}
                rd = await trial(c, "buffered", self._change(best_cfg, c))
                if rd and rd.get("value") is not None:
                    self._result_entry(p, a)["buffered"] = {"value": rd["value"], "n": rd["n"], "cfg": dict(c)}
            else:
                self.log(f"Why · buffered reads: skipped - the dataset ({fmt_bytes(ds['bytes'])}) is "
                         + (f"smaller than twice the clients' memory ({fmt_bytes(2 * total_mem)}), so buffered reads "
                            "could come from the page cache" if total_mem else "not known to be larger than the "
                            "clients' memory") + "; the goal's figure is direct I/O", "why")
        # 5. below target with room on the clients: propose a remount with the nconnect the advisor's rule gives
        if p != "s3" and not man and can() and best and tgt and best["value"] < float(tgt) \
                and not best["limit"].startswith(("QoS", "cluster", "client CPU", "clients' network")):
            old_nc = self._nconnect(p)
            new_nc = await self._propose_remount(p, a, sessions, best)
            if new_nc:
                c = {**best_cfg, "nconnect": new_nc}
                rd = await trial(c, "remount", f"nconnect {old_nc} → {new_nc} (remount)")
                best_cfg = c                    # every later round uses the new mount
                if rd and rd.get("value") is not None:
                    best = rd
                self._keep(p, a, best, best_cfg)
        # 6. confirmation: the kept settings again, at least CONFIRM_ROUNDS times, then until the time is up
        confirms = 0
        while not self._stop and not self._skip and (confirms < advisor.CONFIRM_ROUNDS or can(False)):
            n = confirms + 1
            what = (f"kept settings again (confirmation {n} of {advisor.CONFIRM_ROUNDS})"
                    if n <= advisor.CONFIRM_ROUNDS else "kept settings again (steady state)")
            rd = await trial(best_cfg, "confirm", what, force=confirms < advisor.CONFIRM_ROUNDS)
            if rd is None:
                break
            confirms += 1
        from .plans import steady, CONSISTENT_PCT     # here, not at the top: plans imports this module
        # 2.1.17: rounds at the kept settings that disagree: up to EXTRA_CONFIRM more rounds, so a clear outlier can be
        # told apart and left out, and the figure rests on rounds that agree
        extra = 0
        r = self.results.get(p, {}).get(a)
        while r and r.get("kept") and extra < advisor.EXTRA_CONFIRM and not self._stop and not self._skip:
            st = steady(self.rounds, p, a, r["kept"]["cfg"])
            if st["value"] is None or st["consistent"] or not st["repeat"]:
                break
            extra += 1
            self.log(f"Why · the rounds at the kept settings varied {st['spread_pct']:g} % (more than "
                     f"{CONSISTENT_PCT:g} %) - one more round at the same settings to check (extra {extra} of "
                     f"{advisor.EXTRA_CONFIRM})", "why")
            if await trial(best_cfg, "confirm", f"kept settings again (extra check {extra} of {advisor.EXTRA_CONFIRM})",
                           force=True) is None:
                break
        if r and r.get("kept"):
            st = steady(self.rounds, p, a, r["kept"]["cfg"])
            r["steady"] = st
            for o in st.get("outliers") or []:
                for x in self.rounds:
                    if x.get("n") == o["n"]:
                        x["outlier"] = True
                self.log(f"Why · round {o['n']} ({fmt_target(a, o['value'])}) is {o['off_pct']:g} % "
                         f"{'below' if o['value'] < (st['value'] or 0) else 'above'} the other rounds at the same "
                         "settings - left out of the steady figure as an outlier. Something else changed during that "
                         "round (other work on the cluster, the network, the clients)", "why")
            r["reached"] = bool(st["value"] is not None and tgt and st["value"] >= float(tgt))
            r["consistent"] = st["consistent"]
            k = r["kept"]["cfg"]
            self.log(f"{PROTOS[p]} {AREAS[a][0]}: steady {fmt_target(a, st['value']) if st['value'] is not None else '?'} "
                     f"(median of {st['n']} round(s) at threads {k['threads']}, queue depth {k.get('iodepth', 1)}, "
                     f"block size {k['block']}"
                     + (f", varied {st['spread_pct']:g} %" if st["spread_pct"] is not None else ", not confirmed")
                     + (f", {len(st['outliers'])} outlier(s) left out" if st.get("outliers") else "")
                     + f") · best single round {fmt_target(a, r['best']['value'])} · limit: {r['kept']['limit']}"
                     + ((" · target reached" if st["consistent"] else
                         f" · target reached, but not consistent (the rounds varied more than {CONSISTENT_PCT:g} %)")
                        if r["reached"] else ""), "ok")

    def _nconnect(self, p: str) -> int:
        m = re.search(r"nconnect=(\d+)", self._options(p))
        return int(m.group(1)) if m else 1

    async def _propose_remount(self, p: str, a: str, sessions: list, best: dict) -> int:
        """Ask the user (they approve in the page) to remount with the nconnect that the advisor's rule gives for
        these clients (advisor.nconnect_for). Returns the new nconnect, or 0. The wait does not use the goal's time."""
        cur = self._options(p)
        m = re.search(r"nconnect=(\d+)", cur)
        n = int(m.group(1)) if m else 1
        speeds = [(f.get("route") or {}).get("speed") for f in self.facts.values()]
        known = [x for x in speeds if x]
        vast = bool(self.facts) and all(f.get("vastnfs") for f in self.facts.values())
        want, why = advisor.nconnect_for(min(known) / 1000 if known else None, vast, "proto=rdma" in cur)
        if n >= want:
            return 0
        new = re.sub(r"nconnect=\d+", f"nconnect={want}", cur) if m else (cur + ("," if cur else "") + f"nconnect={want}")
        pid = f"{time.time():.0f}"
        self.proposal = {"id": pid, "proto": p, "title": f"Remount {PROTOS[p]} with nconnect={want}?",
                         "detail": f"The best {AREAS[a][0].lower()} so far is {fmt_target(a, best['value'])}, below the target, and the "
                                   f"clients are not saturated ({best['limit']}). More TCP connections per mount "
                                   f"(nconnect {n} → {want}: {why}) usually lift the per-client limit. The workbench unmounts "
                                   f"{self.settings['protocols'][p]['path']} on every client and mounts it again "
                                   "(the dataset stays on the view). Skipped automatically after 3 minutes; the wait "
                                   "does not use the goal's time.",
                         "from": cur, "to": new, "decision": None, "expires_at": time.time() + 180}
        self.log(f"Proposal: {self.proposal['title']} - waiting for your answer", "warn")
        self._decision.clear()
        t0 = time.time()
        try:
            await asyncio.wait_for(self._decision.wait(), timeout=180)
        except asyncio.TimeoutError:
            self.proposal["decision"] = "skipped"
        finally:
            took = time.time() - t0
            self._cooled += took                # the goal's clock stood still while waiting
            if self.stage.get("ends_at"):
                self.stage["ends_at"] += took
        ok = self.proposal.get("decision") == "approved" and not self._stop
        self.log(f"Remount {'approved' if ok else 'skipped'}", "info")
        self.proposal = None
        if not ok:
            return 0
        await self._remount(p, sessions, new)
        self.log(f"{PROTOS[p]}: remounted with nconnect={want} on {len(sessions)} client(s)", "ok")
        return want

    async def _remount(self, p: str, sessions: list, opts: str) -> None:
        """Unmount the protocol's mount point on every client and mount it again with these options."""
        self._opts[p] = opts
        c, mp = self.settings["protocols"][p], self.settings["protocols"][p]["path"]

        async def one(i: int, x):
            await self._must(x, unmount_cmd(mp), f"unmounting {mp}", sudo=True, timeout=120)
            cmd = str(self._mount(p, x, i)["command"])
            self.log(f"{x.client['name']} · mount again: {cmd}", "step")
            await self._must(x, cmd, "mounting again", sudo=True, timeout=120)
            await self._must(x, f"findmnt -n -o SOURCE,FSTYPE,OPTIONS -M {shlex.quote(mp)}", "checking the mount")
            await self._must(x, read_ahead_set(mp, c["read_ahead_kb"]), "setting read-ahead", sudo=True)
            self._mounted_as(p, x, cmd, mp, c["read_ahead_kb"])
        await asyncio.gather(*(one(i, x) for i, x in enumerate(sessions)))

    def _mounted_as(self, p: str, x, cmd: str, mp: str, ra: int) -> None:
        """2.1.19: what this machine is mounted with now (the runbook's mount and read-ahead steps)."""
        self.__dict__.setdefault("mounts", {}).setdefault(p, {})[x.client["name"]] = {
            # the command as it ran (the runbook hides key-like values itself)
            "command": cmd, "path": mp, "read_ahead_kb": ra, "options": self._options(p),
            "host": x.client.get("host", "")}

    async def _spread_ab(self, p: str, sessions: list, ds: dict, todo: list[str]) -> None:
        """NFSv3: the kept settings of each measured goal again with the other spread_reads,spread_writes setting
        (remount between), AB_ROUNDS rounds each; both medians side by side and the faster setting, which the
        plan keeps for its next run. A setting must be at least 3 % faster to win; otherwise the mount stays as it was."""
        from .plans import steady     # here, not at the top: plans imports this module
        if self.facts and not all(f.get("vastnfs") for f in self.facts.values()):
            self.log(f"{PROTOS[p]}: spread_reads/spread_writes comparison skipped - these options need the VAST NFS "
                     "driver on every client", "warn")
            return
        cur = self._options(p)
        has = "spread_reads" in cur.split(",")
        other = spread_opts(cur, not has)
        areas_ = [a for a in todo if ((self.results.get(p) or {}).get(a) or {}).get("kept")
                  and ((self.results.get(p) or {}).get(a) or {}).get("steady", {}).get("value") is not None]
        if not areas_:
            return
        rs = int(self.settings["round_seconds"])
        self.stage = {"name": "spread", "proto": p}
        self.log(f"{PROTOS[p]}: comparing with and without spread_reads,spread_writes - the kept settings of "
                 f"{len(areas_)} goal(s) again, {AB_ROUNDS} rounds each, "
                 f"{'without' if has else 'with'} them (remount)", "step")
        try:
            await self._remount(p, sessions, other)
        except Exception as e:  # noqa: BLE001
            self.log(f"{PROTOS[p]}: the remount {'without' if has else 'with'} spread_reads,spread_writes failed ({e}); "
                     "comparison skipped", "warn")
            try:
                await self._remount(p, sessions, cur)
            except Exception:  # noqa: BLE001
                pass
            return
        self.log(f"{PROTOS[p]}: remounted {'without' if has else 'with'} spread_reads,spread_writes on "
                 f"{len(sessions)} client(s)", "ok")
        ratios: list[float] = []
        out: dict[str, dict] = {}
        for k, a in enumerate(areas_):
            if self._stop:
                break
            r = self.results[p][a]
            cfg = {**r["kept"]["cfg"], "spread_rw": not has}
            if k:
                prev = areas_[k - 1]
                switch = (prev.startswith("write")) and a.startswith("read")
                if switch:
                    await self._settle(p)
                else:
                    await self._cool(self.settings["cooldown"]["round"], "between areas")
            vals = []
            for i in range(AB_ROUNDS):
                if self._stop:
                    break
                if i:
                    await self._cool(self.settings["cooldown"]["round"], "between rounds")
                self._kind = "spread_ab"                                  # read by _round
                rd = await self._round(p, a, cfg, sessions, ds, rs,
                                       f"{AREAS[a][0].lower()} · {'without' if has else 'with'} spread_reads,spread_writes"
                                       f" ({i + 1} of {AB_ROUNDS})", None)
                if rd and rd.get("value") is not None:
                    vals.append(rd["value"])
            if not vals:
                continue
            o_med = steady(self.rounds, p, a, cfg)["value"]
            c_med = r["steady"]["value"]
            w, wo = (c_med, o_med) if has else (o_med, c_med)
            pct = round((w - wo) / wo * 100, 1) if wo else None
            ratios.append(o_med / c_med if c_med else 1.0)
            ab = {"with": w, "without": wo, "pct": pct, "n": len(vals), "cfg": dict(r["kept"]["cfg"]),
                  "winner": "with" if w >= wo else "without"}
            r["spread_ab"] = out[a] = ab
            self.log(f"{PROTOS[p]} {AREAS[a][0]}: with spread_reads,spread_writes {fmt_target(a, w)} · without "
                     f"{fmt_target(a, wo)} ({'+' if (pct or 0) >= 0 else ''}{pct} % with them)", "ok")
        if not out:
            await self._remount(p, sessions, cur)
            return
        mean = sum(ratios) / len(ratios)            # the other setting against the current one, averaged
        switch_to_other = mean >= IMPROVE
        win_on = (not has) if switch_to_other else has
        cur_w, oth_w = ("with" if has else "without"), ("without" if has else "with")
        gain = round((mean - 1) * 100 if switch_to_other else (1 / mean - 1) * 100, 1) if mean else None
        for ab in out.values():
            ab["kept"] = "with" if win_on else "without"
        self.spread_ab = {"proto": p, "winner": "with" if win_on else "without", "areas": out,
                          "changed": switch_to_other, "gain_pct": gain,
                          "clear": bool(switch_to_other or mean <= 1 / IMPROVE)}
        if switch_to_other:
            self.log(f"{PROTOS[p]}: {oth_w} spread_reads,spread_writes is faster (+{gain:g} % on average) - the "
                     "plan's next run mounts that way", "ok")
        elif mean <= 1 / IMPROVE:
            self.log(f"{PROTOS[p]}: {cur_w} spread_reads,spread_writes is faster (+{gain:g} % on average) - keeping "
                     f"{cur_w} them; remounting as before", "ok")
            await self._remount(p, sessions, cur)
        else:
            self.log(f"{PROTOS[p]}: no clear difference (under 3 % on average either way) - keeping {cur_w} "
                     "spread_reads,spread_writes; remounting as before", "info")
            await self._remount(p, sessions, cur)

    # ---- restore

    def start_restore(self) -> None:
        """Undo everything in the ledger, in the background (deleting a dataset can take a while)."""
        if self.active:
            raise RuntimeError("The workbench is running - use Stop & restore")
        if not self.ledger:
            return
        self.phase, self.stage, self.error = "restoring", {"name": "restore"}, ""
        self.task = asyncio.create_task(self._src("putting things back", self._restore_task()))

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
                self.log(f"{entries[0]['client']}: not connected - connect it on Get ready › Machines, then click Put the machines back", "err")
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
        if k == "s3data":
            s3 = self.d.s3() if self.d.s3 else None
            if not s3 or not s3.get("secret"):
                self.log(f"{e['client']}: S3 objects not deleted: no S3 keys", "err")
                return False
            await self.d.sh(x, write_file_cmd(S3ENV), input=f"export AWS_ACCESS_KEY_ID={shlex.quote(s3['access'])}\n"
                                                           f"export AWS_SECRET_ACCESS_KEY={shlex.quote(s3['secret'])}\n")
            target = shlex.quote(f"{e['bucket']}/{tf.S3_PREFIX}/f[1-{int(e['files'])}]")
            cmd = f"elbencho -F --s3endpoints {shlex.quote(s3['endpoint'])} -t 16 -s {int(e['size_g'])}g {target}"
            rc, out = await self._run(x, f'. "{S3ENV}" && rm -f "{S3ENV}" && {cmd}', display=f"delete the S3 dataset: {cmd}",
                                      timeout=3600)
            return rc == 0
        if k == "s3small":
            s3 = self.d.s3() if self.d.s3 else None
            if not s3 or not s3.get("secret"):
                self.log(f"{e['client']}: small S3 objects not deleted: no S3 keys", "err")
                return False
            await self.d.sh(x, write_file_cmd(S3ENV), input=f"export AWS_ACCESS_KEY_ID={shlex.quote(s3['access'])}\n"
                                                           f"export AWS_SECRET_ACCESS_KEY={shlex.quote(s3['secret'])}\n")
            cmd = s3small_delete_cmd(s3["endpoint"], e["bucket"], int(e.get("threads") or 128))
            rc, out = await self._run(x, f'. "{S3ENV}" && rm -f "{S3ENV}" && {cmd}',
                                      display=f"delete the small S3 objects: {cmd}", timeout=3600)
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
