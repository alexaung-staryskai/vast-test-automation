"""2.1.13: a test plan's elbencho settings (auto or manual) and the NFSv3 spread_reads,spread_writes comparison."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))

from app import plans as plansm  # noqa: E402
from app import workbench as wbm  # noqa: E402
from test_tuning import GB, _bench, _facts, _fake_rounds  # noqa: E402


def _plan(settings=None, goals=None):
    return {"name": "p", "tool": "elbencho", "steps": {"env_check": False},
            "goals": goals or [{"protocol": "nfs3", "area": "read_tp", "target": 10, "minutes": 5}],
            "settings": {"clients": ["c1", "c2"], **(settings or {})}}


def test_elbencho_settings_default_to_auto_and_keep_manual_values():
    p = plansm.validate(_plan())
    assert p["settings"]["elbencho"]["mode"] == "auto"
    assert p["settings"]["elbencho"]["threads"] == 256          # kept for when the plan switches to manual
    p = plansm.validate(_plan({"elbencho": {"mode": "manual", "iodepth": "8", "size_g": 40, "block": "1M",
                                            "threads": 256, "direct": True, "rand": "true", "files": 100,
                                            "prefix": "file", "blockvarpct": 100}}))
    e = p["settings"]["elbencho"]
    assert e == {"mode": "manual", "iodepth": 8, "size_g": 40, "block": "1m", "threads": 256, "direct": True,
                 "rand": True, "files": 100, "prefix": "file", "blockvarpct": 100, "auto_files": 0}


def test_bad_manual_values_are_refused_but_auto_ignores_them():
    bad = {"iodepth": 0, "block": "1x", "threads": 99999, "prefix": "a b", "blockvarpct": 101}
    try:
        plansm.validate(_plan({"elbencho": {"mode": "manual", **bad}}))
        raise AssertionError("manual mode with bad values must be refused")
    except ValueError as e:
        msg = str(e)
    for word in ("--iodepth", "-b (block size)", "--threads", "file name", "--blockvarpct"):
        assert word in msg
    p = plansm.validate(_plan({"elbencho": {"mode": "auto", **bad}}))
    assert p["settings"]["elbencho"]["mode"] == "auto" and p["settings"]["elbencho"]["block"] == "1m"


def test_spread_settings_are_kept_and_reach_the_workbench():
    p = plansm.validate(_plan({"nfs3": {"spread_ab": "on", "spread_rw": "false"},
                               "elbencho": {"mode": "manual", "threads": 64}}))
    assert p["settings"]["nfs3"]["spread_ab"] is True and p["settings"]["nfs3"]["spread_rw"] is False
    raw = plansm.workbench_settings({**p, "goals": p["goals"]})
    s = wbm.validate(raw)
    assert s["protocols"]["nfs3"]["spread_ab"] is True and s["protocols"]["nfs3"]["spread_rw"] is False
    assert wbm.manual(s)["threads"] == 64


def test_spread_opts_and_mount_options_follow_the_kept_setting():
    assert wbm.spread_opts("vers=3,nconnect=8", True) == "vers=3,nconnect=8,spread_reads,spread_writes"
    assert wbm.spread_opts("vers=3,spread_reads,nconnect=8,spread_writes", False) == "vers=3,nconnect=8"
    wb = _bench(facts={"c1": _facts(vast=True)})
    assert "spread_reads" not in wb._options("nfs3")
    wb.settings["protocols"]["nfs3"]["spread_rw"] = True
    assert wb._options("nfs3").endswith("spread_reads,spread_writes")
    wb.settings["protocols"]["nfs3"]["spread"] = True        # remoteports adds them; the kept "off" wins
    wb.settings["protocols"]["nfs3"]["spread_rw"] = False
    o = wb._options("nfs3")
    assert "remoteports=" in o and "spread_reads" not in o


def test_manual_settings_build_the_command_and_skip_tuning():
    wb = _bench(facts={"c1": _facts(mem=2 * GB), "c2": _facts(mem=2 * GB)})
    wb.settings["port"] = 1619
    wb.facts["c1"]["flags"] = wb.facts["c2"]["flags"] = ["timelimit", "blockvarpct"]
    wb.settings["elbencho"] = wbm.elb_clean({"mode": "manual", "rand": True, "files": 100, "size_g": 40}, [])
    ds = wb._dataset("nfs3", 2)
    assert ds["files"] == 100 and ds["size_g"] == 40 and ds["bytes"] == 100 * 40 * 1024 ** 3
    cfg = wb._start_cfg("nfs3", "write_tp")
    assert cfg == {"threads": 256, "iodepth": 4, "block": "1m", "rand": True, "direct": True}
    assert wb._start_cfg("nfs3", "dataset")["rand"] is False        # the dataset is written start to end
    _, shown = wb._cmd("nfs3", "write_tp", cfg, ds, 60, None)
    for part in ("-w", "-t 256", "-b 1m", "-s 40g", "--iodepth 4", "--direct", "--rand", "--blockvarpct 100",
                 "/mnt/vast-bench-nfs3/benchmark-test-files/nfs3/file{1..100}"):
        assert part in shown
    _, shown = wb._cmd("nfs3", "read_tp", cfg, ds, 60, None)
    assert "--blockvarpct" not in shown and " -r " in shown
    # 256 threads x qd 4 x 1 MiB is more than a quarter of 2 GiB: manual runs anyway, with a warning, and no tuning
    _fake_rounds(wb, lambda area, c: 10.0 * c["threads"])
    asyncio.run(wb._tune_area("nfs3", "read_tp", [SimpleNamespace()], ds, wb._deadline(10 * 60), None))
    assert {x["cfg"]["threads"] for x in wb.rounds} == {256}
    assert wb.results["nfs3"]["read_tp"]["steady"]["n"] >= 3
    assert any("run anyway" in e["msg"] for e in wb.events)


def test_manual_dataset_larger_than_the_space_limit_stops_before_writing():
    wb = _bench(facts={"c1": _facts()})
    wb.settings["elbencho"] = wbm.elb_clean({"mode": "manual", "files": 100, "size_g": 40}, [])
    wb.settings["protocols"]["nfs3"]["goals"] = {"read_tp": {"target": 1, "minutes": 2}}
    wb.cluster["quota_free"] = 1024 ** 4           # 1 TiB free, 4 TiB needed
    _fake_rounds(wb, lambda area, c: 1.0)
    try:
        asyncio.run(wb._tune("nfs3", [SimpleNamespace(client={"name": "c1", "host": "h1"})]))
        raise AssertionError("must stop")
    except RuntimeError as e:
        assert "space limit" in str(e) and "100 files" in str(e)
    assert not wb.rounds


def test_spread_comparison_keeps_the_faster_setting():
    wb = _bench(facts={"c1": _facts(mem=512 * GB, vast=True)})
    mounts = []

    async def remount(p, sessions, opts):
        wb._opts[p] = opts
        mounts.append(opts)
    wb._remount = remount
    _fake_rounds(wb, lambda area, c: 30.0 if "spread_reads" in wb._options("nfs3") and area == "read_tp" else 25.0)
    ds = {"files": 16, "size_g": 1, "bytes": 2 * 10**12}
    for a in ("write_tp", "read_tp"):
        asyncio.run(wb._tune_area("nfs3", a, [SimpleNamespace()], ds, wb._deadline(5 * 60), None))
    asyncio.run(wb._spread_ab("nfs3", [SimpleNamespace()], ds, ["write_tp", "read_tp"]))
    r = wb.results["nfs3"]["read_tp"]["spread_ab"]
    assert r["with"] == 30.0 and r["without"] == 25.0 and r["winner"] == "with" and r["n"] == wbm.AB_ROUNDS
    w = wb.results["nfs3"]["write_tp"]["spread_ab"]
    assert w["with"] == w["without"] == 25.0
    assert wb.spread_ab["winner"] == "with" and wb.spread_ab["changed"] is True
    assert mounts == ["vers=3,nconnect=8,spread_reads,spread_writes"]     # stays on the faster mount
    # the comparison rounds never count toward the goal's steady figure
    assert wb.results["nfs3"]["read_tp"]["steady"]["value"] == 25.0


def test_spread_comparison_without_a_clear_gain_mounts_back():
    wb = _bench(facts={"c1": _facts(mem=512 * GB, vast=True)})
    mounts = []

    async def remount(p, sessions, opts):
        wb._opts[p] = opts
        mounts.append(opts)
    wb._remount = remount
    _fake_rounds(wb, lambda area, c: 20.0)
    ds = {"files": 16, "size_g": 1, "bytes": 2 * 10**12}
    asyncio.run(wb._tune_area("nfs3", "read_tp", [SimpleNamespace()], ds, wb._deadline(5 * 60), None))
    asyncio.run(wb._spread_ab("nfs3", [SimpleNamespace()], ds, ["read_tp"]))
    assert wb.spread_ab["winner"] == "without" and wb.spread_ab["changed"] is False
    assert mounts == ["vers=3,nconnect=8,spread_reads,spread_writes", "vers=3,nconnect=8"]


def test_spread_comparison_needs_the_vast_driver():
    wb = _bench(facts={"c1": _facts(vast=False)})
    wb.spread_ab = None
    asyncio.run(wb._spread_ab("nfs3", [SimpleNamespace()], {}, ["read_tp"]))
    assert wb.spread_ab is None and any("VAST NFS driver" in e["msg"] for e in wb.events)


def test_the_plan_keeps_the_winner_for_its_next_run(tmp_path):
    store = plansm.PlanStore(tmp_path)
    p = store.upsert(plansm.validate(_plan({"nfs3": {"spread_ab": True}})))
    store.put_run(p["id"], {"run_id": "r1", "results": [], "spread_ab": {"winner": "without", "areas": {}}})
    assert store.get(p["id"])["settings"]["nfs3"]["spread_rw"] is False
