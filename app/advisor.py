"""Tuning advisor: VAST testing best practices turned into suggestions, each with a plain reason and its source.

Built by the council (Developer, VAST Storage Engineer, Benchmark Tester) from the research in
docs/v2/vast-testing-best-practices.md. Every rule here names the page it comes from; a rule we could not confirm
at a primary source says so ("unverified"), so a tester can judge how far to trust it.

advise(ctx) -> list of advice items:
  {"id", "level": "change" | "warn" | "ok" | "info", "area": "mount" | "load" | "dataset" | "network" | "cluster" |
   "s3" | "fio" | "report", "title", "current", "suggested", "reason", "sources": [{"key", "url"}], "unverified"?,
   "apply"?: {"path": "protocols.nfs3.nconnect", "value": 8}}

ctx (every key optional; the more the check found, the more specific the advice):
  tool: "elbencho" | "fio"; goals: [{protocol, area, target, minutes}]; round_seconds;
  facts: {client: {nproc, mem, vastnfs, route: {speed (Mb/s), mtu}}}; cluster: {hw: {cnodes, dboxes, eboxes}, qos};
  mount_opts: {nfs3: "...", nfs4: "..."}; read_ahead_kb: {nfs3: 16384}; vip_count; s3_endpoint; clients (count)
"""
from __future__ import annotations

import math
import re
from typing import Any

from . import localports as lpm

SOURCES = {
    "BENCH": "https://docs.vastdata.com/docs/how-to-guide-for-benchmarking-vast-data",
    "FIO": "https://docs.vastdata.com/docs/how-to-benchmark-vast-data-with-fio",
    "S3": "https://docs.vastdata.com/docs/s3-benchmarking-using-elbencho",
    "VPC": "https://docs.vastdata.com/docs/vperfcheck-automated-performance-testing",
    "TRBL": "https://docs.vastdata.com/docs/vast-nfs-performance-troubleshooting-guide",
    "MP": "https://docs.vastdata.com/docs/7-vast-client-nfs-multipathing",
    "MNT": "https://vastnfs.vastdata.com/docs/4.5/usage/mount-params.html",
    "RA": "https://docs.vastdata.com/docs/vast-quick-nfs-read-ahead-tuning",
    "QOS": "https://docs.vastdata.com/docs/4-qos-best-practices",
    "LB": "https://docs.vastdata.com/docs/best-practice-on-load-balancing-cnodes",
    "ELB": "https://github.com/breuner/elbencho",
    "FIODOC": "https://fio.readthedocs.io/en/latest/fio_doc.html",
    "NFS5": "https://www.man7.org/linux/man-pages/man5/nfs.5.html",
    "ESNET": "https://fasterdata.es.net/host-tuning/linux/100g-tuning/100g-benchmarking",
}
SINGLE_TCP_GBS = 2.5          # one TCP connection carries about 2.5 GB/s [BENCH]
KERNEL_NCONNECT_MAX = 16      # the in-box Linux NFS client [NFS5]
VASTNFS_NCONNECT_MAX = 64     # the VAST NFS driver [BENCH]
MIN_RUN_S = 60                # vperfcheck sizes its runs to last at least 60 s [VPC]
DATA_PER_DBOX = 4 * 10**12    # write ~4 TB per DBox before read tests so reads come from the SSDs [BENCH][S3]
DATASET_MAX_MIN = 30          # the tuner spends at most this long writing the read dataset (our choice)
S3_GBS_PER_CNODE = 10         # plan on about 10 GB/s of S3 per CNode [S3]
IMPROVE_PCT = 3               # the tuner keeps a change only when it is at least 3 % better
CONFIRM_ROUNDS = 2            # extra rounds at the kept settings: the steady figure is the median of 3
EXTRA_CONFIRM = 2             # 2.1.17: more rounds at the kept settings when those rounds disagree (over 10 %)
ROUND_OVERHEAD_S = 10         # start-up and result collection per round (our estimate)
# rounds a goal needs: baseline, 1-3 thread steps, 1-3 queue-depth steps, (3 block sizes), 2 confirmations
MIN_ROUNDS = {"tp": 10, "iops": 7}
QOS_BAND = (0.90, 1.05)       # a figure within this share of a QoS cap is "limited by QoS"
MEM_SHARE = 0.25              # threads x queue depth x block size must stay under this share of client memory
AREA_NAMES = {"read_tp": "read throughput", "write_tp": "write throughput", "read_iops": "read IOPS",
              "write_iops": "write IOPS"}


# ---------------------------------------------------------------- shared rules (advisor, workbench and tests)

def nconnect_cap(vastnfs: bool) -> int:
    return VASTNFS_NCONNECT_MAX if vastnfs else KERNEL_NCONNECT_MAX


def nconnect_for(nic_gbit: float | None, vastnfs: bool, rdma: bool = False) -> tuple[int, str]:
    """The one nconnect rule. TCP: about 8 per 100 Gb (4 at 40 Gb or less, 16 at 200 Gb, 32 at 400 Gb) [MP];
    RDMA: 2 per 100 Gb, at least 8 [MP]. Never above the client's maximum: 16 for the Linux NFS client [NFS5],
    64 for the VAST NFS driver [BENCH]."""
    cap = nconnect_cap(vastnfs)
    if not nic_gbit:
        return 8, "the clients' NIC speed is unknown, and 8 is VAST's starting point for a 100 Gb client"
    if rdma:
        n = max(8, math.ceil(nic_gbit / 100) * 2)
        why = f"RDMA needs about 2 connections per 100 Gb and at least 8 for load balancing ({nic_gbit:g} Gb NIC)"
    else:
        n = 4 if nic_gbit <= 40 else 8 * math.ceil(nic_gbit / 100)
        why = (f"one TCP connection carries about {SINGLE_TCP_GBS:g} GB/s, so a {nic_gbit:g} Gb NIC "
               f"(about {nic_gbit / 8:g} GB/s) needs about {n} connections (8 per 100 Gb)")
    if n > cap:
        why += f"; {cap} is the {'VAST NFS driver' if vastnfs else 'Linux NFS client'}'s maximum"
        n = cap
    return n, why


def nconnect_verdict(cur: int, nic_gbit: float | None, vastnfs: bool, rdma: bool = False,
                     driver_known: bool = True) -> tuple[str, int, str]:
    """(level, suggested value, reason) for a mount's current nconnect. A value above the client's maximum is
    never "enough": the mount fails or the option is cut."""
    want, why = nconnect_for(nic_gbit, vastnfs, rdma)
    cap = nconnect_cap(vastnfs)
    if cur > cap:
        if not driver_known and cur <= VASTNFS_NCONNECT_MAX:
            return ("warn", KERNEL_NCONNECT_MAX,
                    f"nconnect={cur} needs the VAST NFS driver (the Linux NFS client allows at most "
                    f"{KERNEL_NCONNECT_MAX}); run the environment check to see which clients have it")
        return ("change", cap, f"nconnect={cur} is above the {'VAST NFS driver' if vastnfs else 'Linux NFS client'}'s "
                               f"maximum of {cap}, so the mount fails; {why}")
    if cur < want:
        return "change", want, why
    return "ok", cur, why


def rounds_for(minutes: float | None, round_seconds: float | None) -> int:
    """How many tuning rounds a goal's minutes buy (cool-downs are not counted: their clock stops)."""
    if not minutes:
        return 0
    rs = float(round_seconds or MIN_RUN_S)
    return int(float(minutes) * 60 // (rs + ROUND_OVERHEAD_S))


def min_minutes(area: str, round_seconds: float | None) -> int:
    """The shortest goal that still gets the rounds it needs (MIN_ROUNDS) at this round length."""
    rs = float(round_seconds or MIN_RUN_S)
    need = MIN_ROUNDS["tp" if str(area).endswith("_tp") else "iops"]
    return int(math.ceil(need * (rs + ROUND_OVERHEAD_S) / 60))


def qos_limited(value: float | None, cap: float | None) -> bool:
    """Only a figure close to the cap is limited by it; far below, something else limits it, and far above, the
    policy does not seem to apply to this traffic."""
    if not value or not cap:
        return False
    return QOS_BAND[0] * cap <= value <= QOS_BAND[1] * cap


def dataset_plan(mem_total: float | None, dboxes: int | None, n_clients: int, write_gbs: float | None,
                 quota_free: float | None = None, n_protos: int = 1) -> dict:
    """The one read-dataset rule (bytes per protocol), independent of goal minutes and of which goals run.
    target: the larger of about 4 TB per DBox [BENCH][S3] and twice the clients' memory (at least 64 GB per client).
    floor: twice the clients' memory (at least 64 GB per client): never written smaller, except when the quota
    can't hold it. When writing the target would take longer than DATASET_MAX_MIN at the realistic write speed, the
    tuner writes what that time allows (never below the floor) and says so plainly."""
    n = max(1, int(n_clients or 1))
    floor = max(2 * float(mem_total or 0), 64 * 10**9 * n)
    target = max(floor, DATA_PER_DBOX * int(dboxes or 0))
    speed = float(write_gbs or 5)          # GB/s; 5 when unknown
    size, capped, notes = target, None, []
    time_cap = speed * 1e9 * DATASET_MAX_MIN * 60
    if size > time_cap:
        size = max(floor, time_cap)
        if size < target:
            capped = "time"
            notes.append(f"VAST asks for about {target / 10**12:,.1f} TB (4 TB per DBox) so reads come from the SSDs. "
                         f"Writing that at about {speed:g} GB/s takes about {target / speed / 1e9 / 60:,.0f} min, so "
                         f"the tuner writes {size / 10**12:,.2f} TB (about {DATASET_MAX_MIN} min). Reads may partly "
                         "come from the cluster's write buffer (SCM) instead of the SSDs, so read figures are not "
                         "the drives' figures")
    if quota_free:
        room = float(quota_free) * 0.8 / max(1, n_protos)
        if size > room:
            size, capped = room, "quota"
            notes.append(f"The test area's quota leaves room for {room / 10**9:,.0f} GB per protocol, less than the "
                         f"{target / 10**9:,.0f} GB the read dataset should be. Reads may partly be served from a "
                         "cache, so read figures may be too high or too low; raise the quota (Test area) for a full test")
    return {"bytes": int(size), "target": int(target), "floor": int(floor), "capped_by": capped,
            "write_min": round(size / speed / 1e9 / 60, 1), "warning": " ".join(notes)}


def block_bytes(block: str) -> int:
    m = re.match(r"^(\d+)([kmg]?)$", str(block).strip().lower())
    if not m:
        return 0
    return int(m.group(1)) * {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}[m.group(2)]


def io_memory(cfg: dict) -> int:
    """Bytes of I/O buffers one client holds: threads x queue depth x block size."""
    return int(cfg.get("threads") or 1) * int(cfg.get("iodepth") or 1) * block_bytes(cfg.get("block") or "1m")


def fits_memory(cfg: dict, client_mem: float | None) -> bool:
    """True when the round's buffers stay under MEM_SHARE of the client's memory (unknown memory: True)."""
    return not client_mem or io_memory(cfg) <= MEM_SHARE * float(client_mem)


def _src(*keys: str) -> list[dict]:
    return [{"key": k, "url": SOURCES[k]} for k in keys]


def _item(id: str, level: str, area: str, title: str, reason: str, sources: list[str], current: Any = None,
          suggested: Any = None, apply: dict | None = None, unverified: bool = False) -> dict:
    out = {"id": id, "level": level, "area": area, "title": title, "reason": reason, "sources": _src(*sources)}
    if current is not None:
        out["current"] = current
    if suggested is not None:
        out["suggested"] = suggested
    if apply:
        out["apply"] = apply
    if unverified:
        out["unverified"] = True
    return out


def _facts_for(ctx: dict) -> tuple[dict, list[str], bool]:
    """The check's facts for the plan's own clients only. Returns (facts, plan clients the check did not cover,
    whether the facts are usable). Facts from a check of other clients are never used for this plan."""
    facts = ctx.get("facts") or {}
    names = ctx.get("client_names")
    if names is None and isinstance(ctx.get("clients"), (list, tuple)):
        names = ctx.get("clients")
    if not names:
        return facts, [], bool(facts)
    names = [str(n) for n in names]
    mine = {n: facts[n] for n in names if n in facts}
    missing = [n for n in names if n not in facts]
    return (mine, missing, True) if mine and not missing else ({}, missing if facts else [], False)


def advise(ctx: dict) -> list[dict]:
    out: list[dict] = []
    tool = ctx.get("tool") or "elbencho"
    fio = tool == "fio"
    goals = [g for g in ctx.get("goals") or [] if isinstance(g, dict)]
    protos = sorted({g.get("protocol") for g in goals if g.get("protocol")}) or ["nfs3"]
    areas = {g.get("area") for g in goals}
    facts, not_checked, checked = _facts_for(ctx)
    cluster = ctx.get("cluster") or {}
    hw = cluster.get("hw") or {}
    cnodes = hw.get("cnodes") or hw.get("eboxes") or cluster.get("cnodes")
    dboxes = hw.get("dboxes") or hw.get("eboxes") or cluster.get("dboxes")
    nclients = len(facts) or (len(ctx["clients"]) if isinstance(ctx.get("clients"), (list, tuple))
                              else int(ctx.get("clients") or 0))
    speeds = [(f.get("route") or {}).get("speed") for f in facts.values()]
    known = [s for s in speeds if s]
    nic_gbit = min(known) / 1000 if known else None
    vast = bool(facts) and all(f.get("vastnfs") for f in facts.values())
    vast_known = bool(facts)
    mount_opts = ctx.get("mount_opts") or {}
    # both tools mount with the plan's settings (the plan runner mounts fio goals the way the workbench does)
    mounted = " (fio mounts with the plan's settings too)" if fio else ""

    if not checked:
        who = f" ({', '.join(not_checked)})" if not_checked else ""
        first = ("The last environment check did not cover this plan's clients" + who) if ctx.get("facts") \
            else "No environment check has run for this plan's clients yet"
        out.append(_item("env-check", "warn", "network", "Run a fresh environment check for this plan's clients",
                         f"{first}, so this advice can't use their NIC speed, memory, CPU cores or NFS driver. Run the "
                         "plan's environment check, then look at the suggestions again", ["BENCH"]))

    # ---- network first: storage cannot beat the network
    out.append(_item("network-check", "info", "network", "Check the network before the first run",
                     "Run iperf3 -P 8 -t 60 from each client to a CNode VIP; if it gives less than 90 % of the line "
                     "rate, fix the network first, because no storage setting can beat it",
                     ["BENCH", "ESNET"]))
    mtus = {(f.get("route") or {}).get("mtu") for f in facts.values()} - {None, ""}
    if mtus and all(str(m) == "1500" for m in mtus):
        out.append(_item("mtu", "info", "network", "Jumbo frames are off", "MTU 1500 costs about 4 % of the throughput "
                         "against MTU 9000 on TCP; only change it if the whole path (switches, CNodes) supports 9000",
                         ["ESNET"], current="1500", suggested="9000 end to end", unverified=True))

    # ---- NFS mounts
    for p in [x for x in protos if x in ("nfs3", "nfs4")]:
        opts = str(mount_opts.get(p) or "")
        rdma = "proto=rdma" in opts
        m = re.search(r"nconnect=(\d+)", opts)
        cur = int(m.group(1)) if m else 1
        level, want, why = nconnect_verdict(cur, nic_gbit, vast, rdma, driver_known=vast_known)
        name = "NFSv3" if p == "nfs3" else "NFSv4"
        if level == "ok":
            out.append(_item(f"{p}-nconnect", "ok", "mount", f"{name}: nconnect={cur} is enough", why, ["MP", "BENCH"]))
        else:
            title = (f"{name}: fewer connections per mount" if want < cur else f"{name}: more connections per mount")
            out.append(_item(f"{p}-nconnect", level, "mount", title, why + mounted, ["MP", "BENCH", "NFS5"],
                             current=f"nconnect={cur}", suggested=f"nconnect={want}",
                             apply={"path": f"protocols.{p}.nconnect", "value": want} if level == "change" else None))
        if not vast_known and not re.search(r"remoteports|spread_", opts):
            out.append(_item(f"{p}-multipath", "info", "mount", f"{name}: spread each mount over every CNode",
                             "With the VAST NFS driver, remoteports= sends one mount's connections to every VIP; without "
                             "it, a mount talks to one VIP, so one CNode. The environment check finds out which clients "
                             "have the driver", ["MP", "LB"]))
        elif vast and not re.search(r"remoteports", opts):
            text = "remoteports=<the tenant VIP range>" + (",spread_reads,spread_writes" if p == "nfs3" else "")
            reason = ("Every client has the VAST NFS driver, and remoteports= lets one mount use every CNode instead "
                      "of the one behind a single VIP" + ("; spread_reads and spread_writes let the I/O of one file "
                                                          "use every connection" if p == "nfs3" else ""))
            out.append(_item(f"{p}-multipath", "change", "mount", f"{name}: spread each mount over every CNode",
                             reason + mounted, ["MP", "MNT", "LB"], suggested=text,
                             apply={"path": f"protocols.{p}.spread", "value": True}))
        elif vast_known and not vast and cnodes and nclients < cnodes:
            out.append(_item(f"{p}-clients", "warn", "mount", f"{name}: fewer clients than CNodes",
                             f"Without the VAST NFS driver each mount reaches one CNode, so {nclients} client(s) can use at "
                             f"most {nclients} of the {cnodes} CNodes. Install vastnfs (Machines and software), or add "
                             "clients", ["FIO", "LB"]))
        lp_on = bool((ctx.get("localports") or {}).get(p))
        dual = [n for n, f in facts.items() if len(lpm.data_ports(f.get("nics") or [], (f.get("route") or {}).get("dev"))) >= 2]
        if not lp_on and vast and facts and len(dual) == len(facts):
            sp = max(((f.get("route") or {}).get("speed") or 0) for f in facts.values())
            one = f"about {sp / 8 / 1000 * 0.9:,.0f} GB/s" if sp else "one port's speed"
            out.append(_item(f"{p}-localports", "change", "mount", f"{name}: use every data port of each machine",
                             f"Every machine has two or more data ports, but without localports a mount sends everything out "
                             f"of the one port its route uses, so each machine stops at {one}. localports= lists the "
                             "machine's data addresses, so the connections leave from all of them and a machine can reach "
                             "close to twice that; the machines also need ARP set for several ports"
                             + ("" if "proto=rdma" in opts else ", and over TCP source-based routing") + mounted,
                             ["MP", "MNT"], suggested="localports on: each machine's data ports are found when it mounts"))
        elif lp_on and vast_known and not vast:
            out.append(_item(f"{p}-localports", "warn", "mount", f"{name}: localports needs the VAST NFS driver",
                             "localports is on, but not every machine has the VAST NFS driver; the stock NFS client "
                             "rejects the option and the mount fails", ["MP"]))
        if p == "nfs3" and vast and re.search(r"remoteports", opts) and "spread_reads" not in opts:
            text = "spread_reads,spread_writes"
            reason = ("Without spread_reads and spread_writes, all I/O to one file goes to one CNode; the large shared "
                      "files in a throughput test then load only a few CNodes")
            out.append(_item("nfs3-spread", "change", "mount", "NFSv3: spread reads and writes of one file",
                             reason + " (the plan's spread setting adds them to the mount options; to measure the "
                             "difference, tick Compare with and without spread_reads and spread_writes in the plan's "
                             "elbencho settings)" + mounted,
                             ["FIO", "BENCH"], suggested=text, apply={"path": "protocols.nfs3.spread", "value": True}))
        if p == "nfs4" and "spread_" in opts:
            out.append(_item("nfs4-spread", "warn", "mount", "NFSv4: spread_reads/spread_writes do nothing",
                             "These options only work on NFSv3; remove them from the NFSv4 mount to avoid confusion",
                             ["BENCH"]))
        if rdma:
            out.append(_item(f"{p}-rdma", "info", "mount", f"{name}: try TCP first",
                             "RDMA can hang on a network that is not lossless; get a TCP baseline first, then compare",
                             ["BENCH"]))
    if protos == ["nfs4"]:
        out.append(_item("nfs-version", "info", "mount", "Consider NFSv3 for the baseline",
                         "VAST reports NFSv3 as the faster protocol; use NFSv4.1 when the customer needs it", ["BENCH"]))
    if "read_tp" in areas and not fio:
        for p in [x for x in protos if x in ("nfs3", "nfs4")]:
            ra = (ctx.get("read_ahead_kb") or {}).get(p)
            if ra is not None and int(ra) < 4096:
                out.append(_item(f"{p}-readahead", "change", "mount", "Raise read-ahead for buffered reads",
                                 "Linux's default 128 KB read-ahead throttles sequential buffered reads; VAST suggests "
                                 "4096 KB (the direct I/O rounds, which give the goal's figure, do not use it)", ["RA"],
                                 current=f"{ra} KB", suggested="4096 KB",
                                 apply={"path": f"protocols.{p}.read_ahead_kb", "value": 4096}))

    # ---- load: concurrency is the top cause of poor results
    cores = min([f.get("nproc") or 0 for f in facts.values()] or [0]) or None
    rs = ctx.get("round_seconds")
    if fio:
        out.append(_item("fio-flags", "info", "fio", "fio settings used for every goal",
                         "direct=1 (no client cache), ioengine=libaio, iodepth=16, numjobs = CPU cores, 1 MiB blocks "
                         "for throughput and 4 KiB random for IOPS; each goal is one timed run for its minutes, with a "
                         "10 s ramp that is not counted", ["FIO", "FIODOC"],
                         suggested=f"numjobs={cores or 'nproc'} iodepth=16 direct=1"))
        out.append(_item("fio-repeat", "info", "report", "fio measures each goal once",
                         "fio runs the same fixed settings for the goal's whole time, so there is no spread to show; "
                         "run the plan again to check that the figure repeats", ["FIO"]))
        short = [g for g in goals if g.get("minutes") and float(g["minutes"]) < 2]
        if short:
            out.append(_item("goal-time", "warn", "load", "Give each fio goal at least 2 minutes",
                             "A longer run evens out start-up and the QoS burst, so the figure is steady state",
                             ["VPC", "FIO"],
                             current=", ".join(f"{AREA_NAMES.get(g.get('area'), g.get('area'))} {g['minutes']} min"
                                               for g in short), suggested="2 min"))
    else:
        out.append(_item("load", "info", "load", "Enough parallel I/O per client",
                         f"Low concurrency is the most common cause of poor results: the tuner starts at threads "
                         f"tied to the CPU cores{f' ({cores})' if cores else ''} and doubles threads and queue depth "
                         f"while each step is at least {IMPROVE_PCT} % better", ["BENCH", "ELB"]))
        out.append(_item("direct", "ok", "load", "Direct I/O for every goal figure",
                         "--direct bypasses the client's page cache, so the figure is the storage, not the client's "
                         "memory; the read-throughput area may try one buffered round, shown apart and never used as "
                         "the goal's figure", ["BENCH"]))
        out.append(_item("block-order", "ok", "load", "Areas and block sizes in VAST's order",
                         "Small writes fragment the files that later rounds read, so the tuner runs write throughput, "
                         "read throughput, read IOPS, then write IOPS, and tries large block sizes first", ["FIO"]))
        if rs and int(rs) < MIN_RUN_S:
            out.append(_item("round-length", "change", "load", "Make each round at least 60 seconds",
                             "Shorter rounds measure the start-up and the QoS burst, not steady state; vperfcheck sizes "
                             "its runs to last at least 60 s", ["VPC"], current=f"{rs} s", suggested="60 s",
                             apply={"path": "round_seconds", "value": 60}))
        short = []
        for g in goals:
            if not g.get("minutes"):
                continue
            need = min_minutes(g.get("area"), rs)
            if float(g["minutes"]) < need:
                short.append(f"{AREA_NAMES.get(g.get('area'), g.get('area'))}: {g['minutes']} min buys about "
                             f"{rounds_for(g['minutes'], rs)} round(s), needs {need} min")
        if short:
            out.append(_item("goal-time", "warn", "load", "Give each goal enough minutes for its rounds",
                             f"A throughput goal needs about {MIN_ROUNDS['tp']} rounds and an IOPS goal about "
                             f"{MIN_ROUNDS['iops']}: a baseline, steps of threads and queue depth (and block size for "
                             f"throughput), then {CONFIRM_ROUNDS} more rounds at the best settings so the figure is the "
                             f"median of 3. With {rs or MIN_RUN_S} s rounds that is about "
                             f"{min_minutes('read_tp', rs)} min for throughput and {min_minutes('read_iops', rs)} min "
                             "for IOPS", ["VPC", "BENCH"], current="; ".join(short)))

    # ---- dataset: reads must come from the drives, not a cache
    if areas & {"read_tp", "read_iops"}:
        mem = sum(f.get("mem") or 0 for f in facts.values())
        if fio:
            need = f" ({dboxes * DATA_PER_DBOX / 10**12:g} TB)" if dboxes else ""
            out.append(_item("dataset", "info", "dataset", "fio reads the files it lays down first",
                             f"fio writes its read data in full before the first read goal. VAST asks for about 4 TB "
                             f"per DBox{need} written before read tests so reads come from the SSDs; when fio's data is "
                             "smaller, reads may partly come from the cluster's write buffer (SCM), so the read figures "
                             "are not the drives' figures", ["BENCH", "S3", "FIO"]))
        else:
            ds = cluster.get("dataset") or (dataset_plan(mem, dboxes, nclients, None) if (mem or dboxes) else None)
            if ds:
                tb = ds["target"] / 10**12
                text = (f"VAST asks for about 4 TB per DBox{f' ({dboxes} DBox(es))' if dboxes else ''} written "
                        f"before any read, and the tuner wants at least twice the clients' memory: {tb:,.2f} TB per "
                        "protocol. The tuner writes it in full once, before the first read round; the goal minutes "
                        "never shrink it")
                if ds.get("warning"):
                    text += ". " + ds["warning"]
                out.append(_item("dataset", "warn" if ds.get("capped_by") else "info", "dataset",
                                 "Write enough data before reading", text, ["BENCH", "S3"],
                                 suggested=f"{tb:,.2f} TB", current=f"{ds['bytes'] / 10**12:,.2f} TB"
                                 if ds.get("capped_by") else None))
        if mem and not fio:
            out.append(_item("dataset-cache", "info", "dataset", "Dataset larger than the clients' memory",
                             f"At least twice the clients' total memory ({2 * mem / 10**9:,.0f} GB); the tuner tries a "
                             "buffered read round only when the dataset is that large", ["BENCH"], unverified=True))

    # ---- cluster
    qos = cluster.get("qos") or {}
    if qos:
        out.append(_item("qos", "warn", "cluster", "The view has a QoS policy",
                         "A QoS limit caps the figures and its burst credit can inflate the first round after a pause; "
                         "remove the policy from the test view for benchmarking, or report the figures against its "
                         "Max and Burst", ["QOS"]))
    out.append(_item("vperfcheck", "info", "cluster", "Run vperfcheck as the plan's health step",
                     "VAST's own check shows what the cluster can do from these clients, so a low elbencho or fio "
                     "figure can be told apart from a cluster problem", ["VPC"]))

    # ---- S3
    if "s3" in protos:
        ep = str(ctx.get("s3_endpoint") or "").strip()
        every = (not ep) or ep.lower() == "auto" or "," in ep or "[" in ep
        if ctx.get("vip_count") and int(ctx["vip_count"]) > 1 and not every:
            out.append(_item("s3-endpoints", "change", "s3", "Use every VIP as an S3 endpoint",
                             "One endpoint sends all requests to one CNode; listing every VIP in --s3endpoints spreads "
                             "the load (\"auto\" does this)", ["S3"], current=ep, suggested="auto (every VIP of the "
                             "tenant pool)"))
        out.append(_item("s3-parts", "ok", "s3", "S3 objects stay within 10,000 upload parts",
                         "Each large object is uploaded in parts of the block size, and S3 allows at most 10,000 parts "
                         "per object. The test picks a block size big enough for the dataset's objects (for example "
                         "32m for 233 GiB objects), skips smaller ones while tuning, and never turns the check off; "
                         "the environment check shows the part size before the run", ["S3", "ELB"]))
        if cnodes:
            out.append(_item("s3-sizing", "info", "s3", "What S3 throughput to expect",
                             f"Plan on about {S3_GBS_PER_CNODE} GB/s per CNode, so about {cnodes * S3_GBS_PER_CNODE} GB/s "
                             f"for {cnodes} CNodes, if the clients' network allows it", ["S3"]))

    # ---- report
    if not fio:
        out.append(_item("report", "info", "report", "How the result is reported",
                         f"After tuning, the tuner runs the kept settings {CONFIRM_ROUNDS} more times; each goal "
                         "reports the median of those 3 rounds and how much they varied (elbencho's 'last done' "
                         "total), never one lucky round or a dropped setting", ["ELB", "BENCH"]))
    order = {"change": 0, "warn": 1, "info": 2, "ok": 3}
    return sorted(out, key=lambda x: order[x["level"]])


def round_reason(prev_best: float | None, value: float | None, unit: str, change: str, kept: bool,
                 kind: str = "load") -> str:
    """One line for the live log: why the tuner kept or dropped a change.
    kind: "load" (threads, queue depth), "block", "buffered", "remount", "confirm" or "baseline"."""
    if value is None:
        return f"{change}: no result - dropped"
    if prev_best is None or kind == "baseline":
        return f"{change}: first figure {value:g} {unit} - the baseline to beat"
    pct = (value / prev_best - 1) * 100 if prev_best else 0.0
    if kind == "confirm":
        if abs(pct) > 20:
            return (f"{change}: {value:g} {unit}, {pct:+.1f} % against the kept round - far from it; if the other "
                    "rounds at these settings agree with each other, this one is left out of the steady figure as an "
                    "outlier")
        return (f"{change}: {value:g} {unit}, {pct:+.1f} % against the kept round - counts toward the steady figure "
                "(the median of the rounds at the kept settings)")
    if kind == "buffered":
        return (f"{change}: {value:g} {unit}, {pct:+.1f} % against direct I/O - shown apart; the goal's figure stays "
                "direct I/O, because buffered reads can come from the client's memory")
    if kind == "remount":
        return (f"{change}: {value:g} {unit}, {pct:+.1f} % against the best before - kept, because every later round "
                "uses the new mount")
    if kept:
        return f"{change}: {value:g} {unit}, {pct:+.1f} % - kept (at least {IMPROVE_PCT} % better)"
    if round(pct, 1) == 0:
        return f"{change}: {value:g} {unit}, no better than the best - dropped" + (
            " (not worth the extra load)" if kind == "load" else "")
    if pct < 0:
        return f"{change}: {value:g} {unit}, {abs(pct):.1f} % slower - dropped"
    tail = " (not worth the extra load)" if kind == "load" else ""
    return f"{change}: {value:g} {unit}, {pct:.1f} % better but under the {IMPROVE_PCT} % bar - dropped{tail}"
