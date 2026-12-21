"""2.1.17: tuner fixes from a live run - the spread verdict, outlier rounds, per-port traffic, the wait for the
cluster to settle before reads, the dataset's number of files."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))

from app import plans as plansm  # noqa: E402
from app import workbench as wbm  # noqa: E402
from test_tuning import _bench, _facts, _fake_rounds, GB  # noqa: E402


def _ab(perf):
    wb = _bench(facts={"c1": _facts(mem=512 * GB, vast=True)})

    async def remount(p, sessions, opts):
        wb._opts[p] = opts
    wb._remount = remount
    wb._opts["nfs3"] = "vers=3,nconnect=8,spread_reads,spread_writes"
    _fake_rounds(wb, perf)
    ds = {"files": 16, "size_g": 1, "bytes": 2 * 10**12}
    for a in ("write_tp", "read_tp"):
        asyncio.run(wb._tune_area("nfs3", a, [SimpleNamespace()], ds, wb._deadline(5 * 60), None))
    asyncio.run(wb._spread_ab("nfs3", [SimpleNamespace()], ds, ["write_tp", "read_tp"]))
    return wb


def test_spread_verdict_says_the_current_setting_is_faster():
    # the live run: with them +6.6 % (write) and +7.1 % (read); the log said "no clear gain"
    wb = _ab(lambda area, c: (45.7 if area == "write_tp" else 37.3) if "spread_reads" in wb_opts[0]._options("nfs3")
             else (42.9 if area == "write_tp" else 34.8))
    assert wb.spread_ab["winner"] == "with" and wb.spread_ab["changed"] is False and wb.spread_ab["clear"] is True
    msgs = " ".join(e["msg"] for e in wb.events)
    assert "with spread_reads,spread_writes is faster" in msgs and "no clear" not in msgs


wb_opts: list = []
_orig_bench = _bench


def _bench_track(*a, **k):
    wb = _orig_bench(*a, **k)
    wb_opts[:] = [wb]
    return wb


_bench = _bench_track  # noqa: F811


def test_spread_verdict_without_a_difference():
    wb = _ab(lambda area, c: 30.0)
    assert wb.spread_ab["clear"] is False
    assert any("no clear difference" in e["msg"] for e in wb.events)


def test_an_outlier_round_is_left_out_and_named():
    cfg = {"threads": 64}
    vals = {2: 45.137, 8: 29.893, 9: 47.128, 10: 46.282}       # the live run's write rounds at the kept settings
    rounds = [{"n": n, "proto": "nfs3", "area": "write_tp", "cfg": cfg, "status": "done", "value": v} for n, v in vals.items()]
    st = plansm.steady(rounds, "nfs3", "write_tp", cfg)
    assert [o["n"] for o in st["outliers"]] == [8] and st["n"] == 3 and st["value"] == 46.282
    assert st["consistent"] is True and st["spread_pct"] < 10


def test_three_rounds_that_disagree_are_not_consistent():
    cfg = {"threads": 64}
    rounds = [{"n": n, "proto": "nfs3", "area": "write_tp", "cfg": cfg, "status": "done", "value": v}
              for n, v in ((1, 45.0), (2, 30.0), (3, 47.0))]
    st = plansm.steady(rounds, "nfs3", "write_tp", cfg)
    assert st["outliers"] == [] and st["consistent"] is False and st["repeat"] is True


def test_rounds_that_disagree_get_extra_rounds_and_the_outlier_goes():
    seq = iter([45.0, 46.0, 30.0, 46.5, 45.5, 46.2, 46.0, 46.0, 46.0, 46.0, 46.0, 46.0, 46.0, 46.0])
    wb = _bench(facts={"c1": _facts(mem=512 * GB)})
    wb.settings["elbencho"] = {"mode": "manual", **wbm.ELB_MANUAL}
    _fake_rounds(wb, lambda area, c: next(seq))
    ds = {"files": 16, "size_g": 1, "bytes": 2 * 10**12}
    asyncio.run(wb._tune_area("nfs3", "write_tp", [SimpleNamespace()], ds, wb._deadline(1), None))
    r = wb.results["nfs3"]["write_tp"]
    assert any("extra check" in e["msg"] for e in wb.events)
    assert r["steady"]["outliers"] and r["consistent"] is True
    assert any(x.get("outlier") for x in wb.rounds)
    assert any("left out of the steady figure as an outlier" in e["msg"] for e in wb.events)


def test_port_counters_and_rates():
    a = wbm.parse_ports("@@PT|ens3f0np0|ib|1000|2000\n@@PT|ens3f1np1|ib|10|20\n@@PT|eno1|net|5|6\n")
    assert a == {"ens3f0np0": (4000, 8000), "ens3f1np1": (40, 80), "eno1": (5, 6)}
    b = {"ens3f0np0": (4000, 8000 + 22_000_000_000 * 10), "ens3f1np1": (40, 80 + 100_000_000 * 10)}
    r = wbm.port_rates(a, b, 10, True)
    assert r == {"ens3f0np0": 22.0, "ens3f1np1": 0.1}
    assert wbm.idle_ports(r, ["ens3f0np0", "ens3f1np1"]) == ["ens3f1np1"]
    assert wbm.idle_ports({"a": 11.0, "b": 10.5}, ["a", "b"]) == []
    assert wbm.idle_ports({"a": 0.2, "b": 0.0}, ["a", "b"]) == []          # no real traffic: nothing to say
    assert "port_rcv_data" in wbm.ports_script(["ens3f0np0"]) and "rx_bytes" in wbm.ports_script(["eno1"])


def test_an_idle_data_port_is_a_warning_and_the_limit_is_measured():
    nics = [{"dev": "eno1", "state": "up", "addrs": ["192.0.2.11/24"], "speed": 1000},
            {"dev": "ens3f0np0", "state": "up", "addrs": ["10.20.1.1/16"], "speed": 200000},
            {"dev": "ens3f1np1", "state": "up", "addrs": ["10.20.2.1/16"], "speed": 200000}]
    wb = _bench(facts={"c1": {**_facts(), "nics": nics, "route": {"dev": "ens3f0np0", "speed": 200000}}})
    rd = {"n": 4, "gbs": 22.6, "iops": 0, "ports": {"c1": {"ens3f0np0": 22.6, "ens3f1np1": 0.0}}}
    wb._port_notes("nfs3", rd)
    wb._port_notes("nfs3", rd)
    assert sum("carried almost nothing" in e["msg"] for e in wb.events) == 1
    lim = wb._diagnose("nfs3", "write_tp", rd, 1)
    assert "ens3f0np0" in lim and "measured" in lim and "ens3f1np1 carried almost nothing" in lim


def test_cluster_limit_is_an_estimate_not_a_measurement():
    wb = _bench(facts={"c1": _facts(speed=400000), "c2": _facts(speed=400000)})
    wb.d.expected = lambda: {"read_gbps": 35}
    lim = wb._diagnose("nfs3", "read_tp", {"gbs": 37.0, "iops": 0, "cpu": {}}, 2)
    assert lim.startswith("probably the cluster") and "not measured" in lim


def _settle_bench(samples):
    wb = _bench(facts={"c1": _facts()})
    clock = [1000.0]
    wbm.time.time, real = (lambda: clock[0]), wbm.time.time

    async def sleep(s):
        clock[0] += s
    wbm.asyncio.sleep, real_sleep = sleep, wbm.asyncio.sleep

    async def cs(a, b):
        return samples(clock[0])
    wb.d.cluster_samples = cs
    return wb, clock, (real, real_sleep)


def _restore(r):
    wbm.time.time, wbm.asyncio.sleep = r


def test_settle_waits_for_data_written_then_for_idle():
    wb, clock, r = _settle_bench(lambda now: [{"ts": now, "rd_bw": 1e8, "wr_bw": 0, "rd_iops": 100, "wr_iops": 0}])
    try:
        wb._written = {"nfs3": 10e12}                 # 10 TB written: at least 300 s
        t0 = clock[0]
        asyncio.run(wb._settle("nfs3"))
        assert 300 <= clock[0] - t0 <= 330
        assert any("Cluster settled" in e["msg"] for e in wb.events) and wb._written["nfs3"] == 0
    finally:
        _restore(r)


def test_settle_stops_at_the_longest_wait_when_the_cluster_stays_busy():
    wb, clock, r = _settle_bench(lambda now: [{"ts": now, "rd_bw": 5e9, "wr_bw": 0, "rd_iops": 9000, "wr_iops": 0}])
    try:
        wb.settings["cooldown"]["settle_max"] = 120
        t0 = clock[0]
        asyncio.run(wb._settle("nfs3"))
        assert 120 <= clock[0] - t0 <= 130
        assert any("Waited the longest" in e["msg"] for e in wb.events)
    finally:
        _restore(r)


def test_settle_falls_back_to_the_cool_down_without_vms_figures():
    def fail(now):
        raise ConnectionError("down")
    wb, clock, r = _settle_bench(fail)
    try:
        t0 = clock[0]
        asyncio.run(wb._settle("nfs3"))
        assert any("could not be read" in e["msg"] for e in wb.events)
        assert clock[0] - t0 >= wb.settings["cooldown"]["rw"]
    finally:
        _restore(r)


def test_dataset_files_option():
    assert wbm.dataset_layout(4 * 10**12, 2) == (16, 233)
    assert wbm.dataset_layout(4 * 10**12, 2, 64) == (64, 59)
    errs = []
    assert wbm.elb_clean({"mode": "auto", "auto_files": "128"}, errs)["auto_files"] == 128 and not errs
    wbm.elb_clean({"mode": "auto", "auto_files": "9999"}, errs)
    assert errs
