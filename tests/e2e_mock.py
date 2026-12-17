"""End-to-end check of the v2 test plans against the mocks (no VAST, no VPN).

Start the mocks and the mock site first (README, "Trying it without the VPN"), then:
    .venv/bin/python tests/e2e_mock.py [--base http://127.0.0.1:8090] [--quick]
It opens both mock consoles, runs onboarding against the mock VMS, saves a fio plan and an elbencho plan,
runs each, and checks that every goal gets a figure. Exit code 0 = passed.
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8090")
ap.add_argument("--quick", action="store_true", help="fio plan only")
args = ap.parse_args()
c = httpx.Client(base_url=args.base, timeout=120)
fails: list[str] = []


def ok(cond: bool, what: str) -> None:
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        fails.append(what)


most_running = 0     # the most goals shown as running at one time (2.1.2: only the one being measured)


def wait_run(limit: float) -> dict:
    global most_running
    end = time.time() + limit
    run = {}
    most_running = 0
    while time.time() < end:
        run = c.get("/api/v2/plan-run").json()["run"] or {}
        most_running = max(most_running, sum(1 for g in run.get("results") or [] if g.get("status") == "running"))
        if run.get("status") != "running":
            return run
        time.sleep(1)
    return run


# consoles
have = {s["name"]: s for s in c.get("/api/sessions").json()}
for name in ("client-01", "client-02"):
    s = have.get(name) or c.post("/api/sessions", json={"client": name}).json()
    if s.get("status") != "connected":
        c.post(f"/api/sessions/{s['id']}/reconnect")
time.sleep(3)
ok(all(s["status"] == "connected" for s in c.get("/api/sessions").json()), "both mock consoles connected")
r = c.post("/api/provision/run-all")
ok(r.status_code == 200, f"onboarding against the mock VMS ({r.status_code})")

# the site checks report their progress (2.1.2)
sc = c.post("/api/v2/site-check", json={"checks": ["env", "path"]})
ok(sc.status_code == 200, f"site checks started ({sc.status_code})")
end = time.time() + 120
wbv: dict = {}
while time.time() < end:
    wbv = c.get("/api/workbench", params={"since": 999999999}).json()
    if wbv.get("phase") != "checking" and not (wbv.get("path") or {}).get("running"):
        break
    time.sleep(1)
prog = wbv.get("progress") or {}
for k in ("env", "path"):
    pr = prog.get(k) or {}
    ok(bool(pr.get("finished")) and pr.get("done") == pr.get("total") and set(pr.get("machines") or {}) >= {"client-01", "client-02"}
       and all(v in ("ok", "warn", "fail", "skipped") for v in (pr.get("machines") or {}).values()),
       f"{k} check progress: {pr.get('done')} of {pr.get('total')} steps, machines {pr.get('machines')}")

# validation
bad = c.post("/api/v2/plans", json={"plan": {"name": "", "tool": "fio", "goals": [{"protocol": "s3", "area": "read_tp"}]}})
ok(bad.status_code == 400 and "fio does not test S3" in bad.text, "a bad plan is refused with reasons")

plans = []
fio_plan = {"name": "E2E fio", "tool": "fio", "steps": {"env_check": False, "vperfcheck": False},
            "goals": [{"protocol": "nfs3", "area": "write_tp", "target": 8, "minutes": 1},
                      {"protocol": "nfs3", "area": "read_iops", "target": 200000, "minutes": 1}],
            "settings": {"clients": ["client-01", "client-02"]}}
plans.append(("fio", fio_plan, 400))
if not args.quick:
    elb_plan = {"name": "E2E elbencho", "tool": "elbencho", "steps": {"env_check": True, "vperfcheck": False},
                "goals": [{"protocol": "nfs3", "area": "write_tp", "target": 8, "minutes": 2},
                          {"protocol": "nfs3", "area": "read_tp", "target": 10, "minutes": 2}],
                "settings": {"clients": ["client-01"], "round_seconds": 15,
                             "cooldown": {"round": 0, "rw": 0, "proto": 0}}}
    plans.append(("elbencho", elb_plan, 900))

for tool, plan, limit in plans:
    saved = c.post("/api/v2/plans", json={"plan": plan})
    ok(saved.status_code == 200, f"{tool} plan saved")
    pid = saved.json()["plan"]["id"]
    adv = c.post("/api/v2/advice", json={"plan": plan}).json()
    ok(bool(adv.get("advice")) and all(a.get("reason") and a.get("sources") for a in adv["advice"]),
       f"{tool}: {len(adv.get('advice') or [])} advice items, each with a reason and a source")
    st = c.post(f"/api/v2/plans/{pid}/run", json={})
    ok(st.status_code == 200, f"{tool} plan started ({st.status_code} {st.text[:120]})")
    run = wait_run(limit)
    ok(run.get("status") == "done", f"{tool} plan finished: {run.get('status')} {run.get('error', '')}")
    if tool == "elbencho":
        ok(most_running <= 1, f"{tool}: at most one goal shown as running at a time (saw {most_running})")
    for g in run.get("results") or []:
        ok(g.get("value") is not None, f"{tool} goal '{g['name']}': {g.get('value')} {g['unit']} "
                                       f"(target {g['target']}, reached {g.get('reached')})")
    stored = c.get("/api/v2/plans").json()["plans"]
    ok(any(p["id"] == pid and p.get("runs") for p in stored), f"{tool} run kept in the plan's history")
    c.delete(f"/api/v2/plans/{pid}")

print(f"\n{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
