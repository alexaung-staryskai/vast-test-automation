/* VAST Test Bench v2: Results (4.1), Goal result (4.2), Reports (4.3) and the Presenter view (4.4).
   Routes: /site/results, /site/goal/:plan/:run/:goal, /site/report, /site/present.
   Data: plan runs from GET /api/v2/plans (each plan keeps its last 20 run records, see app/plans.py PlanRunner),
   tuning rounds and "Why" lines from GET /api/workbench, older single results from GET /api/logs (the results folder,
   grouped per run) and GET /api/runs (runs in progress), raw files from GET /api/results/<file>. */
(function () {
  'use strict';
  const t = V2.t, h = V2.html, esc = V2.esc;

  /* ---------- styles (scoped to this file's classes; the presenter's light theme is scoped to .vp-present) ---------- */
  function styles() {
    if (document.getElementById('v2-results-css')) return;
    const s = document.createElement('style');
    s.id = 'v2-results-css';
    s.textContent = `
.rs-tiles{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}
.rs-tiles .tile b{display:block;font-size:26px;font-weight:600;margin:2px 0}
.rs-filters{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end}
.rs-filters .fld{min-width:150px}
.rs-run{display:flex;flex-direction:column;gap:10px}
.rs-run .top{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.rs-run .top h2{font-size:16px}
.rs-num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.rs-chart{overflow-x:auto}
.rs-chart svg{display:block;width:100%;height:auto;max-height:300px}
.rs-chart text{fill:var(--muted);font-size:11px;font-family:var(--sans)}
.rs-chart .lbl{fill:var(--text2);font-size:12px}
.rs-legend{display:flex;flex-wrap:wrap;gap:12px;font-size:13px;color:var(--muted)}
.rs-legend label{display:inline-flex;gap:6px;align-items:center}
.rs-sw{display:inline-block;width:12px;height:12px;border-radius:3px}
.rs-cols{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(320px,1fr))}
.rs-why{display:flex;flex-direction:column;gap:6px;max-height:360px;overflow:auto}
.rs-kv{display:grid;grid-template-columns:max-content 1fr;gap:6px 16px;font-size:14px}
.rs-kv dt{color:var(--muted)}.rs-kv dd{margin:0}
.rs-out{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.rs-pick{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-top:1px solid var(--line2)}
.rs-pick:first-child{border-top:0}
.rs-pick input{margin-top:3px}
tr.rs-steady td:first-child{box-shadow:inset 3px 0 0 var(--cyan)}
.vp-present{position:fixed;inset:0;z-index:40;overflow:auto;background:#F7F5F1;color:#1A1D29;font-family:var(--sans);font-size:16px;line-height:1.5}
.vp-present a{color:#1D4ED8}
.vp-present .vp-bar{display:flex;flex-wrap:wrap;align-items:center;gap:12px;padding:16px 40px;border-bottom:1px solid #E7E3DC;background:#FBFAF7;position:sticky;top:0}
.vp-present .vp-bar .sp{margin-left:auto;display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.vp-present .vp-btn{font:inherit;font-size:14px;padding:9px 14px;border-radius:8px;border:1px solid #D9D3C9;background:#fff;color:#1A1D29;cursor:pointer;text-decoration:none}
.vp-present .vp-btn[disabled]{opacity:.45;cursor:not-allowed}
.vp-present .vp-dark{font-weight:600;border:0;background:#1A1D29;color:#fff}
.vp-present select.vp-btn{padding:8px 10px}
.vp-present :focus-visible{outline:2px solid #1D4ED8;outline-offset:2px}
.vp-present .vp-slide{max-width:1040px;margin:0 auto;padding:36px 40px 60px;min-height:70vh}
.vp-present .vp-kick{font-size:14px;color:#C2410C;font-weight:600;letter-spacing:.04em;text-transform:uppercase}
.vp-present h1{font-size:40px;line-height:1.15;margin:8px 0 12px;font-weight:700;color:#1A1D29}
.vp-present h2{font-size:26px;margin:0 0 12px;color:#1A1D29}
.vp-present .vp-lead{font-size:19px;color:#4A4F5C;margin:0 0 28px;max-width:860px}
.vp-present .vp-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px;margin-bottom:28px}
.vp-present .vp-card{background:#fff;border:1px solid #E7E3DC;border-radius:12px;padding:18px}
.vp-present .vp-card b{display:block;font-size:36px;font-weight:700;line-height:1.1}
.vp-present .vp-card span{font-size:15px;color:#4A4F5C}
.vp-present .vp-ok{color:#1E7A52}.vp-present .vp-miss{color:#9A3412}
.vp-present .vp-g{display:flex;flex-wrap:wrap;align-items:center;gap:14px;padding:14px 0;border-top:1px solid #E7E3DC}
.vp-present .vp-lbl{flex:1 1 220px;font-size:17px;font-weight:600}
.vp-present .vp-t{flex:1 1 260px;height:16px;border-radius:8px;background:#EEEBE5;position:relative}
.vp-present .vp-t>i{display:block;height:100%;border-radius:8px;background:#1E7A52}
.vp-present .vp-t>i.miss{background:#D97706}
.vp-present .vp-m{position:absolute;top:-7px;width:3px;height:30px;background:#1A1D29}
.vp-present .vp-v{width:200px;font-size:16px}
.vp-present .vp-axis{border-top:0;padding:0 0 10px}
.vp-present .vp-x{flex:1 1 260px;position:relative;height:16px;font-size:12px;color:#8A8E99;border-top:1px solid #D8D4CC}
.vp-present .vp-x>span{position:absolute;top:2px;transform:translateX(-50%);white-space:nowrap}
.vp-present .vp-x>span:first-child{transform:none}.vp-present .vp-x>span:last-child{transform:translateX(-100%)}
.vp-present .vp-huge{font-size:72px;font-weight:700;line-height:1;margin:10px 0}
.vp-present .vp-note{font-size:14px;color:#6B6F7B}
.vp-present .vp-list{font-size:18px;color:#2E3240;padding-left:22px}
.vp-present .vp-list li{margin:6px 0}
.vp-present .vp-empty{padding:40px;text-align:center;color:#4A4F5C;border:1px dashed #D9D3C9;border-radius:12px;background:#fff}
@media print{.vp-present{position:static}.vp-present .vp-bar{display:none}}`;
    document.head.appendChild(s);
  }

  /* ---------- small helpers ---------- */
  const UNITS = { MB: 1000, GB: 1, TB: 0.001 };
  const unitNow = () => { const u = localStorage.getItem('vtb.tpunit'); return UNITS[u] ? u : 'GB'; };
  /* a goal value: GB/s converted to the picked unit, or IOPS */
  function fmtV(area, v, u) {
    if (v == null || v === '') return '–';
    if (/iops/.test(area)) return V2.fmt.iops(v);
    u = u || 'GB';
    const x = +v * UNITS[u];
    return V2.fmt.num(x, x >= 100 ? 0 : x >= 10 ? 1 : u === 'TB' ? 3 : 2) + ' ' + u + '/s';
  }
  /* "2026-12-17T07:40:49+0000" -> ms (Safari needs the colon in the offset) */
  function ms(s) { if (!s) return null; if (typeof s === 'number') return s < 1e12 ? s * 1000 : s; const d = Date.parse(String(s).replace(/([+-]\d\d)(\d\d)$/, '$1:$2')); return isNaN(d) ? null : d; }
  const when = (s) => { const m = ms(s); return m ? new Date(m).toLocaleString(V2.locale()) : '–'; };
  const day = (s) => { const m = ms(s); return m ? new Date(m).toLocaleDateString(V2.locale(), { day: 'numeric', month: 'short' }) : '–'; };
  /* the server's wall-clock "YYYYMMDD-HHMMSS" of an ISO time it wrote (run ids use the same clock) */
  const stamp = (s) => { const m = String(s || '').match(/^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)/); return m ? `${m[1]}${m[2]}${m[3]}-${m[4]}${m[5]}${m[6]}` : ''; };
  const pct = (v, tg) => (v != null && tg) ? v / tg * 100 : null;
  const same = (a, b) => JSON.stringify(a || null) === JSON.stringify(b || null);
  const goalHref = (pid, rid, gid) => '#/site/goal/' + [pid, rid, gid].map(encodeURIComponent).join('/');
  const cfgText = (c) => !c ? '–' : [c.threads != null ? V2.plural(c.threads, '{0} thread', '{0} threads') : '', c.iodepth != null ? t('queue depth {0}', c.iodepth) : '',
    c.block ? t('block {0}', c.block) : '', c.rand === true ? t('random') : c.rand === false ? t('sequential') : '',
    c.direct === true ? t('direct I/O') : c.direct === false ? t('buffered') : ''].filter(Boolean).join(' · ');
  function download(name, text, type) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  /* 2.1.19: the runbook of a run (run_id) or of the best run of each goal (best=1), shown to read, copy or save */
  async function openRunbook(q) {
    let rb;
    try { rb = await V2.get('/api/v2/runbook?' + q); } catch (e) { return; }
    const d = V2.dialog(t('Runbook'), h`<p class="small muted" style="margin-top:0">${t('The mount commands, read-ahead and elbencho commands that gave the steady figure of each goal, step by step. Paste each box on the machine it names.')}</p>
      ${rb.older && rb.older.length ? h`<p class="small">${t('From the command log (the run is older than 2.1.19): {0}', rb.older.join(', '))}</p>` : ''}
      ${rb.not_recorded && rb.not_recorded.length ? h`<p class="small" style="color:var(--amber)">${t('Some steps are not recorded for: {0}. The runbook says which.', rb.not_recorded.join(', '))}</p>` : ''}
      <div style="display:flex;gap:8px;margin:8px 0"><button class="btn sm" id="rbCopy">${t('Copy')}</button><button class="pri sm" id="rbSave">${t('Save as .md')}</button><button class="btn sm" id="rbPdf">${t('Save as PDF')}</button>
        <span class="small muted" style="align-self:center">${rb.name}</span></div>
      <pre class="mono" id="rbText" style="max-height:60vh;overflow:auto;white-space:pre-wrap;font-size:12px;background:var(--bg2, rgba(127,127,127,.08));padding:10px;border-radius:8px">${rb.text}</pre>`, { wide: true });
    V2.$('#rbCopy', d).onclick = async () => {
      try { await navigator.clipboard.writeText(rb.text); V2.toast(t('Runbook copied.'), 'ok'); }
      catch (e) { V2.toast(t('Select the text and copy it.')); }
    };
    V2.$('#rbSave', d).onclick = () => { download(rb.name, rb.text, 'text/markdown'); V2.toast(t('Saved {0}.', rb.name), 'ok'); };
    /* 2.1.22: the same runbook as a PDF, made by the app (no internet needed) */
    V2.$('#rbPdf', d).onclick = async (e) => {
      const b = e.currentTarget, was = b.textContent;
      b.disabled = true; b.textContent = t('Making the PDF…');
      try {
        const res = await fetch('/api/v2/runbook?' + q + '&format=pdf');
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
        const name = rb.name.replace(/\.md$/, '.pdf');
        const a = document.createElement('a');
        a.href = URL.createObjectURL(await res.blob()); a.download = name;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        V2.toast(t('Saved {0}.', name), 'ok');
      } catch (err) { V2.toast(t('Could not make the PDF: {0}', err.message)); }
      finally { b.disabled = false; b.textContent = was; }
    };
  }
  const csvCell = (v) => { const s = String(v == null ? '' : v); return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
  const csv = (rows) => rows.map((r) => r.map(csvCell).join(',')).join('\r\n') + '\r\n';

  const gname = (r) => V2.goalName(r);
  /* A steady figure is confirmed when the kept settings ran at least 3 times ("repeat"); older records have no
     repeat flag and count 2 rounds as steady. fio runs each goal 3 times (older fio records: steady_rounds 1 or null). */
  const confirmed = (r) => (r.repeat === undefined ? (r.steady_rounds || 0) >= 2 : !!r.repeat);
  const isFio = (r) => r.steady_rounds == null || (r.steady_rounds === 1 && r.spread_pct == null && r.best == null);
  const spreadText = (r) => (r.status !== 'done' || isFio(r) ? '–' : !confirmed(r) || r.spread_pct == null ? t('not confirmed yet') : V2.fmt.num(r.spread_pct, 1) + '%');
  const notConfirmedPill = (r) => (r.status === 'done' && !isFio(r) && !confirmed(r) ? h` <span class="pill warn">${t('not confirmed')}</span>` : '');
  /* the buffered read round, shown apart from the goal figure (direct I/O) when the backend reports it */
  const bufferedValue = (r) => (r.buffered == null ? null : typeof r.buffered === 'number' ? r.buffered : r.buffered.value != null ? r.buffered.value : null);

  /* goal state: met, below, skipped, failed, running, pending */
  function goalState(r) {
    if (r.status === 'done') return r.reached ? 'met' : 'below';
    if (r.status === 'running' || r.status === 'pending') return r.status;
    return r.status === 'failed' ? 'failed' : 'skipped';
  }
  const STATE = {
    met: ['ok', 'Met'], below: ['warn', 'Below goal'], skipped: ['', 'Not measured'], failed: ['bad', 'Failed'],
    running: ['run', 'Running'], pending: ['', 'Waiting'],
  };
  const statePill = (r) => { const [c, l] = STATE[goalState(r)]; return h`<span class="pill ${c}">${t(l)}</span>`; };
  const RUNSTATE = { done: ['ok', 'Finished'], running: ['run', 'Running'], failed: ['bad', 'Failed'], stopped: ['warn', 'Stopped'] };
  const runPill = (s) => { const [c, l] = RUNSTATE[s] || ['', s || '?']; return h`<span class="pill ${c}">${t(l)}</span>`; };
  /* "met the target by 12%" / "reached 82% of the target" */
  function verdict(r) {
    const p = pct(r.value, r.target);
    if (r.status !== 'done' || p == null) {
      if (r.status === 'failed') return t('This goal could not be measured.') + (r.error ? ' ' + (V2.adv ? r.error : V2.plainError(r.error)) : '');
      if (r.status === 'running' || r.status === 'pending') return t('This goal is still being measured.');
      return t('This goal was not measured in this run (the run stopped or failed before it).');
    }
    if (p >= 100) return p - 100 < 0.5 ? t('Met the target exactly.') : t('Met the target by {0}%.', V2.fmt.num(p - 100, 0));
    return t('Reached {0}% of the target ({1}% short).', V2.fmt.num(p, 0), V2.fmt.num(100 - p, 0));
  }
  function steadyText(r) {
    if (r.status !== 'done') return '';
    if (isFio(r)) return t('fio measured this goal once, for the full time of the goal; the figure is the sum over the machines.');
    if (!confirmed(r)) {
      return V2.plural(r.steady_rounds || 0, 'The figure is not confirmed yet: the best settings ran only {0} time, and a steady figure needs at least 3 runs of them. Give the goal more minutes, or run it again, before you report it.',
        'The figure is not confirmed yet: the best settings ran only {0} times, and a steady figure needs at least 3 runs of them. Give the goal more minutes, or run it again, before you report it.');
    }
    const s = r.spread_pct || 0;
    const base = V2.plural(r.steady_rounds, 'The figure is the middle (median) of the {0} round that used the best settings.', 'The figure is the middle (median) of the {0} rounds that used the best settings.') + ' ';
    if (s <= 5) return base + t('Those rounds varied by {0}%, so the figure is repeatable.', V2.fmt.num(s, 1));
    if (s <= 10) return base + t('Those rounds varied by {0}%: fairly steady. Run the goal again to confirm before you report it.', V2.fmt.num(s, 1));
    return base + t('Those rounds varied by {0}%, which is a lot: something else may have used the cluster or the network. Run the goal again before you report it.', V2.fmt.num(s, 1));
  }
  /* What held the best round back (the workbench's "limit"), in plain words */
  function limitText(l) {
    if (!l) return '';
    if (/^QoS/i.test(l)) return t("The test area's QoS policy capped the speed. The cluster may be faster than this: raise or remove the QoS limit of the test area to measure the cluster itself.");
    if (/client CPU/i.test(l)) return t('The test machines ran out of CPU ({0}) before the cluster was busy. Add machines to measure more.', l.replace(/^client CPU\s*/i, '').replace(/[()]/g, ''));
    if (/network/i.test(l)) return t("The test machines' network links were full ({0}). Add machines or use faster links to measure more.", l.replace(/^[^(]*\(/, '').replace(/\)$/, ''));
    if (/^cluster/i.test(l)) return t('The cluster itself was the limit: it reached about its expected figure ({0}).', l.replace(/^cluster\s*/i, '').replace(/[()]/g, ''));
    if (/nothing saturated/i.test(l)) return t('Nothing was full yet (machine CPU, network, QoS, cluster). More threads or more machines may give a higher figure.');
    /* 2.1.17: a data port measured at its line speed, and the cluster estimate */
    if (/data port .*measured/.test(l)) return t('A data port ran at its line speed, measured on the machine: {0}.', V2.tmsg(l))
      + (/carried almost nothing/.test(l) ? ' ' + t('The machine used one port only: on Network and mounts › Data ports, press Apply local ports and Set ARP on all, then run again.') : '');
    if (/^probably the cluster/i.test(l)) return t('Probably the cluster: the result is about its expected figure ({0}). This is an estimate from the Performance report settings, not a measurement.', (/at (\d+) %/.exec(l) || [])[1] ? (/at (\d+) %/.exec(l)[1] + ' %') : '–');
    return V2.tmsg(l);
  }

  /* All plan runs, newest first: [{plan:{id,name,tool,settings,goals}|null, run}]. The runner's last run is added
     when it is not saved in a plan (yet), so a run in progress or of a deleted plan still shows. */
  async function loadRuns() {
    const d = await V2.get('/api/v2/plans');
    const out = [];
    for (const p of d.plans || []) for (const r of p.runs || []) out.push({ plan: p, run: r });
    for (const p of d.deleted_plans || []) for (const r of p.runs || []) {
      out.push({ plan: null, deleted: true, run: Object.assign({ plan_id: p.id, tool: p.tool }, r, { plan_name: r.plan_name || p.name }) });
    }
    const live = d.running;
    if (live && live.run_id && !out.some((x) => x.run.run_id === live.run_id)) {
      out.push({ plan: (d.plans || []).find((p) => p.id === live.plan_id) || null, run: live });
    }
    out.sort((a, b) => (ms(b.run.started) || 0) - (ms(a.run.started) || 0));
    return { all: out, plans: d.plans || [], areas: d.areas || {}, protocols: d.protocols || {}, expected: d.expected || {} };
  }
  const planName = (x) => (x.plan && x.plan.name) || (x.run.plan_name ? (x.deleted ? t('{0} (deleted plan)', x.run.plan_name) : x.run.plan_name) : t('Deleted plan'));
  /* the newest run of each plan that measured something */
  function latestPerPlan(all) {
    const seen = new Set(), out = [];
    for (const x of all) {
      const k = x.run.plan_id;
      if (seen.has(k) || !(x.run.results || []).some((r) => r.status === 'done')) continue;
      seen.add(k); out.push(x);
    }
    return out;
  }

  /* ---------- simple SVG bar chart ---------- */
  /* 2.1.14: room for labels. textW guesses a label's width in the chart's 12 px font; fit cuts a label to a width
     with "…" (the bar's tooltip keeps the full text) */
  const textW = (s) => String(s || '').length * 6.6;
  const fit = (s, w) => { s = String(s || ''); const n = Math.max(3, Math.floor(w / 6.6)); return s.length <= n ? s : s.slice(0, n - 1) + '…'; };
  /* bars: [{label, sub, value, cls: 'ok'|'warn'|'run'|'muted', title}], target: line, fmt: value -> text */
  function barChart(bars, target, fmt, opts) {
    opts = opts || {};
    const W = Math.max(360, bars.length * 64 + 70), H = 236, top = 30, bottom = 44, left = 56;
    const max = Math.max(target || 0, ...bars.map((b) => +b.value || 0)) * 1.12 || 1;
    const y = (v) => top + (H - top - bottom) * (1 - v / max);
    const bw = Math.min(46, (W - left - 10) / Math.max(1, bars.length) - 14);
    const col = { ok: 'var(--green)', warn: 'var(--amber)', run: 'var(--cyan)', muted: '#3B4A62', bad: 'var(--red)' };
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opts.label || t('Bar chart'))}">`;
    for (let i = 0; i <= 4; i++) {
      const v = max / 1.12 * i / 4, yy = y(v);
      s += `<line x1="${left}" x2="${W - 6}" y1="${yy}" y2="${yy}" stroke="#222B39"/><text x="${left - 6}" y="${yy + 4}" text-anchor="end">${esc(fmt(v, true))}</text>`;
    }
    bars.forEach((b, i) => {
      const x = left + 10 + i * ((W - left - 10) / bars.length), v = +b.value || 0, yy = y(v);
      s += `<g><title>${esc(b.title || (b.label + ': ' + fmt(b.value)))}</title>
        <rect x="${x}" y="${yy}" width="${bw}" height="${Math.max(0, H - bottom - yy)}" rx="3" fill="${col[b.cls] || col.run}"/>
        <text x="${x + bw / 2}" y="${yy - 5}" text-anchor="middle" class="lbl">${esc(b.value == null ? '–' : fmt(b.value, true))}</text>
        <text x="${x + bw / 2}" y="${H - bottom + 16}" text-anchor="middle">${esc(fit(b.label, (W - left - 10) / bars.length - 4))}</text>
        ${b.sub ? `<text x="${x + bw / 2}" y="${H - bottom + 31}" text-anchor="middle">${esc(fit(b.sub, (W - left - 10) / bars.length - 4))}</text>` : ''}</g>`;
    });
    if (target) {
      const yy = y(target);
      s += `<line class="rs-goal" x1="${left}" x2="${W - 6}" y1="${yy}" y2="${yy}" stroke="var(--pri)" stroke-width="2" stroke-dasharray="6 4"/>
        <g class="rs-glegend"><line x1="${W - 150}" x2="${W - 128}" y1="12" y2="12" stroke="var(--pri)" stroke-width="2" stroke-dasharray="6 4"/>
        <text x="${W - 122}" y="16" style="fill:var(--pri)">${esc(t('goal {0}', fmt(target, true)))}</text></g>`;
    }
    return V2.raw(s + '</svg>');
  }
  /* 2.1.10 "Show all goals": groups = [{ label, target, bars: [{ label, value, cls, title }] }], all on one scale
     (the caller passes goals of one unit only), each group with its own dashed goal line */
  function groupChart(groups, fmt, opts) {
    opts = opts || {};
    const gap = 30, bwMax = 40, left = 56, H = 270, top = 24, bottom = 70, slot = 50;
    const label = (g) => fit(g.label, 260);
    const goalText = (g) => (g.target ? t('goal {0}', fmt(g.target, true)) : '');
    const widths = groups.map((g) => Math.max(Math.max(1, g.bars.length) * slot, textW(label(g)) + 8, textW(goalText(g)) + 8));
    const W = Math.max(420, left + 10 + widths.reduce((a, w) => a + w, 0) + (groups.length - 1) * gap + 10);
    const raw = Math.max(...groups.flatMap((g) => [g.target || 0, ...g.bars.map((b) => +b.value || 0)])) * 1.08 || 1;
    const p10 = Math.pow(10, Math.floor(Math.log10(raw)));
    const max = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * p10).find((m) => m >= raw);
    const y = (v) => top + (H - top - bottom) * (1 - v / max);
    const bw = Math.min(bwMax, slot - 10);
    const col = { ok: 'var(--green)', warn: 'var(--amber)', run: 'var(--cyan)', muted: '#3B4A62', bad: 'var(--red)' };
    // wide charts keep their text readable: the chart scrolls sideways instead of shrinking below 80 %
    let s2 = `<svg viewBox="0 0 ${W} ${H}" style="min-width:${Math.round(W * 0.8)}px" role="img" aria-label="${esc(opts.label || t('Bar chart'))}">`;
    for (let i = 0; i <= 4; i++) {
      const v = max * i / 4, yy = y(v);
      s2 += `<line x1="${left}" x2="${W - 6}" y1="${yy}" y2="${yy}" stroke="#222B39"/><text x="${left - 6}" y="${yy + 4}" text-anchor="end">${esc(fmt(v, true))}</text>`;
    }
    let x = left + 10;
    groups.forEach((g, gi) => {
      const x0 = x, n = Math.max(1, g.bars.length), gw = widths[gi], unitW = gw / n;
      s2 += `<g class="rs-grp" data-goal="${esc(g.key || '')}">`;
      g.bars.forEach((b, i) => {
        const bx = x0 + i * unitW + (unitW - bw) / 2, v = +b.value || 0, yy = y(v);
        s2 += `<g><title>${esc(b.title || (b.label + ': ' + fmt(b.value)))}</title>
          <rect x="${bx}" y="${yy}" width="${bw}" height="${Math.max(0, H - bottom - yy)}" rx="3" fill="${col[b.cls] || col.run}"/>
          <text x="${bx + bw / 2}" y="${yy - 5}" text-anchor="middle" class="lbl">${esc(b.value == null ? '–' : fmt(b.value, true))}</text>
          <text x="${bx + bw / 2}" y="${H - bottom + 14}" text-anchor="middle">${esc(fit(b.label, unitW - 4))}</text></g>`;
      });
      const x1 = x0 + gw;
      if (g.target) {
        const yy = y(g.target);
        s2 += `<line class="rs-goal" x1="${x0 - 4}" x2="${x1 + 4}" y1="${yy}" y2="${yy}" stroke="var(--pri)" stroke-width="2" stroke-dasharray="6 4"/>`;
      }
      // the group's name, then its goal on a line of its own under it: nothing is written on the dashed line
      s2 += `<text x="${(x0 + x1) / 2}" y="${H - bottom + 34}" text-anchor="middle" class="lbl rs-glbl"><title>${esc(g.label)}</title>${esc(label(g))}</text>`;
      if (g.target) s2 += `<text x="${(x0 + x1) / 2}" y="${H - bottom + 52}" text-anchor="middle" class="rs-gtgt" style="fill:var(--pri)">${esc(goalText(g))}</text>`;
      s2 += '</g>';
      x = x1 + gap;
    });
    return V2.raw(s2 + '</svg>');
  }
  const shortV = (area, u) => (v, short) => {
    if (/iops/.test(area)) return short ? (v >= 1e6 ? (v / 1e6).toFixed(2) + 'M' : v >= 1e3 ? Math.round(v / 1e3) + 'k' : String(Math.round(v))) : V2.fmt.iops(v);
    return short ? V2.fmt.num(v * UNITS[u || 'GB'], v * UNITS[u || 'GB'] >= 100 ? 0 : 1) : fmtV(area, v, u);
  };

  /* ================================================================ Results ================================================================ */
  /* 2.1.26: Results is now one plan at a time (results_plan.js). Today's list stays for two things: mode 'runs'
     ("Runs not from a plan": consoles, vperfcheck, tuning rounds) and mode 'compare' (Compare runs). */
  async function renderList(main, mode) {
    styles();
    const data = await loadRuns();
    const st = { plan: sessionStorage.getItem('vtb.rs.plan') || '', proto: sessionStorage.getItem('vtb.rs.proto') || '',
      src: sessionStorage.getItem('vtb.rs.src') || 'console', unit: unitNow(), goal: '', hide: new Set() };
    if (mode === 'runs' && st.src === 'plans') st.src = 'console';
    if (mode === 'compare') st.src = 'plans';
    const latest = latestPerPlan(data.all);
    const lres = latest.flatMap((x) => x.run.results || []);
    const met = lres.filter((r) => goalState(r) === 'met'), below = lres.filter((r) => goalState(r) === 'below'),
      notRun = lres.filter((r) => ['skipped', 'failed'].includes(goalState(r)));
    const reads = data.all.flatMap((x) => x.run.results || []).filter((r) => r.area === 'read_tp' && r.status === 'done' && r.value != null);
    const bestRead = reads.length ? Math.max(...reads.map((r) => r.value)) : null;

    V2.set(main, h`${V2.header({ crumb: V2.crumb(h`<a href="#/site/results">${t('Results')}</a>`, mode === 'runs' ? t('Runs not from a plan') : t('Compare runs')),
      title: mode === 'runs' ? t('Runs not from a plan') : t('Compare runs'),
      lead: mode === 'runs' ? t('Single runs from the consoles, vperfcheck runs on their own and every tuning round. Test plan results are on the Results page.')
        : t('One goal, every run side by side, so you can see if the figure holds from run to run. Throughput is summed over all test machines.'),
      actions: mode === 'runs' ? h`<a class="btn" href="#/site/results">${t('Back to results')}</a>` : h`<button class="btn" id="rsCsv">${t('Download as CSV')}</button><button class="btn" id="rsJson">${t('Download as JSON')}</button>
        ${data.all.some((x) => (x.run.results || []).some((r) => r.status === 'done' && r.value != null)) ? h`<button class="btn" id="rsBestRb" title="${t('The best figure of each goal for each test tool on this site, with the commands that gave it. Each tool gets its own part.')}">${t('Runbook of the best runs')}</button>` : ''}
        <a class="${data.all.length ? 'pri' : 'btn'}" href="#/site/report">${t('Make a report')}</a>` })}
      <div class="rs-tiles"${mode === 'runs' ? V2.raw(' hidden') : ''}>
        <div class="tile"><div class="h">${t('Goals met')}</div><b>${lres.length ? t('{0} of {1}', met.length, lres.length) : '–'}</b>
          <div class="small muted">${lres.length ? t('in the latest run of each plan') : t('no plan has run yet')}</div></div>
        <div class="tile"><div class="h">${t('Below goal')}</div><b>${below.length}</b><div class="small muted">${below.map(gname).join(', ') || t('none')}</div></div>
        <div class="tile"><div class="h">${t('Not measured')}</div><b>${notRun.length}</b><div class="small muted">${notRun.map(gname).join(', ') || t('none')}</div></div>
        <div class="tile"><div class="h">${t('Best read throughput')}</div><b id="rsBestRead">${fmtV('read_tp', bestRead, st.unit)}</b><div class="small muted">${t('steady figure, any plan run')}</div></div>
      </div>
      <section class="tile" id="rsCompare" aria-labelledby="rsCmpH"${mode === 'runs' ? V2.raw(' hidden') : ''}></section>
      <div class="tile">
        <div class="rs-filters">
          <div class="tabs" role="group" aria-label="${t('Which results')}" id="rsSrc"${mode === 'compare' ? V2.raw(' hidden') : ''}>
            ${[['console', 'Runs from consoles'], ['vperfcheck', 'vperfcheck runs'], ['rounds', 'Tuning rounds']].map(([k, l]) =>
              h`<button class="btn sm" data-src="${k}" aria-pressed="${st.src === k}">${t(l)}</button>`)}
          </div>
          <label class="fld" id="rsPlanF">${t('Plan')}<select class="in" id="rsPlan"><option value="">${t('All plans')}</option>
            ${[...new Map(data.all.map((x) => [x.run.plan_id, planName(x)])).entries()].map(([id, n]) => h`<option value="${id}" ${st.plan === id ? 'selected' : ''}>${n}</option>`)}</select></label>
          <label class="fld">${t('Protocol')}<select class="in" id="rsProto"><option value="">${t('All protocols')}</option>
            ${['nfs3', 'nfs4', 's3'].map((p) => h`<option value="${p}" ${st.proto === p ? 'selected' : ''}>${V2.protoLabel(p)}</option>`)}</select></label>
          <label class="fld">${t('Throughput unit')}<select class="in" id="rsUnit">${Object.keys(UNITS).map((u) => h`<option value="${u}" ${st.unit === u ? 'selected' : ''}>${u}/s</option>`)}</select>
            <span class="hint">${t('decimal: 1 GB/s = 1000 MB/s')}</span></label>
        </div>
      </div>
      <div id="rsList" aria-live="polite"${mode === 'compare' ? V2.raw(' hidden') : ''}></div>`);

    const list = V2.$('#rsList', main);
    const filtered = () => data.all.filter((x) => !st.plan || x.run.plan_id === st.plan);
    const goalsOf = (x) => (x.run.results || []).filter((r) => !st.proto || r.protocol === st.proto);

    /* ----- compare runs: one goal, every run side by side (oldest first) ----- */
    function drawCompare() {
      const box = V2.$('#rsCompare', main);
      const keys = new Map();
      for (const x of data.all) for (const r of x.run.results || []) if (r.status === 'done') keys.set(r.protocol + '/' + r.area, gname(r));
      if (!keys.size) {
        V2.set(box, h`<h2 id="rsCmpH">${t('Compare runs')}</h2><p class="muted">${t('When a goal has been measured, its runs show here side by side, so you can see if the figure holds from run to run.')}</p>`);
        return;
      }
      if (st.goal !== 'all' && !keys.has(st.goal)) st.goal = 'all';
      const goalSel = h`<label class="fld acts" style="flex-direction:row;align-items:center">${t('Goal')}
            <select class="in" id="rsGoal"><option value="all" ${st.goal === 'all' ? 'selected' : ''}>${t('Show all goals')}</option>
            ${[...keys.entries()].map(([k, n]) => h`<option value="${k}" ${k === st.goal ? 'selected' : ''}>${n}</option>`)}</select></label>`;
      const wire = () => {
        const sel = V2.$('#rsGoal', box); if (sel) sel.onchange = (e) => { st.goal = e.target.value; drawCompare(); };
        V2.$$('[data-hide]', box).forEach((c) => { c.onchange = () => { c.checked ? st.hide.delete(c.dataset.hide) : st.hide.add(c.dataset.hide); drawCompare(); }; });
      };
      if (st.goal === 'all') {
        /* every goal in one view: one group per goal, one bar per run (oldest first); throughput goals share one
           scale and IOPS goals another, so equal figures line up and each group keeps its own goal line */
        const runs = data.all.filter((x) => !st.plan || x.run.plan_id === st.plan).slice().reverse()
          .filter((x) => (x.run.results || []).some((r) => r.status === 'done'));
        const kinds = [['tp', t('Throughput')], ['iops', t('IOPS')]];
        const panels = kinds.map(([kind, title]) => {
          const groups = [...keys.entries()].filter(([k]) => /iops/.test(k) === (kind === 'iops')).map(([k, n]) => {
            const [pr, ar] = k.split('/');
            const pts = runs.map((x) => ({ x, r: (x.run.results || []).find((r) => r.protocol === pr && r.area === ar && r.status === 'done') })).filter((q) => q.r);
            const shown = pts.filter((q) => !st.hide.has(q.x.run.run_id));
            return { key: k, label: n, area: ar, target: pts.length ? pts[pts.length - 1].r.target : null,
              bars: shown.map((q) => ({ label: day(q.x.run.started), value: q.r.value, cls: q.r.reached ? 'ok' : 'warn',
                title: `${n} · ${planName(q.x)} · ${when(q.x.run.started)} · ${fmtV(ar, q.r.value, st.unit)}` })) };
          }).filter((g) => g.bars.length);
          return groups.length ? h`<div class="rs-panel" data-kind="${kind}"><h3 class="small muted" style="margin:8px 0 2px">${title}</h3>
            <div class="rs-chart">${groupChart(groups, shortV(groups[0].area, st.unit), { label: t('Steady figure of every goal in each run') })}</div></div>` : '';
        });
        V2.set(box, h`<div class="head" style="margin-bottom:10px"><h2 id="rsCmpH">${t('Compare runs')}</h2>${goalSel}</div>
          ${panels.some((x) => x) ? panels : h`<p class="muted">${t('Every run is hidden. Tick a run below to show it.')}</p>`}
          <div class="rs-legend" role="group" aria-label="${t('Show or hide runs')}">
            <span><span class="rs-sw" style="background:var(--green)"></span> ${t('met')}</span><span><span class="rs-sw" style="background:var(--amber)"></span> ${t('below goal')}</span>
            ${runs.map((x) => h`<label><input type="checkbox" data-hide="${x.run.run_id}" ${st.hide.has(x.run.run_id) ? '' : 'checked'}> ${day(x.run.started)} ${planName(x)}</label>`)}
          </div>`);
        wire();
        return;
      }
      const [proto, area] = st.goal.split('/');
      const pts = data.all.filter((x) => !st.plan || x.run.plan_id === st.plan).slice().reverse()
        .map((x) => ({ x, r: (x.run.results || []).find((r) => r.protocol === proto && r.area === area && r.status === 'done') })).filter((p) => p.r);
      const shown = pts.filter((p) => !st.hide.has(p.x.run.run_id));
      const tgt = pts.length ? pts[pts.length - 1].r.target : null;
      const f = shortV(area, st.unit);
      V2.set(box, h`<div class="head" style="margin-bottom:10px"><h2 id="rsCmpH">${t('Compare runs')}</h2>${goalSel}</div>
        ${pts.length ? h`<div class="rs-chart">${barChart(shown.map((p) => ({ label: day(p.x.run.started), sub: planName(p.x).slice(0, 14), value: p.r.value,
            cls: p.r.reached ? 'ok' : 'warn', title: `${planName(p.x)} · ${when(p.x.run.started)} · ${fmtV(area, p.r.value, st.unit)}` })), tgt, f,
            { label: t('Steady figure of {0} in each run', keys.get(st.goal)) })}</div>
          <div class="rs-legend" role="group" aria-label="${t('Show or hide runs')}">
            <span><span class="rs-sw" style="background:var(--green)"></span> ${t('met')}</span><span><span class="rs-sw" style="background:var(--amber)"></span> ${t('below goal')}</span>
            ${pts.map((p) => h`<label><input type="checkbox" data-hide="${p.x.run.run_id}" ${st.hide.has(p.x.run.run_id) ? '' : 'checked'}> ${day(p.x.run.started)} ${planName(p.x)}</label>`)}
          </div>` : h`<p class="muted">${t('This plan has not measured that goal yet.')}</p>`}`);
      wire();
    }

    /* ----- plan runs ----- */
    function drawPlans() {
      const runs = filtered().filter((x) => goalsOf(x).length);
      if (!runs.length) {
        V2.set(list, data.all.length
          ? h`<div class="empty">${t('No plan run matches these filters.')} <button class="btn sm" id="rsClear">${t('Show all')}</button></div>`
          : h`<div class="empty"><p>${t('No test plan has run on this site yet. Run a plan and its goals, with their steady figures, appear here.')}</p>
              <a class="pri" href="#/site/plans">${t('Open test plans')}</a>
              <p class="small">${t('Results from 1.17.0 runs (consoles, vperfcheck, workbench rounds) are under the other tabs above.')}</p></div>`);
        const c = V2.$('#rsClear', list); if (c) c.onclick = () => { st.plan = ''; st.proto = ''; V2.$('#rsPlan', main).value = ''; V2.$('#rsProto', main).value = ''; save(); drawPlans(); };
        return;
      }
      V2.set(list, h`<div style="display:flex;flex-direction:column;gap:14px">${runs.map((x) => {
        const res = goalsOf(x), m = res.filter((r) => r.reached).length;
        const steps = (x.run.steps || []).filter((s) => s.key !== 'goals');
        const pid = x.run.plan_id;
        return h`<section class="tile rs-run" aria-label="${planName(x)} ${when(x.run.started)}">
          <div class="top"><h2>${planName(x)}</h2>${runPill(x.run.status)}
            <span class="muted small">${when(x.run.started)} · ${t('tool: {0}', x.run.tool || '–')} · ${V2.plural(res.length, '{1} of {0} goal met', '{1} of {0} goals met', m)}</span>
            <span style="margin-left:auto;display:flex;gap:8px">${(x.run.results || []).some((r) => r.status === 'done' && r.value != null)
              ? h`<button class="btn sm" data-runbook="${x.run.run_id}" title="${t('The mount, read-ahead and test commands of this run\'s best read and write, with the test tool this run used')}">${t('Export runbook')}</button>` : ''}
            ${x.plan ? h`<a class="btn sm" href="#/site/plan/${encodeURIComponent(pid)}">${t('Open the plan')}</a>` : ''}</span></div>
          ${steps.length ? h`<div class="small muted">${steps.map((s) => h`<span style="margin-right:14px"><span class="dot ${s.status === 'ok' ? 'ok' : s.status === 'warn' ? 'warn' : s.status === 'failed' ? 'bad' : ''}"></span> ${t('{0}: {1}', t(s.name), s.detail || t(s.status))}</span>`)}</div>` : ''}
          ${x.run.error ? h`<div class="why" style="border-left-color:var(--red)">${V2.errorHtml(x.run.error)}</div>` : ''}
          <div style="overflow-x:auto"><table><thead><tr><th>${t('Goal')}</th><th class="rs-num">${t('Target')}</th><th class="rs-num">${t('Steady result')}</th>
            <th>${t('Result')}</th><th class="rs-num">${x.run.tool === 'fio' ? t('Runs varied by') : t('Rounds varied by')}</th><th class="rs-num">${x.run.tool === 'fio' ? t('Best single run') : t('Best single round')}</th><th></th></tr></thead><tbody>
            ${res.map((r) => { const p = pct(r.value, r.target); return h`<tr>
              <td><a href="${goalHref(pid, x.run.run_id, r.goal_id)}">${gname(r)}</a><div class="small muted">${V2.protoLabel(r.protocol)} · ${t(V2.areaLabel(r.area))} · ${V2.fmt.mins(r.minutes)}</div></td>
              <td class="rs-num">${fmtV(r.area, r.target, st.unit)}</td>
              <td class="rs-num"><b>${fmtV(r.area, r.value, st.unit)}</b>${notConfirmedPill(r)}${p != null ? h`<div class="small muted">${t('{0}% of goal', V2.fmt.num(p, 0))}</div>` : ''}</td>
              <td>${statePill(r)}</td>
              <td class="rs-num">${x.run.tool === 'vperfcheck' ? '–' : spreadText(r)}${x.run.tool === 'vperfcheck' ? '' : r.steady_rounds ? h`<div class="small muted">${x.run.tool === 'fio' ? V2.plural(r.steady_rounds, '{0} run', '{0} runs') : V2.plural(r.steady_rounds, '{0} round', '{0} rounds')}</div>` : ''}</td>
              <td class="rs-num">${fmtV(r.area, r.best, st.unit)}</td>
              <td><a class="btn sm" href="${goalHref(pid, x.run.run_id, r.goal_id)}">${t('Details')}</a></td></tr>`; })}
          </tbody></table></div></section>`; })}</div>`);
      V2.$$('[data-runbook]', list).forEach((b) => { b.onclick = () => openRunbook('run_id=' + encodeURIComponent(b.dataset.runbook)); });
    }

    /* ----- older single results (1.17.0): /api/logs groups the results folder per run; /api/runs lists runs in progress ----- */
    let logs = null, running = [];
    async function drawOld() {
      V2.set(list, h`<div class="tile muted">${t('Loading results…')}</div>`);
      if (!logs) {
        try { logs = (await V2.get('/api/logs')).logs || []; } catch (e) { logs = []; }
        try { running = await V2.get('/api/runs', { quiet: true }); } catch (e) { running = []; }
      }
      const pick = (l) => st.src === 'vperfcheck' ? l.type === 'vperfcheck' : st.src === 'rounds' ? l.type === 'workbench'
        : !['vperfcheck', 'workbench', 'report', 'fio'].includes(l.type) && l.files.some((f) => f.name.endsWith('.json'));
      const rows = logs.filter(pick);
      const live = st.src === 'console' ? running : [];
      const note = { console: t('Runs started from the consoles menus (elbencho presets and your own command groups). Only runs that save a result file are listed; every log is in Logs.'),
        vperfcheck: t("VAST's own health check (vperfcheck). Its full results are in each run's download."),
        rounds: t('Every single round the tuner ran. Plan runs above already pick the steady figure from these rounds.') }[st.src];
      V2.set(list, h`<div class="tile"><p class="small muted" style="margin-top:0">${note}</p>
        ${live.length ? h`<div class="why" style="margin-bottom:10px">${t('In progress: {0}', live.map((r) => r.label || r.group).join(', '))}</div>` : ''}
        ${rows.length ? h`<div style="overflow-x:auto"><table><thead><tr><th>${t('Run')}</th><th>${t('When')}</th><th>${t('Machines')}</th><th>${t('Status')}</th><th>${t('Files')}</th><th></th></tr></thead><tbody>
          ${rows.slice(0, 200).map((l) => h`<tr data-id="${l.id}"><td><b>${l.label}</b><div class="small muted mono">${l.id}</div></td>
            <td>${when(l.time || l.mtime)}</td><td>${(l.clients || []).filter(Boolean).join(', ') || '–'}</td><td>${runPill(l.status === 'ok' ? 'done' : l.status)}</td>
            <td>${l.files.map((f) => h`<a href="/api/results/${encodeURIComponent(f.name)}" download title="${t('Download {0}', f.name)}">${f.name.split('.').pop().toUpperCase()}</a> `)}</td>
            <td><button class="btn sm" data-show="${l.id}" aria-expanded="false">${t('Show figures')}</button></td></tr>
            <tr hidden data-fig="${l.id}"><td colspan="6"></td></tr>`)}
          </tbody></table></div>${rows.length > 200 ? h`<p class="small muted">${t('Showing the newest 200 of {0}. Older ones are in Logs.', rows.length)}</p>` : ''}`
        : h`<div class="empty">${t('No results of this kind on this site yet.')} ${st.src === 'console' ? h`<a class="btn sm adv-only" href="#/site/consoles">${t('Open consoles')}</a>` : st.src === 'vperfcheck' ? h`<a class="btn sm" href="#/site/plans">${t('Open Test plans')}</a>` : ''}</div>`}</div>`);
      V2.$$('[data-show]', list).forEach((b) => { b.onclick = () => showFigures(b); });
    }
    /* the figures of one result file, summed over the machines, with a CSV download */
    async function showFigures(btn) {
      const id = btn.dataset.show, row = V2.$$('[data-fig]', list).find((x) => x.dataset.fig === id), cell = row.firstElementChild;
      const open = row.hidden; row.hidden = !open; btn.setAttribute('aria-expanded', open);
      btn.textContent = open ? t('Hide figures') : t('Show figures');
      if (!open || cell.dataset.done) return;
      V2.set(cell, h`<span class="muted">${t('Loading…')}</span>`);
      let run;
      try { run = await V2.get('/api/results/' + encodeURIComponent(id + '.json'), { quiet: true }); } catch (e) { V2.set(cell, h`<span class="muted">${t('Could not read this result file: {0}', e.message)}</span>`); return; }
      cell.dataset.done = '1';
      const u = st.unit, div = { MB: 1e6, GB: 1e9, TB: 1e12 }[u];
      const tp = (mib) => mib == null ? '–' : V2.fmt.num(mib * 1048576 / div, u === 'TB' ? 4 : 2);
      const agg = (run.summary || []).map((r) => ({ scope: t('all machines'), op: r.profile ? `${r.operation} · ${r.profile}` : r.operation, clients: (r.clients || []).join(' + '),
        tp: r.totals_last_done && r.totals_last_done['Throughput MiB/s'], iops: r.totals_last_done && r.totals_last_done.IOPS, data: r.totals_last_done && r.totals_last_done['Total MiB'], el: r.max_elapsed_s, cmd: r.command }));
      const per = [];
      for (const c of run.clients || []) for (const cmd of c.commands || []) {
        for (const op of cmd.elbencho || []) {
          const g = (k) => op.metrics && op.metrics[k] ? op.metrics[k].last_done : null;
          per.push({ scope: c.client, op: op.operation, clients: c.client, tp: g('Throughput MiB/s'), iops: g('IOPS'), data: g('Total MiB'), el: g('Elapsed time'), cmd: cmd.command });
        }
        if (cmd.fio) {
          const f = cmd.fio, gbs = (f.read_gbs || 0) + (f.write_gbs || 0);
          per.push({ scope: c.client, op: 'fio', clients: c.client, tp: gbs * 1e9 / 1048576, iops: (f.read_iops || 0) + (f.write_iops || 0), data: null, el: cmd.duration_s, cmd: cmd.command,
            lat: [f.read_lat_ms, f.write_lat_ms].filter((v) => v != null).map((v) => V2.fmt.num(v, 2) + ' ms').join(' / ') });
        }
      }
      if (!agg.length && per.some((p) => p.op === 'fio')) {
        const fp = per.filter((p) => p.op === 'fio');
        agg.push({ scope: t('all machines'), op: 'fio', clients: fp.map((p) => p.clients).join(' + '), tp: fp.reduce((a, p) => a + p.tp, 0), iops: fp.reduce((a, p) => a + p.iops, 0), data: null, el: null, cmd: '' });
      }
      if (!agg.length && !per.length) { V2.set(cell, h`<span class="muted">${t('This file has no throughput figures. Open the text log for the details.')}</span>`); return; }
      const rows = [...agg, ...per];
      V2.set(cell, h`<div class="small muted">${t('Throughput in {0}/s (decimal), summed over the machines in the first rows; one row per machine after that.', u)}</div>
        <table><thead><tr><th>${t('Scope')}</th><th>${t('Operation')}</th><th class="rs-num">${u}/s</th><th class="rs-num">IOPS</th><th class="rs-num">${t('Data ({0})', u)}</th><th class="rs-num">${t('Elapsed')}</th><th>${t('Latency')}</th></tr></thead><tbody>
        ${rows.map((r) => h`<tr><td>${r.scope}</td><td>${r.op}</td><td class="rs-num"><b>${tp(r.tp)}</b></td><td class="rs-num">${V2.fmt.num(r.iops, 0)}</td>
          <td class="rs-num">${r.data == null ? '–' : V2.fmt.num(r.data * 1048576 / div, 2)}</td><td class="rs-num">${r.el == null ? '–' : V2.fmt.num(r.el, 1) + ' s'}</td><td>${r.lat || '–'}</td></tr>`)}</tbody></table>
        <button class="btn sm" data-csv>${t('Download these figures as CSV')}</button>`);
      V2.$('[data-csv]', cell).onclick = () => download(`${run.run_id || id}-${u}s.csv`, csv([['run_id', 'label', 'status', 'started_at', 'scope', 'operation', 'clients', `throughput_${u}_s`, 'iops', `data_${u}`, 'elapsed_s', 'command'],
        ...rows.map((r) => [run.run_id, run.label, run.status, run.started_at, r.scope, r.op, r.clients, r.tp == null ? '' : +(r.tp * 1048576 / div).toFixed(6), r.iops == null ? '' : r.iops,
          r.data == null ? '' : +(r.data * 1048576 / div).toFixed(6), r.el == null ? '' : r.el, r.cmd])]), 'text/csv');
    }

    function save() { sessionStorage.setItem('vtb.rs.plan', st.plan); sessionStorage.setItem('vtb.rs.proto', st.proto); sessionStorage.setItem('vtb.rs.src', st.src); }
    function draw() {
      V2.$$('#rsSrc [data-src]', main).forEach((b) => b.setAttribute('aria-pressed', b.dataset.src === st.src));
      V2.$('#rsPlanF', main).style.display = st.src === 'plans' ? '' : 'none';
      if (mode === 'compare') drawCompare(); else drawOld();
    }
    V2.$('#rsSrc', main).onclick = (e) => { const b = e.target.closest('[data-src]'); if (!b) return; st.src = b.dataset.src; save(); draw(); };
    V2.$('#rsPlan', main).onchange = (e) => { st.plan = e.target.value; save(); draw(); };
    V2.$('#rsProto', main).onchange = (e) => { st.proto = e.target.value; save(); draw(); };
    V2.$('#rsUnit', main).onchange = (e) => {
      st.unit = e.target.value; localStorage.setItem('vtb.tpunit', st.unit);
      V2.$('#rsBestRead', main).textContent = fmtV('read_tp', bestRead, st.unit); draw();
    };
    const flat = () => filtered().flatMap((x) => goalsOf(x).map((r) => ({ x, r })));
    if (V2.$('#rsCsv', main)) V2.$('#rsCsv', main).onclick = () => {
      const u = st.unit, rows = flat();
      if (!rows.length) { V2.toast(t('No plan results to download yet.')); return; }
      download(`results-${(V2.site && V2.site.name) || 'site'}.csv`.replace(/[^\w.-]+/g, '-'), csv([
        ['plan', 'run_id', 'started', 'finished', 'tool', 'run_status', 'protocol', 'goal', 'unit', 'target', 'steady_value', 'best_single_round',
          'steady_rounds', 'spread_pct', 'latency_avg_ms', 'latency_p99_ms', 'latency_p99_9_ms', 'met', 'goal_status', 'minutes', 'limited_by', 'settings', 'command'],
        ...rows.map(({ x, r }) => { const iops = /iops/.test(r.area), k = iops ? 1 : UNITS[u], cv = (v) => v == null ? '' : +(v * k).toFixed(iops ? 0 : 4);
          return [planName(x), x.run.run_id, x.run.started, x.run.finished, x.run.tool, x.run.status, V2.protoLabel(r.protocol), r.name, iops ? 'IOPS' : u + '/s',
            cv(r.target), cv(r.value), cv(r.best), r.steady_rounds == null ? '' : r.steady_rounds, r.spread_pct == null ? '' : r.spread_pct, ...['avg', 'p99', 'p99.9'].map((k) => (r.lat && r.lat[k] != null ? +(r.lat[k] / 1000).toFixed(3) : '')), r.reached ? 'yes' : 'no',
            r.status, r.minutes, r.limit || '', r.settings ? cfgText(r.settings) : '', r.command || '']; })]), 'text/csv');
    };
    const bestRb = V2.$('#rsBestRb', main); if (bestRb) bestRb.onclick = () => openRunbook('best=1');
    if (V2.$('#rsJson', main)) V2.$('#rsJson', main).onclick = () => {
      const runs = filtered().map((x) => ({ plan: planName(x), ...x.run }));
      if (!runs.length) { V2.toast(t('No plan results to download yet.')); return; }
      download(`results-${(V2.site && V2.site.name) || 'site'}.json`.replace(/[^\w.-]+/g, '-'), JSON.stringify(runs, null, 2), 'application/json');
    };
    draw();
    if (mode === 'compare' && data.all.some((x) => x.run.status === 'running')) {
      let first = true;
      V2.every(10000, async () => { if (first) { first = false; return; } const d2 = await loadRuns(); data.all = d2.all; drawCompare(); });
    }
  }
  V2.route('/site/results/runs', { nav: 'results', site: true, title: 'Runs not from a plan', render: (main) => renderList(main, 'runs') });
  V2.route('/site/results/compare', { nav: 'results', site: true, title: 'Compare runs', render: (main) => renderList(main, 'compare') });
  V2.openRunbook = openRunbook;

  /* ================================================================ Goal result ================================================================ */
  /* Tuning rounds of one goal: from the workbench (when its last run is this plan run), else rebuilt from the round
     result files in the results folder. Why lines only exist in the workbench's log of its last run. */
  async function goalRounds(run, r) {
    const a = ms(run.started), b = ms(run.finished) || Date.now();
    let wb = null;
    try { wb = await V2.get('/api/workbench?since=0', { quiet: true }); } catch (e) { wb = null; }
    const inWin = (sec) => sec * 1000 >= a - 2000 && sec * 1000 <= b + 2000;
    if (wb && (wb.rounds || []).some((x) => inWin(x.start || 0))) {
      const all = (wb.rounds || []).filter((x) => inWin(x.start || 0));
      const mine = all.filter((x) => x.proto === r.protocol && x.area === r.area);
      const whys = [];
      for (const ev of wb.events || []) {
        if (!inWin(ev.t || 0) || !/^Why\b/.test(ev.msg || '')) continue;
        const prev = all.filter((x) => (x.start || 0) <= ev.t).sort((p, q) => q.start - p.start)[0];
        if (prev && prev.proto === r.protocol && prev.area === r.area) whys.push({ t: ev.t, msg: String(ev.msg).replace(/^Why\s*·\s*/, ''), n: prev.n });
      }
      return { source: 'workbench', rounds: mine, whys };
    }
    /* rebuild from the result files: each round saved <run id>.json with a "workbench" block */
    let logs = [];
    try { logs = (await V2.get('/api/logs', { quiet: true })).logs || []; } catch (e) { return { source: 'none', rounds: [], whys: [] }; }
    const lo = stamp(run.started), hi = stamp(run.finished) || '99999999-999999';
    const cand = logs.filter((l) => l.type === 'workbench' && l.id.slice(0, 15) >= lo && l.id.slice(0, 15) <= hi
      && (!r.name || (l.label || '').toLowerCase().includes(String(r.name).toLowerCase()) || !/^(NFSv3|NFSv4\.1|S3) /.test(r.name))).slice(0, 60);
    const rounds = [];
    await Promise.all(cand.map(async (l) => {
      try {
        const j = await V2.get('/api/results/' + encodeURIComponent(l.id + '.json'), { quiet: true });
        const w = j.workbench || {};
        if (w.proto !== r.protocol || w.area !== r.area) return;
        const s = (j.summary || []).find((x) => x.operation === (/^write/.test(r.area) ? 'WRITE' : 'READ')) || (j.summary || [])[0], tot = s && s.totals_last_done;
        const gbs = tot && tot['Throughput MiB/s'] != null ? tot['Throughput MiB/s'] * 1048576 / 1e9 : null, iops = tot ? tot.IOPS : null;
        rounds.push({ n: w.round, cfg: w.cfg, label: w.label, value: /iops/.test(r.area) ? iops : gbs, status: j.status === 'done' ? 'done' : j.status, run_id: j.run_id, cpu: null, lat: (s && s.latency) || null,
          kind: w.kind || '', spread: w.spread || null, ports: null });
      } catch (e) { /* skip */ }
    }));
    rounds.sort((p, q) => (p.n || 0) - (q.n || 0));
    return { source: rounds.length ? 'files' : 'none', rounds, whys: [] };
  }
  /* latency and per-machine figures from the result file of the best round (elbencho) or the fio run */
  async function goalFile(r) {
    if (!r.run_id) return null;
    try { return await V2.get('/api/results/' + encodeURIComponent(r.run_id + '.json'), { quiet: true }); } catch (e) { return null; }
  }
  function fileFacts(file, r) {
    const out = { clients: [], lat: [], per: [] };
    if (!file) return out;
    out.clients = (file.workbench && file.workbench.clients) || (file.clients || []).map((c) => c.client);
    const rd = r.area.startsWith('read') ? 'read' : 'write';
    for (const c of file.clients || []) {
      for (const cmd of c.commands || []) {
        if (cmd.fio) {
          out.per.push({ client: c.client, value: /iops/.test(r.area) ? cmd.fio[rd + '_iops'] : cmd.fio[rd + '_gbs'] });
          if (cmd.fio[rd + '_lat_ms'] != null) out.lat.push({ client: c.client, text: t('{0} ms average', V2.fmt.num(cmd.fio[rd + '_lat_ms'], 2)) });
        }
        for (const op of cmd.elbencho || []) {
          const m = op.metrics || {};
          const tp = m['Throughput MiB/s'], io = m.IOPS;
          if (tp || io) out.per.push({ client: c.client, value: /iops/.test(r.area) ? (io && io.last_done) : (tp && tp.last_done != null ? tp.last_done * 1048576 / 1e9 : null) });
          for (const k of Object.keys(m)) if (/lat/i.test(k)) out.lat.push({ client: c.client, text: `${k}: ${m[k].raw || m[k].last_done}` });
        }
      }
    }
    return out;
  }

  /* 2.1.26: the Goal result screen folds into Results by test plan: the old address opens Results with the plan, the
     run and the goal open; the goal's rounds chart, reasons and settings show inside that page (embedded). */
  V2.route('/site/goal/:plan/:run/:goal', { nav: 'results', site: true, title: 'Goal result', render: async (main, p) => {
    history.replaceState(null, '', '#/site/results/plan/' + [p.plan, p.run, p.goal].map(encodeURIComponent).join('/'));
    V2.reload();
  } });
  V2.goalDetail = async function goalDetail(main, p, embedded) {
    styles();
    const data = await loadRuns();
    const x = data.all.find((y) => y.run.run_id === p.run && y.run.plan_id === p.plan) || data.all.find((y) => y.run.run_id === p.run);
    const r = x && (x.run.results || []).find((g) => g.goal_id === p.goal);
    if (!r) {
      V2.set(main, h`${embedded ? '' : V2.header({ crumb: V2.crumb(h`<a href="#/site/results">${t('Results')}</a>`), title: t('Goal result') })}
        <div class="empty"><p>${t('This goal result is no longer kept. A plan keeps its last 20 runs; older runs drop out.')}</p>
        <a class="pri" href="#/site/results">${t('Back to results')}</a></div>`);
      return;
    }
    const u = unitNow(), run = x.run, plan = x.plan, f = shortV(r.area, u);
    const p100 = pct(r.value, r.target);
    const st = goalState(r);
    V2.set(main, h`${embedded ? h`<p style="margin:0 0 10px">${statePill(r)}${notConfirmedPill(r)} ${verdict(r)} ${st === 'below' && r.limit ? limitText(r.limit) : ''}</p>` : V2.header({ crumb: V2.crumb(h`<a href="#/site/results">${t('Results')}</a>`, planName(x)),
      title: r.value != null ? t('{0}: {1} of {2}', gname(r), fmtV(r.area, r.value, u), fmtV(r.area, r.target, u)) : gname(r),
      lead: h`${statePill(r)}${notConfirmedPill(r)} ${verdict(r)} ${st === 'below' && r.limit ? limitText(r.limit) : ''} ${V2.glossaryButton()}`,
      actions: h`${plan ? h`<a class="btn" href="#/site/plan/${encodeURIComponent(plan.id)}">${t('Open the plan')}</a>
        <button class="pri" id="grAgain">${t('Run this goal again')}</button>` : ''}` })}
      ${embedded && plan ? h`<p style="margin:0 0 10px"><button class="btn sm" id="grAgain">${t('Run this goal again')}</button></p>` : ''}
      <div class="rs-tiles">
        <div class="tile"><div class="h">${isFio(r) ? t('fio result') : confirmed(r) ? t('Steady result') : t('Result (not confirmed yet)')}</div><b>${fmtV(r.area, r.value, u)}</b><div class="small muted">${p100 != null ? t('{0}% of the goal', V2.fmt.num(p100, 0)) : t('not measured')}</div></div>
        <div class="tile"><div class="h">${t('Goal')}</div><b>${fmtV(r.area, r.target, u)}</b><div class="small muted">${V2.protoLabel(r.protocol)} · ${t(V2.areaLabel(r.area))}</div></div>
        ${isFio(r) || run.tool === 'vperfcheck' ? '' : h`<div class="tile"><div class="h">${run.tool === 'fio' ? t('Best single run') : t('Best single round')}</div><b>${fmtV(r.area, r.best, u)}</b><div class="small muted">${t('the report uses the steady figure, which is fairer')}</div></div>`}
        ${run.tool === 'vperfcheck' ? '' : h`<div class="tile"><div class="h">${run.tool === 'fio' ? t('Runs varied by') : t('Rounds varied by')}</div><b>${spreadText(r)}</b>
          <div class="small muted">${isFio(r) ? t('fio runs each goal once') : run.tool === 'fio' && r.steady_rounds ? V2.plural(r.steady_rounds, '{0} fio run of the same command', 'median of {0} fio runs of the same command') : r.steady_rounds ? V2.plural(r.steady_rounds, '{0} round with the best settings', 'over {0} rounds with the best settings') : t('no repeated rounds')}</div></div>`}
        ${bufferedValue(r) != null ? h`<div class="tile"><div class="h">${t('Buffered read (shown apart)')}</div><b>${fmtV(r.area, bufferedValue(r), u)}</b>
          <div class="small muted">${t('read through the machines\' memory cache; not the goal figure, which is direct I/O')}</div></div>` : ''}
      </div>
      ${r.spread_ab ? h`<section class="tile" id="grSpread" aria-labelledby="grSpreadH"><h2 id="grSpreadH" style="margin-bottom:10px">${t('With and without spread_reads and spread_writes')}</h2>
        <div class="rs-tiles" style="margin:0">
          ${['with', 'without'].map((k) => h`<div class="tile"><div class="h">${k === 'with' ? t('With spread_reads and spread_writes') : t('Without spread_reads and spread_writes')}</div>
            <b>${fmtV(r.area, r.spread_ab[k], u)}</b> ${r.spread_ab.winner === k ? h`<span class="pill ok">${t('Faster')}</span>` : ''}
            ${r.spread_ab.kept === k ? h`<div class="small muted">${t('Used from the next run')}</div>` : ''}</div>`)}
        </div>
        <p class="small muted" style="margin:8px 0 0">${t('The same best settings, on the same files, with the NFSv3 mount made again between the two. Each figure is the middle of its rounds; a setting must be at least 3 % faster on average over the NFSv3 goals to be kept.')}${r.spread_ab.pct != null ? ' ' + t('Difference: {0} % with them.', (r.spread_ab.pct > 0 ? '+' : '') + r.spread_ab.pct) : ''}</p></section>` : ''}
      <section class="tile" aria-labelledby="grRoundsH"><h2 id="grRoundsH" style="margin-bottom:10px">${t('Tuning rounds')}</h2><div id="grRounds" class="muted">${t('Loading the rounds…')}</div></section>
      <div class="rs-cols">
        <section class="tile"><div class="h">${t('How the number is made')}</div><p style="margin:0">${steadyText(r) || verdict(r)}</p>
          ${r.status === 'done' && r.best != null && r.value != null && r.best !== r.value ? h`<p class="small muted">${t('The best single round reached {0}; one lucky round is not a fair figure, so the steady figure is reported.', fmtV(r.area, r.best, u))}</p>` : ''}</section>
        <section class="tile"><div class="h">${t('What held it back')}</div>
          <p style="margin:0">${r.limit ? limitText(r.limit) : r.status === 'done' ? t('fio does not report what limited the run. Look at the cluster and machine graphs in Logs for that time.') : t('Not known: the goal was not measured.')}</p>
          ${r.limit ? h`<p class="small muted mono adv-only">${t('Tuner diagnosis: {0}', V2.tmsg(r.limit))}</p>` : ''}</section>
        <section class="tile"><div class="h">${t('Latency')}</div><div id="grLat" class="muted">${t('Loading…')}</div></section>
      </div>
      <section class="tile" aria-labelledby="grWhyH"><h2 id="grWhyH" style="margin-bottom:10px">${t('Why the tuner changed each setting')}</h2><div id="grWhy" class="muted">${t('Loading…')}</div></section>
      <section class="tile" aria-labelledby="grRepH"><h2 id="grRepH" style="margin-bottom:10px">${t('To repeat this exactly')}</h2>
        <dl class="rs-kv">
          <dt>${t('Tool')}</dt><dd>${run.tool || '–'}</dd>
          <dt>${t('Machines')}</dt><dd id="grClients">${(plan && plan.settings && plan.settings.clients || []).join(', ') || '–'}</dd>
          <dt>${t('Protocol')}</dt><dd>${V2.protoLabel(r.protocol)}</dd>
          ${r.profile ? h`<dt>${t('vperfcheck profile')}</dt><dd class="mono">${r.profile}</dd>` : ''}
          ${plan && plan.settings && plan.settings[r.protocol] && r.protocol !== 's3' && run.tool !== 'fio' ? h`<dt>${t('Connections per mount (nconnect)')}</dt><dd>${plan.settings[r.protocol].nconnect != null && plan.settings[r.protocol].nconnect !== '' ? plan.settings[r.protocol].nconnect : t('as in the mount settings')}</dd>
            <dt>${t('Read-ahead')}</dt><dd>${plan.settings[r.protocol].read_ahead_kb != null && plan.settings[r.protocol].read_ahead_kb !== '' ? t('{0} KiB', plan.settings[r.protocol].read_ahead_kb) : t('as in the mount settings')}</dd>` : ''}
          <dt>${run.tool === 'vperfcheck' ? t('Settings of the profile') : t('Best settings found')}</dt><dd>${cfgText(r.settings)}</dd>
          <dt>${t('Time for the goal')}</dt><dd>${V2.fmt.mins(r.minutes)}${plan && plan.settings && run.tool === 'elbencho' ? ' · ' + t('rounds of {0} s', plan.settings.round_seconds) : ''}</dd>
          <dt>${t('Run')}</dt><dd>${when(run.started)}<span class="mono small adv-only"> · ${run.run_id}</span></dd>
          ${r.run_id ? h`<dt>${t('Result file')}</dt><dd><a href="/api/results/${encodeURIComponent(r.run_id + '.json')}" download>${r.run_id}.json</a> · <a href="/api/results/${encodeURIComponent(r.run_id + '.txt')}" download>${r.run_id}.txt</a></dd>` : ''}
        </dl>
        ${r.command ? h`<div class="adv-only"><div class="h" style="margin-top:14px">${t('Command')}</div>${V2.cmdCard(r.command, { id: 'grCmd' })}</div>
          <p class="small muted noadv">${t('Turn on Advanced mode to see the exact command.')}</p>` : ''}
      </section>`);

    const again = V2.$('#grAgain', main);
    if (again) again.onclick = async () => {
      if (!await V2.ask({ title: t('Run this goal again?'), body: t('This runs only "{0}" from the plan "{1}", with the plan\'s current settings. It takes about {2}.', gname(r), plan.name, V2.fmt.mins(r.minutes)), ok: t('Run it') })) return;
      again.disabled = true; again.textContent = t('Starting…');
      try { await V2.post('/api/v2/plans/' + encodeURIComponent(plan.id) + '/run', { only: [r.goal_id] }); V2.go('/site/run'); }
      catch (e) { again.disabled = false; again.textContent = t('Run this goal again'); }
    };
    const cp = V2.$('#grCopy', main);
    if (cp) cp.onclick = async () => { try { await navigator.clipboard.writeText(r.command); V2.toast(t('Command copied.'), 'ok'); } catch (e) { V2.toast(t('Select the command and copy it.')); } };

    const [rd, file] = await Promise.all([run.tool === 'elbencho' ? goalRounds(run, r) : Promise.resolve({ source: 'fio', rounds: [], whys: [] }), goalFile(r)]);
    if (!main.isConnected || !V2.$('#grRounds', main)) return;
    /* rounds: settings in words; the short label ("t=64 qd=4 b=1m") only in Advanced mode */
    const roundText = (q) => (q.cfg ? cfgText(q.cfg) : V2.roundLabel(q.label)) || '–';
    const box = V2.$('#grRounds', main);
    if (rd.rounds.length) {
      const steady = (q) => same(q.cfg, r.settings) && (q.status || 'done') === 'done';
      V2.set(box, h`<div class="rs-chart">${barChart(rd.rounds.map((q) => ({ label: t('#{0}', q.n), value: q.value, cls: q.status && q.status !== 'done' ? 'bad' : steady(q) ? 'run' : 'muted',
          title: `${t('Round {0}', q.n)} · ${roundText(q)} · ${fmtV(r.area, q.value, u)}` })), r.target, f, { label: t('Each tuning round of {0}', gname(r)) })}</div>
        <div class="rs-legend"><span><span class="rs-sw" style="background:var(--cyan)"></span> ${t('rounds with the best settings (the steady figure is their middle)')}</span>
          <span><span class="rs-sw" style="background:#3B4A62"></span> ${t('rounds that tried other settings')}</span></div>
        <details style="margin-top:10px"><summary>${t('Table of rounds')}</summary><div style="overflow-x:auto"><table><thead><tr><th>${t('Round')}</th><th>${t('Settings')}</th>
          <th class="rs-num">${/iops/.test(r.area) ? 'IOPS' : u + '/s'}</th><th class="rs-num">${t('Latency average')}</th><th class="rs-num">p99</th><th class="rs-num">${t('Machine CPU')}</th><th>${t('Status')}</th></tr></thead><tbody>
          ${rd.rounds.map((q) => h`<tr class="${[steady(q) ? 'rs-steady' : '', q.kind === 'baseline' ? 'rd-base' : ''].join(' ')}"><td>${q.n}</td><td>${roundText(q)}${V2.roundMarks(q)}${q.label ? h`<div class="small muted mono adv-only">${q.label}</div>` : ''}</td><td class="rs-num">${fmtV(r.area, q.value, u)}</td>
            <td class="rs-num">${q.lat ? V2.fmt.lat(q.lat.avg) : '–'}</td><td class="rs-num">${q.lat ? V2.fmt.lat(q.lat.p99) : '–'}</td>
            <td class="rs-num">${q.cpu ? Object.entries(q.cpu).map(([k, v]) => `${k} ${v}%`).join(', ') : '–'}</td><td>${steady(q) ? t('best settings') : t(q.status || 'done')}</td></tr>`)}
        </tbody></table></div>${V2.roundLegend()}</details>
        ${rd.source === 'files' ? h`<p class="small muted">${t('Rebuilt from the round result files. Machine CPU per round is only kept for the tuner\'s latest run.')}</p>` : ''}`);
    } else {
      V2.set(box, h`<p class="muted" style="margin:0">${run.tool === 'fio'
        ? (isFio(r) ? t('fio runs each goal once with fixed settings, so there are no tuning rounds. The figure is the fio result summed over the machines.')
          : t('fio runs each goal 3 times with the same fixed settings, so there are no tuning rounds. Each run\'s figure is the fio result summed over the machines; the goal\'s figure is the median of the runs.'))
        : run.tool === 'vperfcheck' ? t('vperfcheck runs VAST\'s standard profile once for each goal, so there are no tuning rounds. The figure is the total of all machines, as vperfcheck reports it.')
        : r.status === 'done' ? (r.rounds == null ? t('The single rounds of this run are no longer kept (they are in the results folder only until the logs are cleaned up). The plan record keeps the summary above.') : V2.plural(r.rounds, 'The single rounds of this run are no longer kept (they are in the results folder only until the logs are cleaned up). The plan record keeps the summary above: {0} round was run.', 'The single rounds of this run are no longer kept (they are in the results folder only until the logs are cleaned up). The plan record keeps the summary above: {0} rounds were run.'))
          : t('No rounds were run for this goal.')}</p>`);
    }
    /* why lines */
    const why = V2.$('#grWhy', main);
    V2.set(why, rd.whys.length ? h`<div class="rs-why">${rd.whys.map((w) => h`<div class="why"><b>${t('After round {0}:', w.n)}</b> ${V2.tmsg(w.msg)}</div>`)}</div>
        <p class="small muted">${t('A setting is kept only when it gives at least 3% more; smaller gains are not worth the extra load.')}</p>`
      : h`<p style="margin:0" class="muted">${run.tool === 'fio' ? t('fio does not tune, so there are no reasons to show.')
        : run.tool === 'vperfcheck' ? t('vperfcheck does not tune, so there are no reasons to show.')
        : t('The tuner keeps its reasons only for its latest run. Run the goal again to see them here.')}</p>`);
    /* latency, machines */
    const ff = fileFacts(file, r);
    if (ff.clients.length) V2.set(V2.$('#grClients', main), ff.clients.join(', '));
    const gl = r.lat || null;
    V2.set(V2.$('#grLat', main), gl && gl.avg != null ? h`<div class="rs-gl" style="display:flex;gap:22px;flex-wrap:wrap">
          ${[['avg', t('Average')], ['p50', 'p50'], ['p99', 'p99'], ['p99.9', 'p99.9'], ['max', t('Highest')]].filter(([k]) => gl[k] != null).map(([k, l]) => h`<div><div class="small muted">${l}</div><b style="font-size:18px">${V2.fmt.lat(gl[k])}</b></div>`)}</div>
        <p class="small muted" style="margin:8px 0 0">${t('Each read or write, as elbencho measured it on the machines (--lat --latpercent --latpercent9s 1). The middle of the rounds with the best settings, like the steady figure; p99 means 99 of 100 reads or writes finished at least this fast.')}</p>
        ${ff.lat.length ? h`<details style="margin-top:8px"><summary>${t('elbencho\'s own lines for the best round')}</summary><div class="rs-why mono small">${ff.lat.map((l) => h`<div>${l.client}: ${l.text}</div>`)}</div></details>` : ''}`
      : ff.lat.length ? h`<div class="rs-why">${ff.lat.map((l) => h`<div>${l.client}: ${l.text}</div>`)}</div>`
      : h`<p style="margin:0">${t('Not measured in this run. elbencho reports latency only when latency is switched on for the tuning rounds; fio goals report it.')}</p>`);
    if (ff.per.length > 1) {
      V2.$('#grLat', main).closest('.rs-cols').insertAdjacentHTML('beforeend', h`<section class="tile"><div class="h">${t('Each machine in the best round')}</div>
        ${ff.per.map((q) => h`<div class="row"><span style="flex:1">${q.client}</span><b>${fmtV(r.area, q.value, u)}</b></div>`)}
        <p class="small muted">${t('Machines that differ a lot point to a slow link or a busy machine.')}</p></section>`.s);
    }
  };

  /* ================================================================ Reports ================================================================ */
  V2.route('/site/report', { nav: 'report', site: true, title: 'Reports', render: async (main) => {
    styles();
    const [data, logsD, labels, expectedSaved, tpl] = await Promise.all([loadRuns(), V2.get('/api/logs').catch(() => ({ logs: [] })),
      V2.get('/api/reports/labels').catch(() => ({})), V2.get('/api/reports/expected').catch(() => ({})), V2.get('/api/reports/word-template', { quiet: true }).catch(() => null)]);
    const perf = (logsD.logs || []).filter((l) => l.performance && l.type !== 'report' && l.files.some((f) => f.name.endsWith('.json')));
    const perfIds = new Set(perf.map((l) => l.id));
    const runs = data.all.filter((x) => (x.run.results || []).some((r) => r.status === 'done'));
    /* 2.1.26: Make report on Results ticks the run(s) shown there (vtb.rp.pick, used once) */
    const pickIds = (() => { try { const v = JSON.parse(sessionStorage.getItem('vtb.rp.pick') || 'null'); sessionStorage.removeItem('vtb.rp.pick'); return Array.isArray(v) ? v : null; } catch (e) { return null; } })();
    const latestIds = new Set(pickIds && pickIds.length ? pickIds : latestPerPlan(data.all).map((x) => x.run.run_id));
    /* the result files of a plan run: the best round of each measured goal (and, if asked, every round of the run) */
    const filesOf = (x, every) => {
      const ids = (x.run.results || []).filter((r) => r.status === 'done' && r.run_id && perfIds.has(r.run_id)).map((r) => r.run_id);
      if (every) {
        const lo = stamp(x.run.started), hi = stamp(x.run.finished) || '99999999-999999';
        perf.filter((l) => l.type === 'workbench' && l.id.slice(0, 15) >= lo && l.id.slice(0, 15) <= hi).forEach((l) => ids.push(l.id));
      }
      return [...new Set(ids)];
    };
    /* a plan run with no result files (a fio run, or files removed) goes in by its steady figures (plan_runs) */
    const byFigures = (x) => !filesOf(x, false).length;
    const inPlan = new Set(runs.flatMap((x) => filesOf(x, true)));
    const others = perf.filter((l) => !inPlan.has(l.id) && l.type !== 'workbench');
    const fmts = (localStorage.getItem('vtb.rp.fmt') || 'pptx').split(',');
    const unit = ['MB', 'GB', 'TB'].includes(unitNow()) ? unitNow() : 'GB';

    V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Reports')), title: t('Reports'),
      lead: t('Turn plan results into a PowerPoint deck or a Word document for the customer. Every site gets the same layout.'),
      actions: h`<a class="btn" href="#/site/present">${t('Present on screen')}</a><button class="btn" id="rpGo2">${t('Make report')}</button>` })}
      <div class="grid2">
        <section class="tile" aria-labelledby="rpInH"><h2 id="rpInH" style="margin-bottom:6px">${t('1 · What goes in')}</h2>
          <p class="small muted" style="margin-top:0">${t('Each plan run adds its figure for each goal it measured (for elbencho, the round with the best settings). The newest run of each plan is ticked. When the ticked runs used different test tools, the runbook gives each tool its own part.')}</p>
          <div id="rpRuns">${runs.length ? runs.map((x) => { const res = (x.run.results || []).filter((r) => r.status === 'done'), ids = filesOf(x, false);
            const fio = x.run.tool === 'fio', vpcRun = x.run.tool === 'vperfcheck';
            return h`<label class="rs-pick"><input type="checkbox" data-run="${x.run.run_id}" ${latestIds.has(x.run.run_id) ? 'checked' : ''}>
              <span><b>${planName(x)}</b> ${runPill(x.run.status)} <span class="small muted">${when(x.run.started)}</span>
              <span class="small muted" style="display:block">${V2.plural((x.run.results || []).length, '{1} of {0} goal met', '{1} of {0} goals met', res.filter((r) => r.reached).length)} · ${res.map(gname).join(', ')}</span>
              ${!ids.length ? h`<span class="small muted" style="display:block">${fio ? t('fio run: the report shows its result for each goal, without tuning rounds or round charts.')
                : vpcRun ? t('vperfcheck run: the report shows its result for each goal, without tuning rounds or round charts.') : t('The result files of this run are no longer in the results folder: the report shows its steady figures only.')}</span>` : ''}</span></label>`; })
            : h`<div class="empty">${t('No plan has measured a goal yet.')} <a class="btn sm" href="#/site/plans">${t('Open test plans')}</a></div>`}</div>
          <label class="rs-pick"><input type="checkbox" id="rpEvery"><span>${t('Also add every tuning round of these runs')}<span class="small muted" style="display:block">${t('Many more pages; useful as an appendix for engineers.')}</span></span></label>
          ${others.length ? h`<details style="margin-top:10px"><summary>${t('Other runs ({0}): consoles and vperfcheck', others.length)}</summary>
            ${others.map((l) => h`<label class="rs-pick"><input type="checkbox" data-log="${l.id}"><span><b>${l.label}</b> ${runPill(l.status === 'ok' ? 'done' : l.status)}
              <span class="small muted" style="display:block">${when(l.time || l.mtime)} · ${(l.clients || []).filter(Boolean).join(', ')}</span></span></label>`)}</details>` : ''}
        </section>
        <section class="tile" aria-labelledby="rpFmtH"><h2 id="rpFmtH" style="margin-bottom:10px">${t('2 · Format and labels')}</h2>
          <fieldset style="border:0;padding:0;margin:0 0 12px"><legend class="small muted">${t('Format')}</legend>
            <label class="rs-pick" style="border:0;padding:4px 0"><input type="checkbox" class="rpFmt" value="pptx" ${fmts.includes('pptx') ? 'checked' : ''}><span>${t('PowerPoint, for a meeting')}</span></label>
            <label class="rs-pick" style="border:0;padding:0 0 4px 28px"><input type="checkbox" id="rpRbSlides" ${localStorage.getItem('vtb.rp.rbslides') === '0' ? '' : 'checked'} ${fmts.includes('pptx') ? '' : 'disabled'}><span>${t('Add the runbook slides')}
              <span class="small muted" style="display:block">${t('The step-by-step commands of the best read and write, with their parameter tables: about 10 slides per goal. The Word report always has the whole runbook.')}</span></span></label>
            <label class="rs-pick" style="border:0;padding:4px 0"><input type="checkbox" class="rpFmt" value="docx" ${fmts.includes('docx') ? 'checked' : ''}><span>${t('Word, for a written record')}
              <span class="small muted" style="display:block">${tpl && tpl.exists ? t('Uses your template {0}.', tpl.name || '') : t('Uses the built-in layout (no company template uploaded).')}
              <a href="#/site/settings/run">${t('Change in Site settings')}</a> · <a href="/api/reports/word-template/starter" download>${t('Download a starter template')}</a></span></span></label>
          </fieldset>
          <div class="form">
            <label class="fld">${t('Throughput unit')}<select class="in" id="rpUnit">${['MB', 'GB', 'TB'].map((x) => h`<option value="${x}" ${x === unit ? 'selected' : ''}>${x}/s</option>`)}</select></label>
            <label class="fld">${t('Author')}<input class="in" data-l="author" value="${labels.author || ''}" placeholder="${t('your name')}"></label>
          </div>
          <div class="h" style="margin-top:14px">${t('Network diagram labels')}</div>
          <p class="small muted" style="margin-top:0">${t("The cluster doesn't report switch names, so type them once. Kept with the site. Counts and speeds come from the cluster.")}</p>
          <div class="form">
            <label class="fld">${t('Front-end switches')}<input class="in" data-l="front_switch" value="${labels.front_switch || ''}" placeholder="${t('for example Spectrum 200G')}"></label>
            <label class="fld">${t('Back-end switches')}<input class="in" data-l="back_switch" value="${labels.back_switch || ''}" placeholder="${t('for example Spectrum 200G')}"></label>
            <label class="fld">${t('Storage box (DBox) model')}<input class="in" data-l="dbox_model" value="${labels.dbox_model || ''}" placeholder="${t('for example Ceres 338')}"></label>
          </div>
          <label class="rs-pick" style="border:0;margin-top:10px"><input type="checkbox" id="rpCluster" checked><span>${t('What the cluster served during each run')}
            <span class="small muted" style="display:block">${t('Reads the cluster\'s own throughput and latency for each run from the VMS (read-only). Adds network, data path and cluster performance pages.')}</span></span></label>
          <details id="rpExpBox" style="margin-top:8px"><summary>${t('Expected figures (for "Estimated vs actual")')}</summary>
            <p class="small muted">${t('Filled in from the goals of the runs you tick. Leave a box empty to skip it. Saved for this site.')}</p>
            <div class="form" id="rpExp">
              ${[['read_gbps', 'Read GB/s'], ['write_gbps', 'Write GB/s'], ['read_iops', 'Read IOPS'], ['write_iops', 'Write IOPS'], ['p99_ms', 'P99 latency (ms)']].map(([k, l]) =>
                h`<label class="fld">${t(l)}<input class="in" data-e="${k}" inputmode="decimal"></label>`)}
              <label class="fld" style="grid-column:1/-1">${t('Where the figures come from')}<input class="in" data-e="basis"></label>
            </div></details>
        </section>
      </div>
      <section class="tile" aria-labelledby="rpPrevH"><h2 id="rpPrevH" style="margin-bottom:10px">${t('3 · Outline')}</h2><div id="rpPrev"></div></section>
      <div class="rs-out"><button class="pri" id="rpGo">${t('Make report')}</button><span id="rpMsg" class="muted" role="status"></span></div>
      <div id="rpDone" aria-live="polite"></div>`);

    const picked = () => runs.filter((x) => { const c = V2.$$('[data-run]', main).find((y) => y.dataset.run === x.run.run_id); return !!(c && c.checked); });
    const fmtsNow = () => V2.$$('.rpFmt:checked', main).map((c) => c.value);
    /* expected figures from the goals of the picked runs (the highest target of each kind), else what was saved */
    function fillExpected() {
      const exp = {}, names = [];
      for (const x of picked()) {
        names.push(planName(x));
        for (const r of x.run.results || []) {
          const k = { read_tp: 'read_gbps', write_tp: 'write_gbps', read_iops: 'read_iops', write_iops: 'write_iops' }[r.area];
          if (k && r.target != null) exp[k] = Math.max(exp[k] || 0, +r.target);
        }
      }
      const fromGoals = Object.keys(exp).length > 0;
      if (fromGoals) { const pn = [...new Set(names)]; exp.basis = V2.plural(pn.length, 'Goals of the test plan: {1}', 'Goals of the test plans: {1}', pn.join(', ')); }
      for (const i of V2.$$('[data-e]', main)) {
        const k = i.dataset.e;
        i.value = fromGoals ? (k === 'p99_ms' ? (expectedSaved.p99_ms != null ? expectedSaved.p99_ms : '') : (exp[k] != null ? exp[k] : ''))
          : (expectedSaved[k] != null ? expectedSaved[k] : '');
      }
    }
    function outline() {
      const xs = picked(), res = xs.flatMap((x) => (x.run.results || []).filter((r) => r.status === 'done'));
      const met = res.filter((r) => r.reached).length;
      const n = runIds().length, np = planRunIds().length, f = fmtsNow();
      V2.$('#rpGo', main).disabled = V2.$('#rpGo2', main).disabled = !(n + np) || !f.length;
      V2.set(V2.$('#rpMsg', main), !f.length ? t('Pick PowerPoint, Word or both.') : !(n + np) ? t('Tick at least one run.')
        : [n ? V2.plural(n, '{0} result file goes in.', '{0} result files go in.') : '', np ? V2.plural(np, '{0} run goes in by its result figures.', '{0} runs go in by their result figures.') : ''].filter(Boolean).join(' '));
      V2.set(V2.$('#rpPrev', main), xs.length ? h`<ol style="margin:0;padding-left:20px;display:flex;flex-direction:column;gap:6px">
          <li><b>${(V2.site && V2.site.name) || ''}</b> · ${t('title, test period and author')}</li>
          <li>${V2.plural(res.length, 'Summary: {1} of {0} goal met', 'Summary: {1} of {0} goals met', met)}</li>
          <li>${t('Test setup: cluster, machines, network')}${V2.$('#rpCluster', main).checked ? ' · ' + t('with the cluster\'s own figures') : ''}</li>
          ${res.map((r) => h`<li>${t('{0}: {1} of {2}', gname(r), fmtV(r.area, r.value, V2.$('#rpUnit', main).value), fmtV(r.area, r.target, V2.$('#rpUnit', main).value))} ${statePill(r)}${notConfirmedPill(r)}</li>`)}
          <li>${t('Estimated vs actual, commands used (appendix)')}</li>
          ${planRunIds().length ? h`<li>${rbWhere()}</li>` : ''}</ol>
          <p class="small muted">${t('This outline is a guide; the exact pages depend on what the cluster reports. The report shows the best round of each goal; the steady figures are the ones listed here.')}</p>`
        : h`<p class="muted" style="margin:0">${t('Tick at least one plan run above.')}</p>`);
    }
    const runIds = () => {
      const every = V2.$('#rpEvery', main).checked;
      return [...new Set([...picked().filter((x) => !byFigures(x)).flatMap((x) => filesOf(x, every)), ...V2.$$('[data-log]:checked', main).map((c) => c.dataset.log)])];
    };
    const planRunIds = () => picked().filter(byFigures).map((x) => x.run.run_id);
    /* 2.1.21: where the runbook goes: Word always, the slides when ticked */
    const rbSlides = () => fmtsNow().includes('pptx') && V2.$('#rpRbSlides', main).checked;
    const rbWhere = () => {
      const f = fmtsNow();
      return f.includes('docx') && rbSlides() ? t('Runbook of the best read and write: in Word and in the slides')
        : f.includes('docx') ? t('Runbook of the best read and write: in Word') : rbSlides() ? t('Runbook of the best read and write: in the slides')
          : t('Runbook: not in the slides (unticked); one slide says where to find it');
    };
    main.addEventListener('change', (e) => {
      if (e.target.matches('[data-run]')) fillExpected();
      if (e.target.matches('.rpFmt')) {
        localStorage.setItem('vtb.rp.fmt', fmtsNow().join(','));
        V2.$('#rpRbSlides', main).disabled = !fmtsNow().includes('pptx');
      }
      if (e.target.matches('#rpRbSlides')) localStorage.setItem('vtb.rp.rbslides', e.target.checked ? '1' : '0');
      if (e.target.matches('[data-run],[data-log],#rpEvery,.rpFmt,#rpUnit,#rpCluster,#rpRbSlides')) outline();
    });
    fillExpected(); outline();

    async function make(btn) {
      const ids = runIds(), planRuns = planRunIds(), f = fmtsNow();
      if (!(ids.length + planRuns.length) || !f.length) return;
      const btns = [V2.$('#rpGo', main), V2.$('#rpGo2', main)];
      btns.forEach((b) => { b.disabled = true; }); btn.textContent = t('Making the report…');
      V2.set(V2.$('#rpMsg', main), t('Building the report: reading cluster figures from the VMS, drawing charts and tables. This can take a minute.'));
      V2.set(V2.$('#rpDone', main), '');
      try {
        const expected = Object.fromEntries(V2.$$('[data-e]', main).map((i) => [i.dataset.e, i.value.trim()]));
        const labs = Object.fromEntries(V2.$$('[data-l]', main).map((i) => [i.dataset.l, i.value.trim()]));
        const r = await V2.post('/api/reports/performance', { runs: ids, plan_runs: planRuns, unit: V2.$('#rpUnit', main).value, expected, labels: labs,
          cluster_metrics: V2.$('#rpCluster', main).checked, formats: f, runbook_slides: rbSlides() });
        V2.set(V2.$('#rpDone', main), h`<section class="tile" style="border-color:var(--green)"><h2>${t('Report ready')}</h2>
          <p class="small muted">${[r.slides ? V2.plural(r.slides, 'PowerPoint, {0} slide', 'PowerPoint, {0} slides') : '', r.word_template ? (r.word_template === 'uploaded' ? t('Word, in your template') : t('Word, built-in layout')) : '',
            V2.$('#rpCluster', main).checked ? V2.plural(r.cluster_runs || 0, 'cluster figures for {0} run', 'cluster figures for {0} runs') : ''].filter(Boolean).join(' · ')}</p>
          <div class="rs-out">${(r.files || []).map((fl) => h`<a class="btn" href="/api/results/${encodeURIComponent(fl)}" download>${fl.endsWith('.docx') ? t('Download Word') : t('Download PowerPoint')}</a>`)}
            <a class="btn" href="#/site/logs">${t('See it in Logs')}</a><a class="btn" href="#/site/present">${t('Present on screen')}</a></div>
          <p class="small muted mono adv-only">${(r.files || []).join(' · ')}</p></section>`);
        V2.set(V2.$('#rpMsg', main), '');
        V2.toast(t('Report ready.'), 'ok');
      } catch (e) {
        V2.set(V2.$('#rpMsg', main), '');
        V2.set(V2.$('#rpDone', main), h`<div class="why" style="border-left-color:var(--red)">${V2.errorHtml(e.raw || e.message)}</div>`);
      } finally {
        btns.forEach((b) => { b.disabled = false; }); btn.textContent = t('Make report'); outline();
      }
    }
    V2.$('#rpGo', main).onclick = (e) => make(e.currentTarget);
    V2.$('#rpGo2', main).onclick = (e) => make(e.currentTarget);
  } });

  /* ================================================================ Presenter view ================================================================ */
  V2.route('/site/present', { nav: 'report', site: true, title: 'Presenter view', render: async (main) => {
    styles();
    const data = await loadRuns();
    const latest = latestPerPlan(data.all);
    let which = sessionStorage.getItem('vtb.pv.plan') || '';
    if (which && !latest.some((x) => x.run.plan_id === which)) which = '';
    /* the machines each goal ran on, from the result file of its best round (the plan may have changed or gone since) */
    const fileClients = {};
    await Promise.all(latest.flatMap((x) => x.run.results || []).filter((r) => r.status === 'done' && r.run_id).slice(0, 24).map(async (r) => {
      const f = await goalFile(r);
      if (f) fileClients[r.run_id] = (f.workbench && f.workbench.clients) || (f.clients || []).map((c) => c.client).filter(Boolean);
    }));
    let idx = 0;
    const wrap = document.createElement('div');
    wrap.className = 'vp-present'; wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', t('Presenter view'));
    main.appendChild(wrap);
    V2.onLeave(() => { wrap.remove(); if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {}); });

    function slides() {
      const xs = latest.filter((x) => !which || x.run.plan_id === which);
      const res = xs.flatMap((x) => (x.run.results || []).map((r) => ({ x, r })));
      const done = res.filter((p) => p.r.status === 'done'), met = done.filter((p) => p.r.reached);
      const notRun = res.filter((p) => p.r.status !== 'done');
      const site = (V2.site && V2.site.name) || '';
      if (!done.length) return [h`<div class="vp-empty"><h2>${t('Nothing to present yet')}</h2><p>${t('When a test plan has measured its goals, this view shows them as large, simple pages for the customer.')}</p>
        <p><a class="vp-btn vp-dark" href="#/site/plans">${t('Open test plans')}</a></p></div>`];
      const starts = xs.map((x) => ms(x.run.started)).filter(Boolean), ends = xs.map((x) => ms(x.run.finished) || ms(x.run.started)).filter(Boolean);
      const period = starts.length ? (day(Math.min(...starts)) === day(Math.max(...ends)) ? day(Math.min(...starts)) : t('{0} to {1}', day(Math.min(...starts)), day(Math.max(...ends)))) : '';
      const clients = [...new Set([...xs.flatMap((x) => (x.plan && x.plan.settings && x.plan.settings.clients) || []), ...done.flatMap((p) => fileClients[p.r.run_id] || [])])];
      const protos = [...new Set(done.map((p) => V2.protoLabel(p.r.protocol)))];
      const bestOf = (area) => done.filter((p) => p.r.area === area).sort((a, b) => b.r.value - a.r.value)[0];
      const cards = ['read_tp', 'write_tp', 'read_iops', 'write_iops'].map(bestOf).filter(Boolean).slice(0, 2);
      const head = met.length === done.length ? V2.plural(done.length, 'The cluster met the goal tested.', 'The cluster met every goal tested ({0} of {0}).') : V2.plural(done.length, 'The cluster met {1} of the {0} goal tested.', 'The cluster met {1} of the {0} goals tested.', met.length);
      const out = [];
      scales = barScales(done.map((p) => p.r));
      out.push(h`<div class="vp-kick">${site} · ${period}</div><h1>${head}</h1>
        <p class="vp-lead">${clients.length ? V2.plural(clients.length, 'We tested from {0} machine over {1}. Each result is the steady middle of the rounds with the best settings, measured against the agreed goals.', 'We tested from {0} machines over {1}. Each result is the steady middle of the rounds with the best settings, measured against the agreed goals.', protos.join(', ')) : t('We tested over {0}. Each result is the steady middle of the rounds with the best settings, measured against the agreed goals.', protos.join(', '))}</p>
        <div class="vp-cards"><div class="vp-card"><b class="${met.length === done.length ? 'vp-ok' : 'vp-miss'}">${t('{0} of {1}', met.length, done.length)}</b><span>${t('goals met')}</span></div>
          ${cards.map((p) => h`<div class="vp-card"><b>${V2.value(p.r.area, p.r.value)}</b><span>${t('{0}, {1}% of the goal', gname(p.r), V2.fmt.num(pct(p.r.value, p.r.target), 0))}</span></div>`)}
          ${notRun.length ? h`<div class="vp-card"><b class="vp-miss">${notRun.length}</b><span>${t('goals still to run')}</span></div>` : ''}</div>`);
      out.push(h`<h2>${t('Results against goals')}</h2><div class="vp-note">${t('Black mark = goal')}</div>
        ${xs.map((x) => { const rs = (x.run.results || []).filter((r) => r.status === 'done');
          return h`<div class="vp-note" style="font-weight:600;text-transform:uppercase;letter-spacing:.05em;padding-top:14px">${planName(x)}</div>
          ${['tp', 'iops'].map((k) => { const g = rs.filter((r) => kindOf(r.area) === k); return g.length ? h`${g.map((r) => goalBar(r))}${barAxis(k)}` : ''; })}`; })}`);
      for (const p of done) {
        const r = p.r;
        out.push(h`<div class="vp-kick">${planName(p.x)} · ${V2.protoLabel(r.protocol)}</div><h1>${gname(r)}</h1>
          <div class="vp-huge ${r.reached ? 'vp-ok' : 'vp-miss'}">${V2.value(r.area, r.value)}</div>
          <p class="vp-lead">${t('Goal: {0}.', V2.value(r.area, r.target))} ${verdict(r)}</p>
          ${goalBar(r)}
          <ul class="vp-list">
            ${!isFio(r) && !confirmed(r) ? h`<li>${t('This figure is not confirmed yet: the best settings did not run often enough to show it repeats.')}</li>` : ''}
            ${confirmed(r) && r.steady_rounds >= 2 ? h`<li>${V2.plural(r.steady_rounds, 'The steady middle of {0} round; it varied by {1}%.', 'The steady middle of {0} rounds; they varied by {1}%.', V2.fmt.num(r.spread_pct || 0, 1))}</li>` : ''}
            ${!r.reached && r.limit ? h`<li>${limitText(r.limit)}</li>` : ''}
            <li>${t('Measured with {0} for {1}.', p.x.run.tool, V2.fmt.mins(r.minutes))}</li>
          </ul>`);
      }
      const short = done.filter((p) => !p.r.reached);
      out.push(h`<h2>${t('How we tested')}</h2><ul class="vp-list">
          <li>${V2.plural(clients.length || '–', '{0} test machine: {1}.', '{0} test machines: {1}.', clients.join(', ') || '–')}</li>
          <li>${t('Protocols: {0}. Tools: {1}.', protos.join(', '), [...new Set(xs.map((x) => x.run.tool))].join(', '))}</li>
          <li>${t('Each goal is tuned in rounds; the figure reported is the middle of the rounds with the best settings, not the single best round.')}</li>
          <li>${t('Anyone can repeat it: the report lists every setting and command.')}</li></ul>
        ${short.length ? h`<h2 style="margin-top:28px">${t('Why goals fell short')}</h2><ul class="vp-list">${short.map((p) => h`<li><b>${t('{0}:', gname(p.r))}</b> ${p.r.limit ? limitText(p.r.limit) : verdict(p.r)}</li>`)}</ul>` : ''}`);
      return out;
    }
    /* Every bar of one unit shares one scale, so equal values line up and a bigger goal always sits further right:
       throughput (GB/s) and IOPS each get their own, from 0 to a round number above the largest value or goal. */
    let scales = {};
    function kindOf(area) { return /iops/.test(area) ? 'iops' : 'tp'; }
    function niceMax(v) {
      if (!(v > 0)) return 1;
      const p = Math.pow(10, Math.floor(Math.log10(v)));
      return [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * p).find((m) => m >= v);
    }
    function barScales(rs) {
      const out = {};
      for (const r of rs) { const k = kindOf(r.area); out[k] = Math.max(out[k] || 0, r.value || 0, r.target || 0); }
      for (const k of Object.keys(out)) out[k] = niceMax(out[k] * 1.05);
      return out;
    }
    /* light tick labels under the bars of one unit: 0, a quarter, half, three quarters and the top of the scale */
    function barAxis(k) {
      const max = scales[k]; if (!max) return '';
      const area = k === 'iops' ? 'read_iops' : 'read_tp';
      return h`<div class="vp-g vp-axis" aria-hidden="true"><span class="vp-lbl"></span><span class="vp-x">${[0, 0.25, 0.5, 0.75, 1].map((f) =>
        h`<span style="left:${(f * 100).toFixed(1)}%">${f ? V2.value(area, max * f) : '0'}</span>`)}</span><span class="vp-v"></span></div>`;
    }
    function goalBar(r) {
      const max = scales[kindOf(r.area)] || Math.max(r.value || 0, r.target || 0) * 1.15 || 1;
      return h`<div class="vp-g"><span class="vp-lbl">${gname(r)}</span>
        <span class="vp-t" role="img" aria-label="${t('{0} of {1}', V2.value(r.area, r.value), V2.value(r.area, r.target))}"><i class="${r.reached ? '' : 'miss'}" style="width:${Math.min(100, (r.value || 0) / max * 100).toFixed(1)}%"></i>
          ${r.target ? h`<span class="vp-m" style="left:${(r.target / max * 100).toFixed(1)}%"></span>` : ''}</span>
        <span class="vp-v">${t('{0} of {1}', V2.value(r.area, r.value), V2.value(r.area, r.target))}</span></div>`;
    }
    function draw() {
      const all = slides();
      idx = Math.max(0, Math.min(idx, all.length - 1));
      V2.set(wrap, h`<div class="vp-bar">
          <a href="#/site/report">‹ ${t('Back to app')}</a>
          <span class="vp-note">${t('Presenter view')} · ${t('use the left and right arrow keys')}</span>
          <div class="sp">
            <label class="vp-note">${t('Shown')} <select class="vp-btn" id="pvPlan" aria-label="${t('Plans shown')}"><option value="">${t('All plans ({0})', latest.length)}</option>
              ${latest.map((x) => h`<option value="${x.run.plan_id}" ${which === x.run.plan_id ? 'selected' : ''}>${planName(x)}</option>`)}</select></label>
            <button class="vp-btn" id="pvPrev" ${idx === 0 ? 'disabled' : ''}>‹ ${t('Previous')}</button>
            <span class="vp-note" aria-live="polite">${t('{0} of {1}', idx + 1, all.length)}</span>
            <button class="vp-btn" id="pvNext" ${idx >= all.length - 1 ? 'disabled' : ''}>${t('Next')} ›</button>
            <button class="vp-btn vp-dark" id="pvFull">${t('Present full screen')}</button>
          </div></div>
        <section class="vp-slide" aria-roledescription="${t('slide')}" aria-label="${t('{0} of {1}', idx + 1, all.length)}">${all[idx]}</section>`);
      V2.$('#pvPlan', wrap).onchange = (e) => { which = e.target.value; sessionStorage.setItem('vtb.pv.plan', which); idx = 0; count = draw(); };
      V2.$('#pvPrev', wrap).onclick = () => move(-1);
      V2.$('#pvNext', wrap).onclick = () => move(1);
      V2.$('#pvFull', wrap).onclick = () => {
        if (document.fullscreenElement) { document.exitFullscreen && document.exitFullscreen(); return; }
        if (wrap.requestFullscreen) wrap.requestFullscreen().catch(() => V2.toast(t('This browser did not allow full screen. Press F11 instead.')));
        else V2.toast(t('This browser did not allow full screen. Press F11 instead.'));
      };
      return all.length;
    }
    let count = 1;
    function move(d) { const n = idx + d; if (n < 0 || n >= count) return; idx = n; count = draw(); const nb = V2.$(d > 0 ? '#pvNext' : '#pvPrev', wrap); if (nb && !nb.disabled) nb.focus(); }
    const onKey = (e) => {
      if (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
      if (['ArrowRight', 'PageDown'].includes(e.key)) { e.preventDefault(); move(1); }
      else if (['ArrowLeft', 'PageUp'].includes(e.key)) { e.preventDefault(); move(-1); }
      else if (e.key === 'Home') { e.preventDefault(); idx = 0; count = draw(); }
      else if (e.key === 'End') { e.preventDefault(); idx = count - 1; count = draw(); }
    };
    document.addEventListener('keydown', onKey);
    V2.onLeave(() => document.removeEventListener('keydown', onKey));
    count = draw();
    /* the main area keeps a plain heading for screen readers and the smoke test; the wrapper covers it */
    main.insertAdjacentHTML('afterbegin', h`<h1 class="skip">${t('Presenter view')}</h1>`.s);
  } });
})();
