"""Onboarding settings → Check availability: are the names this tenant name produces still free on the VMS?

Read-only (GET). Uses the rule onboarding itself uses (each step's `exists_by`), plus the bucket name and a local provider
left behind by an earlier delete. Anything that can't be read is reported as an error, never as available.
"""
from __future__ import annotations

from typing import Any

import httpx

from . import teardown
from .config import TemplateError, render


async def check(client, cfg: dict, eff: dict, outputs: dict) -> dict:
    """eff: the resolved vars. -> {status: available | in_use | error, items: [{what, name, state, id, msg}]}"""
    ctx = {"vars": eff, "cfg": {k: v for k, v in cfg.items() if k not in ("vms", "ssh")}}
    name = str(eff.get("tenant_name") or "").strip()
    items: list[dict] = []

    async def find(what: str, endpoint: str, field: str, value: str, own: Any = None,
                   server_filter: bool = True) -> None:
        it = {"what": what, "name": value}
        items.append(it)
        try:
            found = [o for o in await teardown.list_all(client, endpoint, {field: value} if server_filter else None)
                     if isinstance(o, dict) and o.get(field) == value]
        except (teardown.TeardownError, httpx.HTTPError, RuntimeError, ValueError) as e:
            it.update(state="error", msg=str(e) or type(e).__name__)
            return
        mine = isinstance(own, dict) and own.get("id") is not None and any(o.get("id") == own["id"] for o in found)
        it.update(state="mine" if mine else "in_use" if found else "free", id=found[0].get("id") if found else None)

    for s in cfg["provisioning"]["steps"]:
        field, body = s.get("exists_by"), s.get("body")
        if not field or not isinstance(body, dict):
            continue
        try:
            ep, value = render(s["endpoint"], ctx), render(body.get(field), ctx)
        except TemplateError as e:
            items.append({"what": s["id"], "name": str(body.get(field)), "state": "error", "msg": str(e)})
            continue
        if value not in (None, ""):
            await find(s["id"], ep, field, str(value), outputs.get(s["id"]))
    if eff.get("bucket_name"):
        await find("bucket", "/views/", "bucket", str(eff["bucket_name"]), outputs.get("view"), server_filter=False)
    tenant = next((i for i in items if i["what"] == "tenant"), None)
    if tenant and tenant["state"] == "free":      # only a tenant that doesn't exist can have left one behind
        it = {"what": "local_provider", "name": f"provider-{name}"}
        items.append(it)
        try:
            left = await teardown.orphan_providers(client, name)
            it.update(state="leftover" if left else "free", id=left[0]["id"] if left else None)
        except (teardown.TeardownError, httpx.HTTPError, RuntimeError, ValueError) as e:
            it.update(state="error", msg=str(e) or type(e).__name__)
    states = {i["state"] for i in items}
    status = "in_use" if states & {"in_use", "leftover"} else "error" if "error" in states or not items \
        else "mine" if "mine" in states else "available"
    return {"status": status, "tenant_name": name, "items": items,
            "reuse": cfg["provisioning"].get("on_existing", "fail") == "reuse"}
