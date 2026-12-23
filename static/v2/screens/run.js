/* VAST Test Bench v2: running a plan. Routes: /site/run (live view of the plan run with the tuner's reasons),
   /site/preflight (environment check), /site/vperfcheck (VAST's health check). */
(function () {
  'use strict';
  const t = V2.t, h = V2.html, $ = V2.$, $$ = V2.$$;
  const PROTO_KEYS = ['nfs3', 'nfs4', 's3'];

  /* ---------- shared helpers ---------- */
  function on(el, type, fn) { el.addEventListener(type, fn); V2.onLeave(() => el.removeEventListener(type, fn)); }
  async function busy(btn, fn) {
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    try { return await fn(); } catch (e) { if (!e.status) V2.toast(e.message || String(e), 'bad'); return undefined; }
    finally { if (btn && btn.isConnected) { btn.disabled = false; btn.removeAttribute('aria-busy'); } }
  }
  /* Repeat fn every ms until it returns false or the screen changes. */
  function repeat(ms, fn) {
    let stop = false, timer = null;
    const tick = async () => { if (stop) return; let more = true; try { more = (await fn()) !== false; } catch (e) { /* try again */ } if (!stop && more) timer = setTimeout(tick, ms); };
    tick(); V2.onLeave(() => { stop = true; clearTimeout(timer); });
  }
  const isoMs = (s) => { if (!s) return NaN; return Date.parse(String(s).replace(/([+-]\d\d)(\d\d)$/, '$1:$2')); };
  const clock = (sec) => { sec = Math.max(0, Math.round(sec)); return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0'); };
  const timeOf = (ts) => new Date(ts * 1000).toLocaleTimeString(V2.locale());
  const metricOf = (area) => (/iops/.test(area || '') ? 'iops' : 'bw');
  const fmtMetric = (m, v) => (m === 'iops' ? V2.fmt.iops(v) : V2.fmt.gbs(v));
  const STATUS_PILL = { running: 'run', done: 'ok', ok: 'ok', warn: 'warn', failed: 'bad', stopped: 'warn', skipped: '', pending: '' };
  const STATUS_TEXT = { running: 'running', done: 'finished', ok: 'passed', warn: 'passed with warnings', failed: 'failed', stopped: 'stopped', skipped: 'skipped', pending: 'waiting' };
  const pill = (st) => h`<span class="pill ${STATUS_PILL[st] || ''}">${t(STATUS_TEXT[st] || st || '')}</span>`;
  const goalPill = (r) => {
    if (r.status === 'running') return h`<span class="pill run">${t('running')}</span>`;
    if (r.status === 'done') return r.reached ? (r.consistent === false ? h`<span class="pill warn" title="${t('The steady figure meets the goal, but its rounds varied more than 10 %.')}">${t('met, not consistent')}</span>` : h`<span class="pill ok">${t('met')}</span>`) : h`<span class="pill warn">${t('missed')}</span>`;
    if (r.status === 'failed') return h`<span class="pill bad">${t('failed')}</span>`;
    if (r.status === 'pending') return h`<span class="pill">${t('waiting')}</span>`;
    return h`<span class="pill">${t('not measured')}</span>`;
  };
  const goalLabel = (r) => V2.goalName(r) || V2.protoLabel(r.protocol);
  const goalLink = (run, r) => '#/site/goal/' + encodeURIComponent(run.plan_id) + '/' + encodeURIComponent(run.run_id) + '/' + encodeURIComponent(r.goal_id);

  /* The workbench settings that run a plan's elbencho goals (as app/plans.py workbench_settings does). */
  function wbSettings(plan) {
    const s = plan.settings || {};
    const raw = { clients: s.clients || [], round_seconds: s.round_seconds || 60, cooldown: s.cooldown || {}, protocols: {},
      targets: { read_tp: { on: false, value: null }, write_tp: { on: false, value: null }, read_iops: { on: false, value: null }, write_iops: { on: false, value: null } } };
    PROTO_KEYS.forEach((p) => {
      const gs = (plan.goals || []).filter((g) => g.protocol === p);
      const c = { enabled: gs.length > 0 && !(plan.tool === 'fio' && p === 's3') };
      if (p !== 's3') ['path', 'read_ahead_kb', 'nconnect', 'spread'].forEach((k) => { if ((s[p] || {})[k] !== undefined) c[k] = s[p][k]; });
      else c.bucket = (s.s3 || {}).bucket || '';
      c.goals = {}; gs.forEach((g) => { c.goals[g.area] = { target: g.target, minutes: g.minutes }; });
      raw.protocols[p] = c;
    });
    return raw;
  }
  /* What an earlier test left on the machines, and the button that puts them back. */
  function leftoverHtml(wb) {
    if (!wb || !wb.leftover) return '';
    const by = {};
    (wb.ledger || []).forEach((e) => {
      const what = e.kind === 'mount' ? t('mount {0}', e.path) : e.kind === 'dataset' ? t('test data in {0}', e.path) : e.kind === 'service' ? t('elbencho service on port {0}', e.port)
        : e.kind === 'read_ahead' ? t('read-ahead of {0} (was {1} KB)', e.path, e.original) : e.kind === 'mkdir' ? t('folder {0}', e.path) : e.kind;
      (by[e.client] = by[e.client] || []).push(what);
    });
    return h`<div class="tile" style="border-color:var(--amber)" role="alert"><h2>${t('The last test left changes on the machines')}</h2>
      <ul class="small">${Object.entries(by).map(([c, l]) => h`<li><b>${c}</b>: ${l.join(', ')}</li>`)}</ul>
      <p class="small muted">${t('This happens when the app stopped in the middle of a test. Open the consoles of these machines, then put them back. A new test can start only after this.')}</p>
      <button class="pri" data-act="restore">${t('Put the machines back')}</button> <a class="btn" href="#/site/machines">${t('Open consoles')}</a></div>`;
  }
  async function restore(btn) {
    await busy(btn, async () => { await V2.post('/api/workbench/restore'); V2.toast(t('Putting the machines back - the log shows each step.'), 'ok'); });
  }

  /* Live chart: clients (elbencho live numbers) and cluster (VMS), round markers, the goal as a dashed line. */
  function chartSvg(points, rounds, metric, target, width) {
    const pts = points.filter((p) => p[metric] != null);
    const rs = rounds.filter((r) => metricOf(r.area) === metric);
    if (!pts.length && !rs.length) return h`<div class="empty small">${t('The chart starts with the first tuning round.')}</div>`;
    const W = Math.max(320, width || 760), H = 220, m = { l: 56, r: 12, t: 16, b: 24 };
    const ts = pts.map((p) => p.t).concat(rs.flatMap((r) => [r.start, r.end || Date.now() / 1000]));
    const t0 = Math.min(...ts), t1 = Math.max(...ts, t0 + 30);
    const ymax = Math.max(1e-9, ...pts.map((p) => p[metric]), ...rs.map((r) => r.value || 0), target || 0) * 1.12;
    const x = (v) => m.l + ((v - t0) / (t1 - t0)) * (W - m.l - m.r);
    const y = (v) => H - m.b - (v / ymax) * (H - m.t - m.b);
    const line = (src, gap) => {
      let d = '', prev = null;
      pts.filter((p) => p.src === src).sort((a, b) => a.t - b.t).forEach((p) => { d += (!prev || p.t - prev.t > gap ? 'M' : 'L') + x(p.t).toFixed(1) + ',' + y(p[metric]).toFixed(1); prev = p; });
      return d;
    };
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * ymax / 1.12);
    const lab = (v) => (metric === 'iops' ? (v >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : v >= 1e3 ? Math.round(v / 1e3) + 'k' : Math.round(v)) : (+v).toFixed(v < 10 ? 1 : 0));
    const last = (src) => { const l = pts.filter((p) => p.src === src); return l.length ? l[l.length - 1][metric] : null; };
    const desc = t('Clients now {0}, cluster now {1}', fmtMetric(metric, last('client')), fmtMetric(metric, last('cluster'))) + (target ? ', ' + t('goal {0}', fmtMetric(metric, target)) : '');
    return h`<svg width="100%" viewBox="0 0 ${W} ${H}" role="img" aria-label="${desc}" style="display:block">
      ${ticks.map((v) => h`<line x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}" stroke="#222B39"/><text x="${m.l - 6}" y="${y(v) + 4}" text-anchor="end" fill="#9AA4B5" font-size="11">${lab(v)}</text>`)}
      <text x="4" y="12" fill="#9AA4B5" font-size="11">${metric === 'iops' ? 'IOPS' : 'GB/s'}</text>
      ${rs.map((r) => h`<line x1="${x(r.start)}" x2="${x(r.start)}" y1="${m.t}" y2="${H - m.b}" stroke="#2F3B4F" stroke-dasharray="2 3"/>`)}
      ${target ? h`<line x1="${m.l}" x2="${W - m.r}" y1="${y(target)}" y2="${y(target)}" stroke="#FB923C" stroke-dasharray="6 4"/><text x="${W - m.r - 4}" y="${y(target) - 5}" text-anchor="end" fill="#FDBA74" font-size="11">${t('goal')} ${lab(target)}</text>` : ''}
      <path d="${line('cluster', 35)}" fill="none" stroke="#FBBF24" stroke-width="1.5"/>
      <path d="${line('client', 6)}" fill="none" stroke="#38BDF8" stroke-width="2"/>
      ${rs.filter((r) => r.value != null).map((r) => h`<circle cx="${x((r.start + (r.end || r.start)) / 2)}" cy="${y(r.value)}" r="4" fill="#34D399"><title>${t('Round {0}: {1}', r.n, fmtMetric(metric, r.value))}</title></circle>`)}
      <text x="${m.l}" y="${H - 6}" fill="#9AA4B5" font-size="11">${timeOf(t0)}</text><text x="${W - m.r}" y="${H - 6}" text-anchor="end" fill="#9AA4B5" font-size="11">${timeOf(t1)}</text></svg>
      <div class="small muted"><span style="color:#38BDF8">━</span> ${t('machines (elbencho)')} · <span style="color:#FBBF24">━</span> ${t('cluster (VMS)')} · <span style="color:#34D399">●</span> ${t('round average')}${target ? h` · <span style="color:#FB923C">╌</span> ${t('goal')}` : ''}</div>`;
  }

  /* Read-only view of a machine's console (the same session as on the Consoles screen). */
  function consoleViewer(box) {
    let term = null, fit = null, ws = null, sid = null;
    const close = () => { try { if (ws) ws.close(); } catch (e) { /* closed */ } ws = null; };
    V2.onLeave(() => { close(); if (term) term.dispose(); });
    return async function attach(newSid) {
      if (!newSid || typeof window.Terminal === 'undefined') return;
      const el = $('.term', box);
      if (!term) {
        term = new window.Terminal({ fontSize: 12, fontFamily: 'ui-monospace, Menlo, monospace', scrollback: 5000, rows: 22, disableStdin: true, theme: { background: '#000000' } });
        if (window.FitAddon) { fit = new window.FitAddon.FitAddon(); term.loadAddon(fit); }
        term.open(el);
      }
      try { if (fit) fit.fit(); } catch (e) { /* hidden */ }
      if (sid === newSid && ws && ws.readyState <= 1) return;
      close(); sid = newSid;
      const proto = location.protocol === 'https:' ? 'wss' : 'ws';
      const s = new WebSocket(proto + '://' + location.host + '/ws/terminal/' + encodeURIComponent(sid) + '?cols=' + term.cols + '&rows=' + term.rows);
      ws = s;
      s.onmessage = (m) => { if (ws !== s) return; let msg; try { msg = JSON.parse(m.data); } catch (e) { return; } if (msg.type === 'replay') { term.reset(); term.write(msg.data); } else if (msg.type === 'output') term.write(msg.data); };
    };
  }

  /* ---------- /site/run ---------- */
  V2.route('/site/run', { nav: 'plans', site: true, title: 'Live run', render: async (main) => {
    const st = { seq: 0, sseq: 0, events: [], points: [], run: null, wb: null, sessions: [], lastFull: 0, logLast: 0 };
    V2.set(main, h`<div id="rhead"></div><div id="rleft" class="stack"></div><div id="rbody" class="stack"></div>
      <details class="tile" id="rwhy-box" open><summary class="h" style="cursor:pointer">${t('Why the tuner did what it did')}</summary>
        <p class="small muted" style="margin:6px 0 10px">${t('Each tuning step comes with its reason, so you can explain the result to the customer.')}</p><div id="rwhy" style="display:flex;flex-direction:column;gap:6px"></div></details>
      <details class="tile" id="rrounds-box"><summary class="h" style="cursor:pointer">${t('Rounds')} <span id="rnrounds" class="muted"></span></summary><div class="adv-only" style="margin:8px 0">${V2.cmdAllButtons()}</div><div id="rrounds" style="overflow:auto"></div></details>
      <details class="tile" id="rlog-box"><summary class="h" style="cursor:pointer">${t('Full log')}
        <span style="float:right;text-transform:none;letter-spacing:0"><button class="btn sm" type="button" id="rlogCopy">${t('Copy')}</button>
          <button class="btn sm" type="button" id="rlogTxt">${t('Export to .txt')}</button></span></summary><pre id="rlog" aria-live="off"></pre></details>
      <details class="tile" id="rcon-box"><summary class="h" style="cursor:pointer">${t('Watch a machine')}</summary>
        <label class="fld" style="max-width:320px;margin:10px 0">${t('Machine')}<select class="in" id="rcon"></select></label>
        <p class="small muted" style="margin:0 0 8px">${t('A read-only view of the machine\'s console. To type commands, use Consoles in Advanced mode.')}</p><div class="term"></div></details>`);
    const attach = consoleViewer($('#rcon-box', main));
    $('#rcon-box', main).addEventListener('toggle', () => { if ($('#rcon-box', main).open) attach($('#rcon', main).value); });
    $('#rcon', main).addEventListener('change', (e) => attach(e.target.value));

    const draw = () => {
      const run = st.run, wb = st.wb || {};
      const started = run ? isoMs(run.started) / 1000 : 0;
      const head = $('#rhead', main), body = $('#rbody', main), left = $('#rleft', main);
      if (!run) {
        V2.set(head, V2.header({ crumb: V2.crumb(h`<a href="#/site/plans">${t('Test plans')}</a>`, t('Live run')), title: t('No plan is running'),
          lead: t('Start a plan from Test plans; its progress shows here. Runs since the app last started are shown.') }));
        V2.set(body, h`<div class="empty">${t('Nothing has run since the app started.')} <div style="margin-top:12px"><a class="pri" href="#/site/plans">${t('Go to test plans')}</a></div></div>`);
        V2.set(left, leftoverHtml(wb));
        return;
      }
      const active = run.status === 'running';
      const goalsStep = run.steps.find((s) => s.key === 'goals') || {};
      const cur = active ? (run.steps.find((s) => s.status === 'running') || {}) : {};
      const stage = wb.stage || {};
      const curRes = run.results.find((r) => r.status === 'running' && (run.tool !== 'elbencho' || (r.protocol === stage.proto && r.area === stage.area)))
        || (run.tool === 'elbencho' && stage.proto ? run.results.find((r) => r.protocol === stage.proto && r.status === 'running') : null);
      const idx = curRes ? run.results.indexOf(curRes) + 1 : 0;
      const elapsed = ((run.finished ? isoMs(run.finished) : Date.now()) / 1000) - started;
      const title = !active ? t('{0}: {1}', run.plan_name, t(STATUS_TEXT[run.status] || run.status))
        : cur.key === 'goals' && curRes ? t('Running goal {0} of {1}: {2}', idx, run.results.length, goalLabel(curRes))
          : cur.name ? t('Running: {0}', t(cur.name)) : t('Starting…');
      const tuning = wb.phase === 'tuning' && run.tool === 'elbencho' && active;
      const protosLeft = new Set(run.results.filter((r) => r.status !== 'done').map((r) => r.protocol)).size;
      V2.set(head, V2.header({ crumb: V2.crumb(h`<a href="#/site/plans">${t('Test plans')}</a>`, h`<a href="#/site/plan/${encodeURIComponent(run.plan_id)}">${run.plan_name}</a>`, t('Live run')),
        title: h`${active ? h`<span class="dot run" aria-hidden="true"></span> ` : ''}${title}`,
        lead: h`${t('Started {0}', V2.fmt.when(isoMs(run.started)))} · ${active ? t('{0} so far', V2.fmt.mins(elapsed / 60)) : t('took {0}', V2.fmt.mins(elapsed / 60))} · <span class="mono">${run.tool}</span>${active ? ' · ' + t('You can close this page; the run carries on.') : ''}`,
        actions: active ? h`${tuning ? h`<button class="btn" data-act="next-area" ${wb.skip ? V2.raw('disabled') : ''} title="${t('Ends the current goal after this round and moves on')}">${t('Skip to next goal')}</button>` : ''}
            ${tuning && protosLeft > 1 ? h`<button class="btn" data-act="next-proto" ${wb.skip ? V2.raw('disabled') : ''}>${t('Skip to next protocol')}</button>` : ''}
            <button class="danger" data-act="stop">${t('Stop and put machines back')}</button>`
          : h`<a class="btn" href="#/site/plan/${encodeURIComponent(run.plan_id)}">${t('Open plan')}</a><a class="btn" href="#/site/results">${t('All results')}</a><a class="${wb.leftover ? 'btn' : 'pri'}" href="#/site/report">${t('Make a report')}</a>` }));
      V2.set(left, leftoverHtml(wb));

      // steps: the checks, then each goal
      const segs = run.steps.filter((s) => s.key !== 'goals').map((s) => ({ name: t(s.name), st: s.status, detail: s.detail, key: s.key, run_id: s.run_id }))
        .concat(run.results.map((r) => ({ name: goalLabel(r), st: r.status === 'done' ? (r.reached ? 'ok' : 'warn') : r.status, goal: r })));
      const segCls = (s) => (s === 'ok' ? 'ok' : s === 'running' ? 'run' : s === 'failed' ? 'bad' : '');
      const leftSec = stage.ends_at ? stage.ends_at - Date.now() / 1000 : null;
      const coolSec = stage.cool_until ? stage.cool_until - Date.now() / 1000 : null;
      const rounds = (wb.rounds || []).filter((r) => r.start >= started - 5);
      const metric = curRes ? metricOf(curRes.area) : metricOf((rounds[rounds.length - 1] || {}).area);
      const curRounds = curRes ? rounds.filter((r) => r.proto === curRes.protocol && r.area === curRes.area) : [];
      const lastDone = curRounds.filter((r) => r.value != null).pop();
      const pts = st.points.filter((p) => p.t >= started - 5);
      const lastPt = (src) => { const l = pts.filter((p) => p.src === src && p[metric] != null); return l.length ? l[l.length - 1][metric] : null; };
      const pr = wb.proposal && !wb.proposal.decision ? wb.proposal : null;
      V2.set(body, h`
        <section class="tile" aria-label="${t('Progress')}"><div class="steps">${segs.map((s) => h`<span class="seg ${segCls(s.st)}" style="${s.st === 'warn' ? 'background:var(--amber)' : ''}" title="${s.name}"></span>`)}</div>
          <div style="margin-top:10px">${segs.map((s, i) => h`<div class="row" style="padding:7px 0"><span class="muted small" style="width:20px">${i + 1}</span>
            <span style="flex:1">${s.name}${s.goal ? h` <span class="small muted">${t('goal {0}', V2.value(s.goal.area, s.goal.target))} · ${V2.fmt.mins(s.goal.minutes)}</span>` : ''}
              ${s.detail ? h`<div class="small muted">${s.detail}</div>` : ''}
              ${s.key === 'env_check' && s.st === 'running' && wb.progress && wb.progress.env && !wb.progress.env.finished ? V2.progressHtml(wb.progress.env, wb.now, { label: t('Environment check') }) : ''}${s.goal && s.goal.error ? h`<div class="small" style="color:var(--red)">${V2.errorHtml(s.goal.error)}</div>` : ''}</span>
            ${s.goal && s.goal.value != null ? h`<span class="mono small">${V2.value(s.goal.area, s.goal.value)}</span>` : ''}
            ${s.goal ? goalPill(s.goal) : pill(s.st)}
            ${s.key === 'env_check' ? h`<a class="small" href="#/site/preflight">${t('Details')}</a>` : ''}
            ${s.key === 'vperfcheck' ? h`<a class="small" href="#/site/vperfcheck">${t('Details')}</a>` : ''}
            ${s.goal && !active && s.goal.status === 'done' ? h`<a class="small" href="${goalLink(run, s.goal)}">${t('Result')}</a>` : ''}</div>`)}</div>
          ${run.error ? h`<div class="why" style="border-left-color:var(--red);margin-top:10px" role="alert"><b>${t('Stopped because:')}</b> ${V2.errorHtml(run.error)}</div>` : ''}</section>
        ${pr ? h`<section class="tile" style="border-color:var(--pri)" role="alert"><h2>${pr.title}</h2><p class="small">${pr.detail}</p>
          <div class="mono small">${pr.from}<br>→ ${pr.to}</div><p class="small muted">${t('{0} s left, then it is skipped by itself.', Math.max(0, Math.round(pr.expires_at - Date.now() / 1000)))}</p>
          <button class="pri" data-act="approve" data-id="${pr.id}">${t('Approve and remount')}</button> <button class="btn" data-act="skip" data-id="${pr.id}">${t('Skip')}</button></section>` : ''}
        ${active && cur.key === 'env_check' ? h`<div class="tile"><b>${t('Checking the machines, the network and the cluster…')}</b> <span class="muted small">${V2.plural((wb.checks || []).length, '{0} check so far', '{0} checks so far')}</span> <a href="#/site/preflight">${t('See the checks')}</a></div>` : ''}
        ${active && cur.key === 'vperfcheck' ? h`<div class="tile"><b>${t('VAST\'s health check is running.')}</b> <a href="#/site/vperfcheck">${t('See its progress')}</a></div>` : ''}
        ${active && curRes && run.tool === 'fio' ? h`<div class="tile"><b>${t('fio runs for {0} on each machine at the same time.', V2.fmt.mins(curRes.minutes))}</b>
          <span class="small muted">${t('The result is added up over the machines when the run ends. Open "Watch a machine" to see fio working.')}</span></div>` : ''}
        ${active && curRes && run.tool === 'vperfcheck' ? h`<div class="tile"><b>${t('vperfcheck runs its {0} profile for {1} on all machines at once.', curRes.profile || '', V2.fmt.mins(curRes.minutes))}</b>
          <span class="small muted">${t('The first goal of each protocol lays the test files out first, which takes longer. The result shows when the run ends. Open "Watch a machine" and pick the first machine to see vperfcheck working.')}</span></div>` : ''}
        ${active && curRes && run.tool === 'elbencho' ? h`<section class="grid" aria-label="${t('Now')}">
          <div class="card"><span class="h">${t('Last round')}</span><span class="big">${lastDone ? V2.value(curRes.area, lastDone.value) : '–'}</span>
            <span class="small muted">${lastDone && curRes.target ? t('{0} % of the {1} goal', Math.round(lastDone.value / curRes.target * 100), V2.value(curRes.area, curRes.target)) : t('goal {0}', V2.value(curRes.area, curRes.target))}</span></div>
          <div class="card"><span class="h">${t('Steady so far')}</span><span class="big">${curRes.value != null ? V2.value(curRes.area, curRes.value) : '–'}</span>
            <span class="small muted">${curRes.steady_rounds >= 2 ? V2.plural(curRes.steady_rounds, 'middle of {0} round with the best settings', 'middle of {0} rounds with the best settings') : t('best round so far; three rounds with the same settings confirm a steady figure')}</span></div>
          <div class="card"><span class="h">${t('Machines now')}</span><span class="big">${fmtMetric(metric, lastPt('client'))}</span><span class="small muted">${t('cluster sees {0}', fmtMetric(metric, lastPt('cluster')))}</span></div>
          <div class="card"><span class="h">${t('Time')}</span><span class="big">${leftSec != null ? clock(leftSec) : '–'}</span>
            <span class="small muted">${t('left for {0}', V2.protoLabel(curRes.protocol))}${stage.round ? ' · ' + t('round {0}', stage.round) : ''}${stage.settle ? ' · ' + t('waiting for the cluster to settle before reads ({0} s at most)', Math.max(0, Math.round(coolSec || 0))) : coolSec > 0 ? ' · ' + t('cooling down {0} s', Math.round(coolSec)) : ''}</span>
            ${stage.settle ? h`<span class="small" id="rsettle">${stage.settle.bw != null ? t('VMS now: {0} GB/s, {1} IOPS on the cluster', stage.settle.bw, V2.fmt.num(stage.settle.iops, 0)) : t('Reading the cluster\'s figures from VMS…')}${stage.settle.idle_s ? ' · ' + t('near idle for {0} s', stage.settle.idle_s) : ''}${stage.settle.min_until && stage.settle.min_until * 1000 > Date.now() ? ' · ' + t('at least {0} s more for the data written', Math.round(stage.settle.min_until - Date.now() / 1000)) : ''}</span>` : ''}</div></section>` : ''}
        ${run.tool === 'elbencho' && (rounds.length || pts.length) ? h`<section class="tile"><h2 class="h">${t('Speed over time')}</h2>${chartSvg(pts, rounds, metric, curRes ? curRes.target : null, $('#rbody', main).clientWidth - 40)}</section>` : ''}
        ${!active ? h`<section class="tile"><h2 class="h">${t('Outcome per goal')}</h2>
          <table><thead><tr><th>${t('Goal')}</th><th>${t('Target')}</th><th>${t('Steady result')}</th><th>${t('Latency')}</th><th>${t('Best round')}</th><th>${t('Outcome')}</th><th>${t('Limited by')}</th><th></th></tr></thead><tbody>
          ${run.results.map((r) => h`<tr><td>${goalLabel(r)}</td><td>${V2.value(r.area, r.target)}</td><td><b>${V2.value(r.area, r.value)}</b>${r.steady_rounds >= 2 ? h` <span class="small muted">${V2.plural(r.steady_rounds, 'middle of {0} round', 'middle of {0} rounds')}${r.spread_pct != null ? ' · ' + t('spread {0} %', r.spread_pct) : ''}</span>` : r.steady_rounds === 1 ? h` <span class="small muted">${t('one round only')}</span>` : ''}${r.steady_rounds != null && r.repeat === false ? h` <span class="pill warn">${t('not confirmed yet')}</span>` : ''}</td>
            <td class="small">${r.lat && r.lat.avg != null ? h`${V2.fmt.lat(r.lat.avg)} <span class="muted">${t('average')}</span><br>${V2.fmt.lat(r.lat.p99)} <span class="muted">p99</span>` : '–'}</td>
            <td>${r.best != null ? V2.value(r.area, r.best) : '–'}</td><td>${goalPill(r)}${r.error ? h`<div class="small" style="color:var(--red)">${V2.errorHtml(r.error)}</div>` : ''}</td><td class="small">${V2.tmsg(r.limit || '')}</td>
            <td>${r.status === 'done' ? h`<a href="${goalLink(run, r)}">${t('Result')}</a>` : ''}</td></tr>`)}</tbody></table>
          <p class="small muted">${run.tool === 'fio' ? t('fio result: the timed fio run of each machine, added up over the machines.')
            : run.tool === 'vperfcheck' ? t('vperfcheck result: one run of VAST\'s standard profile, the total of all machines as vperfcheck reports it.')
            : t('Steady result: the middle (median) of the rounds that used the best settings, so one lucky round does not decide the outcome.')}</p></section>` : ''}
        ${goalsStep.detail && !active ? h`<p class="small muted">${goalsStep.detail}</p>` : ''}`);

      // why lines and rounds
      const why = st.events.filter((e) => e.t >= started - 5 && /^Why · /.test(e.msg)).slice(-60).reverse();
      V2.set($('#rwhy', main), why.length ? h`${why.map((e) => h`<div class="why"><span class="small muted mono">${timeOf(e.t)}</span> ${V2.tmsg(e.msg.replace(/^Why · /, ''))}</div>`)}`
        : h`<div class="small muted">${run.tool === 'fio' ? t('fio goals run with fixed settings, so there are no tuning steps to explain.')
          : run.tool === 'vperfcheck' ? t('vperfcheck runs VAST\'s profiles as they are, so there are no tuning steps to explain.') : t('The reasons appear here as the tuner changes threads, queue depth and block size.')}</div>`);
      $('#rnrounds', main).textContent = rounds.length ? '· ' + rounds.length : '';
      V2.set($('#rrounds', main), rounds.length ? h`<table><thead><tr><th>#</th><th>${t('Protocol')}</th><th>${t('Area')}</th><th>${t('Threads')}</th><th>${t('Queue depth')}</th><th>${t('Block')}</th><th>${t('Result')}</th><th>${t('Latency average')}</th><th>p99</th><th>${t('vs goal')}</th><th>${t('Limited by')}</th></tr></thead><tbody>
        ${rounds.map((r) => { const pct = r.value != null && r.target ? Math.round(r.value / r.target * 100) : null; const c = r.cfg || {}; return h`<tr class="${r.kind === 'baseline' ? 'rd-base' : ''}"><td class="muted">${r.n}</td><td>${V2.protoLabel(r.proto)}${V2.roundMarks(r)}</td><td>${r.area === 'dataset' ? t('dataset (write)') : t(V2.areaLabel(r.area))}</td>
          <td>${c.threads}</td><td>${c.iodepth}</td><td>${c.block}${c.direct === false ? ' ' + t('buffered') : ''}</td><td><b>${r.status === 'running' ? t('running…') : r.value != null ? fmtMetric(metricOf(r.area), r.value) : t(r.status)}</b></td>
          <td>${r.lat ? V2.fmt.lat(r.lat.avg) : '–'}</td><td>${r.lat ? V2.fmt.lat(r.lat.p99) : '–'}</td>
          <td>${pct != null ? h`<span style="color:${pct >= 100 ? 'var(--green)' : 'var(--amber)'}">${pct} %</span>` : ''}</td><td class="small">${V2.tmsg(r.limit || '')}${V2.portLine(r)}</td></tr>
          ${r.command ? h`<tr class="adv-only ${r.kind === 'baseline' ? 'rd-base' : ''}"><td></td><td colspan="10" style="border-top:0;padding-top:0">${V2.cmdCard(r.command, { keys: false })}</td></tr>` : ''}`; })}</tbody></table>${V2.roundLegend()}` : h`<div class="small muted">${t('No rounds yet.')}</div>`);
    };
    /* 2.1.15: the full log as text (with its times), to copy or save */
    const logText = () => {
      const r = st.run || {}, body = ($('#rlog', main) || {}).textContent || '';
      return [`VAST Test Bench ${t('Full log')}`, `${t('Site')}: ${(V2.site && V2.site.name) || '–'}`, `${t('Plan')}: ${r.plan_name || '–'}`,
        `${t('Run')}: ${r.run_id || '–'}${r.started ? ' · ' + t('started {0}', V2.fmt.when(r.started)) : ''}`, '', body].join('\n');
    };
    const wireLog = () => {
      const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
      const cp = $('#rlogCopy', main), tx = $('#rlogTxt', main);
      if (cp) cp.onclick = async (e) => {
        stop(e);
        try { await navigator.clipboard.writeText(logText()); V2.toast(t('Log copied.'), 'ok'); }
        catch (err) { V2.toast(t('Open the log, select the text and copy it.')); }
      };
      if (tx) tx.onclick = (e) => {
        stop(e);
        const r = st.run || {};
        const name = ['vast-test-bench-log', (V2.site && V2.site.name) || 'site', r.plan_name || 'plan', r.run_id || 'run']
          .join('-').replace(/[^\w.-]+/g, '-').replace(/-+/g, '-') + '.txt';
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([logText()], { type: 'text/plain' }));
        a.download = name; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        V2.toast(t('Saved {0}.', name), 'ok');
      };
    };
    wireLog();
    const appendLog = () => {
      const box = $('#rlog', main); if (!box) return;
      const started = st.run ? isoMs(st.run.started) / 1000 - 5 : 0;
      const fresh = st.events.filter((e) => e.i > st.logLast && e.t >= started);
      if (!fresh.length) return;
      const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 30;
      box.textContent += fresh.map((e) => timeOf(e.t) + '  ' + V2.tmsg(e.msg)).join('\n') + '\n';
      st.logLast = fresh[fresh.length - 1].i;
      if (atEnd) box.scrollTop = box.scrollHeight;
    };
    const tick = async () => {
      const [pr, wb] = await Promise.all([V2.get('/api/v2/plan-run', { quiet: true }), V2.get('/api/workbench?since=' + st.seq + '&ssince=' + st.sseq, { quiet: true })]);
      if (wb.seq < st.seq) { st.events = []; st.logLast = 0; }
      if (wb.sseq < st.sseq) st.points = [];
      st.events.push(...(wb.events || [])); if (st.events.length > 4000) st.events.splice(0, st.events.length - 4000);
      st.points.push(...(wb.points || [])); if (st.points.length > 20000) st.points.splice(0, st.points.length - 20000);
      st.seq = wb.seq; st.sseq = wb.sseq; st.wb = wb; st.run = pr.run;
      draw(); appendLog();
      if (Date.now() - st.lastFull > 15000) {
        st.lastFull = Date.now();
        const ss = await V2.get('/api/sessions', { quiet: true }).catch(() => []);
        const sel = $('#rcon', main), keep = sel.value;
        const list = ss.filter((x) => x.status === 'connected');
        const key = list.map((x) => x.id).join();
        if (sel.dataset.key !== key) {
          sel.dataset.key = key;
          V2.set(sel, list.length ? h`${list.map((x) => h`<option value="${x.id}">${x.name}</option>`)}` : h`<option value="">${t('No console is open')}</option>`);
          if (list.some((x) => x.id === keep)) sel.value = keep;
        }
      }
    };
    V2.every(2000, tick);
    on(main, 'click', async (e) => {
      const b = e.target.closest('button[data-act]'); if (!b) return;
      const act = b.dataset.act;
      if (act === 'stop') {
        const ok = await V2.ask({ title: t('Stop the plan?'), body: t('The running round ends, then everything the test changed on the machines is undone: test data deleted, read-ahead restored, the test mounts removed. Goals not finished are marked skipped.'), ok: t('Stop'), danger: true });
        if (ok) await busy(b, async () => { await V2.post('/api/v2/plan-run/stop'); V2.toast(t('Stopping - the machines are being put back.'), 'ok'); });
      } else if (act === 'next-area' || act === 'next-proto') {
        await busy(b, async () => { await V2.post('/api/workbench/next', { what: act === 'next-area' ? 'area' : 'protocol' }); V2.toast(t('Moving on after this round.'), 'ok'); });
      } else if (act === 'approve' || act === 'skip') {
        await busy(b, () => V2.post('/api/workbench/proposal', { id: b.dataset.id, approve: act === 'approve' }));
      } else if (act === 'restore') await restore(b);
    });
  } });

  /* ---------- /site/preflight ---------- */
  V2.route('/site/preflight', { nav: 'plans', site: true, title: 'Environment check', render: async (main) => {
    const [data, sessions] = await Promise.all([V2.get('/api/v2/plans'), V2.get('/api/sessions', { quiet: true }).catch(() => [])]);
    let wb = await V2.get('/api/workbench?since=999999999');
    const want = (V2.lastPlan && V2.lastPlan()) || '';
    let plan = data.plans.find((p) => p.id === want) || data.plans[0] || null;
    const running = data.running && data.running.status === 'running';
    const icon = (s) => h`<span class="dot ${s === 'ok' ? 'ok' : s === 'warn' ? 'warn' : s === 'fail' ? 'bad' : ''}" aria-label="${t(s === 'ok' ? 'passed' : s === 'warn' ? 'worth a look' : s === 'fail' ? 'blocking' : s)}"></span>`;
    const draw = () => {
      const checks = wb.checks || [];
      const fails = checks.filter((c) => c.status === 'fail'), warns = checks.filter((c) => c.status === 'warn'), oks = checks.filter((c) => c.status === 'ok');
      const checking = wb.phase === 'checking';
      const busyNow = running || (wb.phase && ['preparing', 'tuning', 'restoring'].includes(wb.phase));
      const clients = [...new Set(checks.map((c) => c.group))].filter((g) => g !== 'VMS' && g !== 'Estimate' && ((wb.facts || {})[g] || sessions.some((s) => s.name === g) || ((wb.settings || {}).clients || []).includes(g)));
      const items = [...new Set(checks.filter((c) => clients.includes(c.group)).map((c) => c.item))];
      const others = checks.filter((c) => !clients.includes(c.group));
      const sg = Object.entries(wb.suggest || {}).filter(([p]) => !plan || plan.goals.some((g) => g.protocol === p));
      const real = plan ? Object.entries(wb.realistic || {}).filter(([a, r]) => r && r.value != null && plan.goals.some((g) => g.area === a && +g.target > r.value)) : [];
      const checkedFor = wb.settings ? ((wb.settings.clients || []).join(', ') + ' · ' + PROTO_KEYS.filter((p) => ((wb.settings.protocols || {})[p] || {}).enabled).map(V2.protoLabel).join(', ')) : '';
      V2.set(main, h`${V2.header({ crumb: V2.crumb(h`<a href="#/site/plans">${t('Test plans')}</a>`, plan ? h`<a href="#/site/plan/${encodeURIComponent(plan.id)}">${plan.name}</a>` : '', t('Environment check')),
        title: t('Environment check'),
        lead: t('The first step of every plan. It looks at the machines, the network, the mounts, the space and the cluster so the numbers are fair and the run can be repeated. It only reads: nothing is changed.'),
        actions: h`${checking ? h`<button class="danger" data-act="stop">${t('Stop the check')}</button>` : ''}
          <button class="pri" data-act="check" ${checking ? V2.raw('disabled aria-busy="true"') : busyNow ? V2.raw('disabled') : ''}>${checking ? t('Checking…') : checks.length ? t('Check again') : t('Run environment check')}</button>` })}
        ${leftoverHtml(wb)}
        ${h`
        <div class="tile" style="display:flex;flex-wrap:wrap;gap:14px;align-items:flex-end">
          <label class="fld" style="min-width:260px">${t('Check for')}<select class="in" id="pfplan"><option value="" ${plan ? '' : V2.raw('selected')}>${t('The whole site (no plan needed)')}</option>${data.plans.map((p) => h`<option value="${p.id}" ${plan && p.id === plan.id ? V2.raw('selected') : ''}>${p.name}</option>`)}</select></label>
          <span class="small muted">${plan ? t('Machines: {0}', (plan.settings.clients || []).join(', ') || '–') : t('Every machine, every protocol that is on. What it finds becomes the suggested settings of new plans.')}</span>
          ${busyNow ? h`<span class="small" style="color:var(--amber)">${t('A test is running; the check can run when it ends.')} <a href="#/site/run">${t('Watch the run')}</a></span>` : ''}
          ${checkedFor && checks.length ? h`<span class="small muted" style="margin-left:auto">${t('Last check was for: {0}', checkedFor)}</span>` : ''}</div>`}
        ${wb.error ? h`<div class="why" style="border-left-color:var(--red)" role="alert">${V2.errorHtml(wb.error)}</div>` : ''}
        ${checking ? h`<div class="tile"><div><span class="dot run" aria-hidden="true"></span> ${V2.plural(checks.length, 'Checking the machines, the network and the cluster… {0} check so far.', 'Checking the machines, the network and the cluster… {0} checks so far.')}</div>
          ${V2.progressHtml(wb.progress && wb.progress.env, wb.now, { label: t('Environment check') })}</div>` : ''}
        ${checks.length ? h`<section class="grid" aria-label="${t('Summary')}">
          <div class="card"><span class="h">${t('Passed')}</span><span class="big" style="color:var(--green)">${oks.length}</span></div>
          <div class="card"><span class="h">${t('Worth a look')}</span><span class="big" style="color:var(--amber)">${warns.length}</span></div>
          <div class="card"><span class="h">${t('Blocking')}</span><span class="big" style="color:${fails.length ? 'var(--red)' : 'inherit'}">${fails.length}</span>
            <span class="small muted">${plan ? (fails.length ? t('Fix these first; the plan will not start with them.') : t('Nothing stops the plan.')) : (fails.length ? t('Checks for the whole site: fix these before you run a plan.') : t('Nothing here stops a plan.'))}</span></div></section>
        ${fails.length || warns.length ? h`<section class="tile"><h2 class="h">${t('To fix or look at')}</h2>${fails.concat(warns).map((c) => h`<div class="row">${icon(c.status)}<span style="flex:1"><b>${c.group === 'Estimate' ? V2.chkItem(c.item) : c.group + ' · ' + V2.chkItem(c.item)}</b><div class="small muted">${V2.chkDetail(c.detail)}</div></span></div>`)}</section>` : ''}
        ${clients.length ? h`<section class="tile"><h2 class="h">${t('Each machine')}</h2><div style="overflow:auto"><table><thead><tr><th>${t('Check')}</th>${clients.map((c, i) => h`<th>${c}${i === 0 ? h` <span class="pill">${t('coordinator')}</span>` : ''}</th>`)}</tr></thead><tbody>
          ${items.map((it) => h`<tr><th scope="row" style="font-size:14px;color:var(--text2)">${V2.chkItem(it)}</th>${clients.map((c) => { const r = checks.find((x) => x.group === c && x.item === it); return r ? h`<td>${icon(r.status)} <span class="small">${V2.errorHtml(V2.chkDetail(r.detail))}</span></td>` : h`<td class="muted small">–</td>`; })}</tr>`)}</tbody></table></div></section>` : ''}
        ${others.length ? h`<section class="tile"><h2 class="h">${t('Cluster and estimates')}</h2>${others.map((c) => h`<div class="row">${icon(c.status)}<span style="flex:1"><b>${c.group === 'VMS' ? t('Cluster') : c.group === 'Estimate' ? t('Estimate') : c.group} · ${V2.chkItem(c.item)}</b><div class="small muted">${V2.chkDetail(c.detail)}</div></span></div>`)}</section>` : ''}
        ${sg.length ? h`<section class="tile"><h2 class="h">${t('Mount settings for these machines')}</h2>
          ${sg.map(([p, g]) => h`<h3 class="small" style="margin:10px 0 4px">${V2.protoLabel(p)} <span class="muted">${g.vastnfs ? t('VAST NFS driver on every machine') : t('Linux NFS client')}</span></h3>
            <table><thead><tr><th>${t('Setting')}</th><th>${t('Now')}</th><th>${t('Suggested')}</th><th>${t('Why')}</th></tr></thead><tbody>
            ${[[t('Connections per mount (nconnect)'), g.nconnect.cur, g.nconnect.value, g.nconnect.why], [t('Use the whole address pool'), g.spread.cur ? t('yes') : t('no'), g.spread.value ? t('yes') : t('no'), g.spread.why], [t('Read-ahead (KB)'), g.read_ahead.cur, g.read_ahead.value, g.read_ahead.why]].map(([l, a, b, w]) =>
              h`<tr><td>${l}</td><td class="mono">${a == null ? '–' : a}</td><td class="mono"><b>${b == null ? '–' : b}</b>${String(a) !== String(b) ? h` <span class="pill pri">${t('change')}</span>` : ''}</td><td class="small muted">${w}</td></tr>`)}</tbody></table>`)}
          <div style="margin-top:12px">${plan ? h`<button class="btn" data-act="use-mount" ${busyNow ? V2.raw('disabled') : ''}>${t('Use these in the plan')}</button> <a href="#/site/plan/${encodeURIComponent(plan.id)}/suggest">${t('All suggested settings for this plan')}</a>` : h`<span class="small muted">${t('Saved for this site: new plans start with these settings.')}</span> <a href="#/site/plans/new">${t('New plan')}</a>`}</div></section>` : ''}
        ${real.length ? h`<section class="tile" style="border-color:var(--amber)"><h2 class="h">${t('Goals against what the hardware allows')}</h2>
          ${real.map(([a, r]) => h`<div class="row"><span style="flex:1"><b>${t(V2.areaLabel(a))}</b>: ${t('goal {0}, realistic about {1}', V2.value(a, Math.max(...plan.goals.filter((g) => g.area === a).map((g) => +g.target))), V2.value(a, r.value))}
            <div class="small muted">${t('Limited by the {0}.', V2.tmsg(r.limit) || '–')} ${(r.caps || []).map((c) => c.name + ' ' + V2.fmt.gbs(c.gbs)).join(' · ')}</div></span></div>`)}
          <p class="small muted">${t('Realistic = the lowest ceiling: the machines\' network cards, the cluster\'s front-end network, the expected performance and any QoS limit. To show the cluster\'s own limit, add machines.')}</p>
          <button class="btn" data-act="realistic">${t('Use realistic goals')}</button></section>` : ''}
        ${wb.plan && (wb.plan.steps || []).length && plan && plan.tool === 'elbencho' ? h`<details class="tile"><summary class="h" style="cursor:pointer">${t('What the test will do')}</summary>
          <table><tbody>${wb.plan.steps.map((s, i) => h`<tr><td class="muted">${i + 1}</td><td>${s.what}</td><td class="mono small adv-only">${s.detail || ''}</td></tr>`)}</tbody></table>
          <ul class="small muted">${(wb.plan.notes || []).map((n) => h`<li>${n}</li>`)}</ul></details>` : ''}` : (!checking ? h`<div class="empty">${t('No check has run yet for this site.')} <div style="margin-top:12px"><button class="btn" data-act="check" ${busyNow ? V2.raw('disabled') : ''}>${t('Run environment check')}</button></div></div>` : '')}
        <div class="tile"><h2 class="h">${t('After the plan')}</h2><p class="small" style="margin:0">${t('The app puts the machines back the way it found them: test data removed, read-ahead restored, its own mounts removed. You can stop at any time and the same clean-up runs.')}</p></div>
        ${plan ? h`<div><a class="btn" href="#/site/plan/${encodeURIComponent(plan.id)}">${t('Back to the plan')}</a> ${plan.steps.vperfcheck ? h`<a class="btn" href="#/site/vperfcheck">${t('Next: VAST health check')}</a>` : ''}</div>` : ''}`);
    };
    let polling = false;
    const poll = () => {
      if (polling) return; polling = true;
      repeat(1000, async () => {
        wb = await V2.get('/api/workbench?since=999999999', { quiet: true });
        draw();
        if (wb.phase !== 'checking') { polling = false; return false; }
        return true;
      });
    };
    draw();
    if (wb.phase === 'checking') poll();
    const savePlan = async () => { plan = await V2.planHelpers.savePlan(plan); const i = data.plans.findIndex((p) => p.id === plan.id); if (i >= 0) data.plans[i] = plan; };
    const runCheck = async () => {
      if (!plan) {
        await V2.post('/api/v2/site-check', { checks: ['env'] });
        wb = await V2.get('/api/workbench?since=999999999', { quiet: true });
        draw(); poll(); return;
      }
      await V2.post('/api/workbench/plan', { settings: wbSettings(plan) });
      await V2.post('/api/workbench/check');
      wb = await V2.get('/api/workbench?since=999999999', { quiet: true });
      draw(); poll();
    };
    on(main, 'change', (e) => { if (e.target.id === 'pfplan') { plan = data.plans.find((p) => p.id === e.target.value) || null; if (V2.lastPlan && plan) V2.lastPlan(plan.id); draw(); } });
    on(main, 'click', async (e) => {
      const b = e.target.closest('button[data-act]'); if (!b) return;
      const act = b.dataset.act;
      if (act === 'check') await busy(b, runCheck);
      else if (act === 'stop') await busy(b, () => V2.post('/api/workbench/stop'));
      else if (act === 'restore') await restore(b);
      else if (act === 'use-mount') {
        await busy(b, async () => {
          Object.entries(wb.suggest || {}).forEach(([p, g]) => {
            if (!plan.settings[p]) return;
            plan.settings[p].nconnect = g.nconnect.value; plan.settings[p].read_ahead_kb = g.read_ahead.value;
            if (g.spread.value) plan.settings[p].spread = true;
          });
          await savePlan(); V2.toast(t('Saved in the plan. Check again to confirm.'), 'ok'); draw();
        });
      } else if (act === 'realistic') {
        await busy(b, async () => {
          let n = 0;
          plan.goals.forEach((g) => { const r = (wb.realistic || {})[g.area]; if (r && r.value != null && +g.target > r.value) { g.target = r.value; n++; } });
          await savePlan(); V2.toast(V2.plural(n, '{0} goal target lowered to what is realistic', '{0} goal targets lowered to what is realistic'), 'ok'); draw();
        });
      }
    });
  } });

  /* ---------- /site/vperfcheck ---------- */
  const ADV = [['block', 'Block size', '8m / 1m / 4k'], ['filesize', 'File size', '1g'], ['iodepth', 'I/O depth', '16'], ['autosize', 'Auto start size', '16g'], ['autotime', 'Auto minimum time', '1m']];
  /* body null: follow a check that is already running on the server (GET), e.g. after a refresh */
  async function streamNdjson(url, body, onEvent) {
    const r = body === null ? await fetch(url) : await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) { let d = null; try { d = (await r.json()).detail; } catch (e) { /* not json */ } throw new Error(typeof d === 'string' ? d : 'HTTP ' + r.status); }
    const rd = r.body.getReader(), dec = new TextDecoder(); let buf = '';
    for (;;) {
      const { value, done } = await rd.read(); if (done) break;
      buf += dec.decode(value, { stream: true }); let i;
      while ((i = buf.indexOf('\n')) >= 0) { const ln = buf.slice(0, i).trim(); buf = buf.slice(i + 1); if (ln) onEvent(JSON.parse(ln)); }
    }
    if (buf.trim()) onEvent(JSON.parse(buf));
  }
  V2.route('/site/vperfcheck', { nav: 'plans', site: true, title: 'VAST health check', render: async (main) => {
    const sessions = (await V2.get('/api/sessions')).filter((s) => s.status === 'connected');
    const pr = await V2.get('/api/v2/plan-run', { quiet: true }).catch(() => ({ run: null }));
    const crumb = V2.crumb(h`<a href="#/site/plans">${t('Test plans')}</a>`, t('VAST health check'));
    const lead = t('vperfcheck is VAST\'s own standard test. It gives a baseline to compare the plan\'s goals with, and VAST support recognises it. One machine (the coordinator) runs it and drives the others.');
    if (!sessions.length) {
      V2.set(main, h`${V2.header({ crumb, title: t('VAST health check (vperfcheck)'), lead })}<div class="empty">${t('Open the consoles of the machines first: vperfcheck runs over them.')}
        <div style="margin-top:12px"><a class="pri" href="#/site/machines">${t('Go to machines')}</a></div></div>`);
      return;
    }
    const sname = (id) => (sessions.find((s) => s.id === id) || {}).name || id;
    let info = await V2.get('/api/vperfcheck/info');
    const saved = (info.state && info.state.saved_config && info.state.saved_config.form) || {};
    const F = Object.assign({}, saved);       // the vpc:* fields (shared with the classic screens)
    const get = (k, d) => (F['vpc:' + k] != null && F['vpc:' + k] !== '' ? F['vpc:' + k] : d);
    const json = (k, d) => { try { return F['vpc:' + k] ? JSON.parse(F['vpc:' + k]) : d; } catch (e) { return d; } };
    let mode = get('mode', 'file');
    let coord = (sessions.find((s) => s.name === get('coord') || s.id === get('coordId')) || sessions[0]).id;
    info = await V2.get('/api/vperfcheck/info?coordinator=' + encodeURIComponent(coord));
    let dirty = false, runId = sessionStorage.getItem('vtb.v2.vpcRun') || '', runRec = null, stepsHtml = '';
    const planRunId = pr.run && (pr.run.steps.find((s) => s.key === 'vperfcheck') || {}).run_id;
    if (!runId && planRunId) runId = planRunId;
    // a run started in another tab, or before the browser was closed, is still the one to show
    const [allRuns, jobs] = await Promise.all([V2.get('/api/runs', { quiet: true }).catch(() => []),
      V2.get('/api/jobs?kind=vperfcheck', { quiet: true }).then((x) => x.jobs || []).catch(() => [])]);
    const liveVpc = (allRuns || []).find((r) => r.group === 'vperfcheck');
    if (liveVpc && liveVpc.run_id !== runId) runId = liveVpc.run_id;

    const body = () => {
      const v = (id) => { const el = $('#' + id, main); return el ? el.value.trim() : ''; };
      const b = { coordinator: coord, hosts: $$('.vh:checked', main).map((x) => x.value), mode, tests: $$('.vp:checked', main).map((x) => x.value),
        prep_mode: v('vprep') || 'auto', prep_size: v('vsize'), time: v('vtime') || null, threads: v('vthreads') || null,
        noloop: !!($('#vnoloop', main) || {}).checked, lat: !!($('#vlat', main) || {}).checked,
        advanced: Object.fromEntries($$('.vadv', main).map((e) => [e.dataset.k, e.value.trim()]).filter(([, x]) => x)), passthrough: v('vpass') };
      if (mode === 'file') b.dir = v('vdir') || null;
      else Object.assign(b, { s3_bucket: v('vbucket') || null, s3_prefix: $('#vprefix', main) ? $('#vprefix', main).value.trim() : null, s3_endpoint: v('vendpoint') || null,
        s3_access_key: v('vak') || null, s3_secret_key: v('vsk') || null });
      return b;
    };
    const toForm = () => {     // the screen -> vpc:* keys (never the S3 keys)
      const b = body(), set = (k, x) => { F['vpc:' + k] = x == null ? '' : String(x); };
      set('mode', mode); set('coord', sname(coord)); set('coordId', coord);
      const off = new Set(json('off', [])); $$('.vh', main).forEach((i) => { if (i.checked) off.delete(i.dataset.name); else off.add(i.dataset.name); }); set('off', JSON.stringify([...off]));
      set('tests:' + mode, JSON.stringify(b.tests)); set('prep:' + mode, b.prep_mode);
      [['dir', 'vdir'], ['bucket', 'vbucket'], ['endpoint', 'vendpoint'], ['size', 'vsize'], ['time', 'vtime'], ['threads', 'vthreads'], ['pass', 'vpass']].forEach(([k, id]) => { if ($('#' + id, main)) set(k, $('#' + id, main).value.trim()); });
      if ($('#vprefix', main)) set('prefix', $('#vprefix', main).value.trim());
      set('noloop', b.noloop ? '1' : ''); set('lat', b.lat ? '1' : ''); set('adv', JSON.stringify(b.advanced));
      return F;
    };
    const saveCfg = async (log) => {
      const form = toForm(); const run = Object.assign({}, body()); delete run.s3_access_key; delete run.s3_secret_key;
      const r = await V2.post('/api/vperfcheck/config', { form, run, log });
      dirty = false; return r;
    };
    let pvTimer = null;
    const preview = () => {
      clearTimeout(pvTimer);
      pvTimer = setTimeout(async () => {
        const box = $('#vcmd', main); if (!box) return;
        try { const r = await V2.post('/api/vperfcheck/preview', body(), { quiet: true }); V2.set(box, V2.cmdCard(r.command)); box.style.color = '';
          const hint = $('#vprephint', main);
          if (hint && $('#vprep', main).value === 'keep' && r.last_target && r.last_target !== r.target) hint.textContent = t('The last dataset is on {0}: choose Auto size for a new target.', r.last_target);
        } catch (e) { box.textContent = e.message; box.style.color = 'var(--red)'; }
      }, 300);
    };
    V2.onLeave(() => clearTimeout(pvTimer));
    const prepHint = (x) => (x === 'auto' ? t('Grows the dataset until the write phase lasts the auto minimum time; use it first and after adding machines.')
      : x === 'keep' ? t('Checks the dataset vperfcheck laid out last; nothing is written.') : t('Lays out this total size (skipped if it already exists).'));
    const summaryHtml = (rec) => {
      if (!rec) return '';
      const rows = rec.summary || [];
      const files = rec.files || [];
      const vp = rec.vperfcheck || {};
      return h`<section class="tile" aria-live="polite"><h2 class="h">${t('Result')} ${pill(rec.status === 'running' ? 'running' : rec.status === 'done' ? 'done' : rec.status)}</h2>
        <div class="small muted">${rec.label || ''} · ${t('started {0}', V2.fmt.when(isoMs(rec.started_at)))}${rec.finished_at ? ' · ' + t('ended {0}', V2.fmt.when(isoMs(rec.finished_at))) : ''}</div>
        ${rec.status === 'running' ? h`<p class="small">${t('Running on the coordinator. Its console shows each step; this page updates by itself.')}</p>` : ''}
        ${rows.length ? h`<table style="margin-top:10px"><thead><tr><th>${t('Profile')}</th><th>${t('Phase')}</th><th>${t('Throughput')}</th><th>IOPS</th><th>${t('Latency (average)')}</th><th>${t('Threads')}</th></tr></thead><tbody>
          ${rows.map((r) => { const tot = r.totals_last_done || {}; const mib = tot['Throughput MiB/s']; return h`<tr><td class="mono">${r.profile}</td><td>${r.operation}</td>
            <td><b>${mib != null ? V2.fmt.gbs(mib * 1048576 / 1e9) : '–'}</b></td><td>${tot.IOPS != null ? V2.fmt.iops(tot.IOPS) : '–'}</td>
            <td>${r.lat && r.lat.avg != null ? (r.lat.avg / 1000).toFixed(2) + ' ms' : '–'}</td><td>${r.threads != null ? r.threads : '–'}</td></tr>`; })}</tbody></table>
          <p class="small muted">${t('Compare these with the plan\'s goals: if vperfcheck reaches about the same figure, the plan\'s test is sound.')} <a href="#/site/results">${t('All results')}</a></p>`
          : rec.status !== 'running' ? h`<p class="small">${/dry/i.test(rec.label || '') ? t('Dry run done: the commands it would run are in the coordinator\'s console.') : t('No results came back. See the coordinator\'s console or Logs.')}</p>` : ''}
        ${files.length ? h`<div class="small">${t('Files:')} ${files.map((f) => h`<a href="/api/results/${encodeURIComponent(f)}">${f}</a> `)}</div>` : ''}
        ${vp.results_txt ? h`<details style="margin-top:10px"><summary class="small" style="cursor:pointer">${t('vperfcheck\'s own summary')}</summary><pre>${vp.results_txt}</pre></details>` : ''}
        ${vp.command ? h`<details class="adv-only" style="margin-top:10px"><summary class="small" style="cursor:pointer">${t('Command')}</summary>${V2.cmdCard(vp.command)}</details>` : ''}</section>`;
    };
    const draw = () => {
      const st = info.settings || {}, prof = (info.profiles || {})[mode] || [], s3 = info.s3 || {}, state = info.state || {};
      const defTests = mode === 's3' ? ((st.s3 || {}).tests || []) : (st.file_tests || []);
      const tests = new Set(json('tests:' + mode, defTests));
      const off = new Set(json('off', []));
      const adv = json('adv', {});
      const prep = get('prep:' + mode, 'auto');
      const trust = state.trust;
      V2.set(main, h`${V2.header({ crumb, title: t('VAST health check (vperfcheck)'), lead,
        actions: h`<span class="pill warn" id="vdirty" ${dirty ? '' : V2.raw('hidden')}>${t('Unsaved changes')}</span>
          <button class="btn" data-act="save">${t('Save settings')}</button>
          <button class="btn" data-act="precheck">${t('Pre-check')}</button><button class="btn" data-act="dry">${t('Dry run')}</button>
          ${runRec && runRec.status === 'running' ? h`<button class="danger" data-act="stop">${t('Stop vperfcheck')}</button>` : h`<button class="pri" data-act="run">${t('Run vperfcheck')}</button>`}` })}
        ${(info.problems || []).length ? h`<div class="why" style="border-left-color:var(--amber)">${info.problems.join('; ')}</div>` : ''}
        <section class="tile"><h2 class="h">${t('What to run')}</h2><div class="form">
          <label class="fld">${t('Coordinator')}<select class="in" id="vcoord">${sessions.map((s) => h`<option value="${s.id}" ${s.id === coord ? V2.raw('selected') : ''}>${s.name} - ${s.username}@${s.host}</option>`)}</select>
            <span class="hint">${t('Runs vperfcheck.sh and signs in to the others over SSH.')}</span></label>
          <fieldset class="fld" style="border:0;padding:0;margin:0"><legend>${t('Machines that make load')}</legend><div class="tabs">${sessions.map((s) => h`<label class="btn sm"><input type="checkbox" class="vh" value="${s.id}" data-name="${s.name}" ${off.has(s.name) ? '' : V2.raw('checked')}> ${s.name}</label>`)}</div></fieldset></div>
          <fieldset style="border:0;padding:0;margin:14px 0 0"><legend class="h">${t('Run against')}</legend><div class="tabs">
            <label class="btn sm"><input type="radio" name="vmode" value="file" ${mode === 'file' ? V2.raw('checked') : ''}> ${t('Files (NFS)')}</label>
            <label class="btn sm"><input type="radio" name="vmode" value="s3" ${mode === 's3' ? V2.raw('checked') : ''}> S3</label></div></fieldset>
          <div class="form" style="margin-top:10px">${mode === 'file'
            ? h`<label class="fld">${t('Data folder on the mounted view')}<input class="in mono" id="vdir" value="${get('dir', '')}" placeholder="${st.dir || ''}"><span class="hint">${t('Empty uses {0}.', st.dir || '–')}</span></label>`
            : h`<label class="fld">${t('Bucket')}<input class="in mono" id="vbucket" value="${get('bucket', '')}" placeholder="${s3.bucket || ''}"><span class="hint">${t('Created if missing.')}</span></label>
              <label class="fld">${t('Prefix')}<input class="in mono" id="vprefix" value="${get('prefix', s3.prefix || '')}"></label>
              <label class="fld">${t('S3 endpoint')}<input class="in mono" id="vendpoint" value="${get('endpoint', '')}" placeholder="${s3.endpoint || ''}"><span class="hint">${t('Empty uses the test area\'s VIP pool. Brackets expand: http://10.0.0.[1-8]')}</span></label>
              <div class="fld"><span>${t('S3 keys')}</span><span class="small ${s3.keys_from ? '' : 'pill bad'}">${s3.keys_from ? t('from {0}', s3.keys_from) + (s3.user ? ' (' + s3.user + ')' : '') + ' · ' + (s3.access_key_hint || '') : t('none yet: run the test area set-up, or type a key pair below')}</span>
                <details><summary class="small" style="cursor:pointer">${t('Use other S3 keys')}</summary><div style="display:flex;flex-direction:column;gap:6px;margin-top:6px">
                  <input class="in mono" id="vak" autocomplete="off" spellcheck="false" placeholder="${t('access key')}" aria-label="${t('access key')}">
                  <input class="in mono" id="vsk" type="password" autocomplete="off" placeholder="${t('secret key')}" aria-label="${t('secret key')}"><span class="hint">${t('Used for this run only, never saved.')}</span></div></details></div>`}
            <label class="fld">${t('Dataset')}<select class="in" id="vprep"><option value="auto" ${prep === 'auto' ? V2.raw('selected') : ''}>${t('Prepare automatically')}</option><option value="keep" ${prep === 'keep' ? V2.raw('selected') : ''}>${t('Keep the existing dataset')}</option><option value="size" ${prep === 'size' ? V2.raw('selected') : ''}>${t('Fixed size')}</option></select>
              <span class="hint" id="vprephint">${prepHint(prep)}</span></label>
            ${prep === 'size' ? h`<label class="fld">${t('Total size')}<input class="in mono" id="vsize" value="${get('size', '')}" placeholder="1t"><span class="hint">${t('For example 500g or 1t.')}</span></label>` : ''}</div>
          <fieldset style="border:0;padding:0;margin:14px 0 0"><legend class="h">${t('Profiles')}</legend><div class="tabs">${prof.map((p) => h`<label class="btn sm"><input type="checkbox" class="vp" value="${p}" ${tests.has(p) ? V2.raw('checked') : ''}> <span class="mono">${p}</span></label>`)}</div>
            <p class="small muted">${t('bw = big-file throughput, iops = small random I/O, lat = latency. Each profile runs for the time below.')}</p></fieldset>
          <div class="form"><label class="fld">${t('Time per profile')}<input class="in mono" id="vtime" value="${get('time', '')}" placeholder="${st.time || '1m'}"><span class="hint">${t('For example 30s, 1m, 5m.')}</span></label>
            <label class="fld">${t('Threads per machine')}<input class="in mono" id="vthreads" value="${get('threads', '')}" placeholder="${st.threads || t('the profile\'s own')}"></label>
            <label class="fld" style="justify-content:center"><span><input type="checkbox" id="vnoloop" ${get('noloop', st.noloop ? '1' : '') ? V2.raw('checked') : ''}> ${t('Run once')}</span><span><input type="checkbox" id="vlat" ${get('lat', st.lat ? '1' : '') ? V2.raw('checked') : ''}> ${t('Record latency')}</span></label></div>
          <details style="margin-top:12px"><summary class="small" style="cursor:pointer">${t('More options')}</summary><div class="form" style="margin-top:10px">
            ${ADV.map(([k, l, ph]) => h`<label class="fld">${t(l)}<input class="in mono vadv" data-k="${k}" value="${adv[k] || ''}" placeholder="${ph}"></label>`)}
            ${[['direct', 'Direct I/O'], ['rand', 'Random']].map(([k, l]) => h`<label class="fld">${t(l)}<select class="in vadv" data-k="${k}"><option value="">${t('as the profile')}</option><option value="1" ${adv[k] === '1' ? V2.raw('selected') : ''}>${t('on')}</option><option value="0" ${adv[k] === '0' ? V2.raw('selected') : ''}>${t('off')}</option></select></label>`)}
            <label class="fld adv-only">${t('Extra elbencho options')}<input class="in mono" id="vpass" value="${get('pass', '')}" placeholder="--cpu --lathisto"><span class="hint">${t('Passed straight to elbencho.')}</span></label></div></details>
          <details class="adv-only" style="margin-top:12px"><summary class="small" style="cursor:pointer">${t('Show the command')}</summary><div id="vcmd">…</div></details></section>
        <div id="vsteps">${V2.raw(stepsHtml)}</div>
        <div id="vresult">${summaryHtml(runRec)}</div>
        <section class="tile"><h2 class="h">${t('Set up vperfcheck')}</h2><p class="small muted" style="margin-top:0">${t('The Pre-check tells you which of these are needed.')}</p>
          <div class="row"><span class="dot ${state.version ? 'ok' : ''}"></span><span style="flex:1">${t('Installed on the shared folder')} <span class="small muted">${state.version ? t('version {0}', state.version) : t('not checked yet')} · ${st.install_dir || ''}</span></span><button class="btn sm" data-act="install">${t('Install or update')}</button></div>
          <div class="row"><span class="dot ${trust ? (trust.ok ? 'ok' : 'bad') : ''}"></span><span style="flex:1">${t('The coordinator can sign in to the others')} <span class="small muted">${trust ? t('set up from {0} {1}', trust.coordinator, V2.fmt.when(trust.at)) : t('not set up yet')} · ${t('its own key; nothing else is changed')}</span></span>
            <button class="btn sm" data-act="trust">${t('Set up')}</button><button class="btn sm" data-act="trusttest">${t('Test')}</button><button class="btn sm" data-act="trustremove">${t('Remove')}</button></div>
          <div class="row"><span class="dot"></span><span style="flex:1">${t('Results package for VAST support')} <span class="small muted">${t('.tar.gz of the results and the tool settings')}</span></span><button class="btn sm" data-act="package">${t('Download')}</button></div></section>`);
      preview();
    };
    const steps = async (url, b, title) => {
      const box = $('#vsteps', main);
      const rows = {}; let ok = null, meta = '';
      const render = () => {
        stepsHtml = h`<section class="tile" aria-live="polite"><h2 class="h">${title} <span class="small muted">${meta}</span></h2>
          ${Object.values(rows).map((r) => h`<div class="row"><span class="dot ${r.status === 'ok' ? 'ok' : r.status === 'failed' ? 'bad' : r.status === 'warn' ? 'warn' : 'run'}"></span><span style="flex:1">${r.label || ''}<div class="small muted">${V2.errorHtml(r.detail)}</div></span>${pill(r.status)}</div>`)}
          ${ok === null ? h`<p class="small muted">${t('Working…')}</p>` : ok ? h`<p><span class="pill ok">${t('All good')}</span></p>` : h`<p><span class="pill bad">${t('Something needs attention: see the steps above.')}</span></p>`}</section>`.s;
        if (box.isConnected) box.innerHTML = stepsHtml;
      };
      render();
      try {
        await streamNdjson(url, b, (ev) => {
          if (ev.t === 'start') meta = t('coordinator {0}', ev.coordinator) + (ev.hosts ? ' → ' + ev.hosts.join(', ') : '');
          if (ev.t === 'step') { const k = ev.step || ev.label; rows[k] = Object.assign(rows[k] || {}, ev); }
          if (ev.t === 'done') ok = ev.ok;
          render();
        });
      } catch (e) { ok = false; rows._err = { label: t('Could not run'), detail: e.message, status: 'failed' }; render(); }
      return ok;
    };
    const track = (id) => {
      runId = id; sessionStorage.setItem('vtb.v2.vpcRun', id);
      repeat(2000, async () => {
        let rec;
        try { rec = await V2.get('/api/runs/' + encodeURIComponent(runId), { quiet: true }); }
        catch (e) { if (e.status === 404) { runId = ''; sessionStorage.removeItem('vtb.v2.vpcRun'); return false; } return true; }
        const was = runRec && runRec.status;
        runRec = rec;
        if (was !== rec.status) draw(); else V2.set($('#vresult', main), summaryHtml(rec));
        return rec.status === 'running';
      });
    };
    draw();
    if (runId) track(runId);
    // a pre-check or SSH trust step that is still running (or ended in the last 15 minutes) shows again
    const lastJob = jobs[0];
    if (lastJob && (lastJob.running || Date.now() / 1000 - (lastJob.ended || 0) < 900)) {
      const b = lastJob.running ? $('[data-act=' + ({ precheck: 'precheck', setup: 'trust', test: 'trusttest', remove: 'trustremove' }[(lastJob.meta || {}).action] || 'precheck') + ']', main) : null;
      const follow = () => steps('/api/jobs/' + encodeURIComponent(lastJob.id) + '/follow', null, t(lastJob.title));
      if (b) busy(b, follow); else follow();
    }
    const mark = () => { dirty = true; const d = $('#vdirty', main); if (d) d.hidden = false; };
    on(main, 'input', (e) => { if (e.target.closest('.tile') && !['vak', 'vsk'].includes(e.target.id)) mark(); preview(); });
    on(main, 'change', async (e) => {
      const id = e.target.id;
      if (e.target.name === 'vmode') { toForm(); mode = e.target.value; mark(); draw(); return; }
      if (id === 'vprep') { toForm(); F['vpc:prep:' + mode] = e.target.value; mark(); draw(); return; }
      if (id === 'vcoord') { toForm(); coord = e.target.value; info = await V2.get('/api/vperfcheck/info?coordinator=' + encodeURIComponent(coord)); mark(); draw(); return; }
      if (!['vak', 'vsk'].includes(id)) mark();
      preview();
    });
    on(main, 'click', async (e) => {
      const b = e.target.closest('button[data-act]'); if (!b) return;
      const act = b.dataset.act, names = () => $$('.vh:checked', main).map((x) => x.dataset.name);
      if (act === 'save') return busy(b, async () => { await saveCfg(true); V2.toast(t('vperfcheck settings saved and logged in Logs'), 'ok'); draw(); });
      if (act === 'precheck') return busy(b, async () => { await steps('/api/vperfcheck/precheck', body(), t('Pre-check')); info = await V2.get('/api/vperfcheck/info?coordinator=' + encodeURIComponent(coord)); });
      if (act === 'run' || act === 'dry') {
        const bd = body();
        if (!bd.hosts.length) { V2.toast(t('Tick at least one machine that makes load.'), 'bad'); return; }
        if (act === 'run') {
          const ok = await V2.ask({ title: t('Run vperfcheck?'), body: t('{0} runs vperfcheck on {1} against {2}: {3}, then {4}. This writes test data to the VAST cluster.', sname(coord), names().join(', '),
            mode === 's3' ? 'S3' : (bd.dir || (info.settings || {}).dir || ''), prepHint(bd.prep_mode), bd.tests.join(', ') || t('the default profiles')), ok: t('Run') });
          if (!ok) return;
        }
        return busy(b, async () => {
          if (dirty) await saveCfg(false);
          const r = await V2.post('/api/vperfcheck/run', Object.assign(bd, { dryrun: act === 'dry' }));
          V2.toast(act === 'dry' ? t('Dry run started on {0}.', sname(coord)) : t('vperfcheck started on {0}; its console shows the progress.', sname(coord)), 'ok');
          runRec = { status: 'running', label: act === 'dry' ? 'vperfcheck (dry run)' : 'vperfcheck', started_at: new Date().toISOString() };
          stepsHtml = ''; draw(); track(r.run_id);
        });
      }
      if (act === 'stop') {
        const ok = await V2.ask({ title: t('Stop vperfcheck?'), body: t('Stops vperfcheck on the coordinator and the elbencho services on the machines.'), ok: t('Stop'), danger: true });
        if (ok) return busy(b, async () => { const bd = body(); await V2.post('/api/vperfcheck/stop', { coordinator: bd.coordinator, hosts: bd.hosts }); V2.toast(t('vperfcheck stopped'), 'ok'); });
        return;
      }
      if (act === 'install') return busy(b, async () => {
        const r = await V2.post('/api/vperfcheck/install', { coordinator: coord });
        V2.toast(t('Installing vperfcheck from {0}; its console shows the progress.', sname(coord)), 'ok');
        repeat(2000, async () => {
          const rec = await V2.get('/api/runs/' + encodeURIComponent(r.run_id), { quiet: true });
          if (rec.status === 'running') return true;
          info = await V2.get('/api/vperfcheck/info?coordinator=' + encodeURIComponent(coord));
          V2.toast(info.state && info.state.version ? t('vperfcheck {0} is installed.', info.state.version) : t('Install finished: see the coordinator\'s console.'), info.state && info.state.version ? 'ok' : 'bad');
          draw(); return false;
        });
      });
      const hosts = $$('.vh:checked', main).map((x) => x.value);
      if (act === 'trusttest') return busy(b, () => steps('/api/vperfcheck/trust', { coordinator: coord, hosts, action: 'test' }, t('SSH from the coordinator to each machine')));
      if (act === 'trust') {
        if (!hosts.length) { V2.toast(t('Tick at least one machine that makes load.'), 'bad'); return; }
        const ok = await V2.ask({ title: t('Set up SSH trust?'), body: t('{0} will be able to sign in to {1} without a password, as vperfcheck needs. On {0}: a new key ~/.ssh/vast_test_bench_vperfcheck (your keys are not touched) and a marked block in ~/.ssh/config for these machines only. On each machine: that public key is added once to ~/.ssh/authorized_keys. Remove takes all of it out again.', sname(coord), names().join(', ')), ok: t('Set up') });
        if (ok) return busy(b, async () => { await steps('/api/vperfcheck/trust', { coordinator: coord, hosts, action: 'setup' }, t('Set up SSH trust')); info = await V2.get('/api/vperfcheck/info?coordinator=' + encodeURIComponent(coord)); });
        return;
      }
      if (act === 'trustremove') {
        const ok = await V2.ask({ title: t('Remove SSH trust?'), body: t('Removes the app\'s key from ~/.ssh/authorized_keys on {0}, and the key and the marked ~/.ssh/config block on {1} once no machine is left in it. Other keys and settings stay.', names().join(', ') || '–', sname(coord)), ok: t('Remove'), danger: true });
        if (ok) return busy(b, () => steps('/api/vperfcheck/trust', { coordinator: coord, hosts, action: 'remove' }, t('Remove SSH trust')));
        return;
      }
      if (act === 'package') return busy(b, async () => {
        V2.toast(t('Packaging the vperfcheck results on {0}…', sname(coord)));
        const r = await fetch('/api/vperfcheck/package', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ coordinator: coord }) });
        if (!r.ok) { let d = null; try { d = (await r.json()).detail; } catch (x) { /* not json */ } throw new Error(typeof d === 'string' ? d : 'HTTP ' + r.status); }
        const name = ((r.headers.get('content-disposition') || '').match(/filename="?([^";]+)/) || [])[1] || 'vperfcheck-package.tar.gz';
        const a = document.createElement('a'); a.href = URL.createObjectURL(await r.blob()); a.download = name; document.body.appendChild(a); a.click(); a.remove();
      });
    });
  } });
})();
