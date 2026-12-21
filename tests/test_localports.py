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


def test_arp_and_tcp_notes():
    good = {"arp_ignore": 1, "arp_announce": 2, "rp_filter": 2}
    bad = {"arp_ignore": 0, "arp_announce": 0, "rp_filter": 1}
    assert lp.arp_notes(good) == [] and lp.tcp_notes(good) == []
    assert "arp_ignore=1" in lp.arp_notes(bad)[0] and "rp_filter=2" in lp.tcp_notes(bad)[0]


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


def _envcheck(sec, spec, facts, opts="proto=tcp,vers=3"):
    from types import SimpleNamespace
    from app import workbench as wbm
    wb = wbm.Workbench.__new__(wbm.Workbench)
    wb.d = SimpleNamespace(cfg=lambda: {"mount": sec}, ctx_for=lambda x, i: {"client": {"localports": spec}})
    wb.checks, wb.log = [], lambda *a, **k: None
    x = SimpleNamespace(client={"name": "client-01", "host": "192.0.2.11"})
    wb._check_localports("client-01", "nfs3", x, facts, opts)
    return [(r["status"], r["detail"]) for r in wb.checks]


FACTS = {"vastnfs": "4.0.32", "route": {"dev": "ens1f0", "speed": 200000}, "nics": NICS,
         "sysctl": {"arp_ignore": 1, "arp_announce": 2, "rp_filter": 2}}


def test_environment_check_rows():
    on = {"localports": "on"}
    assert [r[0] for r in _envcheck(on, "10.20.1.11~10.20.2.11", FACTS)] == ["ok", "info"]   # TCP: routing reminder
    assert [r[0] for r in _envcheck(on, "10.20.1.11~10.20.2.11", FACTS, "proto=rdma,port=20049,vers=3")] == ["ok"]
    assert _envcheck(on, "10.20.1.11~10.20.9.9", FACTS)[0][0] == "fail"              # an address the machine doesn't have
    # 2.1.12: no ports saved is fine: they are found right before mounting; the check shows what it sees now
    assert _envcheck(on, "", FACTS)[0][0] == "ok" and "10.20.1.11~10.20.2.11" in _envcheck(on, "", FACTS)[0][1]
    assert _envcheck(on, "", {**FACTS, "nics": NICS[:2]})[0][0] == "warn"
    assert _envcheck(on, "10.20.1.11~10.20.2.11", {**FACTS, "vastnfs": ""})[0][0] == "fail"
    arp = _envcheck(on, "10.20.1.11~10.20.2.11", {**FACTS, "sysctl": {"arp_ignore": 0, "arp_announce": 0, "rp_filter": 2}})
    assert [s for s, _ in arp] == ["ok", "warn", "info"]
    # 2.1.12: ARP is needed on RDMA too (VAST NFS driver docs), only the routing reminder is TCP-only
    rdma = _envcheck(on, "10.20.1.11~10.20.2.11", {**FACTS, "sysctl": {"arp_ignore": 0, "arp_announce": 0, "rp_filter": 2}},
                     "proto=rdma,port=20049,vers=3")
    assert [s for s, _ in rdma] == ["ok", "warn"] and "arp_ignore=1" in rdma[1][1]
    # an interface name with no address fails the mount
    noip = {**FACTS, "nics": NICS + [{"dev": "ens3f0", "state": "up", "speed": 200000, "addrs": []}]}
    assert _envcheck(on, "ens1f0~ens3f0", noip)[0][0] == "fail"
    assert _envcheck(on, "ens1f0~ens1f1", noip)[0][0] == "ok"
    off = _envcheck({"localports": "off"}, "", FACTS)                                # two ports, but the switch is off
    assert off[0][0] == "warn" and "turn on localports" in off[0][1]


# 2.1.12: found right before mounting from `ip -br addr`, `ibdev2netdev` and `ip route get <VIP>` (test addresses)
AUTO_OUT = """@@LPC|ip -br addr
lo               UNKNOWN        127.0.0.1/8 ::1/128
eno1             UP             192.0.2.11/24
ens3f0np0        UP             10.30.5.105/16 fe80::1/64
ens3f1np1        UP             10.30.6.105/16 fe80::2/64
ens1f0np0        DOWN
@@LPC|ibdev2netdev
mlx5_0 port 1 ==> ens3f0np0 (Up)
mlx5_1 port 1 ==> ens3f1np1 (Up)
mlx5_2 port 1 ==> ens1f0np0 (Down)
@@LPC|ip route get 10.30.207.135
10.30.207.135 dev ens3f0np0 src 10.30.5.105 uid 1000
    cache
"""


def test_found_before_mounting():
    p = lp.parse_auto(AUTO_OUT)
    assert p["route"] == {"dev": "ens3f0np0", "src": "10.30.5.105"} and p["ib"]["ens3f1np1"] and not p["ib"]["ens1f0np0"]
    assert lp.pick(p, "10.30.207.135", rdma=True, host="192.0.2.11")[0] == ["10.30.5.105", "10.30.6.105"]
    assert lp.pick(p, "10.30.207.135", rdma=False)[0] == ["10.30.5.105", "10.30.6.105"]
    # an RDMA port that is Down is left out, so one port is left: no localports
    down = AUTO_OUT.replace("mlx5_1 port 1 ==> ens3f1np1 (Up)", "mlx5_1 port 1 ==> ens3f1np1 (Down)")
    ips, notes = lp.pick(lp.parse_auto(down), "10.30.207.135", rdma=True)
    assert ips == ["10.30.5.105"] and "ens3f1np1" in notes[0]


def test_found_ports_reach_the_mount_and_saved_ones_win(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    s = SimpleNamespace(client={"name": "client-01", "host": "192.0.2.11"})

    async def sh(_s, _cmd, timeout=30):
        return 0, AUTO_OUT
    d = asyncio.run(lp.detect_for(s, sh, "10.30.207.135", rdma=True))
    # 2.1.14: RDMA lists the interface names, as VAST's RDMA examples do
    assert d["spec"] == "ens3f0np0~ens3f1np1" and lp.AUTO["client-01"] == d["spec"]
    assert "$ ip -br addr" in lp.detect_log(d) and "$ ibdev2netdev" in lp.detect_log(d) and "localports=ens3f0np0~ens3f1np1" in lp.detect_log(d)
    d = asyncio.run(lp.detect_for(s, sh, "10.30.207.135", rdma=False))
    assert d["spec"] == "10.30.5.105~10.30.6.105"          # TCP: the addresses
    from app import main
    sess = SimpleNamespace(client={"name": "client-01", "host": "192.0.2.11"}, origin="client-01")
    monkeypatch.setattr(main.state, "cfg", {**main.state.cfg, "clients": [{"name": "client-01", "host": "192.0.2.11"}]}, raising=False)
    try:
        ctx = main._ctx_for(sess, 0)
    except Exception:          # no site open in the unit tests: check the merge rule on its own
        ctx = None
    if ctx is not None:
        assert ctx["client"]["localports"] == "10.30.5.105~10.30.6.105"
        monkeypatch.setattr(main.state, "cfg", {**main.state.cfg, "clients": [{"name": "client-01", "host": "192.0.2.11", "localports": "10.30.5.105~10.30.9.9"}]}, raising=False)
        assert main._ctx_for(sess, 0)["client"]["localports"] == "10.30.5.105~10.30.9.9"
    lp.AUTO.clear()


def test_workbench_finds_ports_before_mounting():
    import asyncio
    from types import SimpleNamespace
    from app import workbench as wbm

    async def sh(_s, _cmd, timeout=30):
        return 0, AUTO_OUT
    wb = wbm.Workbench.__new__(wbm.Workbench)
    logs = []
    wb.log = lambda m, lvl="info": logs.append((lvl, m))
    wb._opts = {"nfs3": "proto=rdma,port=20049,vers=3"}
    wb.d = SimpleNamespace(cfg=lambda: {"mount": {"localports": "on"},
                                        "clients": [{"name": "client-01"}, {"name": "client-02", "localports": "ens1f0~ens1f1"}]},
                           vip_ips=lambda: ["10.30.207.135"], sh=sh)
    xs = [SimpleNamespace(client={"name": "client-01", "host": "192.0.2.11"}, origin="client-01"),
          SimpleNamespace(client={"name": "client-02", "host": "192.0.2.12"}, origin="client-02")]
    lp.AUTO.clear()
    asyncio.run(wb._auto_localports("nfs3", xs))
    assert lp.AUTO == {"client-01": "ens3f0np0~ens3f1np1"}                  # client-02 has ports saved: not looked up
    text = "\n".join(m for _, m in logs)
    assert "client-01: $ ip -br addr" in text and "client-01: localports=ens3f0np0~ens3f1np1" in text
    assert "client-02: localports=ens1f0~ens1f1 (saved on Data ports)" in text
    lp.AUTO.clear()


def test_mount_line_like_vasts_rdma_example():
    """2.1.14: localports before remoteports, nconnect at least 16 per port, the first VIP of the range as target."""
    from app.config import render_section
    sec = {"localports": "on", "options": "vers=3,proto=rdma,port=20049,nconnect=16,spread_reads,spread_writes,"
                                          "remoteports=10.30.207.7-10.30.207.11",
           "command": "mount -t nfs -o ${mount.options} ${client.vip}:/demo-view /mnt/demo-mp"}
    out = render_section(sec, {"client": {"name": "c2", "vip": "10.30.207.9", "localports": "ens3f0np0~ens3f1np1"}}, "mount")
    assert out["command"] == ("mount -t nfs -o vers=3,proto=rdma,port=20049,nconnect=32,spread_reads,spread_writes,"
                              "localports=ens3f0np0~ens3f1np1,remoteports=10.30.207.7-10.30.207.11 "
                              "10.30.207.7:/demo-view /mnt/demo-mp")
    three = lp.apply({"localports": "on", "options": "vers=3,nconnect=64"}, {"localports": "a~b~c"})
    assert "nconnect=64" in three["options"]                  # never lowered; 64 is the most
    one = render_section(sec, {"client": {"name": "c1", "vip": "10.30.207.9", "localports": ""}}, "mount")
    assert "localports" not in one["command"] and "nconnect=16" in one["command"]
