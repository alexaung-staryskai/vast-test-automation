# VAST Test Bench 2: Tester Manual

Version 2.1.18 ("Sites and plans"). Written 2026-12-17, updated 2026-12-21 for the changes up to 2.1.18.

This manual follows the app from start to finish: open a site, get it ready, make a test plan, run it, read the
results and hand over the report. Each step says **what it does**, **what you do** and **what good looks like**.

Screen names and button names are written in **bold**, exactly as the app shows them. The route of each screen is
given in `code`, for example `#/site/plans`. You can type the route after the app's address to go there.

> **Translators:** keep these terms the same everywhere: site, test plan, goal, machine, round, steady figure, spread,
> address pool. Do not translate tool names, protocol names or option names: elbencho, fio, vperfcheck, NFSv3, NFSv4,
> S3, nconnect, remoteports, spread_reads, spread_writes, VMS, VIP, CNode, DBox, QoS. See [11. Glossary](#11-glossary).

## Contents

0. [About this manual](#0-about-this-manual)
1. [Before you start](#1-before-you-start)
2. [Start the app and open a site](#2-start-the-app-and-open-a-site)
3. [Get ready, step by step](#3-get-ready-step-by-step)
4. [Test plans](#4-test-plans)
5. [Run a plan](#5-run-a-plan)
6. [Read the results](#6-read-the-results)
7. [Report and present](#7-report-and-present)
8. [Clean up and hand over](#8-clean-up-and-hand-over)
9. [Method: why the numbers can be trusted](#9-method-why-the-numbers-can-be-trusted)
10. [Troubleshooting](#10-troubleshooting)
11. [Glossary](#11-glossary)
12. [Record sheet](#12-record-sheet)
13. [Known limits of 2.1.19](#13-known-limits-of-2119)

---

## 0. About this manual

**Who it is for.** A tester who runs a first VAST performance test (a POC) for a customer. You do not need to know
elbencho or fio. You need to know how to sign in to a Linux machine with SSH.

**What the app does.** VAST Test Bench runs on your laptop. It connects to the customer's VAST cluster (the VMS) and
to the test machines. It sets up a test area on the cluster, prepares the machines, runs standard performance tests,
and makes a report. The tests are the same at every site, so results can be compared and repeated.

**The flow has four stages:**

| Stage | What happens | Screens |
|---|---|---|
| 1. Get ready | Connect to the cluster, make the test area, add the machines, check the network and mounts | **Cluster connection**, **Test area**, **Machines**, **Network and mounts** |
| 2. Plan | Make a test plan with goals from the customer's sizer, and apply suggested settings | **Test plans**, **Suggested settings** |
| 3. Run | The app checks the environment, runs vperfcheck if you want it, then runs the goals | **Environment check**, **VAST health check**, **Live run** |
| 4. Results | Read the steady figures, make the report, present it, clean up | **Results**, **Reports**, **Clean up** |

**What changed from version 1.x.**

- Version 1 had tabs (①, ②, Workbench). Version 2 has **sites** and **test plans**. A site is one customer cluster.
  A site holds test plans. A test plan holds goals.
- The app tunes each goal by itself and reports a **steady figure**, not one lucky round.
- Every suggestion comes with a reason (**Why**) and a source (**Sources**).
- The consoles and raw settings are still there. Turn on **Advanced mode** at the bottom of the side menu.
- The version 1 screens are still at `/classic`, with every feature. Use them only when no test plan is running.

**What changed in 2.1.**

- **Machines**, **Network and mounts** and the address pool card are easier to use (see 3.2 to 3.4).
- **Checks for this site** runs the environment check and a network path check without a test plan (see 3.4).
- Checks show a progress bar with each step and each machine.
- The plan screen has a **Run plan** button next to **Save**, with a line that says why a plan can't run yet (see 4.2).
- Tests, checks and consoles keep running when you reload the page or open another screen. The side menu shows what
  is running, with a link back to it (see 5.3).
- Commands (elbencho, fio, vperfcheck, iperf3, mount) are shown on a card, one option group per line (see 5.3).
- **Logs** has two panes: the list of logs on the left, the log you picked on the right (see 10).
- fio goals run 3 rounds and report a steady figure with its spread (see 5.4).
- S3 tests pick an upload part size that S3 accepts for the size of the test objects (see 5.1).

---

## 1. Before you start

Plan about 1 to 2 hours for the first site. Have these ready:

| You need | Why | Where to get it |
|---|---|---|
| The customer VPN, connected | The app talks to the VMS and the machines over it | The customer |
| The VMS address (starts with `https://`) | The app signs in to the cluster | The customer or the VAST SE |
| A VMS API token, or a user name and password | The app creates the test area | VMS → API tokens, or a cluster admin |
| The client machines: address, user, password or key | The app signs in with SSH to run the tests | The customer |
| `sudo` on every machine | Mounting and installing software need it | The customer |
| The sizer targets: GB/s and IOPS | Each goal needs a target | The VAST sizer for this deal |
| The number of DBoxes and CNodes | For the dataset size and the expectations | The sizer, or the VMS |
| Python 3.10 or newer on your laptop | The app runs on Python | python.org |

**Good to know:**

- Use the same machines for every run of a site. Results from different machines cannot be compared.
- More machines can push more load. As a rule, use at least one machine per CNode, or install the VAST NFS driver.
- The test machines should have nothing else running during a test.

---

## 2. Start the app and open a site

### 2.1 Start and stop

| System | Start | Stop |
|---|---|---|
| Windows | Double-click `run.bat` | Double-click `stop.bat`, or Ctrl+C in the run window |
| macOS | Double-click `run.command` | Double-click `stop.command`, or Ctrl+C |
| Linux | `./run.sh` | `./stop.sh`, or Ctrl+C |

The first start takes 1 to 2 minutes. It installs what the app needs. Later starts take a few seconds.

The app opens in your browser at **http://127.0.0.1:8080**. It only listens on your laptop. Nobody else can reach it.

The version number is at the top of the left menu (for example **2.1.18**). Give it when you report a problem.

### 2.2 The All sites screen (`#/`)

**What it does.** It lists your sites. A site is one customer cluster. Everything about it is kept in one folder on
your laptop: settings, test area records, machines, test plans, results, reports and logs.

**What you do.**

- To start a new site, click **+ New site**.
- To open a site a colleague sent you, click **Import site** and pick the `.zip`. An import never overwrites a site.
- To open a site you already have, click **Go to site** on its card.
- New to performance testing? Read the box **New to performance testing?** on the right.

### 2.3 Create a site (`#/new-site`)

1. **1 · About the site:** type the **Site name** (2 to 64 characters: letters, digits, space, dot, dash or
   underscore). Add a **Description**, for example the customer, the location and your name.
2. **2 · Start from:** pick one.
   - **Standard setup**: safe defaults. Use this when you are not sure.
   - **Template**: a ready-made configuration from the templates folder.
   - **Copy another site**: reuses the cluster, machines and settings of another site. Its test area and results are
     not copied.
3. Click **Create site and get it ready**.

**What good looks like.** The **Overview** screen of the new site opens. It shows **Get ready: 0 of 4 done**.

### 2.4 Export and import a site

- **Export:** on the site card, or **Overview › Export site**. Pick **Settings only** or **Everything, with results and
  logs**. Leave **Also include saved passwords and S3 keys** off, unless you send the file to yourself.
- **Import:** **All sites › Import site**. If the name is taken, the site is renamed. Saved passwords are not imported
  unless they were in the `.zip`. Enter the machine passwords again on the **Machines** screen.

Export a site with its results before you clean it up (see [section 8](#8-clean-up-and-hand-over)).

---

## 3. Get ready, step by step

The side menu shows the four steps under **Get ready**. Each screen ends with a **Next:** button to the next step. The
**Overview** screen shows how many steps are done and suggests the next step.

### 3.1 Connect to the VMS (`#/site/cluster`)

**What it does.** It saves how the app signs in to the cluster, and tests it. Testing changes nothing on the cluster.

**What you do.**

1. **Management address:** the VMS address, starting with `https://`.
2. **Sign in with:** **API token** (recommended), or **User name** and **Password**.
   You can type `${env:VMS_API_TOKEN}` to read the token from a variable, so it is not saved in the file.
3. Open **Advanced: API path, timeout, certificate** only if needed:
   - **API path:** VMS 5.5 uses `/api/v8`.
   - **Check the certificate:** switch it off for a self-signed certificate.
4. Click **Test connection**, then **Save and go to test area**.

**What good looks like.** The status says **Connected**. It shows the cluster name, the software version and the
state.

**If it fails:**

| Message | What to do |
|---|---|
| The token has expired or is wrong | Ask a cluster admin for a new API token |
| Could not connect | Check the address and that the VPN is on |
| A certificate error | Switch off **Check the certificate** |

### 3.2 Test area: tenant, addresses, space and speed limits (`#/site/test-area`)

**What it does.** It makes a walled-off space on the cluster just for testing: its own tenant, logins, an address pool
(VIP pool), a space limit, a speed limit, access rules, a folder (view) and a bucket. Nothing else on the cluster is
touched. There is one test area per site.

**What you do.**

1. Click **Check names are free**. If a name is taken, change the test area name, or click **Edit names**.
2. Choose the addresses in **Choose the address pool (VIP pool)**:
   - Type the **Network (first three parts of the address)**, for example `192.0.2`.
   - Click **Show the address map**. Free addresses are green.
   - Click the first address of the range, then the last one. **Start address** and **End address** fill in.
     Or click **Pick a free block** to let the app choose.
   - Click **Use this range** under the map.

   Use at least 5 addresses. Rule of thumb: at least one address per machine, plus one.

   **A network outside the allowed ranges.** The map still opens, and every address shows as **Not allowed**.
   Click **Allow this network** to add that network (.1 to .254) to **Site settings › Test area › Ranges the pool
   may use**. Use it only if these addresses are free for testing. The old settings are kept as a backup.
3. Click **Set up test area**, then **Set up**. The app runs every step in order. If a name is already taken, the step
   stops and tells you.
4. Under **Space and speed limits**, click **Lift for testing** next to **Speed limits**.

   Or, before **Set up test area**, set **Read speed limit** and **Write speed limit** to 0 under **Edit names**. Then no speed limit is made at all, and there is nothing to lift or put back.

**Why the speed limit must be lifted.** A QoS speed limit caps every result. A QoS policy can also allow a short
"burst" above the limit. Then a short test measures the burst, not the steady speed. Lift the limit for testing. The
app saves the values. Click **Put limits back** when you are done.

**What good looks like.** **All N setup steps are done.** The details show the tenant, the addresses, the folder, the
NFS export, a mount example, the S3 address and the bucket. **Speed limits** says **Off: no speed limit on the folder**.

- **Show logins** shows the test area's admin password and S3 keys. Keep them private.
- **Mount examples** shows a mount command for each NFS version that is on, over TCP and over RDMA, each with
  **Copy**. Use them to mount one machine by hand.
- **S3 sign-in** shows the S3 address, the bucket and the access key. The secret key is hidden; **Show** shows it
  for 30 seconds.
- **Export setup record** saves a record of what was made.
- NFSv4 goals need NFS4 turned on for the folder: **Edit names › Protocols** before setup.

### 3.3 Machines (`#/site/machines`)

**What it does.** It keeps the list of test machines. It connects to them with SSH, checks their software and
installs what is missing.

**What you do.**

1. Click **+ Add machine**. Enter its name, address and how to sign in in the pop-up. Repeat for each machine.
   Each row has **Edit**, **Connect** or **Disconnect**, and **Delete**.
2. Click **Connect all**.
3. Look at the **Missing packages** card. It says **Not checked yet** until a check has run. Click **Check all** to
   connect any machine that is not connected yet and check every machine at once. Then click **Install** for one
   machine, or **Install all**: it lists what goes on which machine and asks before it installs. Each machine shows
   its progress (waiting, running, done or failed). This installs elbencho, fio, iperf3 and the other tools.
   Nothing is installed without you asking.
4. The **VAST NFS driver** column shows if the driver is installed. A new driver is loaded only after the machine
   restarts. Unmount VAST before you remove or reinstall it.
5. Click **Open consoles** (Advanced mode) if you want to watch the machines.

**The coordinator.** The first machine in the list is the coordinator. It sends the commands to the other machines
during a run and adds up the results. It also makes load.

**One machine = one host.** Do not add the same machine twice under two names. Two entries for one host double the
load on one machine and make the results wrong. The environment check warns about duplicates.

**What good looks like.** **N machines · all ready.** Each machine shows its size (cores, GB), its network card and
**ready**.

If a machine cannot connect, click **Details › Test sign-in step by step** to see why.

### 3.4 Network and mounts (`#/site/network`)

**What it does.** It checks the path from each machine to the cluster. Then it mounts the test folder on every
machine. It shows the mount settings and suggests better ones.

**What you do.**

1. Under **Checks for this site**, click **Run all checks**. No test plan is needed. The checks only read; they
   change nothing on the machines or the cluster:
   - **Environment check**: each machine's network card, MTU, software, and whether it reaches the address pool.
   - **Network path**: the largest packet that reaches the cluster (path MTU, with tracepath) and the speed between
     the machines (iperf3, 5 seconds each).

   A progress bar shows each step and each machine while the checks run. Their suggestions are saved for new plans.
2. Look at **Mount settings** and **Suggestions**. Click **Use this** on a suggestion, then **Save mount settings**.
   Only the protocols that are on for the test area are shown.
3. For each NFS version, pick the **Transport**: **TCP**, or **RDMA** with its port (20049 by default). RDMA is a
   transport, not a protocol, and needs RDMA cards and the VAST NFS driver; the checks show **RDMA ready** per
   machine. Get a TCP result first, then compare.
4. Click **Mount** for NFSv3 (and NFSv4 if you test it). Then click **Check**.

The mount settings in plain words:

| Setting | In plain words | Good start |
|---|---|---|
| NFSv3 / NFSv4 | Two versions of the NFS protocol. VAST reports NFSv3 as faster. | NFSv3, unless the customer needs NFSv4 |
| S3 | Object access over HTTP. Nothing to mount. | |
| **Paths per machine (nconnect)** | How many TCP connections one mount uses. One connection carries about 2.5 GB/s, so a fast network card needs several. | 8 per 100 Gb card. The Linux client allows at most 16; the VAST NFS driver allows up to 64. |
| Multipath (**remoteports**, **Use all VIPs**) | With the VAST NFS driver, one mount uses every address of the pool, so every CNode does work. Without it, one mount talks to one CNode. | On, when every machine has the VAST NFS driver |
| Every data port (**localports**) | With the VAST NFS driver, a mount sends its connections out of each listed data port of the machine. Without it, a machine uses one port, so a machine with two 200 Gb ports stops at about one port's speed (about 22 GB/s). Each machine's data ports are found right before it mounts (ip -br addr, ibdev2netdev, ip route get) and shown in its console; the run log shows each machine's final mount command; to keep them fixed, use Network and mounts › Data ports: **Find data ports** fills each machine's box and **Save data ports** keeps them (**Apply local ports** does both in one click), and a saved value wins (empty a box and save to go back to finding them at every mount). The machine also needs ARP set for several ports (over TCP and RDMA): **Set ARP** on Data ports shows the exact sysctl commands and runs them after you confirm, and **Remove ARP** puts the old values back. Over TCP it needs source-based routing as well. On RDMA it lists each machine's interface names (e.g. ens3f0np0~ens3f1np1, the cards whose RDMA port is Up); nconnect is at least 16 per port. | On, when every machine has two or more data ports and the VAST NFS driver |
| **spread_reads, spread_writes** | Lets the reads and writes of one file use all connections. NFSv3 only. | On for NFSv3 with the driver; a plan can measure both (section 4.4) |
| **Read-ahead (KB)** | How much the machine reads ahead for big files. Only buffered reads use it. | 4096 or more; the app uses 16384 |

**What good looks like.** **Mounted on N of N.** The check shows the paths per machine and **spread over every test
address**. Click **Done: go to test plans**.

---

## 4. Test plans

### 4.1 What a test plan is

A **test plan** is a set of goals the customer cares about. It also says:

- the **test tool**: elbencho or fio;
- the **machines** that make load (the first ticked machine is the coordinator);
- the **checks** before the goals: the environment check, and vperfcheck if you want it.

A **goal** is one thing to measure, with a target. It has four parts:

| Part | Example |
|---|---|
| Protocol | NFSv3, NFSv4 or S3 |
| What to measure (area) | read throughput, write throughput, read IOPS, write IOPS |
| Target (at least) | 20 GB/s |
| Minutes | 12 |

Only one test plan runs at a time.

### 4.2 Make a new plan (`#/site/plans/new`)

1. Go to **Test plans** and click **New plan**.
2. **1 · Start from:** pick a ready-made plan, or **Empty plan**.

   | Ready-made plan | Goals |
   |---|---|
   | Throughput baseline | NFSv3 write and read throughput |
   | Small random I/O (IOPS) | NFSv3 4 KiB random writes and reads |
   | Full acceptance test | NFSv3 throughput and IOPS, then S3 throughput |
   | NFSv3 against NFSv4 | The same read and write goals over both NFS versions |

3. **2 · Name, tool and machines:** type the **Plan name**, pick the **Test tool**, tick the **Machines**.
   Leave **Environment check** ticked. Tick **VAST health check (vperfcheck)** for the first plan of a site.
4. **3 · Goals:** enter a target for each goal. Set the minutes (see 4.4).
5. Click **Create plan**.

**Where the targets come from.** Use the customer's sizer figures. If the site has expected figures (set on the
**Reports** screen under **Expected figures**), throughput targets are filled in from them. A plan without targets
is refused with a clear message.

You can also start from **Plan templates** (`#/templates`) in the side menu of All sites. Click **Use in this site**.

**Run the plan from the plan screen.** The bar at the bottom shows **Estimated total time**, **Suggested settings**,
**Save** and **Run plan**. **Run plan** saves your changes first, then starts the run and opens the live run. When the
plan can't run yet, the button is grey and one line under it says why, with a link where it helps. For example:

- **Tick at least one machine under Machines.**
- **The last environment check found problems.** Fix them, or tick **Environment check** so the plan checks first.
- Another plan or a check is running on this site. Only one test runs at a time.

While the plan runs, the button says **Running…** and opens the live run.

### 4.3 elbencho or fio

| | elbencho (recommended) | fio |
|---|---|---|
| How it runs | All machines run as one test, from the coordinator | Each machine runs a fixed fio job at the same time; the results are added up |
| Tuning | Tunes itself round by round: threads, queue depth, block size | No tuning: fixed settings per goal |
| Steady figure and spread | Yes | Yes: 3 timed rounds |
| NFSv3, NFSv4 | Yes | Yes |
| S3 | Yes | No |
| Latency | Yes: average and p50 to p99.9 per round and per goal (from 2.1.15) | Yes: average |
| In the report | Yes | Yes (the figure of the timed run) |

Pick elbencho unless the customer asks for fio. S3 goals always need elbencho.

### 4.4 Goal time: how many rounds the minutes buy

The tuner works in **rounds**. A round runs one setting for the **Round length (seconds)**, 60 s by default.
A goal's minutes, divided by the round length, is about the number of rounds it gets.

A throughput goal needs about 10 to 12 rounds: a baseline, 1 to 3 thread steps, 1 to 3 queue-depth steps, 3 block
sizes, 1 buffered round, and at least 2 rounds at the best settings for a steady figure.

In the Rounds tables (Live run, and each goal's result page), the baseline round is highlighted in amber. A blue
**spread_reads + spread_writes** mark shows the rounds whose NFS mount had those options, and a **comparison** mark
shows the rounds of the with / without spread_reads and spread_writes comparison.

From 2.1.17 the tuner checks that the rounds at the kept settings agree. When they differ by more than 10 %, it runs
up to 2 more rounds at the same settings. With 4 or more rounds, a round more than 20 % from the middle of the others
is left out of the steady figure and marked **outlier**. A goal whose rounds still vary more than 10 % shows **met,
not consistent**. Each round also shows each machine's data-port traffic under Limited by, measured on the machine;
a port that carried almost nothing is shown in red and named in the log.

Before reads that follow writes, a run waits for the cluster to settle: at least 30 s per TB written (the cluster
moves new writes to flash in the background), then until VMS shows the cluster near idle, at most the plan's
**Longest wait for the cluster to settle before reads** (600 s by default, under More settings). Live run shows the
wait and the cluster's current figures. **Files in the dataset** in the elbencho settings card sets how many files
the Auto dataset uses (0 = automatic).

**Recommended minimum time per goal:**

| Goal | Minutes |
|---|---|
| Throughput (read or write) | 12 |
| IOPS (read or write) | 8 |

The ready-made plans start at 8 to 10 minutes. Raise throughput goals to 12 for results you will report. Keep the
round length at 60 s or more.

#### elbencho settings: Auto or Manual

The **elbencho settings** card sits under **Goals**. **Auto** (the default) lets the app pick threads, queue depth and
block size for each goal and tune them; the fields are grey and show what the last run chose. **Manual** runs every
goal with your values as they are, with no tuning: **--iodepth** (I/Os in flight per thread), **--size** (GiB per
file), **-b** (block size), **--threads** (per machine: 256 on 2 machines is 512 threads), **--direct**, **--rand**,
the number of files and their name (file1, file2 …), and **--blockvarpct** (100 = new random data in every block, so
compression and deduplication can't make the writes smaller). The card shows the total data (100 files × 40 GiB =
3.91 TiB), checks it against the space limit, and shows the final write and read commands.

In Auto mode too, every write carries `--blockvarpct 100`, and the run log shows each machine's mount command (with `localports=` when it is on).

**Compare with and without spread_reads and spread_writes** (NFSv3, needs the VAST NFS driver): after the NFSv3
goals, the app mounts again with the other setting and runs each goal's best settings 3 more times. The goal result
shows both figures side by side. The faster setting, at least 3 % faster on average, is saved in the plan and used
from the next run; you can also set it by hand in the same card.

### 4.5 Suggested settings (`#/site/plan/<id>/suggest`)

**What it does.** It turns VAST's testing best practices into suggestions for this plan. It uses what the last
environment check found: the machines' cores, memory, network cards and NFS driver.

**What you do.**

1. On the plan, click **Suggest settings**. If it says **No environment check yet**, click **Run the environment
   check** first. Then click **Find again**.
2. Read each suggestion:
   - **Why**: the reason in one or two sentences.
   - **Now** and **Suggested**: the current and the suggested value.
   - **Sources**: the VAST page or tool document it comes from.
   - **unverified**: we could not confirm it at a primary source. Use your judgement.
3. Click **Apply** on one suggestion, or **Apply all changes (N)**. The changes are saved in the plan.
4. If the app says **Some targets are above what this setup can reach**, read the limit. Then:
   - click **Use realistic goals** to lower the targets to what the setup can reach; or
   - add machines to show what the cluster can do.

**What good looks like.** Only **ok** and **info** items are left, or you know why a **change** item does not apply.

The reasons and sources are explained in [docs/v2/vast-testing-best-practices.md](vast-testing-best-practices.md).

---

## 5. Run a plan

Open the plan and click **Run plan**. You can also run one goal only: **Run one goal only**. The app asks first. Test
data is written to the cluster and removed afterwards. The machines are put back the way they were.

### 5.1 Environment check (`#/site/preflight`)

**What it does.** It is the first step of every plan. It looks at the machines, the network, the mounts, the space and
the cluster, so the numbers are fair and the run can be repeated. It only reads. Nothing is changed.

**The result has three levels:**

| Level | Meaning | What you do |
|---|---|---|
| **Passed** | All good | Nothing |
| **Worth a look** | The plan can run, but a result may be lower than it could be | Read it; fix it if you can |
| **Blocking** | The plan will not start | Fix it, then click **Check again** |

**The usual blockers and their fixes:**

| Blocker | Fix |
|---|---|
| A machine is not connected | **Machines › Connect all** |
| A tool is missing (elbencho, fio) | **Machines › Missing packages › Install all missing** |
| The mount point is in use or not empty | **Network and mounts › Unmount**, or pick another mount point in the plan's **More settings** |
| nconnect over 16 without the VAST NFS driver | Lower **Paths per machine (nconnect)** to 16, or install the driver |
| Two machines are the same host | Remove the duplicate on **Machines** |
| The test area is missing on the cluster (a "View 404" error) | Set up the test area again on **Test area** |
| A speed limit (QoS) on the folder | **Test area › Speed limits › Lift for testing** |

The check also shows:

- **Mount settings for these machines**: click **Use these in the plan** to save them.
- **Goals against what the hardware allows**: the realistic figure for each goal and what limits it. Click **Use
  realistic goals** to lower the targets.
- **What the test will do** and **After the plan**: what is written and what is put back.
- **S3 upload part size** (S3 plans): the size of the test objects and the part size the S3 writes use. S3 allows at
  most 10,000 parts per object, so large objects need large parts; the app picks the size for you.

You can also run the environment check without a plan: **Network and mounts › Checks for this site**.

### 5.2 vperfcheck: VAST's health check (`#/site/vperfcheck`)

**What it does.** vperfcheck is VAST's own test tool. It runs standard profiles (big-file throughput, small random
I/O, latency) from the coordinator against all machines. It shows what the cluster can do from these machines. Then a
low elbencho or fio figure can be told apart from a cluster problem.

**When to run it.** Once per site, before the first plan, and again after you add machines. Tick **VAST health check
(vperfcheck)** in the plan, or open the screen from **Test plans › VAST health check**.

**What you do.**

1. Open the consoles of the machines first. vperfcheck runs over them.
2. Under **Set up vperfcheck**, click **Install or update**.
3. **The coordinator can sign in to the others:** click **Set up**, then **Test**. This makes SSH trust from the
   coordinator to the other machines with its own key. Nothing else is changed.
4. Click **Pre-check**. It tells you what is still needed.
5. **Dataset:** use **Prepare automatically** first, and after adding machines.
6. Click **Run vperfcheck**. The coordinator's console shows each step.
7. **Results package for VAST support** downloads a `.tar.gz` if VAST support asks for it.

The setup steps, **Pre-check** and the run keep going on the app if you reload the page or open another screen. Come
back to this screen to see every step so far.

### 5.3 The live run (`#/site/run`)

**What it does.** It shows the run as it happens. You can close the page, reload it or open another screen; the run
carries on. When you come back, the live run shows everything so far: the chart, the goal and round, the time and
the log. The side menu shows what is running on every screen, with a link back to it. Consoles stay open too, and
reconnect with what they showed before.

**What you see:**

- **Progress**: the step list. The checks first, then each goal.
- **Now**: the goal that is running.
- **Last round**: the figure of the last round, and how far it is from the goal (**N % of the goal**).
- **Steady so far**: the middle of the rounds with the best settings. Until two rounds have the same settings, it
  shows the best round so far.
- **Machines now**: what the machines send and what the cluster sees.
- **Speed over time**: a chart of the machines and the cluster, with a mark for each round.
- **Rounds**: a table with one row per round: protocol, area, threads, queue depth, block size, result, average
  latency, p99 and **vs goal**. Under **Limited by**, each machine's data-port traffic in that round (red: a port that
  carried almost nothing). Marks: **baseline** (the goal's first measurement, highlighted in amber),
  **spread_reads + spread_writes** (the NFS mount had those options), **comparison** (a round of the with / without
  spread_reads and spread_writes comparison) and **outlier** (left out of the steady figure). A legend sits under
  the table.
- **Why the tuner did what it did**: one line per step, with its reason.
- **Commands**: each command (elbencho, fio, vperfcheck, iperf3, mount) is on a card, one option group per line, with
  the main settings in plain words (for example "16 threads per machine"). **Show as one line** shows it as typed;
  **Copy the command** always copies the one-line command. **Show all as one line** and **Show all as multiline**
  switch every card at once; the choice is kept.
- **Full log**: every line of the run with its time. **Copy** puts the whole log on the clipboard; **Export to .txt**
  saves it as `vast-test-bench-log-<site>-<plan>-<run id>.txt`.

**The wait before reads.** Before reads that follow writes, the run waits for the cluster to settle (see 4.4). **Time**
shows **waiting for the cluster to settle before reads**, with the cluster's current figures from VMS. The log says
how long it waited and what it saw.

**The Why lines.** The tuner changes one setting at a time and keeps it only if it helps. Each line says what it
tried and what happened:

| What it tries | In plain words |
|---|---|
| Threads | More parallel workers on each machine. Low concurrency is the most common cause of poor results. |
| Queue depth | More requests in flight per worker. |
| Block size | The size of each read or write: large blocks for throughput, 4 KiB for IOPS. Large sizes are tried first. |
| Buffered round | One read round without direct I/O, so the machine's read-ahead can help (read throughput only). |

**The 3 % rule.** A change is kept only if it is at least 3 % better than the best so far. Smaller gains are not worth
the extra load. Example:

```
threads 32 → 64: 31.2 GB/s, +8.1 % - kept (at least 3 % better)
queue depth 4 → 8: 31.9 GB/s, 2.2 % better but under the 3 % bar - dropped
```

When the time of the goal is nearly used up, the tuner repeats the best settings. Those rounds make the steady figure.

**Buttons during a run:**

| Button | What it does |
|---|---|
| **Skip to next goal** | Ends the current goal after this round and moves on |
| **Skip to next protocol** | Ends the goals of this protocol after this round |
| **Stop and put machines back** | Ends the running round. Then test data is deleted, read-ahead is restored and the test mounts are removed. Goals not finished are marked skipped. |

**The remount proposal.** If a goal is below its target and nothing is full yet (machine CPU, network, QoS, cluster),
the tuner may offer to mount NFS again with more connections. Click **Approve and remount**, or **Skip**. If you do
nothing, it is skipped after the time shown.

**What good looks like.** Each goal ends **met** or **missed**, with a steady figure from 2 or more rounds.

### 5.4 fio runs

A fio goal runs 3 timed rounds with fixed settings, on every machine at the same time. Each round is added up over
the machines. The goal's figure is the middle of the 3 rounds, with the spread. There is no tuning and there are no
Why lines. Open **Watch a machine** to see fio working.

fio uses the site's mount (from **Network and mounts**). Mount the test folder there before you run a fio plan.

---

## 6. Read the results

Open **Results** (`#/site/results`) in the side menu. Each goal shows the steady figure that goes in the report.
Throughput is summed over all machines. Units are decimal: 1 GB/s = 1000 MB/s.

### 6.1 The steady figure and the best round

| Figure | What it is | Use it for |
|---|---|---|
| **Steady result** (steady figure) | The middle value (median) of the rounds that used the best settings | The report and the customer |
| **Best single round** | The highest single round | Information only |

One lucky round is not a fair figure. The steady figure is.

**Aim for 3 rounds at the best settings.** If **Only one round used the best settings** appears, the figure is the
best single round, not a steady figure. Give the goal more minutes and run it again.

### 6.2 Spread: is the figure repeatable?

**Rounds varied by** (spread) = (highest − lowest) ÷ highest, for the rounds at the best settings.

| Spread | Meaning | What you do |
|---|---|---|
| 5 % or less | Repeatable | Report it |
| 5 % to 10 % | Fairly steady | Run the goal again to confirm before you report it |
| More than 10 % | A lot | Something else may have used the cluster or the network. Find out, then run the goal again. |
| "–" or "0.0 %" with one round | Not measured | One round has no spread. Give the goal more minutes. |

From 2.1.17 the tuner checks this itself: rounds that vary more than 10 % get up to 2 more rounds, a round more than
20 % from the others is left out and marked **outlier**, and a goal whose rounds still vary more than 10 % shows
**met, not consistent** instead of **met**.

### 6.3 Met or missed, and "Limited by"

A goal is **met** when the steady figure reaches the target. Otherwise it is **missed** (**below goal**).

The **Goal result** screen (`#/site/goal/...`) says **What held it back**:

| Limited by | In plain words | What to do next |
|---|---|---|
| Client network | The machines' network cards are full | Add machines, or use faster cards |
| A machine's data port (measured) | One data port of a machine ran at its line speed, measured on the machine. "… carried almost nothing" means the machine used one port only. | Turn on localports, press **Apply local ports** and **Set ARP on all** on Network and mounts › Data ports, then run again |
| Client CPU | The machines ran out of CPU before the cluster was busy | Add machines; try RDMA |
| QoS limit | A speed limit on the folder capped the result | Lift the speed limit on **Test area**. It shows only when the result is close to the limit. |
| Probably the cluster (an estimate) | The result is about the cluster's expected figure from the Performance report settings. It is not measured on the cluster. | Check the expected figure with the VAST sizer; look at the CNodes' load in VMS |
| Nothing full yet | Nothing was full: machine CPU, network, QoS and cluster | More threads or more machines may give a higher figure; accept the remount proposal |

### 6.4 Repeat a goal and compare

- On the **Goal result** screen, click **Run this goal again**. It runs only that goal, with the plan's settings.
- On **Results**, **Compare runs** shows the runs of a goal side by side. The figure should hold from run to run.
  **Show all goals** (the first choice) shows every goal in one view: one group per goal, one bar per run, each with
  its own dashed goal line. Throughput goals share one scale; IOPS goals have their own panel.
- **To repeat this exactly** shows the tool, the best settings found and the full **Command**. Click **Copy command**
  to run the same test by hand.

Note: "Run this goal again" tunes again from the start. It can pick other best settings. Compare the
steady figures, not the settings.

### 6.5 Latency

From 2.1.15 every elbencho read and write runs with `--lat --latpercent --latpercent9s 1`. Each round keeps its
average latency and its percentiles (p1, p50, p75, p99, p99.9). A goal's latency is the middle of the rounds with the
best settings, the same rounds as its steady figure. Live run shows the average and p99 per goal and per round; a
goal's result page shows average, p50, p99, p99.9 and the highest. p99 means 99 of 100 reads or writes finished at
least this fast. fio goals report the average latency. An older elbencho without `--latpercent9s` runs without latency
figures, and the run log says so.

The Live run's **Full log** card has **Copy** and **Export to .txt** for the whole log with its times.

### 6.6 Download the figures

**Download as CSV** and **Download as JSON** save the figures of the goals you see.

### 6.7 Export a runbook (repeat the best run by hand)

A runbook is the list of steps that gave a goal's figure, to paste into the machines' terminals yourself: the mount
command of each machine, the test folder, the read-ahead, the elbencho service and hostsfile, the dataset write (for
reads) and the
elbencho command, then clean-up.

- **Export runbook** on a run card: the best read and the best write of that run (every measured goal of the run).
  If the run has no read or no write goal, the runbook says so and names the best one on the site.
- **Runbook of the best runs** at the top of Results: for each goal, the run with the highest steady figure on this
  site, so the read and the write can come from different runs.

"Best" is the **steady figure** (6.1), the figure the report uses; the best single round is shown for information.
The window has **Copy**, **Save as .md** and **Save as PDF** (the same runbook; made by the app, no internet needed).
In the PDF a long command goes over several lines that end in `\`: copy all of its lines together and the shell
runs them as one command. S3 keys are never written; put your own in the two `export` lines.

Each goal's steps work on their own, from a freshly mounted, empty view: right after the mount, a step makes the
test folder `benchmark-test-files` in the mount point, with one folder per protocol inside it (`nfs3`, `nfs4`), and
lets every user write in it, so you can repeat just the write or just the read. The test files stay in that folder,
so the clean-up deletes only it, never the rest of the view. Runs made before 2.1.23 used `vast-bench-nfs3` (or
`vast-bench-nfs4`); their runbooks keep that folder, and the app's clean-up deletes it too. For S3 the runbook names
the bucket, which must already exist (the app makes it when it sets up the site's S3 user).

Under each command a table lists every parameter, its value and what it does. Values the tuner picked say so (or that
they came from the plan's manual elbencho settings), and when the machines' mount commands differ the table names
each machine's value.

The **Word and PowerPoint reports** carry the same runbook when they cover test plan runs: the last chapter in Word,
the last slides in PowerPoint. With several runs, each goal comes from the run with the best steady figure among them.
The runbook shows the machines' addresses, mount commands and paths, so check them before you send a report outside
your team. To keep the deck short, untick **Add the runbook slides** under PowerPoint on the Reports screen: the deck then
has one slide that points to the runbook in the Word report.

Where the commands come from: runs from 2.1.19 keep them with the run. For runs made with 2.1.14 to 2.1.18 they come
from the command log (Logs › Every command on the machines). Anything neither has shows as **not recorded**: the
runbook never rebuilds a command from today's settings.

---

## 7. Report and present

Open **Reports** (`#/site/report`).

1. **1 · What goes in:** tick the plan runs. The newest run of each plan is ticked. Tick **Also add every tuning round
   of these runs** only for an engineering appendix.
2. **2 · Format and labels:** pick **PowerPoint, for a meeting**, **Word, for a written record**, or both. Fill in
   the **Author** and the **Network diagram labels**. Fill in **Expected figures** for the "Estimated vs actual"
   page.
3. **3 · Outline:** check the pages. Click **Make report**.

**The template.** Word reports use the site's template if one is uploaded (**Site settings › Running and reports**).
Click **Download a starter template** to make your own.

**Present on screen.** Click **Present on screen** for the **Presenter view** (`#/site/present`): one goal per page,
with the target, the steady figure and the spread.

**What goes to the customer.**

- The steady figure of each goal, met or missed, the spread, and the test setup.
- Not the passwords, keys or logs.
- The report pages show the steady figure of each goal: for elbencho, the middle of the rounds at the kept settings;
  for fio, the figure of the timed run. The round with the best settings is never the headline.

---

## 8. Clean up and hand over

Do these steps in this order.

1. **Make sure no plan is running.** **Test plans** shows **Running now** if one is.
2. **Put the machines back.** If **Overview** says **The last test left changes on the machines**, click **Put
   machines back**. It stops leftover test services, deletes test data, sets read-ahead back and unmounts the test
   mounts. Results are kept.
3. **Unmount.** **Network and mounts › Unmount all**.
4. **Export the site with its results.** **Overview › Export site › Everything, with results and logs**. Do this
   before you delete any plan: deleting a plan removes its results.
5. **Remove the test area.** **Clean up** (`#/site/cleanup`):
   - Type the site name and the test area name.
   - Click **Look on the cluster**. Looking changes nothing.
   - Read **What will be removed**. Items are removed top to bottom, in reverse order of how they were made. Only
     things this app made are listed.
   - Click **Remove from the cluster now?** and confirm. Cluster items cannot be brought back.
6. **The Recycle bin.** The site moves to **Recycle bin** (`#/recycle`) with its results and reports. Later, **Move to
   Trash** sends the site folder to the laptop's trash. **Check cluster for leftovers** looks for anything an earlier
   clean up left behind.

Every clean up and deletion is written in the **Delete log** on the Recycle bin screen.

---

## 9. Method: why the numbers can be trusted

The app follows VAST's benchmarking guides. These eight rules are behind every steady figure.

| # | Rule | Why |
|---|---|---|
| 1 | **Warm up first.** A baseline round comes before the tuning, and fio skips its first 10 s. | The start of a test is slower and not typical |
| 2 | **Rounds of at least 60 s.** | Shorter rounds measure the start-up and the QoS burst |
| 3 | **A large enough dataset.** About 4 TB per DBox, and more than 2 × the machines' total memory. | Reads must come from the drives, not from SCM or the machines' memory |
| 4 | **Direct I/O.** Every round but one buffered read round. | The figure is the storage, not the machine's memory |
| 5 | **QoS off.** Lift the speed limit for testing. | A limit or a burst changes the figure |
| 6 | **The same machines for every run.** | Results from different machines cannot be compared |
| 7 | **Repeat and take the middle.** The steady figure is the median of the rounds at the best settings, with the spread. | One lucky round is not a fair figure |
| 8 | **Check the network first.** The environment check and vperfcheck come before the goals. | Storage cannot be faster than the network |

The tuner sizes the read dataset at about 4 TB per DBox, and at least twice the machines' memory. If writing it would
take too long, it writes less and says so in the run log. For a formal acceptance test, check the dataset size there.

The full list of rules, with their sources, is in
[docs/v2/vast-testing-best-practices.md](vast-testing-best-practices.md).

---

## 10. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| The app does not open | Python is missing or too old | Install Python 3.10 or newer and start again |
| **Test connection** fails | VPN off, wrong address, expired token | Connect the VPN; check the address in a browser; get a new token |
| "View: GET /views/10/ failed (404)" | The test area is missing on the cluster, for example after a cluster reset | Set up the test area again on **Test area** |
| A setup step stops: name already taken | The name was used before | **Check names are free**, then change the test area name |
| The environment check says two machines are duplicates | One host was added twice under two names | Remove one of them on **Machines** |
| A plan is refused: no targets | The goals have no target and the site has no expected figures | Enter a target for each goal |
| A machine cannot connect | Address, port, user or password is wrong | **Machines › Details › Test sign-in step by step** |
| A mount fails: "incorrect mount option" | The VAST NFS driver is not loaded, or nconnect is over 16 without it | Install the driver and restart the machine, or lower nconnect to 16 |
| "Stale file handle" | The folder was removed or made again on the cluster while it was mounted | **Network and mounts › Unmount all**, then **Mount** again |
| A low result with spread above 10 % | Other traffic on the cluster or the network | Check the cluster's other traffic on the live chart; run the goal again at a quiet time |
| A low result, Limited by: Client network | Too few machines or slow cards | Add machines |
| A low result, Limited by: Nothing full yet | Too few connections or threads | Apply the suggested settings; accept the remount proposal; give the goal more minutes |
| "Only one round used the best settings" | The goal time was too short | Give the goal more minutes (12 for throughput) |
| A new test cannot start: changes left on the machines | The app stopped in the middle of a test | **Overview › Put machines back** |
| S3 goals end "not measured": "multi-part upload would exceed 10,000 parts" | 2.1.3 or older used too small a block size for large S3 objects | Use 2.1.4 or newer; it picks the part size itself. In the **Elbencho S3 Write** preset, use a block size of at least the object size ÷ 10,000 |
| **Run plan** is grey | The plan can't run yet | Read the line under the button; it says why and links to the fix |

**Logs.** **Logs** (`#/site/logs`) lists everything the app did on this site. Pick a log on the left to read its
commands and output on the right. Failed logs are marked and open at the error. Use **Find in this log**, **Wrap
long lines**, **Copy** and **Download**. The up and down arrow keys move through the list.

**Every command on the machines** (bottom of Logs) lists each command the app or a person ran on a machine: test rounds, mounts, port detection, elbencho services, checks, buttons and lines typed in a console. Each line shows the time, the machine, who or what started it (with the protocol, goal and round), the exit code, the time taken and, when opened, the output. Filter by machine, search, or tick **Failed only**. A line typed at a password prompt is logged without its text. Command cards have **Show all as one line** and **Show all as multiline**; the choice is kept.

---

## 11. Glossary

| Term | Meaning |
|---|---|
| **Site** | One customer cluster, with its settings, test area, machines, test plans and results. One folder on your laptop. |
| **Test plan** | A set of goals, with the test tool, the machines and the checks before the goals. |
| **Goal** | One thing to measure: protocol, area (read or write, throughput or IOPS), target and minutes. |
| **Machine** | A test client: a Linux machine that makes load against the cluster. |
| **Coordinator** | The first machine of a plan. It sends the commands to the others and adds up the results. |
| **Round** | One run of the test tool with one set of settings, for the round length (60 s by default). |
| **Steady figure** | The middle value (median) of the rounds that used the best settings. This is the figure to report. |
| **Spread** | How much those rounds varied: (highest − lowest) ÷ highest. 5 % or less is repeatable. |
| **Address pool** | The VIPs of the test area (VIP pool). The machines reach the cluster through them. |
| **Test area** | The tenant, logins, address pool, folder (view) and bucket the app makes for testing. |
| **VMS** | VAST Management Service: the cluster's management address and API. |
| **VIP** | A virtual IP address of the cluster. Each VIP is served by a CNode. |
| **CNode** | A compute node of the cluster. It serves the protocols (NFS, S3). |
| **DBox** | A storage enclosure with the drives. |
| **SCM** | Storage-class memory: the fast write buffer in the DBoxes. |
| **QoS** | A speed limit on the folder (Max, Burst and Credit). Lift it for testing. |
| **nconnect** | How many TCP connections one NFS mount uses. Shown as **Paths per machine** or **Connections per mount**. |
| **remoteports** | A VAST NFS driver option: one mount uses every VIP of the pool (multipath). |
| **spread_reads, spread_writes** | VAST NFS driver options for NFSv3: one file's reads and writes use all connections. |
| **Read-ahead** | How much the machine reads ahead for big files. Only buffered reads use it. |
| **Direct I/O** | Reads and writes that skip the machine's memory cache, so the figure is the storage. |
| **Queue depth** | How many requests one worker keeps in flight at the same time. |
| **Threads** | How many parallel workers run on each machine. |
| **Block size** | The size of each read or write: 1 MiB or more for throughput, 4 KiB for IOPS. |
| **Throughput** | Data per second (GB/s), with large blocks. |
| **IOPS** | Reads or writes per second, with small blocks. |
| **elbencho** | The test tool the tuner uses. It runs all machines as one test and also tests S3. |
| **fio** | A widely known Linux test tool. In this app it runs one fixed job per goal. |
| **vperfcheck** | VAST's health check: standard profiles run with elbencho. |
| **Advanced mode** | Shows consoles, commands and raw settings. Switch at the bottom of the side menu. |

---

## 12. Record sheet

Fill in one sheet per site and plan. Keep it with the report.

| Item | Value |
|---|---|
| Site name | |
| Customer and location | |
| Tester and date | |
| VMS address and software version | |
| CNodes / DBoxes | |
| Test area name and address pool | |
| Machines (count, cores, memory, network card) | |
| VAST NFS driver on every machine (yes or no) | |
| Mount options (nconnect, remoteports, spread, read-ahead) | |
| QoS lifted (yes or no) | |
| Test plan name and tool | |
| vperfcheck run (yes or no, figures) | |

| Goal | Target | Steady figure | Spread | Rounds at best settings | Met or missed | Limited by | Notes |
|---|---|---|---|---|---|---|---|
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |

---

## 13. Known limits of 2.1.19

These limits are still open. Each one is tracked in the project's Notion. Check the CHANGELOG for what a later
version fixed.

- **One test plan runs at a time.** The classic screens also refuse to start a test while a plan runs.
- **iperf3 measures the speed between the machines only.** The network path check runs iperf3 (4 streams, 5
  seconds) between the machines. It does not yet measure the data network from each machine to a CNode address.
- **A few messages stay in English.** From 2.1.18 the run log, the **Why** lines and the common check details show in
  your language. Commands, machine, port and file names stay as they are, and rarer messages from the app (some
  advice reasons and check details) are still in English. The translations still need a review by native speakers.
- **The site clean-up stops if you reload its page.** Removing the test area from the cluster runs only while the
  **Clean up** page is open. Tests, checks and vperfcheck keep running.
- **The deck shows drawings of the screens**, not screenshots.
- **The runbook and its new labels are in English.** The runbook (6.7) is written in English in every language, and
  its buttons wait for the next translation pass.
