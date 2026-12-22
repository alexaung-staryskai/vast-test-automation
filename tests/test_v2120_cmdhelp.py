"""2.1.20: a table under every command of the runbook, made from the command itself."""
from __future__ import annotations

import re

from app import cmdhelp as ch
from app import runbook as rbm
from tests.test_v2119_runbook import KEPT_R, recorded_run


def blocks_and_tables(text: str) -> list[tuple[str, str]]:
    """Each code block with the text that follows it up to the next block or heading."""
    parts = re.split(r"```bash\n(.*?)\n```\n", text, flags=re.S)
    return [(parts[i], parts[i + 1].split("\n### ")[0].split("\n## ")[0]) for i in range(1, len(parts) - 1, 2)]


def full_text(run=None, mode="auto") -> str:
    run = run or recorded_run()
    for g in run["results"]:
        g["elbencho_mode"] = mode
    return rbm.render("R", "s", [(run, g, rbm.facts(run, g, [])) for g in run["results"]], [], "run")


def test_every_command_has_a_table_with_a_row_per_parameter():
    text = full_text()
    pairs = blocks_and_tables(text)
    assert len(pairs) >= 12
    # every block has a table, except the first machine's mount when the commands differ (one table for both)
    missing = [b for b, after in pairs if "| Parameter | Value | What it does |" not in after]
    assert all(b.startswith("sudo mount") for b in missing) and len(missing) <= 2      # one per goal
    run_cmd = next(after for b, after in pairs if b == KEPT_R)
    for flag in ("--hostsfile", "--port", "--nolive", "-r", "-t", "-b", "-s", "--direct", "--timelimit", "--infloop"):
        assert f"| `{flag}` |" in run_cmd, flag
    assert "| `-t` | `32` |" in run_cmd and "The tuner picked this value" in run_cmd


def test_manual_mode_says_the_plan_set_the_values():
    text = full_text(mode="manual")
    assert "From the plan's manual elbencho settings" in text and "The tuner picked" not in text


def test_mount_options_and_per_machine_values():
    text = full_text()
    for opt in ("vers", "proto", "port", "nconnect", "localports", "server:/export", "mount point"):
        assert f"| `{opt}` |" in text, opt
    assert "| `localports` | `(per machine)` |" in text and "demo-client-02 = ib2~ib3" in text
    assert "meaning not confirmed" in text          # port 20049


def test_unknown_parameters_still_get_a_row():
    rows = ch.explain("sudo mount -t nfs -o vers=3,fancyopt=7 10.20.0.1:/v /mnt/x")
    assert ("fancyopt", "7", ch.UNKNOWN) in rows
    rows = ch.explain("elbencho --hostsfile h --port 1 --newflag -r /x")
    assert ("--newflag", "", ch.UNKNOWN) in rows


def test_secrets_are_hidden_in_the_table_too():
    rows = ch.explain("elbencho --s3endpoints http://10.20.0.5 --s3key AKIADEMO --s3secret abc123SECRET -r b/f[1-2]",
                      {"s3": True})
    flat = " ".join(" ".join(r) for r in rows)
    assert "AKIADEMO" not in flat and "abc123SECRET" not in flat and "<hidden>" in flat
    assert "expands [1-N]" in flat


def test_pipes_in_values_do_not_break_the_table():
    t = "\n".join(ch.table([("x", "a|b", "c|d")]))
    assert "a\\|b" in t and "c\\|d" in t and t.count("\n") == 3


def test_fio_options_are_explained():
    rows = ch.explain("mkdir -p '/mnt/x/fio-a' && fio --name=vtb --directory='/mnt/x/fio-a' --direct=1 "
                      "--numjobs=$(nproc) --size=$(( 131072 / $(nproc) ))m --group_reporting --rw=read --bs=1m")
    keys = [r[0] for r in rows]
    for k in ("mkdir -p", "--name", "--directory", "--direct", "--numjobs", "--size", "--group_reporting", "--rw", "--bs"):
        assert k in keys, k
    assert all(r[2] != ch.UNKNOWN for r in rows)
