"""FastAPI app: REST endpoints for the UI, WebSocket terminals, static frontend."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
import copy
import json
import os
import re
from pathlib import Path

import httpx

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, config_store, ipam, packages, results, sites, units
from . import vperfcheck as vpc
from . import journal
from . import arp as arpm
from .tenants import SecretVault, TenantStore, build_record
from . import elbencho_s3 as es3
from . import elbencho_settings
from . import workbench as wbm
from . import advisor
from . import plans as plansm
from . import fio as fiom
from .jobs import Jobs
from . import localports as lpm
from .config import ROOT, NoSiteError, TemplateError, _expand_env, coerce_var, config_path, load_config, render
from .ssh import Session, SessionManager
from .vms import Provisioner, VMSClient, now_iso


class State:
    def __init__(self) -> None:
        self.cfg: dict = {}
        self.warnings: list[str] = []
        self.vars: dict = {}
        self.sessions = SessionManager()
        self.provisioner: Provisioner | None = None
        self.tenants: TenantStore | None = None
        self.site: Path | None = None
        self.vip_overrides: dict = {}  # VIP count / CIDR / VLAN typed in Tab 1 for this session
        self.workbench: wbm.Workbench | None = None   # 🧪 Auto Performance Workbench of the open site
        self.plan_runner: plansm.PlanRunner | None = None   # v2 test plans of the open site
        start = os.environ.get("VAST_TEST_SITE")
        if start:
            self.open_site(sites.resolve(start))

    def open_site(self, path: Path) -> None:
        prev = (config.CURRENT_CONFIG, self.site)
        config.CURRENT_CONFIG = path / "config.yaml"
        self.site = path
        self.vars = {}
        self.vip_overrides = {}
        try:
            self.load()
        except Exception:
            config.CURRENT_CONFIG, self.site = prev
            raise
        self.workbench = None          # made on first use (_wb), for this site
        self.plan_runner = None
        sites.remember(path)

    def close_site(self) -> None:
        config.CURRENT_CONFIG = None
        self.site = None
        self.cfg, self.vars = {}, {}
        self.workbench = None

    def load(self, keep_vars: bool = False) -> None:
        old_vars = self.vars
        self.cfg, self.warnings = load_config()
        self.vars = copy.deepcopy(self.cfg["vars"])
        if keep_vars:  # keep edits made in Tab 1 when only other settings changed
            self.vars.update({k: v for k, v in old_vars.items() if k in self.vars})
        results.set_results_dir(self.cfg["app"].get("results_dir", "results"), Path(self.cfg["_dir"]))
        self.provisioner = Provisioner(results.RESULTS_DIR / ".provision_state.json")
        self.tenants = TenantStore.from_cfg(self.cfg)
        self.cfg["vip_pool"].update(self.vip_overrides)

    def sync_tenant(self) -> dict | None:
        """Write the current onboarding state to tenants.yaml."""
        eff = self.provisioner.effective_vars(self.cfg, self.vars)
        rec = build_record(self.cfg, self.provisioner, eff, bool(self.cfg["app"].get("store_secrets", False)))
        if not rec:
            return None
        # secrets go to the hidden per-site vault (mode 600), never to tenants.yaml unless store_secrets
        keys = self.provisioner.outputs.get("s3_keys")
        keys = keys if isinstance(keys, dict) else {}
        SecretVault.for_store(self.tenants).put(
            TenantStore.key(rec), admin_password=eff.get("tenant_admin_password") if "tenant_admin" in self.provisioner.outputs else None,
            s3_access_key=keys.get("access_key"), s3_secret_key=keys.get("secret_key"))
        return self.tenants.upsert(rec)


VERSION_FILE = ROOT / "VERSION"


def _read_version() -> str:
    try:
        return VERSION_FILE.read_text().strip() or "0.0.0"
    except OSError:
        return "0.0.0"


APP_VERSION = _read_version()   # the version this server process is running

NO_SITE_MSG = "No test site is open: open one on All sites"
# the endpoints that work with no test site open: the site list (classic and v2 home), the version and restart
SITE_FREE_PATHS = ("/api/sites", "/api/v2/sites", "/api/version", "/api/restart")

state = State()
app = FastAPI(title="VAST Testing Automation", version=APP_VERSION)


RESTART_EXIT_CODE = 75   # start.py relaunches the app when it exits with this code (used on Windows)


def _restart_blockers() -> list[str]:
    out = []
    prov = getattr(state, "provisioner", None)
    if state.site and prov is not None and getattr(prov, "running_all", False):
        out.append("Tenant onboarding is running")
    if any(r.get("status") == "running" for r in state.sessions.runs.values()):
        out.append("A test run is in progress")
    if _teardown_busy:
        out.append("A test site is being deleted")
    wb = getattr(state, "workbench", None)
    if wb is not None and wb.active:
        out.append("The Auto Performance Workbench is running")
    pr = getattr(state, "plan_runner", None)
    if pr is not None and pr.active:
        out.append("A test plan is running")
    return out


@app.get("/api/restart")
def restart_info() -> dict:
    """What a restart would interrupt, for the confirm window."""
    return {"blockers": _restart_blockers(), "version": APP_VERSION, "on_disk": _read_version(),
            "site": state.site.name if state.site else None,
            "consoles": [{"name": s.info().get("name"), "status": s.info().get("status")}
                         for s in state.sessions.sessions.values()]}


@app.post("/api/restart")
async def restart_app() -> dict:
    """Restart the server process (loads new code and VERSION) and reopen the same test site.
    POSIX: re-exec in place (same PID, so start.py and the stop scripts keep working).
    Windows under start.py: exit with RESTART_EXIT_CODE and start.py starts it again."""
    import asyncio
    import sys
    blockers = _restart_blockers()
    if blockers:
        raise HTTPException(409, f"{blockers[0]} - wait for it to finish, then restart")
    if state.site:
        os.environ["VAST_TEST_SITE"] = str(state.site)
    else:
        os.environ.pop("VAST_TEST_SITE", None)

    argv = list(getattr(sys, "orig_argv", None) or [sys.executable, *sys.argv])   # keeps "-m uvicorn"

    def _go() -> None:
        print("[VAST Test Bench] Restarting ...", flush=True)
        if os.name == "nt":
            if os.environ.get("VAST_LAUNCHER") == "start.py":
                run_dir = ROOT / ".run"
                run_dir.mkdir(exist_ok=True)
                (run_dir / f"app-{os.environ.get('VAST_APP_PORT', '')}.site").write_text(os.environ.get("VAST_TEST_SITE", ""))
                os._exit(RESTART_EXIT_CODE)
            import subprocess
            subprocess.Popen(argv, cwd=os.getcwd(), env=os.environ.copy())
            os._exit(0)
        os.execv(sys.executable, argv)

    asyncio.get_running_loop().call_later(0.6, _go)   # let this response reach the browser first
    return {"ok": True, "site": state.site.name if state.site else None}


journal.set_dir(lambda: results.RESULTS_DIR if state.site else None)


@app.get("/api/v2/commands")
def v2_commands(since: float = 0, client: str = "", limit: int = 500, q: str = "") -> dict:
    """Every command the app ran on a machine, by a person or by a test (2.1.14): newest last."""
    rows = journal.read(since=since, client=client, limit=max(1, min(int(limit), 5000)), q=q)
    return {"entries": rows, "clients": sorted({r.get("client") for r in journal.read(limit=5000) if r.get("client")})}


@app.get("/api/version")
def get_version() -> dict:
    """running: the code this process loaded. on_disk: VERSION now (differs after a pull until the app restarts)."""
    return {"running": APP_VERSION, "on_disk": _read_version()}


async def _idle_console_reaper() -> None:
    """Consoles stay open when their page is closed or reloaded. Close the ones no page has shown for
    ssh.idle_close_minutes (default 60, 0 = never) that are not running anything."""
    import asyncio
    while True:
        await asyncio.sleep(60)
        try:
            await _reap_idle_once()
        except Exception as e:  # noqa: BLE001 - never let the loop die
            print(f"idle console reaper: {type(e).__name__}: {e}", flush=True)


async def _reap_idle_once() -> list[str]:
    """One round of the idle close. A plan run, the workbench and the checks use the consoles with no page
    attached, so nothing is closed while one of them runs (2.1.3)."""
    if state.site is None:
        return []
    if _restart_blockers() or JOBS.running() or _path_check_running():
        return []
    minutes = float((state.cfg.get("ssh") or {}).get("idle_close_minutes", 60) or 0)
    gone = await state.sessions.reap_idle(minutes * 60)
    for label in gone:
        print(f"Closed idle console {label} (no page attached for {minutes:g} min)", flush=True)
    return gone


@app.on_event("startup")
async def _start_background_tasks() -> None:
    import asyncio
    asyncio.create_task(_idle_console_reaper())
STATIC = ROOT / "static"


@app.middleware("http")
async def require_site(request, call_next):
    """Everything except the test-site endpoints needs an open test site."""
    path = request.url.path
    if path.startswith("/api/") and not path.startswith(SITE_FREE_PATHS) and state.site is None:
        return JSONResponse({"detail": NO_SITE_MSG, "code": "no_site"}, status_code=409)
    return await call_next(request)


@app.middleware("http")
async def no_cache_ui(request, call_next):
    """Always serve the current UI files (no stale app.js after an update)."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _step(step_id: str) -> dict:
    for s in state.cfg["provisioning"]["steps"]:
        if s["id"] == step_id:
            return s
    raise HTTPException(404, f"Unknown step {step_id}")


def _group(group_id: str) -> dict:
    for g in state.cfg["command_groups"]:
        if g["id"] == group_id:
            return g
    raise HTTPException(404, f"Unknown command group {group_id}")


def _masked_vars(v: dict) -> dict:
    return {k: ("********" if "password" in k.lower() and val else val) for k, val in v.items()}


# ---------------------------------------------------------------- test sites

def _site_info() -> dict | None:
    return sites.info(state.site) if state.site else None


@app.get("/api/sites")
def list_sites() -> dict:
    return {"current": _site_info(), "sites": sites.list_sites(), "sites_dir": str(sites.SITES_DIR.resolve()),
            "last": sites.last(), "templates": sites.list_templates(), "bin": sites.bin_name()}


class SiteCreateIn(BaseModel):
    name: str
    description: str = ""
    template: str | None = None   # path of an existing site to copy the configuration from


def _no_workbench_running() -> None:
    if state.workbench is not None and state.workbench.active:
        raise HTTPException(409, "The Auto Performance Workbench is running - Stop & restore it first")
    _no_plan_running()


def _no_plan_running() -> None:
    """A v2 test plan uses the clients, the mounts and the workbench: nothing else may start while it runs."""
    if state.plan_runner is not None and state.plan_runner.active:
        raise HTTPException(409, plansm.RUNNING_MSG)


async def _switch(path: Path) -> dict:
    _no_workbench_running()
    for sid in list(state.sessions.sessions):  # consoles belong to the previous site's clients
        await state.sessions.remove(sid)
    try:
        state.open_site(path)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Could not open the test site: {e}")
    return {"current": _site_info()}


@app.post("/api/sites")
async def create_site(body: SiteCreateIn) -> dict:
    try:
        path = sites.create(body.name, body.description, body.template)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await _switch(path)


class SiteOpenIn(BaseModel):
    path: str


@app.post("/api/sites/open")
async def open_site(body: SiteOpenIn) -> dict:
    try:
        path = sites.resolve(body.path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await _switch(path)


class SiteMetaIn(BaseModel):
    name: str
    description: str = ""


@app.put("/api/sites/meta")
def update_site_meta(body: SiteMetaIn) -> dict:
    if not state.site:
        raise HTTPException(409, NO_SITE_MSG)
    try:
        sites.update_meta(state.site, body.name, body.description)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"current": _site_info()}


@app.delete("/api/sites")
async def delete_site(path: str) -> dict:
    """Move a test site folder to sites/.trash/ (can be restored by moving it back)."""
    if state.site and Path(path).resolve() == state.site.resolve():
        for sid in list(state.sessions.sessions):
            await state.sessions.remove(sid)
        state.close_site()
    try:
        info = sites.info(Path(path).resolve())
        dest = sites.trash(path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    sites.audit(action="delete_site_local_only", site=info["name"], vms=info.get("vms"), moved_to=str(dest),
                tenants_left_on_vms=[t.get("name") for t in info.get("active_tenants") or []])
    return {"ok": True, "moved_to": str(dest)}


class RecycleIn(BaseModel):
    path: str
    site_name: str


@app.post("/api/sites/recycle")
async def recycle_site(body: RecycleIn) -> dict:
    """Delete forever: move the folder of a site whose VMS records are deleted to the system's recycle bin."""
    try:
        path = sites.check_recycle(body.path, body.site_name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if str(path) in _teardown_busy:
        raise HTTPException(409, "This site is being deleted from the VMS - wait for it to finish")
    name, was_open = sites.info(path)["name"], bool(state.site and path == state.site.resolve())
    if was_open:
        if any(r.get("status") == "running" for r in state.sessions.runs.values()):
            raise HTTPException(409, "A run is still in progress on this site - wait for it to finish")
        for sid in list(state.sessions.sessions):
            await state.sessions.remove(sid)
        state.close_site()
    try:
        await asyncio.to_thread(sites.recycle, path)
    except RuntimeError as e:
        sites.audit(site=name, action="site_recycle_failed", path=str(path), msg=str(e))
        raise HTTPException(400, f"{e}. Nothing was deleted.")
    sites.audit(site=name, action="site_recycled", path=str(path), bin=sites.bin_name())
    return {"ok": True, "bin": sites.bin_name(), "closed": was_open}


@app.get("/api/sites/delete-log")
def site_delete_log() -> dict:
    """App-wide log of site deletions (kept in sites/.delete-log.jsonl, outside the deleted folders)."""
    return {"path": str(sites.AUDIT_FILE), "entries": sites.read_audit()}


# ---- delete a site together with its tenant(s) on the VMS (🗑 Delete site → modal) ----
_teardown_busy: set[str] = set()


class TeardownIn(BaseModel):
    path: str
    site_name: str
    tenants: list[str] = []                     # tenant names as typed by the user
    plan: dict[str, dict[str, list]] = {}       # run only: tenant name → kind → reviewed object ids
    force: dict[str, str] = {}                  # run only: tenant name → typed "force delete <tenant name>"


def _teardown_site(body: TeardownIn) -> tuple[Path, dict, TenantStore]:
    """The site folder, its config and its tenants.yaml, after checking the typed site name."""
    try:
        path = sites.resolve(body.path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if path.parent != sites.SITES_DIR.resolve():
        raise HTTPException(400, "Only test sites inside the sites folder can be deleted here")
    name = sites.info(path)["name"]
    if body.site_name.strip() != name:
        raise HTTPException(400, f"The site name doesn't match - type “{name}” exactly")
    if state.site and path == state.site.resolve():
        prov = state.provisioner
        if prov is not None and prov.running_all:
            raise HTTPException(409, "Tenant onboarding is still running on this site - wait for it to finish")
        cfg = state.cfg
    else:
        try:
            cfg, _ = load_config(path / "config.yaml")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"Can't read this site's config.yaml: {e}")
    names = [t.strip() for t in body.tenants if t.strip()]
    if len(set(names)) != len(names):
        raise HTTPException(400, "The same tenant is typed twice")
    for n in names:
        if n.lower() == "default":
            raise HTTPException(400, "The VMS default tenant can't be deleted")
    return path, cfg, TenantStore.from_cfg(cfg)


def _record_for(store: TenantStore, vms_url: str, name: str) -> dict | None:
    return next((t for t in store.load() if t.get("name") == name and t.get("vms") == vms_url
                 and t.get("status") not in sites.GONE), None)


@app.post("/api/sites/teardown/scan")
async def teardown_scan(body: TeardownIn) -> dict:
    """Find the typed tenant(s) on the site's VMS and list everything under them, in deletion order."""
    from . import teardown
    path, cfg, store = _teardown_site(body)
    vms_url = str(cfg["vms"].get("url", "")).rstrip("/")
    client = VMSClient(cfg)
    out = []
    for name in [t.strip() for t in body.tenants if t.strip()]:
        rec = _record_for(store, vms_url, name)
        try:
            tenant = await teardown.find_tenant(client, name)
            if tenant is None:
                left = await teardown.orphan_providers(client, name)
                out.append({"name": name, "found": False, "recorded": bool(rec), "notes": [],
                            "groups": [{"kind": "local_provider", "label": teardown.LABEL["local_provider"],
                                        "items": left}] if left else []})
                continue
            if tenant.get("id") == 1:
                raise HTTPException(400, "The VMS default tenant can't be deleted")
            res = await teardown.scan(client, tenant, rec)
        except (teardown.TeardownError, httpx.HTTPError) as e:
            raise HTTPException(502, f"Couldn't read tenant “{name}” from the VMS {vms_url}: {e}")
        out.append({"name": name, "found": True, "id": tenant["id"], "recorded": bool(rec),
                    "recorded_id_matches": not rec or rec.get("tenant_id") in (None, tenant["id"]),
                    "groups": res["groups"], "notes": res["notes"]})
    return {"vms": vms_url, "site": sites.info(path)["name"], "tenants": out}


@app.post("/api/sites/teardown/run")
async def teardown_run(body: TeardownIn):
    """Delete the reviewed VMS objects in order, streaming progress as NDJSON, then move the site to the trash."""
    from fastapi.responses import StreamingResponse
    from . import teardown
    path, cfg, store = _teardown_site(body)
    key = str(path)
    if key in _teardown_busy:
        raise HTTPException(409, "This site is already being deleted")
    vms_url = str(cfg["vms"].get("url", "")).rstrip("/")
    client = VMSClient(cfg)
    site_name = sites.info(path)["name"]
    for name, phrase in body.force.items():
        if phrase.strip() != f"force delete {name}":
            raise HTTPException(400, f"To force delete, type “force delete {name}” exactly")
    log = lambda **e: sites.audit(site=site_name, vms=vms_url, **e)  # noqa: E731

    async def events():
        _teardown_busy.add(key)
        line = lambda d: json.dumps(d, default=str) + "\n"  # noqa: E731
        log(action="delete_site_started", tenants=[t.strip() for t in body.tenants if t.strip()],
            force=sorted(body.force))
        try:
            for name in [t.strip() for t in body.tenants if t.strip()]:
                rec = _record_for(store, vms_url, name)
                forced = name in body.force
                if forced:
                    log(action="force_delete_tenant_requested", tenant=name, typed=body.force[name])
                yield line({"t": "tenant", "name": name})
                try:
                    tenant = await teardown.find_tenant(client, name)
                except (teardown.TeardownError, httpx.HTTPError) as e:
                    yield line({"t": "stop", "msg": f"Couldn't read tenant “{name}” from the VMS: {e}"}); return
                if tenant is None:
                    log(action="tenant_not_on_vms", tenant=name)
                    yield line({"t": "tenant_gone", "name": name})
                    leftover = body.plan.get(name, {}).get("local_provider") or []
                    if leftover:   # the tenant's local provider was left behind by an earlier delete
                        stopped = False
                        try:
                            async for ev in teardown.run_orphans(client, name, leftover):
                                if ev["t"] == "item" and ev["s"] != "deleting":
                                    log(action="delete_object", tenant=name, kind=ev["kind"], id=ev["id"],
                                        name=ev["name"], result=ev["s"], msg=ev.get("msg") or "")
                                if ev["t"] == "stop":
                                    log(action="delete_site_stopped", tenant=name, msg=ev["msg"])
                                yield line({**ev, "tenant": name})
                                stopped = stopped or ev["t"] == "stop"
                        except (teardown.TeardownError, httpx.HTTPError) as e:
                            log(action="delete_site_stopped", tenant=name, msg=f"VMS error: {e}")
                            yield line({"t": "stop", "msg": f"VMS error: {e}"}); stopped = True
                        if stopped:
                            return
                elif tenant.get("id") == 1:
                    yield line({"t": "stop", "msg": "The VMS default tenant can't be deleted"}); return
                else:
                    stopped = False
                    try:
                        async for ev in teardown.run(client, tenant, rec, body.plan.get(name, {}), force_tenant=forced):
                            if ev["t"] == "item" and ev["s"] != "deleting":
                                log(action="force_delete_tenant" if ev.get("forced") else "delete_object",
                                    tenant=name, tenant_id=tenant["id"], kind=ev["kind"], id=ev["id"],
                                    name=ev["name"], result=ev["s"], msg=ev.get("msg") or "")
                            if ev["t"] == "stop":
                                log(action="delete_site_stopped", tenant=name, msg=ev["msg"])
                            yield line({**ev, "tenant": name})
                            stopped = stopped or ev["t"] == "stop"
                    except (teardown.TeardownError, httpx.HTTPError) as e:
                        log(action="delete_site_stopped", tenant=name, msg=f"VMS error: {e}")
                        yield line({"t": "stop", "msg": f"VMS error: {e}"}); stopped = True
                    if stopped:
                        if rec:
                            store.update(TenantStore.key(rec), status="partial", updated_at=results_now(),
                                         note="Delete site stopped part-way; some objects remain on the VMS")
                        return
                if rec:
                    store.update(TenantStore.key(rec), status=sites.VMS_DELETED, deleted_at=results_now(), objects=[], note=None)
            # VMS side is clean. The local records (config, tenants.yaml, test results) are KEPT; the site and its
            # tenants are only marked "vms record deleted".
            yield line({"t": "local", "s": "updating"})
            try:
                sites.mark_vms_deleted(path)
            except OSError as e:
                yield line({"t": "stop", "msg": f"VMS objects deleted, but updating site.yaml failed: {e}"}); return
            if state.site and path == state.site.resolve() and state.provisioner is not None:
                state.provisioner.reset()       # the onboarding run's objects no longer exist on the VMS
            log(action="delete_site_done", kept_local=True)
            yield line({"t": "local", "s": "updated"})
            yield line({"t": "done", "ok": True})
        finally:
            _teardown_busy.discard(key)

    return StreamingResponse(events(), media_type="application/x-ndjson")


@app.post("/api/sites/close")
async def close_site() -> dict:
    prov = getattr(state, "provisioner", None)
    if state.site and prov is not None and prov.running_all:
        raise HTTPException(409, "Tenant onboarding is still running - wait for it to finish before closing the site")
    _no_workbench_running()
    for sid in list(state.sessions.sessions):
        await state.sessions.remove(sid)
    state.close_site()
    return {"ok": True}


@app.get("/api/sites/export")
def export_site(include_results: bool = True) -> Response:
    if not state.site:
        raise HTTPException(409, NO_SITE_MSG)
    data = sites.export_zip(state.site, include_results=include_results)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{state.site.name}.zip"'})


@app.get("/api/sites/export-config")
def export_site_config(path: str = "", include_secrets: bool = False) -> Response:
    """The site's configuration without logs (config.yaml, site.yaml, tenants file; optionally saved passwords)."""
    try:
        p = sites.resolve(path) if path else state.site
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not p:
        raise HTTPException(409, NO_SITE_MSG)
    data, files = sites.export_config_zip(p, include_secrets=include_secrets, app_version=APP_VERSION)
    tag = "config-with-passwords" if include_secrets else "config"
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{p.name}-{tag}.zip"', "X-Site-Files": ",".join(files)})


@app.post("/api/sites/import")
async def import_site(request: Request, filename: str = "") -> dict:
    """Create a new test site from an uploaded site zip (request body = the zip). Logs in the zip are skipped."""
    data = await request.body()
    if not data:
        raise HTTPException(400, "Choose a site .zip to import")
    try:
        res = sites.import_zip(data, filename)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return res


# ---------------------------------------------------------------- config

@app.get("/api/config")
def get_config() -> dict:
    c = state.cfg
    eff = state.provisioner.effective_vars(c, state.vars)
    return {
        "path": c["_path"],
        "site": _site_info(),
        "warnings": state.warnings,
        "vms": {k: c["vms"].get(k) for k in ("url", "api_base", "auth_type", "verify_ssl")},
        "vars": state.vars,
        "resolved_vars": _masked_vars(eff),
        "generated_password": bool(state.provisioner.generated.get("tenant_admin_password")),
        "steps": [
            {"id": s["id"], "name": s.get("name", s["id"]), "type": s.get("type", "rest"),
             "method": s.get("method", "POST"), "endpoint": s.get("endpoint", ""),
             "has_verify": bool(s.get("verify")), "has_cleanup": bool(s.get("cleanup"))}
            for s in c["provisioning"]["steps"]
        ],
        "vip_pool": c.get("vip_pool", {}),
        "mount": c.get("mount", {}),
        "elbencho": c.get("elbencho", {}),
        "elbencho_nfs4": c["elbencho_nfs4"],
        "mount_nfs4": c["mount_nfs4"],
        "packages": [p["name"] for p in packages.entries(c["packages"])],
        "package_info": {p["name"]: {"custom": bool(p.get("install")), "uninstall": packages.can_uninstall(p),
                                     "system": bool(p.get("system"))} for p in packages.entries(c["packages"])},
        "clients": [{"name": cl["name"], "host": cl["host"], "username": cl.get("username", c["ssh"].get("username")),
                     "port": int(cl.get("port", c["ssh"].get("port", 22))),
                     "password_saved": cl["name"] in _client_secrets()}
                    for cl in c["clients"]],
        "groups": [{"id": g["id"], "label": g.get("label", g["id"]), "results": bool(g.get("results")),
                    "section": g.get("section", "presets"),   # "packages" puts it in Client Cmds, under Packages
                    "menu": g.get("menu"),                     # Presets dropdown it sits in (none -> Customs)
                    "proto": g.get("proto"),                   # nfs4: heading in Performance Test
                    "type": g.get("type"),                     # elbencho_s3: its own dialog and endpoint
                    "confirm": g.get("confirm"),               # ask before running (e.g. deletes)
                    "commands": g.get("commands", []),
                    "delay": g.get("delay_between_commands_seconds",
                                   c["execution"].get("delay_between_commands_seconds", 0))}
                   for g in c["command_groups"]],
        "execution": c["execution"],
    }


@app.post("/api/config/reload")
def reload_config() -> dict:
    try:
        state.load()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Could not load config: {e}")
    return get_config()


@app.get("/api/config/raw")
def get_config_raw() -> dict:
    return config_store.read_raw(config_path())


class RawIn(BaseModel):
    text: str
    base_mtime: float | None = None   # mtime of config.yaml when the editor loaded it


class DataIn(BaseModel):
    data: dict
    base_mtime: float | None = None


def _not_stale(base_mtime: float | None) -> None:
    """The ⚙ Configuration editor saves its whole copy of the file. Refuse when config.yaml changed on disk
    after the editor loaded it (another tab, another save, a hand edit), instead of silently overwriting it."""
    if base_mtime is None:
        return
    p = config_path()
    if p.exists() and abs(p.stat().st_mtime - base_mtime) > 0.001:
        raise HTTPException(409, {"errors": ["config.yaml was changed after you opened it (another tab, another save "
                                             "or an edit outside the app). Nothing was saved. Click Revert to load "
                                             "the current file, then make your change again."], "code": "stale"})


def _after_save(res: dict) -> dict:
    if not res["ok"]:
        raise HTTPException(400, {"errors": res["errors"]})
    try:
        state.load()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, {"errors": [f"Saved, but could not load: {e}"]})
    return {"ok": True, "backup": res.get("backup"), "warnings": state.warnings}


@app.get("/api/config/backups")
def get_config_backups() -> dict:
    return {"backups": config_store.list_backups(config_path())}


class RestoreIn(BaseModel):
    name: str


@app.post("/api/config/restore")
def post_config_restore(body: RestoreIn) -> dict:
    return _after_save(config_store.restore_backup(config_path(), body.name))


@app.put("/api/config/raw")
def put_config_raw(body: RawIn) -> dict:
    _not_stale(body.base_mtime)
    return _after_save(config_store.save_text(config_path(), body.text))


@app.put("/api/config/data")
def put_config_data(body: DataIn) -> dict:
    _not_stale(body.base_mtime)
    return _after_save(config_store.save_data(config_path(), body.data))


# ---- Elbencho settings (⚙ Configuration): NFSv3 / NFSv4 / S3 ----
@app.get("/api/elbencho-settings")
def get_elbencho_settings() -> dict:
    raw = config_store.read_raw(config_path())
    return {"mtime": raw["mtime"], "tabs": elbencho_settings.view(raw["data"])}


class ElbenchoSettingsIn(BaseModel):
    tab: str
    values: dict[str, str]
    base_mtime: float | None = None


@app.put("/api/elbencho-settings")
def put_elbencho_settings(body: ElbenchoSettingsIn) -> dict:
    if body.tab not in elbencho_settings.TABS:
        raise HTTPException(400, "Unknown tab")
    _not_stale(body.base_mtime)
    res = elbencho_settings.save(config_path(), body.tab, body.values)
    if res["ok"] and not res["changed"]:
        return {"ok": True, "changed": 0, "backup": None}
    return {**_after_save(res), "changed": res.get("changed", 0)}


# ---- Custom Linux commands (⚙ Configuration) -> Presets → Customs ----
def _custom_view(g: dict) -> dict:
    """One custom preset as the editor shows it: one command per line, or one script."""
    cmds = g.get("commands") or []
    out = {"id": g.get("id"), "label": g.get("label", g.get("id")), "sudo": g.get("sudo", True) is not False,
           "confirm": g.get("confirm") or "", "results": bool(g.get("results")), "editable": True}
    if all(isinstance(c, str) and "\n" not in c.strip() for c in cmds):
        out.update(mode="lines", text="\n".join(cmds))
    elif len(cmds) == 1 and (isinstance(cmds[0], str) or (isinstance(cmds[0], dict) and set(cmds[0]) <= {"run", "display"})):
        out.update(mode="script", text=(cmds[0] if isinstance(cmds[0], str) else cmds[0].get("run", "")).rstrip("\n"))
    else:                                   # e.g. per-command display names or other keys: edit it as YAML
        import yaml
        out.update(mode="yaml", editable=False, text=yaml.safe_dump(cmds, sort_keys=False, allow_unicode=True))
    known = {"id", "label", "menu", "sudo", "confirm", "results", "commands"}
    if set(g) - known:                      # options the editor doesn't know about: keep the entry as it is
        out["editable"] = False
        out["extra"] = sorted(set(g) - known)
    return out


@app.get("/api/custom-commands")
def get_custom_commands() -> dict:
    raw = config_store.read_raw(config_path())
    groups = (raw["data"] or {}).get("command_groups") or []
    return {"mtime": raw["mtime"], "commands": [_custom_view(g) for g in groups if config_store.is_custom_group(g)]}


class CustomCmdIn(BaseModel):
    id: str | None = None
    label: str = ""
    mode: str = "lines"          # lines: every line is its own command · script: the whole text runs as one script
    text: str = ""
    sudo: bool = False
    confirm: str = ""            # non-empty: ask before running, with this message
    results: bool = False        # parse elbencho output and save it as a performance result
    keep: bool = False           # leave this entry exactly as it is in config.yaml


class CustomCmdsIn(BaseModel):
    commands: list[CustomCmdIn]
    base_mtime: float | None = None


def _slug(label: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40] or "command"


@app.put("/api/custom-commands")
def put_custom_commands(body: CustomCmdsIn) -> dict:
    _not_stale(body.base_mtime)
    raw = config_store.read_raw(config_path())
    all_groups = (raw["data"] or {}).get("command_groups") or []
    taken = {g.get("id") for g in all_groups if not config_store.is_custom_group(g)}
    errors, groups, labels = [], [], set()
    for n, c in enumerate(body.commands, 1):
        if c.keep:
            if not c.id:
                errors.append(f"Command {n}: missing id")
            else:
                groups.append({"id": c.id, "keep": True}); taken.add(c.id)
            continue
        label = c.label.strip()
        lines = [ln.rstrip() for ln in c.text.replace("\r\n", "\n").split("\n")]
        if not label:
            errors.append(f"Command {n}: give it a name")
        elif label.lower() in labels:
            errors.append(f"Two commands are called \"{label}\" - names must be unique")
        labels.add(label.lower())
        if not any(ln.strip() for ln in lines):
            errors.append(f"\"{label or f'Command {n}'}\": enter at least one Linux command")
        if c.mode not in ("lines", "script"):
            errors.append(f"\"{label}\": unknown mode {c.mode}")
        gid = c.id if c.id and c.id not in taken else None
        if not gid:
            base = "custom_" + _slug(label)
            gid, k = base, 2
            while gid in taken:
                gid, k = f"{base}_{k}", k + 1
        taken.add(gid)
        if c.mode == "script":
            script = "\n".join(lines).strip("\n") + "\n"
            cmds = [{"display": label, "run": script}]
        else:
            cmds = [ln.strip() for ln in lines if ln.strip()]
        g = {"id": gid, "label": label, "menu": "Customs"}
        if not c.sudo:
            g["sudo"] = False
        if c.confirm.strip():
            g["confirm"] = c.confirm.strip()
        if c.results:
            g["results"] = True
        g["commands"] = cmds
        groups.append(g)
    if errors:
        raise HTTPException(400, {"errors": errors})
    res = _after_save(config_store.save_custom_groups(config_path(), groups))
    return {**res, **get_custom_commands()}


# ---- export / import of custom Linux commands (a small YAML file, readable and diff-able) ----
CC_FORMAT = "vast-test-bench/custom-commands"


class CustomExportIn(BaseModel):
    commands: list[CustomCmdIn]


@app.post("/api/custom-commands/export")
def export_custom_commands(body: CustomExportIn) -> dict:
    """The editor's current list (unsaved edits included) as a YAML file the Import button reads back."""
    import io
    from datetime import datetime
    from ruamel.yaml.comments import CommentedMap
    from ruamel.yaml.scalarstring import LiteralScalarString
    items = []
    for c in body.commands:
        if c.keep:
            continue                               # hand-written entries the editor can't show are not exported
        m = CommentedMap()
        m["name"] = c.label.strip()
        m["mode"] = "script" if c.mode == "script" else "lines"
        text = c.text.replace("\r\n", "\n").strip("\n")
        m["commands"] = LiteralScalarString(text + "\n") if "\n" in text else text
        m["sudo"] = bool(c.sudo)
        if c.confirm.strip():
            m["ask_before_running"] = c.confirm.strip()
        if c.results:
            m["save_elbencho_results"] = True
        items.append(m)
    site = state.site.name if state.site else "site"
    doc = CommentedMap()
    doc["format"] = CC_FORMAT
    doc["version"] = 1
    doc["exported_from"] = site
    doc["exported_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    doc["commands"] = items
    buf = io.StringIO()
    buf.write("# VAST Test Bench - custom Linux commands.\n"
              "# Import: ⚙ Configuration → Custom Linux commands → Import. They show under Presets → Customs.\n"
              "#   mode: lines  -> every line of commands is its own command, run in order\n"
              "#   mode: script -> commands runs as one bash script\n")
    config_store._rt().dump(doc, buf)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return {"filename": f"custom-commands-{_slug(site).replace('_', '-')}-{stamp}.yaml", "text": buf.getvalue(),
            "count": len(items), "skipped": sum(1 for c in body.commands if c.keep)}


class CustomImportIn(BaseModel):
    text: str


@app.post("/api/custom-commands/import")
def import_custom_commands(body: CustomImportIn) -> dict:
    """Parse an exported file (or a list of command_groups entries copied from a config.yaml) into editor items.
    Nothing is saved here: the page adds them to the editor and the user reviews them, then clicks Save."""
    import yaml
    if len(body.text) > 1_000_000:
        raise HTTPException(400, {"errors": ["The file is too large (over 1 MB) for a list of commands."]})
    try:
        data = yaml.safe_load(body.text)
    except yaml.YAMLError as e:
        raise HTTPException(400, {"errors": [f"Not a valid YAML/JSON file: {e}"]})
    if isinstance(data, dict):
        fmt = data.get("format")
        if fmt and fmt != CC_FORMAT:
            raise HTTPException(400, {"errors": [f"Unknown file format '{fmt}' - expected a custom commands export."]})
        raw = data.get("commands") if "commands" in data and fmt else data.get("command_groups")
    else:
        raw = data
    if not isinstance(raw, list):
        raise HTTPException(400, {"errors": ["No commands found. Expected a file exported from Custom Linux commands "
                                             "(format: vast-test-bench/custom-commands)."]})
    items, skipped = [], []
    for n, it in enumerate(raw, 1):
        if not isinstance(it, dict):
            skipped.append(f"entry {n}: not a mapping"); continue
        if "name" in it:                               # our export format
            text = it.get("commands", "")
            if isinstance(text, list):
                text = "\n".join(str(x) for x in text)
            mode = it.get("mode", "lines")
            if mode not in ("lines", "script"):
                skipped.append(f"{it['name']}: unknown mode {mode}"); continue
            if not str(it["name"]).strip() or not str(text).strip():
                skipped.append(f"entry {n}: needs a name and commands"); continue
            items.append({"id": None, "label": str(it["name"]).strip()[:60], "mode": mode, "text": str(text).rstrip("\n"),
                          "sudo": bool(it.get("sudo", False)), "confirm": str(it.get("ask_before_running") or ""),
                          "results": bool(it.get("save_elbencho_results", False)), "editable": True})
        elif "commands" in it:                         # a command_groups entry copied from a config.yaml
            if it.get("id") in config_store.BUILTIN_GROUPS or it.get("section") == "packages":
                skipped.append(f"{it.get('label', it.get('id'))}: built-in preset"); continue
            v = _custom_view(it)
            if not v["editable"]:
                skipped.append(f"{v['label']}: uses options the editor can't show - add it in the YAML view"); continue
            items.append({**v, "id": None})
        else:
            skipped.append(f"entry {n}: no name/commands")
    if not items and not skipped:
        raise HTTPException(400, {"errors": ["The file has no commands."]})
    return {"commands": items, "skipped": skipped}


@app.post("/api/config/validate")
def validate_config(body: RawIn) -> dict:
    import yaml
    try:
        data = yaml.safe_load(body.text) or {}
    except yaml.YAMLError as e:
        return {"ok": False, "errors": [f"YAML syntax error: {e}"]}
    errs = config_store.validate(data)
    return {"ok": not errs, "errors": errs}


class VarsIn(BaseModel):
    vars: dict


def _unit_var(key: str, value: object, original: object) -> object:
    """A speed or size field (its default has a unit, like 500 MB/s or 10 TB): 0 means no limit and is kept as
    "0 MB/s" or "0 TB"; another number needs its unit."""
    kind = "speed" if units.to_mbps(original) is not None else "size" if units.to_bytes(original) is not None else ""
    if not kind or not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return value
    if units.is_zero(value):
        return "0 MB/s" if kind == "speed" else "0 TB"
    ok = units.to_mbps(value) is not None if kind == "speed" else units.to_bytes(value) is not None
    if not ok:
        raise HTTPException(400, f"{value!s}: add a unit, for example "
                                 + ("500 MB/s or 2 GB/s (0 = no limit)" if kind == "speed" else "20 TB (0 = none)"))
    return value


@app.put("/api/vars")
def put_vars(body: VarsIn) -> dict:
    for k, v in body.vars.items():
        v = _unit_var(k, v, state.cfg["vars"].get(k, ""))
        state.vars[k] = coerce_var(v, state.cfg["vars"].get(k, ""))
    return {"vars": state.vars, "resolved_vars": _masked_vars(state.provisioner.effective_vars(state.cfg, state.vars))}


class AvailabilityIn(BaseModel):
    tenant_name: str


@app.post("/api/vars/availability")
async def check_availability(body: AvailabilityIn) -> dict:
    """Read-only: are the names onboarding would use for this tenant name free on the VMS?"""
    from . import availability
    name = body.tenant_name.strip()
    if not name:
        raise HTTPException(400, "Type a tenant name first")
    p = state.provisioner
    if p.running_all:
        raise HTTPException(409, "Tenant onboarding is running - wait for it to finish")
    eff = p.effective_vars(state.cfg, {**state.vars, "tenant_name": name})
    return await availability.check(VMSClient(state.cfg), state.cfg, eff, p.outputs)


@app.post("/api/vars/save")
def save_vars() -> dict:
    """Write the current Tab 1 values to the test site's config.yaml as its defaults.
    A value that still equals an ${env:...} reference's value keeps the reference (no secrets written)."""
    data = config_store.read_raw(config_path())["data"]
    raw_vars = data.setdefault("vars", {})
    changed = []
    for k, v in state.vars.items():
        raw = raw_vars.get(k)
        if isinstance(raw, str) and "${env:" in raw and state.cfg["vars"].get(k) == v:
            continue
        if raw != v:
            raw_vars[k] = v
            changed.append(k)
    if not changed:
        return {"ok": True, "changed": [], "backup": None}
    res = config_store.save_data(config_path(), data)
    if not res["ok"]:
        raise HTTPException(400, {"errors": res["errors"]})
    state.load(keep_vars=True)
    return {"ok": True, "changed": changed, "backup": res.get("backup")}


# ---------------------------------------------------------------- step 1: VMS

VMS_FIELDS = ("url", "api_base", "auth_type", "api_token", "username", "password", "token_endpoint",
              "verify_ssl", "timeout_seconds", "health_endpoint")


@app.get("/api/vms/settings")
def vms_settings() -> dict:
    """Raw values from the config file (an ${env:...} reference stays a reference)."""
    raw = config_store.read_raw(config_path())["data"].get("vms") or {}
    return {k: raw.get(k) for k in VMS_FIELDS}


class VmsIn(BaseModel):
    vms: dict | None = None


def _clean_vms(d: dict) -> dict:
    out = {k: v for k, v in d.items() if k in VMS_FIELDS}
    if "verify_ssl" in out:
        out["verify_ssl"] = out["verify_ssl"] in (True, "true", "on", 1, "1")
    if "timeout_seconds" in out:
        try:
            out["timeout_seconds"] = float(out["timeout_seconds"])
            if out["timeout_seconds"].is_integer():
                out["timeout_seconds"] = int(out["timeout_seconds"])
        except (TypeError, ValueError):
            raise HTTPException(400, "timeout_seconds must be a number")
    if "url" in out:
        out["url"] = str(out["url"]).strip().rstrip("/")
        if not out["url"].startswith(("http://", "https://")):
            raise HTTPException(400, "URL must start with https:// (or http://)")
    return out


@app.put("/api/vms/settings")
def put_vms_settings(body: VmsIn) -> dict:
    data = config_store.read_raw(config_path())["data"]
    data.setdefault("vms", {}).update(_clean_vms(body.vms or {}))
    res = config_store.save_data(config_path(), data)
    if not res["ok"]:
        raise HTTPException(400, {"errors": res["errors"]})
    state.load(keep_vars=True)
    return {"ok": True, "backup": res.get("backup"), "warnings": state.warnings, "settings": vms_settings()}


@app.post("/api/vms/test")
async def vms_test(body: VmsIn | None = None) -> dict:
    cfg = state.cfg
    if body and body.vms:  # test values typed in the form before saving them
        missing: set = set()
        cfg = {**state.cfg, "vms": {**state.cfg["vms"], **_expand_env(_clean_vms(body.vms), missing)}}
    client = VMSClient(cfg)
    try:
        r = await client.request("GET", cfg["vms"].get("health_endpoint", "/clusters/"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "url": client.full_url("")}
    summary = r["body"]
    items = summary.get("results") if isinstance(summary, dict) and "results" in summary else summary
    if isinstance(items, list) and items and isinstance(items[0], dict):
        summary = {k: items[0].get(k) for k in ("name", "sw_version", "state", "guid") if k in items[0]}
    return {"ok": r["ok"], "status": r["status"], "url": r["url"], "summary": summary}


class VipCheckIn(BaseModel):
    prefix: str | None = None   # "a.b.c": also map this /24, even when it is outside the allowed ranges


@app.post("/api/vip/check")
async def vip_check(body: VipCheckIn | None = None) -> dict:
    try:
        pool = state.provisioner.outputs.get("vippool")
        return await state.provisioner.vip_check(state.cfg, map_only=isinstance(pool, dict) and pool.get("id") is not None,
                                                 prefix=body.prefix if body else None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"{type(e).__name__}: {e}")


VIP_DEFAULTS = {"ip_count": 5, "subnet_cidr": 16, "vlan": 0, "auto_select": True}


class VipSettingsIn(BaseModel):
    ip_count: str | int = 5
    subnet_cidr: str | int = 16
    vlan: str | int = 0
    auto_select: bool = True   # True: step 1 picks the first free block; False: use the range chosen on the IP map
    save: bool = False   # also write them to the site's config.yaml as the new defaults


def _int_field(v, name: str, lo: int, hi: int) -> int:
    try:
        n = int(str(v).strip().lstrip("/"))
    except ValueError:
        raise HTTPException(400, f"{name} must be a whole number")
    if not lo <= n <= hi:
        raise HTTPException(400, f"{name} must be between {lo} and {hi}")
    return n


@app.get("/api/vip/settings")
def get_vip_settings() -> dict:
    vp = state.cfg.get("vip_pool", {})
    out = {k: vp.get(k, d) for k, d in VIP_DEFAULTS.items()}
    # the networks the pool may use, so the screen can check a typed prefix before asking the cluster
    out["ranges"] = [{"start": str(r.get("start", "")), "end": str(r.get("end", ""))}
                     for r in (vp.get("ranges") or []) if isinstance(r, dict)]
    return out


@app.put("/api/vip/settings")
def put_vip_settings(body: VipSettingsIn) -> dict:
    vals = {
        "ip_count": _int_field(body.ip_count, "Number of IPs", 5, 1024),
        "subnet_cidr": _int_field(body.subnet_cidr, "Subnet CIDR", 1, 32),
        "vlan": _int_field(body.vlan, "VLAN", 0, 4094),
        "auto_select": bool(body.auto_select),
    }
    state.vip_overrides = vals
    state.cfg["vip_pool"].update(vals)
    backup = None
    if body.save:
        data = config_store.read_raw(config_path())["data"]
        data.setdefault("vip_pool", {}).update(vals)
        res = config_store.save_data(config_path(), data)
        if not res["ok"]:
            raise HTTPException(400, {"errors": res["errors"]})
        backup = res.get("backup")
    state.sync_tenant()  # keep tenants.yaml in step if a tenant is being onboarded
    return {**vals, "saved": body.save, "backup": backup}


class VipAllowIn(BaseModel):
    prefix: str   # "a.b.c"


@app.post("/api/vip/allow")
def vip_allow(body: VipAllowIn) -> dict:
    """Add a.b.1 - a.b.c.254 to vip_pool.ranges ("Ranges the pool may use") in the site's config.yaml.
    The old file is kept as a backup, like every other save."""
    net = ipam.prefix_net(body.prefix)
    if net is None:
        raise HTTPException(400, "Type the first three parts of an address, for example 192.0.2")
    pfx = ipam.int2ip(net << 8).rsplit(".", 1)[0]
    rng = {"start": f"{pfx}.1", "end": f"{pfx}.254"}
    data = config_store.read_raw(config_path())["data"]
    vp = data.setdefault("vip_pool", {})
    ranges = vp.get("ranges") if isinstance(vp.get("ranges"), list) else []
    lo, hi = ipam.ip2int(rng["start"]), ipam.ip2int(rng["end"])
    for r in ranges:
        try:
            if ipam.ip2int(str(r["start"])) <= hi and ipam.ip2int(str(r["end"])) >= lo:
                return {"ok": True, "added": None, "ranges": ranges, "backup": None}   # already allowed (in part)
        except Exception:  # noqa: BLE001 - a broken row is reported by the config check, not here
            continue
    vp["ranges"] = ranges + [rng]
    out = _after_save(config_store.save_data(config_path(), data))
    return {**out, "added": rng, "ranges": vp["ranges"]}


class VipSelectIn(BaseModel):
    start: str | None = None


@app.post("/api/vip/select")
async def vip_select(body: VipSelectIn) -> dict:
    p = state.provisioner
    previous = p.vip_choice
    p.vip_choice = body.start or None
    if body.start:  # picking a range on the map means manual selection for this session
        state.vip_overrides["auto_select"] = False
        state.cfg["vip_pool"]["auto_select"] = False
    res = await vip_check()
    if body.start:
        if res.get("proposal"):
            p.vip_choice = res["proposal"]["start"]   # the block actually chosen (a click may have been snapped)
        elif previous and previous != body.start:
            # the clicked IP can't start a block: keep the earlier choice instead of ending up with none
            p.vip_choice = previous
            res = {**await vip_check(), "rejected": body.start}
            res["warnings"] = [f"{body.start} is not inside a run of {res['ip_count']} free IPs - kept "
                               f"{previous}"] + [w for w in res.get("warnings", []) if body.start not in w]
    p._save_state()
    return res


@app.get("/api/vip/current")
async def vip_current() -> dict:
    """The VIP IPs for the VIP Pool card: the pool on the VMS once it exists (read live), otherwise the chosen range."""
    from . import ipam
    p = state.provisioner
    vp = state.cfg.get("vip_pool", {})
    count = max(ipam.MIN_IPS, int(vp.get("ip_count", ipam.MIN_IPS)))
    out: dict = {"auto": bool(vp.get("auto_select", True)), "count": count, "pool": None, "choice": None}
    if p.vip_choice:
        try:
            a = ipam.ip2int(p.vip_choice)
            out["choice"] = {"start": p.vip_choice, "end": ipam.int2ip(a + count - 1), "count": count}
        except ValueError:
            pass
    pool = p.outputs.get("vippool") if isinstance(p.outputs.get("vippool"), dict) else None
    if pool and pool.get("id") is not None:
        rec = {"id": pool["id"], "name": pool.get("name"), "ip_ranges": pool.get("ip_ranges"), "live": False}
        try:
            r = await VMSClient(state.cfg).request("GET", f"/vippools/{pool['id']}/")
            if r["ok"] and isinstance(r["body"], dict):
                b = r["body"]
                rec.update(name=b.get("name", rec["name"]), ip_ranges=b.get("ip_ranges"), live=True,
                           subnet_cidr=b.get("subnet_cidr"), vlan=b.get("vlan"), state=b.get("state"))
            elif r["status"] == 404:
                rec["error"] = "not found on the VMS any more"
            else:
                rec["error"] = f"VMS answered HTTP {r['status']}"
        except Exception as e:  # noqa: BLE001
            rec["error"] = f"{type(e).__name__}: {e}"
        rec["ips"] = ipam.expand(rec.get("ip_ranges"))
        out["pool"] = rec
    return out


class VipRangeIn(BaseModel):
    start: str
    end: str


@app.post("/api/vip/range")
async def vip_set_range(body: VipRangeIn) -> dict:
    """A typed VIP range. Before the VIP pool exists: the range step 1 will use (manual selection, the number of IPs
    follows the range). Once it exists: change the pool's ip_ranges on the VMS (PATCH /vippools/{id}/)."""
    from . import ipam
    try:
        a, b = ipam.ip2int(body.start), ipam.ip2int(body.end)
    except ValueError:
        raise HTTPException(400, "Start and end must be IPv4 addresses, e.g. 10.20.0.10")
    if b < a:
        raise HTTPException(400, "The end IP must not be before the start IP")
    count = b - a + 1
    if not ipam.MIN_IPS <= count <= 1024:
        raise HTTPException(400, f"A VIP pool needs {ipam.MIN_IPS} to 1024 IPs - this range has {count}")
    start, end = ipam.int2ip(a), ipam.int2ip(b)
    p = state.provisioner
    pool = p.outputs.get("vippool") if isinstance(p.outputs.get("vippool"), dict) else None

    if pool and pool.get("id") is not None:
        client = VMSClient(state.cfg)
        holders, _ = await ipam.list_holders(client)
        others = [h for h in holders if not (h["kind"] == "VIP pool" and h["name"] == pool.get("name"))]
        used = ipam.used_map(others)
        clash = next((n for n in range(a, b + 1) if n in used), None)
        if clash is not None:
            raise HTTPException(400, f"{ipam.int2ip(clash)} is already used by {used[clash]} - choose another range")
        r = await client.request("PATCH", f"/vippools/{pool['id']}/", body={"ip_ranges": [[start, end]]})
        if not r["ok"]:
            raise HTTPException(502, f"The VMS refused the change: HTTP {r['status']} {str(r['body'])[:300]}")
        p.outputs["vippool"] = {**pool, "ip_ranges": [[start, end]]}
        p.outputs["vip"] = {"start": start, "end": end, "count": count, "ips": ipam.expand([[start, end]])}
        state.vip_overrides["ip_count"] = count
        state.cfg["vip_pool"]["ip_count"] = count
        p._save_state()
        state.sync_tenant()
        return {"changed_on_vms": True, **await vip_current()}

    # not created yet: manual selection of exactly this range
    vp = state.cfg["vip_pool"]
    prev = (p.vip_choice, vp.get("ip_count"), vp.get("auto_select", True))
    vp.update(ip_count=count, auto_select=False)
    state.vip_overrides.update(ip_count=count, auto_select=False)
    p.vip_choice = start
    res = await vip_check()
    got = res.get("proposal")
    if not got or got["start"] != start:
        p.vip_choice, vp["ip_count"], vp["auto_select"] = prev
        state.vip_overrides.update(ip_count=prev[1], auto_select=prev[2])
        cand = ", ".join(f"{r['start']} – {r['end']}" for r in res.get("candidate_ranges", []))
        used = next((c["holder"] for c in res.get("cells", []) if a <= ipam.ip2int(c["ip"]) <= b and c.get("holder")), None)
        why = f"{used} holds part of it" if used else f"it must be free and inside the candidate ranges ({cand})"
        raise HTTPException(400, f"{start} – {end} can't be used: {why}")
    p._save_state()
    return {"changed_on_vms": False, "check": res, **await vip_current()}


@app.get("/api/provision/state")
async def provision_state() -> dict:
    # async on purpose: runs on the event loop, so it never reads a result while a step is mutating it
    p = state.provisioner
    return {"results": p.results, "running_all": p.running_all, "created": list(p.outputs.keys()), "vip_choice": p.vip_choice,
            "vip_ips": p.vip_ips()}


@app.post("/api/provision/run-all")
async def provision_run_all() -> dict:
    res = await state.provisioner.run_all(state.cfg, state.vars)
    rec = state.sync_tenant()
    return {"results": res, "tenant": rec and TenantStore.key(rec)}


@app.post("/api/provision/step/{step_id}")
async def provision_step(step_id: str) -> dict:
    res = await state.provisioner.run_step(state.cfg, state.vars, _step(step_id))
    state.sync_tenant()
    return res


@app.post("/api/provision/cleanup")
async def provision_cleanup() -> dict:
    before = state.sync_tenant()  # make sure the record is current before objects disappear
    res = await state.provisioner.cleanup(state.cfg, state.vars)
    if before:
        removed = [r["id"] for r in res if r["status"] == "passed"]
        if "tenant" in removed:
            state.tenants.update(TenantStore.key(before), status="deleted", deleted_at=results_now(),
                                 objects=[], steps={k: "deleted" for k in before.get("steps", {})})
        elif removed:
            state.tenants.update(TenantStore.key(before), status="partial",
                                 note=f"cleanup removed: {', '.join(removed)}; some objects remain")
    return {"results": res}


def results_now() -> str:
    from .vms import now_iso
    return now_iso()


# ---------------------------------------------------------------- tenants

@app.get("/api/tenants")
def list_tenants() -> dict:
    ts = state.tenants.load()
    return {"path": str(state.tenants.path), "tenants": [{**_public_tenant(t), "key": TenantStore.key(t)} for t in ts]}


def _public_tenant(t: dict) -> dict:
    """A tenant record without its saved secrets: the admin password and the S3 secret key are only sent by
    /api/tenants/secrets, when the user clicks Show or Copy."""
    out = {**t}
    for part, key in (("admin", "password"), ("s3", "secret_key")):
        if isinstance(out.get(part), dict) and key in out[part]:
            out[part] = {k: v for k, v in out[part].items() if k != key}
    return out


class TenantKeyIn(BaseModel):
    key: str


@app.post("/api/tenants/verify")
async def verify_tenant(body: TenantKeyIn) -> dict:
    rec = next((t for t in state.tenants.load() if TenantStore.key(t) == body.key), None)
    if not rec:
        raise HTTPException(404, "Unknown tenant")
    if rec.get("vms") != str(state.cfg["vms"].get("url", "")).rstrip("/"):
        raise HTTPException(400, f"This tenant is on {rec.get('vms')}, but the app is connected to "
                                 f"{state.cfg['vms'].get('url')}")
    client = VMSClient(state.cfg)
    checks = {}
    for obj in rec.get("objects") or []:
        try:
            r = await client.request("GET", obj["endpoint"])
            checks[obj["step"]] = "present" if r["ok"] else ("missing" if r["status"] == 404 else f"HTTP {r['status']}")
        except Exception as e:  # noqa: BLE001
            checks[obj["step"]] = f"error: {type(e).__name__}"
    ok = bool(checks) and all(v == "present" for v in checks.values())
    return state.tenants.update(body.key, verified_at=results_now(), verify=checks,
                                verify_ok=ok) or {}


@app.post("/api/tenants/verify/stream")
async def verify_tenant_stream(body: TenantKeyIn):
    """Same check as /api/tenants/verify, streamed as NDJSON so the UI can show each step as it happens:
    connect → one GET per recorded object → saved."""
    import time
    from fastapi.responses import StreamingResponse
    rec = next((t for t in state.tenants.load() if TenantStore.key(t) == body.key), None)
    if not rec:
        raise HTTPException(404, "Unknown tenant")
    vms_url = str(state.cfg["vms"].get("url", "")).rstrip("/")
    if rec.get("vms") != vms_url:
        raise HTTPException(400, f"This tenant is on {rec.get('vms')}, but the app is connected to {vms_url}")
    objects = [o for o in rec.get("objects") or [] if o.get("endpoint")]

    async def gen():
        def line(d: dict) -> bytes:
            return (json.dumps(d) + "\n").encode()
        client = VMSClient(state.cfg)
        yield line({"t": "start", "vms": vms_url, "objects": [{"step": o["step"], "name": o.get("name", o["step"]),
                                                               "endpoint": o["endpoint"]} for o in objects]})
        # 1. can we reach the VMS at all?
        yield line({"t": "connect", "s": "checking"})
        t0 = time.monotonic()
        try:
            r = await client.request("GET", state.cfg["vms"].get("health_endpoint", "/clusters/"))
            ok = r["ok"]
            info = r["body"]
            items = info.get("results") if isinstance(info, dict) and "results" in info else info
            c = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
            detail = " · ".join(str(x) for x in (c.get("name"), c.get("sw_version")) if x) if ok else f"HTTP {r['status']}"
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {e}"
        yield line({"t": "connect", "s": "ok" if ok else "failed", "detail": detail,
                    "ms": round((time.monotonic() - t0) * 1000)})
        if not ok:
            yield line({"t": "done", "ok": False, "connect_failed": True})
            return
        # 2. every object onboarding created
        checks = {}
        for o in objects:
            yield line({"t": "check", "step": o["step"], "s": "checking"})
            t0 = time.monotonic()
            found = None
            try:
                r = await client.request("GET", o["endpoint"])
                res = "present" if r["ok"] else ("missing" if r["status"] == 404 else f"HTTP {r['status']}")
                if r["ok"] and isinstance(r["body"], dict):
                    b = r["body"]
                    found = {k: b.get(k) for k in ("id", "name", "username", "path", "state") if b.get(k) not in (None, "")}
            except Exception as e:  # noqa: BLE001
                res = f"error: {type(e).__name__}"
            checks[o["step"]] = res
            yield line({"t": "check", "step": o["step"], "s": res, "found": found,
                        "ms": round((time.monotonic() - t0) * 1000)})
        ok = bool(checks) and all(v == "present" for v in checks.values())
        state.tenants.update(body.key, verified_at=results_now(), verify=checks, verify_ok=ok)
        yield line({"t": "done", "ok": ok, "present": sum(v == "present" for v in checks.values()), "total": len(checks)})

    return StreamingResponse(gen(), media_type="application/x-ndjson")


def _tenant_on_this_vms(key: str) -> dict:
    rec = next((t for t in state.tenants.load() if TenantStore.key(t) == key), None)
    if not rec:
        raise HTTPException(404, "Unknown tenant")
    if rec.get("status") in sites.GONE:
        raise HTTPException(400, "This tenant was deleted from the VMS")
    if rec.get("vms") != str(state.cfg["vms"].get("url", "")).rstrip("/"):
        raise HTTPException(400, f"This tenant is on {rec.get('vms')}, but the app is connected to "
                                 f"{state.cfg['vms'].get('url')}")
    return rec


@app.get("/api/tenants/limits")
async def tenant_limits(key: str) -> dict:
    """Live state of the tenant's QoS and quota limits on the VMS."""
    from . import limits
    return await limits.read(VMSClient(state.cfg), _tenant_on_this_vms(key))


class LimitToggleIn(BaseModel):
    key: str
    kind: str          # "qos" | "quota"
    enabled: bool


@app.post("/api/tenants/limits")
async def toggle_tenant_limits(body: LimitToggleIn) -> dict:
    """Switch the tenant's QoS or quota limits off (values saved in tenants.yaml) or back on (saved values restored)."""
    from . import limits
    if body.kind not in ("qos", "quota"):
        raise HTTPException(400, "kind must be qos or quota")
    rec = _tenant_on_this_vms(body.key)
    try:
        st, new_limits = await limits.set_enabled(VMSClient(state.cfg), rec, body.kind, body.enabled)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    state.tenants.update(body.key, limits=new_limits)
    return {"kind": body.kind, **st, "saved": (new_limits.get(body.kind) or {}).get("saved")}


@app.get("/api/tenants/secrets")
def tenant_secrets(key: str) -> dict:
    """Admin password + S3 keys for one tenant, fetched only when the user clicks Show / Copy."""
    rec = next((t for t in state.tenants.load() if TenantStore.key(t) == key), None)
    if not rec:
        raise HTTPException(404, "Unknown tenant")
    vault = SecretVault.for_store(state.tenants)
    s = vault.get(key)
    p = state.provisioner
    if not s and (p.outputs.get("tenant") or {}).get("id") == rec.get("tenant_id") \
            and rec.get("vms") == str(state.cfg["vms"].get("url", "")).rstrip("/"):
        # tenant from the current run, onboarded before the vault existed: take the secrets from the run state
        state.sync_tenant()
        s = vault.get(key)
    return {"admin_password": s.get("admin_password") or (rec.get("admin") or {}).get("password"),
            "s3_access_key": s.get("s3_access_key") or (rec.get("s3") or {}).get("access_key"),
            "s3_secret_key": s.get("s3_secret_key") or (rec.get("s3") or {}).get("secret_key")}


@app.delete("/api/tenants")
def remove_tenant(key: str) -> dict:
    if not state.tenants.remove(key):
        raise HTTPException(404, "Unknown tenant")
    return {"ok": True}


@app.post("/api/provision/reset")
def provision_reset() -> dict:
    state.provisioner.reset()
    return {"ok": True}


@app.get("/api/provision/secrets")
def provision_secrets() -> dict:
    """Shown on demand in Tab 1: generated admin password and the S3 key pair."""
    p = state.provisioner
    keys = p.outputs.get("s3_keys") if isinstance(p.outputs.get("s3_keys"), dict) else {}
    return {"tenant_admin_password": p.effective_vars(state.cfg, state.vars).get("tenant_admin_password"),
            "s3_access_key": keys.get("access_key"), "s3_secret_key": keys.get("secret_key")}


@app.post("/api/provision/export")
def provision_export() -> dict:
    order = [s["id"] for s in state.cfg["provisioning"]["steps"]]
    res = [state.provisioner.results[i] for i in order if i in state.provisioner.results]
    if not res:
        raise HTTPException(400, "Nothing to export yet - run the steps first")
    eff = _masked_vars(state.provisioner.effective_vars(state.cfg, state.vars))
    return {"files": results.export_provisioning(res, eff, state.cfg["vms"].get("url", ""))}


# ---------------------------------------------------------------- step 2/3: SSH

class SessionIn(BaseModel):
    client: str | None = None          # name of a client from the config
    custom: dict | None = None         # {name, host, port, username, password} typed in the UI
    save: bool = False                 # also add the custom host to the site's client list


# ---- saved SSH clients: the entry goes to config.yaml `clients:`, its password to a hidden file (mode 600)

def _client_secrets_path() -> Path:
    return config_path().parent / ".client-secrets.json"


def _client_secrets() -> dict[str, str]:
    try:
        return json.loads(_client_secrets_path().read_text())
    except (FileNotFoundError, ValueError, NoSiteError):
        return {}


def _write_client_secrets(data: dict[str, str]) -> None:
    p = _client_secrets_path()
    p.touch(mode=0o600, exist_ok=True)
    p.chmod(0o600)
    p.write_text(json.dumps(data, indent=2))


def save_client(custom: dict) -> dict:
    """Add (or update, matched by name) a client in config.yaml. Returns the stored entry."""
    ssh = state.cfg["ssh"]
    host = str(custom.get("host") or "").strip()
    if not host:
        raise HTTPException(400, "Host is required")
    name = str(custom.get("name") or "").strip() or host
    entry: dict = {"name": name, "host": host}
    port = str(custom.get("port") or "").strip()
    if port and int(_int_field(port, "Port", 1, 65535)) != int(ssh.get("port", 22)):
        entry["port"] = int(port)
    user = str(custom.get("username") or "").strip()
    if user and user != ssh.get("username"):
        entry["username"] = user

    data = config_store.read_raw(config_path())["data"]
    clients = data.get("clients") or []
    idx = next((i for i, c in enumerate(clients) if c.get("name") == name), None)
    if idx is None:
        clients.append(entry)
    else:
        clients[idx] = {**{k: v for k, v in clients[idx].items() if k not in ("port", "username")}, **entry}
    data["clients"] = clients
    res = config_store.save_data(config_path(), data)
    if not res["ok"]:
        raise HTTPException(400, {"errors": res["errors"]})

    secrets = _client_secrets()
    if custom.get("password"):
        secrets[name] = custom["password"]
        _write_client_secrets(secrets)

    # update the loaded config in place (a full reload would also reset the onboarding state)
    live = [c for c in state.cfg["clients"] if c["name"] != name]
    stored = clients[idx] if idx is not None else entry
    live.insert(idx if idx is not None else len(live), dict(stored))
    state.cfg["clients"] = live
    return stored


@app.post("/api/clients")
def add_client(body: dict) -> dict:
    return {"client": save_client(body), "clients": get_config()["clients"]}


@app.delete("/api/clients/{name}")
def delete_client(name: str) -> dict:
    data = config_store.read_raw(config_path())["data"]
    clients = data.get("clients") or []
    if not any(c.get("name") == name for c in clients):
        raise HTTPException(404, f"No saved client named {name}")
    data["clients"] = [c for c in clients if c.get("name") != name]
    res = config_store.save_data(config_path(), data)
    if not res["ok"]:
        raise HTTPException(400, {"errors": res["errors"]})
    secrets = _client_secrets()
    if secrets.pop(name, None) is not None:
        _write_client_secrets(secrets)
    state.cfg["clients"] = [c for c in state.cfg["clients"] if c["name"] != name]
    return {"ok": True, "clients": get_config()["clients"]}


class ClientEditIn(BaseModel):
    name: str = ""
    host: str = ""
    port: str | int | None = None
    username: str = ""
    password: str = ""                 # empty = keep the saved one
    clear_password: bool = False       # forget the saved password (use the ssh: default)


@app.put("/api/clients/{old_name}")
def edit_client(old_name: str, body: ClientEditIn) -> dict:
    """Change a saved client (name, host, port, user, password). Open consoles keep their current connection."""
    ssh = state.cfg["ssh"]
    data = config_store.read_raw(config_path())["data"]
    clients = data.get("clients") or []
    idx = next((i for i, c in enumerate(clients) if c.get("name") == old_name), None)
    if idx is None:
        raise HTTPException(404, f"No saved client named {old_name}")
    host = body.host.strip()
    if not host:
        raise HTTPException(400, "Host is required")
    name = body.name.strip() or host
    if name != old_name and any(c.get("name") == name for c in clients):
        raise HTTPException(400, f"Another saved client is already called “{name}”")
    entry = {k: v for k, v in clients[idx].items() if k not in ("name", "host", "port", "username")}
    entry = {"name": name, "host": host, **entry}
    port = str(body.port or "").strip()
    if port and int(_int_field(port, "Port", 1, 65535)) != int(ssh.get("port", 22)):
        entry["port"] = int(port)
    user = body.username.strip()
    if user and user != ssh.get("username"):
        entry["username"] = user
    if body.clear_password:
        entry.pop("password", None)
    clients[idx] = entry
    data["clients"] = clients
    res = config_store.save_data(config_path(), data)
    if not res["ok"]:
        raise HTTPException(400, {"errors": res["errors"]})
    secrets = _client_secrets()
    old_secret = secrets.pop(old_name, None)
    if body.password:
        secrets[name] = body.password
    elif old_secret is not None and not body.clear_password:
        secrets[name] = old_secret
    _write_client_secrets(secrets)
    live = list(state.cfg["clients"])
    li = next((i for i, c in enumerate(live) if c["name"] == old_name), None)
    if li is None:
        live.append(dict(entry))
    else:
        live[li] = dict(entry)
    state.cfg["clients"] = live
    return {"client": entry, "clients": get_config()["clients"]}


class ClientTestIn(ClientEditIn):
    saved: str = ""                    # start from this saved client; the fields above override it


def _effective_client(body: ClientTestIn) -> dict:
    ssh = state.cfg["ssh"]
    base = next((c for c in state.cfg["clients"] if c["name"] == body.saved), None) if body.saved else None
    if body.saved and base is None:
        raise HTTPException(404, f"No saved client named {body.saved}")
    base = dict(base or {})
    host = body.host.strip() or base.get("host", "")
    if not host:
        raise HTTPException(400, "Host is required")
    port = str(body.port or "").strip() or base.get("port") or ssh.get("port", 22)
    if body.password:
        pw, src = body.password, "typed"
    elif not body.clear_password and body.saved and body.saved in _client_secrets():
        pw, src = _client_secrets()[body.saved], "saved"
    elif not body.clear_password and base.get("password"):
        pw, src = base["password"], "config"
    else:
        pw, src = ssh.get("password", ""), "config"
    return {"host": host, "port": int(_int_field(str(port), "Port", 1, 65535)),
            "username": body.username.strip() or base.get("username") or ssh.get("username", "root"),
            "password": pw or "", "password_source": src if pw else "keys"}


@app.post("/api/clients/test")
async def test_client(body: ClientTestIn):
    """Check a client step by step (NDJSON): name lookup → TCP port + SSH banner → login → a command → sudo.
    Uses the same SSH options as the consoles. Nothing is changed on the client."""
    import asyncio
    import socket
    import time
    import asyncssh
    from fastapi.responses import StreamingResponse
    cl = _effective_client(body)
    timeout = float(state.cfg["ssh"].get("connect_timeout_seconds", 15))

    def line(d: dict) -> bytes:
        return (json.dumps(d) + "\n").encode()

    def why(e: BaseException) -> str:
        if isinstance(e, asyncio.TimeoutError):
            return f"no answer within {timeout:g} s - host down, firewall, or VPN not connected?"
        if isinstance(e, socket.gaierror):
            return "host name not found (DNS)"
        if isinstance(e, ConnectionRefusedError):
            return f"connection refused - nothing is listening on port {cl['port']}"
        if isinstance(e, asyncssh.PermissionDenied):
            return "login refused - wrong username or password" if cl["password"] else \
                ("login refused - this client has no password (none saved, and the config's ssh password is empty) and "
                 "no SSH key was accepted. Use ✎ Edit to enter the password, then test again")
        return f"{type(e).__name__}: {e}"

    async def gen():
        ms = lambda t0: round((time.monotonic() - t0) * 1000)  # noqa: E731
        yield line({"t": "start", "host": cl["host"], "port": cl["port"], "username": cl["username"],
                    "auth": cl["password_source"]})
        # 1. name lookup
        yield line({"t": "step", "id": "dns", "s": "running"}); t0 = time.monotonic()
        try:
            infos = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
                cl["host"], cl["port"], type=socket.SOCK_STREAM), timeout)
            ips = list(dict.fromkeys(i[4][0] for i in infos))
            yield line({"t": "step", "id": "dns", "s": "ok", "ms": ms(t0), "detail": ", ".join(ips[:4])})
        except Exception as e:  # noqa: BLE001
            yield line({"t": "step", "id": "dns", "s": "failed", "detail": why(e)}); yield line({"t": "done", "ok": False}); return
        # 2. TCP port + SSH banner
        yield line({"t": "step", "id": "tcp", "s": "running"}); t0 = time.monotonic()
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(cl["host"], cl["port"]), timeout)
            try:
                banner = (await asyncio.wait_for(r.readline(), 5)).decode(errors="replace").strip()
            except asyncio.TimeoutError:
                banner = ""
            w.close()
            if banner and not banner.startswith("SSH-"):
                yield line({"t": "step", "id": "tcp", "s": "failed", "ms": ms(t0),
                            "detail": f"port {cl['port']} is open but it is not SSH: {banner[:80]}"})
                yield line({"t": "done", "ok": False}); return
            yield line({"t": "step", "id": "tcp", "s": "ok", "ms": ms(t0),
                        "detail": f"port {cl['port']} open" + (f" · {banner[:80]}" if banner else "")})
        except Exception as e:  # noqa: BLE001
            yield line({"t": "step", "id": "tcp", "s": "failed", "detail": why(e)}); yield line({"t": "done", "ok": False}); return
        # 3. SSH login (same options as the consoles)
        yield line({"t": "step", "id": "auth", "s": "running"}); t0 = time.monotonic()
        try:
            conn = await asyncio.wait_for(asyncssh.connect(
                cl["host"], port=cl["port"], username=cl["username"], password=cl["password"] or None,
                known_hosts=None, **({"client_keys": (), "agent_path": None} if cl["password"] else {})), timeout)
            yield line({"t": "step", "id": "auth", "s": "ok", "ms": ms(t0),
                        "detail": f"logged in as {cl['username']} with " +
                                  ("an SSH key" if not cl["password"] else "the password")})
        except Exception as e:  # noqa: BLE001
            yield line({"t": "step", "id": "auth", "s": "failed", "detail": why(e)}); yield line({"t": "done", "ok": False}); return
        try:
            # 4. a harmless command
            yield line({"t": "step", "id": "cmd", "s": "running"}); t0 = time.monotonic()
            try:
                jcmd = 'hostname; uname -sr; (. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME") || echo'
                jr = journal.start(SimpleNamespace(client=cl), jcmd, source="Test connection")
                res = await asyncio.wait_for(conn.run(jcmd, check=False), 20)
                journal.end(jr, res.exit_status, str(res.stdout or "") + str(res.stderr or ""))
                out = [x.strip() for x in str(res.stdout or "").splitlines()]
                detail = " · ".join(x for x in out if x) or "(no output)"
                yield line({"t": "step", "id": "cmd", "s": "ok" if res.exit_status == 0 else "failed", "ms": ms(t0),
                            "detail": detail if res.exit_status == 0 else f"exit {res.exit_status}: {str(res.stderr)[:120]}"})
            except Exception as e:  # noqa: BLE001
                yield line({"t": "step", "id": "cmd", "s": "failed", "detail": why(e)}); yield line({"t": "done", "ok": False}); return
            # 5. sudo (presets such as mount and package install need it) - a warning only
            yield line({"t": "step", "id": "sudo", "s": "running"}); t0 = time.monotonic()
            try:
                jr = journal.start(SimpleNamespace(client=cl), "sudo -n true", source="Test connection")
                r1 = await asyncio.wait_for(conn.run("sudo -n true", check=False), 15)
                journal.end(jr, r1.exit_status, str(r1.stdout or "") + str(r1.stderr or ""))
                if r1.exit_status == 0:
                    yield line({"t": "step", "id": "sudo", "s": "ok", "ms": ms(t0), "detail": "sudo works without a password prompt"})
                else:
                    yield line({"t": "step", "id": "sudo", "s": "warn", "ms": ms(t0),
                                "detail": "sudo asks for a password - presets that use sudo will prompt in the console"})
            except Exception as e:  # noqa: BLE001
                yield line({"t": "step", "id": "sudo", "s": "warn", "detail": why(e)})
        finally:
            conn.close()
        yield line({"t": "done", "ok": True})

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.post("/api/sessions")
def create_session(body: SessionIn) -> dict:
    ssh = state.cfg["ssh"]
    if body.custom and body.save:
        body = SessionIn(client=save_client(body.custom)["name"])
    if body.client:
        cl = next((c for c in state.cfg["clients"] if c["name"] == body.client), None)
        if not cl:
            raise HTTPException(404, f"Unknown client {body.client}")
        base = dict(cl)
        if not base.get("password") and body.client in _client_secrets():
            base["password"] = _client_secrets()[body.client]
    elif body.custom and body.custom.get("host"):
        base = {k: v for k, v in body.custom.items() if v not in (None, "")}
        base.setdefault("name", base["host"])
    else:
        raise HTTPException(400, "client or custom.host is required")
    client = {
        "name": base["name"],
        "host": base["host"],
        "port": int(base.get("port", ssh.get("port", 22))),
        "username": base.get("username", ssh.get("username", "root")),
        "password": base.get("password", ssh.get("password", "")),
    }
    for k in ("use_sudo", "vip"):
        if k in base:
            client[k] = base[k]
    sess = state.sessions.create(client, ssh)
    sess.origin = body.client or None  # lets a page reopen it after a server restart
    return sess.info()


@app.get("/api/sessions")
def list_sessions() -> list[dict]:
    return [s.info() for s in state.sessions.sessions.values()]


@app.delete("/api/sessions/{sid}")
async def delete_session(sid: str) -> dict:
    await state.sessions.remove(sid)
    return {"ok": True}


def _session(sid: str) -> Session:
    s = state.sessions.sessions.get(sid)
    if not s:
        raise HTTPException(404, "Unknown session (it was closed, or the server restarted)")
    return s


@app.post("/api/sessions/{sid}/disconnect")
async def disconnect_session(sid: str) -> dict:
    s = _session(sid)
    if s.busy:
        raise HTTPException(409, "A preset is running on this console - wait for it to finish")
    await s.disconnect()
    return s.info()


@app.post("/api/sessions/{sid}/reconnect")
async def reconnect_session(sid: str) -> dict:
    s = _session(sid)
    await s.ensure_connected()
    return s.info()


class SessionUpdateIn(BaseModel):
    selected: bool


@app.put("/api/sessions/{sid}")
def update_session(sid: str, body: SessionUpdateIn) -> dict:
    s = _session(sid)
    s.selected = body.selected
    return s.info()


@app.websocket("/ws/terminal/{sid}")
async def terminal(ws: WebSocket, sid: str) -> None:
    await ws.accept()
    s = state.sessions.sessions.get(sid)
    if not s:
        await ws.send_json({"type": "gone"})
        await ws.close()
        return
    await state.sessions.attach(s, ws)


def _ctx_for(s: Session, index: int) -> dict:
    """Template context for one client: provisioning outputs, vars, cfg, client (incl. its VIP)."""
    base = state.provisioner.context(state.cfg, state.vars)
    # Once onboarding has created the view, mount that view. vars.view_path follows the tenant name typed in
    # Tab 1, which is session-only: after a restart it falls back to config.yaml and no longer matches.
    view = base.get("view")
    if isinstance(view, dict) and view.get("path"):
        base["vars"] = {**base["vars"], "view_path": view["path"]}
    # ${tenant_vip.start} / ${tenant_vip.end}: the VIP pool this site's onboarding created
    # (falls back to the VIP check's choice before the pool exists)
    pool = base.get("vippool")
    rng = pool.get("ip_ranges") if isinstance(pool, dict) else None
    if rng and isinstance(rng[0], (list, tuple)) and len(rng[0]) == 2:
        base["tenant_vip"] = {"start": rng[0][0], "end": rng[-1][1], "name": pool.get("name", "")}
    elif isinstance(base.get("vip"), dict) and base["vip"].get("start"):
        base["tenant_vip"] = {"start": base["vip"]["start"], "end": base["vip"]["end"], "name": ""}
    client = {k: v for k, v in s.client.items() if k != "password"}
    # the saved machine's data ports (localports=, 2.1.11): kept in its clients entry, not in the open console
    entry = next((c for c in state.cfg.get("clients") or [] if isinstance(c, dict)
                  and c.get("name") == (getattr(s, "origin", None) or client.get("name"))), None)
    if entry and entry.get("localports") and "localports" not in client:
        client["localports"] = entry["localports"]          # saved by hand on Data ports: wins
    elif "localports" not in client and lpm.AUTO.get(client.get("name")):
        client["localports"] = lpm.AUTO[client["name"]]     # found right before mounting (2.1.12)
    if "vip" not in client:
        vip = state.cfg.get("mount", {}).get("vip", "auto")
        if str(vip).lower() == "auto":
            ips = state.provisioner.vip_ips()
            if ips:
                client["vip"] = ips[index % len(ips)]  # spread clients over the pool
        else:
            try:
                client["vip"] = render(vip, base)
            except TemplateError:
                pass
    base["client"] = client
    return base


def _start(group: dict, session_ids: list[str]) -> dict:
    try:
        run = state.sessions.start_run(state.cfg, group, session_ids, _ctx_for,
                                       _masked_vars(state.provisioner.effective_vars(state.cfg, state.vars)))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"run_id": run["run_id"]}


class RunIn(BaseModel):
    group: str
    session_ids: list[str]


@app.post("/api/runs")
async def start_run(body: RunIn) -> dict:
    _no_plan_running()
    if _group(body.group).get("type") == "elbencho_s3":
        raise HTTPException(400, "Reload the page: this preset opens a dialog first")
    await _auto_localports(body.group, body.session_ids)
    return _start(_group(body.group), body.session_ids)


async def _auto_localports(group: str, session_ids: list[str]) -> None:
    """2.1.12: before the Mount presets, find each machine's data ports when localports is on and it has none saved.
    Read-only; the commands and what was picked go to that machine's console."""
    sec = {"mount": "mount", "mount_nfs4": "mount_nfs4"}.get(group)
    if not sec or not lpm.enabled(state.cfg.get(sec) or {}):
        return
    ips = state.provisioner.vip_ips() if state.provisioner else []
    rdma = "proto=rdma" in str((state.cfg.get(sec) or {}).get("options") or "")
    saved = {c.get("name"): c.get("localports") for c in state.cfg.get("clients") or [] if isinstance(c, dict)}
    for sid in session_ids:
        s = state.sessions.sessions.get(sid)
        if not s or s.status != "connected" or saved.get(s.origin or s.client.get("name")):
            continue
        d = await lpm.detect_for(s, vpc._sh, ips[0] if ips else None, rdma)
        await s.emit("\r\n── finding the data ports for localports ──\r\n" + lpm.detect_log(d).replace("\n", "\r\n") + "\r\n")


@app.get("/api/runs")
def list_runs() -> list[dict]:
    """Runs still in progress (a reloaded page resumes their status lines)."""
    return [{"run_id": r["run_id"], "group": r["group"], "label": r["label"], "status": r["status"]}
            for r in state.sessions.runs.values() if r["status"] == "running"]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    run = state.sessions.runs.get(run_id)
    if not run:
        raise HTTPException(404, "Unknown run")
    return run


# ---------------------------------------------------------------- packages

class PkgCheckIn(BaseModel):
    session_ids: list[str]


@app.post("/api/packages/check")
async def packages_check(body: PkgCheckIn) -> dict:
    pkg_cfg = state.cfg["packages"]
    group = {"id": "packages-check", "label": "Check packages", "sudo": False, "parse": "packages",
             "pkg_cfg": pkg_cfg, "delay_between_commands_seconds": 0,
             "commands": [{"run": packages.check_script(pkg_cfg),
                           "display": "check: " + ", ".join(p["name"] for p in packages.entries(pkg_cfg))}]}
    return _start(group, body.session_ids)


@app.get("/api/packages/status")
def packages_status() -> dict:
    return {sid: {"client": state.sessions.sessions[sid].client["name"], **st}
            for sid, st in state.sessions.pkg_status.items() if sid in state.sessions.sessions}


class PkgInstallIn(BaseModel):
    session_ids: list[str]
    mode: str = "missing"            # missing | update
    packages: list[str] | None = None


@app.post("/api/packages/install")
async def packages_install(body: PkgInstallIn) -> dict:
    _no_plan_running()
    if body.mode not in ("missing", "update"):
        raise HTTPException(400, "mode must be 'missing' or 'update'")
    pkg_cfg = state.cfg["packages"]
    per_session: dict[str, list] = {}
    errors = []
    for sid in body.session_ids:
        st = state.sessions.pkg_status.get(sid)
        if not st:
            continue
        try:
            cmds = packages.build_commands(pkg_cfg, st, body.mode, body.packages)
        except ValueError as e:
            errors.append(f"{state.sessions.sessions[sid].client['name']}: {e}")
            continue
        if cmds:
            per_session[sid] = cmds
    if not per_session:
        raise HTTPException(400, "; ".join(errors) or
                            ("Nothing to install - run 'Check packages' first" if body.mode == "missing"
                             else "Nothing to update"))
    label = "Install missing packages" if body.mode == "missing" else "Update packages"
    group = {"id": f"packages-{body.mode}", "label": label, "per_session": per_session}
    return _start(group, list(per_session))


class PkgActionIn(BaseModel):
    session_ids: list[str]
    package: str
    action: str                      # install | reinstall | uninstall


@app.post("/api/packages/action")
async def packages_action(body: PkgActionIn) -> dict:
    """Install, reinstall or uninstall one package on the given clients (those it applies to)."""
    _no_plan_running()
    pkg_cfg = state.cfg["packages"]
    per_session: dict[str, list] = {}
    errors = []
    for sid in body.session_ids:
        st = state.sessions.pkg_status.get(sid)
        if not st:
            continue
        try:
            cmd = packages.action_command(pkg_cfg, st, body.package, body.action)
        except ValueError as e:
            errors.append(f"{state.sessions.sessions[sid].client['name']}: {e}")
            continue
        if cmd:
            per_session[sid] = [cmd]
    if not per_session:
        raise HTTPException(400, "; ".join(dict.fromkeys(errors)) or
                            f"Nothing to {body.action}: '{body.package}' is "
                            f"{'already installed' if body.action == 'install' else 'not installed'} on these clients"
                            " (or run 'Check packages' first)")
    label = f"{body.action.capitalize()} {body.package}"
    group = {"id": f"packages-{body.action}", "label": label, "per_session": per_session}
    return _start(group, list(per_session))


# ---------------------------------------------------------------- Elbencho S3 Write / Read

class S3RunIn(BaseModel):
    group: str
    session_ids: list[str]
    values: dict[str, str] = {}      # dialog edits; empty = the elbencho_s3 config section


def _es3_prepare(b: S3RunIn) -> dict:
    g = _group(b.group)
    if g.get("type") != "elbencho_s3":
        raise HTTPException(400, "Not an S3 preset")
    ss = [_session(i) for i in dict.fromkeys(b.session_ids)]
    if not ss:
        raise HTTPException(400, "No connected console is ticked ✓")
    for s in ss:
        if s.status != "connected":
            raise HTTPException(400, f"{s.client['name']} is not connected")
        if s.busy:
            raise HTTPException(409, f"{s.client['name']} is running something - wait for it to finish")
    hosts = [s.client["host"] for s in ss]
    if len(set(hosts)) != len(hosts):
        raise HTTPException(400, "The same client is ticked in two consoles - tick one console per client")
    cfg, ctx = state.cfg["elbencho_s3"], _ctx_for(ss[0], 0)
    out = state.provisioner.outputs
    obj = lambda k: out.get(k) if isinstance(out.get(k), dict) else {}  # noqa: E731
    v = {k: str(cfg[k] if cfg[k] is not None else "") for k in es3.DEFAULTS if k not in ("write_objects", "read_objects")}
    v["objects"] = str(cfg[f"{g['op']}_objects"])
    v.update({k: str(x).strip() for k, x in b.values.items()
              if k in ("endpoint", "bucket", "threads", "block_size", "object_size", "objects", "flags")})
    if not b.values.get("bucket") and obj("view").get("bucket"):
        v["bucket"] = obj("view")["bucket"]
    if v["endpoint"] in ("", "auto"):
        v["endpoint"] = vpc.bracket_endpoint(state.provisioner.vip_ips())
    try:
        v = {k: str(render(x, ctx)) for k, x in v.items()}
    except TemplateError as e:
        raise HTTPException(400, f"elbencho_s3: {e}")
    quota = obj("quota").get("hard_limit")
    keys = obj("s3_keys")
    res = {"g": g, "sessions": ss, "values": v, "keys": keys, "have_keys": bool(keys.get("access_key") and keys.get("secret_key")),
           "timeout": int(cfg["timeout_seconds"]), "plan": None, "error": ""}
    try:
        res["plan"] = es3.plan(g["op"], v, hosts, int(quota) if isinstance(quota, (int, float)) and quota > 0 else None)
    except ValueError as e:
        res["error"] = str(e)
    return res


@app.post("/api/elbencho-s3/plan")
def elbencho_s3_plan(b: S3RunIn) -> dict:
    r = _es3_prepare(b)
    return {"values": r["values"], "plan": r["plan"], "error": r["error"], "have_keys": r["have_keys"],
            "clients": [s.client["name"] for s in r["sessions"]]}


@app.post("/api/elbencho-s3/run")
async def elbencho_s3_run(b: S3RunIn) -> dict:
    _no_plan_running()
    r = _es3_prepare(b)
    if r["error"]:
        raise HTTPException(400, r["error"])
    if not r["have_keys"]:
        raise HTTPException(400, "No S3 keys: run onboarding (it creates the S3 user and keys)")
    ss, p, secret, access = r["sessions"], r["plan"], r["keys"]["secret_key"], r["keys"]["access_key"]
    master, names = ss[0], [s.client["name"] for s in ss]
    for s in ss:                       # nothing else may start on these consoles while the services run
        s.busy = True
    master.extra_secrets.add(secret)

    async def stop_all() -> None:
        try:
            await asyncio.gather(*(vpc._sh(s, es3.quit_cmd(p["port"]), timeout=30) for s in ss))
            await vpc._sh(master, es3.cleanup_cmd(), timeout=30)
        finally:
            master.extra_secrets.discard(secret)
            for s in ss[1:]:
                s.busy = False

    async def post(run: dict) -> None:
        try:
            for row in run.get("summary") or []:
                row["clients"] = names     # one result for all the clients: elbencho has already added them up
            run["elbencho_s3"] = {"master": names[0], "clients": names, "command": p["command"],
                                  "endpoint": r["values"]["endpoint"], "bucket": r["values"]["bucket"]}
        finally:
            await stop_all()

    try:
        started = await asyncio.gather(*(vpc._sh(s, es3.service_cmd(p["port"]), timeout=30) for s in ss))
        bad = [f"{s.client['name']}: {out or 'exit ' + str(rc)}" for s, (rc, out) in zip(ss, started) if rc != 0]
        if bad:
            raise HTTPException(400, "The elbencho service did not start (is elbencho installed, is port "
                                     f"{p['port']} free?) - " + "; ".join(bad))
        for path, text in ((es3.HOSTS, "".join(f"{h}:{p['port']}\n" for h in p["hosts"])), (es3.ENV, es3.env_file(access, secret))):
            rc, out = await vpc._sh(master, es3.write_file_cmd(path), input=text)
            if rc != 0:
                raise HTTPException(500, f"Could not write a file on {names[0]}: {out}")
        group = {**r["g"], "label": r["g"]["label"], "sudo": False, "delay_between_commands_seconds": 0,
                 "command_timeout_seconds": r["timeout"], "post": post,
                 "per_session": {master.id: [{"run": es3.run_cmd(p["command"]), "display": p["command"]}]}}
        master.busy = False            # start_run claims it again
        return _start(group, [master.id])
    except BaseException:
        master.busy = False
        await stop_all()
        raise


# ---------------------------------------------------------------- vperfcheck
# One client (the coordinator) runs VAST's vperfcheck.sh against the ticked clients (elbencho distributed mode).

def _vpc_state() -> dict:
    try:
        return json.loads((results.RESULTS_DIR / ".vperfcheck-state.json").read_text())
    except (OSError, ValueError):
        return {}


def _vpc_state_update(**kw) -> None:
    st = {**_vpc_state(), **kw}
    (results.RESULTS_DIR / ".vperfcheck-state.json").write_text(json.dumps(st, indent=1))


def _vpc_settings(s: Session) -> tuple[dict, dict, list[str]]:
    """(vperfcheck settings rendered for this coordinator, template context, problems)."""
    ctx = _ctx_for(s, 0)
    problems: list[str] = []
    # each mount setting on its own: before onboarding mount.options can't resolve (tenant VIPs), the mount point can
    raw_mount = state.cfg.get("mount", {}) if isinstance(state.cfg.get("mount"), dict) else {}
    mount = dict(raw_mount)
    for _ in range(3):
        for k, v in raw_mount.items():
            try:
                mount[k] = render(v, {**ctx, "mount": mount})
            except TemplateError:
                pass
    ctx = {**ctx, "mount": mount}
    if "${" in str(mount.get("mount_point", "")):
        problems.append(f"mount.mount_point is not resolved: {mount.get('mount_point')}")
    st = vpc.merged(state.cfg.get("vperfcheck"))
    out: dict = {}
    for k, v in st.items():
        try:
            out[k] = render(v, {**ctx, "vperfcheck": st})
        except TemplateError as e:
            out[k] = v
            problems.append(f"vperfcheck.{k}: {e}")
    return out, ctx, problems


def _vpc_s3(st: dict, ctx: dict, b: "VpcIn") -> dict:
    keys = state.provisioner.outputs.get("s3_keys")
    keys = keys if isinstance(keys, dict) else {}
    view = ctx.get("view") if isinstance(ctx.get("view"), dict) else {}
    cfg_bucket = str(st["s3"].get("bucket") or "")
    bucket = (b.s3_bucket or "").strip() or view.get("bucket") or ("" if "${" in cfg_bucket else cfg_bucket)
    prefix = (b.s3_prefix if b.s3_prefix is not None else str(st["s3"].get("prefix") or "")).strip().strip("/")
    endpoint = (b.s3_endpoint or "").strip() or str(st["s3"].get("endpoint") or "auto")
    if endpoint == "auto":
        ips = state.provisioner.vip_ips()
        endpoint = vpc.bracket_endpoint(ips) if ips else ""
    typed = bool((b.s3_access_key or "").strip() and (b.s3_secret_key or "").strip())
    access = (b.s3_access_key or "").strip() if typed else keys.get("access_key") or ""
    secret = (b.s3_secret_key or "").strip() if typed else keys.get("secret_key") or ""
    user = (state.provisioner.outputs.get("s3_user") or {}).get("name") if isinstance(state.provisioner.outputs.get("s3_user"), dict) else None
    return {"bucket": bucket, "prefix": prefix, "endpoint": endpoint, "access_key": access, "secret_key": secret,
            "keys_from": "typed" if typed else ("onboarding" if access and secret else ""), "user": user,
            "target": f"s3://{bucket}/{prefix + '/' if prefix else ''}" if bucket else ""}


def _vpc_first_endpoint(endpoint: str) -> str:
    import re as _re
    first = endpoint.split(",")[0].strip()
    return _re.sub(r"\[(\d+)[^\]]*\]", r"\1", first)


async def _vpc_s3_listing(coord: Session, s3: dict) -> tuple[bool | None, str]:
    """(prefix has objects?, raw output) - None when the listing failed."""
    coord.extra_secrets.add(s3["secret_key"])
    try:
        rc, out = await vpc._sh(coord, vpc.write_s3_env_cmd(),
                                input=vpc.s3_env_file(s3["access_key"], s3["secret_key"], s3["endpoint"]))
        if rc != 0:
            return None, out
        rc, out = await vpc._sh(coord, vpc.s3_list_cmd(_vpc_first_endpoint(s3["endpoint"]), s3["target"]), timeout=60)
    finally:
        coord.extra_secrets.discard(s3["secret_key"])
    if "NoSuchBucket" in out:
        return False, out
    if any(w in out for w in ("Could not connect", "An error occurred", "Unable", "denied", "Forbidden", "command not found")):
        return None, out
    return bool(out.strip()), out


KEEP_OTHER = ("'Use the existing dataset' checks the dataset vperfcheck laid out last ({last}); vperfcheck keeps one dataset "
              "description per install. For {target} choose Auto size or Fixed size.")
EMPTY_PREFIX = ("{target} is empty. vperfcheck {ver} treats an empty S3 prefix as a valid dataset when the dataset is "
                "'Fixed size' or 'Use existing', skips the write and then fails reading. Choose Auto size for the first "
                "run on this prefix.")


class VpcIn(BaseModel):
    coordinator: str                     # session id of the client that runs vperfcheck.sh
    hosts: list[str] = []                # session ids of the benchmark clients
    mode: str = "file"                   # file | s3
    dir: str | None = None
    tests: list[str] = []
    prep_mode: str = "auto"              # auto | keep | size
    prep_size: str = ""
    time: str | None = None
    threads: str | None = None
    noloop: bool | None = None
    lat: bool | None = None
    advanced: dict[str, str] = {}
    passthrough: str = ""
    dryrun: bool = False
    s3_bucket: str | None = None
    s3_prefix: str | None = None
    s3_endpoint: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    install_dir: str | None = None       # 2.1.26: a plan run's own mount (/mnt/<tenant>_vperf/vperfcheck)
    mount_point: str | None = None


def _vpc_sessions(b: VpcIn, need_hosts: bool = True) -> tuple[Session, list[Session]]:
    coord = _session(b.coordinator)
    if coord.status != "connected":
        raise HTTPException(400, f"The coordinator console {coord.client['name']} is not connected")
    hosts, seen = [], set()
    for sid in b.hosts:
        h = _session(sid)
        if h.client["host"] in seen:
            continue
        seen.add(h.client["host"])
        hosts.append(h)
    if need_hosts and not hosts:
        raise HTTPException(400, "Tick at least one benchmark client")
    return coord, hosts


def _vpc_plan(b: VpcIn) -> dict:
    """Everything a run needs: settings, target, args, command line (no secrets in it)."""
    if b.mode not in ("file", "s3"):
        raise HTTPException(400, "mode must be file or s3")
    coord, hosts = _vpc_sessions(b)
    st, ctx, problems = _vpc_settings(coord)
    s3 = _vpc_s3(st, ctx, b) if b.mode == "s3" else None
    target = s3["target"] if s3 else (b.dir or "").strip() or str(st["dir"])
    if not target or "${" in target:
        raise HTTPException(400, "No target: " + ("set the S3 bucket" if s3 else "set the data directory") +
                            (f" ({'; '.join(problems)})" if problems else ""))
    if not s3 and not target.startswith("/"):
        raise HTTPException(400, "The data directory must be an absolute path on the mounted VAST view")
    install = (b.install_dir or "").strip() or str(st["install_dir"])
    if "${" in install:
        raise HTTPException(400, f"vperfcheck.install_dir is not resolved: {'; '.join(problems)}")
    stamp = __import__("time").strftime("%Y%m%d-%H%M%S")
    resdir = f"{install.rstrip('/')}/results/vtb-{stamp}"
    pick = lambda v, d: d if v is None else v   # noqa: E731
    opts = {"target": target, "prep": {"mode": b.prep_mode, "size": b.prep_size},
            "tests": b.tests or (st["s3"]["tests"] if s3 else st["file_tests"]),
            "time": pick(b.time, st["time"]), "threads": pick(b.threads, st["threads"]),
            "noloop": pick(b.noloop, st["noloop"]), "lat": pick(b.lat, st["lat"]), "verbose": st["verbose"],
            "dryrun": b.dryrun, "advanced": b.advanced, "passthrough": b.passthrough,
            "elbencho_args": st.get("elbencho_args") or ""}
    host_names = [h.client["host"] for h in hosts]
    try:
        args = vpc.run_args(opts, host_names, resdir, bool(st["stop_services_after"]))
    except ValueError as e:
        raise HTTPException(400, str(e))
    cmd = vpc.run_command(install, args, bool(s3))
    return {"coord": coord, "hosts": hosts, "host_names": host_names, "st": st, "ctx": ctx, "s3": s3,
            "target": target, "install": install, "resdir": resdir, "args": args, "cmd": cmd, "opts": opts,
            "mount_point": (b.mount_point or "").strip() or str((ctx.get("mount") or {}).get("mount_point") or "")}


@app.get("/api/vperfcheck/info")
def vperfcheck_info(coordinator: str | None = None) -> dict:
    """Defaults for the Configure vperfcheck window (rendered for the coordinator when one is given)."""
    raw = vpc.merged(state.cfg.get("vperfcheck"))
    out = {"settings": raw, "profiles": {"file": vpc.FILE_PROFILES, "s3": vpc.S3_PROFILES}, "state": _vpc_state(),
           "problems": []}
    if coordinator and coordinator in state.sessions.sessions:
        s = state.sessions.sessions[coordinator]
        st, ctx, problems = _vpc_settings(s)
        s3 = _vpc_s3(st, ctx, VpcIn(coordinator=coordinator))
        out.update(settings=st, problems=problems,
                   s3={k: v for k, v in s3.items() if k not in ("access_key", "secret_key")} | {
                       "access_key_hint": (s3["access_key"][:4] + "…") if s3["access_key"] else ""})
    prof = out["state"].get("profiles")
    if prof:
        out["profiles"] = {"file": [p for p in prof if p.startswith("file-")] or vpc.FILE_PROFILES,
                           "s3": [p for p in prof if p.startswith("s3-")] or vpc.S3_PROFILES}
    return out


@app.post("/api/vperfcheck/preview")
def vperfcheck_preview(b: VpcIn) -> dict:
    plan = _vpc_plan(b)
    s3 = plan["s3"]
    return {"command": plan["cmd"], "target": plan["target"], "hosts": plan["host_names"],
            "coordinator": plan["coord"].client["name"],
            "s3": ({k: v for k, v in s3.items() if k not in ("access_key", "secret_key")} | {"keys": bool(s3["access_key"] and s3["secret_key"])}) if s3 else None,
            "last_target": _vpc_state().get("last_target")}


class VpcConfigIn(BaseModel):
    form: dict[str, str | None] = {}     # the page's saved vperfcheck fields (vpc:* keys; never the S3 secret)
    run: VpcIn | None = None             # the same settings as a run request, for the command line in the log
    log: bool = True                     # False: save only (e.g. Run saves what is on screen first)


_VPC_SECRET = re.compile(r"secret|password|token|(^|[:_])(ak|sk)$|access_key", re.I)


@app.post("/api/vperfcheck/config")
def vperfcheck_config(b: VpcConfigIn) -> dict:
    """💾 Save in Configure vperfcheck: keep the settings on the site and log them in 🗒 Logs."""
    form = {k: ("" if v is None else str(v)) for k, v in b.form.items()
            if k.startswith("vpc:") and not _VPC_SECRET.search(k)}
    saved_at = now_iso()
    _vpc_state_update(saved_config={"saved_at": saved_at, "form": form})
    out: dict = {"saved_at": saved_at, "files": []}
    if not b.log:
        return out
    command, error, coord, hosts, target = None, None, "", [], None
    if b.run is not None:
        run = b.run.model_copy(update={"s3_access_key": None, "s3_secret_key": None, "dryrun": False})
        try:
            plan = _vpc_plan(run)
            command, coord, hosts, target = plan["cmd"], plan["coord"].client["name"], plan["host_names"], plan["target"]
        except HTTPException as e:
            error = str(e.detail)
        settings = run.model_dump(exclude={"s3_access_key", "s3_secret_key", "dryrun"})
        try:      # session ids -> client names, which mean something in a log
            settings["coordinator"] = _session(run.coordinator).client["name"]
            settings["hosts"] = [_session(h).client["name"] for h in run.hosts]
        except HTTPException:
            pass
    else:
        settings, error = {}, "no connected coordinator: the command line could not be built"
    stamp = __import__("time").strftime("%Y%m%d-%H%M%S")
    base = results.RESULTS_DIR / f"{stamp}-vperfcheck-config"
    results.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"run_id": base.name, "group": "vperfcheck-config", "label": "vperfcheck settings saved", "status": "done",
           "saved_at": saved_at, "clients": [{"client": n} for n in ([coord] if coord else [])],
           "settings": settings, "target": target, "benchmark_hosts": hosts, "command": command, "command_error": error,
           "form": form}
    base.with_suffix(".json").write_text(json.dumps(rec, indent=2))
    L = [f"vperfcheck settings saved {saved_at}", "=" * 100]
    for k, v in settings.items():
        if v not in (None, "", [], {}):
            L.append(f"{k:<14} {', '.join(map(str, v)) if isinstance(v, list) else json.dumps(v) if isinstance(v, dict) else v}")
    L += ["", "Command on the coordinator:", f"    {command}" if command else f"    (not built: {error})"]
    base.with_suffix(".txt").write_text("\n".join(L) + "\n")
    out["files"] = [base.with_suffix(".json").name, base.with_suffix(".txt").name]
    out["command"] = command
    return out


@app.post("/api/vperfcheck/install")
async def vperfcheck_install(b: VpcIn) -> dict:
    _no_plan_running()
    coord, _ = _vpc_sessions(b, need_hosts=False)
    st, ctx, problems = _vpc_settings(coord)
    install = str(st["install_dir"])
    if "${" in install:
        raise HTTPException(400, f"vperfcheck.install_dir is not resolved: {'; '.join(problems)}")
    mp = str((ctx.get("mount") or {}).get("mount_point") or "")

    async def post(run: dict) -> None:
        rc, out = await vpc._sh(coord, f"cat {vpc.q(install)}/.version 2>/dev/null; echo; ls {vpc.q(install)}/profiles 2>/dev/null")
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        if rc == 0 and lines:
            _vpc_state_update(version=lines[0], profiles=lines[1:], install_dir=install)

    group = {"id": "vperfcheck-install", "label": "Install vperfcheck", "delay_between_commands_seconds": 0,
             "per_session": {coord.id: vpc.install_commands(str(st["url"]), install, coord.client["username"], mp)},
             "post": post}
    return _start(group, [coord.id])


@app.post("/api/vperfcheck/run")
async def vperfcheck_run(b: VpcIn) -> dict:
    _no_plan_running()
    return await _vperfcheck_run(b)


async def _vperfcheck_run(b: VpcIn) -> dict:
    """Start vperfcheck (the endpoint, and a test plan's vperfcheck step)."""
    plan = _vpc_plan(b)
    coord, s3, st = plan["coord"], plan["s3"], plan["st"]
    if coord.busy:
        raise HTTPException(409, f"{coord.client['name']} is running something - wait for it to finish")
    last = _vpc_state().get("last_target")
    if b.prep_mode == "keep" and last != plan["target"]:
        raise HTTPException(400, KEEP_OTHER.format(last=last or "none yet", target=plan["target"]))
    secret = ""
    if s3:
        if not (s3["access_key"] and s3["secret_key"]):
            raise HTTPException(400, "No S3 keys: run onboarding (it creates the S3 user and keys) or type a key pair")
        if not s3["endpoint"]:
            raise HTTPException(400, "No S3 endpoint: run onboarding (the tenant VIP pool) or set the endpoint")
        rc, out = await vpc._sh(coord, vpc.write_s3_env_cmd(),
                                input=vpc.s3_env_file(s3["access_key"], s3["secret_key"], s3["endpoint"]))
        if rc != 0:
            raise HTTPException(500, f"Could not write the S3 credentials file on {coord.client['name']}: {out}")
        if b.prep_mode in ("size", "keep") and not b.dryrun:
            has, out = await _vpc_s3_listing(coord, s3)
            if has is False:
                raise HTTPException(400, EMPTY_PREFIX.format(target=s3["target"], ver=_vpc_state().get("version") or ""))
            rc, out = await vpc._sh(coord, vpc.write_s3_env_cmd(),
                                    input=vpc.s3_env_file(s3["access_key"], s3["secret_key"], s3["endpoint"]))
        secret = s3["secret_key"]
        coord.extra_secrets.add(secret)
    cmds = []
    if not s3 and not b.dryrun:
        shared = any(h.client.get("username") != coord.client.get("username") for h in plan["hosts"])
        cmds.append(vpc.prepare_dir_command(plan["target"], coord.client["username"], plan["mount_point"], shared))
    cmds.append({"run": plan["cmd"], "display": plan["cmd"], "sudo": False})
    resdir, hosts, install = plan["resdir"], plan["host_names"], plan["install"]

    async def post(run: dict) -> None:
        try:
            if b.dryrun:
                return
            rc, out = await vpc._sh(coord, f"cat {vpc.q(resdir)}/results.json", timeout=120)
            records = vpc.parse_records(out) if rc == 0 else []
            files = {}
            for name in ("results.csv", "results.txt"):
                rc2, body = await vpc._sh(coord, f"cat {vpc.q(resdir)}/{name}", timeout=120)
                if rc2 == 0:
                    files[name] = body
            if files.get("results.csv"):
                (results.RESULTS_DIR / f"{run['run_id']}.csv").write_text(files["results.csv"] + "\n")
            run["vperfcheck"] = {"mode": b.mode, "target": plan["target"], "hosts": hosts,
                                 "coordinator": coord.client["name"], "install_dir": install, "resdir": resdir,
                                 "command": plan["cmd"], "version": _vpc_state().get("version"),
                                 "records": records, "results_txt": files.get("results.txt", "")[-20000:]}
            run["summary"] = vpc.summary(records, hosts, plan["cmd"])
            if records:
                _vpc_state_update(last_target=plan["target"], last_hosts=len(hosts))
            # vperfcheck stops its elbencho services only after a successful run; after an error the app does it,
            # so the next run doesn't reuse a leftover service (perhaps another user's or an older elbencho)
            failed = any(cl.get("status") != "ok" for cl in run.get("clients") or [])
            if failed and st.get("stop_services_after") and hosts:
                rc3, out3 = await vpc._sh(coord, f"cd {vpc.q(install)} && ./vperfcheck.sh --stop "
                                                 + " ".join(vpc.q(h) for h in hosts), timeout=120)
                run["vperfcheck"]["services_stopped_after_error"] = rc3 == 0
                await coord.emit(f"\r\n\x1b[2m(the run failed: the elbencho services on the clients were stopped)\x1b[0m\r\n")
        finally:
            coord.extra_secrets.discard(secret)

    tests = plan["opts"]["tests"]
    group = {"id": "vperfcheck", "label": f"vperfcheck {'S3' if s3 else 'file'}: {', '.join(tests)}"
                                          + (" (dry run)" if b.dryrun else ""),
             "per_session": {coord.id: cmds}, "delay_between_commands_seconds": 0,
             "command_timeout_seconds": int(st.get("timeout_seconds") or 14400), "post": post}
    try:
        return _start(group, [coord.id])
    except HTTPException:
        coord.extra_secrets.discard(secret)
        raise


@app.post("/api/vperfcheck/stop")
async def vperfcheck_stop(b: VpcIn) -> dict:
    """Stop a running vperfcheck on the coordinator and the elbencho services on the clients."""
    coord, hosts = _vpc_sessions(b, need_hosts=False)
    st, _, _ = _vpc_settings(coord)
    install = vpc.q(st["install_dir"])
    names = " ".join(vpc.q(h.client["host"]) for h in hosts)
    # 1. the running vperfcheck and its elbencho master (bracket patterns: pkill must not match this shell itself)
    rc1, out1 = await vpc._sh(coord, "pkill -u \"$(id -u)\" -f '[v]perfcheck[.]sh' && echo 'vperfcheck stopped' || echo 'no vperfcheck running'; "
                                     "pkill -u \"$(id -u)\" -f '[e]lbencho .*--hostsfile' && echo 'elbencho master stopped' || true; "
                                     f"rm -f {vpc.S3_ENV}", timeout=60)
    # 2. the elbencho services vperfcheck started on the clients (a separate call: this one names vperfcheck.sh)
    rc, out2 = (await vpc._sh(coord, f"cd {install} && ./vperfcheck.sh --stop {names}", timeout=120)) if names else (0, "")
    out = "\n".join(x for x in (out1, out2) if x)
    await coord.emit(f"\r\n\x1b[33m■ vperfcheck stopped from the app\x1b[0m\r\n{out}\r\n".replace("\n", "\r\n"))
    return {"ok": rc == 0, "output": out}


JOBS = Jobs()   # step-by-step checks that keep running when the page is reloaded or left (2.1.3)


def _path_check_running() -> bool:
    wb = getattr(state, "workbench", None)
    return bool(wb is not None and (getattr(wb, "path", None) or {}).get("running"))


@app.get("/api/jobs")
def list_jobs(kind: str | None = None) -> dict:
    """Checks started from a page (newest first), running or recently ended: a page that comes back follows them."""
    return {"jobs": JOBS.list(kind)}


@app.get("/api/jobs/{job_id}/follow")
async def follow_job(job_id: str, start: int = 0):
    """The job's NDJSON lines from `start`, then the new ones until it ends."""
    from fastapi.responses import StreamingResponse
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "No such check (the app may have restarted)")
    return StreamingResponse(job.follow(start), media_type="application/x-ndjson")


@app.get("/api/activity")
def activity() -> dict:
    """What is running on this site right now, for the indicator every screen shows (2.1.3)."""
    items: list[dict] = []
    if state.site is None:
        return {"items": items}
    pr = getattr(state, "plan_runner", None)
    plan_active = pr is not None and pr.active
    if plan_active:
        v = pr.view() or {}
        items.append({"kind": "plan", "label": v.get("plan_name") or "Test plan", "what": "Test plan running",
                      "href": "#/site/run", "started": v.get("started")})
    wb = getattr(state, "workbench", None)
    if wb is not None and not plan_active:
        if wb.phase == "checking":
            items.append({"kind": "check", "label": "Environment check", "what": "Check running", "href": "#/site/network"})
        elif wb.active:
            items.append({"kind": "workbench", "label": "Auto Performance Workbench", "what": "Test running", "href": "#/site/run"})
        if (wb.path or {}).get("running"):
            items.append({"kind": "check", "label": "Network path check", "what": "Check running", "href": "#/site/network"})
    for r in state.sessions.runs.values():
        if r.get("status") != "running":
            continue
        if r.get("group") == "vperfcheck":
            items.append({"kind": "vperfcheck", "label": "VAST health check (vperfcheck)", "what": "Test running",
                          "href": "#/site/vperfcheck"})
        elif r.get("group") not in ("workbench",) and not plan_active:
            items.append({"kind": "command", "label": r.get("label") or r.get("group") or "Command", "what": "Command running",
                          "href": "#/site/consoles"})
    for j in JOBS.running():
        items.append({"kind": j.kind, "label": j.title, "what": "Check running",
                      "href": "#/site/vperfcheck" if j.kind == "vperfcheck" else "#/site"})
    return {"items": items}


class VpcTrustIn(BaseModel):
    coordinator: str
    hosts: list[str] = []
    action: str = "test"                 # setup | test | remove


@app.post("/api/vperfcheck/trust")
async def vperfcheck_trust(b: VpcTrustIn):
    """SSH trust from the coordinator to the clients, streamed step by step (NDJSON)."""
    from fastapi.responses import StreamingResponse
    if b.action not in ("setup", "test", "remove"):
        raise HTTPException(400, "action must be setup, test or remove")
    coord, targets = _vpc_sessions(VpcIn(coordinator=b.coordinator, hosts=b.hosts))
    if b.action != "test":
        off = [t.client["name"] for t in targets if t.status != "connected"]
        if off:
            raise HTTPException(400, f"Connect these consoles first: {', '.join(off)}")
    gen = {"setup": vpc.trust_setup, "test": vpc.trust_test, "remove": vpc.trust_remove}[b.action]

    async def stream():
        ok = True
        yield (json.dumps({"t": "start", "action": b.action, "coordinator": coord.client["name"],
                           "hosts": [t.client["name"] for t in targets]}) + "\n").encode()
        async for ev in gen(coord, targets):
            ok = ok and ev.get("status") != "failed"
            yield (json.dumps({"t": "step", **ev}) + "\n").encode()
        if b.action == "setup":
            _vpc_state_update(trust={"coordinator": coord.client["name"], "hosts": [t.client["host"] for t in targets],
                                     "ok": ok, "at": results_now()})
        yield (json.dumps({"t": "done", "ok": ok}) + "\n").encode()

    title = {"setup": "Set up SSH trust", "test": "SSH from the coordinator to each machine", "remove": "Remove SSH trust"}[b.action]
    job = JOBS.start("vperfcheck", title, stream(), {"action": b.action, "coordinator": coord.client["name"]})
    return StreamingResponse(job.follow(), media_type="application/x-ndjson")


@app.post("/api/vperfcheck/precheck")
async def vperfcheck_precheck(b: VpcIn):
    """Everything vperfcheck needs, checked before a run (NDJSON)."""
    from fastapi.responses import StreamingResponse
    plan = _vpc_plan(b)
    coord, hosts, st, s3 = plan["coord"], plan["hosts"], plan["st"], plan["s3"]
    install, mp = plan["install"], plan["mount_point"]
    q = vpc.q

    async def stream():
        ok = True

        def ev(step, label, status, detail=""):
            nonlocal ok
            ok = ok and status != "failed"
            return (json.dumps({"t": "step", "step": step, "label": label, "status": status, "detail": detail}) + "\n").encode()

        yield (json.dumps({"t": "start", "action": "precheck", "coordinator": coord.client["name"]}) + "\n").encode()
        # 1. vperfcheck installed on the coordinator
        rc, out = await vpc._sh(coord, f"cat {q(install)}/.version && ls {q(install)}/profiles")
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        if rc == 0 and lines:
            _vpc_state_update(version=lines[0], profiles=lines[1:], install_dir=install)
            missing = [t for t in plan["opts"]["tests"] if "*" not in t and t not in lines[1:]]
            yield ev("install", f"vperfcheck in {install}", "failed" if missing else "ok",
                     f"version {lines[0]}" + (f" · unknown profile(s): {', '.join(missing)}" if missing else ""))
        else:
            yield ev("install", f"vperfcheck in {install}", "failed", "not installed - click Install vperfcheck")
        # 2. tools on the coordinator
        rc, out = await vpc._sh(coord, "command -v jq && jq --version")
        yield ev("jq", f"jq on {coord.client['name']} (vperfcheck needs it for the summary)", "ok" if rc == 0 else "failed",
                 out.splitlines()[-1] if rc == 0 else "missing - install jq (Required packages)")
        if s3:
            rc, out = await vpc._sh(coord, "command -v aws >/dev/null && aws --version")
            yield ev("aws", f"AWS CLI on {coord.client['name']} (S3 mode)", "ok" if rc == 0 else "failed",
                     out.splitlines()[-1] if rc == 0 and out else "missing - install aws-cli (Required packages)")
        # 3. elbencho: vperfcheck runs the coordinator's elbencho path on every client
        rc, out = await vpc._sh(coord, f"for p in {q(install)}/artifacts/elbencho /usr/local/bin/elbencho /usr/bin/elbencho; "
                                       "do [ -x \"$p\" ] && { echo \"$p\"; exit 0; }; done; exit 1")
        epath = out.splitlines()[-1] if rc == 0 and out else ""
        yield ev("elbencho", f"elbencho on {coord.client['name']}", "ok" if epath else "warn",
                 epath or "not found - vperfcheck downloads it into the shared install folder (needs internet)")
        # 4. each client: mount, elbencho at the same path, SSH from the coordinator
        for h in hosts:
            label = f"{h.client['name']} ({h.client['host']})"
            if h.status != "connected":
                yield ev(f"host:{h.id}", label, "warn", "console not connected - only the SSH test from the coordinator runs")
            else:
                checks = []
                if mp:
                    checks.append(f"mountpoint -q {q(mp)} && echo 'mount ok' || echo 'MISSING mount {mp}'")
                if epath:
                    checks.append(f"[ -x {q(epath)} ] && echo 'elbencho ok' || echo 'MISSING {epath}'")
                rc, out = await vpc._sh(h, "; ".join(checks) or "true")
                bad = [ln for ln in out.splitlines() if ln.startswith("MISSING")]
                yield ev(f"host:{h.id}", label, "failed" if bad or rc != 0 else "ok",
                         "; ".join(bad) if bad else ", ".join(out.splitlines()) or "ok")
        users = sorted({h.client.get("username") or "" for h in hosts} | {coord.client.get("username") or ""})
        if len(users) > 1:
            yield ev("users", "Login users", "warn",
                     f"the clients log in as different users ({', '.join(users)}). Each client's elbencho runs as its own user, "
                     "so write profiles fail on files another user laid out. Use the same user (or root) on every client.")
        async for e in vpc.trust_test(coord, hosts):
            if e["status"] == "failed":
                e["detail"] = (e.get("detail") or "") + " - click Set up SSH trust"
            ok = ok and e["status"] != "failed"
            yield (json.dumps({"t": "step", "label": e.get("label", ""), **e}) + "\n").encode()
        # 5. target
        if not s3:
            rc, out = await vpc._sh(coord, f"if [ -d {q(plan['target'])} ]; then [ -w {q(plan['target'])} ] && echo writable || echo 'exists, not writable (the run makes it yours with sudo)'; else echo 'does not exist yet (the run creates it with sudo)'; fi")
            yield ev("target", f"Data directory {plan['target']}", "ok", out)
        else:
            if not (s3["access_key"] and s3["secret_key"]):
                yield ev("s3keys", "S3 keys", "failed", "none - run onboarding (creates the S3 user and keys) or type a key pair")
            elif not s3["endpoint"]:
                yield ev("s3ep", "S3 endpoint", "failed", "none - run onboarding (tenant VIP pool) or set it")
            else:
                yield ev("s3keys", "S3 keys", "ok", f"from {s3['keys_from']}" + (f" (user {s3['user']})" if s3.get("user") else ""))
                first = _vpc_first_endpoint(s3["endpoint"])
                has, out = await _vpc_s3_listing(coord, s3)
                label = f"S3 {first} → {s3['target']}"
                if has is None:
                    yield ev("s3", label, "failed", out[-300:] or "no answer")
                elif not has:
                    empty_bad = b.prep_mode in ("size", "keep")
                    yield ev("s3", label, "failed" if empty_bad else "ok",
                             EMPTY_PREFIX.format(target=s3["target"], ver=_vpc_state().get("version") or "") if empty_bad
                             else f"reachable; nothing under the prefix yet (Auto size lays the dataset out) · endpoints {s3['endpoint']}")
                else:
                    yield ev("s3", label, "ok", f"reachable; objects found under the prefix · endpoints {s3['endpoint']}")
        # 6. dataset
        last = _vpc_state().get("last_target")
        if b.prep_mode == "keep" and last != plan["target"]:
            yield ev("dataset", "Dataset", "failed", KEEP_OTHER.format(last=last or "none yet", target=plan["target"]))
        yield (json.dumps({"t": "done", "ok": ok}) + "\n").encode()

    job = JOBS.start("vperfcheck", "Pre-check", stream(), {"action": "precheck", "coordinator": coord.client["name"]})
    return StreamingResponse(job.follow(), media_type="application/x-ndjson")


@app.post("/api/vperfcheck/package")
async def vperfcheck_package(b: VpcIn) -> FileResponse:
    """Run vperfcheck's packaging helper (results + tool configuration) and download the .tar.gz."""
    import time as _t
    coord, _ = _vpc_sessions(b, need_hosts=False)
    st, _, _ = _vpc_settings(coord)
    install = vpc.q(st["install_dir"])
    # the helper is written for vperfcheck's git checkout: it rewrites .version and then deletes it - keep ours
    rc, out = await vpc._sh(coord, f"cd {install} && cp -p .version .version.vtb 2>/dev/null; "
                                   "helpers/vperfcheck_package.sh >/dev/null 2>&1; "
                                   "[ -f .version.vtb ] && mv -f .version.vtb .version; "
                                   "ls -t builds/*.tar.gz 2>/dev/null | head -1", timeout=600)
    rel = out.splitlines()[-1].strip() if out else ""
    if not rel.endswith(".tar.gz"):
        raise HTTPException(500, f"The packaging helper made no archive: {out[-300:]}")
    local = results.RESULTS_DIR / f"{_t.strftime('%Y%m%d-%H%M%S')}-vperfcheck-package.tar.gz"
    try:
        async with coord.conn.start_sftp_client() as sftp:
            await sftp.get(f"{st['install_dir']}/{rel}", str(local))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Could not copy {rel} from {coord.client['name']}: {e}")
    return FileResponse(local, filename=local.name, media_type="application/gzip")


# ---------------------------------------------------------------- results

class ConsoleExportIn(BaseModel):
    name: str
    host: str
    username: str = ""
    text: str            # plain text of the console (ANSI codes already stripped by xterm)


@app.post("/api/consoles/export")
def export_console(body: ConsoleExportIn) -> dict:
    import re as _re
    from datetime import datetime
    now = datetime.now().astimezone()
    slug = _re.sub(r"[^A-Za-z0-9._-]+", "-", body.name).strip("-") or "console"
    name = f"{now:%Y%m%d-%H%M%S}-console-{slug}.md"
    text = body.text
    for s in state.sessions.sessions.values():  # never write a known SSH password into the file
        text = s.mask(text)
    for pw in _client_secrets().values():
        if pw and len(pw) >= 3:
            text = text.replace(pw, "********")
    fence = "````" if "```" in text else "```"
    md = (f"# Console: {body.name}\n\n"
          f"| | |\n|---|---|\n| Host | `{body.username + '@' if body.username else ''}{body.host}` |\n"
          f"| Exported | {now:%Y-%m-%d %H:%M:%S %Z} |\n| Test site | {state.site.name if state.site else '-'} |\n\n"
          f"{fence}text\n{text.rstrip()}\n{fence}\n")
    results.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (results.RESULTS_DIR / name).write_text(md)
    return {"file": name}


def _perf_groups() -> set[str]:
    return {g["id"] for g in state.cfg.get("command_groups", []) if g.get("results")} | {"vperfcheck", "workbench"}


class LogsActionIn(BaseModel):
    include_performance: bool = False   # also archive/purge elbencho (performance) results
    keep_plan_files: bool = True        # 2.1.26: leave the files a kept test plan run uses (Results shows them)


def _plan_kept_files() -> set[str]:
    """2.1.26: the result files that kept test plan runs use: the Logs clean-up leaves them."""
    from . import plan_results as prm
    if not state.site:
        return set()
    try:
        return prm.kept_files(results.RESULTS_DIR, _plan_store().all_runs())
    except Exception:  # noqa: BLE001 - a broken plans.yaml keeps nothing extra
        return set()


@app.get("/api/logs")
def get_logs() -> dict:
    logs = results.list_logs(_perf_groups())
    kept = _plan_kept_files()
    return {"logs": logs, "archives": results.list_archives(), "dir": str(results.RESULTS_DIR),
            "plan_kept": sorted(e["id"] for e in logs if e["id"] in kept)}


def _no_running_runs() -> None:
    if any(r.get("status") == "running" for r in state.sessions.runs.values()):
        raise HTTPException(409, "A run is still in progress - wait for it to finish first")


@app.post("/api/logs/archive")
def archive_logs(body: LogsActionIn) -> dict:
    _no_running_runs()
    keep = _plan_kept_files() if body.keep_plan_files else set()
    return {**results.archive_logs(_perf_groups(), body.include_performance, state.site.name if state.site else "site",
                                   keep), "kept": results.kept_count(_perf_groups(), body.include_performance, keep)}


@app.post("/api/logs/purge")
def purge_logs(body: LogsActionIn) -> dict:
    _no_running_runs()
    keep = _plan_kept_files() if body.keep_plan_files else set()
    return {**results.purge_logs(_perf_groups(), body.include_performance, keep),
            "kept": results.kept_count(_perf_groups(), body.include_performance, keep)}


@app.get("/api/logs/archives/{name}")
def download_archive(name: str) -> FileResponse:
    adir = (results.RESULTS_DIR / results.ARCHIVE_DIRNAME).resolve()
    p = (adir / name).resolve()
    if p.parent != adir or not p.is_file() or not name.startswith("logs-") or not name.endswith(".zip"):
        raise HTTPException(404, "Not found")
    return FileResponse(p, filename=p.name, media_type="application/zip")


class PerfReportIn(BaseModel):
    runs: list[str] = []      # run ids (results/<id>.json); empty = every performance run of the site
    plan_runs: list[str] = []  # v2 test plan run ids: each measured goal's steady figure (fio and elbencho)
    unit: str = "GB"
    expected: dict | None = None    # {read_gbps, write_gbps, read_iops, write_iops, p99_ms, basis}; saved as report.expected
    cluster_metrics: bool = True    # read the cluster's own numbers for each run from the VMS
    labels: dict | None = None      # {front_switch, back_switch, dbox_model, author}; saved as report.labels
    formats: list[str] = ["pptx"]   # "pptx" and / or "docx"
    runbook_slides: bool = True     # 2.1.21: the runbook in the PowerPoint too (Word always has it)


EXPECTED_KEYS = ("read_gbps", "write_gbps", "read_iops", "write_iops", "p99_ms", "basis")


LABEL_KEYS = ("front_switch", "back_switch", "dbox_model", "author")


# ---- Word report template (⚙ Configuration -> Report template), one per site: <site>/report-template.docx ----
def _template_path() -> Path:
    if not state.site:
        raise HTTPException(409, NO_SITE_MSG)
    return state.site / sites.REPORT_TEMPLATE


@app.get("/api/reports/word-template")
def word_template_info() -> dict:
    from . import word_report
    p = _template_path()
    meta = (state.cfg.get("report") or {}).get("word_template") or {}
    if not p.is_file():
        return {"exists": False}
    try:
        chk = word_report.check_template(p.read_bytes())
    except ValueError as e:
        chk = {"error": str(e)}
    return {"exists": True, "name": meta.get("name") or p.name, "uploaded_at": meta.get("uploaded_at"),
            "size": p.stat().st_size, **chk}


@app.get("/api/reports/word-template/file")
def word_template_file() -> FileResponse:
    p = _template_path()
    if not p.is_file():
        raise HTTPException(404, "No template uploaded")
    meta = (state.cfg.get("report") or {}).get("word_template") or {}
    return FileResponse(p, filename=meta.get("name") or p.name)


@app.get("/api/reports/word-template/starter")
def word_template_starter() -> Response:
    from . import word_report
    return Response(word_report.starter_template(),
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": 'attachment; filename="performance-report-template.docx"'})


@app.put("/api/reports/word-template")
async def word_template_upload(request: Request, filename: str = "") -> dict:
    from . import word_report
    p = _template_path()
    data = await request.body()
    if not data:
        raise HTTPException(400, "Choose a .docx or .dotx file")
    if filename and not filename.lower().endswith((".docx", ".dotx")):
        raise HTTPException(400, "Upload a Word document (.docx) or Word template (.dotx)")
    try:
        chk = word_report.check_template(data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    p.write_bytes(data)
    meta = {"name": (filename or "report-template.docx")[:120], "uploaded_at": results_now()}
    raw = config_store.read_raw(config_path())["data"]
    raw.setdefault("report", {})["word_template"] = meta
    res = config_store.save_data(config_path(), raw)
    if not res["ok"]:
        raise HTTPException(400, {"errors": res["errors"]})
    state.cfg.setdefault("report", {})["word_template"] = meta
    return {"exists": True, **meta, "size": len(data), **chk}


@app.delete("/api/reports/word-template")
def word_template_delete() -> dict:
    p = _template_path()
    p.unlink(missing_ok=True)
    raw = config_store.read_raw(config_path())["data"]
    if (raw.get("report") or {}).pop("word_template", None) is not None:
        res = config_store.save_data(config_path(), raw)
        if not res["ok"]:
            raise HTTPException(400, {"errors": res["errors"]})
    (state.cfg.get("report") or {}).pop("word_template", None)
    return {"exists": False}


@app.get("/api/reports/labels")
def get_labels() -> dict:
    return {k: v for k, v in ((state.cfg.get("report") or {}).get("labels") or {}).items() if k in LABEL_KEYS}


def _save_labels(lab: dict) -> dict:
    clean = {k: str(lab.get(k)).strip()[:60] for k in LABEL_KEYS if str(lab.get(k) or "").strip()}
    data = config_store.read_raw(config_path())["data"]
    if ((data.get("report") or {}).get("labels") or {}) != clean:
        data.setdefault("report", {})["labels"] = clean
        res = config_store.save_data(config_path(), data)
        if not res["ok"]:
            raise HTTPException(400, {"errors": res["errors"]})
        state.cfg.setdefault("report", {})["labels"] = clean
    return clean


@app.get("/api/reports/expected")
def get_expected() -> dict:
    return {k: v for k, v in ((state.cfg.get("report") or {}).get("expected") or {}).items() if k in EXPECTED_KEYS}


def _save_expected(exp: dict) -> dict:
    clean: dict = {}
    for k in EXPECTED_KEYS:
        v = exp.get(k)
        if v in (None, ""):
            continue
        if k == "basis":
            clean[k] = str(v).strip()[:300]
            continue
        try:
            n = float(str(v).replace(",", ""))
        except ValueError:
            raise HTTPException(400, f"Expected {k.replace('_', ' ')} must be a number")
        if n < 0:
            raise HTTPException(400, f"Expected {k.replace('_', ' ')} can't be negative")
        clean[k] = n
    data = config_store.read_raw(config_path())["data"]
    if ((data.get("report") or {}).get("expected") or {}) != clean:
        data.setdefault("report", {})["expected"] = clean
        res = config_store.save_data(config_path(), data)
        if not res["ok"]:
            raise HTTPException(400, {"errors": res["errors"]})
        state.cfg.setdefault("report", {})["expected"] = clean
    return clean


def _hardware(inv: dict) -> dict:
    """Box counts, models and NIC speeds for the topology page (split: CBoxes + DBoxes, converged: EBoxes)."""
    from collections import Counter
    nics = inv.get("nics") or []
    def speed(pred):
        rates = Counter(int(n.get("rate_number") or 0) for n in nics if pred(n) and n.get("rate_number"))
        return rates.most_common(1)[0][0] if rates else None
    def per_node(pred, node_key):
        per = Counter(n.get(node_key) or n.get("host_id") or n.get("hostname") for n in nics if pred(n))
        return max(per.values()) if per else None
    is_c = lambda n: bool(n.get("cbox_id")) and not n.get("dbox_id")   # noqa: E731
    is_d = lambda n: bool(n.get("dbox_id"))                             # noqa: E731
    is_e = lambda n: bool(n.get("ebox_id"))                             # noqa: E731
    ext = lambda n: str(n.get("port_type")).lower() == "external"       # noqa: E731
    intl = lambda n: str(n.get("port_type")).lower() == "internal"      # noqa: E731
    dboxes = inv.get("dboxes") or []
    models = Counter(str(d.get("hardware_type") or "") for d in dboxes if d.get("hardware_type"))
    eboxes = inv.get("eboxes") or []
    return {
        "design": "converged" if eboxes else "split",
        "cboxes": len(inv.get("cboxes") or []), "cnodes": len(inv.get("cnodes") or []),
        "dboxes": len(dboxes), "dnodes": len(inv.get("dnodes") or []), "eboxes": len(eboxes),
        "dbox_model": models.most_common(1)[0][0] if models else "",
        "cnode_vendor": next((str(c.get("box_vendor")) for c in inv.get("cnodes") or [] if c.get("box_vendor")), ""),
        "fe_speed": speed(lambda n: (is_c(n) or is_e(n)) and ext(n)), "fe_ports": per_node(lambda n: (is_c(n) or is_e(n)) and ext(n), "host_id"),
        "be_speed": speed(lambda n: is_c(n) and intl(n)) or speed(lambda n: is_e(n) and intl(n)),
        "be_ports": per_node(lambda n: is_c(n) and intl(n), "host_id"),
        "d_speed": speed(lambda n: is_d(n) and intl(n)), "d_ports": per_node(lambda n: is_d(n) and intl(n), "host_id"),
    }


async def _cluster_info(client: VMSClient) -> dict:
    """Cluster name / version, CNode and DBox counts and the hardware summary (_hardware). Raises when the VMS can't be read."""
    from .config import to_list
    r = await client.request("GET", "/clusters/")
    if not r["ok"]:
        raise RuntimeError(f"GET /clusters/ -> HTTP {r['status']}")
    info: dict = {}
    items = to_list(r["body"])
    if items and isinstance(items[0], dict):
        info.update(name=items[0].get("name"), version=items[0].get("sw_version"))
    inv: dict = {}
    for ep in ("cboxes", "cnodes", "dboxes", "dnodes", "eboxes", "nics"):
        r = await client.request("GET", f"/{ep}/", params={"page_size": 1000})
        inv[ep] = [x for x in to_list(r["body"]) if isinstance(x, dict)] if r["ok"] else None
    info.update(cnodes=len(inv["cnodes"] or []) or None, dboxes=len(inv["dboxes"] or []) or None)
    info["hw"] = _hardware(inv)
    return info


_CL_NAMES = {k: f"ProtoMetrics,proto_name=ProtoCommon,{k}" for k in ("rd_bw", "wr_bw", "rd_iops", "wr_iops", "rd_latency", "wr_latency")}


async def _cluster_samples(client, a, b) -> list[dict]:
    """Cluster totals between two datetimes (VMS analytics, 10 s samples). Bandwidth in bytes/s, latency in µs."""
    from datetime import datetime, timezone
    fmt = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    r = await client.request("GET", "/monitors/ad_hoc_query/", params={
        "object_type": "cluster", "from_time": fmt(a), "to_time": fmt(b), "granularity": "seconds",
        "prop_list": list(_CL_NAMES.values())})
    if not r["ok"]:
        raise RuntimeError(f"GET /monitors/ad_hoc_query/ failed ({r.get('status')})")
    body = r["body"] if isinstance(r["body"], dict) else {}
    cols = list(body.get("prop_list") or [])
    out = []
    for row in body.get("data") or []:
        v = dict(zip(cols, row))
        g = lambda k: (float(v[_CL_NAMES[k]]) if v.get(_CL_NAMES[k]) is not None else None)  # noqa: E731
        ts = None
        try:
            ts = datetime.fromisoformat(str(v.get("timestamp")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
        out.append({"t": v.get("timestamp"), "ts": ts, "rd_bw": g("rd_bw"), "wr_bw": g("wr_bw"), "rd_iops": g("rd_iops"),
                    "wr_iops": g("wr_iops"), "rd_lat": g("rd_latency"), "wr_lat": g("wr_latency")})
    return sorted(out, key=lambda x: str(x["t"]))


async def _cluster_for_report(windows: dict) -> dict:
    """Cluster name / version / CNode and DBox counts, and per-run cluster metrics (10 s samples) from the VMS.
    Best effort: anything the VMS doesn't answer is left out of the report."""
    from datetime import timedelta, timezone
    from .config import to_list
    client = VMSClient(state.cfg)
    out: dict = {"info": {}, "runs": {}}
    try:
        out["info"] = await _cluster_info(client)
    except Exception:  # noqa: BLE001
        pass
    for run_id, (a, b) in windows.items():
        try:
            samples = await _cluster_samples(client, a - timedelta(seconds=5), b + timedelta(seconds=10))
            if samples:
                out["runs"][run_id] = sorted(samples, key=lambda x: str(x["t"]))
        except Exception:  # noqa: BLE001
            continue
    return out


def _report_plan_runs(ids: list[str]) -> list[dict]:
    """Test plan runs (also of deleted plans) as report runs: one per measured goal, with its steady figure."""
    if not ids:
        return []
    found = {r.get("run_id"): r for r in _plan_store().all_runs()}
    bad = [i for i in ids if i not in found]
    if bad:
        raise HTTPException(400, f"Not a test plan run of this site: {', '.join(bad[:3])}")
    out = plansm.report_runs([found[i] for i in dict.fromkeys(ids)])
    if not out:
        raise HTTPException(400, "These test plan runs have no measured goals to report")
    return out


@app.post("/api/reports/performance")
async def performance_report(body: PerfReportIn) -> dict:
    """Build a PowerPoint performance report from elbencho runs; it lands in the results folder / 🗒 Logs tab."""
    import re
    from . import perf_report
    perf = [e for e in results.list_logs(_perf_groups()) if e["performance"] and e["type"] != "report"
            and any(f["name"].endswith(".json") for f in e["files"])]
    plan_runs = _report_plan_runs(body.plan_runs)
    # only plan runs asked for: not every classic run too (the workbench rounds behind an elbencho plan would
    # otherwise count twice)
    ids = body.runs or ([] if plan_runs else [e["id"] for e in perf])
    known = {e["id"] for e in perf}
    bad = [i for i in ids if i not in known]
    if bad:
        raise HTTPException(400, f"Not a performance run of this site: {', '.join(bad[:3])}")
    if not ids and not plan_runs:
        raise HTTPException(400, "No performance runs yet - run a test plan, or Elbencho Write / Read, first")
    runs = []
    for i in ids:
        try:
            runs.append(json.loads((results.RESULTS_DIR / f"{i}.json").read_text()))
        except (OSError, ValueError) as e:
            raise HTTPException(400, f"Can't read {i}.json: {e}")
    runs += plan_runs
    expected = _save_expected(body.expected) if body.expected is not None else get_expected()
    labels = _save_labels(body.labels) if body.labels is not None else get_labels()
    tenant = dict(runs[-1].get("vars") or {})
    tenant.update({k: v for k, v in (state.vars or {}).items() if k in ("tenant_name", "view_path") and v and not tenant.get(k)})
    # runs saved before 1.9.0 have no protocol: S3 presets and vperfcheck S3 are recognised, the rest is NFSv3
    protos = {r.get("protocol") or ("s3" if r.get("elbencho_s3") or (r.get("vperfcheck") or {}).get("mode") == "s3" else "nfs3")
              for r in runs}
    mount = dict(state.cfg["mount_nfs4"] if protos == {"nfs4"} else state.cfg.get("mount") or {})
    rec = next((t for t in reversed(state.tenants.load()) if t.get("name") == tenant.get("tenant_name")), None) if state.tenants else None
    ips = state.provisioner.vip_ips() if state.provisioner else []
    if not ips:
        ips = list(((rec or {}).get("vip_pool") or {}).get("ips") or [])
    if lpm.enabled(mount) and any(str(c.get("localports") or "").strip() for c in state.cfg.get("clients") or []):
        mount["options"] = str(mount.get("options") or "") + ",localports=per-client"   # each machine its own data ports
    if mount.get("options") and ips:   # show the real VIPs instead of ${tenant_vip.start}-${tenant_vip.end}
        mount["options"] = re.sub(r"\$\{tenant_vip\.start\}", ips[0], re.sub(r"\$\{tenant_vip\.end\}", ips[-1], str(mount["options"])))
    if protos - {"nfs3", "nfs4"} or len(protos) > 1:
        mount["proto_label"] = " + ".join(n for k, n in (("nfs3", "NFSv3"), ("nfs4", "NFSv4"), ("s3", "S3")) if k in protos)
    if "nfs3" not in protos and protos != {"nfs4"}:
        mount.pop("options", None); mount.pop("mount_point", None)      # no NFSv3 mount was measured
    clients = [{"name": c["name"], "host": c["host"], "username": c.get("username", state.cfg["ssh"].get("username"))}
               for c in state.cfg.get("clients", [])]
    pool_name = ((rec or {}).get("vip_pool") or {}).get("name") or tenant.get("vip_pool_name")
    arch = {"vip_pool": {"name": pool_name, "ips": ips}, "view_path": tenant.get("view_path") or ((rec or {}).get("view") or {}).get("path"),
            "protocols": tenant.get("view_protocols") or ((rec or {}).get("view") or {}).get("protocols")}
    cluster = await _cluster_for_report(perf_report.run_windows(runs)) if body.cluster_metrics else {"info": {}, "runs": {}}
    formats = [f for f in ("pptx", "docx") if f in (body.formats or [])]
    if not formats:
        raise HTTPException(400, "Pick PowerPoint, Word or both")
    out = perf_report.report_path(results.RESULTS_DIR)
    common = dict(site=sites.info(state.site)["name"] if state.site else "Test site", unit=body.unit.upper(),
                  vms=str(state.cfg["vms"].get("url", "")).rstrip("/"), tenant=tenant, clients=clients, mount=mount,
                  version=APP_VERSION, expected=expected, cluster=cluster, arch=arch, labels=labels)
    runbook = _report_runbook(body.plan_runs)
    files, res = [], {}
    try:
        if "pptx" in formats:
            res = perf_report.build(runs, out, runbook=runbook if body.runbook_slides else None,
                                    runbook_elsewhere=("word" if "docx" in formats else "export")
                                    if runbook and not body.runbook_slides else "", **common)
            files.append(out.name)
        if "docx" in formats:
            from . import word_report
            tpl = state.site / sites.REPORT_TEMPLATE if state.site else None
            wres = word_report.build(runs, out.with_suffix(".docx"), template=tpl.read_bytes() if tpl and tpl.is_file() else None,
                                     runbook=runbook, **common)
            files.append(wres["file"])
            res = {**wres, **res, "word_template": wres["template"]}
            if not out.with_suffix(".md").exists():
                word_report.write_summary(runs, out.with_suffix(".md"), **common)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {**res, "files": files, "log_id": out.stem, "cluster_runs": len(cluster["runs"]), "expected": expected,
            "runbook": bool(runbook), "runbook_in_slides": bool(runbook) and body.runbook_slides and "pptx" in formats}


# ---------------------------------------------------------------- 🧪 Auto Performance Workbench

def _wb() -> wbm.Workbench:
    if state.workbench is None:
        state.workbench = wbm.Workbench(wbm.Deps(
            sessions=lambda: list(state.sessions.sessions.values()), sh=vpc._sh, ctx_for=_ctx_for,
            cfg=lambda: state.cfg, outputs=lambda: state.provisioner.outputs, vip_ips=lambda: state.provisioner.vip_ips(),
            vms=lambda: VMSClient(state.cfg), cluster_info=_cluster_info, expected=get_expected,
            results_dir=lambda: results.RESULTS_DIR, start_run=_wb_start_run, cluster_samples=_wb_cluster_samples,
            s3=_wb_s3))
    return state.workbench


def _wb_start_run(group: dict, session_ids: list[str]) -> dict:
    return state.sessions.start_run(state.cfg, group, session_ids, _ctx_for,
                                    _masked_vars(state.provisioner.effective_vars(state.cfg, state.vars)))


async def _wb_cluster_samples(a: float, b: float) -> list[dict]:
    from datetime import datetime, timezone
    pts = await _cluster_samples(VMSClient(state.cfg), datetime.fromtimestamp(a, timezone.utc), datetime.fromtimestamp(b, timezone.utc))
    return [x for x in pts if x.get("ts")]


def _wb_s3() -> dict:
    """The onboarded S3 user's keys, the bucket and the endpoint(s) (never logged)."""
    out = state.provisioner.outputs
    obj = lambda k: out.get(k) if isinstance(out.get(k), dict) else {}  # noqa: E731
    keys, cfg = obj("s3_keys"), state.cfg.get("elbencho_s3") or {}
    bucket = (_wb().settings["protocols"]["s3"].get("bucket") or obj("view").get("bucket") or "")
    ep = str(cfg.get("endpoint") or "auto")
    if ep in ("", "auto") or "${" in ep:
        ep = vpc.bracket_endpoint(state.provisioner.vip_ips())
    return {"access": keys.get("access_key"), "secret": keys.get("secret_key"), "bucket": bucket, "endpoint": ep}


@app.get("/api/workbench")
def workbench_state(since: int = 0, ssince: int = 0) -> dict:
    """Settings, plan, checks, stage, the log lines after `since` and the live chart points after `ssince`."""
    out = state.provisioner.outputs
    view = out.get("view") if isinstance(out.get("view"), dict) else {}
    clients = [{"name": c.get("name"), "host": c.get("host")} for c in state.cfg.get("clients") or []]
    return {**_wb().view(since), **_wb().series_since(ssince), "clients": clients,
            "view": {"bucket": view.get("bucket"), "path": view.get("path"), "protocols": view.get("protocols")},
            "mount_options": {p: str((state.cfg.get(sec) or {}).get("options", "")) for p, sec in wbm.MOUNT_SECTION.items()},
            "defaults": wbm.DEFAULTS}


class WbSettingsIn(BaseModel):
    settings: dict


@app.post("/api/workbench/plan")
async def workbench_plan(b: WbSettingsIn) -> dict:
    _no_plan_running()
    wb = _wb()
    if wb.active:
        raise HTTPException(409, "The workbench is running - Stop & restore it first")
    try:
        s = wbm.validate(b.settings)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"plan": wb.make_plan(s)}


@app.post("/api/workbench/check")
async def workbench_check() -> dict:
    _no_plan_running()
    try:
        _wb().start_check()
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.post("/api/workbench/start")
async def workbench_start() -> dict:
    _no_plan_running()
    try:
        _wb().start()
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


class WbNextIn(BaseModel):
    what: str = "protocol"          # "area": the next target area; "protocol": the next protocol


@app.post("/api/workbench/next")
async def workbench_next(b: WbNextIn | None = None) -> dict:
    _wb().next((b.what if b else "protocol"))
    return {"ok": True}


class WbDecisionIn(BaseModel):
    id: str
    approve: bool


@app.post("/api/workbench/proposal")
async def workbench_proposal(b: WbDecisionIn) -> dict:
    try:
        _wb().decide(b.id, b.approve)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.post("/api/workbench/stop")
async def workbench_stop() -> dict:
    """Stop now: the running round ends, then everything the workbench changed on the clients is undone."""
    await _wb().stop()
    return {"ok": True}


@app.post("/api/workbench/restore")
async def workbench_restore() -> dict:
    """Undo what an earlier test left on the clients (e.g. after an app restart in the middle of a test)."""
    _no_plan_running()
    try:
        _wb().start_restore()
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.get("/api/results")
def get_results() -> list[dict]:
    return results.list_files()


@app.get("/api/results/{name}")
def download_result(name: str) -> FileResponse:
    p = (results.RESULTS_DIR / name).resolve()
    if p.parent != results.RESULTS_DIR.resolve() or not p.is_file() or name.startswith("."):
        raise HTTPException(404, "Not found")
    return FileResponse(p, filename=p.name)


# ---------------------------------------------------------------- v2: test plans, advice, the new interface

def _need_site() -> Path:
    if not state.site:
        raise HTTPException(409, NO_SITE_MSG)
    return state.site


def _plan_store() -> plansm.PlanStore:
    return plansm.PlanStore(_need_site())


async def _plan_vperfcheck(coord_sid: str, host_sids: list[str], folder: str | None = None,
                           install: str | None = None, mount_point: str | None = None) -> dict:
    return await _vperfcheck_run(VpcIn(coordinator=coord_sid, hosts=host_sids, dir=folder, install_dir=install,
                                       mount_point=mount_point))


def _plan_vpc_mount_point() -> str:
    """2.1.26: /mnt/<tenant name>_vperf, vperfcheck's own mount point (Alex's design)."""
    try:
        v = state.provisioner.effective_vars(state.cfg, state.vars)
    except Exception:  # noqa: BLE001
        v = state.vars or {}
    return plansm.vpc_mount_point(str(v.get("tenant_name") or ""))


def _plan_vpc_export() -> str:
    """The test area's view (mount.export_path), to tell our own earlier mount from another view's."""
    for sess in state.sessions.sessions.values():
        try:
            _, ctx, _ = _vpc_settings(sess)
            exp = str((ctx.get("mount") or {}).get("export_path") or "")
            return "" if "${" in exp else exp
        except Exception:  # noqa: BLE001
            continue
    return ""


async def _plan_vpc_install(coord_sid: str, install: str, mount_point: str) -> tuple[bool, str]:
    """Install vperfcheck on the view (only if missing): the first machine downloads it; if it can't (no internet
    there), this computer downloads it and copies it over. Then jq is checked. (ok, what happened)."""
    coord = state.sessions.sessions.get(coord_sid)
    if coord is None or coord.status != "connected":
        return False, "the first machine's console is not connected (Machines: Connect)"
    cname = coord.client["name"]
    q = vpc.q
    rc, txt = await vpc._sh(coord, f"cat {q(install)}/.version && ls {q(install)}/profiles")
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if rc == 0 and lines:
        _vpc_state_update(version=lines[0], profiles=lines[1:], install_dir=install)
        detail = f"{lines[0]}, already installed"
    else:
        st, _, _ = _vpc_settings(coord)
        group = {"id": "vperfcheck-install", "label": "Install vperfcheck", "delay_between_commands_seconds": 0,
                 "per_session": {coord.id: vpc.install_commands(str(st["url"]), install, coord.client["username"],
                                                                mount_point)}}
        run = await _wait_session_run(_start(group, [coord.id])["run_id"])
        tail = _run_tail(run)
        good, how = run.get("status") == "done", f"downloaded on {cname}"
        if not good and NO_NET_RE.search(tail or ""):
            good, tail = await _vpc_install_from_laptop(coord, str(st["url"]), install)
            how = f"{cname} has no internet access, so this computer downloaded it and copied it over"
            if not good:
                return False, (f"neither {cname} nor this computer could download vperfcheck ({tail}). Download it "
                               f"on a computer with internet access and unpack it into {install}, then run the plan again")
        if not good:
            return False, f"on {cname}: {tail}"
        rc, out = await vpc._sh(coord, f"cat {q(install)}/.version 2>/dev/null; echo; ls {q(install)}/profiles 2>/dev/null")
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        if lines:
            _vpc_state_update(version=lines[0], profiles=lines[1:], install_dir=install)
        detail = f"{lines[0] if lines else 'vperfcheck'}, {how} (it was not there)"
    rc, _ = await vpc._sh(coord, "command -v jq")
    if rc != 0:
        return False, f"jq is missing on {cname}; vperfcheck needs it. Install it on Machines (Missing packages, Install), then run the plan again"
    return True, detail


async def _plan_vpc_trust(coord_sid: str, host_sids: list[str]) -> tuple[bool, str]:
    """SSH sign-in from the first machine to every machine with no password, set up only if the test fails."""
    coord = state.sessions.sessions.get(coord_sid)
    hosts = [state.sessions.sessions[h] for h in host_sids if h in state.sessions.sessions]
    up = [h for h in hosts if h.status == "connected"]
    others = ", ".join(h.client["name"] for h in up if h.id != coord_sid) or "itself"
    bad = False
    async for e in vpc.trust_test(coord, up):
        bad = bad or e.get("status") == "failed"
    if not bad:
        return True, f"{coord.client['name']} to {others}: already set up"
    good = True
    async for e in vpc.trust_setup(coord, up):
        good = good and e.get("status") != "failed"
    _vpc_state_update(trust={"coordinator": coord.client["name"], "hosts": [h.client["host"] for h in up],
                             "ok": good, "at": results_now()})
    bad = False
    async for e in vpc.trust_test(coord, up):
        bad = bad or e.get("status") == "failed"
    if bad or not good:
        return False, (f"{coord.client['name']} still can't sign in to {others} after adding the key (SSH there may "
                       "allow passwords only: PubkeyAuthentication must be yes in /etc/ssh/sshd_config)")
    return True, f"{coord.client['name']} to {others}: set up, one key added"


def _vpc_plan_sessions(plan: dict) -> tuple:
    sessions, missing = _wb()._sessions_for(plan["settings"]["clients"])
    return sessions, missing


def _vpc_commands(plan: dict, mp: str) -> list[str]:
    """What Run plan will run for vperfcheck's set-up and clean-up, in order (the dry run; nothing runs)."""
    q = vpc.q(mp)
    names = plan["settings"]["clients"] or ["client-01"]
    first = names[0]
    install = mp.rstrip("/") + "/vperfcheck"
    try:
        url = str(vpc.merged(state.cfg.get("vperfcheck"))["url"])
    except Exception:  # noqa: BLE001
        url = "<vperfcheck download address>"
    others = [n for n in names[1:]]
    return [f"every machine: mountpoint -q {q}; ls -A {q}   (check: empty or already this test area)",
            f"every machine: sudo mkdir -p {q}   (only where it is missing)",
            f"every machine: sudo mount -t nfs -o <this plan's mount options> <VIP>:<the test area's view> {q}",
            f"{first}: cat {install}/.version   (installed already?)",
            f"{first}: download {url} and unpack it into {install}   (only if it is not there)",
            f"{first}: command -v jq",
            (f"{first}: ssh -o BatchMode=yes <each of {', '.join(others)}> true; only if that fails: make a key and add "
             f"it to ~/.ssh/authorized_keys there") if others else f"{first}: SSH sign-in to itself (only if it fails)",
            f"{first}: cd {install} && ./vperfcheck.sh --dir {mp}/benchmark-test-files/<protocol>/vperfcheck "
            "--test <each goal's profile> --time <goal minutes> ...",
            f"{first}: delete the test files in {mp}/benchmark-test-files/<protocol>/vperfcheck",
            f"every machine: sudo umount {q}; sudo rmdir {q}   (rmdir only where the run made it)"]


@app.get("/api/v2/plans/{pid}/vperfcheck-ready")
async def v2_vpc_ready(pid: str) -> dict:
    """2.1.26 Check the machines: what Run plan would find for vperfcheck's set-up (folder, mount, install, SSH
    sign-in), and the commands it would run. It only reads: nothing changes on the machines."""
    plan = _plan_store().get(pid)
    if not plan:
        raise HTTPException(404, "No such plan")
    mp = _plan_vpc_mount_point()
    out = {"mount_point": mp, "install_dir": mp.rstrip("/") + "/vperfcheck", "items": [],
           "commands": _vpc_commands(plan, mp), "coordinator": (plan["settings"]["clients"] or [""])[0]}
    sessions, missing = _vpc_plan_sessions(plan)
    for n in missing:
        out["items"].append({"step": "console", "machine": n, "state": "problem",
                             "text": f"{n}'s console is not open (Machines: Connect). Run plan needs it"})
    if not sessions:
        return {**out, "ready": False}
    q = vpc.q(mp)
    export = _plan_vpc_export()
    check = (f'if mountpoint -q {q}; then echo "MOUNTED $(findmnt -n -o SOURCE -M {q})"; '
             f'elif [ -d {q} ]; then if [ -z "$(ls -A {q} 2>/dev/null)" ]; then echo EMPTY; else echo FILES; fi; '
             'else echo MISSING; fi')
    mounted_coord = False
    for x in sessions:
        n = x.client["name"]
        if x.status != "connected":
            out["items"].append({"step": "console", "machine": n, "state": "problem",
                                 "text": f"{n}'s console is not connected (Machines: Connect)"})
            continue
        rc, txt = await vpc._sh(x, check)
        line = (txt.strip().splitlines() or [""])[-1].strip()
        if line.startswith("MOUNTED"):
            src = line[7:].strip()
            same = bool(export) and src.split(":", 1)[-1].rstrip("/") == export.rstrip("/")
            out["items"].append({"step": "folder", "machine": n, "state": "ok" if same else "problem",
                                 "text": f"{mp} is already mounted with this test area; Run plan mounts it again with "
                                         "this plan's settings" if same else
                                 f"{mp} is mounted with another view ({src}); Run plan would stop here"})
            mounted_coord = mounted_coord or (same and x.id == sessions[0].id)
        elif line == "FILES":
            out["items"].append({"step": "folder", "machine": n, "state": "problem",
                                 "text": f"{mp} holds other files; Run plan would stop here"})
        elif line in ("EMPTY", "MISSING"):
            out["items"].append({"step": "folder", "machine": n, "state": "todo",
                                 "text": (f"{mp} is there and empty" if line == "EMPTY" else f"{mp} is missing; Run plan makes it")
                                 + ", then mounts the view there"})
        else:
            out["items"].append({"step": "folder", "machine": n, "state": "problem",
                                 "text": f"could not check {mp}: {txt.strip()[-200:]}"})
    coord = sessions[0]
    if coord.status == "connected":
        cname = coord.client["name"]
        if mounted_coord:
            rc, txt = await vpc._sh(coord, f"cat {vpc.q(out['install_dir'])}/.version")
            out["items"].append({"step": "install", "machine": cname, "state": "ok" if rc == 0 and txt.strip() else "todo",
                                 "text": f"vperfcheck {txt.strip()} is installed" if rc == 0 and txt.strip() else
                                 "vperfcheck is not installed; Run plan installs it"})
        else:
            out["items"].append({"step": "install", "machine": cname, "state": "todo",
                                 "text": f"whether vperfcheck is installed shows once {mp} is mounted; Run plan "
                                         "installs it only if it is missing"})
        rc, _ = await vpc._sh(coord, "command -v jq")
        if rc != 0:
            out["items"].append({"step": "jq", "machine": cname, "state": "problem",
                                 "text": f"jq is missing on {cname} (Machines: Missing packages, Install); Run plan "
                                         "would stop here"})
        up = [h for h in sessions if h.status == "connected"]
        bad: list[str] = []
        labels: dict = {}
        async for e in vpc.trust_test(coord, up):
            if e.get("label"):
                labels[e.get("step")] = e["label"]
            if e.get("status") == "failed":
                bad.append(labels.get(e.get("step"), "a machine").split(" (")[0])
        out["items"].append({"step": "trust", "machine": cname, "state": "todo" if bad else "ok",
                             "text": (f"{cname} can't sign in to {', '.join(bad)} over SSH without a password yet; "
                                      "Run plan sets it up") if bad else f"SSH sign-in from {cname} works"})
    return {**out, "ready": not any(x["state"] == "problem" for x in out["items"])}


async def _wait_session_run(rid: str, timeout: float = 900) -> dict:
    loop = asyncio.get_event_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        run = state.sessions.runs.get(rid) or {}
        if run.get("status") not in (None, "running", "queued", "pending"):
            return run
        await asyncio.sleep(0.5)
    return state.sessions.runs.get(rid) or {}


def _run_tail(run: dict) -> str:
    outs = [c.get("error") or c.get("output") or "" for cl in run.get("clients") or [] for c in cl.get("commands") or []]
    txt = next((o for o in reversed(outs) if o.strip()), "") or run.get("error") or ""
    return ANSI_STRIP.sub("", txt).strip()[-400:]


ANSI_STRIP = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
NO_NET_RE = re.compile(r"Could not resolve host|Failed to connect|Connection timed out|Network is unreachable|"
                       r"unable to resolve host|Temporary failure in name resolution|curl: \(\d+\)|wget: ", re.I)


async def _vpc_install_from_laptop(coord, url: str, install: str) -> tuple[bool, str]:
    """2.1.26: the first machine could not download vperfcheck (no internet there): this computer downloads it and
    copies it over SSH, then the first machine unpacks it into the install folder."""
    import httpx
    import time as _t
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=180) as c:
            r = await c.get(url)
            r.raise_for_status()
            data = r.content
    except Exception as e:  # noqa: BLE001
        return False, f"this computer could not download it either ({type(e).__name__}: {str(e)[:200]})"
    tmp = f"/tmp/vtb-vperfcheck-{int(_t.time())}.tar.gz"
    try:
        async with coord.conn.start_sftp_client() as sftp:
            async with sftp.open(tmp, "wb") as f:
                await f.write(data)
    except Exception as e:  # noqa: BLE001
        return False, f"could not copy it to {coord.client['name']} ({type(e).__name__}: {str(e)[:200]})"
    d = vpc.q(install)
    rc, out = await vpc._sh(coord, f"mkdir -p {d} && tar -xzf {tmp} -C {d} --strip-components=1 && rm -f {tmp} "
                                   f"&& chmod +x {d}/vperfcheck.sh && cat {d}/.version", timeout=300)
    return rc == 0, out.strip()[-300:]


async def _plan_vpc_goal(coord_sid: str, host_sids: list[str], mode: str, folder: str, profile: str, tm: str,
                         prep: str, install: str | None = None, mount_point: str | None = None,
                         opts: dict | None = None) -> dict:
    """One vperfcheck run for one plan goal: one profile, the goal's time, the folder on vperfcheck's own mount,
    with the plan's vperfcheck options (2.1.26)."""
    o = opts or {}
    adv = {k: str(o[k]) for k in ("block", "iodepth") if o.get(k)}
    try:
        return await _vperfcheck_run(VpcIn(coordinator=coord_sid, hosts=host_sids, mode=mode, dir=folder or None,
                                           tests=[profile], prep_mode=prep, time=tm, noloop=False,
                                           prep_size=str(o.get("prep_size") or "") if prep == "size" else "",
                                           threads=str(o["threads"]) if o.get("threads") else None,
                                           advanced=adv, passthrough=str(o.get("extra") or ""),
                                           install_dir=install, mount_point=mount_point))
    except HTTPException as e:
        raise RuntimeError(str(e.detail)) from None


async def _plan_stop_vperfcheck(coord_sid: str, host_sids: list[str]) -> dict:
    return await vperfcheck_stop(VpcIn(coordinator=coord_sid, hosts=host_sids))


async def _plan_stop_run(run_id: str, sids: list[str]) -> None:
    """Stop a running SSH run group of a test plan (a fio goal, the vperfcheck step) by its run id: Ctrl-C to the
    command on each client, then pkill of the plan's fio (sudo, as fio runs with sudo)."""
    run = state.sessions.runs.get(run_id)
    if not run or run.get("status") != "running":
        return
    wb = _wb()
    for sid in sids:
        s = state.sessions.sessions.get(sid)
        if s is None:
            continue
        proc = getattr(s, "active_proc", None)
        if proc is not None:
            try:
                proc.stdin.write("\x03")
            except Exception:  # noqa: BLE001 - the command may just have ended
                pass
        if run.get("group") in ("fio",):
            try:
                await wb._run(s, fiom.stop_command(), display="stop fio (Stop pressed)", sudo=True, timeout=30)
            except Exception:  # noqa: BLE001
                pass


def _runner() -> plansm.PlanRunner:
    if state.plan_runner is None:
        state.plan_runner = plansm.PlanRunner({
            "wb": _wb, "store": _plan_store, "runs": lambda: state.sessions.runs,
            "start_group": lambda g, sids: state.sessions.start_run(
                state.cfg, g, sids, _ctx_for, _masked_vars(state.provisioner.effective_vars(state.cfg, state.vars))),
            "vperfcheck": _plan_vperfcheck, "sessions_for": lambda names: _wb()._sessions_for(names),
            "vpc_goal": _plan_vpc_goal,
            "vpc_mount_point": _plan_vpc_mount_point, "vpc_export": _plan_vpc_export,
            "vpc_install": _plan_vpc_install, "vpc_trust": _plan_vpc_trust,
            "stop_run": _plan_stop_run, "stop_vperfcheck": _plan_stop_vperfcheck,
            "snapshot": lambda p, r, log: _plan_snapshot(p, r, log),   # 2.1.26: keep more with each run
            "mount_point": lambda sec: (lambda v: v if v and "${" not in v else "")(
                str((state.cfg.get(sec) or {}).get("mount_point") or ""))})
    return state.plan_runner


def _site_plan_counts(path: str) -> dict:
    try:
        ps = plansm.PlanStore(Path(path)).load()
    except Exception:  # noqa: BLE001 - a broken plans.yaml must not hide the site
        return {"plans": 0, "last_run": None}
    runs = [r for p in ps for r in p.get("runs") or []]
    last = max(runs, key=lambda r: r.get("started") or "", default=None)
    return {"plans": len(ps), "last_run": {k: last.get(k) for k in ("plan_name", "status", "started", "finished")}
            if last else None,
            "goals_met": sum(1 for r in (last or {}).get("results") or [] if r.get("reached")),
            "goals_total": len((last or {}).get("results") or [])}


class SiteCheckIn(BaseModel):
    checks: list[str] = ["env"]          # "env": the environment check; "path": tracepath + iperf3


def _site_protocols() -> list[str]:
    """The protocols that are on for this site: the test area's view if there is one, else the setting."""
    view = state.provisioner.outputs.get("view")
    protos = (view.get("protocols") if isinstance(view, dict) else None) or (state.vars or {}).get("view_protocols") or ["NFS"]
    m = {"NFS": "nfs3", "NFS4": "nfs4", "S3": "s3"}
    return [m[p] for p in protos if p in m]


@app.get("/api/v2/site-protocols")
def v2_site_protocols() -> dict:
    return {"protocols": _site_protocols()}


@app.post("/api/v2/site-check")
async def v2_site_check(b: SiteCheckIn) -> dict:
    """Checks for the whole site without a plan: every machine, every protocol that is on. What the environment check
    finds is kept and feeds the suggested settings of every new plan."""
    _need_site()
    _no_plan_running()
    wb = _wb()
    if wb.active:
        raise HTTPException(409, "The workbench is running - wait for it to finish")
    names = [str(c.get("name")) for c in state.cfg.get("clients") or [] if c.get("name")]
    if not names:
        raise HTTPException(400, "Add a machine first (Get ready › Machines)")
    started = []
    if "env" in b.checks:
        protos = _site_protocols() or ["nfs3"]
        raw = {"clients": names, "round_seconds": wb.settings.get("round_seconds", 60),
               "protocols": {p: {"enabled": p in protos, "goals": {"read_tp": {"target": 1, "minutes": 15}} if p in protos else {}}
                             for p in ("nfs3", "nfs4", "s3")}}
        for p in ("nfs3", "nfs4"):
            old = (wb.settings.get("protocols") or {}).get(p) or {}
            if old.get("path"):
                raw["protocols"][p]["path"] = old["path"]
        try:
            s = wbm.validate(raw)
        except ValueError as e:
            raise HTTPException(400, str(e))
        # the check needs workbench settings; the ones the classic workbench saved are put back afterwards
        before = (copy.deepcopy(wb.settings), copy.deepcopy(wb.plan), wb._file("settings").exists())
        wb.make_plan(s)
        wb.site_only = True
        try:
            wb.start_check()
        except RuntimeError as e:
            _restore_wb(before)
            raise HTTPException(409, str(e))
        started.append("env")
        asyncio.create_task(_after_site_check(before, names if "path" in b.checks else None))
    if "path" in b.checks:
        if "env" in started:
            pass   # started by _after_site_check once the environment check is done
        else:
            try:
                wb.start_path_check(names)
            except RuntimeError as e:
                raise HTTPException(409, str(e))
        started.append("path")
    return {"started": started}


def _restore_wb(before: tuple) -> None:
    wb = _wb()
    wb.site_only = False
    settings, plan, had_file = before
    if had_file:
        wb.save_settings(settings)
    else:
        wb.settings = settings
        wb._file("settings").unlink(missing_ok=True)
    wb.plan = plan


async def _after_site_check(before: tuple, path_names: list[str] | None) -> None:
    wb = _wb()
    while wb.task and not wb.task.done():
        await asyncio.sleep(1)
    _restore_wb(before)
    if path_names:
        try:
            wb.start_path_check(path_names)
        except RuntimeError:
            pass


# ---------------------------------------------------------------- localports (2.1.11)

@app.get("/api/v2/localports")
def v2_localports() -> dict:
    """The localports switch of each NFS mount and every machine's data ports."""
    return {"on": {p: lpm.enabled(state.cfg.get(sec) or {}) for p, sec in wbm.MOUNT_SECTION.items()},
            "clients": [{"name": c.get("name"), "localports": str(c.get("localports") or "")} for c in state.cfg.get("clients") or []]}


class LocalPortsIn(BaseModel):
    client: str
    localports: str = ""


@app.put("/api/v2/localports")
def v2_set_localports(b: LocalPortsIn) -> dict:
    """Save one machine's data ports (localports=), e.g. 10.20.1.11~10.20.2.11; empty removes them."""
    try:
        spec = lpm.normalize(b.localports)
    except ValueError as e:
        raise HTTPException(400, f"{b.client}: {e}")
    raw = config_store.read_raw(config_path())
    data = raw["data"]
    clients = data.get("clients") or []
    entry = next((c for c in clients if isinstance(c, dict) and c.get("name") == b.client), None)
    if entry is None:
        raise HTTPException(404, f"Unknown machine {b.client}")
    if spec:
        entry["localports"] = spec
    else:
        entry.pop("localports", None)
    res = config_store.save_data(config_path(), data)
    if not res["ok"]:
        raise HTTPException(400, {"errors": res["errors"]})
    for c in state.cfg.get("clients") or []:      # the loaded config too (a full reload would reset onboarding)
        if c.get("name") == b.client:
            if spec:
                c["localports"] = spec
            else:
                c.pop("localports", None)
    return v2_localports()


class LocalPortsDetectIn(BaseModel):
    clients: list[str] = []


@app.post("/api/v2/localports/detect")
async def v2_detect_localports(b: LocalPortsDetectIn) -> dict:
    """Read each connected machine's network cards (read-only) and suggest its data ports for localports="""
    journal.SOURCE.set("Find data ports (button)")
    ips = state.provisioner.vip_ips() if state.provisioner else []
    script = lpm.detect_script(ips[0] if ips else None)
    out = []
    for name in b.clients or [c.get("name") for c in state.cfg.get("clients") or []]:
        s = next((x for x in state.sessions.sessions.values() if (x.origin or x.client.get("name")) == name and x.status == "connected"), None)
        if not s:
            out.append({"name": name, "error": "not connected"})
            continue
        rc, text = await vpc._sh(s, script, timeout=30)
        f = lpm.parse_detect(text)
        # the same three commands and choice as right before mounting (2.1.12)
        rdma = any("proto=rdma" in str((state.cfg.get(sec) or {}).get("options") or "") and lpm.enabled(state.cfg.get(sec) or {})
                   for sec in wbm.MOUNT_SECTION.values())
        d = await lpm.detect_for(s, vpc._sh, ips[0] if ips else None, rdma)
        devs = {ip: n["dev"] for n in f["nics"] for ip in [a.split("/")[0] for a in n.get("addrs") or []]}
        out.append({"name": name, "nics": f["nics"], "route": f["route"], "vastnfs": f["vastnfs"],
                    "data_ports": [devs.get(ip, ip) for ip in d["ports"]], "suggested": d["spec"],
                    "notes": d["notes"] + lpm.arp_notes(f["sysctl"]) + lpm.tcp_notes(f["sysctl"]), "log": lpm.detect_log(d)})
    return {"clients": out}


class ArpIn(BaseModel):
    clients: list[str] = []
    action: str = "set"          # set | remove
    persist: bool = False        # set: also write /etc/sysctl.d so it lasts after a reboot


async def _arp_plan(b: ArpIn) -> list[dict]:
    """Per machine: its data ports, the current ARP values (read-only) and the exact commands Set or Remove would run."""
    if b.action not in ("set", "remove"):
        raise HTTPException(400, "action: set or remove")
    ips = state.provisioner.vip_ips() if state.provisioner else []
    store = arpm.Store(results.RESULTS_DIR / ".arp-original.json")
    out = []
    for name in b.clients or [c.get("name") for c in state.cfg.get("clients") or []]:
        s = next((x for x in state.sessions.sessions.values() if (x.origin or x.client.get("name")) == name and x.status == "connected"), None)
        if not s:
            out.append({"name": name, "error": "not connected"})
            continue
        rc, text = await vpc._sh(s, lpm.detect_script(ips[0] if ips else None), timeout=30)
        f = lpm.parse_detect(text)
        devs = [n["dev"] for n in lpm.data_ports(f["nics"], f["route"], s.client.get("host"))]
        rc, text = await vpc._sh(s, arpm.read_script(devs), timeout=30)
        cur = arpm.parse_read(text)
        orig = (store.load().get(name) or {})
        cmds = arpm.set_commands(devs, b.persist) if b.action == "set" else arpm.remove_commands(devs, orig)
        out.append({"name": name, "sid": s.id, "devs": devs, "current": cur, "is_set": arpm.is_set(cur, devs),
                    "original": orig, "commands": cmds, "sudo": s.use_sudo})
    return out


@app.post("/api/v2/arp/preview")
async def v2_arp_preview(b: ArpIn) -> dict:
    """What Set ARP or Remove ARP would run on each machine (read-only)."""
    journal.SOURCE.set(f"{'Set' if b.action == 'set' else 'Remove'} ARP (looking first)")
    return {"clients": await _arp_plan(b)}


@app.post("/api/v2/arp/apply")
async def v2_arp_apply(b: ArpIn) -> dict:
    """Run Set ARP or Remove ARP on the machines the user confirmed, with sudo, as one run (console and Logs). Set first
    records each machine's values; Remove puts them back and forgets them. Never called by a test."""
    _no_plan_running()
    label = "Set ARP" if b.action == "set" else "Remove ARP"
    journal.SOURCE.set(f"{label} (button)")
    plan = [p for p in await _arp_plan(b) if not p.get("error")]
    if not plan:
        raise HTTPException(400, "No connected machine to change")
    store = arpm.Store(results.RESULTS_DIR / ".arp-original.json")
    for p in plan:
        if b.action == "set":
            store.remember(p["name"], {k: v for k, v in p["current"].items()})
        else:
            store.forget(p["name"])
    group = {"id": "arp", "label": label + (" (kept after reboot)" if b.action == "set" and b.persist else ""),
             "sudo": True, "delay_between_commands_seconds": 0, "command_timeout_seconds": 60,
             "per_session": {p["sid"]: [{"run": c, "display": c} for c in p["commands"]] for p in plan}}
    try:
        run = state.sessions.start_run(state.cfg, group, [p["sid"] for p in plan], _ctx_for,
                                       _masked_vars(state.provisioner.effective_vars(state.cfg, state.vars)))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"run_id": run["run_id"], "clients": [p["name"] for p in plan]}


@app.get("/api/v2/sites")
def v2_sites() -> dict:
    """The home page: every site with its plan count and last plan run."""
    out = list_sites()
    for s in out["sites"]:
        s.update(_site_plan_counts(s.get("path") or ""))
    pr = state.plan_runner.view() if state.plan_runner else None
    out["running"] = pr if pr and pr.get("status") == "running" else None
    return out


def _runbook_text(chosen: list, missing: list[str], title: str, scope: str) -> tuple[str, list]:
    """The runbook's Markdown (and its goals with their facts) for these (run, goal) pairs: the one source of the
    exported runbook and of the runbook chapter in the Word and PowerPoint reports."""
    from . import runbook as rbm
    rows = journal.read(limit=10 ** 7)
    hosts = {c.get("name"): c.get("host") for c in state.cfg.get("clients") or [] if isinstance(c, dict)}

    def round_file(rid: str) -> dict | None:
        try:
            return json.loads((results.RESULTS_DIR / f"{rid}.json").read_text())
        except (OSError, ValueError):
            return None
    items = []
    for run, g in chosen:
        f = rbm.facts(run, g, rows, round_file, dict(hosts))
        f["mode"] = g.get("elbencho_mode") or ""      # older runs: unknown (the plan may have changed since)
        items.append((run, g, f))
    site = (_site_info() or {}).get("name") or ""
    return rbm.render(title, site, items, missing, scope), items


def _report_runbook(ids: list[str]) -> str | None:
    """2.1.21: the runbook of a report: for each goal, the best run among the plan runs the report covers."""
    from . import runbook as rbm
    if not ids:
        return None
    found = {r.get("run_id"): r for r in _plan_store().all_runs()}
    runs = [found[i] for i in dict.fromkeys(ids) if i in found]
    chosen = rbm.best_per_goal(runs)
    if not chosen:
        return None
    missing = []
    for kind in ("read", "write"):
        if not any(g["area"].startswith(kind) for _, g in chosen):
            missing.append(f"The runs in this report have no measured {kind} goal, so the runbook has no {kind} steps.")
    title = ("Runbook: the best run of each goal in this report" if len(runs) > 1
             else f"Runbook: {runs[0].get('plan_name') or 'test plan'}, best read and write")
    return _runbook_text(chosen, missing, title, "site" if len(runs) > 1 else "run")[0]


@app.get("/api/v2/runbook")
def v2_runbook(run_id: str = "", best: bool = False, format: str = "json", plan: str = ""):
    """2.1.19: a runbook (Markdown) of one plan run's best read and write, or of the best run of each goal on this
    site (best=true): the mount commands, read-ahead and elbencho commands that ran, step by step.
    2.1.26: plan=<id> with best=true: the best run of each goal of that plan only (Results by test plan)."""
    from . import runbook as rbm
    runs = [r for r in _plan_store().all_runs() if any(rbm.done(g) for g in r.get("results") or [])]
    if best and plan:
        runs = [r for r in runs if r.get("plan_id") == plan]
    if best:
        chosen = rbm.best_per_goal(runs)
        missing = [] if chosen else ["No goal has been measured on this site yet."]
        if chosen and not any(r["area"].startswith("read") for _, r in chosen):
            missing.append("No read goal has been measured on this site yet.")
        if chosen and not any(r["area"].startswith("write") for _, r in chosen):
            missing.append("No write goal has been measured on this site yet.")
        title, stem = "Runbook: the best run of each goal", "best-runs"
    else:
        run = next((r for r in _plan_store().all_runs() if r.get("run_id") == run_id), None)
        if run is None:
            raise HTTPException(404, "No such test plan run on this site")
        chosen = rbm._ordered([(run, g) for g in run.get("results") or [] if rbm.done(g)])
        if not chosen:
            raise HTTPException(400, "This run has no measured goal, so there is nothing to put in a runbook")
        missing = rbm.missing_lines([g for _, g in chosen], runs, rbm.tool(run))
        title, stem = f"Runbook: {run.get('plan_name') or 'test plan'}, best read and write", run.get("run_id", "run")
    site = (_site_info() or {}).get("name") or ""
    text, items = _runbook_text(chosen, missing, title, "site" if best else "run")
    name = re.sub(r"[^\w.-]+", "-", f"runbook-{site or 'site'}-{stem}").strip("-") + ".md"
    if format == "pdf":         # 2.1.22: the same text as a PDF
        from . import runbook_pdf
        pdf = runbook_pdf.render(text, f"{site or 'VAST Test Bench'} · {title}")
        fn = name[:-3] + ".pdf"
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{fn}"'})
    return {"name": name, "text": text, "goals": len(items), "missing": missing,
            "older": sorted({f"{rbm.PROTOS.get(g['protocol'])} {rbm.AREAS.get(g['area'])}" for _, g, f in items
                             if f["mount_src"] == "log" or f["setup_src"] == "log"}),
            "not_recorded": sorted({f"{rbm.PROTOS.get(g['protocol'])} {rbm.AREAS.get(g['area'])}" for _, g, f in items
                                    if (g["protocol"] in ("nfs3", "nfs4") and (not f["mounts"] or not f["ra"]))
                                    or (f["tool"] == "elbencho" and not f["port"])})}


def _health_plan(store: "plansm.PlanStore") -> None:
    """2.1.26 (Alex's pick): every site gets one ready-made "VAST health check" plan with vperfcheck as its tool and
    vperfcheck's default NFS profiles as its goals, made once (deleting it does not bring it back)."""
    flag = store.path.parent / ".vtb-health-plan-made"
    if flag.exists():
        return
    try:
        if not any(p.get("tool") == "vperfcheck" for p in store.load()):
            raw = {"name": "VAST health check", "tool": "vperfcheck",
                   "note": "VAST's own standard test. Run plan mounts its own folder and sets vperfcheck up by itself.",
                   "goals": [{"protocol": "nfs3", "area": "write_tp", "minutes": 5},
                             {"protocol": "nfs3", "area": "read_tp", "minutes": 5}],
                   "steps": {"env_check": False, "vperfcheck": False},
                   "settings": {"clients": [c.get("name") for c in state.cfg.get("clients") or [] if c.get("name")]}}
            store.upsert(plansm.validate(raw, get_expected()))
        flag.write_text("made\n")
    except Exception:  # noqa: BLE001 - a site without machines or targets yet: try again next time
        pass


@app.get("/api/v2/plans")
def v2_plans() -> dict:
    store = _plan_store()
    _health_plan(store)
    return {"plans": store.load(), "vpc_mount_point": _plan_vpc_mount_point(), "deleted_plans": store.load_deleted(), "starters": plansm.STARTERS,
            "running": _runner().view(), "ignored_settings": {"fio": plansm.FIO_IGNORES, "elbencho": [], "vperfcheck": plansm.VPC_IGNORES},
            "tools": list(plansm.TOOLS), "areas": {k: {"label": v[0], "unit": v[1]} for k, v in wbm.AREAS.items()},
            "protocols": wbm.PROTOS, "clients": [c.get("name") for c in state.cfg.get("clients") or []],
            "expected": get_expected()}


class PlanIn(BaseModel):
    plan: dict


@app.post("/api/v2/plans")
def v2_save_plan(b: PlanIn) -> dict:
    store = _plan_store()
    try:
        clean = plansm.validate(b.plan, get_expected())
    except ValueError as e:
        raise HTTPException(400, str(e))
    if b.plan.get("id"):
        if not store.get(str(b.plan["id"])):
            raise HTTPException(404, "No such plan")
        clean["id"] = str(b.plan["id"])
    return {"plan": store.upsert(clean)}


@app.post("/api/v2/plans/{pid}/duplicate")
def v2_duplicate_plan(pid: str) -> dict:
    store = _plan_store()
    p = store.get(pid)
    if not p:
        raise HTTPException(404, "No such plan")
    copy_ = {k: v for k, v in p.items() if k not in ("id", "runs", "created", "updated")}
    copy_["name"] = (p["name"] + " (copy)")[:80]
    return {"plan": store.upsert(copy_)}


@app.delete("/api/v2/plans/{pid}")
def v2_delete_plan(pid: str) -> dict:
    r = state.plan_runner
    if r and r.active and (r.run or {}).get("plan_id") == pid:
        raise HTTPException(409, "This plan is running. Stop it on the Live run screen first.")
    if not _plan_store().delete(pid):
        raise HTTPException(404, "No such plan")
    return {"ok": True}


class PlanRunIn(BaseModel):
    only: list[str] = []     # goal ids; empty = every goal


@app.post("/api/v2/plans/{pid}/run")
async def v2_run_plan(pid: str, b: PlanRunIn | None = None) -> dict:
    p = _plan_store().get(pid)
    if not p:
        raise HTTPException(404, "No such plan")
    try:
        return {"run": _runner().start(p, (b.only if b else None) or None)}
    except RuntimeError as e:
        raise HTTPException(409, str(e))


@app.post("/api/v2/plan-run/stop")
async def v2_stop_plan() -> dict:
    try:
        await _runner().stop()
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.get("/api/v2/plan-run")
def v2_plan_run() -> dict:
    return {"run": _runner().view()}


class AdviceIn(BaseModel):
    plan: dict = {}


@app.post("/api/v2/advice")
def v2_advice(b: AdviceIn) -> dict:
    """Best-practice suggestions for a plan on this site, each with a reason and its source. Uses what the last
    environment check found (clients' NICs, CPUs, the VAST NFS driver, the cluster) when there is one."""
    _need_site()
    wb = _wb()
    try:
        plan = plansm.check_advice_input(b.plan or {})
    except ValueError as e:
        raise HTTPException(422, str(e))
    s = plan.get("settings") or {}
    mopts = {p: str((state.cfg.get(sec) or {}).get("options", "")) for p, sec in wbm.MOUNT_SECTION.items()}
    try:
        mopts = {p: render(v, state.provisioner.context(state.cfg, state.vars)) if "${" in v else v for p, v in mopts.items()}
    except Exception:  # noqa: BLE001 - unrendered options still show nconnect
        pass
    ctx = {"tool": plan.get("tool") or "elbencho", "goals": plan.get("goals") or [],
           "round_seconds": s.get("round_seconds"), "facts": wb.facts, "cluster": wb.cluster,
           "mount_opts": wb.cluster.get("mount_opts") or mopts,
           "localports": {p: lpm.enabled(state.cfg.get(sec) or {}) for p, sec in wbm.MOUNT_SECTION.items()},
           "read_ahead_kb": {p: (s.get(p) or {}).get("read_ahead_kb", 16384) for p in ("nfs3", "nfs4")},
           "vip_count": len(state.provisioner.vip_ips() or []),
           "s3_endpoint": (state.cfg.get("elbencho_s3") or {}).get("endpoint"),
           "clients": len(s.get("clients") or state.cfg.get("clients") or []),
           "client_names": list(s.get("clients") or [])}
    try:
        advice = advisor.advise(ctx)
    except (TypeError, ValueError, AttributeError, KeyError) as e:
        raise HTTPException(422, f"The plan could not be read for advice: {e}")
    return {"advice": advice, "checked": bool(wb.facts),
            "suggest": wb.cluster.get("suggest") or {}, "realistic": wb.cluster.get("realistic") or {},
            "sources": advisor.SOURCES}


# ---------------------------------------------------------------- v2: Results by test plan (2.1.26)
# One plan at a time: the best result per goal, then every phase of the run in the order it ran, with its commands
# and output per machine (app/plan_results.py puts it together from the run record, its snapshot, the result files
# and the command log).
import time  # noqa: E402 - the Results routes below need the clock

def _results_secrets() -> list[str]:
    """Passwords and keys the site knows, so the Results page and its zip never show them."""
    out: set[str] = set()

    def walk(node, key: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, str(k))
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, str) and re.search(r"password|secret|passwd|token", key, re.I) and len(node) >= 4 \
                and "*" not in node and not node.startswith("${"):
            out.add(node)
    walk(state.cfg or {})
    try:
        walk(state.provisioner.effective_vars(state.cfg, state.vars) or {})
    except Exception:  # noqa: BLE001 - no site, no vars
        pass
    for s in list(state.sessions.sessions.values()):
        out |= {x for x in getattr(s, "extra_secrets", ()) if len(x) >= 4}
    return sorted(out, key=len, reverse=True)


def _results_mask():
    from . import runbook as rbm
    secrets_ = _results_secrets()

    def mask(text: str) -> str:
        text = rbm.mask(text)
        for sec in secrets_:
            text = text.replace(sec, "********")
        return text
    return mask


def _results_plans() -> list[dict]:
    store = _plan_store()
    out = [{**p, "deleted": False} for p in store.load()]
    out += [{**p, "deleted": True, "goals": [], "settings": {}} for p in store.load_deleted() if p.get("runs")]
    return out


def _results_wb_live() -> dict | None:
    wb = state.workbench
    if wb is None:
        return None
    return {"rounds": copy.deepcopy(list(getattr(wb, "rounds", None) or [])),
            "events": [dict(e) for e in list(getattr(wb, "events", None) or [])]}


def _results_page(plan: dict, run: str, mask: bool = True) -> dict:
    from . import plan_results as prm
    rd = results.RESULTS_DIR
    return prm.assemble(
        plan, list(plan.get("runs") or []), run,
        load_file=lambda rid: prm.load_result_file(rd, rid),
        read_journal=lambda r: prm.read_journal(rd, r.get("plan_name") or plan.get("name") or "",
                                                prm.ts(r.get("started")) or 0,
                                                prm.ts(r.get("finished")) or time.time()),
        load_snapshot=lambda rid: prm.load_snapshot(rd, rid),
        list_files=lambda r: prm.list_plan_files(rd, prm.ts(r.get("started")) or 0, prm.ts(r.get("finished")) or time.time()),
        wb_live=_results_wb_live(), mask=_results_mask() if mask else None)


def _results_plan(pid: str) -> dict:
    plan = next((p for p in _results_plans() if p["id"] == pid), None)
    if plan is None:
        raise HTTPException(404, "No such test plan on this site (a deleted plan shows only while it has runs)")
    return plan


def _plan_snapshot(plan: dict, run: dict, log_all: list | None = None):
    """PlanRunner dep (2.1.26): when a plan run ends, keep its full log, its command log rows and the tuner's reasons
    with the run (results/plan-runs/<run id>.json). Runs in a thread so the event loop doesn't wait for the disk."""
    from . import plan_results as prm
    return asyncio.to_thread(prm.save_snapshot, results.RESULTS_DIR, copy.deepcopy(plan), copy.deepcopy(run),
                             list(log_all or []), _results_wb_live())


@app.get("/api/v2/results/plans")
def v2_results_plans() -> dict:
    """The plan picker: every plan with runs (deleted plans too, marked), newest run first, with its tool and the
    date of its last run. Plans that never ran come last. Also: is a plan running now."""
    from . import plan_results as prm
    rows = []
    for p in _results_plans():
        runs = p.get("runs") or []
        last = max(runs, key=lambda r: prm.ts(r.get("started")) or 0, default=None)
        rows.append({"id": p["id"], "name": p.get("name"), "tool": p.get("tool"), "deleted": p.get("deleted", False),
                     "runs": len(runs), "last_run": last.get("started") if last else None,
                     "last_status": last.get("status") if last else None})
    rows.sort(key=lambda r: (r["last_run"] is not None, prm.ts(r["last_run"]) or 0), reverse=True)
    live = _runner().view() if state.site else None
    return {"plans": rows, "running": {k: live.get(k) for k in ("run_id", "plan_id", "plan_name", "status", "started")}
            if live and live.get("status") == "running" else None}


@app.get("/api/v2/results/plan")
def v2_results_plan(plan: str, run: str = "") -> dict:
    """One plan's results: the run picker, the best result per goal and every phase with its commands and output.
    run: a run id, or empty / "best" for the best run of each goal (a part per run when they differ)."""
    return _results_page(_results_plan(plan), run)


@app.get("/api/v2/results/plan/output")
def v2_results_output(plan: str, run: str, kind: str, file: str = "", client: str = "", i: int = 0, id: str = "",
                      t: float = 0) -> dict:
    """The whole output of one command of a plan run (the page shows the first and last 2,000 characters)."""
    from . import plan_results as prm
    p = _results_plan(plan)
    r = next((x for x in p.get("runs") or [] if x.get("run_id") == run), None)
    if r is None:
        raise HTTPException(404, "No such run of this plan")
    rd = results.RESULTS_DIR
    if kind == "file" and file not in (prm.referenced_files(r) | set(prm.list_plan_files(
            rd, prm.ts(r.get("started")) or 0, prm.ts(r.get("finished")) or time.time())) |
            set((prm.load_snapshot(rd, run) or {}).get("files") or [])):
        jrows, _ = prm.read_journal(rd, r.get("plan_name") or p.get("name") or "", prm.ts(r.get("started")) or 0,
                                    prm.ts(r.get("finished")) or time.time())
        if file not in {str(x.get("run_id")) for x in jrows if x.get("run_id")}:
            raise HTTPException(404, "That file is not part of this run")
    out = prm.full_output({"kind": kind, "file": file, "client": client, "i": i, "id": id, "t": t},
                          load_file=lambda rid: prm.load_result_file(rd, rid), snapshot=prm.load_snapshot(rd, run),
                          journal_rows=lambda tt: prm.read_journal(rd, r.get("plan_name") or p.get("name") or "",
                                                                   tt - 1, tt + 1, slack=0)[0])
    if out is None:
        raise HTTPException(404, "This output is no longer kept")
    return {"output": _results_mask()(out)}


@app.get("/api/v2/results/plan/download")
def v2_results_download(plan: str, run: str = "") -> Response:
    """Download all logs and results of the run shown (or of each run the best results came from) as one .zip:
    the page as text, the run records, their snapshots, every result file they used and their command log rows.
    Passwords and keys are hidden as on the page."""
    import io
    import zipfile
    from . import plan_results as prm
    p = _results_plan(plan)
    page = _results_page(p, run)
    mask = _results_mask()
    rd = results.RESULTS_DIR
    buf = io.BytesIO()
    by_id = {r.get("run_id"): r for r in p.get("runs") or []}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", mask(prm.as_text(page)))
        for part in page["parts"]:
            rid = part["run_id"]
            r = by_id.get(rid) or {}
            z.writestr(f"{rid}/plan-run.json", mask(json.dumps(r, indent=1, ensure_ascii=False)))
            snap = prm.load_snapshot(rd, rid)
            if snap:
                z.writestr(f"{rid}/recorded-with-the-run.json", mask(json.dumps(snap, indent=1, ensure_ascii=False)))
            else:
                rows, _ = prm.read_journal(rd, r.get("plan_name") or p.get("name") or "", prm.ts(r.get("started")) or 0,
                                           prm.ts(r.get("finished")) or time.time())
                if rows:
                    z.writestr(f"{rid}/command-log.jsonl",
                               mask("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows if not prm.noise(x))))
            files = {ph.get("file") for ph in part["phases"] if ph.get("file")}
            files |= {it.get("file") for ph in part["phases"] for it in ph.get("items") or [] if it.get("file")}
            for fid in sorted(f for f in files if f):
                for suf in (".json", ".txt"):
                    fp = rd / f"{fid}{suf}"
                    if fp.is_file() and fp.resolve().parent == rd.resolve():
                        z.writestr(f"{rid}/result-files/{fid}{suf}", mask(fp.read_text(errors="replace")))
    stem = re.sub(r"[^\w.-]+", "-", f"results-{p.get('name') or 'plan'}-{page['pick']}").strip("-")
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{stem}.zip"'})


@app.get("/")
def index() -> FileResponse:
    v2 = STATIC / "v2" / "index.html"
    return FileResponse(v2 if v2.is_file() else STATIC / "index.html")


@app.get("/classic")
def classic_index() -> FileResponse:
    """The 1.x interface, kept for everything v2 hasn't redesigned and for testers used to it."""
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=Path(STATIC)), name="static")
