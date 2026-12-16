/* 🧪 Auto Performance Workbench tab: settings → Check environment (plan + read-only check) → Start (prepare, tune, restore) → results.
   The server runs the test (app/workbench.py); this page polls GET /api/workbench and shows its state.
   Uses globals from app.js: $, $$, esc, api, busy, uiConfirm, toast, store, termTheme, showTab. */

const WB = {
  st: null, seq: 0, log: [], timer: null, sessions: [], dirty: false,
  term: null, fit: null, ws: null, termSid: null,
};
const WB_PROTOS = { nfs3: "NFSv3", nfs4: "NFSv4", s3: "S3" };
const WB_VIEW_KEY = { nfs3: "NFS", nfs4: "NFS4", s3: "S3" };
const WB_AREAS = { read_tp: ["Read throughput", "GB/s"], write_tp: ["Write throughput", "GB/s"], read_iops: ["Read IOPS", "IOPS"], write_iops: ["Write IOPS", "IOPS"] };
const WB_PHASE = { idle: "not started", planned: "plan ready", checking: "checking", checked: "ready to start", check_failed: "check failed", preparing: "preparing",
  tuning: "tuning", restoring: "restoring", done: "finished", stopped: "stopped", failed: "failed" };
const WB_PILL = { checking: "running", preparing: "running", tuning: "running", restoring: "running", done: "done", stopped: "skipped",
  failed: "failed", check_failed: "failed", checked: "done", planned: "pending", idle: "pending" };
const wbActive = () => ["checking", "preparing", "tuning", "restoring"].includes(WB.st?.phase);

async function openWorkbench() {
  await wbRefresh(true);
  wbAttachConsole();
}

async function wbRefresh(full = false) {
  let st;
  try {
    [st, WB.sessions] = await Promise.all([api("GET", `/api/workbench?since=${full ? 0 : WB.seq}`), api("GET", "/api/sessions").catch(() => [])]);
  } catch (e) { $("#wbSettingsMsg").innerHTML = `<span class="err">${esc(e.message)}</span>`; return; }
  if (full || st.seq < WB.seq) WB.log = [];          // a new site, or the server restarted
  WB.log.push(...st.events);
  if (WB.log.length > 3000) WB.log.splice(0, WB.log.length - 3000);
  WB.seq = st.seq;
  const first = !WB.st;
  WB.st = st;
  if (first || full) { if (!WB.dirty) wbRenderSettings(); } else wbRenderClients();
  wbRenderTest();
  wbRenderLog(full);
  wbConsoleOptions();
  wbSchedule();
}

function wbSchedule() {
  clearTimeout(WB.timer);
  const visible = $("#t7")?.classList.contains("active");
  const tab = $("#wbTabState");
  if (tab) { tab.hidden = !wbActive(); tab.textContent = wbActive() ? "●" : ""; }
  if (!visible && !wbActive()) return;
  WB.timer = setTimeout(() => wbRefresh(), wbActive() ? 1000 : 4000);
}

/* ---------------- settings ---------------- */

function wbSettingsFromForm() {
  const s = { clients: [], protocols: {}, targets: {}, round_seconds: $("#wbRound").value, port: $("#wbPort").value };
  const ticked = $$("#wbClients input.wb-cl:checked").map((x) => x.value);
  const coord = $("#wbClients input.wb-coord:checked")?.value;
  s.clients = coord && ticked.includes(coord) ? [coord, ...ticked.filter((x) => x !== coord)] : ticked;
  for (const p of Object.keys(WB_PROTOS)) {
    const row = $(`#wbProtos tr[data-p="${p}"]`);
    s.protocols[p] = { enabled: $(".wb-on", row).checked, budget_min: $(".wb-budget", row).value };
    if (p === "s3") s.protocols[p].bucket = $(".wb-path", row).value.trim();
    else Object.assign(s.protocols[p], { path: $(".wb-path", row).value.trim(), read_ahead_kb: $(".wb-ra", row).value });
  }
  for (const a of Object.keys(WB_AREAS)) {
    const row = $(`#wbTargets tr[data-a="${a}"]`);
    s.targets[a] = { on: $(".wb-on", row).checked, value: $(".wb-val", row).value };
  }
  return s;
}

function wbRenderClients() {
  const st = WB.st, s = st.settings;
  const keep = $("#wbClients").children.length && WB.dirty ? wbSettingsFromForm() : s;
  const conn = (name) => WB.sessions.find((x) => x.name === name && x.status === "connected");
  const names = [...new Set([...(st.clients || []).map((c) => c.name), ...WB.sessions.map((x) => x.name)])];
  const coord = keep.clients?.[0];
  $("#wbClients").innerHTML = names.length ? `<table class="wb-table"><thead><tr><th>Test</th><th>Client</th><th>Console</th><th title="Sends the elbencho commands (--hostsfile); it also generates load">Coordinator</th></tr></thead><tbody>${names.map((n) => {
    const c = (st.clients || []).find((x) => x.name === n) || WB.sessions.find((x) => x.name === n) || {};
    const on = (keep.clients || []).includes(n), cs = conn(n);
    return `<tr><td><input type="checkbox" class="wb-cl" value="${esc(n)}" ${on ? "checked" : ""}></td>
      <td><b>${esc(n)}</b> <span class="muted small mono">${esc(c.host || "")}</span></td>
      <td>${cs ? `<span class="pill connected">connected</span>` : `<span class="pill new">no console</span>`}</td>
      <td><input type="radio" name="wbCoord" class="wb-coord" value="${esc(n)}" ${n === coord ? "checked" : ""}></td></tr>`;
  }).join("")}</tbody></table>` : `<div class="muted small">No clients in this site's configuration.</div>`;
  wbLockForm();
}

function wbRenderSettings() {
  const st = WB.st, s = st.settings, view = (st.view?.protocols || []).map((x) => String(x).toUpperCase());
  wbRenderClients();
  $("#wbProtos").innerHTML = `<thead><tr><th>Test</th><th>Protocol</th><th>Path on the clients / bucket</th><th>Read-ahead (KB)</th><th>Time budget (min)</th><th>On the view</th></tr></thead><tbody>${
    Object.entries(WB_PROTOS).map(([p, name]) => {
      const c = s.protocols[p] || {}, onView = !view.length ? null : view.includes(WB_VIEW_KEY[p]);
      const path = p === "s3"
        ? `<input class="wb-path mono" value="${esc(c.bucket || "")}" placeholder="${esc(st.view?.bucket || "the view's bucket")}">`
        : `<input class="wb-path mono" value="${esc(c.path || "")}" placeholder="/mnt/vast-bench-${p}">`;
      return `<tr data-p="${p}"><td><input type="checkbox" class="wb-on" ${c.enabled ? "checked" : ""}></td><td><b translate="no">${name}</b></td>
        <td>${path}</td><td>${p === "s3" ? `<span class="muted">-</span>` : `<input type="number" class="wb-ra" min="0" step="1" value="${esc(c.read_ahead_kb ?? "")}">`}</td>
        <td><input type="number" class="wb-budget" min="1" step="1" value="${esc(c.budget_min ?? 15)}"></td>
        <td>${onView === null ? `<span class="muted small">unknown</span>` : onView ? `<span class="proto on">yes</span>` : `<span class="proto off" title="Not enabled on the view: the check will fail">no</span>`}</td></tr>`;
    }).join("")}</tbody>`;
  $("#wbTargets").innerHTML = `<thead><tr><th>Test</th><th>Target area</th><th>Target</th><th></th></tr></thead><tbody>${
    Object.entries(WB_AREAS).map(([a, [label, unit]]) => {
      const t = s.targets[a] || {};
      return `<tr data-a="${a}"><td><input type="checkbox" class="wb-on" ${t.on ? "checked" : ""}></td><td>${label}</td>
        <td><input type="number" class="wb-val" min="0" step="${unit === "IOPS" ? 1000 : 0.1}" value="${esc(t.value ?? "")}" placeholder="${unit === "IOPS" ? "e.g. 500000" : "e.g. 20"}"></td><td class="muted">${unit}</td></tr>`;
    }).join("")}</tbody>`;
  $("#wbRound").value = s.round_seconds;
  $("#wbPort").value = s.port;
  wbLockForm();
}

function wbLockForm() {
  const lock = wbActive();
  $$("#wbSettingsCard input, #wbSettingsCard select").forEach((x) => { x.disabled = lock; });
  $("#wbBegin").disabled = lock;
}

$("#wbSettingsCard").addEventListener("input", () => { WB.dirty = true; });
$("#t7").addEventListener("click", (e) => { if (e.target.dataset?.goto) { e.preventDefault(); showTab(e.target.dataset.goto); } });

async function wbCheckEnv(scroll = true) {
  $("#wbSettingsMsg").innerHTML = "";
  try {
    await api("POST", "/api/workbench/plan", { settings: wbSettingsFromForm() });
    await api("POST", "/api/workbench/check");
  } catch (err) {
    $("#wbSettingsMsg").innerHTML = `<div class="err">${esc(err.message).replace(/\n/g, "<br>")}</div>`;
    return;
  }
  WB.dirty = false;
  await wbRefresh(true);
  if (scroll) $("#wbTestCard").scrollIntoView({ behavior: "smooth", block: "start" });
}
$("#wbBegin").onclick = (e) => busy(e.target, () => wbCheckEnv());

/* ---------------- test ---------------- */

function wbStages(st) {
  const protos = (st.plan?.protocols || []).map((p) => p.proto);
  const list = [["plan", "Plan"], ["check", "Check"], ["services", "Prepare"], ...protos.map((p) => [`p:${p}`, WB_PROTOS[p]]), ["restore", "Restore"], ["results", "Results"]];
  const ph = st.phase, sg = st.stage || {};
  let cur = "plan";
  if (["checking", "checked", "check_failed"].includes(ph)) cur = "check";
  else if (sg.proto) cur = `p:${sg.proto}`;
  else if (sg.name === "services") cur = "services";
  else if (ph === "restoring") cur = "restore";
  else if (["done", "stopped", "failed"].includes(ph)) cur = "results";
  const ci = list.findIndex(([k]) => k === cur);
  const sub = sg.proto ? { prepare: "preparing", tune: "tuning", restore: "cleaning up" }[sg.name] || "" : "";
  return list.map(([k, label], i) => `<span class="wb-step ${i < ci ? "done" : i === ci ? (ph === "check_failed" || ph === "failed" ? "bad" : "cur") : ""}">${esc(label)}${i === ci && sub ? ` <small>${esc(sub)}</small>` : ""}</span>`).join(`<span class="wb-arrow" aria-hidden="true">›</span>`);
}

function wbRenderTest() {
  const st = WB.st;
  // what an earlier test left on the clients
  const lo = $("#wbLeftover");
  lo.hidden = !st.leftover;
  if (st.leftover) {
    const by = {};
    st.ledger.forEach((e) => { (by[e.client] ||= []).push(e.kind === "mount" ? `mount ${e.path}` : e.kind === "dataset" ? `dataset in ${e.path}` : e.kind === "service" ? `elbencho service :${e.port}` : e.kind === "read_ahead" ? `read-ahead of ${e.path} (was ${e.original} KB)` : e.kind === "mkdir" ? `folder ${e.path}` : e.kind); });
    lo.innerHTML = `<div class="card-head"><div><h2>⚠ The last test left changes on the clients</h2>
      <div class="small">${Object.entries(by).map(([c, l]) => `<b>${esc(c)}</b>: ${l.map(esc).join(", ")}`).join("<br>")}</div>
      <div class="muted small">Open these clients' consoles in tab ②, then restore them. A new test can start only after this.</div></div>
      <button class="btn primary" id="wbRestore">↺ Restore clients</button></div>`;
    $("#wbRestore").onclick = (e) => busy(e.target, async () => { await api("POST", "/api/workbench/restore"); await wbRefresh(); });
  }
  const card = $("#wbTestCard");
  card.hidden = !st.plan && !wbActive() && !["restoring", "done", "stopped", "failed"].includes(st.phase);
  if (card.hidden) return;
  const ph = st.phase;
  const pill = $("#wbPhase");
  pill.className = `pill ${WB_PILL[ph] || ""}`;
  pill.textContent = WB_PHASE[ph] || ph;
  const coord = st.plan?.coordinator || st.coordinator;
  $("#wbSub").textContent = st.plan ? `${st.plan.clients.length} client(s) · ${coord} coordinates · port ${st.plan.port} · about ${st.plan.total_min} min` : "";
  $("#wbStepper").innerHTML = wbStages(st);
  const err = $("#wbError");
  err.hidden = !st.error; err.textContent = st.error || "";
  // buttons
  const start = $("#wbStart");
  start.hidden = true;     // Start / Check again are in the Environment check card
  $("#wbNext").hidden = ph !== "tuning";
  $("#wbStop").hidden = !wbActive() || ph === "restoring";
  // countdown
  const cd = $("#wbCountdown");
  const ends = st.stage?.ends_at;
  cd.hidden = !(ph === "tuning" && ends);
  if (!cd.hidden) {
    const left = Math.max(0, Math.round(ends - Date.now() / 1000));
    cd.textContent = `${WB_PROTOS[st.stage.proto]} · ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")} left`;
  }
  wbRenderPlan(st);
  wbRenderChecks(st);
  wbLockForm();
}

function wbRenderPlan(st) {
  const p = st.plan, box = $("#wbPlan");
  if (!p) { box.innerHTML = ""; return; }
  const open = box.querySelector("details")?.open ?? !["checking", "preparing", "tuning", "restoring", "done", "stopped", "failed"].includes(st.phase);
  const n = { v: 0 };
  box.innerHTML = `<details class="wb-details" ${open ? "open" : ""}><summary><b>Test plan</b> <span class="muted small">· ${p.steps.length} steps · about ${p.total_min} min</span></summary>
    <div class="table-wrap"><table class="wb-table wb-plan"><thead><tr><th>#</th><th>Step</th><th>Detail</th></tr></thead><tbody>${p.steps.map((s) =>
      `<tr><td class="muted">${++n.v}</td><td>${esc(s.what)}</td><td class="mono small">${esc(s.detail || "")}</td></tr>`).join("")}</tbody></table></div>
    ${p.protocols.some((x) => x.mount_error) ? `<div class="err small">${p.protocols.filter((x) => x.mount_error).map((x) => `${esc(x.name)} mount: ${esc(x.mount_error)}`).join("<br>")}</div>` : ""}
    <ul class="small muted wb-notes">${p.notes.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></details>`;
}

function wbRenderChecks(st) {
  const box = $("#wbChecks");
  if (!st.checks?.length) { box.innerHTML = ""; return; }
  const bad = st.checks.filter((r) => r.status === "fail").length, warn = st.checks.filter((r) => r.status === "warn").length;
  const open = box.querySelector("details")?.open ?? true;
  const groups = [...new Set(st.checks.map((r) => r.group))];
  const icon = { ok: "✓", warn: "⚠", fail: "✖" };
  box.innerHTML = `<details class="wb-details" ${open || bad ? "open" : ""}><summary><b>Environment check</b> <span class="small ${bad ? "err" : warn ? "wb-warn" : "okmsg"}">· ${bad ? `${bad} to fix` : "passed"}${warn ? ` · ${warn} warning(s)` : ""}</span></summary>
    <div class="wb-checks">${groups.map((g) => `<div class="wb-cgroup"><div class="wb-cg">${esc(g)}</div>${st.checks.filter((r) => r.group === g).map((r) =>
      `<div class="wb-crow ${r.status}"><span class="wb-ci" aria-label="${r.status}">${icon[r.status] || "·"}</span><span class="wb-citem">${esc(r.item)}</span><span class="wb-cdet">${esc(r.detail)}</span></div>`).join("")}</div>`).join("")}</div>
    ${wbCheckBar(st)}</details>`;
}

/* Start / Stop / Check again, and the realistic targets, under the Environment check */
function wbCheckBar(st) {
  const ph = st.phase, b = [];
  const real = Object.entries(st.realistic || {}).filter(([a, r]) => st.settings.targets?.[a]?.on && Number(st.settings.targets[a].value) > r.value);
  if (ph === "checked" && !st.leftover) b.push(`<button class="btn primary" data-wb="start" title="Prepare the clients (services, mounts, read-ahead) and run the test">▶ Start automatic testing</button>`);
  if (["checked", "check_failed", "done", "stopped", "failed"].includes(ph)) b.push(`<button class="btn" data-wb="recheck">↻ Check again</button>`);
  if (real.length && !wbActive()) b.push(`<button class="btn" data-wb="realistic" title="Put these values in the targets and check again">🎯 Use realistic targets: ${real.map(([a, r]) => `${esc(WB_AREAS[a][0].toLowerCase())} ${r.value} GB/s`).join(", ")}</button>`);
  if (wbActive() && ph !== "restoring") b.push(`<button class="btn danger" data-wb="stop">■ Stop${ph === "checking" ? "" : " &amp; restore"}</button>`);
  const why = real.length ? `<div class="small muted wb-realnote">Realistic = the lowest of: the clients' NIC speed × 88 % (read) / 75 % (write), the cluster's front-end network × the same share, the cluster's expected performance (Performance report settings) and the QoS limit. A mount without nconnect or VAST multipath stops at about 2.5 GB/s per client.</div>` : "";
  return b.length || why ? `<div class="btn-row wb-checkbar">${b.join("")}</div>${why}` : "";
}

$("#wbChecks").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-wb]");
  if (!btn) return;
  e.preventDefault();
  const act = btn.dataset.wb;
  if (act === "start") return $("#wbStart").click();
  if (act === "stop") return $("#wbStop").click();
  if (act === "recheck") return busy(btn, () => wbCheckEnv(false));
  if (act === "realistic") {
    Object.entries(WB.st.realistic || {}).forEach(([a, r]) => {
      const row = $(`#wbTargets tr[data-a="${a}"]`);
      if (row && $(".wb-on", row).checked && Number($(".wb-val", row).value) > r.value) $(".wb-val", row).value = r.value;
    });
    return busy(btn, () => wbCheckEnv(false));
  }
});

function wbRenderLog(full) {
  const box = $("#wbLog");
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 30;
  if (full) box.innerHTML = "";
  const have = Number(box.dataset.last || 0);
  const fresh = full ? WB.log : WB.log.filter((e) => e.i > have);
  if (!fresh.length) return;
  box.insertAdjacentHTML("beforeend", fresh.map((e) => `<div class="wb-l ${e.lvl}"><span class="wb-t">${new Date(e.t * 1000).toLocaleTimeString()}</span>${esc(e.msg)}</div>`).join(""));
  box.dataset.last = fresh[fresh.length - 1].i;
  while (box.children.length > 3000) box.firstChild.remove();
  if (atEnd || full) box.scrollTop = box.scrollHeight;
}

$("#wbStart").onclick = (e) => busy(e.target, async () => {
  if (WB.dirty) {
    const ok = await uiConfirm({ title: "Settings changed", html: "<p>The settings were changed after the environment check. Start with the plan shown, or click Check environment again first?</p>", ok: "Start with this plan", cancel: "Back" });
    if (!ok) return;
  }
  await api("POST", "/api/workbench/start");
  await wbRefresh();
});
$("#wbNext").onclick = (e) => busy(e.target, async () => { await api("POST", "/api/workbench/next"); await wbRefresh(); });
$("#wbStop").onclick = (e) => busy(e.target, async () => {
  const ok = WB.st?.phase === "checking" || await uiConfirm({ title: "Stop & restore", danger: true, ok: "Stop & restore",
    html: "<p>Stops the test now. The elbencho services stop, the dataset is deleted, read-ahead is restored and the workbench's mounts are unmounted.</p>" });
  if (!ok) return;
  await api("POST", "/api/workbench/stop");
  await wbRefresh();
});

/* ---------------- live console: shows a client's console (the same session as in tab ②) ---------------- */

function wbConsoleOptions() {
  const sel = $("#wbConsoleSel");
  const ticked = WB.st?.settings?.clients || [];
  const list = WB.sessions.filter((x) => x.status === "connected" || x.status === "connecting")
    .sort((a, b) => (ticked.indexOf(a.name) + 1 || 99) - (ticked.indexOf(b.name) + 1 || 99));
  const key = list.map((x) => x.id).join();
  if (sel.dataset.key !== key) {
    const cur = sel.value || store.get("wb:console");
    sel.innerHTML = list.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}${x.name === ticked[0] ? " (coordinator)" : ""}</option>`).join("");
    sel.dataset.key = key;
    if (list.some((x) => x.id === cur)) sel.value = cur;
  }
  $("#wbTermEmpty").hidden = list.length > 0;
  $("#wbTerm").hidden = !list.length;
  if (list.length && sel.value !== WB.termSid && $("#t7").classList.contains("active")) wbAttachConsole();
}

function wbAttachConsole() {
  const sid = $("#wbConsoleSel").value;
  if (!sid || typeof Terminal === "undefined") return;
  if (!WB.term) {
    WB.term = new Terminal({ fontSize: 12, fontFamily: "ui-monospace, Menlo, monospace", theme: termTheme(), scrollback: 10000, rows: 22 });
    WB.fit = new FitAddon.FitAddon();
    WB.term.loadAddon(WB.fit);
    WB.term.open($("#wbTerm"));
    WB.term.onData((d) => WB.ws?.readyState === 1 && WB.ws.send(JSON.stringify({ type: "input", data: d })));
    new ResizeObserver(() => { try { WB.fit.fit(); } catch {} }).observe($("#wbTerm"));
  }
  try { WB.fit.fit(); } catch {}
  if (WB.termSid === sid && WB.ws && WB.ws.readyState <= 1) return;
  try { WB.ws?.close(); } catch {}
  WB.termSid = sid;
  store.set("wb:console", sid);
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/terminal/${sid}?cols=${WB.term.cols}&rows=${WB.term.rows}`);
  WB.ws = ws;
  ws.onmessage = (m) => {
    if (WB.ws !== ws) return;
    const msg = JSON.parse(m.data);
    if (msg.type === "replay") { WB.term.reset(); WB.term.write(msg.data); }
    else if (msg.type === "output") WB.term.write(msg.data);
  };
  // this viewer never resizes the remote terminal: tab ②'s console sets its size
}
$("#wbConsoleSel").onchange = () => wbAttachConsole();
$("#themeBtn").addEventListener("click", () => { if (WB.term) WB.term.options.theme = termTheme(); });

// the tab's ● shows a test running, whichever tab is open (plain fetch: no "open a site" redirect when no site is open)
async function wbPeek() {
  try {
    const r = await fetch("/api/workbench?since=999999999");
    if (r.ok) {
      const st = await r.json();
      const on = ["checking", "preparing", "tuning", "restoring"].includes(st.phase);
      $("#wbTabState").hidden = !on;
      $("#wbTabState").textContent = on ? "●" : "";
      if (on && !WB.timer) { WB.st = WB.st || null; wbRefresh(true); }
    }
  } catch {}
}
setTimeout(wbPeek, 1500);
