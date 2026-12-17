"""Tests for the 2.1.0 changes: network path check (iperf3 + path MTU), RDMA facts, S3 write IOPS clean-up,
settings backups restore, secrets kept out of /api/tenants and the protocols that are on for a site.
Run: .venv/bin/python -m pytest tests/test_v21.py"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

from app import config_store
from app import workbench as wbm

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dev"))
import mock_ssh  # noqa: E402


# ---------------------------------------------------------------- network path check

def test_path_script_reads_only_and_quotes_the_address():
    s = wbm.path_script("192.0.2.10; rm -rf /")
    assert "'192.0.2.10; rm -rf /'" in s
    assert "@@NP|iperf3" in s and "@@NP|tracepath" in s and "@@NP|pmtu" in s
    assert "mount " not in s and "rm -rf /'" not in s.replace("'192.0.2.10; rm -rf /'", "")


def test_path_script_without_address_checks_only_tools():
    s = wbm.path_script(None)
    assert "route get" not in s and "tracepath -n" not in s


def test_parse_path():
    out = "noise\n@@NP|iperf3|1\n@@NP|tracepath|0\n@@NP|mtu|9000\n@@NP|pmtu|1500\n@@NP|bad\n"
    assert wbm.parse_path(out) == {"iperf3": True, "tracepath": False, "mtu": 9000, "pmtu": 1500}


def test_iperf_commands_are_bounded_and_quoted():
    assert "timeout 30" in wbm.iperf_server_cmd(5299) and "-1 -p 5299" in wbm.iperf_server_cmd(5299)
    c = wbm.iperf_client_cmd("198.51.100.7", 5299)
    assert c.startswith("timeout 30 iperf3 -c 198.51.100.7 -p 5299") and "-t 5" in c
    assert "'a b'" in wbm.iperf_client_cmd("a b", 1)


def test_parse_iperf_prefers_the_sum_receiver_line():
    out = ("[  5]   0.00-5.00   sec  10.0 GBytes  17.0 Gbits/sec                  receiver\n"
           "[SUM]   0.00-5.00   sec  50.0 GBytes  85.5 Gbits/sec                  receiver\n")
    assert wbm.parse_iperf(out) == 85.5
    assert wbm.parse_iperf("[  5] 0.00-5.00 sec 1 GBytes 9.4 Gbits/sec receiver") == 9.4
    assert wbm.parse_iperf("iperf3: error - unable to connect") is None


def test_mock_client_answers_the_path_check():
    f = wbm.parse_path(mock_ssh.workbench(wbm.path_script("10.20.0.11")))
    assert f == {"iperf3": True, "tracepath": True, "mtu": 9000, "pmtu": 9000}
    assert 80 <= wbm.parse_iperf(mock_ssh.workbench(wbm.iperf_client_cmd("10.20.0.11", 5299))) <= 90


# ---------------------------------------------------------------- RDMA facts

def test_parse_facts_reads_rdma():
    assert wbm.parse_facts("@@WB|rdma|2|loaded\n")["rdma"] == {"devices": 2, "module": "loaded"}
    assert wbm.parse_facts("@@WB|rdma|0|missing\n")["rdma"] == {"devices": 0, "module": "missing"}


def test_facts_script_asks_about_rdma():
    assert "@@WB|rdma|" in wbm.facts_script(0, [], None, None)


# ---------------------------------------------------------------- S3 write IOPS clean-up

def test_s3small_delete_only_touches_its_own_prefix():
    c = wbm.s3small_delete_cmd("http://198.51.100.1", "demo-bucket", 8)
    assert wbm.S3_SMALL in c and "--nodelerr" in c and "-t 8" in c


# ---------------------------------------------------------------- settings backups

BASE = "vms: {url: 'https://vms.example.com'}\nprovisioning: {steps: []}\nclients: []\ncommand_groups: []\n"


def _cfg(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "config.yaml"
    p.write_text(BASE + text)
    return p


def test_backups_list_newest_first_and_restore_keeps_current(tmp_path):
    p = _cfg(tmp_path, "vars: {tenant_name: demo-one}\n")
    assert config_store.list_backups(p) == []
    assert config_store.save_text(p, BASE + "vars: {tenant_name: demo-two}\n")["ok"]
    backups = config_store.list_backups(p)
    assert len(backups) == 1 and backups[0]["name"].startswith("config-")
    r = config_store.restore_backup(p, backups[0]["name"])
    assert r["ok"], r
    assert yaml.safe_load(p.read_text())["vars"]["tenant_name"] == "demo-one"
    # the file that was current before the restore is itself a backup now
    kept = [yaml.safe_load((tmp_path / "config-backups" / b["name"]).read_text())["vars"]["tenant_name"]
            for b in config_store.list_backups(p)]
    assert "demo-two" in kept and "demo-one" in kept   # two saves in one second keep both copies


def test_restore_refuses_names_outside_the_backups_folder(tmp_path):
    p = _cfg(tmp_path, "vars: {}\n")
    for bad in ("../config.yaml", "/etc/passwd", "other-2026.yaml", ".config-x.yaml", "config-x.txt", ""):
        assert not config_store.restore_backup(p, bad)["ok"], bad
    assert not config_store.restore_backup(p, "config-20260101-000000.yaml")["ok"]   # not there


def test_restore_checks_the_backup_like_a_save(tmp_path):
    p = _cfg(tmp_path, "vars: {}\n")
    bdir = tmp_path / "config-backups"
    bdir.mkdir()
    (bdir / "config-20260101-000000.yaml").write_text("vars: [unclosed\n")
    r = config_store.restore_backup(p, "config-20260101-000000.yaml")
    assert not r["ok"] and r["errors"]
    assert p.read_text() == BASE + "vars: {}\n"


# ---------------------------------------------------------------- app endpoints helpers

def test_public_tenant_strips_saved_secrets():
    from app import main
    t = {"name": "demo", "admin": {"user": "u", "password": "p"}, "s3": {"access_key": "A", "secret_key": "S"}}
    out = main._public_tenant(t)
    assert out == {"name": "demo", "admin": {"user": "u"}, "s3": {"access_key": "A"}}
    assert t["admin"]["password"] == "p" and t["s3"]["secret_key"] == "S"   # the stored record is untouched


def test_site_protocols_follow_the_view_then_the_setting(monkeypatch):
    from app import main
    monkeypatch.setattr(main.state, "provisioner", SimpleNamespace(outputs={"view": {"protocols": ["NFS4", "S3"]}}))
    assert main._site_protocols() == ["nfs4", "s3"]
    monkeypatch.setattr(main.state, "provisioner", SimpleNamespace(outputs={}))
    monkeypatch.setattr(main.state, "vars", {"view_protocols": ["NFS"]})
    assert main._site_protocols() == ["nfs3"]
