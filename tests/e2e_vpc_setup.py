"""2.1.26: a vperfcheck plan on a lab where nothing is set up (Alex's design, 23 Dec): Run plan makes
/mnt/<tenant>_vperf, checks it, mounts the view there, installs vperfcheck (this computer downloads it when the machine
has no internet), sets up SSH sign-in, runs the goals, then deletes the test files and unmounts. Needs the mock lab
started with nothing set up and no internet on the machines:
    VTB_MOCK_VPC_EMPTY=1 VTB_MOCK_NO_INTERNET=1 python dev/mock_ssh.py 2222   (and 2223)
and the site's vperfcheck.url pointing at http://127.0.0.1:8765/vperfcheck.tar.gz (VTB_SERVE_VPC=1 serves it)."""
from __future__ import annotations

import io
import json
import os
import sys
import tarfile
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090"
FAILS = 0


def check(name, ok, detail=""):
    global FAILS
    FAILS += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" | {detail}"))


def call(p, body=None, method=None, raw=False):
    req = urllib.request.Request(BASE + p, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"},
                                 method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            data = r.read()
            return r.status, (data.decode() if raw else json.loads(data or b"null"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def serve_tarball():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, body in (("vperfcheck/.version", b"2.4.0-mock\n"), ("vperfcheck/vperfcheck.sh", b"#!/bin/sh\n")):
            ti = tarfile.TarInfo(name)
            ti.size = len(body)
            tf.addfile(ti, io.BytesIO(body))
    blob = buf.getvalue()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Length", str(len(blob)))
            self.end_headers()
            self.wfile.write(blob)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 8765), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def wait_run(timeout=900):
    end = time.time() + timeout
    while time.time() < end:
        _, r = call("/api/v2/plan-run")
        run = (r or {}).get("run") or {}
        if run and run.get("status") != "running":
            return run
        time.sleep(2)
    return {}


def main():
    if os.environ.get("VTB_SERVE_VPC") == "1":
        serve_tarball()
    for s in call("/api/sessions")[1]:
        call(f"/api/sessions/{s['id']}", method="DELETE")
    for n in ("client-01", "client-02"):
        _, s = call("/api/sessions", {"client": n})
        call(f"/api/sessions/{s['id']}/reconnect", {})
    for _ in range(40):
        if all(s["status"] == "connected" for s in call("/api/sessions")[1]):
            break
        time.sleep(0.5)
    _, data = call("/api/v2/plans")
    mp = data.get("vpc_mount_point") or ""
    check("vperfcheck's own mount point is /mnt/<tenant name>_vperf", mp.startswith("/mnt/") and mp.endswith("_vperf"), mp)
    for p in data["plans"]:
        if p["name"] == "E2E vperfcheck set-up":
            call(f"/api/v2/plans/{p['id']}", method="DELETE")
    _, saved = call("/api/v2/plans", {"plan": {
        "name": "E2E vperfcheck set-up", "tool": "vperfcheck", "steps": {"env_check": False, "vperfcheck": False},
        "goals": [{"protocol": "nfs3", "area": "write_tp", "target": 5, "minutes": 1},
                  {"protocol": "nfs3", "area": "read_tp", "target": 5, "minutes": 1}],
        "settings": {"clients": ["client-01", "client-02"], "vperfcheck": {"threads": "8"}}}})
    pid = saved["plan"]["id"]
    check("the plan keeps its vperfcheck options", saved["plan"]["settings"]["vperfcheck"]["threads"] == "8", saved["plan"]["settings"])

    _, r = call(f"/api/v2/plans/{pid}/vperfcheck-ready")
    states = [(x["step"], x["state"]) for x in r["items"]]
    check("Check the machines: nothing set up yet, but nothing stops Run plan", r["ready"] is True, r["items"])
    check("it lists the folder on both machines, install and SSH sign-in as to do",
          states.count(("folder", "todo")) == 2 and ("install", "todo") in states and ("trust", "todo") in states, states)
    check("the dry run lists the commands, starting with the check of the folder",
          len(r["commands"]) >= 8 and mp in r["commands"][0], r.get("commands"))

    call(f"/api/v2/plans/{pid}/run", {})
    time.sleep(2)
    run = wait_run()
    st = {x["key"]: (x["status"], x.get("detail", "")) for x in run.get("steps") or []}
    check("the run sets itself up and runs", run.get("status") == "done"
          and all(g.get("status") == "done" for g in run.get("results") or []), (run.get("status"), run.get("error"), st))
    check("folder, check, mount, install, SSH sign-in and clean-up are steps, all ok",
          all(st.get(k, ("",))[0] == "ok" for k in ("vpc_folder", "vpc_check", "vpc_mount", "vpc_install", "vpc_trust",
                                                    "vpc_cleanup")), st)
    check("with no internet on the machine, this computer downloaded vperfcheck",
          "this computer downloaded it" in st.get("vpc_install", ("", ""))[1], st.get("vpc_install"))
    check("SSH sign-in was set up because it was missing", "set up" in st.get("vpc_trust", ("", ""))[1], st.get("vpc_trust"))
    _, cmds = call("/api/v2/commands?limit=2000&q=" + urllib.parse.quote(mp))
    lines = [c["command"] for c in cmds["entries"]]
    check("the view was mounted at the new mount point and unmounted at the end",
          any("mount" in c and mp in c and "umount" not in c for c in lines) and any("umount" in c and mp in c for c in lines),
          lines[-6:])
    check("vperfcheck ran from its folder under the new mount point",
          any(f"cd {mp}/vperfcheck" in c for c in lines), [c for c in lines if "vperfcheck.sh" in c][:2])
    _, wb = call("/api/workbench?since=0&ssince=0")
    check("the plan left nothing to put back", not wb.get("ledger"), wb.get("ledger"))
    code, page = call(f"/api/v2/results/plan?plan={pid}&run={run['run_id']}")
    names = [ph.get("name") for part in page.get("parts") or [] for ph in part.get("phases") or []]
    check("Results shows the set-up steps as phases, with Live run's names and their commands",
          code == 200 and "Check it" in names and "Mount the test area's view" in names
          and names.count("Install vperfcheck") == 1 and "SSH sign-in between the machines" in names
          and any(n.startswith("Clean up") for n in names) and "Mount" not in names, names)
    req = urllib.request.urlopen(BASE + f"/api/v2/results/plan/download?plan={pid}&run={run['run_id']}", timeout=120)
    check("one .zip download", req.status == 200 and req.read(2) == b"PK")

    call(f"/api/v2/plans/{pid}/run", {})
    time.sleep(2)
    run = wait_run()
    st = {x["key"]: (x["status"], x.get("detail", "")) for x in run.get("steps") or []}
    # on the mock both machines share one address, so the restore above reached client-01 twice and client-02 kept its
    # mount: the second run finds it mounted with this test area and mounts it again (the real "already mounted" case)
    check("a second run passes the set-up steps that are already done",
          run.get("status") == "done" and "already installed" in st.get("vpc_install", ("", ""))[1]
          and "already set up" in st.get("vpc_trust", ("", ""))[1], st)
    call(f"/api/v2/plans/{pid}", method="DELETE")
    print(f"{FAILS} failure(s)")
    sys.exit(1 if FAILS else 0)


main()
