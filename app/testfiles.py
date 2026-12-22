"""Where the benchmark's test files go on the VAST view (2.1.23, Alex's choice of name).

NFS: <mount point>/benchmark-test-files/<protocol>/ holds the files (f1..fN, and fio-<machine>/ for fio). The
protocol part keeps NFSv3 and NFSv4 apart when both mount the same view, so one never reuses, overwrites or deletes
the other's files. Clean-up deletes only these folders, never the rest of the view.

Before 2.1.23 the files went in <mount point>/vast-bench-<protocol>/. Old runs' recorded commands keep that path, and
clean-up still deletes that folder (only that folder) when it is there.

S3 keeps its object prefix vast-bench-s3/ in the bucket (Alex's change was for the mount point only).
"""
from __future__ import annotations

import shlex

TEST_DIR = "benchmark-test-files"
OLD_DIR = "vast-bench-{proto}"          # before 2.1.23
S3_PREFIX = "vast-bench-s3"             # S3 objects: <bucket>/vast-bench-s3/f1..fN (unchanged)


def root(mp: str) -> str:
    """<mount point>/benchmark-test-files"""
    return f"{mp.rstrip('/')}/{TEST_DIR}"


def data_dir(mp: str, proto: str) -> str:
    """<mount point>/benchmark-test-files/<protocol>: the folder the test files go in."""
    return f"{root(mp)}/{proto}"


def old_dir(mp: str, proto: str) -> str:
    return f"{mp.rstrip('/')}/{OLD_DIR.format(proto=proto)}"


def make_cmd(mp: str, proto: str) -> str:
    """Make the folder and let every user write in it (the elbencho services and fio may run as another user)."""
    r, d = shlex.quote(root(mp)), shlex.quote(data_dir(mp, proto))
    return f"mkdir -p {d} && chmod 0777 {r} {d}"


def owned_dirs(mp: str, proto: str) -> list[str]:
    """Every folder the app's clean-up may delete for this protocol: today's, and the one before 2.1.23."""
    return [data_dir(mp, proto), old_dir(mp, proto)]
