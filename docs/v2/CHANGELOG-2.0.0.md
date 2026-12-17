## 2.0.0
Version 2: **sites and test plans**. A new interface opens at `/`; the version 1 screens stay at **/classic** with every
feature. Existing sites open in both. Major version, because the start screen and the way tests are run changed.

- **Sites:** **All sites** lists one card per customer cluster, with its state (getting ready, ready to test, testing
  now, goals met or below target). **New site** starts from the standard setup, a template or a copy of another site.
  **Export** and **Import site** carry a site as a `.zip`. Closed sites go to the **Recycle bin**, with a delete log.
- **Get ready in four steps:** **Cluster connection**, **Test area** (tenant, address pool with an address map, space
  and speed limits with **Lift for testing** / **Put limits back**), **Machines** (connect, install missing software,
  the VAST NFS driver, the coordinator) and **Network and mounts** (network checks, mount settings with suggestions,
  mount and unmount on every machine). Each screen ends with a **Next:** button.
- **Test plans:** a plan has goals (protocol, read or write, throughput or IOPS, a target, minutes), a test tool, the
  machines and the checks before the goals. Four ready-made plans: Throughput baseline, Small random I/O (IOPS), Full
  acceptance test, NFSv3 against NFSv4. **Plan templates** start a plan in any site. One plan runs at a time.
- **fio** as a second test tool, next to elbencho: one fixed run per goal on every machine at the same time, added up
  over the machines. NFS only.
- **Tuning advisor:** **Suggested settings** turn VAST's testing best practices into suggestions for the plan, each
  with **Why**, **Now**, **Suggested** and **Sources**; items with no primary source are marked **unverified**.
  **Apply** / **Apply all changes**, and **Use realistic goals** when a target is above what the setup can reach.
  The rules and their sources are in `docs/v2/vast-testing-best-practices.md`.
- **Environment check** as the first step of every plan (read-only), with three levels: Passed, Worth a look,
  Blocking. A blocking result stops the plan before any test data is written. Shows mount settings for these machines
  and goals against what the hardware allows.
- **VAST health check (vperfcheck)** as an optional plan step and its own screen: install, SSH trust, pre-check, dry
  run, run, results package.
- **Live run:** step list, last round, **Steady so far**, machines and cluster now, a speed chart with a mark per
  round, the rounds table, and **Why the tuner did what it did** (one line per tuning step, with the 3 % rule).
  **Skip to next goal**, **Skip to next protocol**, **Stop and put machines back**, and the remount proposal
  (**Approve and remount** / **Skip**).
- **Results:** the **steady figure** of each goal (the median of the rounds with the best settings), the best single
  round, the **spread** with a plain verdict (repeatable, fairly steady, a lot), met or missed, and **Limited by**.
  **Compare runs**, **Run this goal again**, **To repeat this exactly** (the command), and CSV / JSON download.
- **Reports** for plan runs (PowerPoint and Word, same layout for every site) and a **Presenter view** for the
  customer meeting.
- **Clean up:** look on the cluster first, review what will be removed, then remove it in reverse order. The site
  moves to the Recycle bin with its results.
- **Advanced mode** (side menu): consoles, command menus, the command builder and the raw settings (Text YAML).
- **Site settings** grouped by job: Access, Test area, Tools, Running and reports, Text (YAML). **App settings**:
  language, Advanced mode, version and restart, the classic screens.
- **Docs:** `docs/v2/manual.md` (the v2 tester manual), the v2 tester deck built from
  `docs/v2/deck/slides.en.json` by `docs/v2/deck/build_deck.py` (one JSON per language), and
  `docs/v2/vast-testing-best-practices.md`.
- **Known limits:** fio gives one run per goal (no spread, no repeat) and cannot go in the report yet; S3 write IOPS is
  not tested; the screens are in English only for now. The full list is in the manual, section 13.
