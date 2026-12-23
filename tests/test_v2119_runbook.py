"""2.1.19: the runbook of a plan run - recorded commands, the command log for older runs, "not recorded", masking."""
from __future__ import annotations

import time

from app import runbook as rbm

T0 = 1_797_000_000.0
ISO = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(T0)) + "+00:00"
MNT = "/mnt/demo-bench"
KEPT_W = ('elbencho --hostsfile "$HOME/.vast-test-bench/workbench.hosts" --port 1611 --nolive -w -t 32 -b 1m -s 64g '
          '--direct --blockvarpct 100 --timelimit 600 --infloop /mnt/demo-bench/vast-bench-nfs3/f{1..16}')
KEPT_R = KEPT_W.replace(" -w ", " -r ").replace(" --blockvarpct 100", "")
DATASET = KEPT_W.replace(" --timelimit 600 --infloop", "").replace("-t 32", "-t 8")


def mount(vip: str, lp: str = "") -> str:
    opts = "vers=3,proto=rdma,port=20049,nconnect=16" + (f",localports={lp}" if lp else "")
    return f"mount -t nfs -o {opts} {vip}:/demo-view {MNT}"


def goal(area: str, value: float, cmd: str, **kw) -> dict:
    return {"goal_id": area, "name": area, "protocol": "nfs3", "area": area, "target": 30, "status": "done",
            "value": value, "best": value + 1, "reached": value >= 30, "steady_rounds": 3, "spread_pct": 1.6,
            "settings": {"threads": 32, "block": "1m", "iodepth": 1, "direct": True, "rand": False},
            "command": cmd, "run_id": f"rid-{area}", **kw}


def recorded_run() -> dict:
    mounts = {"demo-client-01": {"command": mount("10.20.0.11", "ib0~ib1"), "path": MNT, "read_ahead_kb": 16384,
                                 "host": "192.0.2.11"},
              "demo-client-02": {"command": mount("10.20.0.12", "ib2~ib3"), "path": MNT, "read_ahead_kb": 16384,
                                 "host": "192.0.2.12"}}
    setup = {"port": 1611, "coordinator": "demo-client-01", "hostsfile": rbm.HOSTS,
             "hosts": ["192.0.2.11:1611", "192.0.2.12:1611"],
             "machines": [{"name": "demo-client-01", "host": "192.0.2.11"}, {"name": "demo-client-02", "host": "192.0.2.12"}]}
    return {"run_id": "r-new", "plan_name": "Demo plan", "tool": "elbencho", "started": ISO, "finished": ISO,
            "clients": ["demo-client-01", "demo-client-02"],
            "results": [goal("write_tp", 39.7, KEPT_W, mounts=mounts, setup=setup),
                        goal("read_tp", 54.5, KEPT_R, mounts=mounts, setup=setup, dataset_command=DATASET)]}


def test_recorded_run_has_every_step_per_machine():
    run = recorded_run()
    items = [(run, g, rbm.facts(run, g, [])) for g in run["results"]]
    text = rbm.render("Runbook", "demo-site", items, [], "run")
    assert "recorded with this run" in text and "taken from the app's command log" not in text
    # the machines' mount commands differ (localports), so each machine gets its own
    assert "Run on **demo-client-01**" in text and "Run on **demo-client-02**" in text
    assert "sudo " + mount("10.20.0.11", "ib0~ib1") in text and "sudo " + mount("10.20.0.12", "ib2~ib3") in text
    assert "echo 16384 > /sys/class/bdi/$DEV/read_ahead_kb" in text
    assert "elbencho --service --port 1611" in text and "192.0.2.12:1611" in text
    assert KEPT_W in text and KEPT_R in text and DATASET in text
    assert text.index("Write the files the reads use") < text.index(KEPT_R)
    assert "Write the files the reads use" not in text.split("## 2.")[0]     # the write needs no dataset step
    assert "54.5 GB/s" in text and "55.5 GB/s" in text and "steady figure" in text
    assert "elbencho --quit --hosts 127.0.0.1:1611" in text and f"sudo umount {MNT}" in text
    # every box is closed
    assert text.count("```bash") * 2 == text.count("```")


def test_same_mount_on_every_machine_is_shown_once():
    run = recorded_run()
    for g in run["results"]:
        for m in g["mounts"].values():
            m["command"] = mount("10.20.0.11")
    text = rbm.render("R", "s", [(run, run["results"][0], rbm.facts(run, run["results"][0], []))], [], "run")
    assert "Run on every machine (demo-client-01, demo-client-02)" in text
    assert text.count("sudo mount -t nfs") == 1


def log_rows() -> list[dict]:
    st = {"protocol": "NFSv3"}
    return [
        {"t": T0 + 1, "client": "demo-client-01", "host": "192.0.2.11", "exit": 0, "stage": st, "source": "Test plan: x",
         "command": "elbencho --service --port 1611 </dev/null >/dev/null 2>&1 && echo started"},
        {"t": T0 + 1, "client": "demo-client-02", "host": "192.0.2.12", "exit": 0, "stage": st, "source": "Test plan: x",
         "command": "elbencho --service --port 1611 </dev/null >/dev/null 2>&1 && echo started"},
        {"t": T0 + 2, "client": "demo-client-01", "host": "192.0.2.11", "exit": 0, "stage": st,
         "command": "sudo " + mount("10.20.0.11", "ib0~ib1")},
        {"t": T0 + 2, "client": "demo-client-02", "host": "192.0.2.12", "exit": 0, "stage": st,
         "command": "sudo " + mount("10.20.0.12", "ib2~ib3")},
        {"t": T0 + 3, "client": "demo-client-01", "exit": 0, "stage": st,
         "command": f"sudo DEV=$(mountpoint -d {MNT}) && echo 8192 > /sys/class/bdi/$DEV/read_ahead_kb && echo x"},
        {"t": T0 + 3, "client": "demo-client-02", "exit": 0, "stage": st,
         "command": f"sudo DEV=$(mountpoint -d {MNT}) && echo 8192 > /sys/class/bdi/$DEV/read_ahead_kb && echo x"},
        {"t": T0 + 4, "client": "demo-client-01", "exit": 0, "stage": st, "run_id": "rid-ds",
         "source": "Test plan: x · Run: Workbench NFSv3 dataset (write)", "command": DATASET.replace("test", "********")},
        # nconnect remount before the kept round: the later mount wins
        {"t": T0 + 5, "client": "demo-client-01", "exit": 0, "stage": st,
         "command": "sudo " + mount("10.20.0.11", "ib0~ib1").replace("nconnect=16", "nconnect=32")},
        {"t": T0 + 10, "client": "demo-client-01", "exit": 0, "stage": st, "run_id": "rid-read_tp", "command": KEPT_R},
        # after the kept round: a remount for another test and the restore do not count
        {"t": T0 + 20, "client": "demo-client-01", "exit": 0, "stage": st, "command": "sudo " + mount("10.20.0.99")},
        {"t": T0 + 21, "client": "demo-client-01", "exit": 0, "stage": st,
         "command": f"sudo DEV=$(mountpoint -d {MNT}) && echo 128 > /sys/class/bdi/$DEV/read_ahead_kb"},
    ]


def test_older_run_takes_the_commands_from_the_log():
    run = recorded_run()
    for g in run["results"]:
        for k in ("mounts", "setup", "dataset_command"):
            g.pop(k, None)
    r = run["results"][1]
    files = {"rid-ds": {"clients": [{"commands": [{"command": DATASET}]}]}}
    f = rbm.facts(run, r, log_rows(), files.get)
    assert f["mount_src"] == "log" and f["setup_src"] == "log"
    assert "nconnect=32" in f["mounts"]["demo-client-01"] and "10.20.0.99" not in f["mounts"]["demo-client-01"]
    assert f["ra"] == {"demo-client-01": 8192, "demo-client-02": 8192}
    assert f["port"] == 1611 and f["hosts"] == ["192.0.2.11:1611", "192.0.2.12:1611"]
    assert f["coordinator"] == "demo-client-01"
    assert f["dataset"] == DATASET            # from the round's own file, not the masked log line
    text = rbm.render("R", "s", [(run, r, f)], [], "run")
    assert "the run is older than 2.1.19" in text and "**not recorded**" not in text


def test_hidden_text_in_a_log_command_is_pointed_out():
    run = recorded_run()
    r = dict(run["results"][1])
    for k in ("mounts", "setup", "dataset_command"):
        r.pop(k, None)
    f = rbm.facts(run, r, log_rows(), lambda rid: None)
    assert "********" in f["dataset"]
    text = rbm.render("R", "s", [(run, r, f)], [], "run")
    assert "matched a saved password" in text


def test_nothing_recorded_says_so():
    run = recorded_run()
    r = dict(run["results"][0])
    for k in ("mounts", "setup", "dataset_command"):
        r.pop(k, None)
    f = rbm.facts(run, r, [])
    text = rbm.render("R", "s", [(run, r, f)], [], "run")
    assert "Mount command: **not recorded**" in text and "Read-ahead: **not recorded**" in text
    assert "Port and hostsfile: **not recorded**" in text
    assert KEPT_W in text           # the kept command is always kept with the goal


def test_s3_keys_never_appear():
    run = recorded_run()
    cmd = ('elbencho --hostsfile "$HOME/.vast-test-bench/workbench.hosts" --port 1611 -r -t 64 -b 16m -s 233g '
           '--s3endpoints http://10.20.0.5 demo-bucket/vast-bench-s3/f[1-16]   (S3 keys from the onboarded S3 user, via the environment)')
    r = {**goal("read_tp", 28.5, cmd), "protocol": "s3", "setup": run["results"][0]["setup"],
         "dataset_command": "AWS_SECRET_ACCESS_KEY=abc123SECRET elbencho -w --s3key AKIADEMO --s3secret abc123SECRET x"}
    f = rbm.facts(run, r, [])
    text = rbm.render("R", "s", [(run, r, f)], [], "run")
    assert "abc123SECRET" not in text and "AKIADEMO" not in text
    assert "export AWS_SECRET_ACCESS_KEY='<your S3 secret key>'" in text
    assert "(S3 keys from" not in text and "demo-bucket/vast-bench-s3/f[1-16]" in text
    assert "Mount the VAST view" not in text


def test_missing_read_or_write_is_said_and_points_to_the_best():
    other = recorded_run()
    other.update(run_id="r-old", plan_name="Read plan")
    only_write = recorded_run()
    only_write["results"] = [only_write["results"][0]]
    lines = rbm.missing_lines(only_write["results"], [other, only_write])
    assert len(lines) == 1 and "no measured read goal" in lines[0] and "54.5 GB/s" in lines[0]
    lone = rbm.missing_lines(only_write["results"], [only_write])
    assert lone == ["This run has no measured read goal, and no run on this site has measured one yet."]


def test_best_per_goal_picks_the_highest_steady_figure_across_runs():
    a, b = recorded_run(), recorded_run()
    a["run_id"], b["run_id"] = "a", "b"
    a["results"][0]["value"], b["results"][0]["value"] = 45.7, 39.7     # best write in a
    a["results"][1]["value"], b["results"][1]["value"] = 44.2, 54.5     # best read in b
    picked = {(g["area"], run["run_id"]) for run, g in rbm.best_per_goal([a, b])}
    assert picked == {("write_tp", "a"), ("read_tp", "b")}
    order = [g["area"] for _, g in rbm.best_per_goal([a, b])]
    assert order == ["write_tp", "read_tp"]


def test_fio_runs_each_machine_with_its_own_folder():
    run = recorded_run()
    run["tool"] = "fio"
    cmd = "mkdir -p '/mnt/demo-bench/vast-bench-nfs3/fio-${client.name}' && fio --name=vtb --rw=read"
    r = {**run["results"][1], "command": cmd}
    r.pop("setup")
    f = rbm.facts(run, r, [])
    text = rbm.render("R", "s", [(run, r, f)], [], "run")
    assert "fio-demo-client-01" in text and "fio-demo-client-02" in text and "${client.name}" not in text
    assert "elbencho --service" not in text and "fio run(s)" in text


def test_the_workbench_records_each_machines_mount_and_read_ahead():
    from types import SimpleNamespace
    from app.workbench import Workbench
    wb = Workbench.__new__(Workbench)
    wb.settings = {"protocols": {"nfs3": {"path": MNT, "read_ahead_kb": 16384}}}
    wb._opts = {"nfs3": "vers=3,nconnect=16"}
    wb._options = lambda p: "vers=3,nconnect=16"
    x = SimpleNamespace(client={"name": "demo-client-01", "host": "192.0.2.11"})
    wb._mounted_as("nfs3", x, mount("10.20.0.11"), MNT, 16384)
    m = wb.mounts["nfs3"]["demo-client-01"]
    assert m == {"command": mount("10.20.0.11"), "path": MNT, "read_ahead_kb": 16384, "options": "vers=3,nconnect=16",
                 "host": "192.0.2.11"}
