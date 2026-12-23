"""2.1.26: Results by test plan - a plan run as the phases it went through (app/plan_results.py), from its own record,
its snapshot, the result files and the command log; what an older run can't show; best write and read from different
runs; the snapshot saved when a run ends; the Logs clean-up keeping the files a plan run uses; the routes and the zip."""
from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path

import pytest

from app import plan_results as prm
from app import results as resm

T0 = 1_797_000_000.0          # 2026-12-23 (example time)
CL = ["demo-client-01", "demo-client-02"]
MNT = "/mnt/demo-bench-nfs3"
SECRET = "demo-s3-secret-9f8e7d"


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + "+0000"


def stamp(t: float) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(t))


class Site:
    """A results folder with result files and a command log, as the app writes them."""

    def __init__(self, d: Path):
        self.d = d
        self.rows: list[dict] = []
        self.n = 0

    def file(self, t: float, group: str, label: str, clients: list[dict], status: str = "done", **extra) -> str:
        rid = f"{stamp(t)}-{group}"
        doc = {"run_id": rid, "group": group, "label": label, "status": status, "started_at": iso(t),
               "finished_at": iso(t + 20), "clients": clients, **extra}
        (self.d / f"{rid}.json").write_text(json.dumps(doc))
        (self.d / f"{rid}.txt").write_text(f"Run: {rid}\n")
        return rid

    def row(self, t: float, client: str, command: str, output: str = "", exit_: int | None = 0, source: str = "",
            **extra) -> dict:
        self.n += 1
        r = {"id": f"{int(t * 1000)}-{self.n}", "t": t, "client": client, "host": "192.0.2.11", "user": "demo",
             "source": source, "command": command, "stage": extra.pop("stage", {}), "exit": exit_, "secs": 0.2,
             "output": output, **extra}
        self.rows.append(r)
        return r

    def write_journal(self) -> None:
        with (self.d / ".command-log.jsonl").open("w") as f:
            for r in sorted(self.rows, key=lambda x: x["t"]):
                f.write(json.dumps(r) + "\n")

    def page(self, plan: dict, pick: str = "", **kw) -> dict:
        self.write_journal()
        d = self.d
        return prm.assemble(plan, plan["runs"], pick, load_file=lambda rid: prm.load_result_file(d, rid),
                            read_journal=lambda r: prm.read_journal(d, r["plan_name"], prm.ts(r["started"]),
                                                                    prm.ts(r["finished"])),
                            load_snapshot=lambda rid: prm.load_snapshot(d, rid),
                            list_files=lambda r: prm.list_plan_files(d, prm.ts(r["started"]), prm.ts(r["finished"])),
                            **kw)


def elb_client(name: str, cmd: str, mib: float, exit_: int = 0) -> dict:
    out = (f"OPERATION   RESULT TYPE        FIRST DONE  LAST DONE\nWRITE       Throughput MiB/s :     {mib}     {mib}\n")
    return {"client": name, "host": "192.0.2.11", "status": "ok",
            "commands": [{"command": cmd, "exit_code": exit_, "duration_s": 20, "output": out, "started_at": None}]}


def goal(gid: str, area: str, **kw) -> dict:
    g = {"goal_id": gid, "name": f"NFSv3 {area.replace('_tp', ' throughput').replace('_', ' ')}", "protocol": "nfs3",
         "area": area, "target": 30.0, "unit": "GB/s", "minutes": 10, "status": "done", "value": None, "best": None,
         "reached": None}
    g.update(kw)
    return g


def plan_of(name: str, tool: str, runs: list[dict]) -> dict:
    return {"id": "demo-plan", "name": name, "tool": tool, "goals": [{"protocol": "nfs3", "area": "write_tp"},
                                                                       {"protocol": "nfs3", "area": "read_tp"}],
            "settings": {"clients": CL}, "runs": runs}


def run_of(rid: str, name: str, tool: str, t0: float, t1: float, results: list[dict], **kw) -> dict:
    r = {"run_id": rid, "plan_id": "demo-plan", "plan_name": name, "tool": tool, "status": "done", "started": iso(t0),
         "finished": iso(t1), "steps": [{"key": "goals", "name": f"Goals with {tool}", "status": "ok", "detail": ""}],
         "clients": CL, "results": results, "error": "", "log": [], "notes": []}
    r.update(kw)
    return r


# ---------------------------------------------------------------- an elbencho run with rounds

def elbencho_site(tmp_path: Path, name: str = "Demo NFS", t0: float = T0) -> tuple[Site, dict]:
    s = Site(tmp_path)
    src = f"Test plan: {name}"
    s.row(t0 + 1, CL[0], 'echo "@@WB|nproc|$(nproc)"; ls /sys/class/net/', "@@WB|nproc|64", source=f"{src} · environment check")
    s.row(t0 + 5, CL[0], "elbencho --service --port 1611 </dev/null >/dev/null 2>&1", source=f"{src} · test run")
    s.row(t0 + 6, CL[0], f"mkdir -p {MNT}", source=f"{src} · test run", stage={"protocol": "NFSv3"})
    s.row(t0 + 7, CL[0], f"mount -t nfs -o vers=3,proto=rdma,port=20049,nconnect=32 10.20.0.11:/demo-view {MNT}",
          source=f"{src} · test run", stage={"protocol": "NFSv3"})
    s.row(t0 + 8, CL[0], f"DEV=$(mountpoint -d {MNT}) && echo 16384 > /sys/class/bdi/$DEV/read_ahead_kb",
          source=f"{src} · test run", stage={"protocol": "NFSv3"})
    for i in range(30):          # rows that only watch a round: left out
        s.row(t0 + 20 + i, CL[0], 'tail -n +3 "$HOME/.vast-test-bench/workbench-live.csv"', source=f"{src} · test run")
    s.row(t0 + 21, CL[0], "d=ens1f0; echo \"@@PT|ens1f0|net|1|2\"", source=f"{src} · test run")
    rids = []
    cfgs = [{"threads": 32, "block": "1m", "iodepth": 1}, {"threads": 64, "block": "1m", "iodepth": 1},
            {"threads": 64, "block": "1m", "iodepth": 1}]
    for n, (cfg, mib) in enumerate(zip(cfgs, (30000, 37985, 38041)), start=2):
        t = t0 + 30 + n * 30
        cmd = f"elbencho --hostsfile hosts -w -t {cfg['threads']} -b 1m {MNT}/benchmark-test-files/nfs3/f{{1..16}}"
        rid = s.file(t, "workbench", f"Workbench NFSv3 write throughput · t={cfg['threads']}",
                     [elb_client(CL[0], cmd, mib)], summary=[{"operation": "WRITE", "totals_last_done": {"Throughput MiB/s": mib}}],
                     workbench={"proto": "nfs3", "area": "write_tp", "round": n, "cfg": cfg, "kind": "baseline" if n == 2 else ""})
        rids.append(rid)
    s.row(t0 + 300, CL[0], f"if ! mountpoint -q {MNT}; then exit 0; fi; umount {MNT}", source=f"{src} · test run",
          stage={"protocol": "NFSv3"})
    s.row(t0 + 301, CL[0], "elbencho --quit --hosts 127.0.0.1:1611 >/dev/null 2>&1", source=f"{src} · test run")
    # another plan whose name starts the same: never mixed in
    s.row(t0 + 9, CL[0], "mount -t nfs -o vers=3 10.20.0.12:/other /mnt/other", source=f"{src} manual · test run")
    w = goal("g-w", "write_tp", value=39.88, best=39.9, reached=True, steady_rounds=2, spread_pct=0.2, kept_round=3,
             run_id=rids[1], settings=cfgs[1], command="elbencho ... -t 64")
    r = goal("g-r", "read_tp", status="skipped")
    run = run_of("r-elb", name, "elbencho", t0, t0 + 400, [w, r],
                 steps=[{"key": "env_check", "name": "Environment check", "status": "ok", "detail": "33 checks, 0 warning(s)"},
                        {"key": "goals", "name": "Goals with elbencho", "status": "ok", "detail": ""}])
    return s, plan_of(name, "elbencho", [run])


def test_elbencho_run_every_phase_in_order_with_commands(tmp_path):
    s, plan = elbencho_site(tmp_path)
    page = s.page(plan)
    assert page["pick"] == "best" and not page["split"] and page["plan"]["tool"] == "elbencho"
    part = page["parts"][0]
    keys = [p["key"] for p in part["phases"]]
    assert keys[:4] == ["env_check", "services", "mount", "readahead"], keys
    assert keys.index("goal") < keys.index("cleanup")
    env = part["phases"][0]
    assert env["status"] == "ok" and env["source_label"] == "command log" and "@@WB" in env["commands"][0]["command"]
    mount = next(p for p in part["phases"] if p["key"] == "mount")
    assert mount["proto"] == "nfs3" and "RDMA" in mount["detail"] and "32 connections" in mount["detail"]
    assert all("/mnt/other" not in c["command"] for c in mount["commands"])      # "Demo NFS manual" is another plan
    ra = next(p for p in part["phases"] if p["key"] == "readahead")
    assert ra["detail"] == "16384 KB"
    g = next(p for p in part["phases"] if p["key"] == "goal" and p["goal_id"] == "g-w")
    assert [i["name"] for i in g["items"]] == ["Round 2", "Round 3", "Round 4"]
    kept = [i for i in g["items"] if i["kept"]]
    assert len(kept) == 1 and kept[0]["n"] == 3 and kept[0]["source_label"] == "round file"
    assert g["items"][2]["same"] and g["items"][0]["round_kind"] == "baseline"
    assert kept[0]["commands"][0]["machine"] == CL[0] and "WRITE" in kept[0]["commands"][0]["output"]
    assert abs(kept[0]["value"] - 37985 * 1048576 / 1e9) < 0.01
    assert "64 threads" in kept[0]["detail"]
    clean = [p for p in part["phases"] if p["key"] == "cleanup"]
    assert clean and "unmounted" in " ".join(p["detail"] for p in clean)
    assert part["hidden"] == 31          # the 30 live-figure reads and one port counter read
    rd = next(p for p in part["phases"] if p["goal_id"] == "g-r")
    assert rd["status"] == "not_started"
    # no snapshot and no live workbench: the tuner's reasons and the cool-downs are said to be missing
    assert any("Why the tuner kept these settings" in m for m in part["missing"])


def test_output_is_clipped_in_the_list_and_whole_on_demand(tmp_path):
    s, plan = elbencho_site(tmp_path)
    s.row(T0 + 9, CL[1], f"mount -t nfs -o vers=3 10.20.0.11:/demo-view {MNT}", "x" * 9000,
          source="Test plan: Demo NFS · test run", stage={"protocol": "NFSv3"})
    page = s.page(plan)
    c = next(c for p in page["parts"][0]["phases"] for c in p["commands"] if len(c["output"]) > 3000)
    assert c["truncated"] and len(c["output"]) < 4200
    whole = prm.full_output(c["ref"], load_file=lambda rid: None, snapshot=None,
                            journal_rows=lambda t: prm.read_journal(tmp_path, "Demo NFS", t - 1, t + 1, slack=0)[0])
    assert whole == "x" * 9000


# ---------------------------------------------------------------- fio: three timed runs, shown as runs

def fio_client(name: str, gbs: float, cmd: str = "fio --name=vtb --rw=write") -> dict:
    return {"client": name, "host": "192.0.2.12", "status": "ok",
            "commands": [{"command": cmd, "exit_code": 0, "duration_s": 300, "output": f"write: BW={gbs}GB/s",
                          "fio": {"write_gbs": gbs, "write_iops": gbs * 1000, "read_gbs": 0, "read_iops": 0}}]}


def test_fio_run_shows_lay_down_three_timed_runs_and_clean_up(tmp_path):
    s = Site(tmp_path)
    name, src = "Demo fio", "Test plan: Demo fio"
    s.row(T0 + 2, CL[0], f"mount -t nfs -o vers=3,nconnect=32 10.20.0.11:/demo-view {MNT}", source=src)
    s.row(T0 + 2.5, CL[1], f"mount -t nfs -o vers=3,nconnect=32 10.20.0.12:/demo-view {MNT}", source=src)
    ids = [s.file(T0 + 10 + i * 40, "fio", f"fio NFSv3 write throughput (run {i + 1} of 3)",
                  [fio_client(CL[0], v / 2), fio_client(CL[1], v / 2)]) for i, v in enumerate((35.0, 33.3, 31.6))]
    lay = s.file(T0 + 140, "fio", "fio lay down the data to read", [fio_client(CL[0], 1), fio_client(CL[1], 1)])
    clean = s.file(T0 + 200, "fio-cleanup", "fio delete the test files", [fio_client(CL[0], 0)])
    s.row(T0 + 230, CL[0], f"umount {MNT}", source=src)
    w = goal("g-w", "write_tp", value=33.3, best=35.0, reached=True, steady_rounds=3, spread_pct=9.6, run_id=ids[-1],
             run_ids=ids, rounds_values=[35.0, 33.3, 31.6], command="fio --rw=write")
    run = run_of("r-fio", name, "fio", T0, T0 + 240, [w], log=[{"t": iso(T0 + 135), "msg": "Cool-down 30 s (between writing and reading)"}])
    page = s.page(plan_of(name, "fio", [run]))
    part = page["parts"][0]
    keys = [p["key"] for p in part["phases"]]
    assert keys.index("mount") < keys.index("goal") < keys.index("cool") < keys.index("laydown") \
        < keys.index("cleanup_files") < keys.index("cleanup"), keys
    g = next(p for p in part["phases"] if p["key"] == "goal")
    assert [i["name"] for i in g["items"]] == ["Run 1 of 3", "Run 2 of 3", "Run 3 of 3"]
    assert [i["kind"] for i in g["items"]] == ["run"] * 3                    # runs, never rounds
    assert [round(i["value"], 1) for i in g["items"]] == [35.0, 33.3, 31.6]   # both machines added up
    assert {i["source_label"] for i in g["items"]} == {"run file"} and g["machines"] == 2
    assert next(p for p in part["phases"] if p["key"] == "mount")["machines"] == 2
    cool = next(p for p in part["phases"] if p["key"] == "cool")
    assert cool["source_label"] == "run log" and cool["secs"] == 30
    assert next(p for p in part["phases"] if p["key"] == "laydown")["file"] == lay
    assert next(p for p in part["phases"] if p["key"] == "cleanup_files")["file"] == clean
    assert page["best"][0]["spread_pct"] == 9.6 and page["best"][0]["tool"] == "fio"


# ---------------------------------------------------------------- vperfcheck: one profile run per goal

def test_vperfcheck_run_one_profile_run_per_goal(tmp_path):
    s = Site(tmp_path)
    name, src = "Demo vpc", "Test plan: Demo vpc"
    s.row(T0 + 1, CL[0], "command -v jq", "/usr/bin/jq", source=src)
    s.row(T0 + 2, CL[0], "cat /mnt/demo-tnt-01_vperf/vperfcheck/.version", "2.4.0", source=src)
    cmd = ("./vperfcheck.sh --dir /mnt/demo-tnt-01_vperf/benchmark-test-files/nfs3/vperfcheck --test file-write-bw "
           "--time 600s --prep auto 192.0.2.11 192.0.2.12")
    rid = s.file(T0 + 10, "vperfcheck", "vperfcheck file-write-bw",
                 [{"client": CL[0], "host": "192.0.2.11", "status": "ok",
                   "commands": [{"command": cmd, "exit_code": 0, "output": "file-write-bw WRITE 29,944 MiB/s"}]}],
                 summary=[{"profile": "file-read-bw", "operation": "READ", "totals_last_done": {"Throughput MiB/s": 1}},
                          {"profile": "file-write-bw", "operation": "WRITE", "totals_last_done": {"Throughput MiB/s": 29944}}])
    s.row(T0 + 40, CL[0], "cat /mnt/demo-tnt-01_vperf/vperfcheck/results/vtb-1/results.txt", "ok", source=src)
    w = goal("g-w", "write_tp", value=31.4, reached=True, steady_rounds=1, run_id=rid, profile="file-write-bw",
             command=cmd)
    run = run_of("r-vpc", name, "vperfcheck", T0, T0 + 60, [w])
    part = s.page(plan_of(name, "vperfcheck", [run]))["parts"][0]
    assert [p["key"] for p in part["phases"]][0] == "vpc_setup"
    g = next(p for p in part["phases"] if p["key"] == "goal")
    assert len(g["items"]) == 1 and g["items"][0]["kind"] == "profile" and g["items"][0]["kept"]
    assert g["items"][0]["name"] == "file-write-bw" and abs(g["items"][0]["value"] - 31.398) < 0.01
    # reading vperfcheck's results belongs to the profile run it reads
    assert any("results.txt" in c["command"] for c in g["items"][0]["commands"])
    assert not any(p["key"] == "vpc_collect" for p in part["phases"])


# ---------------------------------------------------------------- failed and stopped runs

def test_failed_run_names_the_phase_the_machine_and_the_tools_own_message(tmp_path):
    s = Site(tmp_path)
    name, src = "Demo fail", "Test plan: Demo fail"
    s.row(T0 + 2, CL[0], f"mount -t nfs -o vers=3,proto=rdma,port=20049,nconnect=32 10.20.0.11:/demo-view {MNT}",
          source=f"{src} · test run", stage={"protocol": "NFSv3"})
    s.row(T0 + 3, CL[1], f"mount -t nfs -o vers=3,proto=rdma,port=20049,nconnect=32 10.20.0.12:/demo-view {MNT}",
          "mount.nfs: Connection timed out", exit_=32, source=f"{src} · test run", stage={"protocol": "NFSv3"})
    s.row(T0 + 130, CL[0], f"umount {MNT}", source=f"{src} · test run", stage={"protocol": "NFSv3"})
    run = run_of("r-fail", name, "elbencho", T0, T0 + 140,
                 [goal("g-w", "write_tp", status="skipped"), goal("g-r", "read_tp", status="skipped")],
                 status="failed", error="demo-client-02: mounting failed: mount.nfs: Connection timed out")
    part = s.page(plan_of(name, "elbencho", [run]), "r-fail")["parts"][0]
    f = part["fail"]
    assert f["key"] == "mount" and f["machine"] == CL[1] and "Connection timed out" in f["message"] and not f["measured"]
    keys = [(p["key"], p["status"]) for p in part["phases"]]
    assert ("mount", "failed") in keys
    assert keys.index(("goal", "not_started")) < [k for k, _ in keys].index("cleanup")    # not started, then put back
    assert all(st == "not_started" for k, st in keys if k == "goal")


def test_stopped_run_says_when_and_during_which_phase(tmp_path):
    s, plan = elbencho_site(tmp_path, "Demo stop")
    run = plan["runs"][0]
    run.update(status="stopped", log=[{"t": iso(T0 + 135), "msg": "Stop pressed: stopping the running test, then cleaning up"}])
    run["results"][0].update(status="stopped", value=None)
    part = s.page(plan, "r-elb")["parts"][0]
    st = part["stop"]
    assert st["key"] == "goal" and st["item"] == "Round 3" and abs(st["at"] - (T0 + 135)) < 1
    assert "NFSv3 write throughput" in st["not_finished"]


# ---------------------------------------------------------------- an old run: no snapshot, the command log rolled

def test_old_run_without_snapshot_or_command_log_says_what_is_not_kept(tmp_path):
    s = Site(tmp_path)
    s.row(T0 + 99_999, CL[0], "echo newer", source="Test plan: Other")       # the log starts after the run
    mounts = {CL[0]: {"command": f"mount -t nfs -o vers=3,nconnect=16 10.20.0.11:/demo-view {MNT}", "read_ahead_kb": 16384}}
    w = goal("g-w", "write_tp", value=40.0, reached=True, steady_rounds=3, spread_pct=1.2, run_id="20261221-150200-workbench",
             command="elbencho -w -t 128", mounts=mounts, setup={"port": 1611, "machines": [{"name": CL[0]}]})
    run = run_of("r-old", "Demo old", "elbencho", T0, T0 + 600, [w])
    part = s.page(plan_of("Demo old", "elbencho", [run]))["parts"][0]
    text = " ".join(part["missing"])
    assert "no longer holds this run" in text
    assert "result files of this run are no longer kept" in text
    mount = next(p for p in part["phases"] if p["key"] == "mount")
    assert mount["source_label"] == "recorded with the run" and "nconnect" in mount["commands"][0]["command"]
    assert next(p for p in part["phases"] if p["key"] == "readahead")["detail"].startswith("16384 KB")
    g = next(p for p in part["phases"] if p["key"] == "goal")
    assert not g["items"] and "no longer kept" in g["note"] and g["commands"][0]["command"] == "elbencho -w -t 128"
    # never invented: no round, no output
    assert all(not c["output"] for p in part["phases"] for c in p["commands"])


def test_no_command_log_at_all(tmp_path):
    run = run_of("r-x", "Demo none", "fio", T0, T0 + 60, [goal("g-w", "write_tp", status="skipped")])
    page = prm.assemble(plan_of("Demo none", "fio", [run]), [run], "", load_file=lambda r: None,
                        read_journal=lambda r: prm.read_journal(tmp_path, "Demo none", T0, T0 + 60),
                        load_snapshot=lambda r: None)
    assert any("no command log on this site" in m for m in page["parts"][0]["missing"])


# ---------------------------------------------------------------- best write and read from different runs

def test_best_write_and_read_from_different_runs_split_by_run(tmp_path):
    s = Site(tmp_path)
    a = run_of("r-a", "Demo best", "elbencho", T0, T0 + 600,
               [goal("g-w", "write_tp", value=45.7, reached=True), goal("g-r", "read_tp", value=50.0, reached=False)])
    b = run_of("r-b", "Demo best", "elbencho", T0 + 86400, T0 + 87000,
               [goal("g-w", "write_tp", value=39.7, reached=True), goal("g-r", "read_tp", value=54.5, reached=False)])
    page = s.page(plan_of("Demo best", "elbencho", [a, b]))
    assert page["split"] and [p["run_id"] for p in page["parts"]] == ["r-a", "r-b"]
    assert {b_["name"]: b_["run_id"] for b_ in page["best"]} == {"NFSv3 write throughput": "r-a", "NFSv3 read throughput": "r-b"}
    assert page["parts"][0]["best_for"] == ["NFSv3 write throughput"]
    ra_read = next(p for p in page["parts"][0]["phases"] if p.get("goal_id") == "g-r")
    assert ra_read["other_best"] == "r-b"           # no phase looks as if it came from the other run
    assert [r["run_id"] for r in page["runs"]] == ["r-b", "r-a"]                # the picker: newest first
    one = s.page(plan_of("Demo best", "elbencho", [a, b]), "r-a")
    assert not one["split"] and one["pick"] == "r-a" and one["best"][1]["value"] == 50.0


def test_best_of_one_run(tmp_path):
    s = Site(tmp_path)
    a = run_of("r-a", "Demo one", "elbencho", T0, T0 + 600, [goal("g-w", "write_tp", value=45.7, reached=True),
                                                            goal("g-r", "read_tp", value=55.0, reached=False)])
    b = run_of("r-b", "Demo one", "elbencho", T0 + 900, T0 + 1500, [goal("g-w", "write_tp", status="failed"),
                                                                   goal("g-r", "read_tp", status="skipped")], status="failed")
    page = s.page(plan_of("Demo one", "elbencho", [a, b]))
    assert not page["split"] and page["best_runs"] == ["r-a"] and page["met"] == 1 and page["total"] == 2
    assert page["runs"][0]["status"] == "failed" and page["runs"][1]["met"] == 1


# ---------------------------------------------------------------- the snapshot saved when the run ends

def test_snapshot_keeps_the_full_log_rows_and_reasons(tmp_path):
    s, plan = elbencho_site(tmp_path, "Demo snap")
    s.write_journal()
    run = plan["runs"][0]
    log_all = [{"t": iso(T0 + i), "msg": f"line {i}"} for i in range(400)]        # more than the 300 kept in plans.yaml
    wb = {"rounds": [{"n": 3, "proto": "nfs3", "area": "write_tp", "start": T0 + 120, "end": T0 + 140, "value": 39.8,
                      "cfg": {"threads": 64}, "command": "elbencho -t 64", "run_id": None},
                     {"n": 9, "proto": "nfs3", "area": "write_tp", "start": T0 + 9999, "value": 1}],     # another run
          "events": [{"t": T0 + 141, "lvl": "why", "msg": "Why · 64 threads gave 12 % more: kept"},
                     {"t": T0 + 150, "lvl": "info", "msg": "Cool-down 30 s (between goals)"},
                     {"t": T0 + 99999, "lvl": "why", "msg": "Why · not this run"}]}
    p = prm.save_snapshot(tmp_path, plan, run, log_all, wb)
    assert p == tmp_path / "plan-runs" / "r-elb.json"
    snap = json.loads(p.read_text())
    assert len(snap["log"]) == 400 and len(snap["rounds"]) == 1 and len(snap["events"]) == 2
    assert snap["journal_hidden"] == 31 and not any(prm.noise(r) for r in snap["journal"])
    assert any("mount -t nfs" in r["command"] for r in snap["journal"])
    assert set(snap["files"]) >= {run["results"][0]["run_id"]}
    # the command log rolls over: the page still shows every phase, from the run's own record
    (tmp_path / ".command-log.jsonl").write_text("")
    page = prm.assemble(plan, plan["runs"], "", load_file=lambda rid: prm.load_result_file(tmp_path, rid),
                        read_journal=lambda r: ([], None), load_snapshot=lambda rid: prm.load_snapshot(tmp_path, rid))
    part = page["parts"][0]
    assert part["kept"] == "snapshot" and not part["missing"]
    mount = next(x for x in part["phases"] if x["key"] == "mount")
    assert mount["source_label"] == "recorded with the run"
    g = next(x for x in part["phases"] if x["key"] == "goal" and x["items"])
    r3 = next(i for i in g["items"] if i["n"] == 3)
    assert r3["why"] == ["64 threads gave 12 % more: kept"]
    assert any(x["key"] == "cool" for x in part["phases"])


def test_plan_runner_calls_the_snapshot_hook_with_the_whole_log():
    import asyncio
    from app import plans as plansm

    got = {}

    class WB:
        active, ledger, rounds, results, spread_ab, phase = False, [], [], {}, None, "done"

    class Store:
        def put_run(self, pid, run):
            got["put"] = run["status"]

    async def snap(plan, run, log):
        got["snap"] = (run["status"], len(log))

    async def main():
        r = plansm.PlanRunner({"wb": lambda: WB(), "store": lambda: Store(), "snapshot": snap,
                               "sessions_for": lambda names: ([], names)})
        plan = {"id": "p1", "name": "Demo hook", "tool": "fio", "steps": {}, "goals": [
            {"id": "g1", "name": "NFSv3 write throughput", "protocol": "nfs3", "area": "write_tp", "target": 1, "minutes": 1}],
            "settings": {"clients": ["demo-client-01"], "nfs3": {"path": MNT}}}
        r.start(plan)
        for _ in range(400):
            r._say("filler")
        await r.task
    asyncio.run(main())
    assert got["put"] == "failed" and got["snap"][0] == "failed" and got["snap"][1] >= 400


# ---------------------------------------------------------------- the Logs clean-up keeps the files a plan run uses

def test_logs_clean_up_keeps_plan_run_files(tmp_path, monkeypatch):
    s, plan = elbencho_site(tmp_path, "Demo keep")
    other = s.file(T0 - 5000, "packages-check", "Check packages", [])
    fio_lone = s.file(T0 + 100_000, "fio", "fio from a console", [])          # not in any plan run's window
    monkeypatch.setattr(resm, "RESULTS_DIR", tmp_path)
    keep = prm.kept_files(tmp_path, plan["runs"])
    rounds = {f.stem for f in tmp_path.glob("*-workbench.json")}
    assert rounds and rounds <= keep and other not in keep and fio_lone not in keep
    assert resm.kept_count({"workbench"}, True, keep) == len(rounds)
    out = resm.purge_logs({"workbench"}, True, keep)
    assert out["runs"] == 2                                          # the packages check and the lone fio run
    assert all((tmp_path / f"{r}.json").exists() for r in rounds)
    assert not (tmp_path / f"{other}.json").exists()


# ---------------------------------------------------------------- the routes, masking and the zip

@pytest.fixture()
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    s, plan = elbencho_site(tmp_path, "Demo api")
    s.row(T0 + 9, CL[0], f"echo AWS_SECRET_ACCESS_KEY={SECRET} > ~/.s3env; mount -t nfs -o vers=3 10.20.0.11:/v {MNT}",
          f"key {SECRET}", source="Test plan: Demo api · test run", stage={"protocol": "NFSv3"})
    s.write_journal()
    monkeypatch.setattr(main.results, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(main, "_results_plans", lambda: [{**plan, "deleted": False}])
    monkeypatch.setattr(main, "_results_secrets", lambda: [SECRET])
    monkeypatch.setattr(main.state, "site", tmp_path)          # a site is open (the middleware asks)
    monkeypatch.setattr(main, "_runner", lambda: type("R", (), {"view": staticmethod(lambda: None)})())
    return TestClient(main.app), plan


def test_routes_page_picker_output_and_zip_hide_secrets(api):
    tc, plan = api
    r = tc.get("/api/v2/results/plans")
    assert r.status_code == 200 and r.json()["plans"][0]["id"] == "demo-plan" and r.json()["plans"][0]["tool"] == "elbencho"
    page = tc.get("/api/v2/results/plan", params={"plan": "demo-plan"}).json()
    assert page["parts"][0]["phases"] and SECRET not in json.dumps(page)
    assert tc.get("/api/v2/results/plan", params={"plan": "nope"}).status_code == 404
    g = next(p for p in page["parts"][0]["phases"] if p["key"] == "goal" and p["items"])
    ref = g["items"][0]["commands"][0]["ref"]
    out = tc.get("/api/v2/results/plan/output", params={"plan": "demo-plan", "run": "r-elb", **ref})
    assert out.status_code == 200 and "WRITE" in out.json()["output"]
    bad = tc.get("/api/v2/results/plan/output", params={"plan": "demo-plan", "run": "r-elb", "kind": "file",
                                                        "file": "20200101-000000-packages-check", "client": CL[0], "i": 0})
    assert bad.status_code == 404
    z = tc.get("/api/v2/results/plan/download", params={"plan": "demo-plan"})
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    names = zf.namelist()
    assert "README.txt" in names and "r-elb/plan-run.json" in names and "r-elb/command-log.jsonl" in names
    assert any(n.startswith("r-elb/result-files/") and n.endswith(".txt") for n in names)
    assert all(SECRET not in zf.read(n).decode() for n in names)
    readme = zf.read("README.txt").decode()
    assert readme.startswith("Test plan: Demo api") and "$ mount -t nfs" in readme
