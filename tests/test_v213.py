"""2.1.3: checks run as server jobs, so a page that reloads or leaves does not stop them; the idle console
close waits while a test runs."""
import asyncio
import json
import time

from app.jobs import Jobs, line
from app.ssh import SessionManager


async def _steps(n, delay=0.01, fail_at=None):
    yield line({"t": "start"})
    for i in range(n):
        await asyncio.sleep(delay)
        if fail_at == i:
            raise RuntimeError("lost the machine")
        yield line({"t": "step", "step": i, "status": "ok"})
    yield line({"t": "done", "ok": True})


def test_job_keeps_running_when_the_page_stops_reading():
    async def go():
        jobs = Jobs()
        job = jobs.start("vperfcheck", "Pre-check", _steps(5))
        f = job.follow()
        first = json.loads(await f.__anext__())
        await f.aclose()                      # the page reloaded: it stops reading after the first line
        assert first["t"] == "job" and first["id"] == job.id
        assert jobs.running("vperfcheck") == [job]
        await job.task
        assert job.done and job.ok is True and len(jobs.running()) == 0
        # a page that comes back reads every line from the start
        got = [json.loads(x) async for x in job.follow()]
        assert [g["t"] for g in got] == ["job", "start"] + ["step"] * 5 + ["done"]
        assert jobs.list("vperfcheck")[0]["id"] == job.id and jobs.list("other") == []
    asyncio.run(go())


def test_two_pages_follow_the_same_job_live():
    async def go():
        jobs = Jobs()
        job = jobs.start("vperfcheck", "Set up SSH trust", _steps(3, delay=0.02))
        a, b = await asyncio.gather(_read(job), _read(job))
        assert a == b and a[-1]["t"] == "done"
        late = [json.loads(x) async for x in job.follow(start=2)]
        assert late == a[2:]
    asyncio.run(go())


async def _read(job):
    return [json.loads(x) async for x in job.follow()]


def test_a_job_that_breaks_ends_as_failed():
    async def go():
        jobs = Jobs()
        job = jobs.start("vperfcheck", "Pre-check", _steps(4, fail_at=1))
        got = await _read(job)
        assert got[-1] == {"t": "done", "ok": False} and job.ok is False
        assert any(g.get("status") == "failed" and "lost the machine" in g.get("detail", "") for g in got)
    asyncio.run(go())


def test_old_finished_jobs_are_dropped():
    async def go():
        jobs = Jobs()
        for _ in range(25):
            await jobs.start("vperfcheck", "Pre-check", _steps(0)).task
        assert len(jobs.jobs) <= 21
    asyncio.run(go())


class _S:
    def __init__(self, label):
        self.id = self.label = label
        self.viewers, self.busy, self.last_seen = set(), False, time.monotonic() - 7200


def test_idle_console_close_waits_while_a_test_runs(monkeypatch):
    import app.main as m

    closed = []

    async def remove(sid):
        closed.append(sid)
        sm.sessions.pop(sid, None)

    sm = SessionManager.__new__(SessionManager)
    sm.sessions = {"a": _S("a")}
    sm.remove = remove
    monkeypatch.setattr(m.state, "site", object(), raising=False)
    monkeypatch.setattr(m.state, "cfg", {"ssh": {"idle_close_minutes": 60}}, raising=False)
    monkeypatch.setattr(m.state, "sessions", sm, raising=False)
    monkeypatch.setattr(m, "_path_check_running", lambda: False)
    monkeypatch.setattr(m, "_restart_blockers", lambda: ["A test plan is running"])
    assert asyncio.run(m._reap_idle_once()) == [] and closed == []      # a plan runs: the console stays
    monkeypatch.setattr(m, "_restart_blockers", lambda: [])
    assert asyncio.run(m._reap_idle_once()) == ["a"] and closed == ["a"]  # nothing runs: idle one is closed
