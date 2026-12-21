"""ARP settings for several data ports on one machine (2.1.15): only when the user clicks Set ARP or Remove ARP on
Network and mounts › Data ports, never during a test.

localports needs each port to answer ARP only for its own address: net.ipv4.conf.<all and each data port>.arp_ignore=1
and arp_announce=2. Set ARP first records the machine's current values (once), so Remove ARP puts exactly those back
(0 when nothing was recorded) and deletes the app's /etc/sysctl.d file. The commands run with sudo as a run group, so
they show in the machine's console and in Logs.
"""
from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Any

WANT = {"arp_ignore": 1, "arp_announce": 2}
CONF = "/etc/sysctl.d/90-vast-test-bench-arp.conf"
DEV_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,32}$")


def key(dev: str, k: str) -> str:
    """The sysctl name; a dot inside an interface name (eth0.100) is written as / there."""
    return f"net.ipv4.conf.{dev.replace('.', '/')}.{k}"


def devices(devs: list[str]) -> list[str]:
    return ["all"] + [d for d in dict.fromkeys(devs) if d != "all" and DEV_RE.match(d)]


def read_script(devs: list[str]) -> str:
    """Read-only: the current values, one @@ARP line each."""
    keys = " ".join(shlex.quote(key(d, k)) for d in devices(devs) for k in WANT)
    return f'for k in {keys}; do echo "@@ARP|$k|$(sysctl -n "$k" 2>/dev/null)"; done'


def parse_read(out: str) -> dict[str, int | None]:
    vals: dict[str, int | None] = {}
    for ln in out.splitlines():
        if ln.startswith("@@ARP|"):
            _, k, v = (ln.split("|", 2) + [""])[:3]
            vals[k] = int(v) if v.strip().isdigit() else None
    return vals


def is_set(vals: dict[str, int | None], devs: list[str]) -> bool:
    return all(vals.get(key(d, k)) == v for d in devices(devs) for k, v in WANT.items())


def set_commands(devs: list[str], persist: bool) -> list[str]:
    pairs = [f"{key(d, k)}={v}" for d in devices(devs) for k, v in WANT.items()]
    cmds = ["sysctl -w " + " ".join(pairs)]
    if persist:
        lines = [f"{key(d, k)} = {v}" for d in devices(devs) for k, v in WANT.items()]
        cmds.append(f"printf '%s\\n' {' '.join(shlex.quote(x) for x in ['# VAST Test Bench: ARP for localports'] + lines)}"
                    f" > {CONF}")
    cmds.append("sysctl " + " ".join(key(d, k) for d in devices(devs) for k in WANT))
    return cmds


def remove_commands(devs: list[str], original: dict[str, int | None]) -> list[str]:
    keys = [key(d, k) for d in devices(devs) for k in WANT]
    keys += [k for k in original if k not in keys]          # ports recorded earlier, even if gone from the list now
    pairs = [f"{k}={original.get(k) if original.get(k) is not None else 0}" for k in keys]
    return ["sysctl -w " + " ".join(pairs), f"rm -f {CONF}", "sysctl " + " ".join(keys)]


class Store:
    """The values each machine had before Set ARP: results/.arp-original.json {machine: {sysctl name: value}}."""
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def save(self, data: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=1))
        except OSError:
            pass

    def remember(self, name: str, vals: dict) -> None:
        """Keep the first values seen (a second Set ARP must not record 1 and 2 as the originals)."""
        data = self.load()
        old = data.get(name) or {}
        data[name] = {**vals, **old}
        self.save(data)

    def forget(self, name: str) -> None:
        data = self.load()
        data.pop(name, None)
        self.save(data)
