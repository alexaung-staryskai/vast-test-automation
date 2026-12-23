"""2.1.26: a runbook never mixes test tools (Alex: the best write came from an elbencho run, the best read from a fio
run, and the runbook showed elbencho steps around a fio command). Each tool gets its own part with its own best write
and read, the tool is named in the summary and every heading, and each goal's commands are checked against the app's
command log."""
from __future__ import annotations

import copy

from app import runbook as rbm
from tests.test_v2119_runbook import ISO, MNT, T0, recorded_run

FIO = ("fio --name=vtb --directory='/mnt/demo-bench/benchmark-test-files/nfs3/fio-${client.name}' --direct=1 "
       "--ioengine=libaio --rw={rw} --bs=1m --iodepth=16 --numjobs=8 --size=8g --time_based --runtime=200 --group_reporting")


def fio_run() -> dict:
    run = copy.deepcopy(recorded_run())
    run.update(run_id="r-fio", plan_name="Demo fio", tool="fio")
    for g, rw, v in zip(run["results"], ("write", "read"), (33.3, 54.2)):
        g.update(command=FIO.replace("{rw}", rw), value=v, best=v + 1, run_id=f"fio-{rw}-3", run_ids=[f"fio-{rw}-1", f"fio-{rw}-2", f"fio-{rw}-3"])
        g.pop("setup", None)
        g.pop("dataset_command", None)
    return run


def items(pairs, rows=()):
    return [(run, g, rbm.facts(run, g, list(rows))) for run, g in pairs]


def test_best_per_goal_keeps_each_tool_apart():
    elb, fio = recorded_run(), fio_run()        # elbencho write 39.7 beats fio 33.3; fio read 54.2 loses to 54.5
    chosen = rbm.best_per_goal([elb, fio])
    assert [(rbm.tool(r), g["area"]) for r, g in chosen] == [("elbencho", "write_tp"), ("elbencho", "read_tp"),
                                                             ("fio", "write_tp"), ("fio", "read_tp")]


def test_a_mixed_runbook_has_one_part_per_tool_and_names_the_tool():
    elb, fio = recorded_run(), fio_run()
    md = rbm.render("R", "demo-site", items(rbm.best_per_goal([elb, fio])), [], "site")
    assert "These runs used 2 test tools (elbencho, fio)" in md
    assert "| Goal | Test tool | Figure |" in md and "| NFSv3 read throughput | fio | 54.2 GB/s |" in md
    p1, p2 = md.index("## Part 1 of 2: the elbencho runs"), md.index("## Part 2 of 2: the fio runs")
    elb_part, fio_part = md[p1:p2], md[p2:]
    assert "## 1. NFSv3 write throughput with elbencho" in elb_part and "## 4. NFSv3 read throughput with fio" in fio_part
    assert "fio --name" not in elb_part and "elbencho" not in fio_part.replace("with fio", "")
    assert "## Clean up when you are done with elbencho" in elb_part and "elbencho --quit" in elb_part
    assert "## Clean up when you are done with fio" in fio_part
    assert "the median of the timed fio runs" in md and "Best single run:** 55.2 GB/s" in fio_part


def test_one_tool_runbook_names_the_tool_and_has_no_parts():
    md = rbm.render("R", "demo-site", items(rbm.best_per_goal([fio_run()])), [], "run")
    assert "Test tool: **fio**" in md and "Part 1" not in md and "elbencho" not in md.lower()
    assert "## 1. NFSv3 write throughput with fio: 33.3 GB/s" in md


def test_a_part_without_a_read_says_so():
    fio = fio_run()
    fio["results"] = fio["results"][:1]
    md = rbm.render("R", "s", items(rbm.best_per_goal([recorded_run(), fio])), [], "site")
    assert "No read goal has been measured with fio on this site" in md


def test_commands_are_checked_against_the_command_log():
    fio = fio_run()
    g = fio["results"][1]
    ok_rows = [{"t": T0, "run_id": "fio-read-2", "client": "demo-client-01", "command": "mountpoint /x && " + g["command"]}]
    f = rbm.facts(fio, g, ok_rows)
    assert f["log_check"]["state"] == "ok"
    assert "it shows fio for this goal" in "\n".join(rbm._goal_md(1, fio, g, f))
    bad_rows = [{"t": T0, "run_id": "fio-read-2", "client": "demo-client-01",
                 "command": "elbencho --hostsfile h -r -t 8 -b 1m /mnt/demo-bench/f{1..4}"}]
    f = rbm.facts(fio, g, bad_rows)
    assert f["log_check"]["state"] == "mismatch"
    text = "\n".join(rbm._goal_md(1, fio, g, f))
    assert "**Check before you run this:** this goal was measured with fio, but the app's command log shows elbencho" in text
    wrong = copy.deepcopy(fio)
    wrong["results"][1]["command"] = recorded_run()["results"][1]["command"]   # an elbencho command on a fio run
    f = rbm.facts(wrong, wrong["results"][1], [])
    assert f["log_check"]["state"] == "mismatch" and "the recorded command runs elbencho" in f["log_check"]["why"]
    f = rbm.facts(fio, g, [])
    assert f["log_check"]["state"] == "none"


def test_missing_advice_points_only_at_a_run_of_the_same_tool():
    fio = fio_run()
    fio["results"] = fio["results"][:1]          # a fio run with a write only
    lines = rbm.missing_lines(fio["results"], [recorded_run(), fio], "fio")
    assert lines == ["This run has no measured read goal, and no run on this site has measured one yet with fio."]
    lines = rbm.missing_lines(fio["results"], [recorded_run(), fio_run(), fio], "fio")
    assert "with fio: export that run's runbook" in lines[0] and "Demo fio" in lines[0]


def test_tool_of():
    assert rbm.tool_of("mountpoint /m && mkdir -p '/m/x/fio-c1' && fio --name=vtb --rw=read") == "fio"
    assert rbm.tool_of("elbencho --hostsfile h -w /m/f1") == "elbencho"
    assert rbm.tool_of("elbencho --service --port 1611") is None
    assert rbm.tool_of("cd /mnt/v/vperfcheck && ./vperfcheck.sh --test file-read-bw") == "vperfcheck"
    assert rbm.tool_of(f"sudo mount -t nfs -o vers=3 192.0.2.1:/v {MNT}") is None
    assert ISO
