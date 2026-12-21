"""VAST NFS driver localports: send one mount's connections out of every data port of a client (2.1.11).

A mount option of the VAST NFS driver (vastnfs), next to remoteports. Its value lists the client's own addresses (or
interface names) that the connections leave from, in the same form as remoteports: ``a~b`` for two addresses,
``a-b`` for a range, mixed ``a-b~c``. Without it, a client sends everything out of the one port its route to the VIPs
uses, so a dual-port client tops out at one port's speed. See vastnfs.vastdata.com, Usage › Mount parameters.

Mount settings keep an on/off switch per NFS mount section (``localports: on``); each machine keeps its own list in
its clients entry (``localports: 10.20.1.11~10.20.2.11``), because the addresses differ per machine. ``apply`` adds
``localports=<the machine's list>`` to that machine's mount options when both are there.
"""
from __future__ import annotations

import ipaddress
import re
import shlex
from typing import Any

MOUNT_SECTIONS = ("mount", "mount_nfs4")
_IFACE = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,14}")


def enabled(section: Any) -> bool:
    """The mount section's switch: on / true / yes / 1."""
    return isinstance(section, dict) and str(section.get("localports", "")).strip().lower() in ("on", "true", "yes", "1")


def _ip(s: str) -> ipaddress.IPv4Address:
    try:
        return ipaddress.IPv4Address(s)
    except ValueError:
        raise ValueError(f"{s} is not an IPv4 address or an interface name")


def parse_spec(spec: str) -> list[str]:
    """'a~b', 'a-b', 'a-b~c' or 'eth0~eth1' -> the list of addresses / interface names it names.
    Raises ValueError with a sentence a newbie can act on."""
    s = str(spec or "").strip()
    if not s:
        return []
    out: list[str] = []
    for part in s.split("~"):
        part = part.strip()
        if not part:
            raise ValueError("an empty entry: separate the ports with one ~, for example 10.20.1.11~10.20.2.11")
        if re.fullmatch(r"\d+\.\d+\.\d+\.\d+-\d+\.\d+\.\d+\.\d+", part):
            a, b = (_ip(x) for x in part.split("-"))
            if int(b) < int(a) or int(b) - int(a) > 63:
                raise ValueError(f"{part}: the range must go up and hold at most 64 addresses")
            out += [str(ipaddress.IPv4Address(i)) for i in range(int(a), int(b) + 1)]
        elif re.fullmatch(r"\d+\.\d+\.\d+\.\d+", part):
            out.append(str(_ip(part)))
        elif _IFACE.fullmatch(part):
            out.append(part)
        else:
            raise ValueError(f"{part}: use the machine's data addresses or interface names, separated by ~")
    if len(set(out)) != len(out):
        raise ValueError("the same port is listed twice")
    return out


def normalize(spec: str) -> str:
    parse_spec(spec)
    return "~".join(p.strip() for p in str(spec or "").strip().split("~")) if str(spec or "").strip() else ""


def count(spec: str) -> int:
    try:
        return len(parse_spec(spec))
    except ValueError:
        return 0


def apply(section: dict, client: Any) -> dict:
    """The mount section with localports=<this machine's ports> added to its options, when the switch is on and the
    machine has ports set. Options that already name localports are left alone."""
    if not enabled(section) or not isinstance(client, dict):
        return section
    spec = str(client.get("localports") or "").strip()
    opts = str(section.get("options") or "")
    if not spec or re.search(r"(?:^|,)localports=", opts):
        return section
    return {**section, "options": opts + ("," if opts else "") + f"localports={spec}"}


# ---- finding a machine's data ports (read-only)

def detect_script(vip: str | None) -> str:
    """Every network card with its state, speed and IPv4 addresses, the card the route to the VIPs uses, the ARP and
    reverse-path settings that localports over TCP depends on, and the VAST NFS driver version. Changes nothing."""
    lines = []
    if vip:
        v = shlex.quote(vip)
        lines.append(f"D=$(ip -o route get {v} 2>/dev/null | sed -n 's/.* dev \\([^ ]*\\).*/\\1/p'); echo \"@@LP|route|$D\"")
    lines.append('for d in /sys/class/net/*; do n=${d##*/}; [ "$n" = lo ] && continue; [ -e "$d/device" ] || [ -e "$d/bonding" ] || continue; '
                 "A=$(ip -o -4 addr show dev \"$n\" 2>/dev/null | awk '{print $4}' | tr '\\n' ' '); "
                 'echo "@@LP|nic|$n|$(cat $d/operstate 2>/dev/null)|$(cat $d/speed 2>/dev/null)|$A"; done')
    lines.append('echo "@@LP|sysctl|$(sysctl -n net.ipv4.conf.all.arp_ignore 2>/dev/null)|$(sysctl -n net.ipv4.conf.all.arp_announce 2>/dev/null)'
                 '|$(sysctl -n net.ipv4.conf.all.rp_filter 2>/dev/null)"')
    lines.append("V=$(dpkg-query -W -f='${Version}\\n' 'vastnfs*' 2>/dev/null | grep -v '^$' | head -1); "
                 "[ -z \"$V\" ] && V=$(rpm -q --qf '%{VERSION}' vastnfs 2>/dev/null | grep -v 'not installed'); echo \"@@LP|vastnfs|$V\"")
    return "\n".join(lines)


def _int(v: str) -> int | None:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def parse_detect(out: str) -> dict:
    f: dict[str, Any] = {"nics": [], "route": "", "sysctl": {}, "vastnfs": ""}
    for line in out.splitlines():
        if not line.startswith("@@LP|"):
            continue
        parts = line.strip().split("|")[1:]
        k, rest = parts[0], parts[1:]
        if k == "nic" and len(rest) >= 3:
            f["nics"].append({"dev": rest[0], "state": rest[1].strip(), "speed": _int(rest[2]),
                              "addrs": [a for a in (rest[3] if len(rest) > 3 else "").split() if a]})
        elif k == "route":
            f["route"] = (rest[0] if rest else "").strip()
        elif k == "sysctl" and len(rest) >= 3:
            f["sysctl"] = {"arp_ignore": _int(rest[0]), "arp_announce": _int(rest[1]), "rp_filter": _int(rest[2])}
        elif k == "vastnfs":
            f["vastnfs"] = "|".join(rest).strip()
    return f


def data_ports(nics: list[dict], route_dev: str | None, host: str | None = None) -> list[dict]:
    """The cards that look like data ports: up, with an IPv4 address, not the one the app's SSH address is on, and at
    least as fast as the card the route to the VIPs uses (25 Gb/s or more when that is unknown). The route's card first.
    A guess the user checks and can change on the screen."""
    rspeed = next((n.get("speed") for n in nics if n.get("dev") == route_dev), None)
    out = []
    for n in nics:
        addrs = n.get("addrs")
        if n.get("state") not in ("up", "unknown") or (addrs is not None and not addrs):
            continue
        if host and any(a.split("/")[0] == host for a in addrs or []):
            continue
        sp = n.get("speed")
        if n.get("dev") != route_dev:
            if rspeed and (not sp or sp < rspeed):
                continue
            if not rspeed and (not sp or sp < 25000):
                continue
        out.append(n)
    out.sort(key=lambda n: n.get("dev") != route_dev)
    return out


def suggest(nics: list[dict], route_dev: str | None, host: str | None = None) -> str:
    ports = data_ports(nics, route_dev, host)
    ips = [(n.get("addrs") or [""])[0].split("/")[0] for n in ports]
    return "~".join(i for i in ips if i) if len(ips) >= 2 and all(ips) else ""


def tcp_notes(sysctl: dict) -> list[str]:
    """What localports over TCP needs from the client's network settings (VAST NFS driver docs): replies to ARP only on
    the card that holds the address, and no strict reverse-path filter. Policy-based (source) routing is the rest."""
    notes = []
    if sysctl.get("arp_ignore") not in (None, 1) or sysctl.get("arp_announce") not in (None, 2):
        notes.append("ARP is not set for several ports on one network: set net.ipv4.conf.all.arp_ignore=1 and "
                     "net.ipv4.conf.all.arp_announce=2 (sysctl), so each port answers for its own address")
    if sysctl.get("rp_filter") == 1:
        notes.append("the strict reverse-path filter (rp_filter=1) can drop replies that come back on the other port: "
                     "set net.ipv4.conf.all.rp_filter=2")
    return notes
