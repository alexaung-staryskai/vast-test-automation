"""2.1.14: the command log - every command run on a machine, typed lines without passwords."""
from types import SimpleNamespace

import pytest

from app import journal


@pytest.fixture(autouse=True)
def _keep_dir():
    old = journal._dir
    yield
    journal._dir = old


def _sess(tmp_path, replay=""):
    journal.set_dir(lambda: tmp_path)
    s = SimpleNamespace(client={"name": "client-01", "host": "192.0.2.11", "username": "demo", "password": "s3cret-pw"},
                        active_proc=None)
    s.mask = lambda x: x.replace("s3cret-pw", "********")
    s.replay = lambda: replay
    return s


def test_a_command_is_logged_with_who_started_it_and_its_result(tmp_path):
    s = _sess(tmp_path)
    tok = journal.SOURCE.set(lambda: {"source": "Test plan: demo · test run", "stage": {"protocol": "NFSv3", "round": 3}})
    try:
        rec = journal.start(s, "sudo -n bash -c 'mount -t nfs -o vers=3 h:/v /mnt/x'")
        journal.end(rec, 0, "mounted with s3cret-pw", mask=s.mask)
    finally:
        journal.SOURCE.reset(tok)
    rows = journal.read()
    assert len(rows) == 1
    r = rows[0]
    assert r["client"] == "client-01" and r["source"] == "Test plan: demo · test run"
    assert r["stage"] == {"protocol": "NFSv3", "round": 3}
    assert r["command"] == "sudo mount -t nfs -o vers=3 h:/v /mnt/x" and r["exit"] == 0 and r["secs"] >= 0
    assert "s3cret-pw" not in r["output"] and "password" not in r
    assert journal.read(client="client-02") == [] and journal.read(q="mount -t")[0]["id"] == r["id"]


def test_typed_lines_are_logged_but_not_at_a_password_prompt(tmp_path):
    from app.ssh import Session
    s = _sess(tmp_path)
    s.typed = Session.typed.__get__(s)
    s.typed("ls -la\r")
    s.replay = lambda: "demo@host:~$ sudo su\r\n[sudo] password for demo: "
    s.typed("hunter2\r")
    s.replay = lambda: "demo@host:~$ "
    s.typed("echo hix\x7f\x7fi there\r")
    cmds = [r["command"] for r in journal.read()]
    assert cmds[0] == "ls -la" and "hunter2" not in " ".join(cmds)
    assert cmds[1].startswith("(typed at a password prompt") and cmds[2] == "echo hi there"
    assert all(r["source"] == "Typed in the console" for r in journal.read())
