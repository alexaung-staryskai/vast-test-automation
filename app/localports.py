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
    parts = [x for x in opts.split(",") if x]
    n = count(spec) or len(spec.split("~"))
    if n >= 2:          # 2.1.14: at least 16 connections per data port (VAST's two-port examples use nconnect=32)
        want = min(64, NCONNECT_PER_PORT * n)
        i = next((k for k, x in enumerate(parts) if x.startswith("nconnect=")), None)
        if i is None:
            parts.append(f"nconnect={want}")
        elif (_int(parts[i].split("=", 1)[1]) or 0) < want:
            parts[i] = f"nconnect={want}"
    at = next((k for k, x in enumerate(parts) if x.startswith("remoteports=")), len(parts))
    parts.insert(at, f"localports={spec}")
    return {**section, "options": ",".join(parts)}


NCONNECT_PER_PORT = 16


# ---- 2.1.12: found by themselves right before mounting (read-only), unless the machine has ports saved

AUTO: dict[str, str] = {}      # machine name -> the ports found at its last mount ("" when fewer than two were found)


def auto_script(vip: str | None) -> str:
    """The three read-only commands a VAST engineer runs to see a client's data ports, each output marked."""
    v = shlex.quote(vip) if vip else ""
    lines = ['echo "@@LPC|ip -br addr"; ip -br addr 2>&1',
             'echo "@@LPC|ibdev2netdev"; if command -v ibdev2netdev >/dev/null 2>&1; then ibdev2netdev 2>&1; '
             'else echo "(ibdev2netdev is not installed)"; fi']
    if vip:
        lines.append(f'echo "@@LPC|ip route get {vip}"; ip route get {v} 2>&1')
    return "; ".join(lines) + "; true"


def parse_auto(out: str) -> dict:
    """The outputs of auto_script: {sections: {command: text}, addr: [{dev, state, addrs}], ib: {dev: up}, route: {dev, src}}"""
    sections: dict[str, list[str]] = {}
    cur = None
    for line in out.splitlines():
        if line.startswith("@@LPC|"):
            cur = line[6:].strip()
            sections[cur] = []
        elif cur:
            sections[cur].append(line)
    addr, ib, route = [], {}, {}
    for k, body in sections.items():
        if k == "ip -br addr":
            for ln in body:
                f = ln.split()
                if len(f) >= 2:
                    addr.append({"dev": f[0].split("@")[0], "state": f[1].upper(),
                                 "addrs": [a for a in f[2:] if re.fullmatch(r"\d+\.\d+\.\d+\.\d+/\d+", a)]})
        elif k == "ibdev2netdev":
            for ln in body:
                m = re.search(r"==>\s*(\S+)\s*\((\w+)\)", ln)
                if m:
                    ib[m.group(1)] = m.group(2).lower() == "up"
        elif k.startswith("ip route get"):
            m = re.search(r"\bdev\s+(\S+)", " ".join(body))
            s = re.search(r"\bsrc\s+(\S+)", " ".join(body))
            route = {"dev": m.group(1) if m else "", "src": s.group(1) if s else ""}
    return {"sections": {k: "\n".join(v).strip() for k, v in sections.items()}, "addr": addr, "ib": ib, "route": route}


def pick(parsed: dict, vip: str | None, rdma: bool, host: str | None = None,
         names: bool = False) -> tuple[list[str], list[str]]:
    """The data ports to list: interfaces that are UP with an IPv4 address on the same network as the VIPs (when no
    card is on that network, as with a routed data network: the route's card and the cards on its network); for RDMA
    only cards whose RDMA port is Up (ibdev2netdev); never the app's SSH address.
    Returns (addresses, notes for the log). The route's card first."""
    notes: list[str] = []
    try:
        target = ipaddress.IPv4Address(vip) if vip else None
    except ValueError:
        target = None
    up = [a for a in parsed["addr"] if a["state"] in ("UP", "UNKNOWN") and a["addrs"] and a["dev"] != "lo"]
    cand: list[tuple[str, str]] = []                       # (dev, ip)
    for a in up:
        for cidr in a["addrs"]:
            ip = cidr.split("/")[0]
            if host and ip == host:
                continue
            net = ipaddress.IPv4Interface(cidr).network
            if target is not None and target in net:
                cand.append((a["dev"], ip))
    if not cand and parsed["route"].get("dev"):
        rdev = parsed["route"]["dev"]
        rnet = next((ipaddress.IPv4Interface(c).network for a in up if a["dev"] == rdev for c in a["addrs"]), None)
        if rnet is not None:
            notes.append("no card is on the VIPs' own network (routed data network): using the route's card and the "
                         "cards on its network")
            cand = [(a["dev"], c.split("/")[0]) for a in up for c in a["addrs"]
                    if ipaddress.IPv4Interface(c).network == rnet and c.split("/")[0] != host]
    if rdma:
        if parsed["ib"]:
            dropped = [d for d, _ in cand if not parsed["ib"].get(d)]
            if dropped:
                notes.append(f"left out for RDMA (RDMA port not Up): {', '.join(sorted(set(dropped)))}")
            cand = [(d, ip) for d, ip in cand if parsed["ib"].get(d)]
        else:
            notes.append("ibdev2netdev gave nothing, so the RDMA state of the ports could not be checked")
    rdev = parsed["route"].get("dev")
    cand.sort(key=lambda x: x[0] != rdev)
    seen, out = set(), []
    for d, ip in cand:
        if d not in seen:
            seen.add(d)
            out.append(d if names else ip)
    return out, notes


async def detect_for(s, sh, vip: str | None, rdma: bool) -> dict:
    """Run auto_script on one console (read-only) and pick its data ports. sh = vperfcheck._sh-like (s, cmd) -> (rc, out)."""
    rc, out = await sh(s, auto_script(vip), timeout=30)
    parsed = parse_auto(out)
    # RDMA: the interface names (ens3f0np0~ens3f1np1), as in VAST's RDMA examples; TCP: the addresses
    ips, notes = pick(parsed, vip, rdma, s.client.get("host"), names=rdma)
    name = s.client.get("name")
    spec = "~".join(ips) if len(ips) >= 2 else ""
    AUTO[name] = spec
    return {"name": name, "spec": spec, "ports": ips, "notes": notes, "sections": parsed["sections"],
            "route": parsed["route"]}


def detect_log(d: dict) -> str:
    """The three commands and their output, then what was picked, for the console and the run log."""
    lines = [f"$ {k}\n{v}" for k, v in d["sections"].items()]
    lines += [f"note: {n}" for n in d["notes"]]
    lines.append(f"localports={d['spec']} (nconnect at least {NCONNECT_PER_PORT * len(d['ports'])}: "
                 f"{NCONNECT_PER_PORT} per port)" if d["spec"] else
                 f"fewer than two data ports found ({', '.join(d['ports']) or 'none'}): mounting without localports")
    return "\n".join(lines)


# ---- finding a machine's data ports (read-only)

def detect_script(vip: str | None) -> str:
    """Every network card with its state, speed and IPv4 addresses, the card the route to the VIPs uses, the ARP and
    reverse-path settings that localports depends on, and the VAST NFS driver version. Changes nothing."""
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


def arp_notes(sysctl: dict) -> list[str]:
    """localports needs ARP set for the interfaces, on every transport (VAST NFS driver docs, Mount parameters:
    "Usage of localports needs to include ARP configuration of interfaces"): each port answers ARP only for its own
    address. 2.1.11 checked this for TCP only."""
    if sysctl.get("arp_ignore") not in (None, 1) or sysctl.get("arp_announce") not in (None, 2):
        return ["ARP is not set for several ports: set net.ipv4.conf.all.arp_ignore=1 and net.ipv4.conf.all.arp_announce=2 "
                "(sysctl), so each port answers for its own address"]
    return []


def tcp_notes(sysctl: dict) -> list[str]:
    """Over TCP, localports also needs policy-based (source) routing; a strict reverse-path filter can drop replies that
    come back on the other port."""
    if sysctl.get("rp_filter") == 1:
        return ["the strict reverse-path filter (rp_filter=1) can drop replies that come back on the other port: "
                "set net.ipv4.conf.all.rp_filter=2"]
    return []
