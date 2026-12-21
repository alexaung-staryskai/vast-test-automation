"""2.1.15: --lat --latpercent --latpercent9s 1 on every elbencho read and write, latency parsed and kept per round
and per goal."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from app import elbencho as elbm  # noqa: E402
from app import plans as plansm  # noqa: E402
from app import perf_report  # noqa: E402
from app import workbench as wbm  # noqa: E402
from test_tuning import _bench, _facts  # noqa: E402

DS = {"files": 16, "size_g": 10, "bytes": 160 * 1024 ** 3}
OUT = """OPERATION   RESULT TYPE         FIRST DONE   LAST DONE
=========== ================    ==========   =========
READ        Elapsed time     :     20.432s     20.556s
            IOPS             :       1998        1992
            Throughput MiB/s :       1998        1992
            Total MiB        :      40832       40960
            IO latency       : [ min=440us avg=1.48ms max=27.1ms ]
            IO lat % us      : [ 1%<=576 50%<=1216 75%<=1920 99%<=3808 99.9%<=≥4928 ]
---
"""


def test_latency_lines_are_parsed_in_microseconds():
    op = elbm.parse(OUT)[0]
    lat = elbm.latency(op["metrics"])
    assert lat == {"min": 440.0, "avg": 1480.0, "max": 27100.0, "p1": 576.0, "p50": 1216.0, "p75": 1920.0,
                   "p99": 3808.0, "p99.9": 4928.0}
    assert perf_report.parse_latency(op["metrics"]) == lat        # the reports use the same parser
    # Throughput and IOPS are still read as before
    assert op["metrics"]["Throughput MiB/s"]["last_done"] == 1992


def test_summary_rows_carry_the_latency():
    rows = elbm.aggregate([{"client": "c1", "commands": [{"command": "elbencho -r", "elbencho": elbm.parse(OUT)}]}])
    assert rows[0]["latency"]["p99"] == 3808.0 and rows[0]["totals_last_done"]["IOPS"] == 1992


def test_worst_latency_across_clients():
    w = elbm.worst_latency([{"min": 10, "avg": 100, "p99": 300}, {"min": 20, "avg": 200, "p99": 500}, None])
    assert w == {"min": 10, "avg": 150.0, "p99": 500}


def test_reads_and_writes_carry_the_latency_options():
    wb = _bench(facts={"c1": {**_facts(), "flags": ["timelimit", "blockvarpct", "latpercent9s"]}})
    wb.settings["port"] = 1619
    for area in ("read_tp", "write_tp", "read_iops", "write_iops", "dataset"):
        _, d = wb._cmd("nfs3", area, wb._start_cfg("nfs3", area), DS, 60, None)
        assert "--lat --latpercent --latpercent9s 1" in d, d


def test_old_elbencho_without_latpercent9s_is_said_once():
    wb = _bench(facts={"c1": {**_facts(), "flags": ["timelimit"]}})
    wb.settings["port"] = 1619
    for _ in range(3):
        _, r = wb._cmd("nfs3", "read_tp", wb._start_cfg("nfs3", "read_tp"), DS, 60, None)
    assert "--lat" not in r
    assert sum("does not list --latpercent9s" in e["msg"] for e in wb.events) == 1


def test_goal_latency_is_the_middle_of_the_steady_rounds():
    cfg = {"threads": 64}
    rounds = [{"proto": "nfs3", "area": "read_tp", "cfg": cfg, "status": "done", "value": 1, "lat": {"avg": a, "p99": p}}
              for a, p in ((100, 300), (300, 900), (200, 600))]
    rounds.append({"proto": "nfs3", "area": "read_tp", "cfg": {"threads": 8}, "status": "done", "lat": {"avg": 1, "p99": 2}})
    assert plansm.steady_lat(rounds, "nfs3", "read_tp", cfg) == {"avg": 200, "p99": 600}
    assert plansm.steady_lat(rounds, "nfs3", "read_tp", None) is None


def test_lat_text():
    assert wbm.lat_text(850) == "850 µs" and wbm.lat_text(1480) == "1.48 ms" and wbm.lat_text(None) == "-"


def test_mount_spread():
    assert wbm.mount_spread("vers=3,nconnect=16,spread_reads,spread_writes") == {"reads": True, "writes": True}
    assert wbm.mount_spread("vers=3,spread_writes") == {"reads": False, "writes": True}
    assert wbm.mount_spread("") == {"reads": False, "writes": False}
