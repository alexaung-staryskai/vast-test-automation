"""2.1.14: --blockvarpct on every write (auto mode too), the mount command in the run log, a warning when localports
is off on machines with two or more data ports."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))

from app import workbench as wbm  # noqa: E402
from test_tuning import _bench, _facts  # noqa: E402

DS = {"files": 16, "size_g": 10, "bytes": 160 * 1024 ** 3}


def test_auto_writes_carry_blockvarpct_100_and_reads_do_not():
    wb = _bench(facts={"c1": {**_facts(), "flags": ["timelimit", "blockvarpct"]}})
    wb.settings["port"] = 1619
    cfg = wb._start_cfg("nfs3", "write_tp")
    _, w = wb._cmd("nfs3", "write_tp", cfg, DS, 60, None)
    _, d = wb._cmd("nfs3", "dataset", cfg, DS, None, None)
    _, r = wb._cmd("nfs3", "read_tp", cfg, DS, 60, None)
    assert "--blockvarpct 100" in w and "--blockvarpct 100" in d and "--blockvarpct" not in r


def test_old_elbencho_without_blockvarpct_is_said_once():
    wb = _bench(facts={"c1": {**_facts(), "flags": ["timelimit"]}})
    wb.settings["port"] = 1619
    cfg = wb._start_cfg("nfs3", "write_tp")
    for _ in range(3):
        _, w = wb._cmd("nfs3", "write_tp", cfg, DS, 60, None)
    assert "--blockvarpct" not in w
    assert sum("does not list --blockvarpct" in e["msg"] for e in wb.events) == 1


def test_localports_off_with_two_data_ports_is_a_warning():
    nics = [{"dev": "eno1", "state": "up", "addrs": ["192.0.2.11/24"], "speed": 1000},
            {"dev": "ens1f0", "state": "up", "addrs": ["10.20.1.1/16"], "speed": 200000},
            {"dev": "ens1f1", "state": "up", "addrs": ["10.20.2.1/16"], "speed": 200000}]
    wb = _bench(facts={"c1": {**_facts(), "nics": nics, "route": {"dev": "ens1f0", "speed": 200000}}})
    wb.d.cfg = lambda: {"mount": {"options": "vers=3"}}
    asyncio.run(wb._auto_localports("nfs3", [SimpleNamespace(client={"name": "c1"})]))
    msgs = [e["msg"] for e in wb.events if e["lvl"] == "warn"]
    assert any("localports is off" in m and "c1" in m for m in msgs), msgs


def test_mount_command_goes_to_the_run_log():
    wb = _bench(facts={"c1": _facts()})
    wb.settings["protocols"]["nfs3"]["path"] = "/mnt/vast-bench-nfs3"
    wb.settings["protocols"]["nfs3"]["read_ahead_kb"] = 16384
    wb._mount = lambda p, x, i: {"command": "mount -t nfs -o vers=3,localports=10.20.1.1~10.20.2.1 h:/v /mnt/x"}
    ran = []

    async def must(x, cmd, what, **k):
        ran.append(cmd)
        return "h:/v nfs rw" if cmd.startswith("findmnt") else ""

    async def run(x, cmd, **k):
        return 0, "128"
    wb._must, wb._run, wb._add = must, run, lambda **k: None

    async def nolp(p, s):
        return None
    wb._auto_localports = nolp
    asyncio.run(wb._prepare_nfs("nfs3", [SimpleNamespace(client={"name": "c1", "host": "h1"})]))
    assert any(e["msg"] == "c1 · mount: mount -t nfs -o vers=3,localports=10.20.1.1~10.20.2.1 h:/v /mnt/x"
               for e in wb.events)
