"""fio as a test tool in a v2 test plan: commands for each goal, and the JSON parser.

fio runs on every client at once (one run group, one command per client) in a per-client folder on the protocol's
mount, with VAST's recommended settings (docs.vastdata.com "How to benchmark VAST Data with fio"):
direct=1, ioengine=libaio, iodepth=16, numjobs = CPU cores, time_based with a ramp, 1 MiB blocks for throughput
and 4 KiB random for IOPS, and enough data that reads come from the drives.
"""
from __future__ import annotations

import json
import shlex
from typing import Any

AREA_RW = {"read_tp": ("read", "1m"), "write_tp": ("write", "1m"),
           "read_iops": ("randread", "4k"), "write_iops": ("randwrite", "4k")}
RAMP_S = 10


def command(area: str, directory: str, minutes: float, numjobs: int | str = "$(nproc)", iodepth: int = 16,
            size: str = "16g", block: str | None = None) -> str:
    """One client's fio command for one goal (the shell expands $(nproc) on the client)."""
    if area not in AREA_RW:
        raise ValueError(f"fio: unknown test area '{area}'")
    rw, bs = AREA_RW[area]
    runtime = max(30, int(float(minutes) * 60))
    d = shlex.quote(directory)
    nj = numjobs if str(numjobs).startswith("$(") else int(numjobs)
    parts = ["fio", "--name=vtb", f"--directory={d}", f"--rw={rw}", f"--bs={block or bs}", "--direct=1",
             "--ioengine=libaio", f"--iodepth={int(iodepth)}", f"--numjobs={nj}", f"--size={size}",
             f"--runtime={runtime}", f"--ramp_time={RAMP_S}", "--time_based", "--group_reporting",
             "--output-format=json"]
    return f"mkdir -p {d} && " + " ".join(parts)


def cleanup_command(directory: str) -> str:
    return f"rm -rf {shlex.quote(directory)}"


def parse(output: str) -> dict | None:
    """fio --output-format=json -> {read_gbs, write_gbs, read_iops, write_iops, read_lat_ms, write_lat_ms}."""
    start = output.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(output[start:])
    except ValueError:
        return None
    jobs = data.get("jobs") or []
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
