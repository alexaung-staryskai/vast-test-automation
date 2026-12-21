"""Presets → Performance Test → Elbencho S3 Write / Elbencho S3 Read (elbencho distributed mode).

The first ticked client is the master; every ticked client (the master too) runs an elbencho service. The app starts the
services over its own SSH connections and stops them after the run, on a port of its own so that other elbencho services
(vperfcheck, another user's) are never touched. The S3 keys go to a 600 file on the master that the run reads and
deletes at once: they are never on a command line, in the console or in a log.
"""
from __future__ import annotations

import re
import shlex

DEFAULTS = {"endpoint": "auto", "bucket": "${vars.bucket_name}", "threads": 256, "block_size": "64m", "object_size": "16g",
            "write_objects": "file[1-2048]", "read_objects": "file[1-1024]", "flags": "--direct", "port": 1617,
            "timeout_seconds": 14400}
GROUPS = [{"id": f"elbencho_s3_{op}", "label": f"Elbencho S3 {op.capitalize()}", "menu": "Performance Test", "results": True,
           "type": "elbencho_s3", "op": op,
           "commands": [f"elbencho --hostsfile <ticked clients> --nolive --s3endpoints <VIP pool> -{op[0]} <flags> -b <block> "
                        "-s <object size> -t <threads> <bucket>/<objects>   (S3 keys through the environment)"]}
          for op in ("write", "read")]
ENV = "$HOME/.vast-test-bench/elbencho-s3.env"
HOSTS = "$HOME/.vast-test-bench/elbencho-s3.hosts"

SIZE_RE = re.compile(r"^(\d+)([kmgt]?)$", re.I)
OBJ_RE = re.compile(r"^[A-Za-z0-9._/-]*(?:\[(\d+)-(\d+)\])?[A-Za-z0-9._/-]*$")
BUCKET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,62}$")
ENDPOINT_RE = re.compile(r"^https?://[A-Za-z0-9.\-:\[\],/]+$")
FLAGS_RE = re.compile(r"^[A-Za-z0-9 =._,:-]*$")


def size_bytes(v) -> int:
    m = SIZE_RE.match(str(v).strip())
    if not m or not int(m.group(1)):
        raise ValueError(f"'{v}' is not a size like 64m or 16g")
    return int(m.group(1)) * 1024 ** (" kmgt".index(m.group(2).lower() or " "))


MiB = 1024 ** 2
S3_MAX_PARTS = 10000      # the S3 specification's limit of parts in one multipart upload


def part_count(object_bytes: int, block_bytes: int) -> int:
    """How many parts elbencho uploads one object in (one part per block)."""
    return max(1, -(-int(object_bytes) // max(1, int(block_bytes))))


def min_part_block(object_bytes: int) -> int:
    """The smallest block size, a power of two in MiB, that uploads an object in S3_MAX_PARTS parts or fewer."""
    need = -(-int(object_bytes) // S3_MAX_PARTS)
    b = MiB
    while b < need:
        b *= 2
    return b


def block_text(block_bytes: int) -> str:
    """64 MiB -> '64m', 1 GiB -> '1g' (elbencho's size words)."""
    for unit, n in (("t", 1024 ** 4), ("g", 1024 ** 3), ("m", MiB), ("k", 1024)):
        if block_bytes >= n and block_bytes % n == 0:
            return f"{block_bytes // n}{unit}"
    return str(block_bytes)


def fit_block(block: str, object_bytes: int) -> str:
    """The block size to write an object with: the given one, or the smallest that keeps the upload within
    S3_MAX_PARTS parts (never --s3nompcheck, which only hides the check: the server would refuse the upload)."""
    have = size_bytes(block)
    if part_count(object_bytes, have) <= S3_MAX_PARTS:
        return block
    return block_text(min_part_block(object_bytes))


def object_count(expr: str) -> int:
    m = OBJ_RE.match(expr)
    if not m or not expr:
        raise ValueError(f"Objects: '{expr}' must look like file[1-2048]")
    if m.group(1) is None:
        return 1
    n = int(m.group(2)) - int(m.group(1)) + 1
    if n < 1:
        raise ValueError(f"Objects: the range in '{expr}' ends before it starts")
    return n


def plan(op: str, v: dict, hosts: list[str], quota: int | None) -> dict:
    """Validated settings -> command line, totals and warnings. Raises ValueError."""
    if not BUCKET_RE.match(v["bucket"]):
        raise ValueError(f"Bucket: '{v['bucket']}' is not a bucket name")
    if not ENDPOINT_RE.match(v["endpoint"]):
        raise ValueError("S3 endpoint: use http://10.0.0.[11-18] (run onboarding first, or type it)")
    if not FLAGS_RE.match(v["flags"]):
        raise ValueError("Extra flags: only letters, digits and - = . , : are allowed")
    if re.search(r"(?:^|\s)--?(?:s3key|s3secret|s3sessiontoken|s3credfile|s3credlist)\b", v["flags"]):
        raise ValueError("Extra flags: S3 keys are not allowed here; the keys of the onboarded S3 user are used")
    try:
        threads, port = int(v["threads"]), int(v["port"])
    except (TypeError, ValueError):
        raise ValueError("Threads must be a number")
    if not 1 <= threads <= 4096:
        raise ValueError("Threads: 1 to 4096")
    if not 1024 <= port <= 65535:
        raise ValueError("elbencho_s3.port: 1024 to 65535")
    block, size, n = size_bytes(v["block_size"]), size_bytes(v["object_size"]), object_count(v["objects"])
    total, warn = n * size, []
    if size > block and block < 5 * 1024 ** 2:
        warn.append("S3 multipart parts are at least 5 MiB: use a block size of 5m or more")
    if op == "write" and part_count(size, block) > S3_MAX_PARTS:
        warn.append(f"Each {v['object_size']} object would be uploaded in {part_count(size, block):,} parts of "
                    f"{v['block_size']}, more than the {S3_MAX_PARTS:,} parts S3 allows, so elbencho stops before "
                    f"it starts. Use a block size of {block_text(min_part_block(size))} or more, or smaller objects")
    if op == "write" and quota and total > quota:
        warn.append(f"This writes {total / 1e12:.2f} TB, more than the tenant's hard quota of {quota / 1e12:.2f} TB: "
                    "the write would fail. Use fewer or smaller objects")
    if op == "write" and len(hosts) > 1 and n % len(hosts):
        warn.append(f"{n} objects don't divide evenly over {len(hosts)} clients: clients can't share the upload of one object")
    flag = "-w" if op == "write" else "-r"
    cmd = (f'elbencho --hostsfile "{HOSTS}" --port {port} --nolive --s3endpoints {shlex.quote(v["endpoint"])} {flag} '
           f'{v["flags"].strip()} -b {v["block_size"]} -s {v["object_size"]} -t {threads} '
           f'{shlex.quote(v["bucket"] + "/" + v["objects"])}').replace("  ", " ")
    return {"command": cmd, "total": total, "objects": n, "warnings": warn, "hosts": hosts, "port": port}


def env_file(access: str, secret: str) -> str:
    return f"export AWS_ACCESS_KEY_ID={shlex.quote(access)}\nexport AWS_SECRET_ACCESS_KEY={shlex.quote(secret)}\n"


def write_file_cmd(path: str) -> str:
    return f'umask 077; mkdir -p "$HOME/.vast-test-bench" && rm -f "{path}" && cat > "{path}"'


def run_cmd(cmd: str) -> str:
    """Reads and deletes the key file first; the '.' (not source) also works in sh."""
    return f'. "{ENV}" && rm -f "{ENV}" && {cmd}'


def service_cmd(port: int) -> str:
    return (f"elbencho --quit --hosts 127.0.0.1:{port} >/dev/null 2>&1; "
            f"elbencho --service --port {port} </dev/null >/dev/null 2>&1 && echo started")


def quit_cmd(port: int) -> str:
    return f"elbencho --quit --hosts 127.0.0.1:{port} >/dev/null 2>&1 || true"


def cleanup_cmd() -> str:
    return f'rm -f "{ENV}" "{HOSTS}"'
