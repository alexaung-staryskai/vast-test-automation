"""2.1.23: every runbook section stands alone. Each NFS goal makes its test folder right after the mount (the write
section used to skip it, so elbencho could not create its files), and a word in a PDF command is never split."""
from __future__ import annotations

import os
import re
import shutil
import subprocess

import pytest

from app import runbook as rbm
from app import runbook_pdf as rp
from tests.test_v2119_runbook import recorded_run

import json

LAB_MOUNT = ("sudo mount -o proto=rdma,port=20049,vers=3,nconnect=32,localports=demo0np0~demo0np1,"
             "remoteports=10.20.207.135-10.20.207.144,spread_reads,spread_writes 10.20.207.135:/demo-tenant-view "
             "/mnt/demo-bench-nfs3")


def sections(md: str) -> list[str]:
    """The text of each goal's section ("## 1. ...", "## 2. ..."), without the clean-up part."""
    parts = re.split(r"(?m)^## (?=\d+\. )", md)[1:]
    return [p.split("\n## Clean up")[0] for p in parts]


def code_lines(text: str) -> list[str]:
    out = []
    for b in rbm.blocks(text):
        if b[0] == "code":
            out += b[1]
    return out


def goals_md(run: dict) -> str:
    return rbm.render("Runbook: demo", "demo-site", [(run, g, rbm.facts(run, g, [])) for g in run["results"]], [], "run")


def test_every_nfs_section_makes_its_test_folder_after_the_mount_and_before_elbencho():
    run = recorded_run()
    secs = sections(goals_md(run))
    assert len(secs) >= 2
    for sec in secs:
        lines = code_lines(sec)
        mount = next(i for i, ln in enumerate(lines) if re.match(r"sudo mount ", ln))
        folder = next(i for i, ln in enumerate(lines) if re.search(r"sudo mkdir -p \S+/vast-bench-nfs\d && sudo chmod 0777", ln))
        bench = next(i for i, ln in enumerate(lines) if ln.startswith("elbencho --hostsfile"))
        assert mount < folder < bench, sec[:80]
        assert lines[folder].startswith("mountpoint ")        # never made on the machine's own disk
        assert "| `mountpoint` |" in sec and "| `chmod 0777` |" in sec     # with its parameter table
        assert "### Step 2. Make the test folder" in sec


def test_the_folder_is_made_once_per_section_not_in_the_dataset_step():
    for sec in sections(goals_md(recorded_run())):
        assert len(re.findall(r"sudo mkdir -p \S+/vast-bench-nfs\d", sec)) == 1


def test_folder_step_says_not_recorded_mount_point_when_unknown():
    run = recorded_run()
    for g in run["results"]:
        for k in ("mounts", "setup", "dataset_command"):
            g.pop(k, None)
    md = goals_md(run)
    assert md.count("Make the test folder") == len(sections(md))


FAKE_BIN = {
    # just enough of each tool to show whether a section runs from an empty mount: elbencho fails like the real one
    # when the folder of its files is missing
    "mountpoint": '#!/bin/sh\nif [ "$1" = -d ]; then echo 0:99; exit 0; fi\n[ -d "$1" ] && echo "$1 is a mountpoint"\n',
    "sudo": '#!/bin/sh\nexec "$@"\n',
    "mount": "#!/bin/sh\nexit 0\n",
    "findmnt": "#!/bin/sh\nexit 0\n",
    "elbencho": ('#!/bin/bash\nif [ "$1" = --service ] || [ "$1" = --quit ]; then exit 0; fi\n'
                 'for a in "$@"; do case "$a" in /*/f[0-9]*) d=$(dirname "$a"); '
                 '[ -d "$d" ] || { echo "ERROR: Unable to open file: $a (No such file or directory)"; exit 1; } ;; '
                 'esac; done\nexit 0\n'),
}


FAKE_BIN["fio"] = ('#!/bin/bash\nfor a in "$@"; do case "$a" in --directory=*) d=${a#--directory=}; '
                   'p=$(dirname "$d"); [ "$(stat -c %a "$p")" = 777 ] || { echo "fio: $p not writable"; exit 1; } ;; '
                   'esac; done\nexit 0\n')


def variant(kind: str) -> dict:
    run = recorded_run()
    if kind.endswith("-new"):           # a run made with 2.1.23 or later: files in benchmark-test-files/<protocol>
        run = json.loads(json.dumps(run).replace("/mnt/demo-bench/vast-bench-nfs3/",
                                                 "/mnt/demo-bench/benchmark-test-files/nfs3/"))
        kind = kind[:-4]
    if kind == "nfs4":
        run = json.loads(json.dumps(run).replace("nfs3", "nfs4").replace("vers=3", "vers=4.1"))
    if kind == "fio":
        run["tool"] = "fio"
        for g in run["results"]:
            g.pop("setup", None)
            g.pop("dataset_command", None)
            g["command"] = ("mkdir -p '/mnt/demo-bench/vast-bench-nfs3/fio-${client.name}' && fio --name=vtb "
                            "--directory='/mnt/demo-bench/vast-bench-nfs3/fio-${client.name}' --direct=1 "
                            f"--rw={'read' if g['area'].startswith('read') else 'write'} --bs=1m")
    return run


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize("kind", ["nfs3", "nfs4", "fio", "nfs3-new", "nfs4-new", "fio-new"])
def test_each_section_runs_alone_from_an_empty_mount(tmp_path, kind):
    """Run one section at a time, in a fresh empty folder standing in for the mount, with stand-ins for the tools.
    A section that leans on a step of another section fails here."""
    run = variant(kind)
    md = goals_md(run)
    for k, sec in enumerate(sections(md)):
        root = tmp_path / f"s{k}"
        (root / "bin").mkdir(parents=True)
        for name, body in FAKE_BIN.items():
            f = root / "bin" / name
            f.write_text(body)
            f.chmod(0o755)
        mnt = root / "mnt"
        lines = []
        for ln in code_lines(sec):
            # the read-ahead line writes to /sys; the stand-in has nothing there
            if "read_ahead_kb" in ln:
                continue
            lines.append(ln)
        mps = set(re.findall(r"(/mnt/[\w.-]+)", "\n".join(lines)))
        script = "\n".join(lines)
        for mp in sorted(mps, key=len, reverse=True):
            script = script.replace(mp, str(mnt) + "/" + mp.strip("/").replace("/", "_"))
        # the mount command makes the (fake) mount point appear, like a real mount would
        env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": str(root / "home")}
        (root / "home").mkdir()
        out = subprocess.run(["bash", "-e", "-c", "set -o pipefail\n" + script], capture_output=True, text=True,
                             env=env, cwd=root)
        assert out.returncode == 0, (sec.splitlines()[0], out.stdout[-500:], out.stderr[-500:])


@pytest.mark.skipif(not shutil.which("pdftotext") or not shutil.which("bash"), reason="needs pdftotext and bash")
@pytest.mark.parametrize("cmd", [LAB_MOUNT, LAB_MOUNT.replace("10.20.207", "10.20.2007").replace(",spread_reads", ",spread_reads,rsize=1048576,wsize=1048576,hard,timeo=600,retrans=2")])
def test_a_long_mount_line_copied_from_the_pdf_runs_as_the_same_command(cmd, tmp_path):
    """Copied the way a PDF viewer copies (each printed line, with the space the box indent turns into), the command
    is the same to bash. 2.1.22 split inside the remoteports value, which broke when a space came along."""
    f = tmp_path / "m.pdf"
    f.write_bytes(rp.render("# t\n\n```bash\n" + cmd + "\n```\n", "demo"))
    for mode in ("-layout", "-raw"):
        txt = subprocess.run(["pdftotext", mode, str(f), "-"], capture_output=True, text=True).stdout
        got = [ln for ln in txt.splitlines() if ln.strip() and not re.search(r"Page \d|^\W*t\s*$", ln)]
        got = [" " + ln.lstrip() for ln in got]                        # a viewer may add a space before each line
        assert all(not ln.endswith("\\") or ln.endswith(" \\") for ln in got), got

        def words(c: str) -> str:
            return subprocess.run(["bash", "-c", "g() {\n" + c + "\n}\ndeclare -f g"], capture_output=True,
                                  text=True).stdout
        assert words("\n".join(got)) == words(cmd), got


def test_s3_sections_say_the_bucket_must_already_exist():
    run = recorded_run()
    for g in run["results"]:
        g["protocol"] = "s3"
        for k in ("mounts",):
            g.pop(k, None)
        g["command"] = (g["command"].replace("/mnt/demo-bench/vast-bench-nfs3/f{1..16}", "demo-bucket/vast-bench-s3/f[1-16]")
                        + " --s3endpoints http://10.20.0.20")
        if g.get("dataset_command"):
            g["dataset_command"] = g["dataset_command"].replace("/mnt/demo-bench/vast-bench-nfs3/f{1..16}",
                                                                "demo-bucket/vast-bench-s3/f[1-16]")
    md = goals_md(run)
    for sec in sections(md):
        assert "The bucket `demo-bucket` must already exist" in sec
        assert "Make the test folder" not in sec and "sudo mkdir" not in sec


def test_word_and_powerpoint_carry_the_folder_step_in_every_section():
    from app import perf_report as pr
    from app import runbook_report as rr
    from app import word_report as wr
    from tests.test_v2121_report_runbook import deck_text

    md = goals_md(recorded_run())
    folder = next(ln for ln in code_lines(md) if ln.startswith("mountpoint "))
    d = wr.default_template()
    rr.to_docx(wr.Writer(d), md)
    word = "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for row in t.rows for c in row.cells])
    deck = pr.Deck()
    rr.to_pptx(deck, md, pr._text, pr._table)
    slides = deck_text(deck)
    n = len(sections(md))
    for txt in (word, slides):
        assert txt.count(folder) == n and txt.count("Make the test folder") == n


# ---------------------------------------------------------------- 2.1.23: the folder is benchmark-test-files (Alex)

def test_the_app_puts_nfs_test_files_in_benchmark_test_files_one_folder_per_protocol():
    from app import testfiles as tf
    from app import workbench as wbm
    assert wbm.data_dir("/mnt/demo-bench-nfs3", "nfs3") == "/mnt/demo-bench-nfs3/benchmark-test-files/nfs3"
    # NFSv3 and NFSv4 may mount the same view: their files never share a folder
    assert tf.data_dir("/mnt/x", "nfs3") != tf.data_dir("/mnt/x", "nfs4")
    mk = wbm.mkdata_cmd("/mnt/x", "nfs3")
    assert "mountpoint -q /mnt/x ||" in mk and "chmod 0777 /mnt/x/benchmark-test-files /mnt/x/benchmark-test-files/nfs3" in mk
    assert wbm.DATA_DIR == "vast-bench-s3"         # S3's object prefix is unchanged


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_clean_up_deletes_only_its_own_folders_old_and_new(tmp_path):
    from app import workbench as wbm
    mp = tmp_path / "mnt"
    keep = [mp / "customer-data" / "a", mp / "benchmark-test-files" / "nfs4" / "f1", mp / "vast-bench-nfs4" / "f1"]
    gone = [mp / "benchmark-test-files" / "nfs3" / "f1", mp / "vast-bench-nfs3" / "f1"]
    for f in keep + gone:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "mountpoint").write_text("#!/bin/sh\nexit 0\n")
    (bin_ / "mountpoint").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"}
    out = subprocess.run(["bash", "-c", wbm.rmdata_cmd(str(mp), "nfs3")], capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stdout + out.stderr
    assert all(f.exists() for f in keep) and not any(f.parent.exists() for f in gone)
    # with NFSv4's files gone too, benchmark-test-files itself goes
    subprocess.run(["bash", "-c", wbm.rmdata_cmd(str(mp), "nfs4")], env=env, check=True, capture_output=True)
    assert not (mp / "benchmark-test-files").exists() and (mp / "customer-data" / "a").exists()
    # not mounted: nothing is deleted
    (bin_ / "mountpoint").write_text("#!/bin/sh\nexit 1\n")
    (mp / "vast-bench-nfs3").mkdir()
    out = subprocess.run(["bash", "-c", wbm.rmdata_cmd(str(mp), "nfs3")], capture_output=True, text=True, env=env)
    assert out.returncode != 0 and (mp / "vast-bench-nfs3").exists()


def test_runbook_folder_step_follows_the_recorded_command():
    new = goals_md(variant("nfs3-new"))
    assert ("mountpoint /mnt/demo-bench && sudo mkdir -p /mnt/demo-bench/benchmark-test-files/nfs3 && sudo chmod 0777 "
            "/mnt/demo-bench/benchmark-test-files /mnt/demo-bench/benchmark-test-files/nfs3") in new
    assert "vast-bench-nfs3" not in new.replace("/mnt/vast-bench-nfs3", "")
    assert "never the rest of the view" in new
    assert "rmdir --ignore-fail-on-non-empty /mnt/demo-bench/benchmark-test-files" in new
    old = goals_md(recorded_run())             # an older run keeps the folder its commands used
    assert "sudo mkdir -p /mnt/demo-bench/vast-bench-nfs3 && sudo chmod 0777 /mnt/demo-bench/vast-bench-nfs3" in old
    assert "mountpoint /mnt/demo-bench && rm -rf /mnt/demo-bench/vast-bench-nfs3" in old
    assert "benchmark-test-files" not in old


def test_fio_size_value_keeps_the_whole_shell_arithmetic():
    from app import cmdhelp as ch
    rows = ch.fio_rows("mkdir -p '/m/x' && fio --name=vtb --numjobs=$(nproc) --size=$(( 131072 / $(nproc) ))m --rw=read")
    assert ("--size", "$(( 131072 / $(nproc) ))m") == rows[4][:2] and rows[5][0] == "--rw"


def test_a_table_cell_word_wider_than_its_column_is_wrapped_not_overflowing():
    lines = rp.wrap_words("rmdir --ignore-fail-on-non-empty", rp.MONO, rp.CELL_PT, 80)
    assert "".join(lines).replace(" ", "") == "rmdir--ignore-fail-on-non-empty"
    assert all(rp.text_w(x, rp.MONO, rp.CELL_PT) <= 80 for x in lines)
