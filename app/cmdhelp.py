"""What each parameter of a runbook command means (2.1.20), for the table under each command.

The rows are made from the command itself, so a table always matches its code block: every word of the command gets a
row, and a parameter the app has no explanation for still gets one that says so. The meanings come from:

- elbencho: its own help text (source/ProgArgs.cpp and source/modes/s3/S3ProgArgs.cpp in the elbencho repository);
- NFS mount options: nfs(5) (Debian nfs-common);
- VAST NFS driver options (localports, remoteports, spread_reads, spread_writes, nconnect above 16): VAST NFS docs,
  "Mount parameters" (vastnfs.vastdata.com, 4.5);
- read-ahead: the kernel's Documentation/ABI/testing/sysfs-class-bdi;
- fio: fio(1).

NOT_CONFIRMED lists meanings that none of those sources states; the table marks them.
"""
from __future__ import annotations

import re
import shlex
from typing import Any

UNKNOWN = "No explanation in the app yet; check the tool's own help."
NOT_CONFIRMED = {"port=20049", "group_reporting"}

# ---------------------------------------------------------------- elbencho (flag -> (takes a value, meaning))
ELB: dict[str, tuple[bool, str]] = {
    "--service": (False, "Run elbencho as a background service that waits for a coordinator to send it work."),
    "--port": (True, "TCP port of the elbencho service. Every machine's service and the coordinator use the same one."),
    "--hostsfile": (True, "File that lists the machines' elbencho services, one host:port per line. The coordinator "
                          "sends the test to all of them and adds their results up."),
    "--hosts": (True, "The elbencho services to talk to (host:port)."),
    "--quit": (False, "Stop the elbencho services named with --hosts or --hostsfile."),
    "--nolive": (False, "No live figures on the screen while the test runs (the result still prints at the end)."),
    "--livecsv": (True, "File where elbencho writes live progress figures in CSV format (the app reads it for its "
                        "live chart). Safe to leave in or to remove."),
    "--liveint": (True, "How often the live figures are updated, in milliseconds."),
    "-w": (False, "Write files (creates them if they don't exist)."),
    "--write": (False, "Write files (creates them if they don't exist)."),
    "-r": (False, "Read files."),
    "--read": (False, "Read files."),
    "-t": (True, "Number of I/O threads. With a hostsfile this is per machine, so the total is this times the number "
                 "of machines."),
    "--threads": (True, "Number of I/O threads per machine."),
    "-b": (True, "Block size: bytes read or written in one operation. For S3 it is also the multipart upload part "
                 "size and the ranged read size."),
    "--block": (True, "Block size: bytes read or written in one operation."),
    "-s": (True, "Size of each file (or S3 object)."),
    "--size": (True, "Size of each file (or S3 object)."),
    "-n": (True, "Number of directories per thread (0 means the threads share the given directory)."),
    "-N": (True, "Number of files per thread per directory."),
    "--iodepth": (True, "I/O queue depth per thread. 2 or more turns on asynchronous I/O (libaio)."),
    "--direct": (False, "Direct I/O (O_DIRECT): skips the machine's page cache, so the figure is the cluster's and not "
                        "the client's memory."),
    "--rand": (False, "Read or write at random offsets instead of in order."),
    "--blockvarpct": (True, "Percent of each block refilled with new random data between writes, so compression and "
                            "deduplication can't make the writes smaller. 100 = every block is new."),
    "--lat": (False, "Show minimum, average and maximum latency."),
    "--latpercent": (False, "Show latency percentiles."),
    "--latpercent9s": (True, "Number of nines in the highest latency percentile: 0 = p99, 1 = p99.9."),
    "--timelimit": (True, "Time limit in seconds for the phase."),
    "--infloop": (False, "Each thread starts its work again from the beginning when it reaches the end, until the "
                         "time limit ends the phase."),
    "--s3endpoints": (True, "S3 endpoint(s) to send requests to; the paths after it are then bucket names."),
    "--s3objprefix": (True, "Prefix put in front of every object name in the bucket."),
    "--s3key": (True, "S3 access key (hidden here; better given through the AWS_ACCESS_KEY_ID variable)."),
    "--s3secret": (True, "S3 secret key (hidden here; better given through the AWS_SECRET_ACCESS_KEY variable)."),
    "-F": (False, "Delete files."),
    "-D": (False, "Delete directories."),
    "-d": (False, "Create directories."),
}

# ---------------------------------------------------------------- NFS mount options
NFS: dict[str, str] = {
    "vers": "NFS protocol version.",
    "nfsvers": "NFS protocol version.",
    "proto": "Network transport to the server: tcp, or rdma for NFS over RDMA (less CPU per byte).",
    "port": "The server's NFS service port.",
    "nconnect": "Number of network connections for this one mount. Standard Linux allows up to 16; the VAST NFS "
                "driver allows more and suggests 4, 8 or 16 for TCP and 4 or 8 for RDMA.",
    "rsize": "Largest read request in bytes (the Linux client's maximum is 1048576, 1 MiB).",
    "wsize": "Largest write request in bytes (the Linux client's maximum is 1048576, 1 MiB).",
    "hard": "If the server stops answering, NFS requests are retried until it answers again (no I/O errors).",
    "soft": "If the server stops answering, a request fails after the retries (I/O error).",
    "timeo": "How long the client waits for an answer before retrying, in tenths of a second.",
    "retrans": "How many times the client retries a request before further recovery action.",
    "noatime": "Do not update file access times. nfs(5) notes it has no effect on NFS mounts.",
    "nodiratime": "Do not update directory access times. nfs(5) notes it has no effect on NFS mounts.",
    "lookupcache": "How the client caches directory lookups. positive: it trusts entries it found to exist.",
    "localports": "VAST NFS driver: which of this machine's network interfaces (names or addresses, joined by ~) send "
                  "the traffic. Lets one machine use every data port.",
    "remoteports": "VAST NFS driver: the cluster addresses (virtual IPs) the traffic is spread over; a range is "
                   "first-last. This is the multipath option.",
    "spread_reads": "VAST NFS driver (NFSv3 only): one file's reads may use several connections instead of one.",
    "spread_writes": "VAST NFS driver (NFSv3 only): one file's writes may use several connections instead of one.",
    "rdma": "Same as proto=rdma.",
    "sec": "Security flavor for the mount.",
    "actimeo": "Attribute cache time, in seconds.",
    "nolock": "No NFS file locking.",
}
NFS_VALUE = {
    ("vers", "3"): "NFSv3.", ("vers", "4.1"): "NFSv4.1.", ("vers", "4"): "NFSv4.",
    ("port", "20049"): "20049 is the usual port for NFS over RDMA.",
    ("timeo", "600"): "600 = 60 seconds.",
}

# ---------------------------------------------------------------- fio
FIO: dict[str, str] = {
    "name": "A name for the job in fio's output.",
    "directory": "Folder where fio puts its files (each machine has its own folder).",
    "direct": "1 = non-buffered I/O (O_DIRECT): skips the machine's page cache.",
    "ioengine": "How fio issues I/O. libaio = Linux native asynchronous I/O.",
    "iodepth": "Number of I/O units kept in flight against the file.",
    "numjobs": "Number of copies of the job running at once. $(nproc) = one per CPU core.",
    "size": "Total file I/O per job (here the machine's share split over the jobs).",
    "refill_buffers": "New data in the buffers on every write, not only at the start.",
    "randrepeat": "0 = a different random pattern on every run.",
    "buffer_compress_percentage": "How compressible the written data is. 0 = not compressible.",
    "dedupe_percentage": "Percent of written buffers that are identical (deduplicable). 0 = none.",
    "group_reporting": "Report all the jobs together as one result (the sum).",
    "output-format": "Format of the report; json is what the app reads.",
    "rw": "I/O pattern: read, write, randread or randwrite.",
    "bs": "Block size of each I/O.",
    "runtime": "How long the job runs, in seconds.",
    "ramp_time": "Seconds of warm-up before fio starts counting.",
    "time_based": "Keep going until runtime ends, even when the files are fully read or written.",
    "startdelay": "Wait this long before starting (lines the machines up).",
}

SHELL: dict[str, str] = {
    "sudo": "Run the rest of the line as root.",
    "mkdir -p": "Make the folder, and any parent folders; no error if it is already there.",
    "chmod 0777": "Let every user write in the folder (the benchmark may run as another user than the one who made it).",
    "mount": "Mount (attach) a remote file system on this machine.",
    "-t nfs": "File system type: NFS.",
    "-o": "The mount options that follow, separated by commas.",
    "umount": "Unmount (detach) the file system.",
    "rmdir --ignore-fail-on-non-empty": "Remove the folder only if it is now empty (the other protocol's test files "
                                        "may still be in it); otherwise leave it, with no error.",
    "rm -rf": "Delete the folder and everything in it, without asking. Deleted test files can't be recovered.",
    "cat": "Print the file.",
    "export": "Set a variable for the commands run after it in this terminal.",
    "mountpoint": "Checks that the folder really is a mounted file system and says so. If it is not, the rest of the "
                  "line does not run, so nothing happens on the machine's own disk.",
}


def _md(s: Any) -> str:
    """A value for a Markdown table cell: in code, pipes escaped."""
    s = str(s).replace("|", "\\|")
    return f"`{s}`" if s else ""


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def table(rows: list[tuple[str, str, str]]) -> list[str]:
    """Markdown table lines: Parameter | Value | What it does."""
    if not rows:
        return []
    out = ["| Parameter | Value | What it does |", "|---|---|---|"]
    for p, v, m in rows:
        out.append(f"| {_md(p)} | {_md(v) if v else '-'} | {_cell(m)} |")
    return out + [""]


def _words(cmd: str) -> list[str]:
    try:
        return shlex.split(cmd, posix=True)
    except ValueError:
        return cmd.split()


VPC: dict[str, str] = {
    "cd": "Go to the folder where vperfcheck is installed (on the shared VAST view, so every machine sees it).",
    "./vperfcheck.sh": "VAST's health check. It starts elbencho on every machine named at the end and runs VAST's standard "
                       "test profiles on all of them at once.",
    "--dir": "Where the test files go: a folder on the mounted VAST view, or s3://bucket/prefix/ for S3.",
    "--prep": "Lay the test files out before the test. auto: vperfcheck picks the size. Without --prep it reuses the files "
              "an earlier vperfcheck run laid out in the same place.",
    "--test": "The profile to run: VAST's standard test for one kind of load (for example file-read-bw).",
    "--time": "How long the profile runs.",
    "--threads": "I/O threads per machine (otherwise the profile's own number).",
    "--verbose": "Print more of what vperfcheck does.",
    "--resdir": "The folder for this run's results (results.json, results.csv, results.txt).",
    "--stop": "Stop the elbencho services on the machines when the run ends.",
    "--noloop": "Run each test once instead of looping until the time is up.",
    "--lat": "Also report latency.",
    "hosts": "The machines that make the load (their addresses). The machine you run this on must sign in to each of "
             "them over SSH with no password.",
    "--": "What follows goes straight to elbencho.",
    "--nolive": "elbencho: no live figures on the screen while the test runs.",
}


def vperfcheck_rows(cmd: str) -> list[tuple[str, str, str]]:
    """Rows for "cd <install> && ./vperfcheck.sh ...": each option, the machines, and what goes to elbencho."""
    import shlex as _sh
    rows: list[tuple[str, str, str]] = []
    pre, _, body = cmd.partition("./vperfcheck.sh")
    m = re.match(r"\s*cd (\S+) &&", pre)
    if m:
        rows.append(("cd", m.group(1).strip("'"), VPC["cd"]))
    rows.append(("./vperfcheck.sh", "", VPC["./vperfcheck.sh"]))
    try:
        args = _sh.split(body)
    except ValueError:
        args = body.split()
    i, hosts = 0, []
    while i < len(args):
        a = args[i]
        if a == "--":
            rest = args[i + 1:]
            rows.append(("--", " ".join(rest), VPC["--"] + (" " + VPC["--nolive"] if rest == ["--nolive"] else "")))
            break
        if a.startswith("--"):
            takes = a in ("--dir", "--prep", "--test", "--time", "--threads", "--resdir", "--block", "--filesize",
                          "--iodepth", "--direct", "--rand", "--autosize", "--autotime")
            v = args[i + 1] if takes and i + 1 < len(args) else ""
            rows.append((a, v, VPC.get(a, UNKNOWN)))
            i += 2 if takes else 1
            continue
        hosts.append(a)
        i += 1
    if hosts:
        rows.append(("machines", " ".join(hosts), VPC["hosts"]))
    return rows


def _note(meaning: str, key: str, ctx: dict | None) -> str:
    ctx = ctx or {}
    extra = []
    if key in (ctx.get("tuned") or ()):
        extra.append(ctx.get("tuned_note") or "Value picked by the tuner.")
    if key in (ctx.get("differs") or {}):
        extra.append(ctx["differs"][key])
    if key in NOT_CONFIRMED:
        extra.append("(meaning not confirmed in the tool's own documentation)")
    return " ".join([meaning, *extra]).strip()


def mount_rows(cmd: str, ctx: dict | None = None) -> list[tuple[str, str, str]]:
    w = _words(cmd)
    rows: list[tuple[str, str, str]] = []
    i = 0
    if w[:1] == ["sudo"]:
        rows.append(("sudo", "", SHELL["sudo"]))
        i = 1
    if i < len(w) and w[i] == "mount":
        rows.append(("mount", "", SHELL["mount"]))
        i += 1
    rest: list[str] = []
    while i < len(w):
        x = w[i]
        if x == "-t" and i + 1 < len(w):
            rows.append(("-t", w[i + 1], f"File system type: {w[i + 1]}."))
            i += 2
        elif x == "-o" and i + 1 < len(w):
            rows.append(("-o", "", SHELL["-o"]))
            for opt in [o for o in w[i + 1].split(",") if o]:
                k, _, v = opt.partition("=")
                base = NFS.get(k)
                meaning = base or UNKNOWN
                if base and (k, v) in NFS_VALUE:
                    meaning = f"{base} {NFS_VALUE[(k, v)]}"
                key = f"{k}={v}" if (f"{k}={v}" in NOT_CONFIRMED) else k
                rows.append((k, v, _note(meaning, key, ctx)))
            i += 2
        else:
            rest.append(x)
            i += 1
    if len(rest) >= 2:
        src, mp = rest[-2], rest[-1]
        host, _, path = src.partition(":")
        rows.append(("server:/export", src, _note(f"The cluster address to mount from ({host}) and the exported "
                                                  f"path ({path or '-'}).", "server", ctx)))
        rows.append(("mount point", mp, "The local folder where the VAST view appears."))
    return rows


def elbencho_rows(cmd: str, ctx: dict | None = None) -> list[tuple[str, str, str]]:
    w = _words(cmd)
    rows: list[tuple[str, str, str]] = []
    i = 1 if w[:1] == ["elbencho"] else 0
    if i:
        rows.append(("elbencho", "", "The benchmark tool."))
    paths: list[str] = []
    while i < len(w):
        x = w[i]
        flag, eq, inline = x.partition("=") if x.startswith("--") else (x, "", "")
        if flag in ELB:
            takes, meaning = ELB[flag]
            val = inline if eq else (w[i + 1] if takes and i + 1 < len(w) else "")
            if flag in ("--s3key", "--s3secret"):
                val = "<hidden>"
            rows.append((flag, val, _note(meaning, flag, ctx)))
            i += 1 + (1 if takes and not eq else 0)
        elif x.startswith("-"):
            rows.append((x, "", UNKNOWN))
            i += 1
        else:
            paths.append(x)
            i += 1
    if paths:
        shown = paths if len(paths) <= 2 else [paths[0], "…", paths[-1]]
        what = ("Bucket and object names; elbencho itself expands [1-N] into N objects." if (ctx or {}).get("s3")
                else "The files to read or write. In bash, {1..N} expands into N file names, one per file.")
        rows.append(("files", " ".join(shown), what))
    return rows


def fio_rows(cmd: str, ctx: dict | None = None) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    pre, sep, post = cmd.partition("&& fio ")
    if sep:
        d = _words(pre.replace("mkdir -p", "", 1))
        rows.append(("mkdir -p", d[0] if d else "", SHELL["mkdir -p"]))
        rows.append(("fio", "", "The benchmark tool."))
        body = post
    else:
        body = cmd.replace("fio ", "", 1)
    for opt in re.findall(r"--([\w-]+)(?:=('[^']*'|\$\(\((?:[^()]|\([^()]*\))*\)\)\w*|\S+))?", body):
        k, v = opt
        rows.append((f"--{k}", v.strip("'"), _note(FIO.get(k, UNKNOWN), k, ctx)))
    return rows


def readahead_rows(mp: str, kb: Any) -> list[tuple[str, str, str]]:
    return [("sudo bash -c '…'", "", "Run the quoted commands as root (writing to /sys needs root)."),
            ("mountpoint -d", mp, "Prints the mount's device number (major:minor). The kernel names the NFS mount's "
                                  "read-ahead settings after it."),
            ("/sys/class/bdi/$DEV/read_ahead_kb", str(kb), "Size of the read-ahead window in kilobytes: how much the "
             "kernel reads ahead of the application on sequential reads. Larger helps big sequential reads over NFS."),
            ("cat …/read_ahead_kb", "", "Prints the value now set, to check it.")]


def service_rows(port: Any) -> list[tuple[str, str, str]]:
    return [("elbencho", "", "The benchmark tool."), ("--service", "", ELB["--service"][1]),
            ("--port", str(port), ELB["--port"][1])]


def hostsfile_rows(path: str, hosts: list[str]) -> list[tuple[str, str, str]]:
    rows = [("mkdir -p", '"$HOME/.vast-test-bench"', "Make the folder for the file."),
            ("cat > … <<'EOF'", path, "Write the lines up to EOF into this file (the hostsfile)."),]
    for h in hosts:
        rows.append(("host:port", h, "One machine's elbencho service: its address and the service port."))
    rows.append(("EOF", "", "Ends the lines to write."))
    return rows


def explain(cmd: str, ctx: dict | None = None) -> list[tuple[str, str, str]]:
    """Rows for any single command line the runbook prints."""
    c = cmd.strip()
    core = c[5:] if c.startswith("sudo ") else c
    if re.match(r"(sudo\s+)?mount\s", c):
        return mount_rows(c, ctx)
    if core.startswith("elbencho"):
        return ([("sudo", "", SHELL["sudo"])] if c != core else []) + elbencho_rows(core, ctx)
    if "./vperfcheck.sh" in c:
        return vperfcheck_rows(c)
    if "fio " in c and "--rw=" in c:
        return fio_rows(c, ctx)
    m = re.match(r"mountpoint (\S+) && (.+)$", c)
    if m:
        return [("mountpoint", m.group(1), SHELL["mountpoint"])] + explain(m.group(2), ctx)
    m = re.match(r"rmdir --ignore-fail-on-non-empty (\S+)$", c)
    if m:
        return [("rmdir --ignore-fail-on-non-empty", m.group(1), SHELL["rmdir --ignore-fail-on-non-empty"])]
    m = re.match(r"(sudo\s+)?mkdir -p (\S+)(?: && (sudo\s+)?chmod (\d+) (\S+(?: \S+)*))?$", c)
    if m:
        rows = ([("sudo", "", SHELL["sudo"])] if m.group(1) else []) + [("mkdir -p", m.group(2), SHELL["mkdir -p"])]
        if m.group(4):
            rows.append((f"chmod {m.group(4)}", m.group(5), SHELL.get(f"chmod {m.group(4)}", UNKNOWN)))
        return rows
    m = re.match(r"(sudo\s+)?umount (\S+)$", c)
    if m:
        return ([("sudo", "", SHELL["sudo"])] if m.group(1) else []) + [("umount", m.group(2), SHELL["umount"])]
    m = re.match(r"rm -rf (\S+)$", c)
    if m:
        return [("rm -rf", m.group(1), SHELL["rm -rf"])]
    m = re.match(r"export (\w+)=(.*)$", c)
    if m:
        what = {"AWS_ACCESS_KEY_ID": "The S3 access key elbencho uses.",
                "AWS_SECRET_ACCESS_KEY": "The S3 secret key elbencho uses.",
                "AWS_ENDPOINT_URL_S3": "The cluster's S3 addresses vperfcheck spreads the load over, for example "
                                       "http://10.20.0.[11-14]."}.get(m.group(1), "A variable.")
        return [("export", m.group(1), f"{SHELL['export']} {what} Put your own value between the quotes.")]
    return [(c.split()[0] if c.split() else c, "", UNKNOWN)]
