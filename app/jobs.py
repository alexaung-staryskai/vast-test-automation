"""Background jobs for the checks the page shows step by step (NDJSON lines).

The work runs as a task on the server, so a page refresh or leaving the screen does not stop it half-way.
The page that started a job reads its lines as they come; a page opened later can follow the same job again,
from its first line, while it runs or for a while after it ends."""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections import OrderedDict
from typing import AsyncIterator

KEEP = 20          # finished jobs kept for pages that come back


def line(obj: dict) -> bytes:
    return (json.dumps(obj) + "\n").encode()


class Job:
    def __init__(self, kind: str, title: str, meta: dict | None = None) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.kind, self.title, self.meta = kind, title, dict(meta or {})
        self.lines: list[bytes] = []
        self.done = False
        self.ok: bool | None = None
        self.started, self.ended = time.time(), None
        self._changed = asyncio.Event()
        self.task: asyncio.Task | None = None

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "meta": self.meta, "running": not self.done,
                "ok": self.ok, "started": self.started, "ended": self.ended, "lines": len(self.lines)}

    def _wake(self) -> None:
        ev, self._changed = self._changed, asyncio.Event()
        ev.set()

    def add(self, chunk: bytes | str) -> None:
        b = chunk if isinstance(chunk, bytes) else str(chunk).encode()
        self.lines.append(b)
        try:
            d = json.loads(b)
            if isinstance(d, dict) and d.get("t") == "done":
                self.ok = bool(d.get("ok"))
        except ValueError:
            pass
        self._wake()

    async def _pump(self, gen: AsyncIterator[bytes]) -> None:
        try:
            async for chunk in gen:
                self.add(chunk)
        except asyncio.CancelledError:
            self.add(line({"t": "step", "step": "_stopped", "label": "Stopped", "status": "failed",
                           "detail": "The app stopped this check before it finished."}))
            self.add(line({"t": "done", "ok": False}))
            raise
        except Exception as e:  # noqa: BLE001 - shown to the page as a failed step
            self.add(line({"t": "step", "step": "_error", "label": "Could not finish", "status": "failed",
                           "detail": f"{type(e).__name__}: {e}"}))
            self.add(line({"t": "done", "ok": False}))
        finally:
            self.done, self.ended = True, time.time()
            self._wake()

    async def follow(self, start: int = 0) -> AsyncIterator[bytes]:
        """Every line from `start`, then the new ones as they come, until the job ends. A page that goes away
        only stops following; the job goes on."""
        i = max(0, start)
        while True:
            while i < len(self.lines):
                yield self.lines[i]
                i += 1
            if self.done:
                return
            ev = self._changed
            await ev.wait()


class Jobs:
    def __init__(self) -> None:
        self.jobs: OrderedDict[str, Job] = OrderedDict()

    def start(self, kind: str, title: str, gen: AsyncIterator[bytes], meta: dict | None = None) -> Job:
        job = Job(kind, title, meta)
        job.add(line({"t": "job", "id": job.id, "kind": kind, "title": title}))
        self.jobs[job.id] = job
        job.task = asyncio.create_task(job._pump(gen))
        done = [j for j in self.jobs.values() if j.done]
        for j in done[:max(0, len(done) - KEEP)]:
            self.jobs.pop(j.id, None)
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def list(self, kind: str | None = None) -> list[dict]:
        return [j.view() for j in reversed(self.jobs.values()) if kind is None or j.kind == kind]

    def running(self, kind: str | None = None) -> list[Job]:
        return [j for j in self.jobs.values() if not j.done and (kind is None or j.kind == kind)]
