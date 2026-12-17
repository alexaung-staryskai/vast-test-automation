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
VASTNFS_NCONNECT_MAX = 64     # the VAST NFS driver [MNT]
MIN_RUN_S = 60                # vperfcheck sizes its runs to last at least 60 s [VPC]
DATA_PER_DBOX = 4 * 10**12    # write ~4 TB per DBox before read tests, or reads come from the SCM write buffer [BENCH]
S3_GBS_PER_CNODE = 10         # plan on about 10 GB/s of S3 per CNode [S3]
AREA_NAMES = {"read_tp": "read throughput", "write_tp": "write throughput", "read_iops": "read IOPS",
              "write_iops": "write IOPS"}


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


def nconnect_for(nic_gbit: float | None, vastnfs: bool, rdma: bool = False) -> tuple[int, str]:
    """TCP: 8 per 100 Gb (4 at 40 Gb, 16 at 200 Gb) [MP][MNT]; RDMA: 2 per 100 Gb, at least 8 [MP]."""
    cap = VASTNFS_NCONNECT_MAX if vastnfs else KERNEL_NCONNECT_MAX
    if not nic_gbit:
        return 8, "the clients' NIC speed is unknown, and 8 is VAST's starting point for a 100 Gb client"
    if rdma:
        n = max(8, math.ceil(nic_gbit / 100) * 2)
        why = f"RDMA needs about 2 connections per 100 Gb and at least 8 for load balancing ({nic_gbit:g} Gb NIC)"
    else:
        n = 4 if nic_gbit <= 40 else 8 * math.ceil(nic_gbit / 100)
        why = (f"one TCP connection carries about {SINGLE_TCP_GBS:g} GB/s, so a {nic_gbit:g} Gb NIC "
               f"(about {nic_gbit / 8:g} GB/s) needs {n} connections")
    if n > cap:
        why += f"; {cap} is the {'VAST NFS driver' if vastnfs else 'Linux NFS client'}'s maximum"
        n = cap
    return n, why


def advise(ctx: dict) -> list[dict]:
    out: list[dict] = []
    tool = ctx.get("tool") or "elbencho"
    goals = [g for g in ctx.get("goals") or [] if isinstance(g, dict)]
    protos = sorted({g.get("protocol") for g in goals if g.get("protocol")}) or ["nfs3"]
    areas = {g.get("area") for g in goals}
    facts = ctx.get("facts") or {}
    cluster = ctx.get("cluster") or {}
    hw = cluster.get("hw") or {}
    cnodes = hw.get("cnodes") or hw.get("eboxes") or cluster.get("cnodes")
    dboxes = hw.get("dboxes") or hw.get("eboxes") or cluster.get("dboxes")
    nclients = len(facts) or int(ctx.get("clients") or 0)
    speeds = [(f.get("route") or {}).get("speed") for f in facts.values()]
    known = [s for s in speeds if s]
    nic_gbit = min(known) / 1000 if known else None
    vast = bool(facts) and all(f.get("vastnfs") for f in facts.values())
    vast_known = bool(facts)
    mount_opts = ctx.get("mount_opts") or {}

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
        want, why = nconnect_for(nic_gbit, vast, rdma)
        name = "NFSv3" if p == "nfs3" else "NFSv4"
        if cur < want:
            out.append(_item(f"{p}-nconnect", "change", "mount", f"{name}: more connections per mount", why, ["MP", "MNT", "BENCH"],
                             current=f"nconnect={cur}", suggested=f"nconnect={want}",
                             apply={"path": f"protocols.{p}.nconnect", "value": want}))
        else:
            out.append(_item(f"{p}-nconnect", "ok", "mount", f"{name}: nconnect={cur} is enough", why, ["MP", "MNT"]))
        if not vast_known and not re.search(r"remoteports|spread_", opts):
            out.append(_item(f"{p}-multipath", "info", "mount", f"{name}: spread each mount over every CNode",
                             "With the VAST NFS driver, remoteports= sends one mount's connections to every VIP; without "
                             "it, a mount talks to one VIP, so one CNode. The environment check finds out which clients "
                             "have the driver", ["MP", "LB"]))
        elif vast and not re.search(r"remoteports", opts):
            out.append(_item(f"{p}-multipath", "change", "mount", f"{name}: spread each mount over every CNode",
                             "Every client has the VAST NFS driver, and remoteports= lets one mount use every CNode "
                             "instead of the one behind a single VIP", ["MP", "MNT", "LB"],
                             suggested="remoteports=<the tenant VIP range>", apply={"path": f"protocols.{p}.spread", "value": True}))
        elif vast_known and not vast and cnodes and nclients < cnodes:
            out.append(_item(f"{p}-clients", "warn", "mount", f"{name}: fewer clients than CNodes",
                             f"Without the VAST NFS driver each mount reaches one CNode, so {nclients} client(s) can use at "
                             f"most {nclients} of the {cnodes} CNodes. Install vastnfs (Machines and software), or add "
                             "clients", ["FIO", "LB"]))
        if p == "nfs3" and vast and "spread_reads" not in opts:
            out.append(_item("nfs3-spread", "change", "mount", "NFSv3: spread reads and writes of one file",
                             "Without spread_reads and spread_writes, all I/O to one file goes to one CNode; the large "
                             "shared files in a throughput test then load only a few CNodes", ["FIO", "BENCH"],
                             suggested="spread_reads,spread_writes"))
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
    if "read_tp" in areas and tool == "elbencho":
        for p in [x for x in protos if x in ("nfs3", "nfs4")]:
            ra = (ctx.get("read_ahead_kb") or {}).get(p)
            if ra is not None and int(ra) < 4096:
                out.append(_item(f"{p}-readahead", "change", "mount", "Raise read-ahead for buffered reads",
                                 "Linux's default 128 KB read-ahead throttles sequential buffered reads; VAST suggests "
                                 "at least 4096 KB (the direct I/O rounds do not use it)", ["RA"],
                                 current=f"{ra} KB", suggested="16384 KB",
                                 apply={"path": f"protocols.{p}.read_ahead_kb", "value": 16384}))

    # ---- load: concurrency is the top cause of poor results
    cores = min([f.get("nproc") or 0 for f in facts.values()] or [0]) or None
    if tool == "fio":
        out.append(_item("fio-flags", "info", "fio", "fio settings used for every goal",
                         "direct=1 (no client cache), ioengine=libaio, iodepth=16, numjobs = CPU cores, time_based "
                         "with a 10 s ramp so the figure is steady state", ["FIO", "FIODOC"],
                         suggested=f"numjobs={cores or 'nproc'} iodepth=16 direct=1"))
    else:
        out.append(_item("load", "info", "load", "Enough parallel I/O per client",
                         f"Low concurrency is the most common cause of poor results: the tuner starts at threads "
                         f"tied to the CPU cores{f' ({cores})' if cores else ''} and doubles threads and queue depth "
                         "while each step is at least 3 % better", ["BENCH", "ELB"]))
        out.append(_item("direct", "ok", "load", "Direct I/O for every round but one",
                         "--direct bypasses the client's page cache, so the figure is the storage, not the client's "
                         "memory; only the read-throughput area tries one buffered round", ["BENCH"]))
        out.append(_item("block-order", "ok", "load", "Block sizes from large to small",
                         "Small writes fragment the files that later rounds read, so the tuner tries large block "
                         "sizes first", ["FIO"]))
    rs = ctx.get("round_seconds")
    if rs and int(rs) < MIN_RUN_S:
        out.append(_item("round-length", "change", "load", "Make each round at least 60 seconds",
                         "Shorter rounds measure the start-up and the QoS burst, not steady state; vperfcheck sizes its "
                         "runs to last at least 60 s", ["VPC"], current=f"{rs} s", suggested="60 s",
                         apply={"path": "round_seconds", "value": 60}))
    short = [g for g in goals if g.get("minutes") and float(g["minutes"]) < 3]
    if short:
        out.append(_item("goal-time", "warn", "load", "Give each goal at least 3 minutes",
                         "A goal needs several rounds of 60 s to try threads, queue depth and block size and then "
                         "repeat the best for a steady figure", ["VPC", "BENCH"],
                         current=", ".join(f"{AREA_NAMES.get(g.get('area'), g.get('area'))} {g['minutes']} min" for g in short)))

    # ---- dataset: reads must come from the drives, not a cache
    if areas & {"read_tp", "read_iops"}:
        if dboxes:
            need = dboxes * DATA_PER_DBOX
            out.append(_item("dataset", "info", "dataset", "Write enough data before reading",
                             f"About 4 TB per DBox ({dboxes} DBox(es): {need / 10**12:g} TB) keeps reads from being "
                             "served by the write buffer; the tuner writes the dataset in full before any read round",
                             ["BENCH", "S3"], suggested=f"{need / 10**12:g} TB"))
        mem = sum(f.get("mem") or 0 for f in facts.values())
        if mem:
            out.append(_item("dataset-cache", "info", "dataset", "Dataset larger than the clients' memory",
                             f"At least twice the clients' total memory ({2 * mem / 10**9:,.0f} GB) so buffered reads "
                             "cannot come from the page cache", ["BENCH"], unverified=True))

    # ---- cluster
    qos = cluster.get("qos") or {}
    if qos:
        out.append(_item("qos", "warn", "cluster", "The view has a QoS policy",
                         "A QoS limit or burst credit caps or inflates short tests; check Max and Burst before reading "
                         "the results, and run longer than the burst allows", ["QOS"]))
    out.append(_item("vperfcheck", "info", "cluster", "Run vperfcheck as the plan's health step",
                     "VAST's own check shows what the cluster can do from these clients, so a low elbencho or fio "
                     "figure can be told apart from a cluster problem", ["VPC"]))

    # ---- S3
    if "s3" in protos:
        ep = str(ctx.get("s3_endpoint") or "")
        if ctx.get("vip_count") and int(ctx["vip_count"]) > 1 and ep and "," not in ep and "[" not in ep:
            out.append(_item("s3-endpoints", "change", "s3", "Use every VIP as an S3 endpoint",
                             "One endpoint sends all requests to one CNode; listing every VIP in --s3endpoints spreads "
                             "the load", ["S3"], current=ep, suggested="every VIP of the tenant pool"))
        if cnodes:
            out.append(_item("s3-sizing", "info", "s3", "What S3 throughput to expect",
                             f"Plan on about {S3_GBS_PER_CNODE} GB/s per CNode, so about {cnodes * S3_GBS_PER_CNODE} GB/s "
                             f"for {cnodes} CNodes, if the clients' network allows it", ["S3"]))

    # ---- report
    out.append(_item("report", "info", "report", "How the result is reported",
                     "Each goal reports the steady figure from repeated rounds with the best settings (elbencho's "
                     "'last done' total), not one lucky round", ["ELB", "BENCH"]))
    order = {"change": 0, "warn": 1, "info": 2, "ok": 3}
    return sorted(out, key=lambda x: order[x["level"]])


def round_reason(prev_best: float | None, value: float | None, unit: str, change: str, kept: bool) -> str:
    """One line for the live log: why the tuner kept or dropped a change."""
    if value is None:
        return f"{change}: no result - dropped"
    if prev_best is None:
        return f"{change}: first figure {value:g} {unit} - the baseline to beat"
    pct = (value / prev_best - 1) * 100 if prev_best else 0
    if kept:
        return f"{change}: {value:g} {unit}, {pct:+.1f} % against the best - kept (a change must be at least 3 % better)"
    return (f"{change}: {value:g} {unit}, {pct:+.1f} % against the best - dropped (less than 3 % better, so not worth "
            "the extra load)")
