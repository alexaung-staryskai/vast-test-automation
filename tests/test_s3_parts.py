"""2.1.4: S3 writes keep each object's multipart upload at 10,000 parts or fewer (the S3 limit).

Reported on 2.1.3: 16 objects of 233 GiB written with -b 16m need 14,912 parts each, so elbencho stops before the
S3 dataset write starts and both S3 goals end "not measured"."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app import elbencho_s3 as s3parts
from app import workbench as wbm
from tests.test_tuning import _bench, _facts, _fake_rounds, GB

GiB = 1024 ** 3
MiB = 1024 ** 2
S3 = {"endpoint": "http://192.0.2.[11-18]", "bucket": "demo-bucket", "access": "a", "secret": "s"}


def test_part_rules():
    assert s3parts.part_count(233 * GiB, 16 * MiB) == 14912          # the reported run
    assert s3parts.min_part_block(233 * GiB) == 32 * MiB
    assert s3parts.part_count(233 * GiB, 32 * MiB) <= s3parts.S3_MAX_PARTS
    assert s3parts.fit_block("16m", 233 * GiB) == "32m"
    assert s3parts.fit_block("64m", 233 * GiB) == "64m"             # big enough already: kept
    assert s3parts.fit_block("16m", 64 * GiB) == "16m"               # 4,096 parts: kept
    assert s3parts.fit_block("4m", 2 * 1024 * GiB) == "256m"         # 2 TiB objects
    for size_g in (1, 39, 40, 156, 157, 233, 1000, 5000):
        b = s3parts.size_bytes(s3parts.fit_block("4m", size_g * GiB))
        assert s3parts.part_count(size_g * GiB, b) <= s3parts.S3_MAX_PARTS
        assert b == 4 * MiB or s3parts.part_count(size_g * GiB, b // 2) > s3parts.S3_MAX_PARTS   # the smallest that fits


def _s3_bench():
    wb = _bench(facts={"c1": _facts(mem=512 * GB, nproc=32), "c2": _facts(mem=512 * GB, nproc=32)})
    wb.settings["protocols"]["s3"]["enabled"] = True
    return wb


def test_dataset_write_command_fits_and_never_skips_the_check():
    wb = _s3_bench()
    ds = {"files": 16, "size_g": 233, "bytes": 16 * 233 * GiB}
    cfg = wb._start_cfg("s3", "write_tp")
    assert cfg["block"] == "16m"
    for area in ("dataset", "write_tp"):
        cmd, shown = wb._cmd("s3", area, cfg, ds, None if area == "dataset" else 60, S3)
        assert "-b 32m" in cmd and "-s 233g" in cmd and "-b 32m" in shown
        assert "s3nompcheck" not in cmd
    # reads are ranged GETs: no part limit, the tuned block size stays
    cmd, _ = wb._cmd("s3", "read_tp", cfg, ds, 60, S3)
    assert "-b 16m" in cmd and " -r " in cmd
    # small objects that fit keep the block size
    small = {"files": 16, "size_g": 64, "bytes": 16 * 64 * GiB}
    assert "-b 16m" in wb._cmd("s3", "dataset", cfg, small, None, S3)[0]
    # NFS is untouched
    assert "-b 1m" in wb._cmd("nfs3", "write_tp", wb._start_cfg("nfs3", "write_tp"), ds, 60, None)[0]


def test_write_tuning_skips_block_sizes_too_small_for_the_objects():
    wb = _s3_bench()
    seen = []

    def perf(area, cfg):
        seen.append(cfg["block"])
        return 10.0 * (1.2 if cfg["block"] == "4m" else 1.0)     # 4m would "win" if it were tried
    _fake_rounds(wb, perf)
    ds = {"files": 16, "size_g": 233, "bytes": 16 * 233 * GiB}
    seed = {"n": 1, "value": 10.0, "gbs": 10.0, "iops": 0, "cfg": dict(wb._start_cfg("s3", "write_tp")),
            "command": "", "limit": "", "run_id": "r0"}
    asyncio.run(wb._tune_area("s3", "write_tp", [SimpleNamespace()], ds, wb._deadline(20 * 60), S3, seed=seed))
    assert "4m" not in seen and "16m" not in seen                 # 16m (the seed's) is raised to 32m
    assert set(seen) <= {"32m", "64m"}
    kept = wb.results["s3"]["write_tp"]["kept"]["cfg"]["block"]
    assert s3parts.part_count(233 * GiB, s3parts.size_bytes(kept)) <= s3parts.S3_MAX_PARTS
    assert any("block size 4m: skipped" in e["msg"] for e in wb.events)


def test_read_tuning_still_tries_small_blocks():
    wb = _s3_bench()
    seen = []
    _fake_rounds(wb, lambda area, cfg: seen.append(cfg["block"]) or 10.0)
    ds = {"files": 16, "size_g": 233, "bytes": 16 * 233 * GiB}
    asyncio.run(wb._tune_area("s3", "read_tp", [SimpleNamespace()], ds, wb._deadline(20 * 60), S3))
    assert "16m" in seen and "4m" in seen


def test_environment_check_says_which_part_size_s3_uses():
    note = wbm.s3_parts_note(16, 233, "16m")
    assert "14,912" not in note and "32m" in note and "10,000" in note and "7,456" in note
    assert "4,096 parts of 16m" in wbm.s3_parts_note(16, 64, "16m")
    assert wbm.dataset_layout(16 * 233 * GiB, 2) == (16, 233)
    assert wbm.dataset_layout(100 * GiB, 4) == (32, 4)


def test_s3_preset_warns_before_the_run():
    v = {**s3parts.DEFAULTS, "bucket": "demo-bucket", "endpoint": "http://192.0.2.[11-18]", "objects": "file[1-16]",
         "object_size": "233g", "block_size": "16m"}
    w = s3parts.plan("write", v, ["c1", "c2"], None)["warnings"]
    assert any("14,912 parts" in x and "32m or more" in x for x in w)
    assert not any("parts S3 allows" in x for x in s3parts.plan("read", v, ["c1", "c2"], None)["warnings"])
    assert not any("parts S3 allows" in x for x in s3parts.plan("write", s3parts.DEFAULTS | {
        "bucket": "demo-bucket", "endpoint": "http://192.0.2.[11-18]", "objects": "file[1-16]"}, ["c1", "c2"], None)["warnings"])


def test_mock_elbencho_refuses_too_many_parts_like_the_real_one():
    from dev import mock_ssh
    assert mock_ssh.s3_parts_error("elbencho -w -t 64 -b 16m -s 233g --s3endpoints 'http://192.0.2.[11-18]' b/f[1-16]")
    assert not mock_ssh.s3_parts_error("elbencho -w -t 64 -b 32m -s 233g --s3endpoints 'http://192.0.2.[11-18]' b/f[1-16]")
    assert not mock_ssh.s3_parts_error("elbencho -r -t 64 -b 16m -s 233g --s3endpoints 'http://192.0.2.[11-18]' b/f[1-16]")
    assert not mock_ssh.s3_parts_error("elbencho -w -t 64 -b 16m -s 233g /mnt/x/f1")



def test_plan_advice_explains_the_part_limit_for_s3_plans():
    from app import advisor
    ids = lambda goals: {a["id"] for a in advisor.advise({"tool": "elbencho", "goals": goals, "clients": ["c1", "c2"]})}  # noqa: E731
    assert "s3-parts" in ids([{"protocol": "s3", "area": "write_tp", "target": 12, "minutes": 10}])
    assert "s3-parts" not in ids([{"protocol": "nfs3", "area": "write_tp", "target": 12, "minutes": 10}])
