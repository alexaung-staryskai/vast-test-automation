## Version 2: sites and test plans

Version 2 opens at **http://127.0.0.1:8080** on the **All sites** screen. A **site** is one customer cluster. A site
holds **test plans**, and a test plan holds **goals** (for example "NFSv3 read throughput of at least 20 GB/s"). The app
runs each goal, tunes it, and reports a **steady figure** with its **spread**. The version 1 screens are still at
**/classic**, with every feature.

**The flow in four stages:**

| Stage | Screens | Route |
|---|---|---|
| Get ready | Cluster connection → Test area → Machines → Network and mounts | `#/site/cluster`, `#/site/test-area`, `#/site/machines`, `#/site/network` |
| Test plans | Test plans, New test plan, Suggested settings | `#/site/plans`, `#/site/plans/new`, `#/site/plan/<id>/suggest` |
| Run | Environment check, VAST health check, Live run | `#/site/preflight`, `#/site/vperfcheck`, `#/site/run` |
| Results and report | Results, Goal result, Reports, Presenter view, Clean up | `#/site/results`, `#/site/report`, `#/site/present`, `#/site/cleanup` |

**Key ideas:**

- **Goal:** protocol (NFSv3, NFSv4 or S3), what to measure (read or write, throughput or IOPS), a target from the
  sizer, and the minutes it may use.
- **Steady figure and spread:** the steady figure is the median of the rounds that used the best settings, so one
  lucky round does not decide the outcome. The spread says how much those rounds varied (5 % or less is repeatable).
- **Suggested settings:** each suggestion has a **Why** and a **Source** (a VAST guide or a tool document). Items with
  no primary source are marked **unverified**.
- **Environment check:** the first step of every plan. It only reads. It checks the machines, the network, the mounts,
  the space and the cluster, and shows realistic goals.
- **The machines are put back after every run:** test data deleted, read-ahead restored, test mounts removed. This
  also happens after **Stop**.
- **Advanced mode** (at the bottom of the side menu) shows the consoles, the commands and the raw settings.

**Tools:**

| Tool | How the app uses it | Protocols |
|---|---|---|
| elbencho | Tuned rounds: threads, queue depth and block size, then a steady figure | NFSv3, NFSv4, S3 |
| fio | One fixed run per goal on every machine at the same time, added up | NFSv3, NFSv4 |
| vperfcheck | VAST's health check, run before the goals if the plan asks for it | NFS, S3 |

**Read more:**

- [docs/v2/manual.md](docs/v2/manual.md): the version 2 tester manual
- `docs/v2/deck/VAST Test Bench v2 - Tester Manual (en).pptx`: the slides for training (built by
  `docs/v2/deck/build_deck.py`)
- [docs/v2/vast-testing-best-practices.md](docs/v2/vast-testing-best-practices.md): the rules behind the suggestions,
  with their sources
- [firsttest.md](firsttest.md): the first-test runbook for version 1.x (the classic screens). For version 2, use the
  manual.

**Trying it without the VPN:** start the mocks as in [Trying it without the VPN](#trying-it-without-the-vpn) and open
`dev/mock-site`. `tests/e2e_mock.py` runs a test plan end to end against the mocks.

**Known limits in 2.0.0:**

- fio gives one run per goal: no spread and no repeat. fio results cannot go in the report yet.
- S3 write IOPS is not tested.
- One test plan runs at a time.
- The screens are in English only. The other languages in the menu are not translated yet.
- The full list is in the manual, [section 13](docs/v2/manual.md#13-known-limits-of-200).
