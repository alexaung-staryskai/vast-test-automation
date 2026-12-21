"""Unit tests for the tuner's honesty rules: steady figure, area order, nconnect, QoS limit, Why wording, dataset size,
memory cap and the advisor (council findings 2026-12-17). Run: .venv/bin/python -m pytest tests/test_tuning.py"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from app import advisor
from app import workbench as wbm
from app.plans import steady

GB = 10**9


# ---------------------------------------------------------------- steady()

def _rd(n, value, cfg, area="read_tp", proto="nfs3", status="done"):
    return {"n": n, "proto": proto, "area": area, "value": value, "cfg": dict(cfg), "status": status}


A = {"threads": 16, "iodepth": 4, "block": "1m", "rand": False, "direct": True}
B = {**A, "block": "4m"}


def test_steady_uses_only_kept_cfg_never_a_dropped_round():
    # the storage reviewer's case: 10.0 / 10.2 (dropped cfg) / 9.8 / 9.9 -> 9.9 over 3 rounds, not 10.2 over 1
    rounds = [_rd(1, 10.0, A), _rd(2, 10.2, B), _rd(3, 9.8, A), _rd(4, 9.9, A)]
    st = steady(rounds, "nfs3", "read_tp", A)
    assert st["value"] == 9.9 and st["n"] == 3 and st["repeat"] is True
    assert st["spread_pct"] == pytest.approx(2.0)


def test_steady_fewer_than_three_rounds_is_not_confirmed():
    st = steady([_rd(1, 10.0, A)], "nfs3", "read_tp", A)
    assert st["n"] == 1 and st["value"] == 10.0
    assert st["spread_pct"] is None and st["repeat"] is False     # never 0.0 for one round
    st = steady([_rd(1, 10.0, A), _rd(2, 9.0, A)], "nfs3", "read_tp", A)
    assert st["n"] == 2 and st["spread_pct"] is None and st["repeat"] is False


def test_steady_ignores_failed_rounds_other_areas_and_missing_cfg():
    rounds = [_rd(1, 10.0, A), _rd(2, 50.0, A, status="failed"), _rd(3, 99.0, A, area="write_tp"),
              _rd(4, 99.0, A, proto="nfs4"), _rd(5, 11.0, A), _rd(6, 12.0, A)]
    st = steady(rounds, "nfs3", "read_tp", A)
    assert st["n"] == 3 and st["value"] == 11.0
    assert steady(rounds, "nfs3", "read_tp", None) == {"value": None, "n": 0, "spread_pct": None, "repeat": False, "outliers": [], "consistent": False}


def test_steady_iops_is_whole():
    cfg = {"threads": 32, "iodepth": 8, "block": "4k", "rand": True, "direct": True}
    rounds = [_rd(i, v, cfg, area="read_iops") for i, v in enumerate((1000.4, 1001.6, 999.9), 1)]
    assert steady(rounds, "nfs3", "read_iops", cfg)["value"] == 1000


# ---------------------------------------------------------------- area order

def test_area_order_follows_vast_fio_guide():
    assert wbm.AREA_ORDER == ("write_tp", "read_tp", "read_iops", "write_iops")
    # write IOPS (random 4 KiB writes) must come after both reads of the shared files
    assert wbm.AREA_ORDER.index("write_iops") > wbm.AREA_ORDER.index("read_tp")
    assert wbm.AREA_ORDER.index("write_iops") > wbm.AREA_ORDER.index("read_iops")


# ---------------------------------------------------------------- nconnect rule

@pytest.mark.parametrize("gbit,vast,rdma,want", [
    (None, False, False, 8), (25, False, False, 4), (40, True, False, 4), (100, False, False, 8),
    (200, False, False, 16), (400, False, False, 16), (400, True, False, 32), (800, True, False, 64),
    (1600, True, False, 64), (100, True, True, 8), (800, True, True, 16)])
def test_nconnect_for(gbit, vast, rdma, want):
    n, why = advisor.nconnect_for(gbit, vast, rdma)
    assert n == want and why
    assert n <= (64 if vast else 16)


def test_nconnect_above_the_clients_maximum_is_never_enough():
    level, want, why = advisor.nconnect_verdict(32, 100, vastnfs=False)
    assert level == "change" and want == 16 and "maximum" in why
    assert advisor.nconnect_verdict(16, 100, vastnfs=False)[0] == "ok"
    assert advisor.nconnect_verdict(32, 100, vastnfs=True)[0] == "ok"
    assert advisor.nconnect_verdict(128, 100, vastnfs=True)[:2] == ("change", 64)
    assert advisor.nconnect_verdict(4, 100, vastnfs=False)[:2] == ("change", 8)
    # driver not known yet (no check): a warning, not a false "enough"
    assert advisor.nconnect_verdict(32, None, False, driver_known=False)[0] == "warn"


def _facts(speed=100000, vast=False, mem=128 * GB, nproc=32, mtu=9000):
    return {"nproc": nproc, "mem": mem, "vastnfs": "4.5" if vast else "", "route": {"speed": speed, "mtu": mtu}}


def _item(items, id_):
    return next((x for x in items if x["id"] == id_), None)


def test_advisor_and_workbench_share_the_nconnect_rule():
    ctx = {"tool": "elbencho", "goals": [{"protocol": "nfs3", "area": "read_tp", "minutes": 15}],
           "facts": {"c1": _facts(speed=400000, vast=True)}, "mount_opts": {"nfs3": "vers=3,nconnect=16"},
           "client_names": ["c1"]}
    it = _item(advisor.advise(ctx), "nfs3-nconnect")
    assert it["level"] == "change" and it["apply"]["value"] == 32
    ctx["facts"] = {"c1": _facts(speed=100000, vast=False)}
    ctx["mount_opts"] = {"nfs3": "vers=3,nconnect=32"}
    it = _item(advisor.advise(ctx), "nfs3-nconnect")
    assert it["level"] == "change" and it["apply"]["value"] == 16 and "is enough" not in it["title"]

    wb = _bench(facts={"c1": _facts(speed=400000, vast=True)})
    wb.cluster["mount_opts"] = {"nfs3": "vers=3,nconnect=8"}
    wb._suggest()
    assert wb.cluster["suggest"]["nfs3"]["nconnect"]["value"] == 32


def test_remount_proposal_follows_the_rule():
    async def run(facts, opts):
        wb = _bench(facts=facts)
        wb._opts["nfs3"] = opts
        wb._decision = asyncio.Event()

        async def answer():
            await asyncio.sleep(0.05)
            if wb.proposal:
                wb.proposal["decision"] = "skipped"
                wb._decision.set()
        asyncio.get_running_loop().create_task(answer())
        await wb._propose_remount("nfs3", "read_tp", [], {"value": 1.0, "limit": "x"})
        return wb
    seen = {}
    orig = wbm.Workbench.log

    def spy(self, msg, lvl="info"):
        seen.setdefault("msgs", []).append(msg)
    wbm.Workbench.log = spy
    try:
        asyncio.run(run({"c1": _facts(speed=400000, vast=True)}, "vers=3,nconnect=8"))
        assert any("nconnect=32" in m for m in seen["msgs"])
        seen.clear()
        asyncio.run(run({"c1": _facts(speed=100000, vast=False)}, "vers=3,nconnect=16"))
        assert not seen.get("msgs")          # already at the rule's value: no proposal
    finally:
        wbm.Workbench.log = orig


# ---------------------------------------------------------------- QoS limit

def test_qos_limited_only_near_the_cap():
    assert advisor.qos_limited(9.5, 10) and advisor.qos_limited(10.4, 10) and advisor.qos_limited(9.0, 10)
    assert not advisor.qos_limited(8.5, 10)       # far below: something else limits it
    assert not advisor.qos_limited(300, 10)       # far above: the policy does not seem to apply
    assert not advisor.qos_limited(5, None) and not advisor.qos_limited(None, 10)


def test_diagnose_says_qos_only_near_the_cap():
    wb = _bench(facts={"c1": _facts(speed=400000)})
    wb.cluster["qos"] = {"max_reads_bw_mbps": 1000, "max_reads_iops": 10000}
    rd = {"gbs": 30.0, "iops": 0, "cpu": {}}
    assert wb._diagnose("nfs3", "read_tp", rd, 1) != "QoS limit"
    rd["gbs"] = 0.98
    assert wb._diagnose("nfs3", "read_tp", rd, 1) == "QoS limit"
    assert wb._diagnose("nfs3", "read_iops", {"gbs": 0, "iops": 600000, "cpu": {}}, 1) != "QoS limit"
    assert wb._diagnose("nfs3", "read_iops", {"gbs": 0, "iops": 10100, "cpu": {}}, 1) == "QoS limit"


# ---------------------------------------------------------------- Why wording

def test_why_wording():
    r = advisor.round_reason(10.0, 7.24, "GB/s", "threads 16 → 32", False, "load")
    assert "27.6 % slower - dropped" in r and "3 % bar" not in r and "extra load" not in r
    r = advisor.round_reason(10.0, 10.1, "GB/s", "threads 16 → 32", False, "load")
    assert "1.0 % better but under the 3 % bar - dropped" in r and "extra load" in r
    r = advisor.round_reason(10.0, 10.1, "GB/s", "block size 1m → 4m", False, "block")
    assert "under the 3 % bar - dropped" in r and "extra load" not in r
    r = advisor.round_reason(10.0, 11.0, "GB/s", "block size 1m → 4m", True, "block")
    assert "+10.0 % - kept" in r
    assert "baseline to beat" in advisor.round_reason(None, 5.0, "GB/s", "baseline", False, "baseline")
    assert "shown apart" in advisor.round_reason(10.0, 12.0, "GB/s", "buffered reads", False, "buffered")
    assert "no result - dropped" in advisor.round_reason(10.0, None, "GB/s", "x", False)
    assert wbm.Workbench._change(A, B) == "block size 1m → 4m"
    assert wbm.Workbench._change(A, {**A, "iodepth": 8}) == "queue depth 4 → 8"


# ---------------------------------------------------------------- goal minutes, dataset, memory

def test_goal_minutes_buy_about_ten_throughput_rounds():
    assert advisor.min_minutes("read_tp", 60) == 12
    assert advisor.rounds_for(12, 60) == 10
    assert advisor.rounds_for(8, 60) < advisor.MIN_ROUNDS["tp"]
    ctx = {"tool": "elbencho", "round_seconds": 60, "goals": [{"protocol": "nfs3", "area": "read_tp", "minutes": 8}]}
    it = _item(advisor.advise(ctx), "goal-time")
    assert it and "8 min buys about 6 round(s), needs 12 min" in it["current"]


def test_dataset_rule():
    # 2 clients x 128 GB on 1 DBox: 4 TB, not 512 GB
    d = advisor.dataset_plan(256 * GB, 1, 2, 20)
    assert d["bytes"] == 4 * 10**12 and d["capped_by"] is None and not d["warning"]
    # too slow to write in 30 min: never below 2 x RAM, and it says so plainly
    d = advisor.dataset_plan(256 * GB, 10, 2, 1)
    assert d["floor"] <= d["bytes"] < d["target"] and d["capped_by"] == "time" and "write buffer" in d["warning"]
    # the quota caps it, with a warning
    d = advisor.dataset_plan(256 * GB, 1, 2, 20, quota_free=100 * GB)
    assert d["capped_by"] == "quota" and d["bytes"] == 80 * GB and "quota" in d["warning"]


def test_dataset_does_not_depend_on_goal_minutes_or_goals():
    wb = _bench(facts={"c1": _facts(mem=64 * GB), "c2": _facts(mem=64 * GB)})
    wb.cluster.update(hw={"dboxes": 1})
    wb.settings["protocols"]["nfs3"]["goals"] = {"write_tp": {"target": 5, "minutes": 12},
                                                 "read_tp": {"target": 5, "minutes": 12}}
    wb._estimate()
    one = wb._dataset("nfs3", 2)
    wb.settings["protocols"]["nfs3"]["goals"] = {"read_tp": {"target": 5, "minutes": 1}}
    wb.settings["protocols"]["nfs3"]["budget_min"] = 1
    wb._estimate()
    two = wb._dataset("nfs3", 2)
    assert one["bytes"] == two["bytes"] >= 4 * 10**12


def test_memory_cap():
    assert advisor.io_memory({"threads": 64, "iodepth": 64, "block": "16m"}) == 64 * GB // GB * 64 * 16 * 1024**2
    assert not advisor.fits_memory({"threads": 64, "iodepth": 64, "block": "16m"}, 128 * GB)
    assert advisor.fits_memory({"threads": 64, "iodepth": 4, "block": "1m"}, 128 * GB)
    assert advisor.fits_memory({"threads": 64, "iodepth": 64, "block": "16m"}, None)


# ---------------------------------------------------------------- advisor items

def test_advisor_s3_auto_and_empty_mean_every_vip():
    base = {"goals": [{"protocol": "s3", "area": "read_tp"}], "vip_count": 8}
    for ep in ("auto", "AUTO", "", None, "http://10.0.0.[1-8]"):
        assert not _item(advisor.advise({**base, "s3_endpoint": ep}), "s3-endpoints")
    assert _item(advisor.advise({**base, "s3_endpoint": "http://10.0.0.1"}), "s3-endpoints")


def test_advisor_spread_is_applicable():
    ctx = {"goals": [{"protocol": "nfs3", "area": "read_tp", "minutes": 15}], "client_names": ["c1"],
           "facts": {"c1": _facts(vast=True)}, "mount_opts": {"nfs3": "vers=3,nconnect=8,remoteports=1.1.1.1-1.1.1.8"}}
    it = _item(advisor.advise(ctx), "nfs3-spread")
    assert it["apply"] == {"path": "protocols.nfs3.spread", "value": True}
    # and the spread setting adds them to the mount options
    wb = _bench(facts={"c1": _facts(vast=True)})
    wb.settings["protocols"]["nfs3"]["spread"] = True
    o = wb._options("nfs3")
    assert "remoteports=10.0.0.1-10.0.0.8" in o and "spread_reads,spread_writes" in o


def test_advisor_fio_gets_fio_advice():
    ctx = {"tool": "fio", "round_seconds": 15, "goals": [{"protocol": "nfs3", "area": "read_tp", "minutes": 3}],
           "client_names": ["c1"], "facts": {"c1": _facts(speed=200000)}, "mount_opts": {"nfs3": "vers=3"}}
    items = advisor.advise(ctx)
    text = " ".join(x["title"] + " " + x["reason"] for x in items)
    assert "tuner" not in text and "round" not in text.replace("around", "")
    assert not _item(items, "round-length") and not _item(items, "goal-time")
    nc = _item(items, "nfs3-nconnect")     # fio mounts with the plan's settings, so the advice applies there
    assert nc["level"] == "change" and nc["apply"] == {"path": "protocols.nfs3.nconnect", "value": 16}
    assert "fio mounts with the plan's settings" in nc["reason"]
    assert not _item(items, "nfs3-readahead") and not _item(items, "report")


def test_advisor_uses_only_the_plans_clients():
    ctx = {"goals": [{"protocol": "nfs3", "area": "read_tp", "minutes": 15}],
           "facts": {"other": _facts(speed=400000, vast=True)}, "client_names": ["c1"]}
    items = advisor.advise(ctx)
    assert _item(items, "env-check")["level"] == "warn"
    assert _item(items, "nfs3-nconnect")["suggested"] == "nconnect=8"       # not the other client's 400 Gb
    ctx["facts"]["c1"] = _facts(speed=200000)
    items = advisor.advise(ctx)
    assert not _item(items, "env-check") and _item(items, "nfs3-nconnect")["suggested"] == "nconnect=16"


# ---------------------------------------------------------------- the tuner end to end (fake rounds)

class _Deps:
    def __init__(self, tmp):
        self.tmp = tmp

    def results_dir(self):
        return self.tmp

    def vip_ips(self):
        return [f"10.0.0.{i}" for i in range(1, 9)]

    def cfg(self):
        return {"mount": {"options": "vers=3,nconnect=8"}}

    def expected(self):
        return {}

    s3 = None
    cluster_samples = None


def _bench(facts=None, tmp=None):
    import tempfile
    from pathlib import Path
    wb = wbm.Workbench.__new__(wbm.Workbench)
    wb.d = _Deps(Path(tmp or tempfile.mkdtemp()))
    wb.settings = wbm.merged({"clients": list((facts or {"c1": {}}).keys())})
    wb.settings["protocols"]["nfs3"]["goals"] = {}
    wb.facts = facts or {}
    wb.cluster, wb.events, wb.seq, wb.stage, wb.rounds, wb.results = {}, [], 0, {}, [], {}
    wb.ledger, wb._opts, wb._cooled, wb._stop, wb._skip, wb.proposal = [], {}, 0.0, False, "", None
    wb.series, wb.sseq, wb.checks = [], 0, []
    wb._decision = asyncio.Event()
    return wb


def _fake_rounds(wb, perf):
    """Replace elbencho: each round takes no time and returns perf(cfg)."""
    async def _round(p, area, cfg, sessions, ds, timelimit, label, s3):
        n = len(wb.rounds) + 1
        v = perf(area, cfg)
        rd = {"n": n, "proto": p, "area": area, "label": label, "cfg": dict(cfg), "command": label, "value": v,
              "gbs": v if not area.endswith("iops") else 0, "iops": v if area.endswith("iops") else 0,
              "status": "done", "limit": "nothing saturated yet", "run_id": f"r{n}", "start": 0, "end": 0}
        wb.rounds.append(rd)
        wb._clock += (timelimit or 60) + 10     # a round "takes" its time plus overhead
        return rd

    async def _cool(secs, why):
        return None
    wb._round, wb._cool = _round, _cool
    wb._clock = 0.0
    real = time.time
    wb._left = lambda end: end - wb._clock
    wb._deadline = lambda secs: wb._clock + secs
    return real


def test_tuner_confirms_kept_settings_and_reports_their_median():
    wb = _bench(facts={"c1": _facts(mem=512 * GB, nproc=32)})

    def perf(area, cfg):           # more threads help; 16m helps only 1 % (dropped); noise-free
        v = 5.0 * min(cfg["threads"], 32) / 8
        return v * (1.01 if cfg["block"] == "16m" else 0.9 if cfg["block"] == "256k" else 1.0)
    _fake_rounds(wb, perf)
    ds = {"files": 16, "size_g": 1, "bytes": 2 * 10**12}
    asyncio.run(wb._tune_area("nfs3", "read_tp", [SimpleNamespace()], ds, wb._deadline(12 * 60), None))
    r = wb.results["nfs3"]["read_tp"]
    kept = r["kept"]["cfg"]
    assert kept["block"] != "16m" and kept["direct"] is True
    st = r["steady"]
    assert st["n"] >= 3 and st["repeat"] is True
    kept_rounds = [x for x in wb.rounds if x["cfg"] == kept]
    assert len(kept_rounds) >= 3
    whys = [e["msg"] for e in wb.events if e["lvl"] == "why"]
    assert any("baseline to beat" in w for w in whys)
    assert any("block size" in w and "under the 3 % bar - dropped" in w for w in whys)
    assert any("confirmation 1 of 2" in w for w in whys)


def test_tuner_runs_confirmations_even_when_the_goal_is_short():
    wb = _bench(facts={"c1": _facts(mem=64 * GB)})
    _fake_rounds(wb, lambda area, cfg: 3.0)
    ds = {"files": 16, "size_g": 1, "bytes": 10**11}
    asyncio.run(wb._tune_area("nfs3", "read_iops", [SimpleNamespace()], ds, wb._deadline(60), None))
    assert wb.results["nfs3"]["read_iops"]["steady"]["n"] == 3


def test_tuner_write_area_gets_a_baseline_line_and_skips_oversized_rounds():
    wb = _bench(facts={"c1": _facts(mem=16 * GB, nproc=64)})
    _fake_rounds(wb, lambda area, cfg: cfg["threads"] * cfg["iodepth"] / 10)
    seed = {"n": 1, "proto": "nfs3", "area": "write_tp", "value": 1.0, "gbs": 1.0, "iops": 0, "cfg": wb._start_cfg("nfs3", "write_tp"),
            "command": "x", "limit": "", "run_id": "r0", "status": "done"}
    wb.rounds.append(seed)
    wb._result("nfs3", "write_tp", seed)
    ds = {"files": 16, "size_g": 1, "bytes": 10**11}
    asyncio.run(wb._tune_area("nfs3", "write_tp", [SimpleNamespace()], ds, wb._deadline(20 * 60), None, seed=seed))
    whys = [e["msg"] for e in wb.events if e["lvl"] == "why"]
    assert whys[0].startswith("Why · baseline: the dataset write")
    for x in wb.rounds:
        assert advisor.fits_memory(x["cfg"], 16 * GB)
    assert any("more than a quarter" in w for w in whys)


def test_buffered_round_is_skipped_on_a_small_dataset_and_never_the_figure():
    wb = _bench(facts={"c1": _facts(mem=512 * GB)})
    _fake_rounds(wb, lambda area, cfg: 20.0 if not cfg.get("direct") else 10.0)
    small = {"files": 16, "size_g": 1, "bytes": 100 * GB}
    asyncio.run(wb._tune_area("nfs3", "read_tp", [SimpleNamespace()], small, wb._deadline(15 * 60), None))
    assert all(x["cfg"]["direct"] for x in wb.rounds)
    wb = _bench(facts={"c1": _facts(mem=64 * GB)})
    _fake_rounds(wb, lambda area, cfg: 20.0 if not cfg.get("direct") else 10.0)
    big = {"files": 16, "size_g": 1, "bytes": 4 * 10**12}
    asyncio.run(wb._tune_area("nfs3", "read_tp", [SimpleNamespace()], big, wb._deadline(15 * 60), None))
    r = wb.results["nfs3"]["read_tp"]
    assert r["buffered"]["value"] == 20.0
    assert r["kept"]["cfg"]["direct"] is True and r["steady"]["value"] == 10.0


def test_tune_runs_areas_in_order_and_dataset_outside_the_goals_clock():
    wb = _bench(facts={"c1": _facts(mem=64 * GB)})
    wb.settings["protocols"]["nfs3"]["goals"] = {a: {"target": 1e6, "minutes": 3} for a in wbm.AREAS}
    wb.settings["protocols"]["nfs3"]["budget_min"] = 12
    wb.cluster.update(hw={"dboxes": 1})
    _fake_rounds(wb, lambda area, cfg: 5.0)
    asyncio.run(wb._tune("nfs3", [SimpleNamespace(client={"name": "c1", "host": "h1"})]))
    order = []
    for x in wb.rounds:
        if x["area"] not in order:
            order.append(x["area"])
    assert order == ["write_tp", "read_tp", "read_iops", "write_iops"]
    assert wb.rounds[0]["label"] == "dataset (write)"
    for a in wbm.AREAS:
        assert wb.results["nfs3"][a]["steady"]["n"] >= 3
    assert wb.results["nfs3"]["read_tp"]["dataset"]["bytes"] >= 4 * 10**12
