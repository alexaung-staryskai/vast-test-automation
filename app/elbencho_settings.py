"""⚙ Configuration → Mount cards (NFSv3: section mount, NFSv4: mount_nfs4) and elbencho cards (NFSv3: elbencho,
NFSv4: elbencho_nfs4, S3: elbencho_s3)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from . import config_store
from . import elbencho_nfs4 as n4
from . import elbencho_s3 as es3

_NFS = ["dir", "threads", "dirs", "files", "file_size", "block_size", "flags", "idle_before_read_seconds", "options",
        "check_mount", "mkdir_command", "write_command", "read_command", "cleanup_command", "delete_command"]
TABS = {
    "mount3": [],                         # the settings this site's mount section has (see fields)
    "mount4": [("mount_nfs4", k) for k in n4.MOUNT] + [("mount_nfs4", "localports")],
    "nfs3": [("elbencho", k) for k in _NFS + ["drop_caches_command"]],
    "nfs4": [("elbencho_nfs4", k) for k in _NFS],
    "s3": [("elbencho_s3", k) for k in es3.DEFAULTS],
}
INT = {"threads": (1, 4096), "dirs": (1, 1000000), "files": (1, 10000000), "idle_before_read_seconds": (0, 86400),
       "read_ahead_kb": (0, 1048576), "port": (1024, 65535), "timeout_seconds": (1, 604800)}
SIZE = {"file_size", "block_size", "object_size"}
DEFAULTS = {"mount_nfs4": n4.MOUNT, "elbencho_nfs4": n4.ELBENCHO, "elbencho_s3": es3.DEFAULTS}


def fields(tab: str, raw: dict) -> list[tuple[str, str]]:
    if tab != "mount3":
        return TABS[tab]
    sec = raw.get("mount") if isinstance(raw.get("mount"), dict) else {}
    out = [("mount", k) for k, v in sec.items() if not isinstance(v, (dict, list, bool)) or k == "localports"]
    return out + ([] if "localports" in sec else [("mount", "localports")])


def view(raw: dict) -> dict:
    """tab -> [{section, key, value, default}] from the file as written (so ${...} and ${env:...} stay references)."""
    out: dict = {}
    for tab in TABS:
        out[tab] = []
        for sec, key in fields(tab, raw):
            cur = raw.get(sec) if isinstance(raw.get(sec), dict) else {}
            if sec == "elbencho" and key not in cur:
                continue                      # an older site's presets don't use this setting
            val = cur.get(key, DEFAULTS.get(sec, {}).get(key))
            out[tab].append({"section": sec, "key": key, "value": "" if val is None else val,
                             "default": DEFAULTS.get(sec, {}).get(key)})
    return out


def check(sec: str, key: str, v: Any) -> Any:
    s = str(v).replace("\r\n", "\n").strip()
    name = f"{sec}.{key}"
    if "\n" in s and not (key.endswith("command") or key == "check_mount"):
        raise ValueError(f"{name}: one line only")
    if s.startswith("${") and s.endswith("}"):
        return s
    if key == "localports":
        if s.lower() not in ("on", "off", ""):
            raise ValueError(f"{name}: on or off")
        return s.lower() or "off"
    if key in INT:
        lo, hi = INT[key]
        if not re.fullmatch(r"\d+", s) or not lo <= int(s) <= hi:
            raise ValueError(f"{name}: a whole number from {lo} to {hi}")
        return int(s)
    if key in SIZE:
        try:
            es3.size_bytes(s)
        except ValueError as e:
            raise ValueError(f"{name}: {e}")
        return s
    if key == "flags":
        if not es3.FLAGS_RE.match(s):
            raise ValueError(f"{name}: only letters, digits and - = . , : are allowed")
        return s
    if key == "mount_point":
        if not re.fullmatch(r"/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)+", s) or ".." in s.split("/"):
            raise ValueError(f"{name}: an absolute path with at least two levels, such as /mnt/vast-nfs4")
        return s
    if sec == "mount" and key == "options":
        if not re.fullmatch(r"[A-Za-z0-9=,._:${}/-]+", s):
            raise ValueError(f"{name}: comma-separated mount options without spaces")
        if re.search(r"(?:^|,)(?:nfs)?vers=4", s):
            raise ValueError(f"{name}: vers=4 belongs in the Mount NFSv4 card")
        return s
    if sec == "mount_nfs4" and key == "options":
        if not re.fullmatch(r"[A-Za-z0-9=,._:${}-]+", s):
            raise ValueError(f"{name}: comma-separated mount options without spaces")
        if not re.search(r"(?:^|,)(?:nfs)?vers=4(?:\.\d)?(?:,|$)", s):
            raise ValueError(f"{name}: must contain vers=4.1 or another vers=4.x")
        return s
    if key == "dir":
        mp = {"elbencho": "${mount.mount_point}/", "elbencho_nfs4": "${mount_nfs4.mount_point}/"}[sec]
        if not s.startswith(mp) or ".." in s.split("/") or not re.fullmatch(r"[A-Za-z0-9._/${}-]+", s):
            raise ValueError(f"{name}: must be a folder under {mp}")
        return s
    if key in ("write_objects", "read_objects"):
        es3.object_count(s)
        return s
    if key == "endpoint":
        if s != "auto" and not es3.ENDPOINT_RE.match(s):
            raise ValueError(f"{name}: auto, or http://10.0.0.[11-18]")
        return s
    if not s:
        raise ValueError(f"{name}: can't be empty")
    return s


def save(path: Path, tab: str, values: dict[str, Any]) -> dict:
    """values: {"section.key": value}. Writes only the values that differ; every other line of the file stays as it is."""
    raw = yaml.safe_load(path.read_text()) or {}
    allowed = {f"{s}.{k}": (s, k) for s, k in fields(tab, raw)}
    changes, errors = [], []
    for name, v in values.items():
        if name not in allowed:
            errors.append(f"Unknown setting {name}")
            continue
        sec, key = allowed[name]
        cur = raw.get(sec) if isinstance(raw.get(sec), dict) else {}
        old = cur.get(key, DEFAULTS.get(sec, {}).get(key))
        if sec == "elbencho" and key not in cur:
            errors.append(f"{name} is not in this site's config")
            continue
        if str(v).replace("\r\n", "\n").strip() == str("" if old is None else old).strip():
            continue
        try:
            changes.append((sec, key, check(sec, key, v)))
        except ValueError as e:
            errors.append(str(e))
    new_mp = {s: v for s, k, v in changes if k == "mount_point"}
    if new_mp:
        v3 = new_mp.get("mount", (raw.get("mount") or {}).get("mount_point"))
        v4 = new_mp.get("mount_nfs4", (raw.get("mount_nfs4") or {}).get("mount_point", n4.MOUNT["mount_point"]))
        if str(v3 or "").rstrip("/") == str(v4 or "").rstrip("/"):
            errors.append("mount_point: NFSv3 and NFSv4 need different mount points")
    if errors:
        return {"ok": False, "errors": errors}
    if not changes:
        return {"ok": True, "backup": None, "changed": 0}
    text = path.read_text()
    for sec, key, val in changes:
        text = _set_line(text, sec, key, val)
    expect = dict(raw)
    for sec in {c[0] for c in changes}:
        expect[sec] = {**(raw.get(sec) if isinstance(raw.get(sec), dict) else {}), **{k: v for s, k, v in changes if s == sec}}
    try:
        ok = yaml.safe_load(text) == expect
    except yaml.YAMLError:
        ok = False
    # an unusual layout (flow mapping, folded value ...): let the round-trip writer do it
    res = config_store.save_text(path, text) if ok else config_store.save_data(path, expect)
    return {**res, "changed": len(changes)}


def _scalar(v: Any) -> str:
    return str(v) if isinstance(v, int) else json.dumps(v, ensure_ascii=False)


def _set_line(text: str, sec: str, key: str, val: Any) -> str:
    m = re.search(rf"^{sec}:[ \t]*(?:#.*)?\n((?:[ \t]+.*\n|[ \t]*\n|#.*\n)*)", text, re.M)
    if not m:
        return text.rstrip("\n") + f"\n\n{sec}:\n  {key}: {_scalar(val)}\n"
    block = m.group(1)
    km = re.search(rf"^(  {key}:)[ \t]+(\"(?:[^\"\\]|\\.)*\"|'(?:[^']|'')*'|[^#\n]*?)([ \t]+#.*)?$", block, re.M)
    if km:
        block2 = block[:km.start()] + f"{km.group(1)} {_scalar(val)}{km.group(3) or ''}" + block[km.end():]
    else:
        block2 = f"  {key}: {_scalar(val)}\n" + block
    return text[:m.start(1)] + block2 + text[m.end(1):]
