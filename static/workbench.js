/* 🧪 Auto Performance Workbench tab: settings → Check environment (plan + read-only check) → Start (prepare, tune, restore) → results.
   The server runs the test (app/workbench.py); this page polls GET /api/workbench and shows its state.
   Uses globals from app.js: $, $$, esc, api, busy, uiConfirm, toast, store, termTheme, showTab. */

const WB = {
  st: null, seq: 0, log: [], timer: null, sessions: [], dirty: false,
  points: [], sseq: 0, metric: "bw", metricManual: false, area: "",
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
    [st, WB.sessions] = await Promise.all([api("GET", `/api/workbench?since=${full ? 0 : WB.seq}&ssince=${full ? 0 : WB.sseq}`), api("GET", "/api/sessions").catch(() => [])]);
  } catch (e) { $("#wbSettingsMsg").innerHTML = `<span class="err">${esc(e.message)}</span>`; return; }
  if (full || st.seq < WB.seq) WB.log = [];          // a new site, or the server restarted
  WB.log.push(...st.events);
  if (WB.log.length > 3000) WB.log.splice(0, WB.log.length - 3000);
  WB.seq = st.seq;
  if (full || st.sseq < WB.sseq) WB.points = [];      // a new test, or the server restarted
  WB.points.push(...(st.points || []));
  WB.sseq = st.sseq;
  const first = !WB.st;
  WB.st = st;
  if (first || full) { if (!WB.dirty) wbRenderSettings(); } else wbRenderClients();
  wbRenderTest();
  wbRenderLog(full);
  wbRenderLive();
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
  const s = { clients: [], protocols: {}, targets: {}, round_seconds: $("#wbRound").value, port: $("#wbPort").value,
    cooldown: { round: $("#wbCoolRound").value, rw: $("#wbCoolRw").value, proto: $("#wbCoolProto").value } };
  const ticked = $$("#wbClients input.wb-cl:checked").map((x) => x.value);
  const coord = $("#wbClients input.wb-coord:checked")?.value;
  s.clients = coord && ticked.includes(coord) ? [coord, ...ticked.filter((x) => x !== coord)] : ticked;
  for (const p of Object.keys(WB_PROTOS)) {
    const row = $(`#wbProtos tr[data-p="${p}"]`);
    s.protocols[p] = { enabled: $(".wb-on", row).checked, budget_min: $(".wb-budget", row).value };
    if (p === "s3") s.protocols[p].bucket = $(".wb-path", row).value.trim();
    else Object.assign(s.protocols[p], { path: $(".wb-path", row).value.trim(), read_ahead_kb: $(".wb-ra", row).value,
      nconnect: $(".wb-nc", row).value.trim() || null, spread: $(".wb-spread", row).checked });
  }
  for (const a of Object.keys(WB_AREAS)) {
    const row = $(`#wbTargets [data-a="${a}"]`);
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
  $("#wbClients").innerHTML = names.length ? `<table class="wb-table wb-ctable"><thead><tr><th class="wb-ck"><span class="sr-only">Test</span></th><th>Client</th><th>Console</th><th title="Sends the elbencho commands (--hostsfile); it also generates load">Coordinator</th></tr></thead><tbody>${names.map((n) => {
    const c = (st.clients || []).find((x) => x.name === n) || WB.sessions.find((x) => x.name === n) || {};
    const on = (keep.clients || []).includes(n), cs = conn(n);
    return `<tr class="${on ? "" : "wb-off"}"><td class="wb-ck"><input type="checkbox" class="wb-cl" value="${esc(n)}" ${on ? "checked" : ""} aria-label="Test with ${esc(n)}"></td>
      <td><div class="wb-name">${esc(n)}</div><div class="muted small mono">${esc(c.host || "")}</div></td>
      <td><span class="wb-dot ${cs ? "on" : ""}"></span><span class="small">${cs ? "connected" : "no console"}</span></td>
      <td><label class="wb-radio"><input type="radio" name="wbCoord" class="wb-coord" value="${esc(n)}" ${n === coord ? "checked" : ""}><span class="small">${n === coord ? "coordinator" : ""}</span></label></td></tr>`;
  }).join("")}</tbody></table>` : `<div class="muted small">No clients in this site's configuration.</div>`;
  wbLockForm();
  wbSummary();
}

function wbRenderSettings() {
  const st = WB.st, s = st.settings, view = (st.view?.protocols || []).map((x) => String(x).toUpperCase());
  wbRenderClients();
  $("#wbProtos").innerHTML = `<thead><tr><th class="wb-ck"><span class="sr-only">Test</span></th><th>Protocol</th><th>Mount path on the clients / S3 bucket</th><th title="TCP connections per mount; empty = as in the mount settings (Clients · Mount)">nconnect</th><th>Read-ahead</th><th>Budget</th></tr></thead><tbody>${
    Object.entries(WB_PROTOS).map(([p, name]) => {
      const c = s.protocols[p] || {}, onView = !view.length ? null : view.includes(WB_VIEW_KEY[p]);
      const path = p === "s3"
        ? `<input class="wb-path mono" value="${esc(c.bucket || "")}" placeholder="${esc(st.view?.bucket || "the view's bucket")}" aria-label="S3 bucket">`
        : `<input class="wb-path mono" value="${esc(c.path || "")}" placeholder="/mnt/vast-bench-${p}" aria-label="${name} mount path">`;
      const tag = onView === null ? "" : onView ? `<span class="wb-tag ok" title="Enabled on the view">on the view</span>`
        : `<span class="wb-tag bad" title="Not enabled on the view: the check will fail">not on the view</span>`;
      return `<tr data-p="${p}" class="${c.enabled ? "" : "wb-off"}"><td class="wb-ck"><input type="checkbox" class="wb-on" ${c.enabled ? "checked" : ""} aria-label="Test ${name}"></td>
        <td><div class="wb-name" translate="no">${name}</div>${tag}</td>
        <td>${path}</td>
        <td>${p === "s3" ? `<span class="muted small">n/a</span>` : `<div class="wb-nccell"><span class="wb-in wb-in-xs"><input type="number" class="wb-nc" min="1" max="64" step="1" value="${esc(c.nconnect ?? "")}" placeholder="as set" aria-label="${name} nconnect"></span>
          <label class="wb-spr small" title="VAST NFS client: remoteports over every VIP in the pool, so each client uses every CNode"><input type="checkbox" class="wb-spread" ${c.spread ? "checked" : ""}> all VIPs</label></div>`}</td>
        <td>${p === "s3" ? `<span class="muted small">n/a</span>` : `<span class="wb-in wb-in-s"><input type="number" class="wb-ra" min="0" step="1" value="${esc(c.read_ahead_kb ?? "")}" aria-label="${name} read-ahead"><span class="wb-sfx">KB</span></span>`}</td>
        <td><span class="wb-in wb-in-xs"><input type="number" class="wb-budget" min="1" step="1" value="${esc(c.budget_min ?? 15)}" aria-label="${name} time budget"><span class="wb-sfx">min</span></span></td></tr>`;
    }).join("")}</tbody>`;
  $("#wbTargets").innerHTML = Object.entries(WB_AREAS).map(([a, [label, unit]]) => {
    const t = s.targets[a] || {};
    return `<label class="wb-tile ${t.on ? "" : "wb-off"}" data-a="${a}">
      <span class="wb-tile-h"><input type="checkbox" class="wb-on" ${t.on ? "checked" : ""}> ${esc(label)}</span>
      <span class="wb-in"><input type="number" class="wb-val" min="0" step="${unit === "IOPS" ? 1000 : 0.1}" value="${esc(t.value ?? "")}" placeholder="${unit === "IOPS" ? "e.g. 500000" : "e.g. 20"}" aria-label="${esc(label)} target"><span class="wb-sfx">${unit}</span></span></label>`;
  }).join("");
  $("#wbRound").value = s.round_seconds;
  $("#wbPort").value = s.port;
  const cd = s.cooldown || {};
  $("#wbCoolRound").value = cd.round ?? 0; $("#wbCoolRw").value = cd.rw ?? 30; $("#wbCoolProto").value = cd.proto ?? 30;
  wbLockForm();
  wbSummary();
}

function wbLockForm() {
  const lock = wbActive();
  $$("#wbSettingsCard input, #wbSettingsCard select").forEach((x) => { x.disabled = lock; });
  $("#wbBegin").disabled = lock;
}

$("#wbSettingsCard").addEventListener("input", () => { WB.dirty = true; wbSummary(); });
$("#wbSettingsCard").addEventListener("change", (e) => {
  if (e.target.matches(".wb-on, .wb-cl")) e.target.closest("tr, .wb-tile")?.classList.toggle("wb-off", !e.target.checked);
  if (e.target.matches(".wb-coord")) $$("#wbClients .wb-radio span").forEach((x) => { x.textContent = x.previousElementSibling.checked ? "coordinator" : ""; });
  wbSummary();
});

/* one line under the form: what Check environment will plan */
function wbSummary() {
  const box = $("#wbSummary");
  if (!box || !$("#wbProtos tr[data-p]")) return;
  const s = wbSettingsFromForm();
  const protos = Object.keys(WB_PROTOS).filter((p) => s.protocols[p].enabled);
  const mins = protos.reduce((a, p) => a + (Number(s.protocols[p].budget_min) || 0), 0);
  const tg = Object.entries(s.targets).filter(([, t]) => t.on).map(([a, t]) => `${WB_AREAS[a][0].toLowerCase()} ${t.value || "?"} ${WB_AREAS[a][1]}`);
  box.innerHTML = [`<b>${s.clients.length}</b> client${s.clients.length === 1 ? "" : "s"}${s.clients[0] ? ` (${esc(s.clients[0])} coordinates)` : ""}`,
    protos.length ? `<b>${protos.map((p) => WB_PROTOS[p]).join(", ")}</b>` : `<span class="err">no protocol ticked</span>`,
    `about <b>${mins}</b> min`, tg.length ? esc(tg.join(" · ")) : `<span class="err">no target ticked</span>`].join(" · ");
}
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
  const nAreas = (st.plan?.protocols?.[0]?.areas || []).length;
  $("#wbNext").hidden = ph !== "tuning" || nAreas < 2;
  $("#wbNextProto").hidden = ph !== "tuning" || (st.plan?.protocols || []).length < 2;
  $("#wbNext").disabled = $("#wbNextProto").disabled = !!st.skip;
  wbRenderProposal(st);
  $("#wbStop").hidden = !wbActive() || ph === "restoring";
  $("#wbReport").hidden = wbActive() || !wbRoundRuns(st).length;
  // countdown
  const cd = $("#wbCountdown");
  const ends = st.stage?.ends_at;
  cd.hidden = !(ph === "tuning" && ends);
  if (!cd.hidden) {
    const left = Math.max(0, Math.round(ends - Date.now() / 1000));
    const cool = st.stage.cool_until ? Math.max(0, Math.round(st.stage.cool_until - Date.now() / 1000)) : 0;
    cd.textContent = `${WB_PROTOS[st.stage.proto]} · ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")} left${cool ? ` · cooling down ${cool} s` : ""}`;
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
  const rows = st.checks, ph = st.phase;
  const fails = rows.filter((r) => r.status === "fail");
  const warns = rows.filter((r) => r.status === "warn" && !/ target$/.test(r.item));
  const open = box.querySelector("details")?.open ?? true;
  const icon = (s) => `<span class="wb-si ${s}" aria-label="${s}">${{ ok: "✓", warn: "!", fail: "✕" }[s] || "·"}</span>`;
  const clients = [...new Set([...(st.plan?.clients || st.settings.clients || []), ...Object.keys(st.facts || {})])]
    .filter((n) => rows.some((r) => r.group === n));
  const known = new Set([...clients, "VMS", "Estimate"]);
  const others = rows.filter((r) => !known.has(r.group));
  const checking = ph === "checking";
  // status banner + actions
  const state = checking ? ["run", "Checking the clients, the network and the VMS…"]
    : fails.length ? ["fail", `${fails.length} problem${fails.length === 1 ? "" : "s"} to fix before the test can start`]
    : warns.length ? ["warn", `Passed with ${warns.length} warning${warns.length === 1 ? "" : "s"} - ready to start`]
    : ["ok", "All checks passed - ready to start"];
  const head = `<div class="wb-env-head ${state[0]}"><div class="wb-env-state">${checking ? `<span class="ds-spin sm"></span>` : icon(state[0] === "run" ? "ok" : state[0])}<b>${esc(state[1])}</b></div>${wbCheckBar(st)}</div>`;
  const issue = (r) => `<li>${icon(r.status)}<span><b>${esc(r.group === "Estimate" ? r.item : `${r.group} · ${r.item}`)}</b> <span class="muted">${esc(r.detail)}</span></span></li>`;
  const issues = fails.length || warns.length ? `<ul class="wb-issues">${[...fails, ...warns].map(issue).join("")}</ul>` : "";
  // clients: one row per check, one column per client
  const lists = clients.map((c) => rows.filter((r) => r.group === c).map((r) => r.item));
  const pos = (it) => Math.min(...lists.map((l) => (l.includes(it) ? l.indexOf(it) / l.length : 9)));
  const items = [...new Set(lists.flat())].sort((a, b) => pos(a) - pos(b));     // the order the check ran them in
  const cell = (c, it) => {
    const r = rows.find((x) => x.group === c && x.item === it);
    if (r) return `<td class="${r.status}">${icon(r.status)}<span>${esc(r.detail)}</span></td>`;
    return `<td class="muted small">${it === "sudo" ? "not needed (root)" : "-"}</td>`;
  };
  const cl = clients.length ? `<section class="wb-panel"><h4>Clients</h4><div class="table-wrap"><table class="wb-table wb-mx"><thead><tr><th></th>${clients.map((c) => `<th>${esc(c)}${c === clients[0] ? ` <span class="wb-tag">coordinator</span>` : ""}</th>`).join("")}</tr></thead>
    <tbody>${items.map((it) => `<tr><th scope="row">${esc(it)}</th>${clients.map((c) => cell(c, it)).join("")}</tr>`).join("")}</tbody></table></div></section>` : "";
  const vmsRows = rows.filter((r) => r.group === "VMS");
  const vms = vmsRows.length ? `<section class="wb-panel"><h4>VMS</h4><dl class="wb-kv">${vmsRows.map((r) => `<dt>${icon(r.status)}${esc(r.item)}</dt><dd class="${r.status}">${esc(r.detail)}</dd>`).join("")}</dl>
    ${others.length ? `<h4>Other</h4><dl class="wb-kv">${others.map((r) => `<dt>${icon(r.status)}${esc(r.group)} · ${esc(r.item)}</dt><dd class="${r.status}">${esc(r.detail)}</dd>`).join("")}</dl>` : ""}</section>` : "";
  box.innerHTML = `<details class="wb-details wb-env" ${open || fails.length ? "open" : ""}><summary><b>Environment check</b> <span class="small ${fails.length ? "err" : warns.length ? "wb-warn" : "okmsg"}">· ${checking ? "checking…" : fails.length ? `${fails.length} to fix` : "passed"}${warns.length ? ` · ${warns.length} warning(s)` : ""}</span></summary>
    ${head}${issues}<div class="wb-env-grid">${cl}${vms}</div>${wbSuggestPanel(st)}${wbTargetsPanel(st)}</details>`;
}

/* targets against what the hardware allows: one card per target, a bar per ceiling, the target as a dashed line */
function wbTargetsPanel(st) {
  const est = st.cluster?.estimate || {}, rows = st.checks || [];
  const ds = rows.find((r) => r.group === "Estimate" && r.item === "Read dataset");
  const gb = (v, d = 1) => (v == null ? "–" : `${Number(v).toLocaleString(undefined, { maximumFractionDigits: d })} GB/s`);
  const tiles = [
    est.client_gbs ? [`Clients' network`, gb(est.client_gbs), `${est.nics} data NIC${est.nics === 1 ? "" : "s"}, line rate`] : null,
    est.fe_gbs ? [`Cluster front-end network`, gb(est.fe_gbs, 0), `${est.fe_text}; an upper bound`] : null,
    st.cluster?.dataset_bytes ? [`Read dataset`, wbBytes(st.cluster.dataset_bytes), `per protocol${ds?.status === "warn" ? " - more than the quota allows" : ""}`, ds?.status] : null,
  ].filter(Boolean);
  const on = Object.entries(st.settings.targets || {}).filter(([, t]) => t.on);
  const cards = on.map(([a, t]) => {
    const r = st.realistic?.[a], target = Number(t.value), label = WB_AREAS[a][0];
    if (!r) {
      const row = rows.find((x) => x.group === "Estimate" && x.item === `${label} target`);
      return `<div class="wb-tcard"><div class="wb-tc-h"><b>${esc(label)}</b><span class="wb-tag">target ${esc(wbFmt(target, WB_UNIT[a]))}</span></div>
        <div class="small muted">${esc(row?.detail || (a.endsWith("iops") ? "No ceiling estimate for IOPS - the rounds will show what the cluster does." : "No network speeds to compare with."))}</div></div>`;
    }
    const above = target > r.value;
    const max = Math.max(target, ...r.caps.map((c) => c.gbs)) * 1.08;
    const low = Math.min(...r.caps.map((c) => c.gbs));
    const pct = (v) => `${Math.min(100, (v / max) * 100).toFixed(1)}%`;
    return `<div class="wb-tcard ${above ? "warn" : "ok"}">
      <div class="wb-tc-h"><b>${esc(label)}</b><span class="wb-badge ${above ? "warn" : "ok"}">${above ? "above what's realistic" : "realistic"}</span></div>
      <div class="wb-tc-nums"><div><span class="muted small">Your target</span><b>${esc(gb(target))}</b></div><div><span class="muted small">Realistic</span><b>${esc(gb(r.value))}</b></div></div>
      <div class="small muted">Limited by the ${esc(r.limit)}.</div>
      <div class="wb-bars" style="--tgtf:${Math.min(1, target / max).toFixed(4)}">${r.caps.map((c) => `<div class="wb-bar-row ${c.gbs === low ? "lim" : ""}"><span class="wb-bar-l">${esc(c.name)}</span>
        <span class="wb-bar"><i style="width:${pct(c.gbs)}"></i></span><span class="wb-bar-v">${esc(gb(c.gbs))}</span></div>`).join("")}
        <span class="wb-tgt" title="Your target"><em>target</em></span></div></div>`;
  });
  if (!tiles.length && !cards.length) return "";
  return `<section class="wb-panel wb-tpanel"><h4>Targets against what the hardware allows</h4>
    ${tiles.length ? `<div class="wb-tiles3">${tiles.map(([k, v, s, stt]) => `<div class="wb-stat ${stt || ""}"><span class="muted small">${esc(k)}</span><b>${esc(v)}</b><span class="muted small">${esc(s)}</span></div>`).join("")}</div>` : ""}
    <div class="wb-tcards">${cards.join("")}</div>
    <div class="small muted wb-realnote">Realistic = the lowest ceiling: the clients' NICs × 88 % (read) / 75 % (write), the cluster's front-end network × the same share, the cluster's expected performance (Performance report settings) and the QoS limit. A mount without nconnect or VAST multipath stops at about 2.5 GB/s per client.</div></section>`;
}
/* nconnect, VAST multipath and read-ahead the check suggests for this environment, per NFS protocol */
function wbSuggestDiff(st) {
  return Object.entries(st.suggest || {}).filter(([p, g]) => st.settings.protocols?.[p]?.enabled
    && (g.nconnect.value !== g.nconnect.cur || (g.spread.value && !g.spread.cur) || g.read_ahead.value !== g.read_ahead.cur));
}
function wbSuggestPanel(st) {
  const sg = Object.entries(st.suggest || {}).filter(([p]) => st.settings.protocols?.[p]?.enabled);
  if (!sg.length) return "";
  const row = (label, now, sug, why, changed) => `<tr class="${changed ? "chg" : ""}"><th scope="row">${esc(label)}</th><td class="mono">${esc(now)}</td>
    <td class="mono"><b>${esc(sug)}</b>${changed ? ` <span class="wb-badge warn">change</span>` : ` <span class="wb-badge ok">fits</span>`}</td><td class="small muted">${esc(why)}</td></tr>`;
  const cards = sg.map(([p, g]) => {
    const yes = (v) => (v ? "yes" : "no");
    return `<div class="wb-sgcard"><div class="wb-tc-h"><b translate="no">${esc(WB_PROTOS[p])}</b><span class="muted small">${g.vastnfs ? "VAST NFS client on every client" : "Linux NFS client"}</span></div>
      <table class="wb-table wb-sgt"><thead><tr><th></th><th>Now</th><th>Suggested</th><th>Why</th></tr></thead><tbody>
      ${row("nconnect", g.nconnect.cur, g.nconnect.value, g.nconnect.why, g.nconnect.value !== g.nconnect.cur)}
      ${row("Spread over all VIPs", yes(g.spread.cur), g.spread.value ? `yes (${g.spread.option})` : "no", g.spread.why, g.spread.value && !g.spread.cur)}
      ${row("Read-ahead", `${g.read_ahead.cur} KB`, `${g.read_ahead.value} KB`, g.read_ahead.why, g.read_ahead.value !== g.read_ahead.cur)}
      </tbody></table></div>`;
  }).join("");
  const diff = wbSuggestDiff(st);
  return `<section class="wb-panel wb-sgpanel"><div class="wb-sg-h"><h4>Mount settings for this environment</h4>${diff.length && !wbActive() ? `<button class="btn sm" data-wb="suggest" title="Put these values in the Protocols settings and check again">⚙ Use suggested mount settings</button>` : ""}</div>
    ${cards}<div class="small muted wb-realnote">nconnect: one TCP connection carries about 2.5 GB/s, and a client gets about 88 % of its NIC; 16 is the Linux NFS client's maximum. A mount talks to one VIP (one CNode) unless the VAST NFS client spreads it with remoteports. Read-ahead only matters for buffered reads (the read-throughput round's "buffered" step); the other rounds use direct I/O.</div></section>`;
}
const wbBytes = (n) => (n >= 1e12 ? `${(n / 1e12).toFixed(1)} TB` : `${Math.round(n / 1e9)} GB`);

/* Start / Stop / Check again, and the realistic targets, under the Environment check */
function wbCheckBar(st) {
  const ph = st.phase, b = [];
  const real = Object.entries(st.realistic || {}).filter(([a, r]) => st.settings.targets?.[a]?.on && Number(st.settings.targets[a].value) > r.value);
  if (ph === "checked" && !st.leftover) b.push(`<button class="btn primary" data-wb="start" title="Prepare the clients (services, mounts, read-ahead) and run the test">▶ Start automatic testing</button>`);
  if (["checked", "check_failed", "done", "stopped", "failed"].includes(ph)) b.push(`<button class="btn" data-wb="recheck">↻ Check again</button>`);
  if (real.length && !wbActive()) b.push(`<button class="btn" data-wb="realistic" title="Put these values in the targets and check again">🎯 Use realistic targets: ${real.map(([a, r]) => `${esc(WB_AREAS[a][0].toLowerCase())} ${r.value} GB/s`).join(", ")}</button>`);
  const sd = wbSuggestDiff(st);
  if (sd.length && !wbActive()) b.push(`<button class="btn" data-wb="suggest" title="Put the suggested nconnect, VIP spreading and read-ahead in the Protocols settings and check again">⚙ Use suggested mount settings</button>`);
  if (wbActive() && ph !== "restoring") b.push(`<button class="btn danger" data-wb="stop">■ Stop${ph === "checking" ? "" : " &amp; restore"}</button>`);
  return b.length ? `<div class="btn-row wb-checkbar">${b.join("")}</div>` : "";
}

$("#wbChecks").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-wb]");
  if (!btn) return;
  e.preventDefault();
  const act = btn.dataset.wb;
  if (act === "start") return $("#wbStart").click();
  if (act === "stop") return $("#wbStop").click();
  if (act === "recheck") return busy(btn, () => wbCheckEnv(false));
  if (act === "suggest") {
    Object.entries(WB.st.suggest || {}).forEach(([p, g]) => {
      const row = $(`#wbProtos tr[data-p="${p}"]`);
      if (!row) return;
      if (g.nconnect.value !== g.nconnect.cur) $(".wb-nc", row).value = g.nconnect.value;
      if (g.spread.value && !g.spread.cur) $(".wb-spread", row).checked = true;
      $(".wb-ra", row).value = g.read_ahead.value;
    });
    return busy(btn, () => wbCheckEnv(false));
  }
  if (act === "realistic") {
    Object.entries(WB.st.realistic || {}).forEach(([a, r]) => {
      const row = $(`#wbTargets [data-a="${a}"]`);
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
/* the rounds this test saved as performance runs (the dataset round too: it is a write measurement) */
const wbRoundRuns = (st) => (st?.rounds || []).filter((r) => r.status === "done" && r.run_id).map((r) => r.run_id);
$("#wbReport").onclick = () => {
  const ids = wbRoundRuns(WB.st);
  perfReportModal({ runs: ids, note: `Ticked: the ${ids.length} round(s) of this workbench test.` });
};

$("#wbNext").onclick = (e) => busy(e.target, async () => { await api("POST", "/api/workbench/next", { what: "area" }); await wbRefresh(); });
$("#wbNextProto").onclick = (e) => busy(e.target, async () => { await api("POST", "/api/workbench/next", { what: "protocol" }); await wbRefresh(); });

/* remount proposal: the user approves it, the workbench remounts */
function wbRenderProposal(st) {
  const box = $("#wbProposal"), pr = st.proposal;
  box.hidden = !pr || !!pr.decision;
  if (box.hidden) { box.innerHTML = ""; delete box.dataset.id; return; }
  const left = Math.max(0, Math.round(pr.expires_at - Date.now() / 1000));
  if (box.dataset.id === pr.id) { $(".wb-prop-left", box).textContent = `${left} s left`; return; }
  box.dataset.id = pr.id;
  box.innerHTML = `<div><b>⚠ ${esc(pr.title)}</b> <span class="muted small wb-prop-left">${left} s left</span></div>
    <div class="small">${esc(pr.detail)}</div>
    <div class="mono small">options: ${esc(pr.from)}<br>→ ${esc(pr.to)}</div>
    <div class="btn-row"><button class="btn primary" data-dec="1">Approve and remount</button><button class="btn" data-dec="0">Skip</button></div>`;
  box.querySelectorAll("button[data-dec]").forEach((b) => { b.onclick = () => busy(b, async () => {
    await api("POST", "/api/workbench/proposal", { id: pr.id, approve: b.dataset.dec === "1" });
    await wbRefresh();
  }); });
}

/* ---------------- live chart: clients (elbencho --livecsv) and cluster (VMS), round markers, target ---------------- */

const WB_UNIT = { read_tp: "bw", write_tp: "bw", dataset: "bw", read_iops: "iops", write_iops: "iops" };
const wbFmt = (v, m = WB.metric) => (v == null ? "–" : m === "bw" ? `${v.toLocaleString(undefined, { maximumFractionDigits: v < 10 ? 2 : 1 })} GB/s` : `${Math.round(v).toLocaleString()} IOPS`);
const wbAreaName = (a) => (a === "dataset" ? "dataset (write)" : (WB_AREAS[a]?.[0] || a).toLowerCase());

$$("#wbLiveCard [data-wbm]").forEach((b) => { b.onclick = () => { WB.metric = b.dataset.wbm; WB.metricManual = true; wbRenderLive(); }; });
window.addEventListener("resize", () => { if ($("#t7")?.classList.contains("active")) wbRenderLive(); });

function wbRenderLive() {
  const st = WB.st;
  if (!st) return;
  const area = st.stage?.area || "";
  if (area && area !== WB.area) { WB.area = area; if (!WB.metricManual) WB.metric = WB_UNIT[area] || "bw"; }
  $$("#wbLiveCard [data-wbm]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.wbm === WB.metric)));
  wbDrawChart();
  wbRenderRounds(st);
}

function wbDrawChart() {
  const svg = $("#wbChart"), wrap = $("#wbChartWrap"), tip = $("#wbTip");
  const rounds = (WB.st?.rounds || []).filter((r) => (WB_UNIT[r.area] || "bw") === WB.metric || r.status === "running");
  const pts = WB.points.filter((p) => (WB.metric === "bw" ? p.bw : p.iops) != null);
  svg.innerHTML = ""; tip.hidden = true;
  const W = Math.max(320, wrap.clientWidth || 800), H = 260, m = { l: 58, r: 16, t: 22, b: 26 };
  svg.setAttribute("width", W); svg.setAttribute("height", H); svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  $("#wbChartNote").hidden = !!(pts.length || rounds.length);
  if (!pts.length && !rounds.length) { svg.setAttribute("height", 0); return; }
  const val = (p) => (WB.metric === "bw" ? p.bw : p.iops);
  const allT = [...pts.map((p) => p.t), ...(WB.st.rounds || []).flatMap((r) => [r.start, r.end || Date.now() / 1000])];
  const t0 = Math.min(...allT), t1 = Math.max(...allT, Date.now() / 1000 < t0 + 30 ? t0 + 30 : t0 + 1);
  const targets = rounds.map((r) => r.target).filter((v) => v);
  const ymax = Math.max(1e-9, ...pts.map(val), ...rounds.map((r) => r.value || 0), ...targets) * 1.12;
  const ticks = niceTicks(ymax, 4), top = ticks[ticks.length - 1];
  const x = (t) => m.l + ((t - t0) / Math.max(1, t1 - t0)) * (W - m.l - m.r);
  const y = (v) => H - m.b - (v / top) * (H - m.t - m.b);
  // grid + axes
  ticks.forEach((v) => {
    el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), class: v === 0 ? "base" : "grid" }, svg);
    el("text", { x: m.l - 6, y: y(v) + 4, "text-anchor": "end", class: "tick" }, svg).textContent = WB.metric === "bw" ? fmtAxis(v) : fmtAxis(v);
  });
  el("text", { x: 4, y: 12, class: "axlab" }, svg).textContent = WB.metric === "bw" ? "GB/s" : "IOPS";
  const tt = timeTicks(t0 * 1000, t1 * 1000, W - m.l - m.r);
  (tt.length ? tt : [t0 * 1000]).forEach((ms) => {
    el("text", { x: x(ms / 1000), y: H - 8, "text-anchor": "middle", class: "tick" }, svg).textContent =
      new Date(ms).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", ...(t1 - t0 < 600 ? { second: "2-digit" } : {}) });
  });
  // round markers (and the area name where an area starts)
  let lastKey = "";
  (WB.st.rounds || []).forEach((r) => {
    const key = `${r.proto}:${r.area}`;
    el("line", { x1: x(r.start), x2: x(r.start), y1: m.t, y2: H - m.b, class: key !== lastKey ? "wb-mk wb-mk-area" : "wb-mk" }, svg);
    if (key !== lastKey) el("text", { x: x(r.start) + 4, y: m.t - 8, class: "slabel" }, svg).textContent = `${WB_PROTOS[r.proto]} ${wbAreaName(r.area)}`;
    lastKey = key;
  });
  // target: one dashed segment per area span
  const spans = {};
  rounds.forEach((r) => { if (!r.target) return; const k = `${r.proto}:${r.area}`; const s = (spans[k] ||= { a: r.start, b: r.end || t1, v: r.target }); s.b = Math.max(s.b, r.end || t1); });
  Object.values(spans).forEach((s) => {
    el("line", { x1: x(s.a), x2: x(s.b), y1: y(s.v), y2: y(s.v), class: "wb-target" }, svg);
    el("text", { x: x(s.b) - 4, y: y(s.v) - 5, "text-anchor": "end", class: "tick strong" }, svg).textContent = `target ${wbFmt(s.v)}`;
  });
  // lines: break where the samples stop (between rounds)
  const line = (src, gap, cls) => {
    const ps = pts.filter((p) => p.src === src).sort((a, b) => a.t - b.t);
    let d = "", prev = null;
    ps.forEach((p) => { d += `${!prev || p.t - prev.t > gap ? "M" : "L"}${x(p.t).toFixed(1)},${y(val(p)).toFixed(1)}`; prev = p; });
    if (d) el("path", { d, class: `pline ${cls}` }, svg);
  };
  line("cluster", 35, "wb-cl");
  line("client", 6, "wb-cli");
  // round averages; the best of each area gets a label
  const best = {};
  rounds.forEach((r) => { if (r.value != null) { const k = `${r.proto}:${r.area}`; if (!best[k] || r.value > best[k].value) best[k] = r; } });
  rounds.forEach((r) => {
    if (r.value == null) return;
    el("circle", { cx: x((r.start + r.end) / 2), cy: y(r.value), r: 4.5, class: "wb-dot" }, svg);
  });
  Object.values(best).forEach((r) => {
    el("text", { x: x((r.start + r.end) / 2), y: y(r.value) - 9, "text-anchor": "middle", class: "tick strong" }, svg).textContent = `best ${wbFmt(r.value)}`;
  });
  // crosshair + tooltip
  const cross = el("line", { y1: m.t, y2: H - m.b, class: "cross", visibility: "hidden" }, svg);
  const hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" }, svg);
  const near = (src, t, within) => { let b = null; pts.forEach((p) => { if (p.src === src && Math.abs(p.t - t) <= within && (!b || Math.abs(p.t - t) < Math.abs(b.t - t))) b = p; }); return b; };
  hit.addEventListener("pointermove", (ev) => {
    const box = svg.getBoundingClientRect(), cx = ev.clientX - box.left;
    const t = t0 + ((cx - m.l) / (W - m.l - m.r)) * (t1 - t0);
    cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.setAttribute("visibility", "visible");
    const c = near("client", t, 3), k = near("cluster", t, 12);
    const r = (WB.st.rounds || []).find((q) => t >= q.start && t <= (q.end || t1));
    tip.innerHTML = `<div class="tip-h">${esc(new Date(t * 1000).toLocaleTimeString())}</div>
      <div class="tip-row"><i style="background:var(--series-1)"></i><b>${esc(c ? wbFmt(val(c)) : "–")}</b><span>clients</span></div>
      <div class="tip-row"><i style="background:var(--series-2)"></i><b>${esc(k ? wbFmt(val(k)) : "–")}</b><span>cluster</span></div>
      ${r ? `<div class="tip-h" style="margin-top:6px">Round ${r.n} · ${esc(WB_PROTOS[r.proto])} ${esc(wbAreaName(r.area))}</div>
      <div class="small">t=${r.cfg.threads} · qd=${r.cfg.iodepth} · b=${esc(r.cfg.block)}${r.cfg.direct === false ? " · buffered" : ""}</div>
      <div class="small">${r.value != null ? `average <b>${esc(wbFmt(r.value, WB_UNIT[r.area] || "bw"))}</b>` : esc(r.status)}</div>` : ""}`;
    tip.hidden = false;
    tip.style.left = `${Math.min(Math.max(8, cx + 12), wrap.clientWidth - tip.offsetWidth - 8)}px`;
    tip.style.top = `${m.t + 4}px`;
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); tip.hidden = true; });
}

$("#wbRounds").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-copy]");
  if (!b) return;
  const r = (WB.st?.rounds || []).find((x) => String(x.n) === b.dataset.copy);
  if (!r) return;
  try { await navigator.clipboard.writeText(r.command); toast("Command copied"); }
  catch { toast("Copy failed - select the command and copy it"); }
});

function wbRenderRounds(st) {
  const rs = st.rounds || [];
  const res = st.results || {};
  const sum = Object.entries(res).flatMap(([p, as]) => Object.entries(as).map(([a, r]) =>
    `${WB_PROTOS[p]} ${wbAreaName(a)}: best ${r.best ? wbFmt(r.best.value, WB_UNIT[a]) : "–"}${r.target ? ` / target ${wbFmt(r.target, WB_UNIT[a])} ${r.reached ? "✓" : "✗"}` : ""}`));
  $("#wbBest").textContent = sum.join(" · ");
  $("#wbRoundsSum").textContent = rs.length ? `· ${rs.length} round(s)` : "";
  const bestN = new Set(Object.values(res).flatMap((as) => Object.values(as).map((r) => r.best?.n)));
  const tb = $("#wbRounds");
  if (!rs.length) { tb.innerHTML = ""; return; }
  tb.innerHTML = `<thead><tr><th>#</th><th>Protocol</th><th>Area</th><th>Threads</th><th>QD</th><th>Block</th><th>I/O</th><th>Result</th><th>vs target</th><th>Client CPU</th><th>Limited by</th></tr></thead>${
    rs.map((r) => {
      const unit = WB_UNIT[r.area] || "bw", cpu = Object.values(r.cpu || {});
      const pct = r.value != null && r.target ? Math.round((r.value / r.target) * 100) : null;
      // two rows per round: the figures, then the full command under them (#, protocol and area span both)
      return `<tbody class="wb-round ${bestN.has(r.n) ? "wb-best" : ""}"><tr><td rowspan="2" class="muted">${r.n}${bestN.has(r.n) ? " ★" : ""}</td><td rowspan="2">${esc(WB_PROTOS[r.proto])}</td><td rowspan="2">${esc(wbAreaName(r.area))}</td>
        <td>${r.cfg.threads}</td><td>${r.cfg.iodepth}</td><td>${esc(r.cfg.block)}</td><td>${r.cfg.direct === false ? "buffered" : r.proto === "s3" ? "S3" : "direct"}${r.cfg.rand ? ", random" : ""}</td>
        <td><b>${r.status === "running" ? "running…" : r.value != null ? esc(wbFmt(r.value, unit)) : esc(r.status)}</b></td>
        <td>${pct != null ? `<span class="${pct >= 100 ? "okmsg" : "wb-warn"}">${pct} %</span>` : ""}</td>
        <td>${cpu.length ? `${Math.max(...cpu)} %` : ""}</td><td class="small">${esc(r.limit || "")}</td></tr>
        <tr class="wb-cmdrow"><td colspan="8" class="wb-cmd"><button class="btn sm" data-copy="${r.n}" title="Copy the command">📋</button><code class="mono small">${esc(r.command || "")}</code></td></tr></tbody>`;
    }).join("")}`;
  const w = tb.closest(".wb-rounds-wrap");
  if (w && rs[rs.length - 1].status === "running") w.scrollTop = w.scrollHeight;
}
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
