"""2.1.6: a speed limit of 0 means no limit.

Reported on 2.1.5: Read and Write speed limit set to 0 on Test area › Edit names made the setup step "Create QoS
policy" fail with "Unresolved reference ${vars.qos_read_limit_mbps}". A bare 0 had no unit, so no MB/s value was
derived; and the VMS refuses a QoS policy whose limits are all 0."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException

from app import limits, units, vms
from app import main as m

QOS = {"id": "qos", "name": "Create QoS policy", "method": "POST", "endpoint": "/qospolicies/", "exists_by": "name",
       "body": {"name": "${vars.qos_name}", "mode": "STATIC", "policy_type": "VIEW", "tenant_id": "${tenant.id}",
                "static_limits": {"max_reads_bw_mbps": "${vars.qos_read_limit_mbps}",
                                  "max_writes_bw_mbps": "${vars.qos_write_limit_mbps}"}},
       "verify": {"endpoint": "/qospolicies/${qos.id}/", "expect": {"name": "${vars.qos_name}"}},
       "cleanup": {"method": "DELETE", "endpoint": "/qospolicies/${qos.id}/"}}
VIEW = {"id": "view", "name": "Create view", "method": "POST", "endpoint": "/views/", "exists_by": "name",
        "body": {"name": "demo-view", "path": "/demo-view", "tenant_id": "${tenant.id}", "qos_policy_id": "${qos.id}"},
        "cleanup": {"method": "DELETE", "endpoint": "/views/${view.id}/"}}
CFG = {"vms": {"url": "https://192.0.2.10"}, "provisioning": {"steps": [QOS, VIEW], "on_existing": "fail"}}


class FakeVMS:
    """Answers like the VMS: a QoS policy whose limits are all 0 is refused."""
    calls: list = []

    def __init__(self, cfg):
        pass

    def full_url(self, ep):
        return "https://192.0.2.10/api" + ep

    async def request(self, method, ep, body=None, params=None):
        FakeVMS.calls.append((method, ep, body))
        if method == "GET" and params:
            return {"ok": True, "status": 200, "body": [], "duration_s": 0, "url": self.full_url(ep)}
        if method == "POST" and ep == "/qospolicies/" and not any((body.get("static_limits") or {}).values()):
            return {"ok": False, "status": 400, "body": "at least one limit", "duration_s": 0, "url": self.full_url(ep)}
        if method == "POST":
            return {"ok": True, "status": 201, "body": {"id": 7, **body}, "duration_s": 0, "url": self.full_url(ep)}
        if method == "GET":
            return {"ok": True, "status": 200, "body": {"id": 7, "name": "qos-demo"}, "duration_s": 0, "url": self.full_url(ep)}
        return {"ok": True, "status": 204, "body": None, "duration_s": 0, "url": self.full_url(ep)}


def _prov(tmp_path):
    p = vms.Provisioner(Path(tmp_path) / "state.json")
    p.outputs["tenant"] = {"id": 3, "name": "demo"}
    return p


def _vars(read, write):
    return {"qos_name": "qos-demo", "qos_read_limit": read, "qos_write_limit": write}


def test_bare_zero_derives_no_limit():
    v = units.derive({"qos_read_limit": "0", "qos_write_limit": 0, "quota_soft_limit": "0", "x": "1 GB/s", "n": "demo"})
    assert v["qos_read_limit_mbps"] == 0 and v["qos_write_limit_mbps"] == 0 and v["quota_soft_limit_bytes"] == 0
    assert v["x_mbps"] == 1000 and "n_mbps" not in v
    assert units.is_zero("0.0") and not units.is_zero("05 MB/s") and not units.is_zero(False)


@pytest.mark.parametrize("read,write", [("0", "0"), ("0 MB/s", "0 GB/s"), (0, "0")])
def test_both_zero_makes_no_qos_policy_and_a_view_without_one(tmp_path, monkeypatch, read, write):
    monkeypatch.setattr(vms, "VMSClient", FakeVMS)
    FakeVMS.calls = []
    p = _prov(tmp_path)
    out = asyncio.run(p.run_all(CFG, _vars(read, write)))
    assert [r["status"] for r in out] == ["passed", "passed"], out
    assert "no limit" in out[0]["detail"]
    assert not any(c[1] == "/qospolicies/" and c[0] == "POST" for c in FakeVMS.calls)
    view_post = next(c for c in FakeVMS.calls if c[0] == "POST" and c[1] == "/views/")
    assert "qos_policy_id" not in view_post[2]
    # clean up deletes the view and has nothing to delete for the speed limit
    FakeVMS.calls = []
    cl = asyncio.run(p.cleanup(CFG, _vars(read, write)))
    assert [c[1] for c in FakeVMS.calls if c[0] == "DELETE"] == ["/views/7/"]
    assert any(i["id"] == "qos" and i["status"] == "skipped" for i in cl)


def test_a_set_limit_still_makes_the_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(vms, "VMSClient", FakeVMS)
    FakeVMS.calls = []
    p = _prov(tmp_path)
    out = asyncio.run(p.run_all(CFG, _vars("0", "1 GB/s")))
    assert [r["status"] for r in out] == ["passed", "passed"], out
    qos_post = next(c for c in FakeVMS.calls if c[0] == "POST" and c[1] == "/qospolicies/")
    assert qos_post[2]["static_limits"] == {"max_reads_bw_mbps": 0, "max_writes_bw_mbps": 1000}
    view_post = next(c for c in FakeVMS.calls if c[0] == "POST" and c[1] == "/views/")
    assert view_post[2]["qos_policy_id"] == 7


def test_edit_names_keeps_zero_with_its_unit_and_asks_for_a_unit():
    assert m._unit_var("qos_read_limit", "0", "500 MB/s") == "0 MB/s"
    assert m._unit_var("quota_soft_limit", " 0 ", "0 TB") == "0 TB"
    assert m._unit_var("qos_write_limit", "2 GB/s", "1 GB/s") == "2 GB/s"
    assert m._unit_var("tenant_name", "0", "demo") == "0"            # not a speed or size field
    with pytest.raises(HTTPException) as e:
        m._unit_var("qos_read_limit", "500", "500 MB/s")
    assert e.value.status_code == 400 and "MB/s" in e.value.detail


class FakeLimits:
    def __init__(self, attached=None):
        self.attached = attached
        self.patches = []

    async def request(self, method, ep, body=None):
        if method == "PATCH":
            self.patches.append((ep, body))
            return {"ok": True, "status": 200, "body": {}, "url": ep}
        return {"ok": True, "status": 200, "body": {"id": 9, "qos_policy_id": self.attached, "protocols": ["NFS"]}, "url": ep}


def test_speed_limits_card_with_no_policy_reads_off_and_has_nothing_to_put_back():
    rec = {"view": {"id": 9}, "qos": {"id": None, "name": "qos-demo"}, "quota": {"id": None}}
    st = asyncio.run(limits.read(FakeLimits(), rec))
    assert st["qos"]["enabled"] is False and st["qos"]["no_policy"] is True and "error" not in st["qos"]
    c = FakeLimits()
    with pytest.raises(RuntimeError, match="no speed limit to put back"):
        asyncio.run(limits.set_enabled(c, rec, "qos", True))
    assert not c.patches
