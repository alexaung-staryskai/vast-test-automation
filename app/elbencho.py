"""Parse elbencho's result table and aggregate it across clients.

elbencho prints a table like:

    OPERATION   RESULT TYPE         FIRST DONE   LAST DONE
    =========== ================    ==========   =========
    WRITE       Elapsed time     :    20.432s     20.556s
                IOPS             :       1998        1992
                Throughput MiB/s :       1998        1992
                Total MiB        :      40832       40960
"""
from __future__ import annotations

import re
from typing import Any

LINE_RE = re.compile(r"^(?P<op>[A-Z][A-Z0-9_]*)?\s+(?P<metric>[A-Za-z%][^:]*?)\s*:\s*(?P<rest>\S.*)$")
DUR_RE = re.compile(r"^(?:(?P<h>\d+(?:\.\d+)?)h)?(?:(?P<m>\d+(?:\.\d+)?)m(?!s))?(?:(?P<s>\d+(?:\.\d+)?)s)?(?:(?P<ms>\d+(?:\.\d+)?)ms)?$")

SUMMABLE = ("Throughput MiB/s", "IOPS", "Files/s", "Dirs/s", "Total MiB", "Files total", "Dirs total")

# elbencho --lat --latpercent --latpercent9s 1 adds two lines to each operation:
#     IO latency       : [ min=440us avg=1.48ms max=27.1ms ]
#     IO lat % us      : [ 1%<=576 50%<=1216 75%<=1920 99%<=3808 99.9%<=4928 ]
# (percentiles in microseconds; a "≥" before a value means it fell into elbencho's open-ended top slot)
LAT_FLAGS = "--lat --latpercent --latpercent9s 1"
LAT_UNIT = {"ns": 0.001, "us": 1.0, "µs": 1.0, "ms": 1000.0, "s": 1e6}
_LAT_MMA = re.compile(r"\b(min|avg|max)=([\d.]+)\s*(ns|us|µs|ms|s)\b")
_LAT_PCT = re.compile(r"([\d.]+)%<=\s*≥?\s*([\d.]+)")


def latency(metrics: dict) -> dict | None:
    """Microseconds from an operation's metrics: {min, avg, max, p1, p50, p75, p99, p99.9} (whatever is there)."""
    out: dict[str, float] = {}
    key = next((k for k in metrics if k.startswith("IO") and k.endswith("latency")), None)
    raw = str((metrics.get(key) or {}).get("raw") or "") if key else ""
    for k, v, u in _LAT_MMA.findall(raw):
        out[k] = round(float(v) * LAT_UNIT[u], 1)
    key = next((k for k in metrics if k.startswith("IO") and "lat %" in k), None)
    raw = str((metrics.get(key) or {}).get("raw") or "") if key else ""
    for pct, v in _LAT_PCT.findall(raw):
        out[f"p{pct}"] = float(v)
    return out or None


def worst_latency(lats: list[dict | None]) -> dict | None:
    """Across clients: the lowest min, the average of the averages, and the highest of everything else (the slowest
    client decides p99). With a hosts file elbencho prints one table for all services, so this is one entry."""
    lats = [x for x in lats if x]
    if not lats:
        return None
    out: dict[str, float] = {}
    for k in {k for x in lats for k in x}:
        vals = [x[k] for x in lats if k in x]
        out[k] = min(vals) if k == "min" else round(sum(vals) / len(vals), 1) if k == "avg" else max(vals)
    return out


def to_number(token: str) -> float | None:
    t = token.replace(",", "")
    try:
        return float(t)
    except ValueError:
        pass
    m = DUR_RE.match(t)
    if m and any(m.groupdict().values()):
        g = {k: float(v) if v else 0.0 for k, v in m.groupdict().items()}
        return g["h"] * 3600 + g["m"] * 60 + g["s"] + g["ms"] / 1000
    return None


def parse(output: str) -> list[dict]:
    """Return [{operation, metrics: {name: {first_done, last_done, raw}}}] for each table block."""
    ops: list[dict] = []
    current: dict | None = None
    in_table = False
    for raw_line in output.splitlines():
        line = raw_line.rstrip()
        if line.startswith("OPERATION") and "RESULT" in line:
            in_table = True
            current = None
            continue
        if not in_table or not line or line.startswith("==="):
            continue
        if line.startswith("---"):
            current = None
            continue
        m = LINE_RE.match(line)
        if not m:
            continue
        if m.group("op"):
            current = {"operation": m.group("op"), "metrics": {}}
            ops.append(current)
        if current is None:
            continue
        rest = m.group("rest").strip()
        tokens = rest.split()
        entry: dict[str, Any] = {"raw": rest}
        if 1 <= len(tokens) <= 2 and all(to_number(t) is not None for t in tokens):
            entry["first_done"] = to_number(tokens[0])
            entry["last_done"] = to_number(tokens[-1]) if len(tokens) == 2 else None
        current["metrics"][m.group("metric").strip()] = entry
    return ops


def aggregate(clients: list[dict]) -> list[dict]:
    """Sum throughput/IOPS per (command, operation) across clients."""
    rows: dict[tuple[int, str], dict] = {}
    for c in clients:
        for idx, cmd in enumerate(c.get("commands", [])):
            for op in cmd.get("elbencho") or []:
                key = (idx, op["operation"])
                row = rows.setdefault(
                    key,
                    {
                        "command_index": idx + 1,
                        "command": cmd["command"],
                        "operation": op["operation"],
                        "clients": [],
                        "totals_first_done": {},
                        "totals_last_done": {},
                        "max_elapsed_s": None,
                        "latency": None,
                    },
                )
                row["clients"].append(c["client"])
                for name in SUMMABLE:
                    mt = op["metrics"].get(name)
                    if not mt:
                        continue
                    for col, dest in (("first_done", "totals_first_done"), ("last_done", "totals_last_done")):
                        if mt.get(col) is not None:
                            row[dest][name] = round(row[dest].get(name, 0) + mt[col], 2)
                lat = latency(op["metrics"])
                if lat:
                    row["latency"] = worst_latency([row["latency"], lat])
                el = op["metrics"].get("Elapsed time", {}).get("last_done")
                if el is not None:
                    row["max_elapsed_s"] = max(row["max_elapsed_s"] or 0, el)
    return sorted(rows.values(), key=lambda r: r["command_index"])
