"""Every command the app runs on a machine, by a person or by a test (2.1.14).

One JSON line per command in the site's results folder (.command-log.jsonl): time, machine, who or what started it,
the exact command (secrets masked), exit code, time taken and output. The Logs screen reads it.

Who started a command comes from SOURCE, a context variable that the caller sets around its work: a string, or a
function that returns {"source": ..., "stage": {...}} (the workbench uses this so each line carries its protocol, goal
and round). Without it, a command counts as the app's own.
"""
from __future__ import annotations

import contextvars
import json
import re
import shlex
import threading
import time
from pathlib import Path
from typing import Any, Callable

SOURCE: contextvars.ContextVar = contextvars.ContextVar("journal_source", default=None)
MAX_OUT = 16000            # characters of output kept per command (start and end)
MAX_FILE = 20 * 1024 ** 2  # the file rolls over to .command-log.1.jsonl past this size
_lock = threading.Lock()
_seq = 0
_dir: Callable[[], Path | None] = lambda: None   # noqa: E731 - set by the app: the open site's results folder

SUDO_RE = re.compile(r"^sudo -[nS] (?:-p '[^']*' )?bash -c (.+)$", re.S)


def set_dir(fn: Callable[[], Path | None]) -> None:
    global _dir
    _dir = fn


def _path() -> Path | None:
    try:
        d = _dir()
    except Exception:  # noqa: BLE001
        return None
    return Path(d) / ".command-log.jsonl" if d else None


def shown(cmd: str) -> str:
    """The command as a person would type it: the app's sudo wrapper becomes "sudo <command>"."""
    m = SUDO_RE.match(cmd.strip())
    if m:
        try:
            inner = shlex.split(m.group(1))
            if len(inner) == 1:
                return "sudo " + inner[0]
        except ValueError:
            pass
    return cmd


def _clip(text: str) -> str:
    text = text or ""
    if len(text) <= MAX_OUT:
        return text
    half = MAX_OUT // 2
    return text[:half] + f"\n… ({len(text) - MAX_OUT:,} characters left out) …\n" + text[-half:]


def _source(default: str) -> tuple[str, dict]:
    v = SOURCE.get()
    if callable(v):
        try:
            v = v()
        except Exception:  # noqa: BLE001
            v = None
    if isinstance(v, dict):
        return str(v.get("source") or default), dict(v.get("stage") or {})
    return (str(v) if v else default), {}


def start(s: Any, command: str, source: str | None = None, **extra: Any) -> dict:
    """A record for a command that is about to run on session s. Finish it with end()."""
    global _seq
    ctx_src, stage = _source("")
    src = f"{ctx_src} · {source}" if ctx_src and source and source not in ctx_src else (ctx_src or source or "App (automatic)")
    client = getattr(s, "client", {}) or {}
    mask = getattr(s, "mask", None) or (lambda x: x)
    with _lock:
        _seq += 1
        n = _seq
    rec = {"id": f"{int(time.time() * 1000)}-{n}", "t": time.time(), "client": client.get("name", ""),
           "host": client.get("host", ""), "user": client.get("username", ""), "source": src,
           "command": mask(shown(command)), "stage": stage, **{k: v for k, v in extra.items() if v is not None}}
    rec["_t0"] = time.monotonic()
    return rec


def end(rec: dict, rc: int | None, output: str = "", error: str | None = None, mask: Callable | None = None) -> None:
    out = output or ""
    if mask:
        out = mask(out)
    rec = {**rec, "exit": rc, "secs": round(time.monotonic() - rec.pop("_t0", time.monotonic()), 2),
           "output": _clip(out)}
    if error:
        rec["error"] = error
    write(rec)


def note(s: Any, command: str, source: str, output: str = "", rc: int | None = None, **extra: Any) -> None:
    """A command that has no exit code of its own, such as a line typed in a console."""
    rec = start(s, command, source, **extra)
    rec.pop("_t0", None)
    write({**rec, "exit": rc, "secs": None, "output": _clip(output)})


def write(rec: dict) -> None:
    p = _path()
    if p is None:
        return
    line = json.dumps(rec, ensure_ascii=False)
    with _lock:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            if p.exists() and p.stat().st_size > MAX_FILE:
                p.replace(p.with_name(".command-log.1.jsonl"))
            with p.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def read(since: float = 0, client: str = "", limit: int = 500, q: str = "") -> list[dict]:
    """The newest entries (oldest first), at most limit, after since, for one machine or all, matching q."""
    p = _path()
    if p is None:
        return []
    files = [p.with_name(".command-log.1.jsonl"), p]
    rows: list[dict] = []
    for f in files:
        try:
            with f.open(encoding="utf-8") as fh:
                for ln in fh:
                    try:
                        r = json.loads(ln)
                    except ValueError:
                        continue
                    if r.get("t", 0) <= since or (client and r.get("client") != client):
                        continue
                    if q and q.lower() not in (r.get("command", "") + " " + r.get("source", "")).lower():
                        continue
                    rows.append(r)
        except OSError:
            continue
    rows.sort(key=lambda r: r.get("t", 0))
    return rows[-limit:]
