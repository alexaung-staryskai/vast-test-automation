"""2.1.8: an expired cluster login is renewed by itself, and the All sites list works with no test site open."""
import asyncio

import httpx
from fastapi.testclient import TestClient

from app import vms
from app.vms import VMSClient, token_expired

EXPIRED = {"detail": "Given token not valid for any token type", "code": "token_not_valid",
           "messages": [{"token_class": "AccessToken", "token_type": "access", "message": "Token is expired"}]}


def _client(handler, monkeypatch):
    real = httpx.AsyncClient

    class Patched(real):
        def __init__(self, *a, **k):
            k["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **k)

    monkeypatch.setattr(vms.httpx, "AsyncClient", Patched)
    VMSClient._bearer_cache.clear()
    return VMSClient({"vms": {"url": "https://192.0.2.10", "auth_type": "bearer", "username": "demo-admin",
                              "password": "demo-pass"}})


def test_expired_token_logs_in_again_and_retries(monkeypatch):
    seen = {"logins": 0, "calls": []}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/token/":
            seen["logins"] += 1
            return httpx.Response(200, json={"access": f"tok{seen['logins']}", "refresh": "r"})
        auth = req.headers.get("authorization")
        seen["calls"].append(auth)
        if auth == "Bearer tok1":          # the first login has expired on the cluster
            return httpx.Response(403, json=EXPIRED)
        return httpx.Response(200, json=[{"id": 2, "name": "demo-tenant"}])

    c = _client(handler, monkeypatch)
    r = asyncio.run(c.request("GET", "/tenants/"))
    assert r["ok"] and r["body"][0]["name"] == "demo-tenant"
    assert seen["logins"] == 2 and seen["calls"] == ["Bearer tok1", "Bearer tok2"]
    # the new login is kept for the next request
    r = asyncio.run(c.request("GET", "/tenants/"))
    assert r["ok"] and seen["logins"] == 2


def test_permission_denied_is_not_retried(monkeypatch):
    seen = {"logins": 0, "calls": 0}

    def handler(req):
        if req.url.path == "/api/token/":
            seen["logins"] += 1
            return httpx.Response(200, json={"access": "tok"})
        seen["calls"] += 1
        return httpx.Response(403, json={"detail": "You do not have permission to perform this action."})

    c = _client(handler, monkeypatch)
    r = asyncio.run(c.request("GET", "/tenants/"))
    assert r["status"] == 403 and seen == {"logins": 1, "calls": 1}


def test_token_expired_detection():
    req = httpx.Request("GET", "https://192.0.2.10/api/tenants/")
    assert token_expired(httpx.Response(401, request=req))
    assert token_expired(httpx.Response(403, json=EXPIRED, request=req))
    assert not token_expired(httpx.Response(403, json={"detail": "nope"}, request=req))
    assert not token_expired(httpx.Response(200, json={}, request=req))


def test_all_sites_works_with_no_site_open(tmp_path, monkeypatch):
    from app import main, sites
    monkeypatch.setattr(sites, "SITES_DIR", tmp_path)
    monkeypatch.setattr(sites, "LAST_FILE", tmp_path / ".last-site")
    monkeypatch.setattr(sites, "TRASH_DIR", tmp_path / ".trash")
    path = sites.create("Demo lab")
    prev = main.state.site, main.config.CURRENT_CONFIG
    main.state.close_site()
    try:
        tc = TestClient(main.app)
        r = tc.get("/api/v2/sites")
        assert r.status_code == 200, r.text
        names = [s["name"] for s in r.json()["sites"]]
        assert "Demo lab" in names and r.json()["running"] is None
        # other site screens still say no site is open
        assert tc.get("/api/v2/plans").status_code == 409
        assert path.is_dir()
    finally:
        main.state.site, main.config.CURRENT_CONFIG = prev
