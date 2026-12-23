"""End-to-end check of the v2 test plans against the mocks (no VAST, no VPN).

Start the mocks and the mock site first (README, "Trying it without the VPN"), then:
    .venv/bin/python tests/e2e_mock.py [--base http://127.0.0.1:8090] [--quick]
It opens both mock consoles, runs onboarding against the mock VMS, saves a fio plan and an elbencho plan,
runs each, and checks that every goal gets a figure. Exit code 0 = passed.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
import time

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8090")
ap.add_argument("--quick", action="store_true", help="fio plan only")
ap.add_argument("--manual", action="store_true", help="the manual elbencho plan only (2.1.13)")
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
# 2.1.3: a console survives the page going away: it reconnects with its text and no second session
import json as _json  # noqa: E402

from websockets.sync.client import connect as _ws  # noqa: E402

sess = {s["name"]: s for s in c.get("/api/sessions").json()}
sid = sess["client-01"]["id"]
ws_url = args.base.replace("http", "ws", 1) + f"/ws/terminal/{sid}?cols=100&rows=30"
mark = f"persist-{int(time.time())}"
with _ws(ws_url) as w:
    _json.loads(w.recv())                                   # replay
    w.send(_json.dumps({"type": "input", "data": f"echo {mark}\r"}))
    seen, end = "", time.time() + 15
    while mark not in seen and time.time() < end:
        try:
            m = _json.loads(w.recv(timeout=2))
            seen += m.get("data", "") if m.get("type") == "output" else ""
        except TimeoutError:
            pass
ok(mark in seen, "console answered before the page went away")
time.sleep(1)
with _ws(ws_url) as w:
    first = _json.loads(w.recv())
ok(first.get("type") == "replay" and mark in first.get("data", ""), "console reattached with its earlier text (replay)")
after = c.get("/api/sessions").json()
ok(len(after) == len(sess) and next(x for x in after if x["id"] == sid)["status"] == "connected",
   f"no second session and still connected after reattaching ({len(sess)} -> {len(after)})")

# 2.1.3: a vperfcheck pre-check keeps going when the page that started it goes away
ids = [sess["client-01"]["id"], sess["client-02"]["id"]]
with c.stream("POST", "/api/vperfcheck/precheck", json={"coordinator": ids[0], "hosts": ids[1:]}) as resp:
    first_line = _json.loads(next(resp.iter_lines()))       # the page reads one line, then reloads
ok(first_line.get("t") == "job" and first_line.get("id"), "pre-check runs as a server job")
job_id = first_line.get("id")
end, jv = time.time() + 90, {}
while time.time() < end:
    jv = next((j for j in c.get("/api/jobs", params={"kind": "vperfcheck"}).json()["jobs"] if j["id"] == job_id), {})
    if jv and not jv["running"]:
        break
    time.sleep(1)
lines = [_json.loads(x) for x in c.get(f"/api/jobs/{job_id}/follow").text.splitlines() if x.strip()]
ok(bool(jv) and not jv["running"] and lines[-1].get("t") == "done" and sum(1 for x in lines if x.get("t") == "step") >= 2,
   f"pre-check finished on the server after the page left ({len(lines)} lines, ok={jv.get('ok')})")
ok(c.get("/api/activity").json()["items"] == [], "nothing shown as running once the check ended")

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
if not args.manual:
    plans.append(("fio", fio_plan, 400))
# 2.1.25: vperfcheck as the plan's tool: one run of VAST's profile per goal, NFS and S3
vpc_plan = {"name": "E2E vperfcheck", "tool": "vperfcheck", "steps": {"env_check": False, "vperfcheck": True},
            "goals": [{"protocol": "nfs3", "area": "write_tp", "target": 8, "minutes": 1},
                      {"protocol": "nfs3", "area": "read_iops", "target": 200000, "minutes": 1},
                      {"protocol": "s3", "area": "read_tp", "target": 10, "minutes": 1}],
            "settings": {"clients": ["client-01", "client-02"], "cooldown": {"round": 0, "rw": 0, "proto": 0}}}
if not args.manual:
    plans.append(("vperfcheck", vpc_plan, 400))
bad = c.post("/api/v2/plans", json={"plan": {**vpc_plan, "goals": [{"protocol": "s3", "area": "write_iops", "target": 1, "minutes": 1}]}})
ok(bad.status_code == 400 and "vperfcheck has no profile" in bad.text, "vperfcheck: a goal it has no profile for is refused")
if not args.quick:
    elb_plan = {"name": "E2E elbencho", "tool": "elbencho", "steps": {"env_check": True, "vperfcheck": False},
                "goals": [{"protocol": "nfs3", "area": "write_tp", "target": 8, "minutes": 2},
                          {"protocol": "nfs3", "area": "read_tp", "target": 10, "minutes": 2}],
                "settings": {"clients": ["client-01"], "round_seconds": 15,
                             "cooldown": {"round": 0, "rw": 0, "proto": 0}}}
    if not args.manual:
        plans.append(("elbencho", elb_plan, 900))
    # 2.1.13: manual elbencho settings and the NFSv3 spread_reads,spread_writes comparison
    man_plan = {"name": "E2E elbencho manual", "tool": "elbencho", "steps": {"env_check": False, "vperfcheck": False},
                "goals": [{"protocol": "nfs3", "area": "write_tp", "target": 8, "minutes": 1},
                          {"protocol": "nfs3", "area": "read_tp", "target": 10, "minutes": 1}],
                "settings": {"clients": ["client-01"], "round_seconds": 15,
                             "cooldown": {"round": 0, "rw": 0, "proto": 0}, "nfs3": {"spread_ab": True},
                             "elbencho": {"mode": "manual", "threads": 16, "iodepth": 2, "size_g": 1, "files": 8,
                                          "block": "1m", "direct": True, "rand": False, "prefix": "file",
                                          "blockvarpct": 100}}}
    plans.append(("elbencho manual", man_plan, 900))

for tool, plan, limit in plans:
    saved = c.post("/api/v2/plans", json={"plan": plan})
    ok(saved.status_code == 200, f"{tool} plan saved")
    pid = saved.json()["plan"]["id"]
    adv = c.post("/api/v2/advice", json={"plan": plan}).json()
    ok(bool(adv.get("advice")) and all(a.get("reason") and a.get("sources") for a in adv["advice"]),
       f"{tool}: {len(adv.get('advice') or [])} advice items, each with a reason and a source")
    st = c.post(f"/api/v2/plans/{pid}/run", json={})
    ok(st.status_code == 200, f"{tool} plan started ({st.status_code} {st.text[:120]})")
    if tool == "fio":
        # 2.1.3: the run lives on the server: a page that reloads finds it, sees it on every screen and can't start
        # a second one
        time.sleep(4)
        act = c.get("/api/activity").json()["items"]
        ok(any(a["kind"] == "plan" and a["label"] == plan["name"] and a["href"] == "#/site/run" for a in act),
           f"running plan shown in the activity list: {act}")
        again = c.post(f"/api/v2/plans/{pid}/run", json={})
        ok(again.status_code == 409, f"a second run is refused while one runs ({again.status_code})")
        fresh = c.get("/api/v2/plan-run").json()["run"] or {}
        wbf = c.get("/api/workbench", params={"since": 0, "ssince": 0}).json()
        ok(fresh.get("status") == "running" and fresh.get("plan_id") == pid and wbf.get("events"),
           f"after a reload the run is still running with its log so far ({len(wbf.get('events') or [])} lines)")
    run = wait_run(limit)
    ok(run.get("status") == "done", f"{tool} plan finished: {run.get('status')} {run.get('error', '')}")
    if tool == "elbencho":
        ok(most_running <= 1, f"{tool}: at most one goal shown as running at a time (saw {most_running})")
    for g in run.get("results") or []:
        ok(g.get("value") is not None, f"{tool} goal '{g['name']}': {g.get('value')} {g['unit']} "
                                       f"(target {g['target']}, reached {g.get('reached')})")
    if tool == "elbencho":      # 2.1.14: auto mode writes carry --blockvarpct 100 too
        wcmd = next((g.get("command") or "" for g in run.get("results") or [] if g["area"].startswith("write")), "")
        ok("--blockvarpct 100" in wcmd, f"{tool}: the write command has --blockvarpct 100: {wcmd[-160:]}")
    if tool.startswith("elbencho"):      # 2.1.15: latency on every read and write, kept per goal
        cmds = [g.get("command") or "" for g in run.get("results") or []]
        ok(cmds and all("--lat --latpercent --latpercent9s 1" in x for x in cmds),
           f"{tool}: every goal's command has --lat --latpercent --latpercent9s 1")
        lats = [(g["name"], (g.get("lat") or {}).get("avg"), (g.get("lat") or {}).get("p99")) for g in run.get("results") or []]
        ok(lats and all(a and p for _, a, p in lats), f"{tool}: every goal has an average and a p99 latency: {lats}")
    if tool == "elbencho manual":
        cmds = [g.get("command") or "" for g in run.get("results") or []]
        ok(all("-t 16 " in x and "--iodepth 2" in x and "file{1..8}" in x for x in cmds) and cmds
           and any("--blockvarpct 100" in x for x in cmds), f"{tool}: the commands use the plan's settings: {cmds}")
        sab = run.get("spread_ab") or {}
        ok(sab.get("winner") in ("with", "without") and all("spread_ab" in g for g in run.get("results") or []),
           f"{tool}: with and without spread_reads,spread_writes measured, winner {sab.get('winner')}: "
           + "; ".join(f"{a} with {x.get('with')} without {x.get('without')}" for a, x in (sab.get("areas") or {}).items()))
    if tool.startswith("elbencho"):      # 2.1.16: each round says if it is a baseline and how the mount was set
        rds = [r for r in c.get("/api/workbench", params={"since": 0}).json().get("rounds") or [] if r.get("proto") == "nfs3"]
        goals_ = {(g["protocol"], g["area"]) for g in run.get("results") or []}
        base = {(r["proto"], r["area"]) for r in rds if r.get("kind") == "baseline"}
        ok(goals_ <= base, f"{tool}: every goal has a baseline round ({sorted(base)})")
        ok(rds and all(isinstance(r.get("spread"), dict) for r in rds), f"{tool}: every NFSv3 round records spread_reads/spread_writes")
        # 2.1.17: each data port's traffic per round; the wait for the cluster to settle before reads
        ok(rds and all(len(r.get("ports") or {}) >= 1 and all(len(x) == 2 for x in (r.get("ports") or {}).values()) for r in rds),
           f"{tool}: every NFSv3 round measured both data ports of each machine ({(rds[-1].get('ports') if rds else None)})")
        evs = [e["msg"] for e in c.get("/api/workbench", params={"since": 0}).json().get("events") or []]
        idle = any((x.get("ens1f1") or 0) < 0.1 * max(x.values() or [1]) for r in rds for x in (r.get("ports") or {}).values())
        ok(not idle or any("carried almost nothing" in m for m in evs),
           f"{tool}: an idle second data port is a warning (idle: {idle})")
        ok(any("Waiting for the cluster to settle before reads" in m for m in evs)
           and any(m.startswith("Cluster settled") or m.startswith("Waited the longest") for m in evs),
           f"{tool}: the run waited for the cluster to settle before reads: "
           + next((m for m in evs if m.startswith("Cluster settled") or m.startswith("Waited the longest")), "-"))
        if tool == "elbencho manual":
            verdict = next((m for m in evs if "spread_reads,spread_writes is faster" in m or "no clear difference" in m), "")
            ok(verdict and "no clear gain" not in " ".join(evs), f"{tool}: the spread verdict names the faster setting: {verdict}")
            ab = [r for r in rds if r.get("kind") == "spread_ab"]
            other = [r for r in rds if r.get("kind") != "spread_ab" and r.get("area") != "dataset"]
            ok(ab and other and {bool(r["spread"]["reads"]) for r in ab} != {bool(r["spread"]["reads"]) for r in other},
               f"{tool}: the comparison rounds ran with the other spread setting ({len(ab)} rounds)")
    stored = c.get("/api/v2/plans").json()["plans"]
    ok(any(p["id"] == pid and p.get("runs") for p in stored), f"{tool} run kept in the plan's history")
    # 2.1.19: the runbook of this run: mounts, read-ahead and the kept commands, recorded with the run
    nfs_goals = [g for g in run.get("results") or [] if g["protocol"] in ("nfs3", "nfs4")]
    if tool == "vperfcheck":
        res = run.get("results") or []
        ok([g.get("profile") for g in res] == ["file-write-bw", "file-read-iops", "s3-read-bw"]
           and all("./vperfcheck.sh" in (g.get("command") or "") for g in res) and all(g.get("steady_rounds") == 1 for g in res),
           f"vperfcheck: each goal is one run of its profile: {[(g.get('profile'), g.get('value')) for g in res]}")
        ok(not any(s_["key"] == "vperfcheck" for s_ in run.get("steps") or []),
           "vperfcheck: no separate health check step when vperfcheck is the tool")
        ok(not c.get("/api/workbench", params={"since": 999999999}).json().get("ledger"),
           "vperfcheck: the clients are restored after the run (nothing left in the ledger)")
    ok(nfs_goals and all(g.get("mounts") and all((m.get("command") or "").strip() and m.get("read_ahead_kb")
                                                 for m in g["mounts"].values()) for g in nfs_goals),
       f"{tool}: every NFS goal records each machine's mount command and read-ahead")
    rbr = c.get("/api/v2/runbook", params={"run_id": run["run_id"]})
    rb = rbr.json() if rbr.status_code == 200 else {}
    txt = rb.get("text") or ""
    ok(rbr.status_code == 200 and "recorded with this run" in txt and "mount -t nfs" in txt
       and "read_ahead_kb" in txt and not rb.get("not_recorded") and not rb.get("older"),
       f"{tool}: the runbook has the recorded mount, read-ahead and commands ({rbr.status_code}, "
       f"not recorded: {rb.get('not_recorded')}, older: {rb.get('older')})")
    if tool == "vperfcheck":
        secs = txt.split("\n## ")[1:]
        ok(all("./vperfcheck.sh" in x and "--prep auto" in x for x in secs if not x.startswith("Clean up"))
           and "vperfcheck-s3.env" not in txt and "AWS_ENDPOINT_URL_S3" in txt and "elbencho --service" not in txt,
           f"vperfcheck: every runbook section runs vperfcheck on its own, laying its files out first ({len(secs)} sections)")
        rep_ = c.post("/api/reports/performance", json={"plan_runs": [run["run_id"]], "formats": ["pptx", "docx"],
                                                        "cluster_metrics": False})
        ok(rep_.status_code == 200 and len((rep_.json() or {}).get("files") or []) == 2,
           f"vperfcheck: the PowerPoint and Word reports are made from its run ({rep_.status_code})")
        # Stop during a goal: the run ends as stopped and the clients are restored
        st2 = c.post(f"/api/v2/plans/{pid}/run", json={})
        time.sleep(9)
        c.post("/api/v2/plan-run/stop")
        run2 = wait_run(200)
        ok(run2.get("status") == "stopped" and not c.get("/api/workbench", params={"since": 999999999}).json().get("ledger"),
           f"vperfcheck: Stop ends the run as stopped and restores the clients ({st2.status_code}, {run2.get('status')})")
    if tool.startswith("elbencho"):
        kept = [g.get("command") for g in run.get("results") or [] if g.get("command")]
        ok(kept and all(k in txt for k in kept) and "elbencho --service --port" in txt and "workbench.hosts" in txt
           and ("Write the files the reads use" in txt) == any(g["area"].startswith("read") for g in run.get("results") or []),
           f"{tool}: the runbook has the kept elbencho commands, the services, the hostsfile and the dataset write")
    if tool == "elbencho":      # 2.1.21: the runbook in the PowerPoint and Word reports
        rep = c.post("/api/reports/performance", json={"plan_runs": [run["run_id"]], "formats": ["pptx", "docx"],
                                                       "cluster_metrics": False})
        rj = rep.json() if rep.status_code == 200 else {}
        ok(rep.status_code == 200 and rj.get("runbook") and rj.get("runbook_slides", 0) >= 2 and len(rj.get("files") or []) == 2,
           f"{tool}: the report has the runbook ({rep.status_code}, {rj.get('runbook_slides')} runbook slides, {rj.get('files')})")
        try:
            import docx as _docx
            from pptx import Presentation as _P
            rdir = Path(__file__).resolve().parent.parent / "dev" / "mock-site" / "results"
            dx = _docx.Document(str(rdir / next(f for f in rj["files"] if f.endswith(".docx"))))
            dtext = "\n".join([p.text for p in dx.paragraphs] + [cl.text for t in dx.tables for row in t.rows for cl in row.cells])
            px = _P(str(rdir / next(f for f in rj["files"] if f.endswith(".pptx"))))
            ptext = "\n".join(sh.text_frame.text for sl in px.slides for sh in sl.shapes if sh.has_text_frame)
            kept = [g.get("command") for g in run.get("results") or [] if g.get("command")]
            ok(all(k in dtext for k in kept) and "| Parameter" not in dtext and "What it does" in dtext
               and all(k in ptext for k in kept) and "Runbook" in ptext,
               f"{tool}: the Word and PowerPoint reports carry the runbook's commands and tables")
        except Exception as e:  # noqa: BLE001
            ok(False, f"{tool}: could not open the reports: {e}")
        # 2.1.21: the tick box leaves the runbook out of the slides; one slide says it is in the Word report
        rep2 = c.post("/api/reports/performance", json={"plan_runs": [run["run_id"]], "formats": ["pptx", "docx"],
                                                        "cluster_metrics": False, "runbook_slides": False})
        r2 = rep2.json() if rep2.status_code == 200 else {}
        try:
            import docx as _docx
            from pptx import Presentation as _P
            rdir = Path(__file__).resolve().parent.parent / "dev" / "mock-site" / "results"
            px2 = _P(str(rdir / next(f for f in r2["files"] if f.endswith(".pptx"))))
            p2 = "\n".join(sh.text_frame.text for sl in px2.slides for sh in sl.shapes if sh.has_text_frame)
            dx2 = _docx.Document(str(rdir / next(f for f in r2["files"] if f.endswith(".docx"))))
            d2 = "\n".join(cl.text for t in dx2.tables for row in t.rows for cl in row.cells)
            kept = [g.get("command") for g in run.get("results") or [] if g.get("command")]
            ok(rep2.status_code == 200 and not r2.get("runbook_in_slides") and r2.get("runbook_slides") == 0
               and r2.get("slides", 99) < rj.get("slides", 0) and "is not in these slides" in p2 and "Word report" in p2
               and all(k in d2 for k in kept),
               f"{tool}: unticked, the slides leave the runbook out ({r2.get('slides')} slides, was {rj.get('slides')}) "
               "and the Word report still has it")
        except Exception as e:  # noqa: BLE001
            ok(False, f"{tool}: could not open the reports without runbook slides: {e}")
    if tool == "elbencho manual":
        sp = next(p for p in stored if p["id"] == pid)["settings"]["nfs3"].get("spread_rw")
        ok(sp is (sab.get("winner") == "with"), f"{tool}: the plan keeps the faster setting for its next run ({sp})")
    c.delete(f"/api/v2/plans/{pid}")

print(f"\n{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
