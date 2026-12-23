"""2.1.25: vperfcheck as a test plan's third tool (Alex's request). Plan validation, the run (with fake SSH: each goal is
one vperfcheck run of its profile, NFS mounted and restored), "not ready" before anything runs, Stop, the runbook and
the parameter table of a vperfcheck command."""
from __future__ import annotations

import asyncio

import pytest

from app import cmdhelp as ch
from app import plans as plansm
from app import runbook as rbm
from tests.test_plans_fio import FakeWB, Fakes, FastRunner, plan_raw


def vpc_raw(**over):
    raw = plan_raw(tool="vperfcheck", steps={"env_check": False, "vperfcheck": True},
                   goals=[{"protocol": "nfs3", "area": "read_tp", "target": 20, "minutes": 2},
                          {"protocol": "nfs3", "area": "write_tp", "target": 30, "minutes": 1},
                          {"protocol": "s3", "area": "read_iops", "target": 1000, "minutes": 1}])
    raw.update(over)
    return raw


def test_vperfcheck_is_a_tool_and_turns_the_separate_health_check_off():
    p = plansm.validate(vpc_raw())
    assert p["tool"] == "vperfcheck" and p["steps"]["vperfcheck"] is False
    assert [plansm.vpc_profile(g["protocol"], g["area"]) for g in p["goals"]] == ["file-read-bw", "file-write-bw", "s3-read-iops"]
    assert plansm.vpc_profile("nfs4", "write_iops") == "file-write-iops" and plansm.vpc_profile("s3", "write_iops") is None


def test_a_goal_without_a_profile_is_refused():
    with pytest.raises(ValueError, match="vperfcheck has no profile for S3 write IOPS"):
        plansm.validate(vpc_raw(goals=[{"protocol": "s3", "area": "write_iops", "target": 1, "minutes": 1}]))


class VpcFakes(Fakes):
    """vperfcheck runs that end with a summary row for their profile."""

    def __init__(self, install=(True, "2.4.0, already installed"), secs=0.2):
        super().__init__(secs)
        self.install = install
        self.vpc_calls = []

    async def vpc_install(self, coord, install, mp):
        self.install_args = (install, mp)
        return self.install

    async def vpc_goal(self, coord, hosts, mode, folder, profile, tm, prep, install=None, mp=None, opts=None):
        self.vpc_calls.append((mode, folder, profile, tm, prep, install, mp))
        self.n += 1
        rid = f"run{self.n}-vperfcheck"
        run = {"run_id": rid, "group": "vperfcheck", "status": "running", "clients": []}
        self.runs[rid] = run

        async def finish():
            await asyncio.sleep(self.secs)
            if run["status"] != "running":
                return
            tot = {"Throughput MiB/s": 30e9 / 1048576, "IOPS": 50000.0} if profile.endswith("bw") else {"IOPS": 123456.0}
            run["summary"] = [{"profile": "prep", "operation": "WRITE", "totals_last_done": {"Throughput MiB/s": 1.0}},
                              {"profile": profile, "operation": "READ", "threads": 32.0, "block_size": 1048576.0,
                               "totals_last_done": tot, "lat": {"avg": 900.0, "p99": 2000.0}}]
            run["vperfcheck"] = {"command": f"cd /mnt/v/vperfcheck && ./vperfcheck.sh --dir {folder} --test {profile}"}
            run["clients"] = [{"client": "c1", "status": "ok", "commands": []}]
            run["status"] = "done"
        asyncio.get_event_loop().create_task(finish())
        return run


def runner(tmp_path, fakes, wb):
    store = plansm.PlanStore(tmp_path)
    deps = {"wb": lambda: wb, "store": lambda: store, "start_group": fakes.start_group, "runs": lambda: fakes.runs,
            "sessions_for": lambda names: (fakes.sessions, []), "stop_run": fakes.stop_run,
            "vperfcheck": fakes.vperfcheck, "stop_vperfcheck": fakes.stop_vperfcheck,
            "vpc_goal": fakes.vpc_goal, "vpc_install": fakes.vpc_install, "vpc_trust": fakes.vpc_trust,
            "vpc_mount_point": lambda: "/mnt/demo-tnt-01_vperf", "vpc_export": lambda: "/demo-view"}
    return FastRunner(deps), store


async def _run(r, plan, stop_after=None):
    r.start(plan)
    if stop_after is not None:
        await asyncio.sleep(stop_after)
        await r.stop()
    await r.task
    return r.view()


def test_each_goal_is_one_vperfcheck_run_and_the_clients_are_restored(tmp_path):
    fk, wb = VpcFakes(), FakeWB()
    r, store = runner(tmp_path, fk, wb)
    plan = store.upsert(plansm.validate(vpc_raw()))
    run = asyncio.run(_run(r, plan))
    assert run["status"] == "done", run.get("error")
    res = {x["area"] + "/" + x["protocol"]: x for x in run["results"]}
    assert res["read_tp/nfs3"]["value"] == 30.0 and res["read_tp/nfs3"]["reached"] is True
    assert res["write_tp/nfs3"]["value"] == 30.0 and res["read_iops/s3"]["value"] == 123456
    assert all(x["steady_rounds"] == 1 and x["best"] is None and x["profile"] for x in run["results"])
    assert res["read_tp/nfs3"]["settings"] == {"threads": 32, "block": "1m"}
    # write before read (VAST's order), the first goal of each protocol lays the files out, the next reuses them
    assert [(c[2], c[4]) for c in fk.vpc_calls] == [("file-write-bw", "auto"), ("file-read-bw", "keep"), ("s3-read-iops", "auto")]
    assert fk.vpc_calls[0][3] == "60s" and fk.vpc_calls[1][3] == "120s"     # the goal's minutes as vperfcheck's --time
    assert fk.vpc_calls[0][1] == "/mnt/demo-tnt-01_vperf/benchmark-test-files/nfs3/vperfcheck" and fk.vpc_calls[2][1] == ""
    # 2.1.26: one mount point of its own, vperfcheck installed under it, S3 uses the same mount for vperfcheck itself
    assert {c[5] for c in fk.vpc_calls} == {"/mnt/demo-tnt-01_vperf/vperfcheck"} and fk.vpc_calls[2][6] == "/mnt/demo-tnt-01_vperf"
    assert wb.calls.count("mount nfs3") == 1 and wb.settings["protocols"]["nfs3"]["path"] == "/mnt/demo-tnt-01_vperf"
    assert "restore" in wb.calls and not wb.ledger
    st = {x["key"]: x["status"] for x in run["steps"]}
    assert [x["key"] for x in run["steps"]] == ["vpc_folder", "vpc_check", "vpc_mount", "vpc_install", "vpc_trust",
                                                 "goals", "vpc_cleanup"]
    assert all(v == "ok" for v in st.values()) and run["vpc_mount_point"] == "/mnt/demo-tnt-01_vperf"
    assert any(g[0]["id"] == "vperfcheck-cleanup" for g in fk.groups)     # the NFS test files are deleted
    assert run["ignored_settings"] == plansm.VPC_IGNORES
    assert not any(s["key"] == "vperfcheck" for s in run["steps"])


def test_a_failed_install_stops_before_the_goals_and_puts_the_machines_back(tmp_path):
    fk, wb = VpcFakes(install=(False, "neither c1 nor this computer could download vperfcheck")), FakeWB()
    r, store = runner(tmp_path, fk, wb)
    run = asyncio.run(_run(r, store.upsert(plansm.validate(vpc_raw()))))
    assert run["status"] == "failed" and "could download vperfcheck" in run["error"]
    st = {x["key"]: x["status"] for x in run["steps"]}
    assert st["vpc_mount"] == "ok" and st["vpc_install"] == "failed" and st["vpc_trust"] == "skipped"
    assert st["vpc_cleanup"] == "ok" and "restore" in wb.calls and not wb.ledger     # unmounted, folder removed
    assert all(r["status"] == "skipped" and r.get("not_started") for r in run["results"])
    assert not fk.vpc_calls


def test_a_folder_holding_other_files_stops_and_changes_nothing(tmp_path):
    class WB(FakeWB):
        async def _run(self, s, cmd, display=None, **kw):
            return 0, "FILES"
    fk, wb = VpcFakes(), WB()
    r, store = runner(tmp_path, fk, wb)
    run = asyncio.run(_run(r, store.upsert(plansm.validate(vpc_raw()))))
    assert run["status"] == "failed" and "holds other files" in run["error"]
    assert "mount nfs3" not in wb.calls and not fk.vpc_calls


def test_the_mount_point_is_the_tenant_name_with_vperf():
    assert plansm.vpc_mount_point("demo-tnt-01") == "/mnt/demo-tnt-01_vperf"
    assert plansm.vpc_mount_point("Demo Tnt/01") == "/mnt/Demo-Tnt-01_vperf"
    assert plansm.vpc_mount_point("") == "/mnt/vast_vperf"


def test_vperfcheck_options_are_checked_when_the_plan_is_saved():
    p = plansm.validate(vpc_raw(settings={**plan_raw()["settings"], "vperfcheck": {"prep": "size", "prep_size": "100g",
                                                                                   "threads": "16", "block": "1m"}}))
    assert p["settings"]["vperfcheck"] == {"prep": "size", "prep_size": "100g", "threads": "16", "block": "1m",
                                           "iodepth": "", "extra": ""}
    with pytest.raises(ValueError, match="Extra elbencho options"):
        plansm.validate(vpc_raw(settings={**plan_raw()["settings"], "vperfcheck": {"extra": "--x; rm -rf /"}}))


def test_stop_during_a_goal_stops_vperfcheck_and_restores(tmp_path):
    fk, wb = VpcFakes(secs=5), FakeWB()
    r, store = runner(tmp_path, fk, wb)
    run = asyncio.run(_run(r, store.upsert(plansm.validate(vpc_raw())), stop_after=0.4))
    assert run["status"] == "stopped" and fk.vpc_stopped == ["s1"]
    assert "restore" in wb.calls and not wb.ledger


def test_runbook_runs_vperfcheck_by_hand_on_its_own():
    rec = ("cd /mnt/v/vperfcheck && . ~/.vast-test-bench/vperfcheck-s3.env && rm -f ~/.vast-test-bench/vperfcheck-s3.env && "
           "./vperfcheck.sh --dir s3://demo-bucket/vperfcheck/ --test s3-read-bw --time 60s --verbose "
           "--resdir /mnt/v/vperfcheck/results/vtb-1 --stop 192.0.2.11 192.0.2.12 -- --nolive")
    hand = rbm.vpc_hand_command(rec)
    assert "vperfcheck-s3.env" not in hand and "--dir s3://demo-bucket/vperfcheck/ --prep auto --test" in hand
    rows = ch.explain(hand)
    names = [x[0] for x in rows]
    assert names[:3] == ["cd", "./vperfcheck.sh", "--dir"] and ("--prep", "auto") == next(x[:2] for x in rows if x[0] == "--prep")
    assert ("machines", "192.0.2.11 192.0.2.12") == next(x[:2] for x in rows if x[0] == "machines")
    assert next(x for x in rows if x[0] == "--")[1] == "--nolive"
    assert all(x[2] != ch.UNKNOWN for x in rows)


def test_runbook_section_for_a_vperfcheck_goal():
    from tests.test_v2119_runbook import recorded_run
    run = recorded_run()
    run["tool"] = "vperfcheck"
    g = run["results"][1]
    g.update(profile="file-read-bw", command="cd /mnt/v/vperfcheck && ./vperfcheck.sh --dir /mnt/demo-bench/benchmark-test-files/nfs3/vperfcheck "
                                             "--test file-read-bw --time 60s --resdir /mnt/v/r/1 --stop 192.0.2.11 -- --nolive")
    g.pop("setup", None)
    g.pop("dataset_command", None)
    md = rbm.render("R", "s", [(run, g, rbm.facts(run, g, []))], [], "run")
    assert "Check that vperfcheck is ready" in md and "Run vperfcheck (on demo-client-01)" in md and "--prep auto" in md
    assert "sudo mkdir -p /mnt/demo-bench/benchmark-test-files/nfs3/vperfcheck" in md
    assert "elbencho --service" not in md and "Write the files the reads use" not in md
    assert "one vperfcheck run of VAST's `file-read-bw` profile" in md
