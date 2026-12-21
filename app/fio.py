"""fio as a test tool in a v2 test plan: commands for each goal, and the JSON parser.

How a fio goal runs (docs.vastdata.com "How to benchmark VAST Data with fio", and common benchmark practice):
  * the plan's own mount (mount point, read-ahead, nconnect, multipath) on every client, one folder per client;
  * read goals first lay the data down with a size-based write that fills every file in full (never time-based, so
    no read can hit an unwritten area). The dataset is at least twice the clients' memory;
  * the timed run starts on every client together (all clients wait for the same clock second), with a 10 s ramp,
    direct=1, libaio, iodepth 16, numjobs = CPU cores, 1 MiB blocks for throughput and 4 KiB random for IOPS;
  * fresh random data in every buffer (refill_buffers, randrepeat=0, no compressible or duplicate data), so the
    cluster's data reduction can't make the figures look better than the storage really is;
  * only the timed run counts; the lay-down result is never used.
"""
from __future__ import annotations

import json
import shlex
from typing import Any

AREA_RW = {"read_tp": ("read", "1m"), "write_tp": ("write", "1m"),
           "read_iops": ("randread", "4k"), "write_iops": ("randwrite", "4k")}
RAMP_S = 10
NAME = "vtb"                    # the job name: lay-down and timed run must use the same files (vtb.<job>.0)
IODEPTH = 16
DEFAULT_CLIENT_GIB = 128        # dataset per client when the clients' memory is unknown
MIN_CLIENT_GIB = 16
BARRIER_MAX_S = 120             # a start time further away than this (clock skew) is ignored: start at once
# data reduction can't inflate the results: new random data in every write buffer, no repeated random sequence
FRESH_DATA = ("--refill_buffers", "--randrepeat=0", "--buffer_compress_percentage=0", "--dedupe_percentage=0")
# plan settings a fio plan does not use (the screens hide them for fio)
IGNORED_SETTINGS = ("round_seconds", "s3.bucket", "elbencho", "nfs3.spread_ab")
MiB = 1024 ** 2


def _nj(numjobs: int | str) -> str:
    return str(numjobs) if str(numjobs).startswith("$(") else str(int(numjobs))


def _size(size_mib: int, numjobs: int | str) -> str:
    """--size is per job: the client's share split over its jobs, in whole MiB (aligned for 1 MiB and 4 KiB blocks)."""
    size_mib = max(1, int(size_mib))
    if str(numjobs).startswith("$("):
        return f"$(( {size_mib} / {numjobs} ))m"
    return f"{max(1, size_mib // max(1, int(numjobs)))}m"


def _common(directory: str, numjobs: int | str, size_mib: int, iodepth: int) -> list[str]:
    return [f"--name={NAME}", f"--directory={shlex.quote(directory)}", "--direct=1", "--ioengine=libaio",
            f"--iodepth={int(iodepth)}", f"--numjobs={_nj(numjobs)}", f"--size={_size(size_mib, numjobs)}",
            *FRESH_DATA, "--group_reporting", "--output-format=json"]


def barrier(start_at: int | None) -> str:
    """Shell that waits until the shared start second (every client gets the same epoch second)."""
    if not start_at:
        return ""
    t = int(start_at)
    return (f'w=$(( {t} - $(date +%s) )); if [ "$w" -gt 0 ] && [ "$w" -le {BARRIER_MAX_S} ]; then '
            f'sleep "$w" || exit 130; fi; ')


def lay_down_command(directory: str, size_mib: int, numjobs: int | str = "$(nproc)", iodepth: int = IODEPTH) -> str:
    """Write every file of the dataset once, in full (size-based, not time-based). Never counted as a result."""
    d = shlex.quote(directory)
    parts = ["fio", *_common(directory, numjobs, size_mib, iodepth), "--rw=write", "--bs=1m"]
    return f"mkdir -p {d} && " + " ".join(parts)


def command(area: str, directory: str, minutes: float, numjobs: int | str = "$(nproc)", iodepth: int = IODEPTH,
            size_mib: int = DEFAULT_CLIENT_GIB * 1024, block: str | None = None, start_at: int | None = None) -> str:
    """One client's timed fio command for one goal (the shell expands $(nproc) on the client).
    size_mib: this client's dataset in MiB (the same value as the lay-down, so the same files are read).
    start_at: the shared start second (epoch) every client waits for."""
    if area not in AREA_RW:
        raise ValueError(f"fio: unknown test area '{area}'")
    rw, bs = AREA_RW[area]
    runtime = max(30, int(float(minutes) * 60))
    d = shlex.quote(directory)
    parts = ["fio", *_common(directory, numjobs, size_mib, iodepth), f"--rw={rw}", f"--bs={block or bs}",
             f"--runtime={runtime}", f"--ramp_time={RAMP_S}", "--time_based"]
    return f"mkdir -p {d} && " + barrier(start_at) + " ".join(parts)


def cleanup_command(directory: str) -> str:
    return f"rm -rf -- {shlex.quote(directory)}"


def stop_command() -> str:
    """Stop the plan's fio on a client (the bracket keeps pkill from matching this shell itself)."""
    return f"pkill -INT -f '[f]io --name={NAME}' 2>/dev/null; true"


def dataset_mib(mem_bytes: list[int | None], quota_free: int | None = None) -> dict:
    """Each client's share of the dataset, in MiB: at least twice the largest client's memory, so the data can't
    sit in any client's cache. mem_bytes: one entry per client (None = unknown). {mib, basis, note}:
    basis is ram (from the memory), default (memory unknown) or quota (cut to fit the view's quota)."""
    n = max(1, len(mem_bytes))
    known = [int(m) for m in mem_bytes if m]
    if known and len(known) == len(mem_bytes):
        mib = max(MIN_CLIENT_GIB * 1024, -(-2 * max(known) // MiB))
        basis, note = "ram", f"{mib // 1024} GiB per client: twice the client memory"
    else:
        mib = DEFAULT_CLIENT_GIB * 1024
        if known:
            mib = max(mib, -(-2 * max(known) // MiB))
        basis = "default"
        note = (f"{mib // 1024} GiB per client: a safe default, because the memory of the clients is not known. "
                "Run the environment check to size the data at twice the client memory")
    if quota_free:
        cap = int(quota_free * 0.8) // MiB // n
        if cap < mib:
            mib = max(1024, cap)
            basis = "quota"
            note = (f"{mib // 1024} GiB per client: cut to fit the free space in the view's quota. This is less than "
                    "twice the client memory, so reads may be partly served from caches")
    return {"mib": int(mib), "basis": basis, "note": note}


def parse(output: str) -> dict | None:
    """fio --output-format=json -> {read_gbs, write_gbs, read_iops, write_iops, read_lat_ms, write_lat_ms}."""
    start = output.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(output[start:])
    except ValueError:
        return None
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not jobs:
        return None
    out: dict[str, Any] = {"read_gbs": 0.0, "write_gbs": 0.0, "read_iops": 0.0, "write_iops": 0.0}
    lat: dict[str, list[float]] = {"read": [], "write": []}
    for j in jobs:
        for d in ("read", "write"):
            x = j.get(d) or {}
            out[f"{d}_gbs"] += float(x.get("bw_bytes") or (x.get("bw") or 0) * 1024) / 1e9
            out[f"{d}_iops"] += float(x.get("iops") or 0)
            ln = ((x.get("clat_ns") or x.get("lat_ns") or {}).get("mean"))
            if ln:
                lat[d].append(float(ln) / 1e6)
    for d in ("read", "write"):
        out[f"{d}_lat_ms"] = round(sum(lat[d]) / len(lat[d]), 3) if lat[d] else None
    for k in ("read_gbs", "write_gbs"):
        out[k] = round(out[k], 3)
    for k in ("read_iops", "write_iops"):
        out[k] = round(out[k])
    return out


def value(area: str, res: dict | None) -> float | None:
    """The figure a goal is judged by (GB/s or IOPS)."""
    if not res:
        return None
    d = "read" if area.startswith("read") else "write"
    return res[f"{d}_gbs"] if area.endswith("_tp") else res[f"{d}_iops"]


def timed_result(client: dict, index: int = 0) -> dict | None:
    """One client's result of the timed fio: the command at `index` of its run (never another command's)."""
    cmds = client.get("commands") or []
    if index >= len(cmds):
        return None
    c = cmds[index]
    if c.get("exit_code") not in (0, None) or c.get("error"):
        return None
    return c.get("fio")


def aggregate(clients: list[dict]) -> dict:
    """Sum every client's last fio result: the cluster-wide figure."""
    tot = {"read_gbs": 0.0, "write_gbs": 0.0, "read_iops": 0.0, "write_iops": 0.0, "clients": 0}
    for c in clients:
        res = next((x.get("fio") for x in reversed(c.get("commands") or []) if x.get("fio")), None)
        if not res:
            continue
        tot["clients"] += 1
        for k in ("read_gbs", "write_gbs", "read_iops", "write_iops"):
            tot[k] += res.get(k) or 0
    for k in ("read_gbs", "write_gbs"):
        tot[k] = round(tot[k], 3)
    return tot


def goal_figure(area: str, clients: list[dict], expected: int, index: int = 0) -> dict:
    """The goal's figure from one timed run: the sum over the clients. Every client must have a result, else there
    is no figure (a partial sum would understate the cluster and still look like a real result).
    {value, lat_ms, error}."""
    total, lats, missing = 0.0, [], []
    for c in clients:
        res = timed_result(c, index)
        v = value(area, res)
        if v is None:
            missing.append(c.get("client") or "?")
            continue
        total += v
        lat = res.get(("read" if area.startswith("read") else "write") + "_lat_ms")
        if lat is not None:
            lats.append(lat)
    if missing or not clients or len(clients) < expected:
        errs = [x.get("error") or (x.get("output") or "")[-200:] for c in clients
                for x in c.get("commands") or [] if x.get("error") or x.get("exit_code") not in (0, None)]
        err = (errs[0] if errs else "").strip()
        who = ", ".join(missing) or "some clients"
        return {"value": None, "lat_ms": None, "error": f"no fio result from {who}" + (f": {err}" if err else "")}
    return {"value": round(total, 0 if area.endswith("iops") else 3),
            "lat_ms": round(sum(lats) / len(lats), 3) if lats else None, "error": ""}
