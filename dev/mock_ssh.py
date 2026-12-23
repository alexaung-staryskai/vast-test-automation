"""Fake SSH server for trying the consoles without real clients.
Nothing is executed on this machine: commands are echoed, and elbencho
commands print a fake result table.

Run:  .venv/bin/python dev/mock_ssh.py [port]     (default 127.0.0.1:2222, password "test")
Start one per mock client (e.g. 2222 and 2223) - like real hosts.
"""
import asyncio
import os
import tempfile
import re
import random
import shlex
from pathlib import Path

import asyncssh

KEY = Path(__file__).with_name(".mock_host_key")
INSTALLED = {"nano", "nfs-utils"}  # fio and elbencho start "missing"
UPGRADED: set[str] = set()
SYSCTL: dict[str, int] = {}     # 2.1.15: ARP values set with sysctl -w (default 0)
SPREAD: dict[str, bool] = {}     # mount point -> mounted with spread_reads (2.1.13: reads a bit faster)
MOUNTS: dict[str, str] = {}      # mount point -> fstype (🧪 workbench)
# 2.1.26: VTB_MOCK_VPC_EMPTY=1 starts a machine with vperfcheck not set up: the site's mount point not mounted,
# vperfcheck not installed, no SSH trust. VTB_MOCK_NO_INTERNET=1: downloads on the machine fail.
VPC_EMPTY = os.environ.get("VTB_MOCK_VPC_EMPTY") == "1"
NO_NET = os.environ.get("VTB_MOCK_NO_INTERNET") == "1"
VPC = {"installed": not VPC_EMPTY, "trusted": not VPC_EMPTY}
READ_AHEAD: dict[str, int] = {}
DIRS: set[str] = set()
SOURCES: dict[str, str] = {}     # mount point -> what is mounted there (2.1.26)


FIO_STOP: set = set()         # running fake fio runs: Ctrl-C or "pkill ... fio" ends them early
LIVE: list[str] = []          # the workbench's elbencho --livecsv file
CPU = [0, 0]                  # busy, total jiffies


MY_PORT = 2222


def _sc(k: str) -> int:
    return SYSCTL.get(k, 0)


def _nics() -> list[tuple[str, int, str]]:
    """A dual-port client: management on eno1, two 100 Gb data ports (documentation and test addresses only)."""
    i = 11 + (MY_PORT - 2222)
    return [("eno1", 1000, f"192.0.2.{i}/24"), ("ens1f0", 100000, f"10.20.1.{i}/16"), ("ens1f1", 100000, f"10.20.2.{i}/16"),
            ("ens2f0", 100000, "")]


def port_counters(cmd: str) -> str:
    """2.1.17: each data port's byte counters. The route's port always carries traffic; the second port only when
    ARP is set (arp_ignore=1), as on a real dual-port client whose second port answers for nothing otherwise."""
    import time as _t
    out = []
    for d in re.findall(r"d='?([\w.-]+)'?; ib=", cmd):
        rate = 2e9 if d == "ens1f0" else (2e9 if _sc("net.ipv4.conf.all.arp_ignore") == 1 else 1e6)
        v = int(_t.time() * rate)
        out.append(f"@@PT|{d}|net|{v}|{v}")
    return "\n".join(out) + "\n"


def workbench(cmd: str) -> str | None:
    """Answers the 🧪 Auto Performance Workbench's commands like a real client would (None: not one of them)."""
    if "@@PT|" in cmd:
        return port_counters(cmd)
    if cmd.lstrip().startswith("elbencho") and "--hostsfile" in cmd:
        return None                                    # a tuning round: fake_elbencho / round_elbencho
    if "workbench-live.csv" in cmd:
        if cmd.startswith("rm -f"):
            LIVE.clear()
            return ""
        m = re.search(r"tail -n \+(\d+)", cmd)
        if m:
            return "".join(x + "\n" for x in LIVE[int(m.group(1)) - 1:])
    if cmd.strip() == "head -1 /proc/stat":
        busy = random.randint(300, 700)
        CPU[0] += busy
        CPU[1] += 1000
        return f"cpu  {CPU[0]} 0 0 {CPU[1] - CPU[0]} 0 0 0 0 0 0\n"
    if cmd.startswith("pkill"):
        return ""
    if "@@WB|nproc" in cmd:
        out = ["@@WB|nproc|32", f"@@WB|mem|{64 * 1024 ** 3}", "@@WB|numa|2", "@@WB|cpu|Mock Xeon Gold 6338 @ 2.00GHz",
               "@@WB|kernel|6.8.0-49-generic", "@@WB|elbencho|elbencho 3.0.19", "@@WB|flag|timelimit",
               "@@WB|flag|livecsv", "@@WB|flag|liveint", "@@WB|flag|hostsfile", "@@WB|flag|blockvarpct", "@@WB|flag|latpercent9s", "@@WB|port|0", "@@WB|vastnfs|4.0.32"]
        for mp in re.findall(r"M=(\S+); S=", cmd):
            mp = mp.strip("'")
            out.append(f"@@WB|mp|{mp}|{'10.20.0.11:/view nfs' if mp in MOUNTS else ''}|{1 if mp in DIRS else 0}|1")
        if "route get" in cmd:
            out.append("@@WB|route|ens1f0|100000")
        for port in re.findall(r"/dev/tcp/'[^']*'/(\d+)", cmd):
            out.append(f"@@WB|tcp|{port}|ok")
        out += [f"@@WB|nic|{d}|{'up' if a else 'down'}|{sp}|{a}" for d, sp, a in _nics()] + ["@@WB|rdma|0|missing", f"@@WB|arp|{_sc('net.ipv4.conf.all.arp_ignore')}|{_sc('net.ipv4.conf.all.arp_announce')}|2"]
        return "\n".join(out) + "\n"
    if "@@LPC|ip -br addr" in cmd:                   # localports found right before mounting (2.1.12)
        out = ["@@LPC|ip -br addr", "lo               UNKNOWN        127.0.0.1/8 ::1/128"]
        out += [f"{d:<16} {'UP' if a else 'DOWN':<14} {a}" for d, sp, a in _nics()]
        out += ["@@LPC|ibdev2netdev", "mlx5_0 port 1 ==> ens1f0 (Up)", "mlx5_1 port 1 ==> ens1f1 (Up)", "mlx5_2 port 1 ==> ens2f0 (Down)"]
        m = re.search(r"ip route get (\S+)", cmd)
        if m:
            out += [f"@@LPC|ip route get {m.group(1)}", f"{m.group(1)} dev ens1f0 src {_nics()[1][2].split('/')[0]} uid 1000", "    cache"]
        return "\n".join(out) + "\n"
    if "@@ARP|" in cmd:                              # 2.1.15: the ARP values (read-only)
        keys = re.search(r"for k in (.*?); do", cmd)
        return "".join(f"@@ARP|{k}|{_sc(k)}\n" for k in shlex.split(keys.group(1))) if keys else ""
    if "sysctl -w " in cmd:
        for k, v in re.findall(r"(net\.ipv4\.conf\.[\w/.:@-]+\.arp_(?:ignore|announce))=(\d+)", cmd):
            SYSCTL[k] = int(v)
        return "".join(f"{k} = {v}\n" for k, v in re.findall(r"(net\.ipv4\.conf\.[\w/.:@-]+\.arp_\w+)=(\d+)", cmd))
    if re.search(r"(^|['\s])sysctl net\.ipv4", cmd):
        return "".join(f"{k} = {_sc(k)}\n" for k in re.findall(r"net\.ipv4\.conf\.[\w/.:@-]+\.arp_\w+", cmd))
    if "@@LP|nic" in cmd:                            # localports: the data ports (2.1.11)
        out = (["@@LP|route|ens1f0"] if "route get" in cmd else []) + [f"@@LP|nic|{d}|{'up' if a else 'down'}|{sp}|{a}" for d, sp, a in _nics()]
        out += [f"@@LP|sysctl|{_sc('net.ipv4.conf.all.arp_ignore')}|{_sc('net.ipv4.conf.all.arp_announce')}|2", "@@LP|vastnfs|4.0.32"]
        return "\n".join(out) + "\n"
    if "@@NP|iperf3" in cmd:                         # network path check: tools, MTU, path MTU
        out = ["@@NP|iperf3|1", "@@NP|tracepath|1"]
        if "route get" in cmd:
            out += ["@@NP|mtu|9000", "@@NP|pmtu|9000"]
        return "\n".join(out) + "\n"
    m = re.search(r"iperf3 -s -1 -p (\d+)", cmd)
    if m:
        return f"iperf3 server listening on port {m.group(1)}\n"
    if re.search(r"iperf3 -c \S+ -p \d+", cmd):
        gb = round(random.uniform(80, 90), 1)
        return (f"[SUM]   0.00-5.00   sec  {gb * 5 / 8:.1f} GBytes  {gb} Gbits/sec    0             sender\n"
                f"[SUM]   0.00-5.00   sec  {gb * 5 / 8:.1f} GBytes  {gb} Gbits/sec                  receiver\n\n"
                "iperf Done.\n")
    m = re.match(r"^mkdir -p '?([^' ]+)'?$", cmd.strip())
    if m:
        DIRS.add(m.group(1))
        return ""
    m = re.match(r'^if mountpoint -q \'?([^\' ;]+)\'?; then echo "MOUNTED', cmd.strip())
    if m:                                   # 2.1.26: vperfcheck's own folder, checked before the run mounts it
        mp = m.group(1)
        return (f"MOUNTED {SOURCES.get(mp, '10.20.0.11:/view')}\n" if mp in MOUNTS else "EMPTY\n" if mp in DIRS else "MISSING\n")
    m = re.match(r"^umount '?([^' ]+)'?$", cmd.strip())
    if m:
        MOUNTS.pop(m.group(1), None)
        return ""
    m = re.match(r"^mount .* (\S+:\S+) (\S+)$", cmd.strip())
    if m:
        MOUNTS[m.group(2)] = "nfs4" if "vers=4" in cmd else "nfs"
        SOURCES[m.group(2)] = m.group(1)
        SPREAD[m.group(2)] = "spread_reads" in cmd
        READ_AHEAD[m.group(2)] = 128
        return ""
    m = re.match(r"^findmnt -n -o SOURCE,FSTYPE,OPTIONS -M '?([^' ]+)'?$", cmd.strip())
    if m:
        mp = m.group(1)
        return f"10.20.0.11:/view {MOUNTS[mp]} rw,vers={4.1 if MOUNTS[mp] == 'nfs4' else 3},nconnect=8\n" if mp in MOUNTS else None
    m = re.search(r"mountpoint -d '?([^' )]+)'?\)/read_ahead_kb$", cmd.strip())
    if m:
        return f"{READ_AHEAD.get(m.group(1), 128)}\n"
    m = re.search(r"DEV=\$\(mountpoint -d '?([^' )]+)'?\) && echo (\d+) >", cmd)
    if m:
        if m.group(1) not in MOUNTS:
            return "mountpoint: not a mountpoint\n"
        READ_AHEAD[m.group(1)] = int(m.group(2))
        return f"read_ahead_kb for 0:55 = {m.group(2)}\n"
    m = re.search(r"if ! mountpoint -q '?([^' ;]+)'?; then", cmd)
    if m:
        gone = MOUNTS.pop(m.group(1), None)
        return f"{m.group(1)} unmounted\n" if gone else f"{m.group(1)} is not mounted\n"
    m = re.search(r"mkdir -p '?([^' ]+/(?:vast-bench-\w+|benchmark-test-files/\w+))'? && chmod", cmd)
    if m:
        return f"dataset folder {m.group(1)} ready\n"
    m = re.search(r"rm -rf -- '?([^' ]+/(?:vast-bench-\w+|benchmark-test-files/\w+))'?", cmd)
    if m:
        return f"deleting {m.group(1)} (0)\ndeleted\n"
    m = re.search(r"rmdir '?([^' ]+)'? 2>/dev/null", cmd)
    if m:
        DIRS.discard(m.group(1))
        return f"{m.group(1)} removed\n"
    if "elbencho --service" in cmd:
        return "elbencho service started\n"
    if cmd.startswith("elbencho --quit"):
        return "elbencho service stopped\n"
    if "workbench.hosts" in cmd:
        return ""
    if cmd.strip() == "true":
        return ""
    return None


class Server(asyncssh.SSHServer):
    def begin_auth(self, username):
        return True

    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return password == "test"


def fake_elbencho(cmd: str) -> str:
    op = "WRITE" if " -w" in cmd else "READ" if " -r" in cmd else "RMFILES"
    mib = random.randint(3000, 6000)
    t = round(random.uniform(8, 12), 3)
    return (
        "OPERATION   RESULT TYPE         FIRST DONE   LAST DONE\n"
        "=========== ================    ==========   =========\n"
        f"{op:<11} Elapsed time     :     {t}s     {t + 0.4:.3f}s\n"
        f"            IOPS             :      {mib}       {mib - 40}\n"
        f"            Throughput MiB/s :      {mib}       {mib - 40}\n"
        f"            Total MiB        :      {mib * 10}      {mib * 10 + 300}\n"
        + ("            IO latency       : [ min=420us avg=1.45ms max=26.3ms ]\n"
           f"            IO lat % us      : [ 1%<=560 50%<=1216 75%<=1904 99%<={random.randint(3400, 3900)} 99.9%<=4928 ]\n"
           if "--lat" in cmd else "")
        + "---\n"
    )


def fake_fio(cmd: str) -> str:
    """fio --output-format=json, made up: ~5.5 GB/s sequential, ~180k random IOPS per client."""
    import json as _json
    rw = re.search(r"--rw=(\w+)", cmd).group(1)
    rand = rw.startswith("rand")
    bw = random.uniform(150e3, 190e3) * 4096 if rand else random.uniform(5.2e9, 5.8e9)
    iops = bw / (4096 if rand else 1048576)
    side = {"bw_bytes": int(bw), "bw": int(bw / 1024), "iops": iops, "clat_ns": {"mean": 850000.0 if not rand else 180000.0}}
    zero = {"bw_bytes": 0, "bw": 0, "iops": 0.0, "clat_ns": {"mean": 0.0}}
    job = {"jobname": "vtb", "read": side if "read" in rw else zero, "write": side if "write" in rw else zero}
    return "[mock] fio\n" + _json.dumps({"fio version": "fio-3.28", "jobs": [job]}, indent=1) + "\n"


async def run_fio(process, cmd: str) -> bool:
    """A fake fio run: the lay-down (no --runtime) takes 2 s, a timed run up to 8 s. Ctrl-C (from the app's Stop)
    or a "pkill ... fio" from another session ends it early with no result, like fio stopped by a signal.
    Returns True when it was stopped (the caller must not write a result)."""
    m = re.search(r"--runtime=(\d+)", cmd)
    secs = min(int(m.group(1)), 8) if m else 2
    ev = asyncio.Event()
    FIO_STOP.add(ev)

    async def ctrl_c() -> None:
        while True:
            try:
                ch = await process.stdin.read(1)
            except asyncssh.TerminalSizeChanged:
                continue
            except Exception:  # noqa: BLE001
                return
            if not ch:
                return
            if "\x03" in ch:
                ev.set()
                return

    watch = asyncio.create_task(ctrl_c())
    try:
        await asyncio.wait_for(ev.wait(), secs)
        stopped = True
    except asyncio.TimeoutError:
        stopped = False
    finally:
        watch.cancel()
        FIO_STOP.discard(ev)
    if stopped:
        process.stdout.write("fio: terminating on signal 2\n")
        process.exit(130)
        return True
    process.stdout.write(fake_fio(cmd))
    return False


def s3_parts_error(cmd: str) -> str:
    """elbencho's own check before an S3 write: more than 10,000 parts per object stops the run (exit 1)."""
    if "--s3endpoints" not in cmd or not re.search(r"(?:^|\s)-w(?:\s|$)", cmd) or "--s3nompcheck" in cmd:
        return ""
    unit = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4}
    size = lambda flag: (lambda m: int(m.group(1)) * unit[m.group(2).lower()] if m else 0)(  # noqa: E731
        re.search(rf"(?:^|\s){flag} (\d+)([kmgtKMGT]?)\b", cmd))
    obj, blk = size("-s"), size("-b")
    if not obj or not blk or obj <= blk or -(-obj // blk) <= 10000:
        return ""
    return ("ERROR: The specified multi-part upload would exceed 10,000 parts per object. This exceeds the S3 "
            "specification and thus is likely to get rejected by the server. Consider a smaller object size (\"-s\") "
            "or a larger part block size (\"-b\"). The option \"--s3nompcheck\" disables this check. "
            f"Object size: {obj}; Smallest part block size in mix: {blk}; Resulting number of parts: {-(-obj // blk)}\n")


async def round_elbencho(process, cmd: str) -> None:
    """A workbench round: throughput that grows with threads x iodepth and levels off, live CSV lines each second."""
    import math
    g = lambda flag, d: (re.search(rf"{flag} (\S+)", cmd) or [None, d])[1]  # noqa: E731
    t, qd, b = int(g("-t", 16)), int(g("--iodepth", 1)), g("-b", "1m")
    tl = int(g("--timelimit", 0))
    par = t * qd * 2                                   # two mock clients
    if b == "4k":
        mib = 0
        iops = 900000 * (1 - math.exp(-par / 700)) * random.uniform(0.97, 1.03)
    else:
        mib = 30000 * (1 - math.exp(-par / 120)) * {"256k": 0.8, "1m": 1, "4m": 1.06, "16m": 1.03, "64m": 1.0}.get(b, 1)
        mib *= (1.08 if "--direct" not in cmd and " -r " in cmd else 1) * random.uniform(0.97, 1.03)
        if " -r " in cmd and any(SPREAD.get(mp) for mp in SPREAD if f" {mp}/" in cmd or f"'{mp}/" in cmd):
            mib *= 1.12
        iops = mib / (int(re.sub(r"\D", "", b) or 1) * (1 if b.endswith("m") else 1 / 1024))
    secs = min(tl, 6) if tl else 4
    LIVE.append("Label,Phase,RuntimeMS,Rank,MixType,Done%,DoneBytes,MiB/s,IOPS,Entries,Entries/s,Active,CPU,Service")
    busy_f = os.path.join(tempfile.gettempdir(), "vtb-mock-cluster-busy")   # dev/mock_vms.py: the cluster is busy
    for i in range(1, secs + 1):
        await asyncio.sleep(1)
        with open(busy_f, "a"):
            os.utime(busy_f, None)
        f = min(1.0, i / 2)                            # ramp up over the first 2 s
        LIVE.append(f"wb,{'WRITE' if ' -w ' in cmd else 'READ'},{i * 1000},Total,,{i * 100 // secs},0,"
                    f"{mib * f * random.uniform(0.95, 1.05):.0f},{iops * f:.0f},0,0,{t * 2},50,")
    op = "WRITE" if " -w " in cmd else "READ"
    process.stdout.write(
        "OPERATION   RESULT TYPE         FIRST DONE   LAST DONE\n"
        "=========== ================    ==========   =========\n"
        f"{op:<11} Elapsed time     :     {secs}.000s     {secs}.100s\n"
        f"            IOPS             :      {iops:.0f}       {iops * 0.99:.0f}\n"
        f"            Throughput MiB/s :      {mib:.0f}       {mib * 0.99:.0f}\n"
        f"            Total MiB        :      {mib * secs:.0f}      {mib * secs:.0f}\n"
        + (lat_lines(t * qd, b) if "--lat " in cmd + " " else "") + "---\n")


def lat_lines(par: int, b: str) -> str:
    """elbencho --lat --latpercent --latpercent9s 1: latency grows with what is in flight."""
    avg = (200 if b == "4k" else 900) * (1 + par / 400) * random.uniform(0.95, 1.05)
    fm = lambda us: f"{us:.0f}us" if us < 1000 else f"{us / 1000:.2f}ms"  # noqa: E731
    return (f"            IO latency       : [ min={fm(avg * 0.3)} avg={fm(avg)} max={fm(avg * 9)} ]\n"
            f"            IO lat % us      : [ 1%<={avg * 0.4:.0f} 50%<={avg * 0.9:.0f} 75%<={avg * 1.2:.0f} "
            f"99%<={avg * 3:.0f} 99.9%<={avg * 5:.0f} ]\n")


async def readline(process) -> str:
    while True:
        try:
            return await process.stdin.readline()
        except asyncssh.TerminalSizeChanged:
            continue


VPC_RESULTS: dict[str, str] = {}     # resdir -> results.json text of a mock vperfcheck run
VPC_FIGS = {"file-write-bw": ("WRITE", 25.0e9, None), "file-read-bw": ("READ", 31.0e9, None),
            "file-write-iops": ("WRITE", None, 210000), "file-read-iops": ("READ", None, 420000),
            "s3-write-bw": ("WRITE", 9.0e9, None), "s3-read-bw": ("READ", 29.0e9, None), "s3-read-iops": ("READ", None, 150000)}


def mock_vperfcheck(cmd: str, user: str):
    """2.1.25: just enough of vperfcheck for the plan tool: install check, jq/aws, SSH trust test, a run that
    leaves results.json in its --resdir, and reading those results back. None: not a vperfcheck command."""
    import json as _json
    from datetime import datetime as _dt, timezone as _tz
    if VPC_EMPTY:
        c = cmd.strip()
        m = re.match(r"^mountpoint -q '?([^' ;|&]+)'?$", c)
        if m:                                   # the readiness check
            return ("out", "", 0 if m.group(1) in MOUNTS else 1)
        m = re.match(r"^mountpoint -q '?([^' ]+)'? \|\| \{ echo \"(.*?)\"; exit 1; \}; mkdir -p (\S+)", c)
        if m:                                   # install step 1: the folder on the shared view
            if m.group(1) not in MOUNTS:
                return ("out", m.group(2) + "\n", 1)
            return ("out", f"drwxr-xr-x 2 {user} {user} 4096 {m.group(3)}\n", 0)
        if "curl -fsSL" in c and "vperfcheck" in c:
            if NO_NET:
                return ("out", "curl: (6) Could not resolve host: vast-vperfsanity.s3.amazonaws.com\n"
                               "wget: unable to resolve host address 'vast-vperfsanity.s3.amazonaws.com'\n", 4)
            VPC["installed"] = True
            return ("out", "vperfcheck 2.4.0-mock is in the install folder\nprofiles: file-read-bw file-write-bw\n", 0)
        if "tar -xzf /tmp/vtb-vperfcheck-" in c:
            VPC["installed"] = True
            return ("out", "2.4.0-mock\n", 0)
        if "/.version" in c and "/profiles" in c and not VPC["installed"]:
            return ("out", "cat: .version: No such file or directory\n", 1)
        if c.startswith("ssh -n -o BatchMode=yes") and not VPC["trusted"]:
            return ("out", "Permission denied (publickey,password).\n", 255)
        if "ssh-keygen" in c:
            return ("out", "@@STATE created\n@@PUB ssh-ed25519 AAAAC3NzaC1lZDI1NTE5mockkey vast-test-bench-vperfcheck@mock\n", 0)
        if "authorized_keys" in c and "read -r KEY" in c:
            return ("out", "key added to ~/.ssh/authorized_keys\n", 0)
        if ".vtb-tmp" in c:
            VPC["trusted"] = True
            return ("out", "", 0)
        if "awk -v b=" in c and "~/.ssh/config" in c.replace("C=~/.ssh/config", "~/.ssh/config"):
            return ("out", "", 0)
    if "/.version && ls " in cmd and "/profiles" in cmd:
        return ("out", "2.4.0-mock\n" + "\n".join(VPC_FIGS) + "\nfile-read-lat\nfile-write-lat\ns3-read-lat\n", 0)
    if cmd.strip() in ("command -v jq", "command -v aws"):
        return ("out", "/usr/bin/" + cmd.split()[-1] + "\n", 0)
    if cmd.startswith("ssh -n -o BatchMode=yes"):
        return ("out", f"{user}@mock-client\n", 0)
    m = re.search(r"cat '?([^' ]+)'?/results\.(json|csv|txt)$", cmd)
    if m and m.group(1) in VPC_RESULTS:
        body = VPC_RESULTS[m.group(1)]
        if m.group(2) == "json":
            return ("out", body, 0)
        return ("out", "profile,operation,MiB/s,IOPS\n" if m.group(2) == "csv" else "mock vperfcheck summary\n", 0)
    if "./vperfcheck.sh" in cmd and "--resdir" in cmd:
        args = shlex.split(cmd.split("&&")[-1])
        get = lambda k: args[args.index(k) + 1] if k in args else ""   # noqa: E731
        resdir, tests = get("--resdir"), [t for t in get("--test").split(",") if t]
        tail = args[args.index(resdir) + 1:]
        hosts = [a for a in (tail[:tail.index("--")] if "--" in tail else tail) if not a.startswith("-")]
        n = max(1, len(hosts))
        recs = []
        now = _dt.now(_tz.utc).strftime("%Y-%m-%dT%H:%M:%S.%f+0000")
        if get("--prep") == "auto":
            recs.append({"label": "prep", "phase_type": "WRITE", "iso_start_date": now,
                         "config": {"hosts": n, "threads": 16, "block_size": 1048576},
                         "last_done": {"bytes/s": 20e9, "bytes": 2e12, "elapsed_time_ms": 100000}})
        for t in tests:
            op, bps, iops = VPC_FIGS.get(t, ("READ", 1e9, None))
            done = {"elapsed_time_ms": 60000}
            if bps:
                done.update({"bytes/s": bps, "bytes": bps * 60, "iops": bps / 1048576})
            else:
                done.update({"bytes/s": iops * 4096, "bytes": iops * 4096 * 60, "iops": iops})
            recs.append({"label": t, "phase_type": op, "iso_start_date": now,
                         "config": {"hosts": n, "threads": 32, "block_size": 1048576 if bps else 4096},
                         "first_done": done, "last_done": done})
        VPC_RESULTS[resdir] = "\n".join(_json.dumps(r) for r in recs)
        out = "".join(f"[mock vperfcheck] {t}: done on {n} host(s)\n" for t in tests)
        tm = get("--time") or "60s"
        secs = int(tm[:-1]) * {"s": 1, "m": 60, "h": 3600}.get(tm[-1], 1) if tm[-1] in "smh" else int(tm)
        return ("run", out, min(8.0, max(1.0, secs / 10)))
    return None


async def handle(process: asyncssh.SSHServerProcess):
    user = process.get_extra_info("username")
    if process.command is None:  # interactive shell
        prompt = f"{user}@mock-client:~$ "
        process.stdout.write(f"Welcome to the mock client ({user}). Commands are only echoed.\r\n{prompt}")
        line = ""
        try:
            while True:
                try:
                    ch = await process.stdin.read(1)
                except asyncssh.TerminalSizeChanged:
                    continue  # the browser terminal was resized
                if not ch:
                    break
                if ch in ("\r", "\n"):
                    process.stdout.write("\r\n")
                    if line.strip() == "exit":
                        break
                    if line.strip():
                        process.stdout.write(f"[mock] {line}\r\n")
                    process.stdout.write(prompt)
                    line = ""
                elif ch == "\x7f":
                    if line:
                        line = line[:-1]
                        process.stdout.write("\b \b")
                elif ch == "\x03":
                    process.stdout.write("^C\r\n" + prompt)
                    line = ""
                else:
                    line += ch
                    process.stdout.write(ch)
        except asyncssh.BreakReceived:
            pass
        process.exit(0)
        return

    cmd = process.command
    if cmd.strip() == "sudo -n true":  # mock users need a sudo password
        process.exit(1)
        return
    if cmd.startswith("sudo -S"):
        pw = await readline(process)
        if pw.strip() != "test":
            process.stdout.write("sudo: incorrect password\n")
            process.exit(1)
            return
        cmd = shlex.split(cmd)[-1]
        process.stdout.write("[mock] (via sudo)\n")
    await asyncio.sleep(0.3)
    if cmd.lstrip().startswith("pkill") and "fio" in cmd:   # the app's Stop for a test plan's fio
        for ev in list(FIO_STOP):
            ev.set()
    wb = workbench(cmd)
    if wb is not None:
        process.stdout.write(wb)
        process.exit(0)
        return
    vpc = mock_vperfcheck(cmd, user)
    if vpc is not None:
        if vpc[0] == "run":
            await asyncio.sleep(vpc[2])
            process.stdout.write(vpc[1])
            process.exit(0)
        else:
            process.stdout.write(vpc[1])
            process.exit(vpc[2])
        return
    if "@@PM" in cmd:  # package check script
        process.stdout.write("@@PM|apt\n")
        versions = {"nano": "GNU nano, version 6.2", "fio": "fio-3.28", "nfs-utils": "mount.nfs present",
                    "elbencho": "elbencho 3.0.19"}
        # packages.system entries: everything the script asks about that the mock has no version for
        system = [n for n in re.findall(r"@@PKG\|([^|$]+)\|", cmd) if n not in versions]
        for name in system:
            versions[name] = "1.0-1"
        for name, ver in versions.items():
            if name in INSTALLED:
                process.stdout.write(f"@@PKG|{name}|0|{ver}\n")
            elif name in system:
                process.stdout.write(f"@@PKG|{name}|1|not installed\n")
            else:
                process.stdout.write(f"@@PKG|{name}|127|bash: {name}: command not found\n")
        if "nano" not in UPGRADED:
            process.stdout.write("@@UPG|nano/jammy-updates 6.2-1ubuntu0.1 amd64 [upgradable from: 6.2-1]\n")
        process.exit(0)
        return
    if "apt-get install" in cmd:
        # simulate a question so the app's "waiting for input" path is exercised
        process.stdout.write("Reading package lists... Done\nDo you want to continue? [Y/n] ")
        ans = (await readline(process)).strip().lower()
        if ans not in ("", "y", "yes"):
            process.stdout.write("Abort.\n")
            process.exit(1)
            return
        names = cmd.split("install -y", 1)[-1].replace("--only-upgrade", "").replace("--reinstall", "").split()
        for n in names:
            INSTALLED.add("nfs-utils" if n == "nfs-common" else n)
            UPGRADED.add(n)
        process.stdout.write(f"[mock] installed/updated: {' '.join(names)}\n")
        process.exit(0)
        return
    if "apt-get remove -y" in cmd or "apt-get purge -y" in cmd:
        names = cmd.split(" -y", 1)[-1].split()
        for n in names:
            INSTALLED.discard("nfs-utils" if n == "nfs-common" else n)
        process.stdout.write(f"[mock] removed: {' '.join(names)}\n")
        process.exit(0)
        return
    if "command -v elbencho" in cmd and "rm -f" in cmd:   # elbencho uninstall
        INSTALLED.discard("elbencho")
        process.stdout.write("removed /usr/local/bin/elbencho\n")
        process.exit(0)
        return
    if "elbencho.tar.gz" in cmd:
        INSTALLED.add("elbencho")
        process.stdout.write("[mock] downloaded elbencho static build\nelbencho 3.0.19\n")
        process.exit(0)
        return
    if "elbencho" in cmd and s3_parts_error(cmd):
        process.stdout.write(s3_parts_error(cmd))
        process.exit(1)
        return
    if cmd.lstrip().startswith("elbencho") and "--hostsfile" in cmd and "workbench.hosts" in cmd:
        await round_elbencho(process, cmd)
    elif cmd.lstrip().startswith("elbencho") and "--version" not in cmd:
        await asyncio.sleep(1)
        process.stdout.write(fake_elbencho(cmd))
    elif " fio --name=vtb" in cmd or cmd.lstrip().startswith("fio --name=vtb"):
        if await run_fio(process, cmd):
            return
    elif cmd.startswith("hostname; uname -sr"):   # 🔌 Test connection
        process.stdout.write(f"{user}-mock-client\nLinux 6.8.0-49-generic\nUbuntu 24.04.1 LTS\n")
    elif "fail" in cmd:
        process.stdout.write("[mock] simulated failure\n")
        process.exit(2)
        return
    else:
        process.stdout.write(f"[mock] ran: {cmd}\n")
    process.exit(0)


async def main():
    import sys
    global MY_PORT
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 2222
    MY_PORT = port
    if not KEY.exists():
        asyncssh.generate_private_key("ssh-ed25519").write_private_key(str(KEY))
    await asyncssh.create_server(Server, "127.0.0.1", port, server_host_keys=[str(KEY)], process_factory=handle,
                                 sftp_factory=VPC_EMPTY or None)   # 2.1.26: copying vperfcheck over from the laptop
    print(f"mock SSH on 127.0.0.1:{port} (password: test)", flush=True)
    await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
