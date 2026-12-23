"""Unit tests for v2 test plans with fio: plan validation, the fio commands, the figures, Stop, the plan store and
plan runs in reports. No SSH: the runner gets fake dependencies.

    .venv/bin/python -m pytest tests/test_plans_fio.py -q
"""
from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import fio as fiom
from app import plans as plansm


# ---------------------------------------------------------------- helpers

def plan_raw(**over):
    raw = {"name": "P", "tool": "fio", "steps": {"env_check": False, "vperfcheck": False},
           "goals": [{"protocol": "nfs3", "area": "write_tp", "target": 5, "minutes": 1}],
           "settings": {"clients": ["c1", "c2"], "cooldown": {"round": 0, "rw": 0, "proto": 0}}}
    for k, v in over.items():
        raw[k] = v
    return raw


def errors_of(raw) -> str:
    with pytest.raises(ValueError) as e:
        plansm.validate(raw)
    return str(e.value)


# ---------------------------------------------------------------- validation

def test_valid_plan_passes_and_keeps_settings():
    p = plansm.validate(plan_raw(settings={"clients": ["c1"], "nfs3": {"path": "/mnt/fio-a", "nconnect": "8",
                                                                      "read_ahead_kb": 4096, "spread": "false"},
                                           "cooldown": {"rw": "30"}}))
    s = p["settings"]
    assert s["nfs3"] == {"path": "/mnt/fio-a", "read_ahead_kb": 4096, "nconnect": 8, "spread": False,
                         "spread_ab": False, "spread_rw": None}
    assert s["cooldown"]["rw"] == 30
    assert p["steps"] == {"env_check": False, "vperfcheck": False}


@pytest.mark.parametrize("nfs3, needle", [
    ({"path": "/x; touch /tmp/pwned"}, "NFSv3 mount point"),
    ({"path": "/etc/vast"}, "system folder"),
    ({"path": "/mnt/../etc"}, "NFSv3 mount point"),
    ({"nconnect": "lots"}, "nconnect"),
    ({"nconnect": 65}, "nconnect"),
    ({"nconnect": 2.5}, "nconnect"),
    ({"read_ahead_kb": -5}, "read-ahead"),
    ({"read_ahead_kb": 0}, "read-ahead"),
    ({"spread": "maybe"}, "spread"),
])
def test_bad_mount_settings_refused_at_save(nfs3, needle):
    assert needle in errors_of(plan_raw(settings={"clients": ["c1"], "nfs3": nfs3}))


def test_same_path_for_both_nfs_versions_refused():
    msg = errors_of(plan_raw(settings={"clients": ["c1"], "nfs3": {"path": "/mnt/a/b"}, "nfs4": {"path": "/mnt/a/b"}}))
    assert "different paths" in msg


def test_cooldown_must_be_a_number():
    assert "Cool-down between writing and reading" in errors_of(plan_raw(settings={"clients": ["c1"], "cooldown": {"rw": "abc"}}))


def test_strict_booleans():
    p = plansm.validate(plan_raw(steps={"env_check": "false", "vperfcheck": "true"}))
    assert p["steps"] == {"env_check": False, "vperfcheck": True}
    assert "Environment check step" in errors_of(plan_raw(steps={"env_check": "perhaps"}))
    assert plansm.strict_bool(0, "x") is False and plansm.strict_bool("Yes", "x") is True
    with pytest.raises(ValueError):
        plansm.strict_bool(2, "x")


def test_wrong_shapes_give_messages_not_crashes():
    msg = errors_of(plan_raw(settings="x"))
    assert "Plan settings" in msg
    assert "NFSv3 settings" in errors_of(plan_raw(settings={"clients": ["c1"], "nfs3": "x"}))
    assert "Goals" in errors_of(plan_raw(goals="x"))


def test_advice_input_shape():
    for bad in ({"settings": "x"}, {"settings": {"nfs3": "x"}}, {"goals": "x"}, {"goals": ["x"]}, "plan",
                {"settings": {"nfs3": {"read_ahead_kb": "lots"}}}, {"tool": "dd"}):
        with pytest.raises(ValueError):
            plansm.check_advice_input(bad)
    ok = {"tool": "fio", "goals": [{"protocol": "nfs3", "area": "read_tp"}], "settings": {"nfs3": {"read_ahead_kb": 4096}}}
    assert plansm.check_advice_input(ok) is ok
    assert plansm.check_advice_input(None) == {}


# ---------------------------------------------------------------- fio commands

def test_lay_down_is_size_based_and_matches_the_timed_files():
    lay = fiom.lay_down_command("/mnt/v/d", 262144)
    timed = fiom.command("read_tp", "/mnt/v/d", 10, size_mib=262144, start_at=1700000000)
    assert "--time_based" not in lay and "--runtime" not in lay and "--ramp_time" not in lay
    assert "--rw=write" in lay and "--bs=1m" in lay
    for flag in ("--name=vtb", "--numjobs=$(nproc)", "--size=$(( 262144 / $(nproc) ))m", "--directory=/mnt/v/d"):
        assert flag in lay and flag in timed, flag
    assert "--time_based" in timed and "--runtime=600" in timed and "--rw=read" in timed


@pytest.mark.parametrize("cmd", [fiom.lay_down_command("/d/e", 1024),
                                 fiom.command("write_iops", "/d/e", 1, size_mib=1024)])
def test_fresh_buffers_against_data_reduction(cmd):
    for flag in ("--refill_buffers", "--randrepeat=0", "--buffer_compress_percentage=0", "--dedupe_percentage=0",
                 "--direct=1"):
        assert flag in cmd


def test_shared_start_barrier():
    cmd = fiom.command("write_tp", "/d/e", 1, start_at=1700000123)
    assert "w=$(( 1700000123 - $(date +%s) ))" in cmd
    assert 'sleep "$w" || exit 130' in cmd
    assert cmd.index("sleep") < cmd.index(" fio --name=vtb")
    assert "date +%s" not in fiom.command("write_tp", "/d/e", 1)


def test_fixed_numjobs_splits_size():
    assert "--size=64m" in fiom.command("read_iops", "/d/e", 1, numjobs=16, size_mib=1024)
    assert "--bs=4k" in fiom.command("read_iops", "/d/e", 1) and "--rw=randread" in fiom.command("read_iops", "/d/e", 1)
    with pytest.raises(ValueError):
        fiom.command("mixed", "/d/e", 1)


def test_dataset_sizing():
    gib = 1024 ** 3
    d = fiom.dataset_mib([256 * gib, 128 * gib])
    assert d["basis"] == "ram" and d["mib"] == 512 * 1024
    d = fiom.dataset_mib([None, 128 * gib])
    assert d["basis"] == "default" and d["mib"] == 256 * 1024 and "not known" in d["note"]
    d = fiom.dataset_mib([None, None])
    assert d["mib"] == fiom.DEFAULT_CLIENT_GIB * 1024
    d = fiom.dataset_mib([256 * gib, 256 * gib], quota_free=100 * gib)
    assert d["basis"] == "quota" and d["mib"] == int(100 * gib * 0.8) // (1024 ** 2) // 2


# ---------------------------------------------------------------- parse and figures

def fio_json(read_bw=0, write_bw=0, iops=0, lat_ns=500000.0):
    import json
    side = lambda bw: {"bw_bytes": bw, "iops": iops, "clat_ns": {"mean": lat_ns}}  # noqa: E731
    return "noise\n" + json.dumps({"jobs": [{"read": side(read_bw), "write": side(write_bw)}]})


def test_parse():
    r = fiom.parse(fio_json(read_bw=5_000_000_000, iops=4768))
    assert r["read_gbs"] == 5.0 and r["read_iops"] == 4768 and r["read_lat_ms"] == 0.5
    assert fiom.parse("no json") is None and fiom.parse("{bad") is None and fiom.parse('{"jobs": []}') is None


def client(name, out, code=0):
    return {"client": name, "status": "ok" if code == 0 else "failed",
            "commands": [{"exit_code": code, "fio": fiom.parse(out) if code == 0 else None, "output": out}]}


def test_goal_figure_sums_every_client():
    f = fiom.goal_figure("read_tp", [client("a", fio_json(read_bw=4e9)), client("b", fio_json(read_bw=6e9))], 2)
    assert f["value"] == 10.0 and f["lat_ms"] == 0.5 and not f["error"]


def test_goal_figure_needs_every_client():
    f = fiom.goal_figure("read_tp", [client("a", fio_json(read_bw=4e9)), client("b", "fio: error", 1)], 2)
    assert f["value"] is None and "b" in f["error"]
    assert fiom.goal_figure("read_tp", [client("a", fio_json(read_bw=4e9))], 2)["value"] is None


def test_only_the_timed_command_counts():
    c = {"client": "a", "commands": [{"exit_code": 0, "fio": fiom.parse(fio_json(write_bw=9e9))},
                                     {"exit_code": 1, "fio": None}]}
    assert fiom.timed_result(c, 1) is None          # the lay-down's result is never taken instead
    assert fiom.goal_figure("read_tp", [c], 1, index=1)["value"] is None


# ---------------------------------------------------------------- plan store

def test_delete_keeps_runs_and_lock(tmp_path: Path):
    st = plansm.PlanStore(tmp_path)
    p = st.upsert(plansm.validate(plan_raw()))
    st.put_run(p["id"], {"run_id": "r1", "plan_name": "P", "results": []})
    assert st.delete(p["id"])
    assert st.load() == []
    dels = st.load_deleted()
    assert dels[0]["id"] == p["id"] and dels[0]["runs"][0]["run_id"] == "r1"
    assert [r["run_id"] for r in st.all_runs()] == ["r1"] and st.all_runs()[0]["plan_deleted"]
    # a run that ends after its plan was deleted is still kept
    st.put_run(p["id"], {"run_id": "r2", "plan_name": "P", "results": []})
    assert [r["run_id"] for r in st.load_deleted()[0]["runs"]] == ["r1", "r2"]
    # saving plans keeps the deleted plans' runs
    st.upsert(plansm.validate(plan_raw(name="Q")))
    assert len(st.load_deleted()) == 1


def test_no_lost_updates_under_concurrency(tmp_path: Path):
    st = plansm.PlanStore(tmp_path)
    p = st.upsert(plansm.validate(plan_raw()))

    def runs():
        for i in range(15):
            plansm.PlanStore(tmp_path).put_run(p["id"], {"run_id": f"r{i}", "results": []})

    def saves():
        for i in range(15):
            plansm.PlanStore(tmp_path).upsert(plansm.validate(plan_raw(name=f"N{i}")))

    ts = [threading.Thread(target=runs), threading.Thread(target=saves)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    got = st.get(p["id"])
    assert len(got["runs"]) == 15 and len(st.load()) == 16


# ---------------------------------------------------------------- the runner with fakes

class FakeWB:
    def __init__(self):
        self.active = False
        self.phase = "idle"
        self.facts = {"c1": {"mem": 64 * 1024 ** 3}, "c2": {"mem": 64 * 1024 ** 3}}
        self.cluster = {}
        self.ledger = []
        self.stage = {}
        self.checks = []
        self.calls = []

    def make_plan(self, s):
        self.calls.append("make_plan")
        self.phase = "planned"

    def save_settings(self, s):
        self.calls.append("save_settings")
        self.settings = s

    def start_check(self):
        self.phase = "checking"

    async def stop(self):
        self.calls.append("stop")
        if self.phase == "checking":
            self.phase = "planned"

    async def _prepare_nfs(self, p, sessions):
        self.calls.append(f"mount {p}")
        self.ledger.append({"kind": "mount", "proto": p})

    async def _restore(self, pick):
        self.calls.append("restore")
        self.ledger = [e for e in self.ledger if not pick(e)]

    async def _run(self, s, cmd, display=None, sudo=False, input=None, timeout=120, quiet=False):
        self.calls.append(f"run {display or cmd}")
        return 0, "MISSING"     # 2.1.26: vperfcheck's own folder is not there yet

    async def _must(self, s, cmd, what, **kw):
        rc, out = await self._run(s, cmd, **kw)
        return out


class Fakes:
    """start_group / runs / stop_run of main.py, with SSH runs that end after `secs` unless stopped."""

    def __init__(self, secs=0.3):
        self.runs: dict = {}
        self.groups: list = []
        self.stopped: list = []
        self.vpc_stopped: list = []
        self.secs = secs
        self.n = 0
        self.sessions = [SimpleNamespace(id="s1", client={"name": "c1"}, busy=False),
                         SimpleNamespace(id="s2", client={"name": "c2"}, busy=False)]

    def start_group(self, group, sids):
        self.n += 1
        rid = f"run{self.n}-{group['id']}"
        run = {"run_id": rid, "group": group["id"], "status": "running", "clients": []}
        self.runs[rid] = run
        self.groups.append((group, sids, rid))
        asyncio.get_event_loop().create_task(self._finish(run, group, sids))
        return run

    async def _finish(self, run, group, sids):
        await asyncio.sleep(min(self.secs, 0.05) if str(group.get("id", "")).endswith("-cleanup") else self.secs)
        if run["status"] != "running":
            return
        cmd = group["commands"][0]["run"]
        lay = "--time_based" not in cmd
        out = fio_json(write_bw=9e9 if lay else 3e9, read_bw=0 if lay else 4e9, iops=1000)
        run["clients"] = [client(f"c{i + 1}", out) for i in range(len(sids))]
        run["status"] = "done"

    async def stop_run(self, rid, sids):
        self.stopped.append(rid)
        run = self.runs[rid]
        run["clients"] = [client(f"c{i + 1}", "fio: terminating on signal 2", 130) for i in range(len(sids))]
        run["status"] = "failed"

    async def vpc_install(self, coord, install, mp):
        return True, "2.4.0, already installed"

    async def vpc_trust(self, coord, hosts):
        return True, "already set up"

    async def vperfcheck(self, coord, hosts, folder=None, install=None, mp=None):
        return self.start_group({"id": "vperfcheck", "commands": [{"run": "vperfcheck"}]}, [coord])

    async def stop_vperfcheck(self, coord, hosts):
        self.vpc_stopped.append(coord)


class FastRunner(plansm.PlanRunner):
    async def _wait(self, cond, timeout=24 * 3600):
        loop = asyncio.get_event_loop()
        end = loop.time() + timeout
        while not cond() and loop.time() < end:
            await asyncio.sleep(0.02)


def make_runner(tmp_path, fakes, wb):
    store = plansm.PlanStore(tmp_path)
    deps = {"wb": lambda: wb, "store": lambda: store, "start_group": fakes.start_group, "runs": lambda: fakes.runs,
            "sessions_for": lambda names: (fakes.sessions, []), "stop_run": fakes.stop_run,
            "vperfcheck": fakes.vperfcheck, "stop_vperfcheck": fakes.stop_vperfcheck,
            "vpc_install": fakes.vpc_install, "vpc_trust": fakes.vpc_trust,
            "vpc_mount_point": lambda: "/mnt/demo-tnt-01_vperf", "vpc_export": lambda: "/demo-view"}
    return FastRunner(deps), store


def saved_plan(store, **over):
    return store.upsert(plansm.validate(plan_raw(**over)))


def test_stop_with_nothing_running(tmp_path):
    r, _ = make_runner(tmp_path, Fakes(), FakeWB())
    with pytest.raises(RuntimeError, match="No test plan is running"):
        asyncio.run(r.stop())


def test_fio_read_goal_lays_down_then_counts_only_the_timed_run(tmp_path, monkeypatch):
    fakes, wb = Fakes(0.05), FakeWB()
    cools = []

    async def run():
        r, store = make_runner(tmp_path, fakes, wb)

        async def cool(secs, why):
            cools.append((secs, why))
        monkeypatch.setattr(r, "_cool", cool)
        p = saved_plan(store, goals=[{"protocol": "nfs3", "area": "read_tp", "target": 5, "minutes": 1},
                                     {"protocol": "nfs3", "area": "write_tp", "target": 5, "minutes": 1}],
                       settings={"clients": ["c1", "c2"], "cooldown": {"round": 7, "rw": 30, "proto": 0}})
        r.start(p)
        await r.task
        return r.view()

    v = asyncio.run(run())
    assert v["status"] == "done", v
    kinds = [g["label"] for g, _, _ in fakes.groups]
    # VAST order: the write goal first, then the lay-down and the read goal, then the clean-up
    runs = lambda name: [f"fio {name} (run {i} of 3)" for i in (1, 2, 3)]  # noqa: E731
    assert kinds == runs("NFSv3 write throughput") + ["fio lay down the data to read"] + runs("NFSv3 read throughput") + [
        "fio delete the test files"], kinds
    res = {x["area"]: x for x in v["results"]}
    assert res["read_tp"]["value"] == 8.0           # 2 clients x 4 GB/s from the timed run, not the 9 GB/s lay-down
    assert res["write_tp"]["value"] == 6.0
    # three timed runs per goal: the figure is their median, with the spread, like elbencho's steady figure
    assert res["read_tp"]["steady_rounds"] == 3 and res["read_tp"]["spread_pct"] == 0.0
    assert len(res["read_tp"]["run_ids"]) == 3
    assert cools == [(7, "between goals"), (30, "between writing and reading")]
    assert "mount nfs3" in wb.calls and "restore" in wb.calls and not wb.ledger
    assert v["dataset"]["basis"] == "ram" and v["dataset"]["per_client_gib"] == 128
    assert v["ignored_settings"] == plansm.FIO_IGNORES
    timed = fakes.groups[4][0]["commands"][0]["run"]
    assert "mountpoint -q" in timed and "date +%s" in timed and "--size=$(( 131072 / $(nproc) ))m" in timed


def test_stop_stops_the_running_fio_and_cleans_up(tmp_path):
    fakes, wb = Fakes(30), FakeWB()

    async def run():
        r, store = make_runner(tmp_path, fakes, wb)
        p = saved_plan(store, goals=[{"protocol": "nfs3", "area": "write_tp", "target": 5, "minutes": 10},
                                     {"protocol": "nfs3", "area": "read_tp", "target": 5, "minutes": 10}])
        r.start(p)
        for _ in range(200):
            if fakes.groups:
                break
            await asyncio.sleep(0.01)
        fakes.secs = 0.05                          # the clean-up run ends quickly
        await r.stop()
        await asyncio.wait_for(r.task, 5)
        return r.view(), store, p

    v, store, p = asyncio.run(run())
    assert fakes.stopped == [fakes.groups[0][2]]          # the fio goal's run, by its run id
    assert v["status"] == "stopped"
    st = {s["key"]: s["status"] for s in v["steps"]}
    assert st["goals"] == "stopped"
    res = {x["area"]: x for x in v["results"]}
    assert res["write_tp"]["status"] == "stopped" and res["write_tp"]["value"] is None
    assert res["read_tp"]["status"] == "skipped"
    assert fakes.groups[-1][0]["id"] == "fio-cleanup"     # the test files are deleted after Stop too
    assert "restore" in wb.calls and not wb.ledger
    assert store.get(p["id"])["runs"][-1]["status"] == "stopped"


def test_stop_during_vperfcheck(tmp_path):
    fakes, wb = Fakes(30), FakeWB()

    async def run():
        r, store = make_runner(tmp_path, fakes, wb)
        p = saved_plan(store, steps={"env_check": False, "vperfcheck": True})
        r.start(p)
        for _ in range(200):
            if fakes.groups and r._cur:
                break
            await asyncio.sleep(0.01)
        await r.stop()
        await asyncio.wait_for(r.task, 5)
        return r.view()

    v = asyncio.run(run())
    assert fakes.vpc_stopped == ["s1"] and fakes.stopped
    st = {s["key"]: s["status"] for s in v["steps"]}
    assert st == {"vpc_folder": "ok", "vpc_check": "ok", "vpc_mount": "ok", "vpc_install": "ok", "vpc_trust": "ok",
                  "vperfcheck": "stopped", "vpc_cleanup": "ok", "goals": "skipped"}
    assert "restore" in wb.calls and not wb.ledger      # 2.1.26: unmounted after Stop too
    assert v["status"] == "stopped"


def test_stop_during_env_check_is_not_ok(tmp_path):
    fakes, wb = Fakes(), FakeWB()

    async def run():
        r, store = make_runner(tmp_path, fakes, wb)
        p = saved_plan(store, steps={"env_check": True, "vperfcheck": False})
        r.start(p)
        await asyncio.sleep(0.05)
        wb.active = True
        await r.stop()
        await asyncio.wait_for(r.task, 5)
        return r.view()

    v = asyncio.run(run())
    st = {s["key"]: s["status"] for s in v["steps"]}
    assert st == {"env_check": "stopped", "goals": "skipped"}


def test_start_refusals(tmp_path):
    fakes, wb = Fakes(30), FakeWB()

    async def run():
        r, store = make_runner(tmp_path, fakes, wb)
        p = saved_plan(store)
        with pytest.raises(RuntimeError, match="pick at least one goal"):
            r.start(p, only=["nope"])
        fakes.sessions[1].busy = True
        with pytest.raises(RuntimeError, match="c2"):
            r.start(p)
        fakes.sessions[1].busy = False
        wb.ledger = [{"kind": "mount", "proto": "nfs3"}]
        with pytest.raises(RuntimeError, match="Restore clients"):
            r.start(p)
        wb.ledger = []
        r.start(p)
        with pytest.raises(RuntimeError, match="Live run screen"):
            r.start(p)
        fakes.secs = 0.05
        await r.stop()
        await asyncio.wait_for(r.task, 5)

    asyncio.run(run())


def test_env_check_404_view_gets_a_next_step():
    hint = plansm.check_hint({"item": "View", "detail": "GET /views/10/ failed (404)"})
    assert "Cluster connection" in hint
    assert plansm.check_hint({"item": "Memory", "detail": "x"}) == ""


# ---------------------------------------------------------------- reports

def test_report_runs_use_the_steady_figure():
    runs = [{"run_id": "r1", "plan_name": "P", "tool": "elbencho", "clients": ["c1"], "started": "2026-12-17T10:00:00+0800",
             "results": [{"goal_id": "g1", "name": "NFSv3 read throughput", "protocol": "nfs3", "area": "read_tp",
                          "status": "done", "value": 10.0, "best": 12.0, "settings": {"block": "4m"}, "steady_rounds": 3},
                         {"goal_id": "g2", "name": "NFSv3 read IOPS", "protocol": "nfs3", "area": "read_iops",
                          "status": "done", "value": 100000, "best": 120000},
                         {"goal_id": "g3", "name": "x", "protocol": "nfs3", "area": "write_tp", "status": "stopped",
                          "value": 3.0}]},
            {"run_id": "r2", "plan_name": "F", "tool": "fio", "clients": ["c1", "c2"],
             "results": [{"goal_id": "g9", "name": "NFSv3 write throughput", "protocol": "nfs3", "area": "write_tp",
                          "status": "done", "value": 6.0, "lat_ms": 1.5, "window": ["2026-12-17T10:00:00+0800",
                                                                                     "2026-12-17T10:01:00+0800"]}]}]
    out = plansm.report_runs(runs)
    assert [o["run_id"] for o in out] == ["r1-g1", "r1-g2", "r2-g9"]
    row = out[0]["summary"][0]
    assert row["operation"] == "READ" and row["totals_last_done"]["Throughput MiB/s"] == round(10e9 / 1024 ** 2, 1)
    assert row["totals_last_done"]["IOPS"] == round(10e9 / (4 * 1024 ** 2))
    assert out[0]["started_at"] == "2026-12-17T10:00:00+08:00"
    iops = out[1]["summary"][0]["totals_last_done"]
    assert iops["IOPS"] == 100000 and iops["Throughput MiB/s"] == round(100000 * 4096 / 1024 ** 2, 1)
    fio_row = out[2]["summary"][0]
    assert fio_row["lat"] == {"avg": 1500.0} and fio_row["window"][0].endswith("+08:00")
    from app import perf_report
    rows = perf_report.rows_for(out[2])
    assert rows[0]["tp_last"] and rows[0]["window"] is not None


def test_fio_steady_is_the_median_with_spread():
    assert plansm.fio_steady([4.0, 5.0, 4.5], "read_tp") == {"value": 4.5, "best": 5.0, "n": 3, "spread_pct": 20.0}
    assert plansm.fio_steady([4.0, 5.0], "read_tp")["spread_pct"] is None      # fewer than 3: not confirmed
    assert plansm.fio_steady([], "read_iops")["value"] is None


def test_s3_write_iops_goal_is_accepted():
    clean = plansm.validate({"name": "S3 small", "tool": "elbencho",
                             "goals": [{"protocol": "s3", "area": "write_iops", "target": 20000, "minutes": 5}]}, {})
    assert clean["goals"][0]["area"] == "write_iops"
