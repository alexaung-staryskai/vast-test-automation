# First test: a runbook for new users of VAST Test Bench

> **Using VAST Test Bench 2 (the new screens)?** Follow the short path below, then read the full
> [Tester Manual](docs/v2/manual.md) for each screen. The rest of this runbook, from "This runbook takes you
> through", describes the classic screens, which stay at `/classic` with the same settings.

## First test with VAST Test Bench 2

The same test as below, on the new screens. Each step names the screen and what you should see.

1. **Start the app and open a site.** Run `./run.sh` (Windows: `run.bat`). On **All sites**, click **+ New site**,
   give it a name and open it.
2. **Get ready › Cluster.** Enter the VMS address and pick how you sign in: an API token, or a user name and
   password. Only the fields for the method you pick are shown. Click **Test connection**; you should see the cluster
   name and version.
3. **Get ready › Test area.** Type the network of the test addresses (the first three parts, for example
   `192.0.2`), open its map, then click the first and the last free address of your range. Start and End fill in.
   If the network is refused, add it first under **Site settings › Test area › Ranges the pool may use**. Pick the
   protocols (NFSv3, NFSv4.1, S3) and run the setup steps. When they are done, the screen shows a **Mount examples**
   card (for each NFS version that is on, one over TCP and one over RDMA, each with Copy) and an **S3 sign-in** card (the secret key is hidden
   until you click Show).
4. **Get ready › Machines.** Click **+ Add machine** and fill in the pop-up for each client. Use **Connect all**.
   The **Missing packages** card shows what each machine still needs; click **Install all missing**.
5. **Get ready › Network and mounts.** In **Mount settings**, choose TCP or RDMA for each NFS version that is on
   (RDMA uses port 20049 unless your cluster uses another). Check the **Mount command preview**. Then click
   **Run all checks**: the environment check and the network path check (path MTU and iperf3 speed between the
   machines) run without a test plan. Fix anything marked red; the suggestions are saved for new plans.
6. **Test plans › + New plan.** Pick elbencho or fio, add goals (for example read and write throughput) and save.
   Each goal reports the median of at least 3 rounds and its spread.
7. **Run the plan**, watch the live screen, then open **Results** and **Report** to download the PowerPoint or Word
   report.
8. **Clean up.** The plan puts the machines back as it found them. On **Network and mounts**, **Unmount all**
   removes any mounts you made by hand; **Machines › Disconnect all** closes the consoles.

Settings backups: every save keeps the earlier file in `config-backups`. To go back, open
**Site settings › Text (YAML)** (Advanced mode) and click **Restore** next to a backup.

---

## Classic screens

This runbook takes you through one complete test with the app, from an empty laptop to a performance report. At
the end you will have:

- a tenant onboarded on the VAST cluster (VIP pool, quota, QoS, S3 user, view), with every step checked by the API;
- two or more Linux clients with the right packages, the view mounted over NFSv3;
- a baseline elbencho write and read result;
- an automatic tuning run (Auto Performance Workbench) towards your targets;
- two target scenarios: one run that falls behind its target and one that meets or beats it, each with its cause
  and its next step;
- a PowerPoint / Word performance report, and the clients left as you found them.

Plan **about half a day** the first time: most of it is waiting for package builds, the client reboot and the test runs.
Each step below says what to do, what you should see, and what to do when you don't. Write your results in the
[record sheet](#record-sheet) at the end as you go. The [configuration reference](#configuration-reference) at the very
end lists every setting of the ⚙ Configuration tab, with the defaults and the commands they produce.

> **Safety first.** This app creates and deletes objects on a real VAST cluster and runs commands as root on the
> clients. Use a lab or POC cluster, agree the tenant name and the VIP range with the cluster owner, and never point it
> at production data. Run it on your own trusted laptop and close it when you are done.

---

## 0. Before you start

Tick every line before step 1. Most first-time problems come from one of these.

**Your laptop**

- [ ] Python 3.10 or newer (`python3 --version`; Windows: tick *Add python.exe to PATH* when installing).
- [ ] Internet access for the first start (Python packages), or `HTTPS_PROXY` set if you are behind a proxy.
- [ ] The customer / lab VPN connected: you can open the VMS web UI in your browser.
- [ ] Chrome (the browser the app is tested with).

**The VAST cluster**

- [ ] The VMS address, e.g. `https://vms.example.com`.
- [ ] Either an **API token** or a VMS **user name and password** with rights to create tenants.
- [ ] A **free VIP range** of at least 5 IPs on the data network, agreed with the cluster owner.
- [ ] A **tenant name** nobody else uses (e.g. `acme-poc-01`).
- [ ] The cluster's **expected performance** (read / write GB/s) from the sizing or the VAST quote. You need it for the
      realistic targets and the report.

**The test clients** (at least 2 Linux hosts)

- [ ] SSH access: host, port, user, password. The user is root, or can `sudo`.
- [ ] Reach the cluster's data VIPs (NFS on port 2049, S3 on 80 / 443).
- [ ] Reach each other on TCP ports **1617** and **1619** (elbencho's distributed services).
- [ ] Internet access to `github.com` and `vastnfs.vastdata.com` (elbencho and the VAST NFS driver are installed from
      there), or both already installed.
- [ ] You are allowed to **reboot** them (needed once to load the VAST NFS driver).
- [ ] Note each client's data NIC speed (e.g. 100 or 200 Gb/s). The app reads it too, but it helps to know.

**Optional: practise without a cluster.** The app ships with a fake VMS and fake SSH clients. Use them to learn the
screens before you touch a real cluster (see *Trying it without the VPN* in the [README](README.md)):

```bash
.venv/bin/uvicorn dev.mock_vms:app --port 9443 &
.venv/bin/python dev/mock_ssh.py 2222 &
.venv/bin/python dev/mock_ssh.py 2223 &
./run.sh dev/mock-site          # opens http://127.0.0.1:8090
```

---

## 1. Start the app

| | |
|---|---|
| **Do** | macOS: double-click `run.command` (or `./run.sh`). Windows: double-click `run.bat`. Linux: `./run.sh`. |
| **Expect** | The first start takes 1-2 minutes (it creates `.venv` and installs packages). The browser opens **http://127.0.0.1:8080** with the **📁 Test site** tab. |
| **If not** | *Python not found*: install Python 3.10+ and start again. *Port in use*: the app is already running; the script opens it. Another port: `./run.sh --port 8081`. |

Optional: pick your language with the picker at the top right (English, 简体中文, 繁體中文, Bahasa Indonesia, 한국어,
日本語). Commands and console output stay in English.

## 2. Create a test site

A test site is one folder under `sites/` that holds everything about this test: configuration, tenants, logs and results.

| | |
|---|---|
| **Do** | **＋ New Test Site** → name it after the customer and date (e.g. `ACME POC Dec 2026`), add a description, start from **Example configuration** (or a template for your lab) → **Create and open**. |
| **Expect** | The site name shows in the header and all tabs become available. |

## 3. Connect to the VMS (tab ①)

| | |
|---|---|
| **Do** | Tab **① Onboarding & API tests** → **VMS connection**: enter the VMS URL, the API base path (`/api/v8` on VAST 5.5), the authentication (API token, or user name / password) → **Test connection** → **Save**. |
| **Expect** | A green result with the cluster name and version. |
| **If not** | *Timeout / connection refused*: check the VPN and the URL. *401 / 403*: wrong token or user, or the user lacks rights. *Certificate error*: lab clusters often use self-signed certificates; untick **Verify SSL certificate** in the VMS connection for this site. |

Tip: to keep the token out of the file, enter `${env:VMS_API_TOKEN}` and start the app with
`export VMS_API_TOKEN=...`.

## 4. Plan the tenant (tab ①)

| | |
|---|---|
| **Do** | Fill in the boxes: **Tenant** (name), **Users**, **VIP Pool** (number of IPs, subnet CIDR, VLAN), **Quota**, **QoS**, **View Policy**, **View** (tick the protocols you will test: NFS, and S3 if needed; NFS4 is off by default). |
| **Do** | On the VIP pool IP map, pick where the block starts (click a free IP), or type the **Start IP – End IP** range you agreed. |
| **Do** | **Check availability** next to the tenant name. |
| **Expect** | Every name is *available*. IPs used by other VIP pools are shown as used and can't be picked. |
| **If not** | A name is taken: change it, or ask the owner. *Could not be confirmed* means the VMS didn't answer; check step 3. |

**For a first test, set QoS and quota generously or leave them off**, so they don't limit the performance results. Note
what you set; it belongs in the report.

**💾 Save as site defaults** keeps these settings in the site's `config.yaml`.

## 5. Create the tenant (tab ①)

| | |
|---|---|
| **Do** | **Create Tenant**. |
| **Expect** | The steps run in order: VIP check → tenant → admin role → tenant admin → VIP pool → quota → QoS → S3 user and keys → view policy → view. Each turns green after the app has read the object back. **🔑 Credentials** shows the generated admin password and S3 keys. |
| **If not** | The run stops at the failed step with the VMS's answer. Fix the cause (usually a name or IP conflict) and run that step again. **🧹 Cleanup** removes what was created, in reverse order. |

Then open **🏢 Tenants** → your tenant's card → **✓ Verify on VMS**. Every object should be found. The card also
shows the NFS export, a mount example, the S3 endpoint and the bucket.

## 6. Add the clients and open their consoles (tab ②)

| | |
|---|---|
| **Do** | Tab **② Clients · Mount · Performance** → add each client (name, host, port, user, password) → **🔌 Test** on each. |
| **Expect** | The test goes green step by step: host name → SSH port → login → a command → sudo. |
| **Do** | Open **one console per client** (pick the client → **+ Add console**, or **Open all configured** once). Tick ✓ the consoles you want to use. |
| **Expect** | Each console says *connected* and shows a shell prompt. |
| **If not** | *Connection refused / timeout*: VPN, firewall or wrong port. *Permission denied*: user or password. *sudo* fails: the user needs sudo rights. |

**Keep exactly one ticked console per client.** Two consoles on the same client run the same test twice on the same
files and give wrong results.

## 7. Install the packages and the VAST NFS driver (tab ②)

The default mount uses VAST multipath (`remoteports` over the whole VIP pool), which needs the **VAST NFS driver**.

| | |
|---|---|
| **Do** | **Presets → Client Cmds → Check packages**. |
| **Expect** | A table per client: elbencho, vastnfs, the NFS utilities and the system tools, each *installed* or *missing*. |
| **Do** | **Install missing** (all ticked clients). |
| **Expect** | The packages install. The VAST NFS driver is **built for the running kernel**, which takes several minutes per client. |
| **Do** | **Reboot the clients** (`sudo reboot` in each console), then **↻ Reconnect** each console after a minute or two. |
| **Do** | **Check VAST driver version**. |
| **Expect** | A driver version on every client. |
| **If not** | *No internet on the client*: install elbencho and vastnfs by hand, or ask for a proxy. *Build fails*: the kernel headers for the running kernel are missing; install them and retry. No version after the reboot: the client booted another kernel; check `uname -r`. |

Also run **Presets → Client Cmds → Pre-checks** and **Connection → Ping VMS with VIP**, and keep the output: it records
the client OS, NICs and reachability for the report.

## 8. Mount the view over NFSv3 (tab ②)

| | |
|---|---|
| **Do** | **Presets → File System → NFSv3 → Mount**. |
| **Expect** | The view is mounted at `/mnt/vast` on every ticked client. |
| **Do** | **Mount Status**. |
| **Expect** | The mount, with `vers=3`, `nconnect` and `remoteports=<first VIP>-<last VIP>` in its options. |
| **Do** | **Set Read-ahead**. |
| **If not** | *incorrect mount option*: the VAST NFS driver isn't loaded; go back to step 7 and reboot. *Timed out*: the client can't reach the VIPs on 2049. *Access denied*: the view policy doesn't allow the clients' network. |

## 9. Baseline: one elbencho write and read (tab ②)

A short manual run first proves that the path works end to end and gives you a number to compare with.

| | |
|---|---|
| **Do** | Check the size first: **⚙ Configuration → elbencho (NFSv3)**. The example writes 32 threads × 8 files × 4 GiB = **1 TiB per client**. For a first run, make it smaller (e.g. 2 GiB files) so it finishes in minutes, and check it fits the quota. |
| **Do** | **Presets → Performance Test → NFSv3 → Elbencho Auto Write/Read**. |
| **Expect** | The write runs, the app idles (30 s by default), then the read runs. The result is in **Performance results** (summed across clients, GB/s), **🗒 Logs** and **📈 Chart**. |
| **If not** | *is not mounted - run Mount NFSv3 first*: step 8. Very low numbers: check that `Mount Status` shows `nconnect` and `remoteports`, and that QoS is off. |
| **Then** | **Presets → Utilities → Delete Elbencho Files**, so the next test starts on an empty view. |

**Optional, S3:** **Presets → Performance Test → S3 → Elbencho S3 Write**, then **Read**. The defaults are very large
(32 TiB). For a first run, set e.g. `file[1-16]` at `1g` in the dialog. The objects stay in the bucket: they are not
deleted by *Delete Elbencho Files*.

## 10. Automatic tuning: Auto Performance Workbench

The workbench mounts its own copy of the view, then runs elbencho round after round, changing threads, queue depth and
block size, keeping what is faster, until the time budget is used up. At the end it puts the clients back as they were.

**10.1 Settings**

| | |
|---|---|
| **Do** | Tab **🧪 Auto Performance Workbench**. **① Clients**: tick the clients; pick the coordinator (it sends the commands and generates load too). |
| **Do** | **② Protocols**: tick NFSv3 (and NFSv4 / S3 if the view has them; *on the view* must be green). Keep the default path `/mnt/vast-bench-nfs3`. Leave **nconnect** empty for now; the check suggests a value. **Budget** = minutes of tuning per protocol; **15 min** is fine for a first run. |
| **Do** | **③ Targets**: tick read and write throughput, and enter the expected GB/s from the sizing. |
| **Do** | **④ Timing**: keep the defaults (round length, cool-downs). Cool-downs don't use up the budget. |

**10.2 Check the environment**

| | |
|---|---|
| **Do** | **🔍 Check environment**. Nothing is changed on the clients. |
| **Expect** | A plan, then the **Environment check**: a green banner, the clients matrix, the VMS, **Mount settings for this environment** and **Targets against what the hardware allows**. |
| **Do** | If **⚙ Use suggested mount settings** appears, read the reasons and click it: it sets nconnect, spreading over all VIPs and read-ahead for your network, and checks again. |
| **Do** | If **🎯 Use realistic targets** appears, your target is above what the network or the cluster allows. Use it, or keep yours knowing it won't be reached. |
| **If not** | Red items say what to fix: a path already mounted, a port in use, elbencho missing, the protocol not on the view. Fix it and **↻ Check again**. |

**10.3 Run**

| | |
|---|---|
| **Do** | **▶ Start automatic testing**. |
| **Expect** | The services start, the view is mounted, a dataset is written (it counts as the first write round), then the rounds run. The **Live** card shows the clients' and the cluster's throughput every second, with round markers and your target as a dashed line. The rounds table shows every round's settings, result, client CPU, what limited it and the **exact elbencho command** (📋 copies it). |
| **Expect** | A 🎯 message when a target is reached; the workbench keeps pushing until the budget is used up. |
| **If asked** | *Remount with nconnect=16?*: approve it if the clients' network and CPU are not saturated. It's skipped after 3 minutes. |
| **When done** | The phase is *finished*, the clients are unmounted and restored, and **📊 Performance report** is offered. |

**Stopping:** **■ Stop & restore** (Live card) stops the round, deletes the dataset, restores read-ahead and unmounts.
If a client's console dropped, the app can't restore it: reconnect the console in tab ② and click **Restore clients**.
A new test can't start until every client is restored.

**Reading the result:** *Limited by* tells you what to look at next:

| Limited by | Meaning | What to try |
|---|---|---|
| clients' network | The clients' NICs are nearly full. | More clients, or faster NICs. The cluster can do more. |
| client CPU | The clients' CPUs are busy. | More clients, or fewer threads with more queue depth. |
| QoS | The view's QoS limit is reached. | Lift QoS on the tenant card (🏢 Tenants) for the test. |
| cluster | At the cluster's expected performance. | You've reached what was sized. |
| nothing saturated yet | More parallelism may help. | A longer budget, more clients, or a higher nconnect. |

## 11. Target scenarios: below the target, and at or above it

A POC result is one of two stories: *we fell short, and this is why*, or *we reached the target, and this is how far
it goes*. Run both once on purpose, so you know what each looks like in the app before it happens for real. Each
scenario is one workbench run (step 10) with different targets. The clients are restored after each run.

Before both: tick only **NFSv3** and only **Read throughput** and **Write throughput**, set the **Budget** to 10-15
minutes, and run **🔍 Check environment** once without changing anything. Note the **Realistic** value of each target
card (*Targets against what the hardware allows*): call it **R** below.

### Scenario A: falling behind the target

**Goal:** see how the app reports a shortfall, names the cause, and proposes a fix.

| | |
|---|---|
| **Set up** | Set both targets **well above R**, e.g. 1.5 × R (R = 30 GB/s → target 45 GB/s). Do **not** click **🎯 Use realistic targets**. |
| **Optional** | To see a known cause named, add **one** limit on purpose: turn the tenant's **QoS** limits on (🏢 Tenants → tenant card → QoS switch; they are the limits set at onboarding, e.g. 500 MB/s read) → *Limited by: QoS*; or tick **one client** only → *clients' network* or *client CPU*. Undo it afterwards. Run **↻ Check again** after a QoS change, so the workbench reads the new limit. |
| **Check environment** | The target cards are amber, **above what's realistic**, and say which ceiling is the lowest (clients' network, cluster front-end, the cluster's expected performance, or QoS). |
| **Run** | **▶ Start automatic testing**. |
| **Expect, each round** | **vs target** in amber, below 100 %. **Limited by** names a cause: *QoS*, *clients' network*, *client CPU*, *cluster*, or *nothing saturated yet*. |
| **Expect, no 🎯** | No *target reached* message in the log. The search goes on until the budget is used up (threads → queue depth → block size → buffered reads, then the best settings again). |
| **Expect, maybe** | **Remount with nconnect=16?**, only when the best round is below the target, **nothing** is saturated, and nconnect is under 16. Approve it to see if more connections close the gap, or skip it. |
| **Expect, at the end** | The rounds table's summary line ends in **✗**: *best X / target Y ✗*. The best round's *Limited by* is the cause to report. |

**Pass criteria**

- [ ] The run finished by itself when the budget was used up, and the clients were restored (no leftover changes).
- [ ] Every round has a result, a *vs target* below 100 % and a *Limited by*.
- [ ] If you added a limit, *Limited by* names it (QoS limit → *QoS*; one client → *clients' network* or *client CPU*).
- [ ] The remount proposal appeared only when nothing was saturated.

**What to report.** The gap and its cause, and the next step from the table below.

| Best round limited by | Say in the report | Next step |
|---|---|---|
| clients' network | The clients' NICs are full at X GB/s; the cluster wasn't the limit. | More or faster clients; check MTU 9000. |
| client CPU | The clients' CPUs are busy at X %. | More clients; fewer threads with more queue depth. |
| QoS | The tenant's QoS limit caps the result. | Lift QoS for the test, or report the result as capped. |
| cluster | The cluster delivered its expected performance. | The target is above what was sized: revisit the sizing. |
| nothing saturated yet | Not enough parallel load to saturate anything. | Longer budget, more clients, nconnect 16, spread over all VIPs. |

### Scenario B: meeting or beating the target

**Goal:** see the app recognise a reached target and keep pushing to show the headroom.

| | |
|---|---|
| **Set up** | Undo any limit you added in scenario A (QoS switch off, all clients ticked). Set both targets **at or below R**: click **🎯 Use realistic targets** (only shown when a target is above R), or type about 70-80 % of R. |
| **Check environment** | The target cards are green, **realistic**. If **⚙ Use suggested mount settings** appears, use it. |
| **Run** | **▶ Start automatic testing**. |
| **Expect, first** | The dataset write counts as the first write round; it may already reach the write target. |
| **Expect, 🎯** | In the log, once per area: *🎯 NFSv3 Write throughput: target X reached (Y) - pushing further until the time is up.* **vs target** turns green, 100 % or more. |
| **Expect, after 🎯** | The rounds go on until the budget is used up: the workbench looks for the highest figure, not just the target. There is **no** remount proposal (it is only offered below the target). |
| **Expect, maybe** | *Limited by: … already N % of the expected … (the Performance report's expected figure is too low)*. The cluster did more than the expected figure in the report settings. Correct it in the report window (step 12) before you build the report. |
| **Expect, at the end** | The summary line ends in **✓**: *best X / target Y ✓*. |

**Pass criteria**

- [ ] A 🎯 *target reached* message for each area, and rounds continued after it until the budget was used up.
- [ ] The best result is at or above the target (*vs target* ≥ 100 %, green).
- [ ] The clients were restored at the end.
- [ ] If the expected figure was too low, it was corrected before the report.

**What to report.** The best figure, how far above the target (%), and the **exact elbencho command** of the best round
(📋 in the rounds table), so anyone can repeat it. Say what limited the best round: if it was *clients' network* or
*client CPU*, the cluster has more headroom than this test shows.

### Compare the two runs

| | Scenario A (below) | Scenario B (at or above) |
|---|---|---|
| Target card at the check | amber, *above what's realistic* | green, *realistic* |
| vs target per round | amber, < 100 % | green, ≥ 100 % once reached |
| 🎯 message | none | once per area |
| Remount proposal | possible (nothing saturated, below target) | never |
| After the target | - | keeps pushing until the budget is used up |
| Summary line | *best X / target Y ✗* | *best X / target Y ✓* |
| Report message | the gap, its cause, the next step | the result, the headroom, the command |

## 12. The performance report

| | |
|---|---|
| **Do** | **📊 Performance report** (workbench header, or **Performance results** in tab ②). Tick the runs to include (the workbench pre-ticks its rounds). |
| **Do** | Enter the **expected** read / write figures and where they come from, and the switch names for the network diagram (they are saved per site). |
| **Do** | Pick PowerPoint, Word or both → build. Optional: upload your company's Word template first in **⚙ Configuration → Report template**. |
| **Expect** | The files are saved in the site's `results/` folder and listed in **🗒 Logs**, where you can download them. The deck has the network architecture, the data path, highlights, estimated vs actual, per-run and per-client throughput, the cluster's own figures and latency. |

Read the report once before you send it: check the expected figures, the QoS / quota note and the client list.

## 13. Clean up and hand over

| | |
|---|---|
| **Do** | Tab ②: **Utilities → Delete Elbencho Files**, then **File System → NFSv3 → Unmount**. |
| **Do** | Tab 🧪: the workbench shows no leftover changes (if it says *The last test left changes on the clients*, click **Restore clients**). |
| **Do** | Lift any QoS / quota switch you changed back to its value (🏢 Tenants). |
| **Do** | **📁 Test site** → your site → **⤓ Download with results**, and keep the zip with the report. |
| **Later** | When the POC is over and the owner agrees: **🧹 Cleanup** (tab ①) removes the tenant's objects, or **Delete site** removes everything on the VMS and keeps the site's records. Both ask you to confirm by typing names. |
| **Finally** | Stop the app: `stop.command` / `stop.bat` / `./stop.sh`, or Ctrl+C in its window. |

---

## Record sheet

Copy this table into your notes and fill it in as you go.

| Item | Value |
|---|---|
| Date, tester | |
| Test site name | |
| VMS URL, VAST version | |
| Cluster (CNodes / DNodes or EBoxes, front-end ports) | |
| Tenant, view path, VIP range | |
| QoS / quota during the test | |
| Clients (name, OS, kernel, cores, memory, data NIC speed) | |
| VAST NFS driver version | |
| Mount options (from Mount Status) | |
| Expected read / write GB/s (source) | |
| Baseline elbencho write / read GB/s (step 9) | |
| Workbench best write GB/s, round, command | |
| Workbench best read GB/s, round, command | |
| Scenario A: targets, best write / read, % of target, limited by | |
| Scenario B: targets, best write / read, % of target, limited by | |
| What limited the best rounds | |
| Report file names | |
| Clean-up done (files deleted, unmounted, restored, zip saved) | |

## Quick troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| The app doesn't open | Python missing or too old | Install Python 3.10+ and start again |
| *Test connection* times out | VPN off, wrong URL | Connect the VPN, check the URL in a browser |
| A tenant step fails with *already exists* | Name used before | Change the name, or set `provisioning.on_existing: reuse` |
| Console *Connection refused* | SSH port / firewall | Check host, port and that sshd runs |
| *incorrect mount option* | VAST NFS driver not loaded | Install missing → reboot → Check VAST driver version |
| Mount hangs | Client can't reach the VIPs on 2049 | Check routing and firewalls on the data network |
| Very low throughput | QoS on, a plain mount, or one client | Lift QoS, check `nconnect` / `remoteports` in Mount Status, add clients |
| Results look doubled or wrong | Two consoles on one client | Keep one ticked console per client |
| Workbench: *port in use* | An elbencho service left running | Wait for the old run to end, or stop it in the console (`elbencho --quit --hosts 127.0.0.1:1619`) |
| Workbench: *Restore clients* won't finish | A client's console is disconnected | Reconnect it in tab ②, then **Restore clients** |
| The version badge is amber | A newer version was pulled | Click it, or **🔄 Restart app**, when nothing is running |


---

## Configuration reference

Everything the app runs comes from the site's `sites/<site>/config.yaml`, edited in the **⚙ Configuration** tab. Use
this section to troubleshoot a command ("what exactly did it run?") and to **standardise** tests: the same settings on
every site give results you can compare.

### The ⚙ Configuration tab, top to bottom

| Area | What it is |
|---|---|
| **Header bar** | **Form** / **YAML** switch, **● unsaved changes**, **Validate**, **Revert**, **💾 Save**. These buttons save the section cards. |
| **Overview** | Seven read-only summary tiles: **VMS** (URL, API path, auth type), **Tenant** (name, number of onboarding steps), **VIP pool** (IP count, ranges), **Clients** (count, hosts), **Mount** (mount point, read-ahead, VIP mode), **Packages** (count, names), **Execution** (delay, timeout). They update as you type; check them before you save. |
| **Section cards** | One fold-out card per top-level section of `config.yaml`, in the file's order (`app`, `vms`, `vars`, `vip_pool`, `tenant_admin`, `provisioning`, `ssh`, `clients`, `vperfcheck`, `packages`, `execution`, `command_groups`, …). The card's title is the section name with a one-line description; `vms` and `vip_pool` are open at first, and the cards you open stay open while you edit. |
| **Mount and elbencho cards** | Five cards where the `mount` section would be: **Mount NFSv3**, **Mount NFSv4**, **elbencho · NFSv3**, **elbencho · NFSv4**, **elbencho · S3**. Each has **its own 💾 Save and Revert** and checks every value (rules below). |
| **📄 Report template (Word)** | **⤒ Upload template**, **⤓ Current template**, **⤓ Starter template**, **Remove**, and how the template is used. |
| **Custom Linux commands** | Your own commands for **Presets → Customs** in tab ②, with **+ New command**, **⤒ Import**, **⤓ Export**, **Revert**, **💾 Save commands**. |

**Three places save separately.** The header's **💾 Save** (section cards), each Mount / elbencho card's **💾 Save**,
and **💾 Save commands**. A Mount / elbencho card refuses to save while the header has unsaved changes: save or revert
those first. Every save writes only what changed, keeps the file's comments, and copies the previous file to
`config-backups/`. If the file changed on disk since you opened it (another window, or a text editor), the save is
refused instead of overwriting it: reload and redo the change.

#### How the textboxes behave (section cards)

The Form builds a field for every key, its label is the key's name in `config.yaml`, and the kind of field follows the
value:

| Value in the file | Field | How to edit it |
|---|---|---|
| text, e.g. `url: https://…` | text box | Type. Values over 60 characters get a two-line box. |
| a number, e.g. `ip_count: 5` | number box | Type a number; empty becomes 0. |
| `true` / `false` | tick box | Tick or untick. |
| a size or a speed, e.g. `10 TB`, `500 MB/s` | number box + unit list | Number, then **MB / GB / TB** or **MB/s / GB/s**. The VMS minimum for QoS is 100 MB/s (0 = unlimited). |
| a key with *password*, *token* or *secret* in its name | masked text box | Shown as dots. Prefer `${env:NAME}`: an `${env:…}` value is shown in clear, the secret stays out of the file. |
| a list of plain values, e.g. `view_protocols`, `packages.system` | text area, *(one per line)* | One item per line; empty lines are dropped. |
| a group of keys, e.g. `vms.…`, `vperfcheck.s3` | a box with the group's name and its fields inside | Edit the fields. |
| a list of items, e.g. `clients`, `vip_pool.ranges`, `provisioning.steps`, `command_groups` | one fold-out per item, titled by its name / label / id / host | **↑** moves up, **⧉** duplicates, **✕** removes (asks first), **+ Add to <list>** copies the last item and adds `-new` to its name / id: rename it. |
| anything else (a nested object inside a list item) | text area, *(JSON)* | Valid JSON only; an error names the field. |

A changed field is highlighted until you save. In **Form** mode, **Validate** only says that values are checked when you
save; in **YAML** mode it checks the whole text. Switching between Form and YAML discards unsaved changes (it asks
first). In YAML mode, Tab inserts two spaces.

**Where each card's textboxes are explained:** the section tables below list every key with its default.

#### Mount and elbencho cards: the textboxes and their rules

These cards show the values as written in the file, so `${...}` references stay references. Each field's tooltip is
its full name (e.g. `mount.options`). A value that is a single `${...}` reference is accepted as it is; everything else
must pass these checks, or the save names the field and the rule:

| Field | Cards | Rule |
|---|---|---|
| `mount_point` | Mount NFSv3 / NFSv4 | An absolute path with at least two levels, e.g. `/mnt/vast`, `/mnt/vast-nfs4`. |
| `options` | Mount NFSv3 | Comma-separated, no spaces; `vers=4` is refused (it belongs in Mount NFSv4). |
| `options` | Mount NFSv4 | Comma-separated, no spaces; must contain `vers=4.1` (or another `vers=4.x`). |
| `command`, `read_ahead_command` | Mount NFSv3 / NFSv4 | Free text (several lines allowed); can't be empty. |
| `read_ahead_kb` | Mount NFSv3 / NFSv4 | Whole number 0-1048576. |
| `dir` | elbencho NFSv3 / NFSv4 | A folder under `${mount.mount_point}/` (NFSv4: `${mount_nfs4.mount_point}/`); no `..`. |
| `threads` | all elbencho | Whole number 1-4096. |
| `dirs` / `files` | elbencho NFSv3 / NFSv4 | Whole numbers 1-1000000 / 1-10000000. |
| `file_size`, `block_size`, `object_size` | elbencho | A size such as `4g`, `1m`, `64m`, `16g`. |
| `flags` | elbencho | Only letters, digits and `- = . , :`, e.g. `--direct`; empty = buffered I/O. |
| `idle_before_read_seconds` | elbencho NFSv3 / NFSv4 | Whole number 0-86400. |
| `options`, `check_mount`, `*_command` | elbencho NFSv3 / NFSv4 | Free text; the commands may have several lines. Change sizes in the fields above, not here: `options` is built from them. |
| `write_objects` / `read_objects` | elbencho S3 | A name with a range, e.g. `file[1-2048]`. |
| `endpoint` | elbencho S3 | `auto`, or e.g. `http://10.0.0.[11-18]`. |
| `port` / `timeout_seconds` | elbencho S3 | Whole number 1024-65535 / 1-604800. |

**Mount NFSv3** and **elbencho · NFSv3** list the keys the site's `mount` / `elbencho` sections have (an older site
may have fewer). **Mount NFSv4**, **elbencho · NFSv4** and **elbencho · S3** always show all their keys: built-in
defaults where the file has none, written to the file only when you change them. The Mount / elbencho cards you open
are remembered in this browser.

#### Custom Linux commands: the fields of one command

| Field | Meaning |
|---|---|
| **Name in the Customs menu** | What the item is called in **Presets → Customs** (up to 60 characters). |
| **One command per line** / **One script** | Lines: each line runs as its own command, in order, stopping at the first failure. Script: the whole text runs as one bash script (for `if`, `for`, variables). |
| **Linux commands** / **Script** | The text. `${mount.mount_point}`, `${tenant_vip.start}`, `${client.name}` … work as in the built-in presets. |
| **Run with sudo** | Runs it with sudo when the SSH user isn't root. |
| **Ask before running** | Shows your message and waits for OK first: use it for anything that deletes or changes. |
| **Save elbencho results** | Reads elbencho output and saves it as a performance result (Results card, Chart, report). |

**↑ / ↓** reorder the menu; **✕** removes a command. Commands written by hand in `config.yaml` with options the card
doesn't know are shown read-only: edit them in the YAML view. **⤓ Export** / **⤒ Import** move them to other sites as
a YAML file.

#### 📄 Report template (Word)

Upload a `.docx` / `.dotx` with your logo, header / footer, fonts and the styles Title, Heading 1, Heading 2, List
Bullet and Table Grid. Placeholders `{{title}} {{site}} {{tenant}} {{date}} {{author}} {{vms}} {{period}}` are filled
in; a paragraph holding only `{{content}}` marks where the report goes. **⤓ Starter template** gives one to edit in
Word. The template is kept in the site folder and included in **⤓ Export configuration**.

**Values that fill themselves in.** Commands use references that the app replaces before running:

| Reference | Becomes |
|---|---|
| `${env:NAME}` | an environment variable of the app (keeps tokens and passwords out of the file) |
| `${vars.<name>}` | a variable from `vars` (tab ① edits them) |
| `${cfg.<section>.<key>}` | any value in the file, e.g. `${cfg.vip_pool.subnet_cidr}` |
| `${tenant_vip.start}` / `${tenant_vip.end}` | the first / last IP of the VIP pool this site's onboarding created |
| `${mount.<key>}`, `${mount_nfs4.<key>}`, `${elbencho.<key>}`, `${elbencho_nfs4.<key>}` | the sections below |
| `${client.name}` / `${client.host}` / `${client.vip}` | the client the command runs on |

Plain shell variables such as `$DEV` or `${HOME}` are left alone. Presets add `sudo` by themselves when the SSH user
isn't root.

### `app`: the app itself

| Key | Default | Meaning |
|---|---|---|
| `host` | `127.0.0.1` | Keep it on localhost: the app holds credentials and shell access. |
| `port` | `8080` | The web port. |
| `results_dir` | `results` | Where logs and results are saved, inside the site folder. |
| `tenants_file` | `tenants.yaml` | Onboarded tenants. |
| `store_secrets` | `false` | `true` also writes admin passwords and S3 secret keys to `tenants.yaml` (they are always in the hidden `.tenant-secrets.json`). |

### `vms`: the VMS connection

| Key | Default | Meaning |
|---|---|---|
| `url` | `https://10.0.0.10` | VMS address over the VPN. |
| `api_base` | `/api/v8` | VAST 5.5 = `/api/v8` (or `/api/latest`). |
| `auth_type` | `api_token` | `api_token`, `bearer` (user / password → JWT) or `basic`. |
| `api_token` | `${env:VMS_API_TOKEN}` | The token; `username` / `password` for the other types. |
| `verify_ssl` | `false` | Labs usually have self-signed certificates. |
| `timeout_seconds` | `30` | Per API call. |
| `health_endpoint` | `/clusters/` | What **Test connection** reads. |

### `vars`: names and limits for onboarding

Change `tenant_name` and every name derived from it follows.

| Key | Default |
|---|---|
| `tenant_name` | `perf-tenant-01` |
| `tenant_admin_username` / `tenant_admin_role` | `<tenant>-admin` / `<tenant>-admin-role` |
| `tenant_admin_password` | `${env:TENANT_ADMIN_PASSWORD}`; empty = generated |
| `vip_pool_name`, `quota_name`, `qos_name`, `view_policy_name` | `vip-<tenant>`, `quota-<tenant>`, `qos-<tenant>`, `vp-<tenant>` |
| `quota_hard_limit` / `quota_soft_limit` | `10 TB` / `0 TB` (decimal, 1 TB = 10^12 bytes; 0 = none) |
| `qos_read_limit` / `qos_write_limit` | `500 MB/s` / `1 GB/s` (minimum 100 MB/s; 0 = unlimited) |
| `s3_user_name` | `<tenant>-s3` |
| `view_policy_flavor` | `MIXED_LAST_WINS` (`NFS`, `SMB`, `S3_NATIVE`, `BLOCK`, `MIXED_LAST_WINS`) |
| `view_name` / `view_path` / `bucket_name` | `<tenant>-default-view` / `/<tenant>-default-view` / `<tenant>-default-view` |
| `view_protocols` | `[NFS, S3]` (add `NFS4` to test NFSv4) |

**For performance tests:** the default QoS (500 MB/s read, 1 GB/s write) caps every result. Lift it on the tenant
card in 🏢 Tenants for the test, or set `0` before onboarding, and write down which.

### `vip_pool`: the tenant's VIPs

| Key | Default | Meaning |
|---|---|---|
| `ranges` | `10.20.0.10`–`10.20.0.250` | Where the pool may be placed. |
| `ip_count` | `5` (minimum 5) | IPs in the pool. More VIPs spread clients over more CNodes. |
| `subnet_cidr` / `gateway` / `vlan` | `16` / empty / `0` | The data network. |
| `role` | `PROTOCOLS` | |
| `ping_check` | `false` | Also ping free IPs from the laptop; replies count as used. |

### `provisioning`: onboarding steps

| Key | Default | Meaning |
|---|---|---|
| `on_existing` | `fail` | `reuse` takes an existing object with the same name instead of failing. |
| `continue_on_error` | `false` | |
| `steps` | VIP check → tenant → … → view | The REST calls and their payloads. Edit them only if a VMS release renames a field. |

`tenant_admin` sets the admin's user type, password length and role permissions.

### `ssh` and `clients`: the test clients

| Key | Default | Meaning |
|---|---|---|
| `ssh.username` / `ssh.password` / `ssh.port` | `root` / `${env:SSH_PASSWORD}` / `22` | Used for every client unless the client overrides them. |
| `ssh.use_sudo` | `auto` | `sudo` when the user isn't root. |
| `ssh.connect_timeout_seconds` / `connect_retries` | `15` / `2` | Retries help over a slow VPN. |
| `ssh.idle_close_minutes` | `60` | Closes consoles no page has shown for this long (0 = never). |
| `clients` | `client-01`, `client-02` | `name` and `host`, and optionally `username`, `password`, `port` per client. |

### `mount` (NFSv3) and `mount_nfs4` (NFSv4)

| Key | NFSv3 default | NFSv4 default |
|---|---|---|
| `mount_point` | `/mnt/vast` | `/mnt/vast-nfs4` |
| `export_path` | `${vars.view_path}` | `${vars.view_path}` |
| `options` | `proto=tcp,vers=3,nconnect=8,remoteports=${tenant_vip.start}-${tenant_vip.end},spread_reads,spread_writes` | `proto=tcp,vers=4.1,nconnect=8` |
| `command` | `mount -o ${mount.options} ${tenant_vip.start}:${mount.export_path} ${mount.mount_point}` | `mount -t nfs -o ${mount_nfs4.options} ${tenant_vip.start}:${mount_nfs4.export_path} ${mount_nfs4.mount_point}` |
| `read_ahead_kb` | `16384` | `16384` |

The NFSv3 default uses **VAST multipath** (`remoteports`, `spread_reads`, `spread_writes`), which needs the VAST NFS
driver; the stock Linux client refuses it with *incorrect mount option*. For RDMA NICs use
`proto=rdma,port=20049`. The NFSv4 default has no multipath, so it isn't a like-for-like comparison with NFSv3.

With the example tenant and a pool of `10.20.0.20`–`10.20.0.24`, **Mount NFSv3** runs:

```bash
mount -o proto=tcp,vers=3,nconnect=8,remoteports=10.20.0.20-10.20.0.24,spread_reads,spread_writes \
  10.20.0.20:/perf-tenant-01-default-view /mnt/vast
```

### `elbencho` (NFSv3) and `elbencho_nfs4` (NFSv4): the manual presets

| Key | Default | elbencho option |
|---|---|---|
| `dir` | `<mount point>/elbencho/<client>` (NFSv4: `/mnt/vast-nfs4/elbencho-nfs4/<client>`) | the path |
| `threads` | `32` | `-t` threads per client |
| `dirs` | `1` | `-n` directories per thread |
| `files` | `8` | `-N` files per directory |
| `file_size` | `4g` | `-s` |
| `block_size` | `1m` | `-b` |
| `flags` | `--direct` | `""` = buffered I/O (page cache and read-ahead) |
| `idle_before_read_seconds` | `30` | idle between write and read in **Auto Write/Read** |

**Data per client** = threads × dirs × files × file_size = 32 × 1 × 8 × 4 GiB = **1 TiB** with the defaults. Check it
fits the quota for all clients together. With the defaults, **Elbencho Write** runs on each client:

```bash
elbencho --nolive -w -d -t 32 -n 1 -N 8 -s 4g -b 1m --direct "/mnt/vast/elbencho/client-01"
```

and **Elbencho Read** the same with `-r` instead of `-w -d`. Every run first checks that the mount point really is
mounted, so nothing is ever written to a local disk.

### `elbencho_s3`: the S3 Write / Read dialog

| Key | Default | elbencho option |
|---|---|---|
| `endpoint` | `auto` = the tenant VIP pool, e.g. `http://10.20.0.[20-24]` | `--s3endpoints` |
| `bucket` | `${vars.bucket_name}` | path |
| `threads` | `256` | `-t` per client |
| `block_size` | `64m` | `-b` (multipart part size) |
| `object_size` | `16g` | `-s` |
| `write_objects` / `read_objects` | `file[1-2048]` / `file[1-1024]` | the object names |
| `flags` | `--direct` | |
| `port` | `1617` | the elbencho service port |
| `timeout_seconds` | `14400` | the whole run |

The default write is **32 TiB** (2048 × 16 GiB). The S3 keys are always the onboarded S3 user's; never put keys here.

### `vperfcheck`

| Key | Default |
|---|---|
| `url` | VAST's latest stable vperfcheck download |
| `install_dir` / `dir` | `<mount point>/vperfcheck` / `<mount point>/vperfcheck-data` |
| `file_tests` | `[file-read-bw, file-read-iops]` |
| `prep` | `auto` (`keep` = validate the existing dataset; or a size such as `1t`) |
| `time` / `threads` | `1m` per profile / the profile's own |
| `noloop` / `lat` / `verbose` | `false` / `false` / `true` |
| `elbencho_args` | `--nolive` |
| `stop_services_after` / `timeout_seconds` | `true` / `14400` |
| `s3.bucket` / `s3.prefix` / `s3.endpoint` / `s3.tests` | the view's bucket / `vperfcheck` / `auto` / `[s3-read-bw, s3-read-iops]` |

### `packages`: what Check packages looks for

- `required`: nano, fio, the NFS utilities (`nfs-utils`), elbencho, the VAST NFS driver (`vastnfs`) and the AWS CLI, each with a check command
  and per-distribution package names; elbencho and vastnfs have their own install commands.
- `system`: plain OS packages: `jq`, `curl`, `numactl`, `sysstat`, `ethtool`, `pciutils`, `lsof`, `rsync` (and, for
  RDMA, `rdma-core`, `infiniband-diags`, `perftest`, commented out).
- `package_managers`: the install / update / remove commands for apt, dnf, yum and zypper.

### `execution`: how commands run

| Key | Default | Meaning |
|---|---|---|
| `delay_between_commands_seconds` | `2` | Pause between commands on a client. |
| `command_timeout_seconds` | `3600` | Per command. Raise it for very large elbencho runs. |
| `stop_on_error` | `true` | |
| `parallel_clients` | `true` | All ticked clients at the same time. |
| `use_pty` / `input_prompt_regex` / `input_idle_seconds` | `true` / … / `3` | Detects a command waiting for an answer (**⌨ input needed**). |

### `command_groups`: the presets

Each group is one item in a **Presets** menu of tab ② (`menu:` Client Cmds, Connection, File System, Performance
Test, Utilities; no menu = Customs) with its list of `commands`. `results: true` makes the app read elbencho results
from the output. The built-in presets use the sections above, so change sizes and options there, not in the commands.

### `report`: saved from the report window

| Key | Holds |
|---|---|
| `report.expected` | `read_gbps`, `write_gbps`, `read_iops`, `write_iops`, `p99_ms`, `basis` (where the figures come from). The workbench's realistic targets use them too. |
| `report.labels` | `front_switch`, `back_switch`, `dbox_model`, `author` for the network diagram and the cover. |

### Auto Performance Workbench settings (not in config.yaml)

The workbench keeps its own settings in `results/.workbench-settings.json`, edited only in its tab:

| Setting | Default |
|---|---|
| Protocols | NFSv3 on (`/mnt/vast-bench-nfs3`), NFSv4 off (`/mnt/vast-bench-nfs4`), S3 off (the view's bucket) |
| nconnect / all VIPs | empty = as in the mount settings / off |
| Read-ahead | `16384` KB |
| Budget | `15` min per protocol |
| Round length | `60` s |
| Cool-downs | between rounds `0` s, write → read `30` s, between protocols `30` s (none taken from the budget) |
| elbencho service port | `1619` |

The workbench mounts with the site's `mount` / `mount_nfs4` options (plus its nconnect and VIP spreading), at its own
path. A round on NFS looks like this; the 📋 button in the rounds table copies the exact one:

```bash
elbencho --hostsfile "$HOME/.vast-test-bench/workbench.hosts" --port 1619 --nolive \
  --livecsv "$HOME/.vast-test-bench/workbench-live.csv" --liveint 1000 \
  -r -t 64 -b 1m -s 94g --iodepth 8 --direct --timelimit 60 --infloop \
  /mnt/vast-bench-nfs3/vast-bench-nfs3/f{1..16}
```

### Standardising tests across sites

- **One template per customer or lab.** Put a finished `config.yaml` in `templates/` (`templates/local-*.yaml` stays
  out of git) and create each new site from it: the same mount options, elbencho sizes and presets every time.
- **Copy a site's setup.** **⤓ Export configuration** (no logs or results) → **⤒ Import site** on another laptop.
- **Share your own commands.** Custom Linux commands → **⤓ Export**, then **⤒ Import** on the other site.
- **Write the setup into the report.** The PowerPoint lists the mount options and benchmark commands that were used;
  keep `config.yaml` with the report.
- **Change one thing at a time** between runs (threads, block size, nconnect …) and note it in the record sheet, so
  every difference in the results has one cause.

### Troubleshooting with the configuration

| Symptom | Look at |
|---|---|
| *incorrect mount option* | `mount.options` uses `remoteports` / `spread_*`: install the VAST NFS driver and reboot, or remove them for the stock client. |
| Mount works but throughput is ~2.5 GB/s per client | `mount.options` has no `nconnect` and no `remoteports`: one TCP connection per mount. |
| Results capped at a round number | `vars.qos_read_limit` / `qos_write_limit`: QoS is on. |
| *No space left* / quota errors | `vars.quota_hard_limit` against threads × dirs × files × file_size × clients. |
| A long run is stopped half-way | `execution.command_timeout_seconds` (manual presets) or `elbencho_s3.timeout_seconds` (S3). |
| SSH drops over the VPN | `ssh.connect_retries`, `ssh.connect_timeout_seconds`. |
| A step uses an unexpected name or path | The `${...}` references it uses: the console prints every command with the values filled in, so compare it with the section. |
| A setting changed and nobody knows when | `config-backups/` keeps every earlier version of the file. |

More detail on every screen is in the [README](README.md) and the *VAST Test Bench - Tester Manual.pptx*.
