"""Tests for the 2.1.2 changes: progress of the read-only checks, and Live run showing only the goal the
workbench is on as running (the others wait).
Run: .venv/bin/python -m pytest tests/test_v212.py"""
from __future__ import annotations

from types import SimpleNamespace

from app import plans as plansm
from app import workbench as wbm


def bare_wb():
    wb = object.__new__(wbm.Workbench)
    wb.progress = {}
    return wb


def test_progress_counts_steps_and_machines():
    wb = bare_wb()
    pr = wb._prog_start("env", ["client-01", "client-02"], 3, "Reading the machines (0 of 2 done)")
    assert pr["done"] == 0 and pr["total"] == 3 and pr["finished"] is None
    assert pr["machines"] == {"client-01": "waiting", "client-02": "waiting"}
    wb._prog("env", machine="client-01", state="running")
    assert pr["machines"]["client-01"] == "running"
    wb._prog("env", step="Reading the machines (1 of 2 done)", done=1, machine="client-01", state="fail")
    wb._prog("env", machine="client-01", state="ok")          # a result never gets better again
    assert pr["machines"]["client-01"] == "fail" and pr["done"] == 1 and "1 of 2" in pr["step"]
    wb._prog("env", done=5)                                    # never past the total
    assert pr["done"] == 3
    wb._prog("env", machine="someone-else", state="ok")         # only machines of this check
    assert "someone-else" not in pr["machines"]
    wb._prog_end("env")
    assert pr["finished"] and pr["done"] == pr["total"] and pr["step"] == ""
    assert pr["machines"] == {"client-01": "fail", "client-02": "skipped"}


def test_progress_of_an_unknown_check_is_ignored():
    wb = bare_wb()
    wb._prog("path", step="x", done=1)
    wb._prog_end("path")
    assert wb.progress == {}


def runner_with(goals):
    r = plansm.PlanRunner({})
    r.run = {"results": [{"protocol": p, "area": a, "target": 1.0, "status": "pending"} for p, a in goals]}
    return r


def test_only_the_goal_the_workbench_is_on_runs():
    r = runner_with([("nfs3", "write_tp"), ("nfs3", "read_tp"), ("nfs4", "read_tp")])
    wb = SimpleNamespace(stage={"proto": "nfs3", "area": "write_tp"}, results={}, rounds=[])
    r._collect(wb)
    assert [g["status"] for g in r.run["results"]] == ["running", "pending", "pending"]
    # the workbench moves on: the goal it left with a result is done, the next one runs
    wb.stage = {"proto": "nfs3", "area": "read_tp"}
    wb.results = {"nfs3": {"write_tp": {"best": {"value": 9.0}, "kept": {"cfg": {}}}}}
    r._collect(wb)
    assert [g["status"] for g in r.run["results"]] == ["done", "running", "pending"]
    # a goal left without any result goes back to waiting (it may be skipped at the end)
    wb.stage = {"proto": "nfs4", "area": "read_tp"}
    r._collect(wb)
    assert [g["status"] for g in r.run["results"]] == ["done", "pending", "running"]


def test_between_goals_nothing_changes():
    r = runner_with([("nfs3", "write_tp"), ("nfs3", "read_tp")])
    r.run["results"][0]["status"] = "running"
    r._collect(SimpleNamespace(stage={}, results={}, rounds=[]))     # no stage yet (cool-down, preparing)
    assert [g["status"] for g in r.run["results"]] == ["running", "pending"]
