"""2.1.22: the runbook as a PDF, from the same text as the .md file; commands still paste and run."""
from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from app import runbook as rbm
from app import runbook_pdf as rp
from tests.test_v2119_runbook import KEPT_R, recorded_run

LONG = [
    "sudo mount -t nfs -o vers=3,proto=rdma,port=20049,nconnect=16,rsize=1048576,wsize=1048576,hard,timeo=600,"
    "retrans=2,noatime,nodiratime,lookupcache=positive,spread_reads,spread_writes,localports=ib0~ib1 "
    "10.20.0.11:/demo-view /mnt/demo-bench",
    KEPT_R,
    "sudo bash -c 'DEV=$(mountpoint -d /mnt/demo-bench) && echo 16384 > /sys/class/bdi/$DEV/read_ahead_kb'",
    "mkdir -p '/mnt/demo-bench/vast-bench-nfs3/fio-demo-client-01' && fio --name=vtb "
    "--directory='/mnt/demo-bench/vast-bench-nfs3/fio-demo-client-01' --direct=1 --ioengine=libaio --iodepth=16 "
    "--numjobs=$(nproc) --size=$(( 131072 / $(nproc) ))m --refill_buffers --randrepeat=0 --rw=randread --bs=4k",
]


def md(older: bool = False) -> str:
    run = recorded_run()
    if older:
        for g in run["results"]:
            for k in ("mounts", "setup", "dataset_command"):
                g.pop(k, None)
    return rbm.render("Runbook: demo", "demo-site", [(run, g, rbm.facts(run, g, [])) for g in run["results"]], [], "run")


def words(cmd: str) -> str:
    """The command as bash parses it (declare -f prints a function body the way bash understood it), not run."""
    out = subprocess.run(["bash", "-c", "g() {\n" + cmd + "\n}\ndeclare -f g"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out.stdout


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize("width", [20, 30, 40, 60, 90])
def test_split_commands_are_the_same_command_to_bash(width):
    for c in LONG:
        parts = rp.shell_lines(c, width)
        # 2.1.23: a word is never split; only a line holding one word longer than the line may be longer
        assert all(len(p) <= width or not rp._breaks(p.strip().removesuffix(" \\")) for p in parts), parts
        # every line but the last ends in " \\" (a break at a space), never in a bare "\\" inside a word
        assert all(p.endswith(" \\") for p in parts[:-1]), parts
        assert words("\n".join(parts)) == words(c), (width, parts)


def test_a_quoted_script_is_not_split_but_set_smaller():
    lines = rp.code_lines([LONG[2]], 200)        # far too narrow for it
    assert len(lines) == 2 and lines[1][0].startswith("  '") and lines[1][1] < rp.CODE_PT


def test_heredoc_lines_are_never_split():
    lines = rp.code_lines(['cat > "f" <<\'EOF\'', "192.0.2.11:1611", "EOF"], 400)
    assert [x[0] for x in lines] == ['cat > "f" <<\'EOF\'', "192.0.2.11:1611", "EOF"]


def test_pdf_is_a4_with_real_text_fonts():
    pdf = rp.render(md(), "demo")
    assert pdf.startswith(b"%PDF") and b"/FontFile2" in pdf and b"/Type3" not in pdf
    assert b"/MediaBox [ 0 0 595 842 ]" in pdf or b"/MediaBox [0 0 595 842]" in pdf


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="needs pdftotext to read the PDF back")
def test_text_copied_from_the_pdf_runs_as_the_same_commands(tmp_path):
    src = md()
    f = tmp_path / "rb.pdf"
    f.write_bytes(rp.render(src, "demo"))
    txt = subprocess.run(["pdftotext", "-raw", str(f), "-"], capture_output=True, text=True).stdout
    joined = re.sub(r"\\\n", "", txt)          # what a shell does with a line ending in a backslash
    joined = re.sub(r" +", " ", joined)
    for b in rbm.blocks(src):
        if b[0] == "code":
            for ln in b[1]:
                assert re.sub(r" +", " ", ln) in joined, ln
    # every table's header and the notes come through too
    assert txt.count("What it does") >= sum(1 for b in rbm.blocks(src) if b[0] == "table" and b[1][0] == "Parameter")
    assert "meaning not confirmed" in txt


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="needs pdftotext to read the PDF back")
def test_older_run_says_not_recorded_in_the_pdf(tmp_path):
    f = tmp_path / "rb.pdf"
    f.write_bytes(rp.render(md(older=True), "demo"))
    txt = subprocess.run(["pdftotext", str(f), "-"], capture_output=True, text=True).stdout
    assert "not recorded" in txt
