"""2.1.7: a plan run must not show as running once its flow is gone.

Reported on 2.1.6: the plan screen showed "Running..." with no test running. The screens read the run state once
when they open and never again, so a run that ended (for example after its clean-up) kept the screen in "running"
until it was reloaded. The screens now follow the run; and the server never reports a run as running when its flow
has ended."""
from __future__ import annotations

import asyncio

from app import plans as plansm


def test_run_without_a_flow_reads_as_failed():
    r = plansm.PlanRunner({})
    r.run = {"run_id": "r1", "plan_id": "p1", "status": "running", "finished": None, "error": "",
             "steps": [{"key": "goals", "status": "running"}],
             "results": [{"status": "running"}, {"status": "pending"}], "log": []}
    v = r.view()
    assert v["status"] == "failed" and v["finished"] and "ended without a result" in v["error"]
    assert [x["status"] for x in v["results"]] == ["failed", "skipped"] and v["steps"][0]["status"] == "failed"


def test_a_live_flow_still_reads_as_running():
    async def go():
        r = plansm.PlanRunner({})
        r.run = {"run_id": "r1", "plan_id": "p1", "status": "running", "steps": [], "results": [], "log": []}
        r.task = asyncio.create_task(asyncio.sleep(0.2))
        v = r.view()
        await r.task
        return v
    assert asyncio.run(go())["status"] == "running"
