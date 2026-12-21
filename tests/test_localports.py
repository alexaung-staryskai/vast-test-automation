"""2.1.11: localports= (VAST NFS driver) sends a mount's connections out of every data port of a machine."""
import pytest

from app import advisor, localports as lp
from app.config import render_section
from app.elbencho_settings import check
from app.perf_report import _mount_summary

NICS = [{"dev": "eno1", "state": "up", "speed": 1000, "addrs": ["192.0.2.11/24"]},
        {"dev": "ens1f0", "state": "up", "speed": 200000, "addrs": ["10.20.1.11/24"]},
        {"dev": "ens1f1", "state": "up", "speed": 200000, "addrs": ["10.20.2.11/24"]},
        {"dev": "ens2f0", "state": "down", "speed": None, "addrs": []}]


def test_parse_spec_forms():
    assert lp.parse_spec("10.20.1.11~10.20.2.11") == ["10.20.1.11", "10.20.2.11"]
    assert lp.parse_spec("10.20.1.11-10.20.1.13") == ["10.20.1.11", "10.20.1.12", "10.20.1.13"]
    assert lp.parse_spec("ens1f0~ens1f1") == ["ens1f0", "ens1f1"]
    assert lp.parse_spec("") == []
    for bad in ("10.20.1.11,10.20.2.11", "10.20.1.11~~10.20.2.11", "10.20.1.300", "10.20.1.11~10.20.1.11", "a b"):
        with pytest.raises(ValueError):
            lp.parse_spec(bad)


def test_data_ports_and_suggestion():
    ports = lp.data_ports(NICS, "ens1f0", "192.0.2.11")
    assert [p["dev"] for p in ports] == ["ens1f0", "ens1f1"]           # route card first; management and down cards out
    assert lp.suggest(NICS, "ens1f0", "192.0.2.11") == "10.20.1.11~10.20.2.11"
    assert lp.suggest(NICS[:2], "ens1f0") == ""                         # one data port: nothing to suggest


def test_mount_render_adds_each_machines_ports():
    sec = {"options": "proto=tcp,vers=3,nconnect=8", "localports": "on",
           "command": "mount -o ${mount.options} 10.20.0.11:/v /mnt/vast"}
    one = render_section(sec, {"client": {"name": "client-01", "localports": "10.20.1.11~10.20.2.11"}}, "mount")
    two = render_section(sec, {"client": {"name": "client-02", "localports": "10.20.1.12~10.20.2.12"}}, "mount")
    assert "localports=10.20.1.11~10.20.2.11" in one["command"] and "localports=10.20.1.12~10.20.2.12" in two["command"]
    # switch off, or no ports for the machine: the mount stays as it was
    off = render_section({**sec, "localports": "off"}, {"client": {"localports": "10.20.1.11~10.20.2.11"}}, "mount")
    none = render_section(sec, {"client": {"name": "client-03"}}, "mount")
    assert "localports" not in off["command"] and "localports" not in none["command"]


def test_settings_switch_and_report_line():
    assert check("mount", "localports", "ON") == "on"
    with pytest.raises(ValueError):
        check("mount_nfs4", "localports", "maybe")
    assert "every data port of each client (localports)" in _mount_summary("proto=tcp,vers=3,localports=per-client")


def test_tcp_notes():
    assert lp.tcp_notes({"arp_ignore": 1, "arp_announce": 2, "rp_filter": 2}) == []
    notes = lp.tcp_notes({"arp_ignore": 0, "arp_announce": 0, "rp_filter": 1})
    assert len(notes) == 2 and "arp_ignore=1" in notes[0] and "rp_filter=2" in notes[1]


def _advice(lp_on):
    facts = {n: {"vastnfs": "4.0.32", "route": {"dev": "ens1f0", "speed": 200000}, "nics": NICS} for n in ("client-01", "client-02")}
    ctx = {"tool": "elbencho", "goals": [{"protocol": "nfs3", "area": "read_tp", "target": 40, "minutes": 15}], "facts": facts,
           "client_names": list(facts), "cluster": {}, "mount_opts": {"nfs3": "proto=tcp,vers=3,nconnect=8,remoteports=10.20.0.11-10.20.0.18,spread_reads,spread_writes"},
           "localports": {"nfs3": lp_on}, "read_ahead_kb": {"nfs3": 16384}, "vip_count": 8, "clients": 2}
    return [a for a in advisor.advise(ctx) if a["id"] == "nfs3-localports"]


def test_advisor_suggests_localports_for_dual_port_machines():
    sug = _advice(False)
    assert sug and sug[0]["level"] == "change" and "localports" in sug[0]["suggested"]
    assert "about 22 GB/s" in sug[0]["reason"]                           # one 200 Gb port, as measured on real POCs
    assert not _advice(True)


def _envcheck(sec, spec, facts):
    from types import SimpleNamespace
    from app import workbench as wbm
    wb = wbm.Workbench.__new__(wbm.Workbench)
    wb.d = SimpleNamespace(cfg=lambda: {"mount": sec}, ctx_for=lambda x, i: {"client": {"localports": spec}})
    wb.checks, wb.log = [], lambda *a, **k: None
    x = SimpleNamespace(client={"name": "client-01", "host": "192.0.2.11"})
    wb._check_localports("client-01", "nfs3", x, facts, "proto=tcp,vers=3")
    return [(r["status"], r["detail"]) for r in wb.checks]


FACTS = {"vastnfs": "4.0.32", "route": {"dev": "ens1f0", "speed": 200000}, "nics": NICS,
         "sysctl": {"arp_ignore": 1, "arp_announce": 2, "rp_filter": 2}}


def test_environment_check_rows():
    on = {"localports": "on"}
    assert _envcheck(on, "10.20.1.11~10.20.2.11", FACTS)[0][0] == "ok"
    assert _envcheck(on, "10.20.1.11~10.20.9.9", FACTS)[0][0] == "fail"              # an address the machine doesn't have
    assert _envcheck(on, "", FACTS)[0][0] == "warn" and "10.20.1.11~10.20.2.11" in _envcheck(on, "", FACTS)[0][1]
    assert _envcheck(on, "10.20.1.11~10.20.2.11", {**FACTS, "vastnfs": ""})[0][0] == "fail"
    arp = _envcheck(on, "10.20.1.11~10.20.2.11", {**FACTS, "sysctl": {"arp_ignore": 0, "arp_announce": 0, "rp_filter": 2}})
    assert [s for s, _ in arp] == ["ok", "warn"]
    off = _envcheck({"localports": "off"}, "", FACTS)                                # two ports, but the switch is off
    assert off[0][0] == "warn" and "turn on localports" in off[0][1]
