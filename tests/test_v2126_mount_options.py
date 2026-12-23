"""2.1.26 (Alex's question): a plan's "Connections per mount" replaces only nconnect in the site's mount options;
localports, remoteports and the spread options stay as they are. Empty keeps the site's value."""
from types import SimpleNamespace

from app import workbench as wbm

SITE = ("vers=3,proto=rdma,port=20049,nconnect=16,spread_reads,spread_writes,localports=${client.localports},"
        "remoteports=10.20.0.1-10.20.0.8")


def opts(nconnect):
    fake = SimpleNamespace(_opts={}, settings={"protocols": {"nfs3": {"nconnect": nconnect, "spread": False}}},
                           d=SimpleNamespace(cfg=lambda: {"mount": {"options": SITE}},
                                             vip_ips=lambda: ["10.20.0.1", "10.20.0.8"]))
    return wbm.Workbench._options(fake, "nfs3")


def test_plan_nconnect_replaces_only_nconnect():
    assert opts(32) == SITE.replace("nconnect=16", "nconnect=32")


def test_empty_keeps_the_site_value():
    assert opts(None) == SITE
