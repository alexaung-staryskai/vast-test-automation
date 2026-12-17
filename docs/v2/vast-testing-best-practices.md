# VAST performance testing: best practices for the tuner

Researched 2026-12-17. Sources are VAST docs (kb.vastdata.com now redirects to docs.vastdata.com), the VAST NFS driver docs, elbencho source/README, fio docs, the Linux nfs(5) man page and ESnet. Lines marked **[UNVERIFIED]** are common practice or our own inference with no primary source found. Values are summarised in our own words.

Source keys (used below):
- [BENCH] https://docs.vastdata.com/docs/how-to-guide-for-benchmarking-vast-data
- [FIO] https://docs.vastdata.com/docs/how-to-benchmark-vast-data-with-fio
- [S3] https://docs.vastdata.com/docs/s3-benchmarking-using-elbencho
- [VPC] https://docs.vastdata.com/docs/vperfcheck-automated-performance-testing
- [TRBL] https://docs.vastdata.com/docs/vast-nfs-performance-troubleshooting-guide
- [MP] https://docs.vastdata.com/docs/7-vast-client-nfs-multipathing
- [MNT] https://vastnfs.vastdata.com/docs/4.5/usage/mount-params.html
- [RA] https://docs.vastdata.com/docs/vast-quick-nfs-read-ahead-tuning
- [TUNE] https://docs.vastdata.com/docs/nfs-tuning
- [QOS] https://docs.vastdata.com/docs/4-qos-best-practices
- [LB] https://docs.vastdata.com/docs/best-practice-on-load-balancing-cnodes
- [BLOG] https://vastdata.com/blog/meet-your-need-for-speed-with-nfs
- [ELB] https://github.com/breuner/elbencho (README + source/ProgArgs.cpp help text)
- [FIODOC] https://fio.readthedocs.io/en/latest/fio_doc.html
- [NFS5] https://www.man7.org/linux/man-pages/man5/nfs.5.html
- [ESNET] https://fasterdata.es.net/host-tuning/linux/100g-tuning/100g-benchmarking

## 1. NFS mount options
- One TCP connection ≈ 2.5 GB/s (VAST also quotes 2-3 GB/s per plain mount; ~2 GB/s read, ~1 GB/s write) -> a single connection cannot fill 100 Gb. [BENCH] [BLOG] [TUNE]
- nconnect, TCP: 8 per 100 Gb (4 @40G, 8 @100G, 16 @200G, 32 @400G) -> spreads load over enough connections for line rate. [MP] [MNT]
- nconnect, RDMA: sources differ. [MNT]: 4 @100G, 8 @200G. [MP]: 2 per 100 Gb, minimum 8. Use the larger (min 8) when multipath is on.
- Kernel (in-box) NFS caps nconnect at 16; nconnect=16 reached ~11 GB/s on one 100 Gb NIC. VAST NFS driver allows up to 64. [NFS5] [BENCH] [BLOG]
- Missing nconnect in `mount -t nfs` output means nconnect=1 -> always verify after mounting. [BENCH]
- remoteports=<VIP range> or remoteports=dns (VAST driver) -> one mount uses every CNode; without it a mount hits one VIP/CNode. [MP] [MNT] [LB]
- Without the VAST driver: vers=3,nconnect=16 to one VIP per client, and at least as many clients as CNodes (2x for dual-NIC CNodes). [FIO]
- spread_reads,spread_writes (NFSv3 only; ignored on v4) -> one file's I/O can use all connections/CNodes. Exception: single-threaded O_DIRECT reads get lower latency on one connection. [FIO] [MP] [BENCH]
- mdconnect=2 (NFSv3, driver 4.0.34+) -> reserves connections so metadata is not starved by data I/O; add 2 to nconnect. [MP] [MNT]
- vers=3 by default -> VAST says v3 is faster; use v4.1 only if its features are needed; no pNFS. [BENCH]
- proto=tcp first -> RDMA (RoCEv2) needs a fully lossless network or risks hangs; RDMA uses less CPU when it works. [BENCH] [MNT]
- rsize/wsize: leave at 1 MiB (VAST default rsize 1 MB; Linux max 1 MiB). [TUNE] [NFS5]
- read_ahead_kb=4096 (default 128 KB hurts sequential buffered reads); try up to 15360 for streaming; small for random. Set via /sys/class/bdi/<dev>/read_ahead_kb. [RA] [TUNE]
- read_ahead_kb has no effect on --direct runs -> only tune it for buffered tests. **[UNVERIFIED]** (kernel behaviour, not stated by VAST)

## 2. Dataset size, caching, duration
- Use --direct / direct=1 -> bypasses client page cache; VAST writes are always stable so it is safe. [BENCH] [FIO]
- Write ≈ 4 TB per DBox before read tests -> data must leave the SCM write buffer and land on SSD, or reads are flattered. [BENCH] [S3]
- Dataset ≥ 2x total client RAM for buffered tests -> cache cannot hold it. **[UNVERIFIED]** no primary source gives 2x; VAST relies on direct I/O plus the 4 TB/DBox rule.
- Incompressible data (elbencho default; fio refill_buffers=1, randrepeat=0) -> VAST dedupe/similarity would inflate results on zeros. [BENCH] [S3] [FIO]
- Run length: vperfcheck defaults 1 min per test and grows the dataset until the write phase lasts ≥ 60 s. [VPC]
- fio warm-up: ramp_time excludes the first N s from stats; time_based + runtime loops for a fixed time. [FIODOC] Value (e.g. 30 s ramp, 120-300 s run) **[UNVERIFIED]**.
- Cool-down / cache drop between phases: elbencho --sync --dropcache (root) drops client caches only, not server cache. [ELB]
- Small-block writes fragment files and slow later large reads -> recreate files between runs or run block sizes high to low (write, read, randread, randwrite). [FIO]

## 3. Throughput vs IOPS tests
- Throughput: 1 MiB blocks (elbencho default), --direct, -t $(nproc), --iodepth 16, ~20G per file. [BENCH]
- Larger throughput blocks (8M/16M) are used in vperfcheck/S3 examples. [VPC] [S3]
- Small block: VAST examples use 8k (fio default) with same threads/iodepth; vperfcheck sample uses 4K. [BENCH] [VPC]
- Low concurrency is the most common cause of poor results -> raise threads x iodepth before blaming the cluster. [BENCH]
- Files: one file goes to one CNode (without spread_*) -> use many files (16 per client multi-client, 256 with remoteports). [BENCH]
- fio equivalents: ioengine=libaio, direct=1, iodepth=16, numjobs=16, nrfiles=1, filesize=10g, bs sweep 1m/512k/128k/64k, group_reporting. [FIO]
- elbencho --iodepth ≥ 2 turns on async I/O (libaio, or io_uring with --iouring). [ELB]
- elbencho --timelimit N: if a phase hits the limit, later phases are skipped -> run write prep without it; use --timelimit with --infloop for timed read phases. [ELB]
- Multi-client: start `elbencho --service` on each client, run with --hostsfile, end with --quit; fio uses --server/--client=hosts.txt (job files only). [BENCH] [FIO]
- Latency tests: --lat (min/avg/max) and --lathisto; fio-style low queue depth. [ELB] Threads=1, iodepth=1 for pure latency **[UNVERIFIED]**.
- Mixed read/write: writes usually limit reported reads; reads and writes share capacity (70% of max read leaves ~30% of max write). [BENCH] [TRBL]

## 4. Client-side limits
- Check NIC speed with ethtool, drops/errors with ifconfig/ip, MTU path with tracepath, line rate with iperf3 (iperf3 is installed on CNodes). [BENCH]
- iperf3 at 100G+: parallel streams (-P 8), pin to the NIC's NUMA node, 60 s runs; single streams are CPU-bound. [ESNET]
- NUMA: elbencho --zones binds threads to NUMA zones; --cpu shows client CPU use. [ELB]
- Client-bound signs: read test at NIC line rate, client CPU saturated, other clients fine. Cluster-bound: server-side latency breaches too. [BENCH] [TRBL]
- Confirm all CNodes get traffic in VAST Data Flow / Analytics views; `vastnfs-ctl rpc-clients <mount>` lists VIPs used. [BENCH] [TRBL]
- Jumbo frames (MTU 9000): VAST only says check with tracepath and that NFS/RDMA needs jumbo support; no stated value for TCP. [BENCH] [BLOG] MTU 9000 recommendation **[UNVERIFIED]**.

## 5. Cluster side
- Expect ≈ 10 GB/s (100 Gb) per CNode for S3 bandwidth planning -> number of clients ≈ target / per-client NIC rate. [S3]
- Peak numbers need multiple clients; map clients 1:1 to VIPs, mount all VIPs, or use remoteports. [BENCH] [LB]
- Use VAST DNS (TTL low, up to 8 answers in 4.7 HF18+) rather than fixed IPs. [LB]
- Throughput expectations come from VAST's sizer, not a fixed figure. [TRBL]
- Latency SLO guide: read 4 ms @≤50% / 8 ms @≤80% of max; write 10/15 ms; create 3/6 ms; getattr 0.3/0.6 ms. [TRBL]
- QoS on a view: Max, Burst (~5x Max) and Credit (~60 s of burst) -> short tests can run in burst and overstate sustained figures; check the view's policy and qos wait metric. [QOS] (benchmark impact is our inference)
- vperfcheck: VAST's elbencho wrapper; profiles file-read/write-bw/iops/lat and s3-read-bw/iops/lat, s3-write-bw; needs passwordless SSH; flags --dir, --prep auto, --test, --time (1m), --threads, --block, --direct, --iodepth; saves csv/json + exact elbencho commands in results/. VAST recommends it before custom tests. [VPC] [TRBL] [FIO]

## 6. S3 on VAST
- Pass every VIP via --s3endpoints (e.g. http://x.x.x.[1-8]). [S3]
- Bandwidth: large objects (-s 16g, ~4 TB per DBox total), -b 16m (1m for 1 MiB read), -t 48 per client. [S3]
- Multipart is used when block < object size; keep parts < 10,000 (-s 1g -b 4k fails, -b 1m works). VAST does not force a 5 MiB min part. [S3]
- Each thread holds one block (x iodepth) in RAM -> avoid huge blocks with many threads. [S3] [ELB]
- Small-object/metadata: ~2.5M 1-byte objects per client; --s3listobjpar for parallel list. [S3]
- Read-back with the same or fewer threads than the write run. [S3]
- When reading multipart objects, align ranges to the part size. https://docs.aws.amazon.com/us_en/AmazonS3/latest/userguide/optimizing-performance-guidelines.html

## 7. Reporting
- elbencho "last done" = aggregate result; "first done" = fastest worker; the gap shows tail/imbalance. [ELB] [S3]
- Save --csvfile/--jsonfile/--resfile (appends, not overwrites). [S3] [ELB]
- Report: protocol, mount options, clients x threads x iodepth, block size, file count/size, GB/s, IOPS, avg + max latency, CPU. [VPC] lists these columns.
- Run each test ≥ 3 times and report the median, plus min/max spread. **[UNVERIFIED]** (no primary source; standard practice).

## Rules for the tuner
Format: condition -> action -> reason -> source

1. client NIC ≥ 100 Gb and TCP and nconnect < 8 per 100 Gb -> set nconnect = 8 x (NIC Gb / 100) -> one TCP connection carries ~2.5 GB/s -> [MP] [BENCH]
2. kernel NFS client (no vastnfs) and nconnect > 16 -> cap at 16 -> kernel maximum -> [NFS5]
3. vastnfs and proto=rdma -> nconnect = max(8, 2 per 100 Gb) -> load balancing needs ≥ 8 -> [MP]
4. vastnfs installed and no remoteports -> add remoteports=dns (or the VIP range) -> one mount reaches all CNodes -> [MP] [LB]
5. no vastnfs and clients < CNodes (x2 if dual-NIC) -> warn "add clients or mount different VIPs" -> each plain mount hits one CNode -> [FIO]
6. NFSv3 and file count < 2 x CNodes -> add spread_reads,spread_writes -> one file otherwise stays on one CNode -> [FIO] [BENCH]
7. test is single-thread O_DIRECT read latency -> drop spread_reads -> one connection gives lower latency -> [FIO]
8. vers=4.x and spread_* set -> remove and explain -> ignored on v4 -> [BENCH]
9. no explicit need for v4.1 -> suggest vers=3 -> VAST reports v3 faster -> [BENCH]
10. proto=rdma and network not confirmed lossless -> suggest TCP first -> RDMA can hang on lossy fabric -> [BENCH]
11. NFSv3 heavy data I/O and metadata test in same run -> add mdconnect=2 (+2 nconnect) -> avoids metadata starvation -> [MP]
12. mount shows no nconnect after mounting -> flag "nconnect=1 in effect" -> option was not applied -> [BENCH]
13. buffered sequential read test and read_ahead_kb < 4096 -> set 4096 -> 128 KB default throttles reads -> [RA]
14. any bandwidth/IOPS test -> --direct / direct=1 -> removes client cache effects -> [BENCH] [FIO]
15. read test planned and written data < 4 TB x DBoxes -> grow prep write -> reads otherwise served from SCM buffer -> [BENCH] [S3]
16. buffered test and dataset < 2 x total client RAM -> grow dataset -> cache would inflate reads -> **[UNVERIFIED]**
17. threads x iodepth per client < nproc x 16 for throughput -> raise to -t $(nproc) --iodepth 16 -> low concurrency is the top cause of poor results -> [BENCH]
18. file count per client < 16 (or < 256 with one remoteports mount) -> raise -> spreads I/O across CNodes -> [BENCH]
19. --timelimit set on a combined write+read command -> split prep write from timed read (--infloop) -> a timed-out phase skips later phases -> [ELB]
20. sweep includes several block sizes on the same files -> order large to small or recreate files -> small writes fragment files -> [FIO]
21. run duration < 60 s -> raise to ≥ 60 s -> vperfcheck sizes writes to last ≥ 60 s -> [VPC]
22. view has QoS policy -> show Max/Burst, extend run past burst credit or warn -> short runs measure burst -> [QOS]
23. result ≥ 90% of client NIC line rate -> label "client/network bound", suggest more clients -> cluster not saturated -> [BENCH]
24. elbencho --cpu shows client CPU ≥ ~90% -> label "client CPU bound"; suggest --zones / RDMA / more clients -> [ELB] [TRBL] (threshold **[UNVERIFIED]**)
25. before first run -> iperf3 -P 8 -t 60 client->CNode; if < 90% line rate fix network first -> storage cannot beat the network -> [BENCH] [ESNET]
26. S3 test with one endpoint -> list all VIPs in --s3endpoints -> spreads load over CNodes -> [S3]
27. S3 object size / block size > 10,000 -> raise block -> multipart part limit -> [S3]
28. S3 target bandwidth -> plan ~10 GB/s per CNode, clients = target / client NIC rate -> [S3]
29. mixed read/write workload -> report read and write separately and note shared capacity -> writes cap reads -> [BENCH] [TRBL]
30. reporting -> use elbencho "last done", ≥ 3 runs, show median and spread -> last done is the aggregate; median is **[UNVERIFIED]** -> [ELB]
