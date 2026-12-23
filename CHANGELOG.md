# Changelog

The app's version is in [`VERSION`](VERSION) and shows next to the title in the app's top bar.
Bump it with every change you push: **major** for changes that break existing sites or configs,
**minor** for new features, **patch** for fixes and docs.

## 2.1.26
Three changes Alex asked for on 23 Dec: the runbook keeps each test tool apart, vperfcheck sets itself up, and Results
shows one plan at a time with every phase, its commands and their output.

**The runbook no longer mixes test tools.** His "Runbook of the best runs" took the write from an elbencho run and
the read from a fio run and never said which tool each part used.
- A runbook of several runs now gives each test tool its own part ("Part 1 of 2: the elbencho runs"), with that
  tool's own best write and read and its own clean-up. A runbook of one run holds only that run's tool.
- The tool is named in the summary table and in every goal heading ("NFSv3 read throughput with fio"), and "what
  best means" is said per tool (elbencho: median of the rounds at the kept settings; fio: median of its timed runs;
  vperfcheck: one run of VAST's profile).
- Each goal's commands are checked against the app's command log: the runbook says when they match, and warns
  ("Check before you run this") when the log or the recorded command shows another tool.
- The same in the .md, PDF, Word and PowerPoint runbooks, the report's runbook, and the advice for a run with no
  read or write (it points only at a run of the same tool).
- fio wording: fio runs each goal 3 times and the figure is their median, so Results and the Goal result screen
  say "runs" (Runs varied by, Best single run) for fio, and the fio facts box no longer says "once, no spread".
  vperfcheck rows show no spread or rounds.

**vperfcheck sets itself up** (Alex's design: "the mount point should be <tenant name>_vperf ... create the
appropriate path on the linux, check it, mount it, run vperf related commands, log everything, and allow user to
download the output. Move the vperf health check screen to test plans of vperf").
- A vperfcheck plan's run starts with its own set-up, each a step on Live run with its state: **Make the folder**
  `/mnt/<tenant name>_vperf` (characters a path can't hold become a dash), **Check it** (empty, or already mounted with
  this test area; mounted with another view or holding other files stops the run and changes nothing), **Mount the
  test area's view** (the site's mount options with the plan's NFS settings, nconnect included), **Install vperfcheck**
  in `/mnt/<tenant name>_vperf/vperfcheck` only if it is missing (if the first machine has no internet access, this
  computer downloads it and copies it over; jq is checked), and **SSH sign-in between the machines** only if it fails.
  Then each goal's profile runs, and **Clean up** deletes the test files and unmounts (the folder is removed where the
  run made it); vperfcheck stays installed on the view for next time. Stop or a failure half way cleans up the same.
- Steps that are already done pass at once and say so ("already installed", "already set up").
- S3 goals use the same mount for vperfcheck itself. A plan with NFSv3 and NFSv4 goals mounts the folder again for
  the second protocol.
- The plan lists **What Run plan does on the machines**, and the Run question names what changes. The old VAST health
  check page's options sit in the plan, folded under **More vperfcheck options** (test files: auto, reuse or a set
  size; threads; block size; I/O depth; extra elbencho options), with **Check the machines without running** (reads
  only) and **Show the commands only (dry run)**.
- The separate VAST health check page is gone: its button leaves Test plans and Network and mounts, and old links open
  Test plans. Each site gets one ready-made **VAST health check** plan (vperfcheck, NFSv3 write and read), made once.
  The **VAST health check** tick on elbencho and fio plans stays and uses the same automatic set-up and clean-up.
- **Live run** shows a **Command log** of the run (every command with its machine and result, or only problems; full
  output under each line), and a finished run offers **Download all logs and results (.zip)** and **Open in Results**.
- The set-up commands carry their step's name in the command log, so Results groups them under the same steps.
- Removed: the "Is vperfcheck ready?" panel and **Set up vperfcheck** button from the unreleased 2.1.26 work, and the
  `/api/vperfcheck/ready`, `/api/vperfcheck/setup` and `/api/v2/plans/<id>/vperfcheck-setup` routes.
  `/api/v2/plans/<id>/vperfcheck-ready` now checks the plan's own mount point and lists the commands.
- Mock lab: `VTB_MOCK_VPC_EMPTY=1` starts a machine with nothing set up, `VTB_MOCK_NO_INTERNET=1` makes downloads on it
  fail; the mock knows the folder check and umount.
- Tests: `tests/test_v2125_vperfcheck_tool.py` (set-up steps, a failed install, a folder with other files, the mount
  point name, the options), `tests/e2e_vpc_setup.py` (16 checks from an empty lab with no internet),
  `tests/ui_vpc_setup.js` (14 checks).

**Results by test plan** (Alex's design, from the mockups he approved on 23 Dec).

- **Results is now one plan at a time.** It opens on the plan that ran last. **Test plan** at the top lists every plan
  newest first, with its tool and last run date (type in the box to filter; deleted plans with runs are marked). **Run**
  beside it starts with **Best** (the run with the best result of each goal), then every run newest first with its
  date, status and goals met.
- The page shows the **best result per goal** against its target (steady figure / median of 3 runs / vperfcheck's
  result, the spread where the tool has one, met or below, and the run it came from), then **every phase in the order
  it ran**, laid out like Live run: environment check, VAST health check, mount, read-ahead, elbencho service, each
  round (elbencho), each of the 3 timed runs (fio, shown as runs, never rounds), each profile run (vperfcheck), the
  read files, cool-down, settle wait and clean-up. Each phase shows its status, machines and time, and opens in place
  to its commands and output per machine: 2 clicks from the menu to a command and its output, no download, no Advanced
  mode. A goal opens on its kept round (or run). Long outputs show their start and end, with **Show the whole output**.
  **All phases**, **<goal> only** and **Only problems** filter the list. Each phase says where its data came from:
  recorded with the run, round file / run file, command log or run log; a phase an older run did not keep says so.
- When the best write and the best read come from different runs, the phases are listed per run, each part naming its
  run and the goals it is best for.
- A failed run names the failing phase, the machine and the tool's own message, and goals after it read **not started**.
  A stopped run says when, and during which phase (and round or run).
- **Export runbook**, **Download all logs and results** (one .zip: the page as text, the run record, what was recorded
  with the run, every result file it used and its command log lines; passwords and keys hidden) and **Make report**
  (Reports opens with the run shown ticked) sit in a bar under the pickers. Export runbook uses the runbook of the run
  shown (each test tool in its own part); with the best results from different runs, the best run of each goal of this
  plan (`/api/v2/runbook?best=1&plan=<id>`).
- Today's run cards and the Goal result screen fold into this page: old `#/site/goal/<plan>/<run>/<goal>` links open
  Results with that plan, run and goal open, and a goal's **Rounds chart and reasons** (elbencho) or **Goal details**
  (fio, vperfcheck) show the former Goal result screen inside the page. **Compare runs** stays
  (`#/site/results/compare`, with Download as CSV / JSON and Runbook of the best runs). **Runs not from a plan**
  (`#/site/results/runs`) keeps today's lists of console runs, vperfcheck runs on their own and tuning rounds.
- **Keep more with each run:** when a plan run ends (done, failed or stopped) the app saves its whole log (not only the
  last 300 lines), its command log lines (commands and outputs; lines that only watch a round are left out), the
  tuner's rounds and reasons, and the list of result files it used, in `results/plan-runs/<run id>.json`. Results reads
  it first, so every phase still shows after the command log rolls over.
- **Logs no longer deletes plan run files:** Archive logs and Delete logs leave the result files a kept plan run uses
  (its rounds, fio runs and vperfcheck runs), and say so. Clean up › Delete results and logs still deletes everything.
- New: `app/plan_results.py`; routes `GET /api/v2/results/plans`, `GET /api/v2/results/plan?plan=&run=`,
  `GET /api/v2/results/plan/output` (a whole output), `GET /api/v2/results/plan/download` (the .zip).
- Tests: `tests/test_v2126_results_plan.py` (14), `tests/ui_results_plan.js`; `tests/ui_runbook.js` and
  `tests/ui_persist.js` follow the new pages.
- Older runs: runs from 2.1.19 to 2.1.25 show mounts and services recorded with the run and the rest from the command
  log while it holds them; runs from 2.1.14 to 2.1.18 from the command log; older runs show their rounds and fio runs
  from their result files and say that set-up commands were not recorded. The tuner's reasons and the cool-down /
  settle wait of elbencho runs before 2.1.26 show only for the latest run, until the app restarts.

- English only: the new labels are in keys.json and wait for translation with the rest (held until the bugs are done).

## 2.1.25
**vperfcheck as a third Test tool**, as Alex asked: a plan can now run its goals with elbencho, fio or vperfcheck
(VAST's own health check).

- Each goal runs one of VAST's standard profiles, picked from the goal: file-write-bw, file-read-bw, file-write-iops,
  file-read-iops for NFSv3 and NFSv4; s3-write-bw, s3-read-bw, s3-read-iops for S3. S3 write IOPS has no profile, so
  such a goal is refused with a reason.
- No tuning and no rounds: one vperfcheck run per goal on all ticked machines at once (vperfcheck's own distributed
  elbencho, started from the first machine). The goal's minutes become vperfcheck's `--time`. Goals run write before
  read; the first goal of each protocol lays the test files out (`--prep auto`), the next ones reuse them.
- Before anything runs, the plan checks that vperfcheck is ready: installed, jq (and the AWS CLI for S3), its install
  folder mounted on every machine, and SSH from the first machine to every machine with no password. If not, it stops
  and says what is missing and where to set it up (the VAST health check screen).
- NFS: the view is mounted with the plan's settings (as fio does); the test files go in
  `<mount point>/benchmark-test-files/<protocol>/vperfcheck` and are deleted, and the clients restored, at the end, also
  after Stop or a failure. S3 objects stay under vperfcheck's prefix in the bucket.
- The separate **VAST health check** tick hides while vperfcheck is the tool (it would run twice), with a line saying
  why. A "What vperfcheck results can and cannot do" box explains the rest, as fio has. Settings vperfcheck does not
  use (round length, elbencho settings, spread comparison) are hidden.
- Live run, Results, the Goal result screen, the reports and the runbook know the tool: the goal shows its profile,
  the runbook has a "Check that vperfcheck is ready" step and the vperfcheck command as a person runs it by hand (S3
  keys as export lines, `--prep auto` so each section works alone), with a parameter table for vperfcheck's options.
- The "What fio results can and cannot do" box now shows only when fio is picked.
- The runbook's clean-up removes the emptied folders above the test files (benchmark-test-files and its protocol
  folder) only when empty.
- Mock lab: a mock vperfcheck (install check, SSH trust test, runs that leave results.json).
- Tests: `tests/test_v2125_vperfcheck_tool.py` (7), `tests/ui_vperfcheck_tool.js`, and a vperfcheck plan in
  `tests/e2e_mock.py` (NFS and S3 goals, runbook, reports, Stop).
- 23 new English labels, held for translation. The manual's section 4.3 text for vperfcheck is held with the other documentation changes.

## 2.1.24
Fix for Alex's report: **Check all** and **Install all** on the Missing packages card (Machines screen) did not work.

- **Check all** on the card did nothing. It had the same id as the header's **Check all again**, so only the header
  button got a click handler. The card's button has its own id and handler now.
- **Install all** said "Nothing is missing on the connected machines" and installed nothing when the consoles were
  closed (for example after the app closes idle consoles after 60 minutes, or after a restart). It opened the
  consoles and checked them, but then looked the machines up in the list of consoles loaded with the screen, which did
  not have the new ones, so it saw no check result. The screen now always looks in the current list.
- Install all never says "Nothing is missing" for a machine it could not reach or check: the card names that machine
  and says nothing was installed there.
- A check or an install started on the card shows its progress, "waiting for an answer" and its result on the card
  itself (before, only in the machine list above it), and the result stays after the card redraws.
- Test: `tests/ui_packages_card.js` clicks the card's own buttons: each machine's Check, Check all, Install all with
  consoles open, with every console closed, and with one machine unreachable. On 2.1.23 it fails the way Alex saw.
- 1 new English label, held for translation.

## 2.1.23
Fix for a bug Alex found on real hardware: the runbook's **write** section had no step that makes the test folder,
so its elbencho command stopped with an error on a fresh mount. Only the read section made the folder (in its dataset
step).

- Every NFS goal's section (elbencho and fio, NFSv3 and NFSv4, write and read) now has **Make the test folder** right
  after the mount, with its parameter table: `mountpoint <mount point> && sudo mkdir -p <folder> && sudo chmod 0777
  <folder>`, as the app itself does before a run. `mountpoint` stops the line when the view isn't mounted, so nothing
  is made on the machine's own disk. The read section's dataset step no longer repeats it.
- S3 sections name the bucket and say it must already exist (elbencho writes into it but does not make it).
- **New test folder name, as Alex chose:** NFS test files now go in `<mount point>/benchmark-test-files/<protocol>/`
  (was `<mount point>/vast-bench-<protocol>/`). The protocol folder inside keeps NFSv3 and NFSv4 apart when both mount
  the same view, so one plan never reuses, overwrites or deletes the other's files. One shared module
  (`app/testfiles.py`) sets the name for the workbench, fio, the plan editor's preview and the runbook.
- Old runs: the runbook takes the folder from the run's recorded command, so a run made before 2.1.23 keeps
  `vast-bench-<protocol>` in its runbook. The app's clean-up deletes the new folder and the old one, only while the
  view is mounted, and nothing else; `benchmark-test-files` itself goes only when it is empty.
- The runbook says why the folder is there (clean-up deletes only it) and its clean-up step checks the mount first.
- S3 keeps its object prefix `vast-bench-s3/` in the bucket.
- Also fixed: the fio `--size` row showed only `$((` instead of the whole `$(( N / $(nproc) ))m`, and in the PDF a
  table cell word wider than its column ran into the next column.
- The same text feeds the .md file, the PDF, the Word report and the PowerPoint slides, so all four get the step.
- PDF: a command is no longer split inside a word (2.1.22 split the mount options inside the remoteports range, which
  breaks when a PDF viewer adds a space at the start of the next line). A word longer than the line stays whole on
  its own line and is set smaller. Checked by copying with pdftotext (-layout and -raw) and with pdf.js, then
  comparing with bash's parser.
- Tests: `tests/test_v2123_runbook_folder.py` (18): runs each section on its own against an empty folder with
  stand-ins for mount, elbencho and fio (a section that leans on another fails), for NFSv3, NFSv4 and fio, with
  the new and the old folder; clean-up on a fake view keeps other data and the other protocol's files; the folder
  step in Word and PowerPoint; the S3 bucket note; a long mount line copied from the PDF. The 2.1.22 split test now
  also checks that no word is split.

## 2.1.22
**Save as PDF** for the runbook, as Alex asked, next to Copy and Save as .md in the runbook window (Export runbook on
a run card, and Runbook of the best runs). Markdown stays.

- The PDF is made from the runbook's own text, so it holds the same steps, commands, parameter tables and notes
  (values not recorded, meanings not confirmed) as the .md file.
- No new package and no internet: matplotlib, which the reports already use, writes the PDF with its own DejaVu fonts
  embedded as TrueType, so the text is real text that can be selected and copied.
- A4 pages. Long commands are split where a shell allows it: at a space outside quotes and outside `$( )`, with " \"
  at the end of the line, or inside a long plain word with "\" (the next line not indented). Copied from the PDF,
  the lines run as the same command (checked with bash's own parser). A quoted part longer than a line (the read-ahead
  script) stays whole and is set smaller. Heredoc lines (the hostsfile) are never split.
- Table rows never split across pages; the header row repeats on the next page. A step's title stays with its first
  line and box, and a short box starts where its table's header and first row fit too.
- Tests: `tests/test_v2122_runbook_pdf.py` (8, incl. reading the PDF back with pdftotext), a check in
  `tests/ui_runbook.js` (Save as PDF saves a real PDF named like the .md file).

## 2.1.21
A tick box for the runbook slides, as Alex chose: **Add the runbook slides** under PowerPoint on the Reports screen.

- Ticked (the default), the PowerPoint has the runbook slides as in 2.1.20. Unticked, it leaves them out and has one
  slide that says where the runbook is: the Word report made with it, or Results > Export runbook when no Word report
  was made. The Word report always has the whole runbook.
- The box is greyed out when PowerPoint isn't ticked, and the app remembers the last choice. The outline says where
  the runbook goes.
- English only; the 6 new labels are held for the next language pass.
- Tests: checks in `tests/ui_runbook.js` (the box, greyed out, remembered) and `tests/e2e_mock.py` (a report with the
  box unticked: fewer slides, the note slide, the runbook still in Word).

## 2.1.20
The runbook explains every command, as Alex asked: under each code block, a table with each parameter, its value and
what it does, in plain words. The runbook is also in the Word and PowerPoint reports.

- **One row per parameter of the command as it ran** (made from the command itself, so the table always matches the
  box): mount (each `-o` option, the cluster address and export, the mount point), read-ahead, the elbencho service,
  hostsfile, dataset write and test command, fio, the S3 `export` lines and clean-up. A parameter the app has no
  explanation for still gets a row that says so.
- **Where a value came from:** the tuner's values (threads, block size, queue depth, direct I/O, random) say "the tuner
  picked this value", or "from the plan's manual elbencho settings"; older runs say it could be either. When the
  machines' mount commands differ, one table covers them all and names each machine's value.
- **Sources:** elbencho's own help text, nfs(5), VAST NFS driver "Mount parameters" (4.5), the kernel's sysfs-class-bdi
  page and fio(1). Not confirmed in those: port 20049 as the NFS-over-RDMA port, and fio's `group_reporting`; the
  table marks them.
- Secrets stay hidden in the tables. The tables render as GitHub-style Markdown tables (checked with a Markdown
  renderer: every row has its three cells).
- Each goal now records whether elbencho ran in auto (tuned) or manual mode.
- **The runbook in the reports** (Alex: "add this run book to docx and pptx reports"): when a report covers test plan
  runs, the Word report gets the runbook as its last chapter and the PowerPoint report gets runbook slides after the
  commands slide. Both are laid out from the exported runbook's own text, so they can't differ from it. With one plan
  run it is that run's runbook; with several, each goal comes from the run with the best steady figure among them.
  Slides split long commands and tables over "(continued)" slides instead of shrinking them; in Word, command boxes
  never split across pages and tables repeat their header row. Older runs say "not recorded" in the reports too.
- Tests: `tests/test_v2120_cmdhelp.py` (7), `tests/test_v2121_report_runbook.py` (5), checks in `tests/ui_runbook.js`
  and `tests/e2e_mock.py` (a report with the runbook, opened and read back).

## 2.1.19
**Export runbook**, as Alex asked: the mount command, read-ahead and elbencho command that gave the best read and the
best write, step by step, from the Results screen. English only; the new labels are held for the next language pass.

- **Export runbook** on each run card of Results (next to Open the plan): every measured goal of that run, write and
  read, with its steady figure. A run with no read (or no write) goal says so and names the best one on the site.
- **Runbook of the best runs** at the top of Results: for each goal the run with the highest steady figure on the
  site, so the best read and the best write can come from different runs.
- **What's in it:** what "best" means (the steady figure; the best single round for information only), then for each
  goal numbered steps to paste: mount point and each machine's own mount command (shown once when they are all the
  same, per machine when they differ, for example localports), read-ahead with a check, the elbencho service and the
  hostsfile, for reads the dataset write (no time limit) and the wait before reading, the kept elbencho command (or
  fio command per machine), the figure to expect in MiB/s, the best single round's command when it differs, and
  clean-up. A window shows it with **Copy** and **Save as .md**.
- **Recorded from now on:** each round keeps every machine's mount command (as it ran, after a remount too) and
  read-ahead, the elbencho port, hostsfile and coordinator; each goal keeps those of its kept round and the dataset
  write; fio goals keep the mounts too.
- **Older runs (2.1.14 to 2.1.18):** the mount commands, read-ahead, services and dataset write come from the site's
  command log, between the run's start and the kept round. Runs older than the command log, or a log that has rolled
  over, show **not recorded** for those steps; the kept command is always there. Text the log hid because it matched
  a saved password is pointed out.
- **Secrets:** S3 keys are never written (placeholders in two `export` lines); key-like values are hidden.
- Tests: `tests/test_v2119_runbook.py` (9), `tests/ui_runbook.js`, and a runbook check in `tests/e2e_mock.py`.

## 2.1.18
The manual and the translations are up to date again, as Alex asked: every label and message in all 8 languages,
and the app's own run-log messages now show in the user's language.

- **Labels and messages:** the 70 held strings (2.1.14 to 2.1.17) and the new message templates are translated into
  Indonesian, Japanese, Korean, Thai, Vietnamese, Simplified and Traditional Chinese. The held 2.1.14 language patch
  is applied.
- **The app's own messages in your language:** the run log (Full log), the Why lines, what limited a round and the
  goal summaries come from the app in English. `static/v2/messages.js` now translates each known part (about 110
  patterns: rounds, round reasons, limits, steady figures, waits, mounts, spread comparisons, the cluster's live
  figures, clean-up). Names, commands, ports and figures stay as they are; a rare message no pattern knows stays in
  English. Copy and Export to .txt take the log as shown.
- **Manual (8 languages):** brought up to 2.1.18: version in the left menu, Check all and Install all, Show all goals,
  the Rounds table (latency, data-port traffic, baseline / spread / comparison / outlier marks), the Full log, the
  wait before reads, consistency and outliers, the new "Limited by" rows (a data port measured at line speed; the
  cluster as an estimate), latency, Files in the dataset, Apply local ports, known limits. Fixed: the 3 % rule example
  now matches the app's wording, and the 6.2 spread table is whole again.
- Tests: `tests/ui_messages.js` (every part of a typical run log has a pattern; every template is a key; every
  language has every key with the same placeholders). The language smoke tests run in all 8 languages again.

## 2.1.17
Tuner fixes from a live run (writes faster than reads, a round far off the others, one data port per machine), an
automatic wait for the cluster to settle before reads, the dataset's number of files, and **Apply local ports**.

- **Bug: the spread_reads/spread_writes verdict.** After measuring +6.6 % (write) and +7.1 % (read) with them, the
  log said "no clear gain (under 3 % on average)". The decision was right (it kept them); the words were wrong. It
  now says which setting is faster and by how much, or "no clear difference" when it is under 3 % either way.
- **Bug: a round far off the others counted toward "target reached".** When the rounds at the kept settings
  disagree by more than 10 %, the tuner runs up to 2 more rounds at the same settings. With 4 or more rounds, a
  round more than 20 % from the middle of the others is left out of the steady figure, named in a Why line and
  marked **outlier** in the Rounds table (at least 3 rounds always stay). A goal whose rounds still vary more than
  10 % shows **met, not consistent** instead of **met**.
- **Each data port's traffic, measured.** Every round reads each machine's data-port counters before and after
  (InfiniBand counters for RDMA, the kernel's counters otherwise) and shows GB/s per port in the log and under
  Limited by. A port that carries almost nothing while another carries real traffic is a warning, once per machine.
  "Limited by" names a port only when it was measured near its line speed.
- **Wait for the cluster to settle before reads (automatic in Run test plan).** Before reads that follow writes,
  the run waits at least 30 s per TB written since the last wait (the cluster moves new writes to flash in the
  background, which the VMS front-end figures don't show), then until VMS shows the cluster near idle (under
  0.5 GB/s and 2,000 IOPS for 20 s), at most **Longest wait for the cluster to settle before reads** (600 s by
  default, under More settings). Live run shows the wait with the cluster's current figures; the log says how long
  it waited and what it saw. Without VMS figures it waits the plan's write-to-read cool-down and says so.
- **"Limited by the cluster" is called an estimate.** Comparing with the Performance report's expected figure now
  reads "probably the cluster: … (an estimate from the Performance report settings, not measured)".
- **The cluster's live figures.** A ConnectTimeout means the laptop could not open a connection to the VMS in time
  (VPN, firewall, a busy management network). The log says so, keeps trying every 10 s and says when they are back.
- **Files in the dataset (Auto).** The elbencho settings card has **Files in the dataset** (0 = automatic: 16, or
  8 per machine). The dataset size stays the same, so more files means smaller files.
- **Apply local ports** (Network and mounts › Data ports, right of Find data ports): reads each machine's data
  ports, puts them in its box and saves them, in one click.
- English only (other languages held until all bugs are fixed).

## 2.1.16
The Rounds tables mark the rounds that ran with spread_reads and spread_writes and highlight each goal's baseline
round.

- Each round now records how the NFS mount was set while it ran. Rounds on a mount with spread_reads and/or
  spread_writes carry a blue **spread_reads + spread_writes** mark (or just the one that was set).
- Each goal's **baseline** round (its first measurement, at the starting settings; for write throughput the dataset
  write) is highlighted in amber with a **baseline** mark.
- Rounds of the with / without spread_reads and spread_writes comparison carry a **comparison** mark.
- On Live run › Rounds and on each goal's result page (Table of rounds), with a legend under each table.
- English only (other languages held until all bugs are fixed).

## 2.1.15
Find data ports fills the boxes again, Data ports can set and remove ARP, every elbencho round measures latency, and
the run's full log can be copied or saved.

**Bug: Find data ports did not fill the Data ports boxes.** Since 2.1.12 it only showed what each machine has, while
a "2 unsaved" badge suggested otherwise.
- **Find data ports** now fills each machine's box with the ports it found (interface names on RDMA, addresses on
  TCP). **Save data ports** keeps them; a saved value is used as it is from then on.
- A box that already holds other ports (typed or saved) is left alone, with a **Use …** button to take the found
  ones.
- The unsaved badge counts only the boxes on screen whose text differs from what is saved.
- The help text says what an empty box means: the ports are found right before every mount and shown in the run
  log.

**Set ARP and Remove ARP (Network and mounts › Data ports)**
- Several data ports on one machine need ARP set: each port answers only for its own address
  (`arp_ignore=1`, `arp_announce=2` for `all` and for each data port). **Set ARP** (per machine, or **Set ARP on
  all**) shows the exact `sysctl` commands for each machine first and runs them with sudo only after you confirm.
  **Keep after a reboot** (off by default) also writes `/etc/sysctl.d/90-vast-test-bench-arp.conf`.
- Set ARP records each machine's values first (once), so **Remove ARP** puts exactly those back (0 where none were
  recorded) and deletes the app's file in `/etc/sysctl.d`.
- The commands show in each machine's console and in Logs › Every command on the machines; afterwards the app looks
  at the machines again, so the ARP warning goes away. The ARP column shows set or not set per machine.
- This is the one place the app changes a machine's network settings, and only on your click: tests never do it.

**Latency of every read and write (elbencho)**
- Every elbencho read and write (Auto and Manual, the dataset write too) now runs with
  `--lat --latpercent --latpercent9s 1`, when the machines' elbencho lists `--latpercent9s` (otherwise the run log
  says so once and the rounds run without latency).
- Each round keeps its latency: lowest, average, highest and the percentiles p1, p50, p75, p99 and p99.9.
- A goal's latency is the middle (median) of the rounds with the best settings, the same rounds as its steady figure.
- Shown on Live run (Outcome per goal: average and p99; Rounds: average and p99 columns), on each goal's result page
  (average, p50, p99, p99.9, highest, plus elbencho's own lines) and in the results CSV (`latency_avg_ms`,
  `latency_p99_ms`, `latency_p99_9_ms`). The PowerPoint and Word reports read the same lines from the result files.
- The run log adds "latency average …, p99 …" to each round.

**Full log: Copy and Export to .txt**
- The Live run's **Full log** card has **Copy** (the whole log with its times, to the clipboard) and
  **Export to .txt** (saved as `vast-test-bench-log-<site>-<plan>-<run id>.txt`, with the site, plan, run and start
  time at the top).

- English only (other languages held until all bugs are fixed).

## 2.1.14
Fixes and requests from a live run: the writes always carry `--blockvarpct 100`, localports follows VAST's RDMA
example, every command on the machines is logged, the goal chart labels no longer collide, and the version is at
the top of the left menu.

- **Bug: `--blockvarpct` only in Manual mode.** 2.1.13 added it only when a plan's elbencho settings were Manual.
  Every write now carries it (100 in Auto, the plan's value in Manual): the dataset write, the write rounds and the
  small S3 objects. When the machines' elbencho does not list the option, the log says so once.
- **Bug: the mount command was not in the run log.** It went to each machine's console only, so a run gave no way to
  see whether localports was used. Each machine's final mount command (and the one after a remount) is now a line in
  the run log.
- **localports off on machines with two or more data ports:** the run log now warns and says where to turn it on
  (Network and mounts › NFSv3 mount › Use every data port of each machine). localports only applies when that box is
  ticked.
- **Version at the top of the left menu**, read from the app's VERSION file. After a `git pull`, it also says when a
  newer version is downloaded and the app needs a restart.

**localports like VAST's RDMA example**
- RDMA mounts now list each machine's **interface names** (for example `localports=ens3f0np0~ens3f1np1`), found on
  that machine right before it mounts: the cards whose RDMA port is Up (`ibdev2netdev`) and that have an address on
  the data network (`ip -br addr`). Each machine gets its own names; one usable port means no localports and a
  warning. TCP mounts keep the addresses. Ports saved by hand still win.
- `nconnect` is at least 16 per data port when localports is used (32 for two ports, 64 at most); a higher value is
  kept.
- `localports=` goes before `remoteports=`, and a mount spread over a VIP range mounts from the range's first
  address, so the line reads like VAST's example:
  `mount -t nfs -o vers=3,proto=rdma,port=20049,nconnect=32,spread_reads,spread_writes,localports=<if1>~<if2>,remoteports=<first VIP>-<last VIP> <first VIP>:/<view> <mount point>`.

**Every command on the machines in the log**
- Logs has a new section, **Every command on the machines**: each command the app or a person ran on a machine
  (test rounds, mounts and unmounts, port detection, elbencho services, checks, buttons such as Install packages and
  Find data ports, the connection test, and lines typed in a console), with the time, the machine, who or what
  started it (the plan, the phase, and the protocol, goal and round), the exit code, the time taken and the output.
  Filter by machine, search, or show failed commands only. A line typed at a password prompt, or as an answer to a
  running command, is logged without its text; known passwords and keys are masked.
- A run's elbencho rounds run from the coordinator; the other machines run the elbencho service, which is now in the
  log too.

**Bug: goal chart labels ran into each other** (Compare runs › Show all goals)
- Each goal's group is now at least as wide as its name, with a gap between groups, so short groups (one run) no
  longer let names such as "S3 write throughput" and "S3 read throughput" overlap. Very long names are cut with "…"
  and shown whole on hover. Run labels under the bars are cut to their slot the same way.
- The goal is written on its own line under the group's name ("goal 30"), never on the dashed line, so it can't hit
  a bar's value. The single-goal chart names its goal in a small legend above the bars.
- A chart with many groups scrolls sideways instead of shrinking its text.

**Languages:** from 2.1.14 on, new and changed text is in English only until all bugs are fixed (Alex,
2026-12-21). The other seven languages show those strings in English for now.

**Command cards: all at once**
- **Show all as one line** and **Show all as multiline** switch every command card on the page (Live run › Rounds,
  the plan's commands). The choice is kept through a refresh; each card's own button still works.

## 2.1.13
A plan can now set elbencho's options by hand, and it can measure an NFSv3 mount with and without spread_reads and
spread_writes.

**elbencho settings card (under Goals in the plan editor)**
- **Auto** (the default) keeps today's behaviour: the app picks threads, queue depth and block size per goal and
  tunes them. The fields are grey; the card lists what the last run chose for each goal and its commands.
- **Manual** runs every goal with the plan's values as they are, with no tuning: `--iodepth` (4), `--size` per file
  (40 GiB), `-b` (1m), `--threads` per machine (256), `--direct` (on), `--rand` (off), the number of files (100) and
  their name (`file` gives file1 to file100), and `--blockvarpct` (100). Each field says in plain words what it does.
  The result of each goal is the median of its rounds.
- The card shows the total data (100 files × 40 GiB = 3.91 TiB) and checks it against the free space under the test
  area's space limit; threads are per machine and the total is counted right (256 on 2 machines = 512). A run whose
  manual data does not fit stops before writing anything. Settings that need more buffer memory than the tuner
  would allow run anyway, with a warning.
- The card shows the final write and read commands. The dataset is written once from start to end first.
  `--blockvarpct` is added to write rounds when the machine's elbencho knows it.

**With and without spread_reads and spread_writes (NFSv3)**
- Tick **Compare with and without spread_reads and spread_writes** in the same card. After the NFSv3 goals, the app
  remounts with the other setting and runs each goal's best settings 3 more times. Each goal result shows both
  figures side by side with the faster one marked; the rounds are in the log.
- The faster setting (at least 3 % faster on average over the NFSv3 goals) is saved in the plan and used from the
  next run; with no clear gain the mount goes back as it was. It can also be set by hand (On, Off, or as the mount
  settings give it). Needs the VAST NFS driver on every machine; skipped with a warning otherwise.

## 2.1.12
localports finds each machine's data ports by itself right before mounting, and a correction: ARP is needed on RDMA
too.

**Data ports found right before mounting**
- With localports on, a machine with no ports saved gets them found right before every mount (the Mount buttons, the
  tuning runs and the fio plans), with three read-only commands: `ip -br addr` (cards that are UP with an IPv4 on the
  same network as the VIPs; for a routed data network, the route's card and the cards on its network),
  `ibdev2netdev` (for RDMA mounts only cards whose RDMA port is Up) and `ip route get <first VIP>` (the port in use
  today; it is listed first). Never the SSH address. The three commands, their output and the localports picked
  go to that machine's console (Mount buttons) or the run log.
- Fewer than two ports found: that machine mounts without localports and the log says so.
- Ports saved by hand on Data ports still win. **Find data ports** now only shows what each machine has and the
  localports a mount would use; it no longer fills the boxes.
- The suggestion's **Use this** ticks the localports box (no placeholder to fill in), and the environment check is
  happy with no ports saved when it sees two or more.

**ARP on RDMA (correction to 2.1.11)**
- VAST's NFS driver guide says localports needs ARP set for the interfaces on every transport; only source-based
  routing is TCP-only. 2.1.11 checked and explained ARP for TCP only. The environment check now warns about ARP
  (`arp_ignore=1`, `arp_announce=2`) on TCP and RDMA, reminds about routing on TCP, and fails when a listed
  interface name has no IPv4 address or is down (the mount would fail). Screen text, suggestion, manual (8
  languages) and notes corrected. The app still never changes a machine's network settings.

**Tests**
- `tests/test_localports.py`: the three commands' output, RDMA Down ports left out, saved values winning, the
  run's search before mounting, ARP on RDMA. `tests/ui_localports.js`: found ports reach each machine's mount, the
  console shows the three commands, a saved value wins.
- `tests/ui_flows.js` waits for the new screen instead of a fixed time.

## 2.1.11
localports for the NFS mounts, asked for on 2.1.10: a machine with two data ports now uses both.
- **Why:** mounts used nconnect and remoteports (every CNode), but each machine sent everything out of the one port
  its route to the VIPs uses. A machine with two 200 Gb ports stopped at about one port's speed (about 22 GB/s).
  The VAST NFS driver's `localports=` lists the machine's own data addresses, so the connections leave from all of
  them.
- **Mount settings:** each NFS mount (NFSv3, NFSv4.1) has a switch, "Use every data port of each machine
  (localports)", saved as `localports: on` in its mount section. Works with TCP and RDMA.
- **Data ports:** a new panel on Network and mounts lists each machine's data ports (`10.20.1.11~10.20.2.11`).
  **Find data ports** reads them from the connected machines (read-only: cards that are up, with an address, not the
  SSH address, at least as fast as the card the route to the VIPs uses) and fills only empty boxes; the user checks
  and saves. Each machine keeps its own list in its clients entry.
- **Mounts:** every mount (presets, tuning, plans) adds `localports=<that machine's ports>` when the switch is on and
  the machine has ports set; the command preview and the mounts list show it.
- **Environment check:** per machine, fails when localports is on without the VAST NFS driver, or names an address
  the machine doesn't have; warns when no ports are set (and shows what it found), when only one port is named,
  when ARP or the reverse-path filter isn't set for several ports over TCP, and when a machine has two or more data
  ports while localports is off.
- **Estimate and suggestions:** the clients' network estimate counts every port localports uses (one per machine
  otherwise) and says when a second port goes unused; the suggestions propose localports when every machine has two
  or more data ports and the driver, with the reason.
- **Report:** the mount line says "every data port of each client (localports)".
- **API:** `GET/PUT /api/v2/localports`, `POST /api/v2/localports/detect`; facts now carry each card's IPv4 addresses
  and the ARP settings.
- Manual (8 languages) and best-practices notes have the new row; new labels translated.
- Tests: `tests/test_localports.py` (forms, detection, mount rendering, settings, report, advice, environment check
  rows) and `tests/ui_localports.js` (switch, Find data ports, save, preview, each machine mounts with its own
  ports, all put back). `tests/ui_smoke.js` waits until a screen is ready twice in a row.

## 2.1.10
Three changes Alex asked for on 2.1.9: Check all and Install all on the Missing packages card, and "Show all goals"
on the Compare runs chart.

**Missing packages: Check all and Install all**
- **Check all** connects the machines that are not connected yet and checks every machine at once.
- **Install all** checks first where needed, then asks before installing, listing what goes on which machine (with
  the note that the VAST NFS driver is built for the kernel and needs a restart the app never does), then installs
  on every machine at once.
- While a check or an install runs, each machine's progress shows (waiting, running, done or failed) with a bar,
  and the line says which machines wait for an answer in their console.
- The card now says "Not checked yet" until a check has run (it said "Nothing missing" before any check), then how
  much is missing on how many machines, or "Nothing missing".
- Fix: the "Install all missing" button put its two numbers the wrong way round in English
  ("1 on 4 machine" for four packages on one machine).
- Server: a run reports each machine's state while it goes (`progress` in `GET /api/runs/<id>`).

**Compare runs: Show all goals**
- "Show all goals" is the first choice of the Goal list, and the one shown first. Every goal shows in one view: one
  group per goal, one bar per run (oldest first), each group with its own dashed goal line, met and below-goal
  colours as before. Throughput goals share one scale and IOPS goals have their own panel, so equal figures line up.
  The run tick boxes still show or hide a run in every group.

**Tests**
- `tests/ui_packages.js`: "Not checked yet" before a check, Check all connects and checks both machines, Install all
  asks first, the run shows each machine, the installer's question is answered in each console, and both
  machines end with nothing missing.
- `tests/ui_persist.js`: Compare runs opens on "Show all goals" with one group and goal line per goal, and equal
  goals at the same height.
- `tests/ui_smoke.js` waits for each screen to appear instead of a fixed time, so a site with many result files no
  longer fails it by being slow.

## 2.1.9
Fix for Connect all failing on the first click, reported on 2.1.8.
- **Cause:** on the Machines screen, Connect all (and a machine's own Connect button) opened a new console for each
  machine and then checked at once whether it was connected. A new console only signs in when a page asks it to,
  so the check saw it as not connected and showed "could not connect". The second click asked the console to
  reconnect, which signs in and waits, so it worked.
- **Fix:** Connect all now asks each new console to connect and waits for the sign-in, so one click is enough. When a
  machine still can't connect, the message adds the reason.
- **Workaround in 2.1.8:** click Connect all a second time.
- The step labels "partly done" and "needs attention" on the setup steps are now translated in all 7 languages.
- Test: `tests/ui_connect.js` closes every console, clicks Connect all once and checks both machines connect with no
  error (it fails on 2.1.8).

## 2.1.8
Three fixes reported on 2.1.7: an expired cluster login, an empty All sites screen, and goal marks that sat in
different places for equal goals.

**The cluster login expired and was never renewed**
- **Cause:** with username and password, the app logs in to VMS once and reuses that login. When VMS expired it,
  VMS answered `403 token_not_valid` ("Token is expired"), and the app only logged in again on `401`, so every call
  to the cluster failed (for example the site teardown) until the app was restarted.
- **Fix:** on `401`, or `403` that says the token is not valid, the app logs in again and retries the request once.
  A plain "no permission" `403` is not retried.
- **Workaround in 2.1.7:** restart the app (App settings > Restart app), then try again.
- Tests: `tests/test_v218.py`.

**All sites said "No test site is open" and showed no sites**
- **Cause:** the new All sites screen reads `/api/v2/sites`, which the server only answered while a site was open.
  Starting the app with a plain `./run.sh`, or removing the open site, left none open, so the screen failed. The
  sites themselves were never touched: they stay in the `sites` folder, which updates do not change.
- **Fix:** `/api/v2/sites` works with no site open, like the classic site list.
- **Workaround in 2.1.7:** click "Use the classic screens", open the site there, then go back to the new screens;
  or start the app with the site named: `./run.sh sites/<folder>`.
- Tests: `tests/test_v218.py` and `tests/ui_nosite.js` (All sites, New site, Plan templates, Recycle bin and App
  settings with no site open, and opening a site from All sites).

**Goal marks in different places for equal goals**
- **Cause:** in the presenter view, the "Results against goals" page scaled each bar to its own result, so two
  goals of 8 GB/s put their black marks in different places and a bigger goal could sit further left.
- **Fix:** every bar of one unit now shares one scale, from 0 to a round number above the largest result or goal:
  one for throughput (GB/s) and one for IOPS. Equal goals line up, a bigger goal is always further right, and a
  light row of tick labels under each group shows the scale. The page for each goal uses the same scale.
- Changing the plan shown in the presenter view now also updates the page count.
- The PowerPoint and Word reports were already drawn on one shared axis, so they are unchanged.
- Test: the refresh check now runs a plan with two equal goals and checks that their marks line up, the bars
  follow their values, and the tick labels run from 0 to the top of the scale.

## 2.1.7
Fix for a plan that showed "Running…" with no test running, reported on 2.1.6.
- **Cause:** the plan screen and the Test plans list read the run state once, when they open, and never again. A
  screen opened while a plan ran (its clean-up included, which can take minutes after the last goal) kept showing
  "Running…" after the run ended, until the page was reloaded.
- **Fix:** both screens now follow the run every 4 seconds. When the run ends, the plan screen reloads by itself,
  or, with unsaved changes, only its Run buttons change, so the edits stay. While the plan runs, the line under
  the button says what it is doing now (for example the clean-up). The server also never reports a run as
  running once its flow has ended; such a run shows as failed, with a note to see Logs.
- Translations for the new "Now: {0}" label in 7 languages.
- Tests: 2 unit tests and 3 page checks (a plan screen and the list kept open through the end of a run).

## 2.1.6
A fix and a change request reported on 2.1.5.
- **Speed limit 0 = no limit.** On Test area › Edit names, a Read or Write speed limit of 0 made the setup step
  "Create QoS policy" stop with "Unresolved reference ${vars.qos_read_limit_mbps}": a 0 typed without a unit gave no
  MB/s value. Now a bare 0 means no limit for any speed or size field (the soft space limit too), and the field
  keeps it as "0 MB/s" or "0 TB". When both speed limits are 0, no QoS policy is made at all (the VMS refuses one
  whose limits are all 0), the folder is created without one, and clean up has nothing to delete for it. Speed
  limits then reads "Off: no speed limit on the folder", with no button. One limit set and the other 0 still makes
  the policy as before. A number with no unit, like 500, is refused with "add a unit, for example 500 MB/s".
- **Close names** sits to the right of **Save as site default** at the bottom of the names form, so a long form
  needs no scroll back up; focus goes back to Edit names.
- **Translations:** a new check in `tests/ui_smoke.js` collects every text the screens write that a language file
  lacks. It found 235 labels that were never translated (settings forms, the names form, the glossary, plan
  starters, console menus, status words); they are now translated in all 7 languages. The permission table's rows
  are translated too.
- The manual (8 languages) says that 0 for both speed limits before setup means no speed limit at all.
- The mock VMS refuses a QoS policy whose limits are all 0, like the VMS.
- Tests: 7 unit tests, 2 click-through checks, and the translation check in all 7 languages.

## 2.1.5
The manual, deck and screen translations, held since 2.1.0, now cover every change up to this version. No app
behaviour changes.
- **Screen translations:** about 240 labels added since 2.0.0 are translated into Indonesian, Japanese, Korean,
  Thai, Vietnamese, Simplified Chinese and Traditional Chinese (2,119 labels in each language, all covered). The
  check-row name "S3 upload part size" and the running indicator's labels are translated too.
- **Manual (8 languages):** a "What changed in 2.1" list; the address pool steps (one network, pick on the map,
  Allow this network), Mount examples and S3 sign-in; Machines (pop-up, Missing packages, Install all missing);
  Checks for this site and the TCP or RDMA transport; the Run plan button and its reasons; fio's 3 timed rounds;
  the S3 upload part size; runs, checks and consoles that keep going through a reload; command cards; two-pane
  Logs; and a new list of known limits for 2.1.5.
- **Deck (8 languages):** the matching slides are updated and all 8 decks are rebuilt.
- **firsttest.md** points version 2 users to the manual.
- The translations still need a review by native speakers.

## 2.1.4
Fix for an S3 run that stopped before it started, reported on 2.1.3.
- **S3 writes stayed within the 10,000-part limit only for small objects.** The S3 dataset is written as large
  objects (for example 16 objects of 233 GiB) with a 16m block size, so each object needed 14,912 upload parts.
  S3 allows 10,000 parts per object, so elbencho stopped before the dataset write and every S3 goal ended
  "not measured". S3 writes now use the smallest block size, a power of two in MiB, that keeps each object at
  10,000 parts or fewer (32m for 233 GiB objects), and write tuning skips block sizes that are too small for the
  objects. elbencho's own check is never turned off (no `--s3nompcheck`). Reads (ranged GETs) and the delete
  step have no part limit and are unchanged.
- **Warned before the run:** the environment check has a new "S3 upload part size" line with the objects' size
  and the part size the writes use; S3 plans get a "S3 objects stay within 10,000 upload parts" item in Suggested
  settings; the Elbencho S3 Write preset warns, with the block size to use, when its object and block sizes need
  more than 10,000 parts.
- The mock client now refuses S3 writes with too many parts, like elbencho does.
- Tests: 8 unit tests. The manual and translations are not changed.

## 2.1.3
Two change requests on 2.1.2.
- **Run plan in the plan editor:** the bottom bar (estimated time, Suggested settings, Save) now has a Run plan
  button too. It saves unsaved changes first, then starts the run the same way as the header button and opens
  Live run. When the plan can't run, both buttons are off and one line under them says why, with a link where it
  helps: no machines ticked, machines no longer on the site, no goals or goals to fix, another plan or a check
  running, changes left on the machines, or a failed environment check (unless the plan checks first). While the
  plan runs, the button reads "Running…" and opens Live run.
- **Tests and consoles survive a refresh and moving between screens.** Plan runs, site checks and consoles
  already ran on the server; these were lost before and are fixed:
  - The vperfcheck pre-check and the SSH trust steps (set up, test, remove) ran only while the page waited for
    them, so a refresh or another screen cut them off and their result was gone. They now run on the server as
    jobs; the vperfcheck screen follows a running or recent job again, with every step so far.
  - The vperfcheck screen remembered its run only in that browser tab. It now asks the server for the running
    vperfcheck, so a new tab or a restarted browser finds it.
  - Consoles not shown on any page for 60 minutes were closed even while a plan or check was using them. They are
    no longer closed while a test, check or job runs.
  - Nothing showed that a test was running on other screens. The menu now shows what is running (test plan,
    environment or network check, workbench, vperfcheck, commands) with a link back to it, on every screen.
  - Starting a second run was already refused by the server; the editor's button now says so before you press it.
- API: `GET /api/activity` (what is running, with a link), `GET /api/jobs?kind=` and
  `GET /api/jobs/{id}/follow?start=` (replay a job's lines, then follow it until it ends).
- Tests: 5 unit tests, 3 mock-run checks (console reconnect replays its text without a second session, a
  pre-check finishes after the page leaves, a reload mid-run keeps the run and its log), and a new page test
  `tests/ui_persist.js` (Run plan button, refresh mid-run, away and back). The site teardown stream still runs
  only while its page waits; it is not a test and is left as it was. The manual and translations are not changed.

## 2.1.2
Four change requests and one display fix reported on 2.1.1.
- **Progress while checks run:** the site check (network and data paths) and the preflight check now show a
  progress bar, "Step x of y" with what is happening, time elapsed, and each machine's state (waiting, running,
  done, failed). Run buttons say "Running…" and can't be pressed twice. The animation stops when the system asks
  for reduced motion, and screen readers hear each step. API: `/api/workbench` adds `progress` and `now`.
- **Logs:** the log screen is now two panes, the list on the left and the reader on the right. The newest log
  opens first; failed logs are marked in the list and open at their error. The reader splits output by machine,
  and has Copy, Wrap, Find with next/previous, and Download. Arrow keys move through the list. On a narrow screen
  the panes stack and the reader has a Back button.
- **Command cards:** elbencho, fio, vperfcheck, iperf3 and mount commands show on a card with its own colour,
  one option group per line, a "Show as one line" toggle, Copy (always copies the one-line command), and the main
  settings in plain words (for example "16 threads per machine", "8 connections per mount").
- **Spacing:** cards on Live run no longer touch each other.
- **Fix:** while a plan runs, only the goal being measured shows "running"; the others show waiting or done.
- Tests: 4 unit tests, 2 mock-run checks and about 40 click-through checks. The manual and translations are not
  changed; new labels are English until those are updated (held with 2.1.0's).

## 2.1.1
Two fixes reported on 2.1.0.
- **Address pool card:** Show the address map now opens the map for any network you type. For a network outside
  "Ranges the pool may use" every address shows as Not allowed (the ones the cluster already uses show who holds
  them), and a new **Allow this network** button adds that network's .1 – .254 to the ranges after asking, with
  the old settings kept as a backup. Before, the button only showed the warning. API: `POST /api/vip/check`
  takes an optional `prefix`; new `POST /api/vip/allow`.
- **Advanced mode:** the "advanced" label next to Consoles in the menu ran into the word ("Consolesadvanced").
  Turning Advanced mode on reset every Advanced-only part to the browser's default layout; they now keep their
  own layout (menu rows, buttons, form fields), and the label is a small badge.
- Tests: 4 unit tests and 11 click-through checks. The manual and translations are not changed (held with 2.1.0's).

## 2.1.0
Fixes and screen changes reported on 2.0.0, built to the mockups in row 8 of the design canvas. Minor version: new
features, existing sites and settings keep working, and /classic is unchanged. The manual, deck, runbook and screen
translations are not updated in this release; they follow once the fixes are done.

- **Machines:** add and edit a machine in a pop-up; each row has Edit, Connect or Disconnect, and Delete; **Connect
  all** and **Disconnect all**; a **Missing packages** card with Install per machine and **Install all missing**.
- **Network and mounts:** **Checks for this site** runs the environment check and a network path check (path MTU
  with tracepath, iperf3 speed between the machines) without a test plan, and shows RDMA ready per machine. Its
  suggestions are saved for new plans. Only the protocols that are on are shown. Each NFS version has a **Transport**
  choice, TCP or RDMA with its port (20049 by default), and a mount command preview. RDMA is a transport, not a
  protocol.
- **Test area:** **Mount examples** for each NFS version that is on, over TCP and over RDMA, each with Copy, using
  the saved nconnect and mount point. **S3 sign-in** shows the endpoint, bucket and access key, and the secret key
  masked, with Show (hidden again after 30 seconds) and Copy. `/api/tenants` no longer returns saved secrets.
- **Address pool:** type one network (first three parts of the address), pick the first and last free address on
  the map; Start and End fill in. A network outside the allowed ranges gets a lasting message and keeps what you
  typed.
- **Sign-in:** Cluster connection and Site settings › Access show only the chosen method's fields, and offer to clear
  the secret that is no longer used.
- **Environment check** can run for the whole site with no plan. Check row names and short details are shown in the
  screen language once translations are added.
- **fio goals** run 3 timed rounds and report the median and spread. **S3 write IOPS** goals are allowed (small
  objects under their own prefix, deleted after the test).
- **Settings backups:** Site settings › Text (YAML) lists the backups with **Restore**; the current file is kept as a
  backup first. Two saves in the same second now keep both copies.
- Messages from the app name the v2 screens. Package installs on apt never stop to ask a question. `iperf3` and
  `tracepath` are in the example package list.
- Tests: 86 unit tests, the mock end-to-end run, the screen smoke test in 8 languages and a new click-through test
  (`tests/ui_flows.js`).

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
- **Languages:** the screens, the manual and the training deck come in English, 简体中文, 繁體中文, Bahasa Indonesia,
  ไทย, Tiếng Việt, 한국어 and 日本語. Not yet reviewed by native speakers.
- **Known limits:** fio gives one run per goal (no spread, no repeat); elbencho rounds report no latency; S3 write IOPS
  is not tested; messages written by the app itself are in English. The full list is in the manual, section 13.

## 1.17.0
- **UI languages: 한국어 and 日本語** join English, 简体中文, 繁體中文 and Bahasa Indonesia in the language picker, for
  every translated string, with Korean / Japanese fonts. Not yet reviewed by native speakers.
- **🧪 Auto Performance Workbench: mount settings for this environment.** The environment check suggests, per NFS
  protocol and with the reason, **nconnect** (enough 2.5 GB/s connections for the clients' NIC, 4 / 8 / 16), **spreading
  over all VIPs** (VAST NFS client `remoteports`, so a client uses every CNode, not one) and **read-ahead** (one rsize
  per connection, 4-64 MB; kept when already in range). **⚙ Use suggested mount settings** puts them in the settings
  and checks again. The Protocols table has new **nconnect** and **all VIPs** fields, applied on top of the mount
  settings; nconnect over 16 without the VAST NFS driver fails the check.
- **Cool-downs no longer use up the budget**: the budget's clock stops while cooling down, so a cool-down never costs
  a round (the plan's total time includes them). The between-rounds cool-down no longer runs twice after the dataset.

## 1.16.0
- **🧪 Auto Performance Workbench**, step 2 of 3: the **tuning rounds**. Each round is a distributed elbencho run from
  the coordinator (`--hostsfile`, `--timelimit`), saved as a performance run (group `workbench`). A dataset of large
  shared files (S3: objects) is written once; then per target area (writes first) the workbench searches threads →
  queue depth → block size → buffered reads, keeps a change when it is ≥ 3 % better, keeps pushing after the target is
  reached, and repeats the best settings until the time is up. Each round names what limited it (QoS, the clients'
  network, client CPU, the cluster, or nothing saturated yet).
- **Remount proposal**: below target with nothing saturated, the workbench asks to remount NFS with `nconnect=16`;
  **Approve and remount** or **Skip**.
- **Live chart**: clients (elbencho `--livecsv`, every second) and cluster (VMS analytics, 10 s) on one axis, a marker
  per round, round averages, the target; hover for the figures. **Rounds** table with settings, result, % of target,
  client CPU and the limit. **⏭ Next area** / **⏭ Next protocol** move on after the current round.
- Fixes: the environment check kept the mount options for the realistic targets (they were lost when the VMS check
  ran, so a mount with nconnect looked like a single connection); sudo without a password (NOPASSWD) works.
- **Cool-down** settings (seconds): between rounds (default 0), between write and read (30), between protocols (30);
  Stop and Next end a cool-down early.
- **📊 Performance report** button when a test has finished: the same report dialog as tab ② Performance, with this
  test's rounds ticked. The last test's rounds are kept across app restarts (`results/.workbench-last.json`).
- **■ Stop & restore** sits in the Live card, next to the chart.
- Settings redesigned: four numbered panels (Clients, Protocols, Targets, Timing), units inside the fields (KB, min,
  GB/s, IOPS, s), targets as tiles, unticked rows dimmed, the elbencho port under Advanced, and a summary line with
  **🔍 Check environment** at the bottom.
- Environment check redesigned: a status bar with the actions (Start, Check again, Use realistic targets), problems
  and warnings listed first, the clients side by side (one row per check), the VMS beside them, and a **Targets
  against what the hardware allows** panel: a card per target with the realistic value, the limit, and a bar per
  ceiling with the target as a dashed line.
- **Rounds** table: the full elbencho command of every round, with a copy button.
- A round above the cluster's expected figure is no longer called cluster-limited (the expected figure is too low).
- 📈 Chart: bar and band labels fit their space (cut with "…", the full name on hover); workbench rounds are labelled
  "R2 · write tp" with their settings underneath.
- dev/mock_ssh.py simulates tuning rounds (throughput that grows with threads × queue depth, live CSV, CPU counters).

## 1.15.0
- **🧪 Auto Performance Workbench** (new tab), step 1 of 3: tick the clients (one coordinates and also generates load),
  the protocols (NFSv3, NFSv4, S3) with a path on the clients or a bucket, read-ahead and a time budget each, and the
  target areas (read / write throughput, read / write IOPS) with a target each. **🔍 Check environment** shows the test plan and runs the read-only check; **▶ Start automatic testing** (in the Environment check card, next to **↻ Check again** and **■ Stop**):
  - checks the environment, read-only: consoles, sudo, elbencho (version, `--timelimit`, `--livecsv`), the elbencho port,
    the mount points (refused when mounted or not empty), the data NIC to the VIPs and its speed, NFS / S3 reachability,
    the VAST NFS driver when the mount options need it; on the VMS the cluster, VIP pool, the view's protocols (live),
    S3 keys and bucket, quota and QoS; and an estimate against the targets (clients' network, the cluster's front-end
    network, the expected figures of the Performance report, QoS limits, dataset size against the quota), with a
    **realistic target** per throughput area and **🎯 Use realistic targets** (NIC line rate × 88 % read / 75 % write,
    less at MTU < 9000, ~2.5 GB/s per client without nconnect / multipath; the cluster network; expected; QoS);
  - starts `elbencho --service` on every client (own port, 1619) and writes the hostsfile on the coordinator;
  - per protocol: mounts the view at the workbench's own mount point on every client, sets read-ahead, creates the
    dataset folder; then pauses (**⏭ Next protocol**) - the tuning rounds and the live chart come in step 2;
  - cleans each protocol up (dataset deleted, read-ahead restored, unmounted, folder removed) and stops the services.
  - **■ Stop & restore** at any time. Every change is written to a ledger file first, so after an app restart the tab
    offers **↺ Restore clients**, which undoes exactly what the workbench did.
  - The Live card shows any client's console (the same session as tab ②) with the workbench's commands.
- Restart, switching and closing a site are refused while the workbench runs.
- dev/mock_ssh.py answers the workbench's commands (facts, mounts, read-ahead, services), for trying it offline.

## 1.14.0
- **Delete forever** for sites in **VMS Record Deleted Sites**: after typing the site name, moves the site's folder to the
  Recycle Bin (Windows) or Trash (macOS, Linux). It is never deleted directly; when the bin can't be used, nothing is
  deleted. Recorded in the delete log. New package `Send2Trash`: stop the app and start it with the run script once.
- The **VMS record deleted** tag is on one line.
- README and tester manual updated for 1.7 to 1.14.

## 1.13.0
- ⚙ Configuration: **Mount NFSv3** (the `mount` section) and **Mount NFSv4** (`mount_nfs4`) cards, each with its own mount
  point, options, command and read-ahead, and its own Save / Revert. The elbencho NFSv4 card holds the benchmark only.
- **File System** is grouped under NFSv3 and NFSv4, and lists a protocol only when it is enabled on the site's view. Unmount
  is always listed. The existing commands are now called Mount NFSv3, Mount Status NFSv3, Set Read-ahead NFSv3 and Unmount
  NFSv3 (existing config files are not changed). Restart the app for the new names.

## 1.12.0
- **Check availability** next to the tenant name (tab ①): asks the VMS, read-only, whether the tenant name and every name
  built from it are free, with the bucket and a local provider left over from an earlier delete. Needs an app restart.

## 1.11.0
- ⚙ Configuration: three **elbencho cards, NFSv3, NFSv4 and S3**, in the form after `mount`, with every setting and command
  and their own Save / Revert. They replace the Elbencho settings card and the form's `elbencho` section. Needs an app restart.

## 1.10.0
- **Performance Test** lists NFSv3, NFSv4 and S3 only when the protocol is enabled on the site's view, and names the ones
  it leaves out. Live from the VMS, else as recorded at onboarding; everything is listed when that isn't known.
- **Consoles** and **Performance results** (tab ②) fold to their title bar, like Presets. Remembered in the browser.
- **Tenants tab**: the View box shows the protocols enabled on the view, read live from the VMS (NFSv3, NFSv4, S3, SMB and
  any other), and says when they differ from what was recorded at onboarding. Needs an app restart.

## 1.9.0
- **Separate elbencho settings for NFSv3, NFSv4 and S3**: ⚙ Configuration → Elbencho settings, one tab per protocol.
  NFSv3 stays in the `elbencho` section, NFSv4 is `mount_nfs4` + `elbencho_nfs4`, S3 is `elbencho_s3`. Existing sites get
  the NFSv4 and S3 defaults built in; a save writes only the values that changed.
- **NFSv4**: Mount / Mount Status / Set Read-ahead / Unmount NFSv4 (own mount point, `/mnt/vast-nfs4`), Elbencho NFSv4
  Write / Read / Auto Write/Read and Delete Elbencho NFSv4 Files. The benchmarks refuse to run on anything but an NFSv4 mount.
- **Performance Test** is grouped under NFSv3, NFSv4 and S3 headings.
- View box: **NFS4** protocol checkbox, off by default. Views already on the VMS are not changed.
- Runs record their protocol, and the reports name it. README updated for 1.7 to 1.9. Needs an app restart.

## 1.8.0
- **Elbencho S3 Write / Elbencho S3 Read** (tab ②, Presets → Performance Test), in every site: elbencho in distributed
  mode over all the ticked clients, with the onboarded S3 user's keys, the tenant VIPs and the view's bucket. A dialog
  shows the settings, the total size and the command line first, and warns when a write is larger than the quota. The
  keys are never on a command line or in a log. Defaults: new `elbencho_s3` config section. Needs an app restart.

## 1.7.0
- **UI languages**: English, 简体中文, 繁體中文 and Bahasa Indonesia, with a language picker in the top bar. The choice is
  kept in the browser and switching needs no reload. Config keys, commands, console output, messages from the server
  and the PowerPoint / Word reports stay in English. Translations are in `static/i18n.js`.

## 1.6.0
- **vperfcheck** (tab ②, **Presets → Vast**): VAST's profile-driven elbencho wrapper, run from one client (the
  coordinator) against all the ticked clients together, for the file system and S3.
  - **⚙ Configure vperfcheck** window with all the settings, the command line, Pre-check / Dry run / Run / Stop, and
    **💾 Save**: kept in the browser and on the site, and logged in 🗒 Logs (`vperfcheck-config`, with the command line).
    Closing with unsaved changes asks first.
  - **⤓ Export configuration / ⤒ Import site** carry the saved vperfcheck settings (not the lab's run state or any
    S3 key). The browser takes the open site's saved settings, so switching or importing a site no longer shows the
    previous site's vperfcheck settings.
  - **⤓ Install / update** onto the shared VAST view; **✓ Pre-check** of everything it needs.
  - **🔑 Set up SSH trust** from the coordinator to the clients (dedicated key, marked `~/.ssh/config` block; existing
    keys, settings and password logins are kept), **🔌 Test SSH between clients**, **Remove SSH trust**.
  - **▶ Run / Dry run / ■ Stop** with the dataset (auto / existing / fixed size), profiles, time, threads, loop,
    latency and advanced options; the command line is shown first. The elbencho services are stopped after every run.
  - **S3**: the keys onboarding created (or a typed pair, used once), the tenant VIP pool as endpoints, the view's bucket.
    The secret is masked in the console and never logged.
  - Results (one row per profile, with latency percentiles) in Performance results, 🗒 Logs (json / txt / csv), Chart
    and the PowerPoint / Word reports. **📦 Package results** downloads vperfcheck's package.
  - Guards for vperfcheck 2026-10-02's limits: "use the existing dataset" only for the target it laid out last, Auto
    size for the first run on an empty S3 prefix, a warning when clients log in as different users.
- **Packages moved into Presets → Client Cmds** (the Required packages section is gone): Check packages, Show last
  check, Install missing, Update packages, and the config's `section: packages` presets (Check VAST driver version).
  - The results open in a **window** when a check finishes (Esc / ✕ closes it; Show last check opens it again). Its
    Install / Reinstall / Uninstall buttons close it so the consoles stay visible, and it opens again after the re-check.
  - The run log (🗒 Logs, `.txt`) now has a readable **PACKAGES** table per client (ok / MISSING, version, updates).
- New config section `vperfcheck:`; `jq` added to `packages.system` and `aws-cli` (AWS CLI v2) to Required packages.
- **Tester manual** (`VAST Test Bench - Tester Manual.pptx`) updated for 1.5 and 1.6: Disconnect all, Client Cmds →
  Packages and the Required packages window, the Vast menu, Configure vperfcheck, SSH trust, the vperfcheck flow,
  export of the vperfcheck settings and two new troubleshooting rows (44 slides).

## 1.5.0
- **`packages.system`** in the config: a plain list of OS packages (e.g. `curl`, `numactl`, `sysstat`, `ethtool`,
  `pciutils`) to check and install on the clients. Each is checked in the client's package database (`dpkg-query` /
  `rpm -q`, so library packages without a command are found too) and installed or updated with the client's package
  manager, together with the required packages. Use `{ name: x, package: { apt: a, dnf: b } }` when the name differs
  per distribution. Edit it in ⚙ Configuration → packages → system (one per line). New sites start with a suggested
  list; existing sites got an empty one.
- The **Required packages** table now has one row per package and one column per client, so a long list fits.
- **Install / Reinstall / Uninstall each package**: buttons in every cell of the Required packages table act on that
  client; **Install on all / Reinstall on all / Uninstall from all** under the package name act on every ticked client it
  applies to. Reinstall and Uninstall ask first. Packages are checked again afterwards.
  - Repo packages use the package manager (`apt-get install --reinstall` / `apt-get remove`, `dnf reinstall` /
    `dnf remove`, …), set as `reinstall` / `remove` under `package_managers` (built-in defaults for older configs).
  - Packages with their own install script need an `uninstall` command: added for **elbencho** (deletes the static
    binary) and **vastnfs** (purges the driver packages and rebuilds the initramfs; reboot to unload the driver).
    `reinstall` is optional and defaults to the install command.
- **Elbencho Auto Write/Read** idles between the write and the read: `elbencho.idle_before_read_seconds`
  (⚙ Configuration → elbencho; 30 by default, 0 = no idle). The app waits with a countdown in each console
  (nothing runs on the client) and the idle shows in the run log; it replaces the usual pause between commands there.
  Any preset can use an idle step: `- wait: <seconds>` (with an optional `label:`) in its `commands`.
- **⏏ Disconnect all** (Consoles card, next to Open all configured): closes the SSH connection of every console
  after a confirmation. The consoles and their output stay; ↻ Reconnect each one to connect again. A console that is
  running a preset is left connected and named in a message.
- On RHEL-family clients, `packages.system` also counts a package that *provides* the name (`curl-minimal` for `curl`).

## 1.4.0
- **✓ Verify on VMS** opens a window that shows each check live: connect to the VMS, then one GET per object
  onboarding created (tenant, VIP pool, view policy, view, quota, …) with what the VMS returned and how long it took,
  then the result is saved. Read-only. **↻ Verify again** re-runs it.
- **🔄 Restart app** button (top bar, or click the amber version badge): restarts the app with the same test site,
  counts down 5 seconds and reloads the page. Blocked while a test, onboarding or site delete is running.
- **Delete site** now also deletes the tenant's **local provider** (`provider-<tenant>`), which the VMS leaves behind:
  as the last step, right after the tenant (the VMS refuses to delete it while the tenant exists). A provider left behind by an
  earlier delete is found and deleted with **🧹 Check VMS for leftovers** (VMS Record Deleted Sites tab).
- Saved SSH clients: **✎ Edit** (name, host, port, user, password; rename keeps the saved password) and
  **🔌 Test** connection, shown step by step: host name → SSH port → login → a command → sudo.

- **VIP Pool** box lists the VIP IPs: the range step 1 will use, or the pool's live range on the VMS once it exists.
  The IP plan window takes a typed **Start IP – End IP** range; after the pool is created it changes the pool's range
  on the VMS (confirmation; refuses IPs held by another VIP pool or compute cluster).

- A malformed VIP candidate range (e.g. `end: 10.20.250`) now gives a plain message naming the setting - when the
  site opens, when the config is saved, and on **Check VIP ranges** - instead of `AddressValueError`.

- Password and token fields are masked text fields instead of browser password fields, so Chrome no longer shows
  "password found in a data breach" or offers to save the VMS / SSH passwords. 👁 still shows and hides them.

- **📊 PowerPoint performance report** from the performance runs you pick (highlights, throughput / IOPS per run,
  per-client throughput, all results, test setup), in the tester manual's template. Saved in results and listed in
  🗒 Logs with a download button. Needs `python-pptx` (added to requirements.txt; installed on the next start).

- Performance report: **Test Architecture**, **Estimated vs Actual** (targets typed in the report window, saved per site),
  **Cluster Performance** (VMS analytics per run window), **Latency** (P50 / P99 / P99.9 from elbencho `--lat --latpercent`);
  Throughput per Run shows time taken and P99 latency. Failed runs are not ticked by default.
- Performance report page 2: **Cluster Network Architecture** drawn from the VMS inventory - split (CNodes + DBoxes,
  front-end and back-end switches) or converged (EBoxes) - with counts, DBox model and link speeds; switch names typed
  in the report window.

- **⤓ Export configuration / ⤒ Import site**: a site's whole configuration (config.yaml, site.yaml, tenants.yaml,
  optionally saved passwords and onboarding state) as a .zip without logs; import creates a new site.

- **Word performance report** (with or instead of PowerPoint), laid out like the usual VAST benchmark write-ups, on a
  **report template** uploaded in ⚙ Configuration (logo, header / footer, styles, `{{placeholders}}`, `{{content}}`);
  starter template to download. Needs `python-docx` and `matplotlib` (installed on the next start).

## 1.3.0
- **Delete site** removes the tenant and everything under it from the VMS, in dependency order, in a 4-step modal.
- **Force delete tenant** when the VMS refuses because files are left (type `force delete <tenant>`).
- Local records and test results are kept: the site moves to the **VMS Record Deleted Sites** tab.
- **Delete log** of every VMS delete.
- Version number shown in the top bar.

## 1.2.0
- Presets grouped into dropdown menus.
- **Custom Linux commands** (Configuration tab) with export and import.

## 1.1.1
- Step-by-step tester manual (PPTX).

## 1.1.0
- **Chart** tab, Mount Status and Client Info presets; cleaner onboarding UI.

## 1.0.0
- First release: tenant onboarding, API tests, SSH client consoles, mount and performance tests.
