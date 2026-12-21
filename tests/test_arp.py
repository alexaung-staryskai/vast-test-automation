"""2.1.15: Set ARP / Remove ARP on Data ports - the exact commands, and the values put back."""
from app import arp


def test_set_commands_cover_all_and_each_port_and_keep_is_optional():
    c = arp.set_commands(["ens3f0np0", "ens3f1np1"], persist=False)
    assert c[0] == ("sysctl -w net.ipv4.conf.all.arp_ignore=1 net.ipv4.conf.all.arp_announce=2 "
                    "net.ipv4.conf.ens3f0np0.arp_ignore=1 net.ipv4.conf.ens3f0np0.arp_announce=2 "
                    "net.ipv4.conf.ens3f1np1.arp_ignore=1 net.ipv4.conf.ens3f1np1.arp_announce=2")
    assert not any(arp.CONF in x for x in c) and c[-1].startswith("sysctl net.ipv4.conf.all.arp_ignore")
    k = arp.set_commands(["eth0.100"], persist=True)
    assert "net.ipv4.conf.eth0/100.arp_ignore=1" in k[0]          # a VLAN's dot is written as / in sysctl
    assert k[1].endswith("> " + arp.CONF) and "'net.ipv4.conf.all.arp_ignore = 1'" in k[1]


def test_bad_device_names_are_left_out():
    assert arp.devices(["ens1f0", "x; rm -rf /", "ens1f0", "all"]) == ["all", "ens1f0"]


def test_remove_puts_back_the_recorded_values_or_zero(tmp_path):
    st = arp.Store(tmp_path / ".arp.json")
    st.remember("c1", {"net.ipv4.conf.all.arp_ignore": 0, "net.ipv4.conf.all.arp_announce": 1})
    st.remember("c1", {"net.ipv4.conf.all.arp_ignore": 1, "net.ipv4.conf.all.arp_announce": 2})   # second Set
    orig = st.load()["c1"]
    assert orig == {"net.ipv4.conf.all.arp_ignore": 0, "net.ipv4.conf.all.arp_announce": 1}
    c = arp.remove_commands(["ens1f0"], orig)
    assert c[0] == ("sysctl -w net.ipv4.conf.all.arp_ignore=0 net.ipv4.conf.all.arp_announce=1 "
                    "net.ipv4.conf.ens1f0.arp_ignore=0 net.ipv4.conf.ens1f0.arp_announce=0")
    assert c[1] == f"rm -f {arp.CONF}"
    st.forget("c1")
    assert st.load() == {}


def test_read_and_is_set():
    out = "@@ARP|net.ipv4.conf.all.arp_ignore|1\n@@ARP|net.ipv4.conf.all.arp_announce|2\n@@ARP|net.ipv4.conf.p1.arp_ignore|1\n@@ARP|net.ipv4.conf.p1.arp_announce|\n"
    v = arp.parse_read(out)
    assert v["net.ipv4.conf.p1.arp_announce"] is None and not arp.is_set(v, ["p1"]) and arp.is_set(v, [])
    assert "sysctl -n" in arp.read_script(["p1"]) and "-w" not in arp.read_script(["p1"])
