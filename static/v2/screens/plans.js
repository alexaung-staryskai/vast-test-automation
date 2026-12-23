/* VAST Test Bench v2: test plans. A site keeps several plans; a plan picks a tool (elbencho, fio or vperfcheck), optional steps
   (environment check, vperfcheck) and goals (protocol + test area + target + minutes).
   Routes: /site/plans, /site/plans/new, /site/plan/:id, /site/plan/:id/suggest */
(function () {
  'use strict';
  const t = V2.t, h = V2.html, $ = V2.$, $$ = V2.$$;
  const AREAS = ['write_tp', 'read_tp', 'write_iops', 'read_iops'];
  const PROTOS = ['nfs3', 'nfs4', 's3'];
  const STEP_MIN = { env_check: 1, vperfcheck: 5 };   // rough minutes for the checks (shown as "about")

  /* ---------- shared helpers ---------- */
  const lastPlan = (id) => { if (id) localStorage.setItem('vtb.v2.plan', id); return localStorage.getItem('vtb.v2.plan'); };
  V2.lastPlan = V2.lastPlan || lastPlan;
  const clone = (o) => JSON.parse(JSON.stringify(o));
  /* fio's results: whether they can go in the PowerPoint / Word report (app/main.py _perf_groups) */
  const FIO_IN_REPORTS = true;   // POST /api/reports/performance takes plan_runs (fio and elbencho)
  /* plan settings fio does not use: from GET /api/v2/plans (ignored_settings.fio), else app/fio.py IGNORED_SETTINGS */
  let fioIgnores = ['settings.round_seconds', 'settings.s3.bucket'];
  /* 2.1.25: vperfcheck runs VAST's profiles as they are: no rounds, no elbencho settings */
  let vpcIgnores = ['settings.round_seconds', 'settings.elbencho', 'settings.nfs3.spread_ab', 'settings.s3.bucket'];
  const fioIgnored = (path, tool) => (tool === 'vperfcheck' ? vpcIgnores : fioIgnores).some((x) => path === x || path.startsWith(x + '.'));
  /* fio and vperfcheck don't tune: one figure per goal, no rounds */
  const FIXED = (tool) => tool === 'fio' || tool === 'vperfcheck';
  const VPC_PROFILE = { 'file:write_tp': 'file-write-bw', 'file:read_tp': 'file-read-bw', 'file:write_iops': 'file-write-iops', 'file:read_iops': 'file-read-iops',
    's3:write_tp': 's3-write-bw', 's3:read_tp': 's3-read-bw', 's3:read_iops': 's3-read-iops' };
  const vpcProfile = (g) => VPC_PROFILE[(g.protocol === 's3' ? 's3' : 'file') + ':' + g.area] || '';
  const fioFacts = () => h`<div class="why" style="margin-top:10px"><b>${t('What fio results can and cannot do')}</b>
    <ul class="small" style="margin:6px 0 0;padding-left:18px">
      <li>${t('fio runs each goal 3 times with the same fixed settings, and the figure is the median of the 3 runs. It does not tune, so there is no "what held it back".')}</li>
      <li>${t('The figure is the sum of every machine\'s fio result. It shows in Results and on the Goal result screen.')}</li>
      <li>${FIO_IN_REPORTS ? t('fio results go in the PowerPoint and Word report as one figure per goal, without round charts.') : t('fio results cannot go in the PowerPoint or Word report yet. Use elbencho for goals you need in the report.')}</li>
      <li>${t('fio cannot test S3.')}</li></ul></div>`;
  const vpcFacts = () => h`<div class="why" style="margin-top:10px"><b>${t('What vperfcheck results can and cannot do')}</b>
    <ul class="small" style="margin:6px 0 0;padding-left:18px">
      <li>${t('vperfcheck is VAST\'s own test. Each goal runs one of its standard profiles: file-write-bw, file-read-bw, file-write-iops and file-read-iops for NFS, and s3-write-bw, s3-read-bw and s3-read-iops for S3.')}</li>
      <li>${t('It does not tune, so there are no rounds, no spread and no "what held it back". The figure is the total of all machines, as vperfcheck reports it.')}</li>
      <li>${t('Each goal\'s minutes become vperfcheck\'s run time for that profile. The first goal of each protocol also lays the test files out first, which adds time that the estimate does not show.')}</li>
      <li>${t('The profile sets the threads and block size, so the plan\'s round length and elbencho settings are not used.')}</li>
      <li>${t('The run sets vperfcheck up by itself: it mounts its own folder, installs vperfcheck there if it is missing and sets up SSH sign-in between the machines if it is missing. See What Run plan does on the machines below.')}</li>
      <li>${t('Results go in Results, on the Goal result screen and in the reports as one figure per goal.')}</li></ul></div>`;
  /* tuning rounds a goal's minutes buy: the workbench's clock stops during cool-downs, so they add time outside the minutes */
  const roundsFor = (plan, g) => Math.max(1, Math.floor((+g.minutes || 0) * 60 / Math.max(15, +(plan.settings && plan.settings.round_seconds) || 60)));
  const toolHint = () => t('elbencho runs every machine as one test, tunes itself round by round and also tests S3. fio is the widely known Linux tool: each machine runs a fixed fio job on its mount at the same time and the results are added up. fio cannot test S3. vperfcheck is VAST\'s own health check: it runs VAST\'s standard profiles on every machine at once, with no tuning.');
  const areaHint = (a) => ({ read_tp: t('big files, 1 MiB and larger, read back'), write_tp: t('big files written in large blocks'),
    read_iops: t('small 4 KiB random reads'), write_iops: t('small 4 KiB random writes') })[a] || '';

  /* Why a goal can't run, or '' when it can. */
  function goalProblem(tool, g, all) {
    if (tool === 'fio' && g.protocol === 's3') return t('fio cannot test S3: use elbencho for S3 goals.');
    if (tool === 'vperfcheck' && !vpcProfile(g)) return t('vperfcheck has no profile for this goal: use elbencho for it.');
    if (all && all.filter((x) => x.protocol === g.protocol && x.area === g.area).length > 1) return t('This goal is in the plan twice.');
    if (g.target === '' || g.target == null || !(+g.target > 0)) return t('Set a target.');
    const m = +g.minutes; if (!(m >= 1 && m <= 1440) || Math.round(m) !== m) return t('Time: 1 to 1440 whole minutes.');
    return '';
  }
  /* Rough total minutes: goals + the checks + the cool-downs between write and read and between protocols. */
  function estimate(plan) {
    let m = (plan.goals || []).reduce((a, g) => a + (+g.minutes || 0), 0);
    if (plan.steps && plan.steps.env_check) m += STEP_MIN.env_check;
    if (plan.steps && plan.steps.vperfcheck && plan.tool !== 'vperfcheck') m += STEP_MIN.vperfcheck;
    const cd = (plan.settings && plan.settings.cooldown) || { round: 0, rw: 30, proto: 30 };
    const goals = plan.goals || [];
    const protos = [...new Set(goals.map((g) => g.protocol))];
    let cool = (protos.length > 1 ? protos.length - 1 : 0) * (+cd.proto || 0);
    for (const p of protos) {
      const gs = goals.filter((g) => g.protocol === p);
      if (gs.some((g) => /^write/.test(g.area)) && gs.some((g) => /^read/.test(g.area))) cool += +cd.rw || 0;
      cool += (FIXED(plan.tool) ? Math.max(0, gs.length - 1) : gs.reduce((a, g) => a + roundsFor(plan, g), 0)) * (+cd.round || 0);
    }
    return Math.round(m + cool / 60 + abMinutes(plan));
  }
  /* elbencho settings (manual mode): what each field starts at; the server checks the same ranges */
  const ELB = { iodepth: 4, size_g: 40, block: '1m', threads: 256, direct: true, rand: false, files: 100, prefix: 'file', blockvarpct: 100, auto_files: 0 };
  const AB_ROUNDS = 3;            // spread_reads,spread_writes comparison: rounds with the other setting, per goal
  const GiB = 1024 ** 3;
  const bytesTxt = (b) => b >= 1024 ** 4 ? V2.fmt.num(b / 1024 ** 4, 2) + ' TiB' : V2.fmt.num(b / GiB, 0) + ' GiB';
  /* the minutes the NFSv3 spread comparison adds (it does not use the goals' time) */
  function abMinutes(plan) {
    const s = plan.settings || {};
    if (FIXED(plan.tool) || !(s.nfs3 && s.nfs3.spread_ab)) return 0;
    const n = (plan.goals || []).filter((g) => g.protocol === 'nfs3').length;
    return n * AB_ROUNDS * ((+s.round_seconds || 60) + 10) / 60;
  }
  /* "One check first, then 3 goals. ..." without joining sentence parts */
  function planLead(plan) {
    const checks = (plan.steps.env_check ? 1 : 0) + (plan.steps.vperfcheck && plan.tool !== 'vperfcheck' ? 1 : 0), n = plan.goals.length;
    const first = checks === 2 ? V2.plural(n, 'Two checks first, then {0} goal.', 'Two checks first, then {0} goals.')
      : checks === 1 ? V2.plural(n, 'One check first, then {0} goal.', 'One check first, then {0} goals.') : V2.plural(n, '{0} goal.', '{0} goals.');
    return first + ' ' + (plan.tool === 'fio' ? t('Each result is one timed fio run, added up over the machines.')
      : plan.tool === 'vperfcheck' ? t('Each result is one vperfcheck run of VAST\'s standard profile, for all machines together.') : t('Each result is the steady middle of the rounds with the best settings.'));
  }
  function lastRun(plan) { const r = plan.runs || []; return r.length ? r[r.length - 1] : null; }
  function goalOutcome(run, g) {
    if (!run) return null;
    return (run.results || []).find((r) => r.goal_id === g.id) || null;
  }
  function outcomePill(res) {
    if (!res) return h`<span class="pill">${t('not run')}</span>`;
    if (res.status === 'running') return h`<span class="pill run">${t('running')}</span>`;
    if (res.status === 'done' && res.reached) return h`<span class="pill ok">${t('met')}</span>`;
    if (res.status === 'done') return h`<span class="pill warn">${t('missed')}</span>`;
    if (res.status === 'failed') return h`<span class="pill bad">${t('failed')}</span>`;
    if (res.not_started) return h`<span class="pill warn">${t('not started')}</span>`;
    return h`<span class="pill">${t('not measured')}</span>`;
  }
  /* "apply.path" from the advisor: workbench-style paths (protocols.nfs3.nconnect, round_seconds) or plan paths. */
  function planPath(path) {
    if (/^(settings|steps|goals|tool|name)\b/.test(path)) return path;
    if (/^protocols\./.test(path)) return path.replace(/^protocols\./, 'settings.');
    return 'settings.' + path;
  }
  function setPath(obj, path, value) {
    const keys = path.split('.'); let o = obj;
    keys.slice(0, -1).forEach((k) => { if (o[k] == null || typeof o[k] !== 'object') o[k] = {}; o = o[k]; });
    o[keys[keys.length - 1]] = value;
  }
  function getPath(obj, path) { return path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), obj); }
  async function savePlan(plan) {
    const body = clone(plan); delete body.runs; delete body.created; delete body.updated;
    const r = await V2.post('/api/v2/plans', { plan: body });
    return r.plan;
  }
  async function busy(btn, fn) {
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    try { return await fn(); } catch (e) { /* the API helper already showed a toast */ if (!e.status) V2.toast(e.message || String(e), 'bad'); return undefined; }
    finally { if (btn && btn.isConnected) { btn.disabled = false; btn.removeAttribute('aria-busy'); } }
  }
  /* Follow the plan run while a screen is open. When it starts or ends (or another plan runs), onChange(now) is
     called; it returns true to reload the screen. Without onChange the screen reloads. */
  function followRun(running, onChange) {
    let was = running ? running.plan_id : null;
    V2.every(4000, async () => {
      if (document.hidden) return;
      const r = await V2.get('/api/v2/plan-run', { quiet: true });
      const now = r && r.run && r.run.status === 'running' ? r.run : null;
      if ((now ? now.plan_id : null) === was) return;
      was = now ? now.plan_id : null;
      if (!onChange || onChange(now)) { V2.reload(); return false; }
    });
  }
  /* what a running plan is doing now: its running step, or its last log line (for example the clean-up) */
  function nowLine(run) {
    if (!run) return '';
    const step = (run.steps || []).find((x) => x.status === 'running');
    const last = (run.log || []).slice(-1)[0];
    return last && last.msg ? t('Now: {0}', V2.tmsg(last.msg)) : step ? t('Now: {0}', t(step.name)) : '';
  }
  /* main is the same element on every screen: listeners must go when the screen changes */
  function on(el, type, fn) { el.addEventListener(type, fn); V2.onLeave(() => el.removeEventListener(type, fn)); }
  /* redraw without losing the keyboard focus */
  function keepFocus(root, draw) {
    const a = document.activeElement; let sel = null;
    if (a && root.contains(a)) {
      const tr = a.closest('tr[data-i]');
      if (a.id) sel = '#' + a.id;
      else if (a.dataset.g && tr) sel = 'tr[data-i="' + tr.dataset.i + '"] [data-g="' + a.dataset.g + '"]';
      else if (a.dataset.f) sel = '[data-f="' + a.dataset.f + '"]';
      else if (a.name && a.value) sel = 'input[name="' + a.name + '"][value="' + a.value + '"]';
      else if (a.classList.contains('pcl')) sel = '.pcl[value="' + a.value + '"]';
    }
    draw();
    if (sel) { const n = root.querySelector(sel); if (n) n.focus(); }
  }
  const probSig = (plan) => plan.goals.map((g) => goalProblem(plan.tool, g, plan.goals)).join('|');
  V2.planHelpers = { goalProblem, estimate, planPath, setPath, savePlan, on };

  /* ---------- goals editor (used by New plan and Plan) ---------- */
  function goalsTable(plan) {
    const goals = plan.goals || [];
    if (!goals.length) return h`<div class="empty">${t('No goals yet. A goal is one thing to measure, for example NFSv3 read throughput of at least 20 GB/s.')}
      <div style="margin-top:12px"><button class="btn" data-act="add-goal">${t('Add a goal')}</button></div></div>`;
    return h`<table class="goals"><thead><tr><th>${t('Protocol')}</th><th>${t('What to measure')}</th><th>${t('Target (at least)')}</th><th>${t('Minutes')}</th><th><span class="skip">${t('Remove')}</span></th></tr></thead><tbody>
      ${goals.map((g, i) => {
        const prob = goalProblem(plan.tool, g, goals);
        const u = V2.unit(g.area);
        return h`<tr data-i="${i}">
          <td><select class="in" data-g="protocol" aria-label="${t('Protocol of goal {0}', i + 1)}">${PROTOS.map((p) =>
            h`<option value="${p}" ${p === g.protocol ? V2.raw('selected') : ''} ${plan.tool === 'fio' && p === 's3' ? V2.raw('disabled') : ''}>${V2.protoLabel(p)}${plan.tool === 'fio' && p === 's3' ? ' ' + t('(not with fio)') : ''}</option>`)}</select></td>
          <td><select class="in" data-g="area" aria-label="${t('What goal {0} measures', i + 1)}">${AREAS.map((a) =>
            h`<option value="${a}" ${a === g.area ? V2.raw('selected') : ''} ${g.protocol === 's3' && a === 'write_iops' ? V2.raw('disabled') : ''}>${t(V2.areaLabel(a))}</option>`)}</select>
            <div class="small muted">${areaHint(g.area)}</div></td>
          <td><span style="display:flex;gap:6px;align-items:center"><input class="in" type="number" min="0" step="${u === 'IOPS' ? 1000 : 0.1}" data-g="target" value="${g.target == null ? '' : g.target}"
            style="width:120px" aria-label="${t('Target of goal {0} in {1}', i + 1, u)}" placeholder="${u === 'IOPS' ? '500000' : '20'}"><span class="muted">${u}</span></span></td>
          <td><input class="in" type="number" min="1" max="1440" step="1" data-g="minutes" value="${g.minutes}" style="width:80px" aria-label="${t('Minutes for goal {0}', i + 1)}">
            ${!FIXED(plan.tool) && +g.minutes >= 1 ? h`<div class="small muted" data-rounds="${i}">${V2.plural(roundsFor(plan, g), 'about {0} round', 'about {0} rounds')}</div>` : ''}</td>
          <td><button class="btn sm" data-act="del-goal" aria-label="${t('Remove goal {0}', i + 1)}">${t('Remove')}</button></td></tr>
          ${plan.tool === 'vperfcheck' && vpcProfile(g) && !prob ? h`<tr><td colspan="5" style="border-top:0;padding-top:0" class="small muted">${t('vperfcheck profile: {0}', vpcProfile(g))}</td></tr>` : ''}
          ${prob ? h`<tr class="prob"><td colspan="5" style="border-top:0;padding-top:0"><span class="pill bad">${t('Fix')}</span> <span class="small">${prob}</span></td></tr>` : ''}`;
      })}</tbody></table>
      <div style="margin-top:10px"><button class="btn sm" data-act="add-goal">${t('Add a goal')}</button></div>`;
  }
  function readGoals(root, plan) {
    $$('tr[data-i]', root).forEach((tr) => {
      const g = plan.goals[+tr.dataset.i]; if (!g) return;
      $$('[data-g]', tr).forEach((el) => {
        const k = el.dataset.g;
        g[k] = k === 'target' ? (el.value === '' ? null : +el.value) : k === 'minutes' ? (el.value === '' ? '' : +el.value) : el.value;
      });
      // S3 has no write IOPS goal: move to a test area S3 can do
      if (g.protocol === 's3' && g.area === 'write_iops') g.area = plan.goals.some((x) => x !== g && x.protocol === 's3' && x.area === 'write_tp') ? 'read_iops' : 'write_tp';
    });
  }
  function addGoal(plan) {
    const used = new Set(plan.goals.map((g) => g.protocol + ':' + g.area));
    let pick = null;
    for (const p of PROTOS) { if (plan.tool === 'fio' && p === 's3') continue; for (const a of AREAS) { if (p === 's3' && a === 'write_iops') continue; if (!used.has(p + ':' + a)) { pick = { protocol: p, area: a }; break; } } if (pick) break; }
    pick = pick || { protocol: 'nfs3', area: 'read_tp' };
    plan.goals.push({ protocol: pick.protocol, area: pick.area, target: null, minutes: 10 });
  }
  function toolPicker(tool, name) {
    return h`<fieldset class="tool" style="border:0;padding:0;margin:0"><legend class="h">${t('Test tool')}</legend>
      <div class="grid2">${[['elbencho', t('Runs all machines as one test and tunes itself to reach the goal. Also tests S3. Recommended for newcomers.')],
        ['fio', t('The widely known Linux tool. Each machine runs a fixed fio job at the same time; the results are added up. Cannot test S3.')],
        ['vperfcheck', t('VAST\'s own health check. Runs VAST\'s standard profile for each goal on all machines at once, with no tuning. Also tests S3.')]].map(([k, d]) =>
        h`<label class="card" style="flex-direction:row;gap:12px;cursor:pointer"><input type="radio" name="${name}" value="${k}" ${tool === k ? V2.raw('checked') : ''}>
          <span><b class="mono">${k}</b><br><span class="small muted">${d}</span></span></label>`)}</div>
      <p class="small muted" style="margin:8px 0 0">${toolHint()}</p>${tool === 'fio' ? fioFacts() : tool === 'vperfcheck' ? vpcFacts() : ''}</fieldset>`;
  }
  /* "A 10-minute goal gives about 10 rounds of 60 s" and what a steady figure needs */
  function roundsNote(plan) {
    const rs = Math.max(15, +plan.settings.round_seconds || 60), cd = +((plan.settings.cooldown || {}).round) || 0;
    const ten = roundsFor(plan, { minutes: 10 });
    return h`${V2.plural(ten, 'A 10-minute goal buys about {0} round of {1} s.', 'A 10-minute goal buys about {0} rounds of {1} s.', rs)}
      ${t('The tuner tries other settings first; a steady figure needs the best settings to run at least 3 times, so give each goal enough minutes.')}
      ${cd ? V2.plural(cd, 'Each cool-down between rounds ({0} second) adds time outside the goal\'s minutes.', 'Each cool-down between rounds ({0} seconds) adds time outside the goal\'s minutes.') : ''}`;
  }

  /* ---------- /site/plans ---------- */
  V2.route('/site/plans', { nav: 'plans', site: true, title: 'Test plans', render: async (main) => {
    const data = await V2.get('/api/v2/plans');
    let filter = sessionStorage.getItem('vtb.v2.planFilter') || 'all';
    const running = data.running && data.running.status === 'running' ? data.running : null;
    followRun(running);
    const needs = (p) => { const r = lastRun(p); return r && ((r.results || []).some((x) => !x.reached) || r.status === 'failed'); };
    const notRun = (p) => !lastRun(p);
    const draw = () => {
      const plans = data.plans.filter((p) => filter === 'all' || (filter === 'attention' ? needs(p) : notRun(p)));
      const allGoals = data.plans.flatMap((p) => p.goals.map((g) => goalOutcome(lastRun(p), g)));
      const met = allGoals.filter((r) => r && r.status === 'done' && r.reached).length;
      const below = allGoals.filter((r) => r && r.status === 'done' && !r.reached).length;
      V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Test')), title: t('Test plans'),
        lead: t('A plan is a set of goals the customer cares about, for example "read big files at 50 GB/s". One plan runs at a time.'),
        actions: h`<a class="btn" href="#/site/preflight">${t('Environment check')}</a><a class="${running || !data.plans.length ? 'btn' : 'pri'}" href="#/site/plans/new">${t('New plan')}</a>` })}
        ${running ? h`<div class="tile" style="border-color:var(--cyan)" role="status"><div class="row" style="border:0;padding:0">
          <span class="dot run"></span><b>${t('Running now: {0}', running.plan_name)}</b>
          <span class="muted">${(running.steps.find((s) => s.status === 'running') || {}).name ? t((running.steps.find((s) => s.status === 'running') || {}).name) : ''}</span>
          <a class="pri sm" style="margin-left:auto" href="#/site/run">${t('Watch the run')}</a></div></div>` : ''}
        ${data.plans.length ? h`<div class="tabs" role="group" aria-label="${t('Show')}">${[['all', t('All'), data.plans.length], ['attention', t('Needs attention'), data.plans.filter(needs).length], ['notrun', t('Not run'), data.plans.filter(notRun).length]].map(([k, l, n]) =>
          h`<button class="btn sm" data-filter="${k}" aria-pressed="${filter === k}">${l} <span class="muted">${n}</span></button>`)}
          <span class="small muted" style="margin-left:auto">${V2.plural(allGoals.length, '{0} goal on this site: {1} met, {2} below the target, {3} not run yet', '{0} goals on this site: {1} met, {2} below the target, {3} not run yet', met, below, allGoals.filter((r) => !r).length)}</span></div>` : ''}
        ${!data.plans.length ? h`<div class="empty"><h2>${t('No test plans on this site yet')}</h2><p>${t('Start from a ready-made plan (throughput, IOPS, full acceptance or NFSv3 against NFSv4) and set the targets the customer expects.')}</p>
          <a class="pri" href="#/site/plans/new">${t('Make the first plan')}</a></div>` : ''}
        ${data.plans.length && !plans.length ? h`<div class="empty">${t('No plan matches this filter.')}</div>` : ''}
        <div class="grid2">${plans.map((p) => planCard(p, running))}</div>`);
    };
    const planCard = (p, run) => {
      const lr = lastRun(p), isRun = run && run.plan_id === p.id;
      const protos = [...new Set(p.goals.map((g) => V2.protoLabel(g.protocol)))].join(', ');
      return h`<div class="card" data-plan="${p.id}">
        <div style="display:flex;gap:10px;align-items:flex-start"><div style="flex:1"><h2><a href="#/site/plan/${encodeURIComponent(p.id)}" style="color:inherit;text-decoration:none">${p.name}</a></h2>
          <div class="small muted">${protos} · <span class="mono">${p.tool}</span> · ${V2.plural((p.settings.clients || []).length, '{0} machine', '{0} machines')} · ${t('about {0}', V2.fmt.mins(estimate(p)))}</div></div>
          ${isRun ? h`<span class="pill run">${t('running')}</span>` : lr ? (lr.status === 'failed' && (lr.results || []).length && lr.results.every((r) => r.not_started) ? h`<span class="pill warn">${t('not started: set-up needed')}</span>` : h`<span class="pill ${lr.status === 'done' ? (lr.results.every((r) => r.reached) ? 'ok' : 'warn') : lr.status === 'failed' ? 'bad' : ''}">${t(lr.status === 'done' ? (lr.results.every((r) => r.reached) ? 'all goals met' : 'goals below target') : lr.status)}</span>`) : h`<span class="pill">${t('not run')}</span>`}</div>
        ${p.note ? h`<div class="small muted">${p.note}</div>` : ''}
        <div>${p.goals.map((g) => { const res = goalOutcome(lr, g); return h`<div class="row" style="padding:7px 0">
          <span style="flex:1">${t(V2.areaLabel(g.area))} · ${V2.protoLabel(g.protocol)} <span class="muted small">${t('goal {0}', V2.value(g.area, g.target))} · ${V2.fmt.mins(g.minutes)}</span></span>
          ${res && res.value != null ? h`<span class="mono small">${V2.value(g.area, res.value)}</span>` : ''}${outcomePill(res)}
          ${res && res.goal_id && lr ? h`<a class="small" href="#/site/goal/${encodeURIComponent(p.id)}/${encodeURIComponent(lr.run_id)}/${encodeURIComponent(res.goal_id)}">${t('Result')}</a>` : ''}</div>`; })}</div>
        ${lr ? h`<div class="small muted">${t('Last run {0}', V2.fmt.when(lr.started))}${lr.error ? h` · ${V2.errorHtml(lr.error)}` : ''}</div>` : ''}
        <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:auto">
          <button class="btn sm" data-act="run" ${run ? V2.raw('disabled') : ''} title="${run ? t('Another plan is running') : ''}">${t('Run')}</button>
          <a class="btn sm" href="#/site/plan/${encodeURIComponent(p.id)}">${t('Edit')}</a>
          <button class="btn sm" data-act="dup">${t('Duplicate')}</button>
          <button class="danger sm" data-act="del" ${isRun ? V2.raw('disabled') : ''}>${t('Delete')}</button></div></div>`;
    };
    draw();
    on(main, 'click', async (e) => {
      const f = e.target.closest('[data-filter]');
      if (f) { filter = f.dataset.filter; sessionStorage.setItem('vtb.v2.planFilter', filter); draw(); return; }
      const b = e.target.closest('button[data-act]'); if (!b) return;
      const card = b.closest('[data-plan]'); const p = data.plans.find((x) => x.id === card.dataset.plan); if (!p) return;
      if (b.dataset.act === 'run') {
        const vNote = p.tool === 'vperfcheck' || (p.steps && p.steps.vperfcheck) ? ' ' + t('It mounts {0} and sets vperfcheck up there by itself where needed, then unmounts it.', data.vpc_mount_point || '/mnt/<tenant>_vperf') : '';
        const ok = await V2.ask({ title: t('Run {0}?', p.name), body: V2.plural(p.goals.length, 'It runs {0} goal on {1}, about {2}. Test data is written to the cluster and removed afterwards.', 'It runs {0} goals on {1}, about {2}. Test data is written to the cluster and removed afterwards.',
          V2.plural((p.settings.clients || []).length, '{0} machine', '{0} machines'), V2.fmt.mins(estimate(p))) + vNote, ok: t('Run') });
        if (!ok) return;
        await busy(b, async () => { await V2.post('/api/v2/plans/' + encodeURIComponent(p.id) + '/run', {}); lastPlan(p.id); V2.go('/site/run'); });
      } else if (b.dataset.act === 'dup') {
        await busy(b, async () => { const r = await V2.post('/api/v2/plans/' + encodeURIComponent(p.id) + '/duplicate'); V2.toast(t('Copied as {0}', r.plan.name), 'ok'); V2.reload(); });
      } else if (b.dataset.act === 'del') {
        const ok = await V2.ask({ title: t('Delete {0}?', p.name), body: t('The plan and its run history are removed from this site. Results already saved stay in Results.'), ok: t('Delete'), danger: true });
        if (!ok) return;
        await busy(b, async () => { await V2.del('/api/v2/plans/' + encodeURIComponent(p.id)); V2.toast(t('Plan deleted'), 'ok'); V2.reload(); });
      }
    });
  } });

  /* ---------- /site/plans/new ---------- */
  V2.route('/site/plans/new', { nav: 'plans', site: true, title: 'New test plan', render: async (main) => {
    const data = await V2.get('/api/v2/plans');
    const exp = data.expected || {};
    const starters = data.starters || [];
    let from = null;
    const plan = { name: '', note: '', tool: 'elbencho', steps: { env_check: true, vperfcheck: false }, goals: [], settings: { clients: (data.clients || []).slice() } };
    const pick = (key) => {
      from = key;
      const s = starters.find((x) => x.key === key);
      plan.name = s ? t(s.name) : '';
      plan.note = s ? t(s.note) : '';
      plan.goals = s ? s.goals.map((g) => ({ protocol: g.protocol, area: g.area, minutes: g.minutes,
        target: g.area === 'read_tp' ? (exp.read_gbps || null) : g.area === 'write_tp' ? (exp.write_gbps || null) : null })) : [];
      if (!s) addGoal(plan);
      if (plan.goals.some((g) => g.protocol === 's3')) plan.tool = 'elbencho';
    };
    const draw = () => {
      const probs = plan.goals.map((g) => goalProblem(plan.tool, g, plan.goals)).filter(Boolean);
      V2.set(main, h`${V2.header({ crumb: V2.crumb(h`<a href="#/site/plans">${t('Test plans')}</a>`, t('New')), title: t('New test plan'),
        lead: t('Pick where the goals come from. You can change every goal and setting afterwards.') })}
        <section class="tile"><h2 class="h">${t('1 · Start from')}</h2>
          <div class="grid">${starters.map((s) => h`<button class="card" style="text-align:left;cursor:pointer;${from === s.key ? 'border-color:var(--pri)' : ''}" data-start="${s.key}" aria-pressed="${from === s.key}">
            <b>${t(s.name)}</b><span class="small muted">${t(s.note)}</span><span class="small">${V2.plural(s.goals.length, '{0} goal', '{0} goals')}</span></button>`)}
            <button class="card" style="text-align:left;cursor:pointer;${from === 'blank' ? 'border-color:var(--pri)' : ''}" data-start="blank" aria-pressed="${from === 'blank'}"><b>${t('Empty plan')}</b><span class="small muted">${t('Add goals one by one.')}</span></button></div></section>
        ${from ? h`<section class="tile"><h2 class="h">${t('2 · Name, tool and machines')}</h2>
          <div class="form"><label class="fld">${t('Plan name')}<input class="in" id="pname" maxlength="80" value="${plan.name}" required></label>
            <label class="fld">${t('Note (optional)')}<input class="in" id="pnote" maxlength="300" value="${plan.note}"></label></div>
          <div style="margin-top:14px">${toolPicker(plan.tool, 'ptool')}</div>
          <fieldset style="border:0;padding:0;margin:14px 0 0"><legend class="h">${t('Machines')}</legend>
            ${(data.clients || []).length ? h`<div class="tabs">${data.clients.map((c) => h`<label class="btn sm"><input type="checkbox" class="pcl" value="${c}" ${plan.settings.clients.includes(c) ? V2.raw('checked') : ''}> ${c}</label>`)}</div>
              <div class="small muted" style="margin-top:6px">${t('The first ticked machine coordinates the test. More machines can push more load.')}</div>`
              : h`<div class="empty">${t('No machines on this site yet.')} <a href="#/site/machines">${t('Add machines')}</a></div>`}</fieldset>
          <fieldset style="border:0;padding:0;margin:14px 0 0"><legend class="h">${t('Checks at the start of the plan')}</legend>
            <label class="row" style="border:0"><input type="checkbox" id="penv" ${plan.steps.env_check ? V2.raw('checked') : ''}> ${t('Environment check')} <span class="small muted">${t('machines, network, mounts, space and tools; recommended so the results can be trusted')}</span></label>
            ${plan.tool !== 'vperfcheck' ? h`<label class="row"><input type="checkbox" id="pvpc" ${plan.steps.vperfcheck ? V2.raw('checked') : ''}> ${t('VAST health check (vperfcheck)')} <span class="small muted">${t('VAST\'s own standard test, about 5 minutes; a baseline VAST support recognises')}</span></label>`
              : h`<p class="small muted" style="margin:6px 0 0">${t('vperfcheck is the test tool, so the separate VAST health check step is off.')}</p>`}</fieldset></section>
        <section class="tile"><h2 class="h">${t('3 · Goals')}</h2>
          <p class="small muted" style="margin-top:0">${t('A goal is met when the steady result (the middle of the rounds with the best settings) reaches the target. Throughput targets come from the expected figures of this site when set.')} ${V2.glossaryButton()}</p>
          ${!FIXED(plan.tool) ? h`<p class="small muted">${roundsNote(plan)}</p>` : ''}
          <div id="goals">${goalsTable(plan)}</div></section>
        <div class="tile" style="display:flex;flex-wrap:wrap;gap:12px;align-items:center">
          <span>${V2.plural((plan.steps.env_check ? 1 : 0) + (plan.steps.vperfcheck && plan.tool !== 'vperfcheck' ? 1 : 0), '{0} check', '{0} checks')} · ${V2.plural(plan.goals.length, '{0} goal', '{0} goals')} · <b id="nestimate">${t('about {0}', V2.fmt.mins(estimate(plan)))}</b> <span class="small muted">${t('(estimate)')}</span></span>
          ${probs.length ? h`<span class="pill warn">${V2.plural(probs.length, '{0} goal to fix', '{0} goals to fix')}</span>` : ''}
          <span style="margin-left:auto;display:flex;gap:10px"><a class="btn" href="#/site/plans">${t('Cancel')}</a><button class="pri" id="create">${t('Create plan')}</button></span></div>` : ''}`);
    };
    const read = () => {
      if (!$('#pname', main)) return;
      plan.name = $('#pname', main).value.trim(); plan.note = $('#pnote', main).value.trim();
      const tl = $('input[name=ptool]:checked', main); if (tl) plan.tool = tl.value;
      plan.settings.clients = $$('.pcl:checked', main).map((x) => x.value);
      plan.steps = { env_check: $('#penv', main).checked, vperfcheck: plan.tool !== 'vperfcheck' && !!($('#pvpc', main) || {}).checked };
      readGoals(main, plan);
    };
    const draw2 = () => { const est = $('#nestimate', main); if (est) est.textContent = t('about {0}', V2.fmt.mins(estimate(plan))); };
    draw();
    on(main, 'click', async (e) => {
      const s = e.target.closest('[data-start]');
      if (s) { pick(s.dataset.start); draw(); const n = $('#pname', main); if (n) n.focus(); return; }
      const b = e.target.closest('[data-act],#create'); if (!b) return;
      read();
      if (b.dataset.act === 'add-goal') { addGoal(plan); draw(); return; }
      if (b.dataset.act === 'del-goal') { plan.goals.splice(+b.closest('tr').dataset.i, 1); draw(); return; }
      if (b.id === 'create') {
        if (!plan.name) { V2.toast(t('Give the plan a name.'), 'bad'); $('#pname', main).focus(); return; }
        if (!plan.settings.clients.length) { V2.toast(t('Tick at least one machine.'), 'bad'); return; }
        const probs = plan.goals.map((g) => goalProblem(plan.tool, g, plan.goals)).filter(Boolean);
        if (!plan.goals.length || probs.length) { V2.toast(plan.goals.length ? t('Fix the goals marked "Fix" first.') : t('Add at least one goal.'), 'bad'); return; }
        await busy(b, async () => { const p = await savePlan(plan); lastPlan(p.id); V2.toast(t('Plan created'), 'ok'); V2.go('/site/plan/' + encodeURIComponent(p.id)); });
      }
    });
    on(main, 'change', (e) => {
      if (e.target.name === 'ptool' || e.target.dataset.g === 'protocol' || e.target.dataset.g === 'area' || e.target.id === 'penv' || e.target.id === 'pvpc' || e.target.dataset.g) {
        const before = probSig(plan); read();
        if ((e.target.dataset.g === 'target' || e.target.dataset.g === 'minutes') && probSig(plan) === before) { draw2(); return; }
        keepFocus(main, draw);
      }
    });
  } });

  /* ---------- /site/plan/:id ---------- */
  V2.route('/site/plan/:id', { nav: 'plans', site: true, title: 'Test plan', render: async (main, params) => {
    const [data, wbv] = await Promise.all([V2.get('/api/v2/plans'),
      V2.get('/api/workbench?since=999999999&ssince=999999999', { quiet: true }).catch(() => null)]);
    const ign = (data.ignored_settings && data.ignored_settings.fio) || data.fio_ignores;
    if (Array.isArray(ign)) fioIgnores = ign.map((x) => (/^settings\./.test(x) ? x : 'settings.' + x));
    const vign = data.ignored_settings && data.ignored_settings.vperfcheck;
    if (Array.isArray(vign)) vpcIgnores = vign.map((x) => (/^settings\./.test(x) ? x : 'settings.' + x));
    const orig = data.plans.find((p) => p.id === params.id);
    if (!orig) { V2.set(main, h`<div class="empty"><h2>${t('This plan is not on this site')}</h2><a class="pri" href="#/site/plans">${t('Back to test plans')}</a></div>`); return; }
    lastPlan(orig.id);
    const plan = clone(orig);
    const s = plan.settings;
    let dirty = false;
    let running = data.running && data.running.status === 'running' ? data.running : null;
    const lr = lastRun(plan);
    const num = (v) => (v == null ? '' : v);
    s.elbencho = { ...ELB, mode: 'auto', ...(s.elbencho || {}) };
    s.nfs3 = s.nfs3 || {};
    /* elbencho settings card: the final command, the total data and threads, the space check */
    const elbTarget = (e) => {
      const nfs = plan.goals.find((g) => g.protocol !== 's3');
      if (!nfs) return { s3: true, path: `<bucket>/vast-bench-s3/f[1-${e.files}]` };
      const p = nfs.protocol, mp = String((s[p] || {}).path || '/mnt/vast-bench-' + p).replace(/\/+$/, '');
      return { s3: false, path: `${mp}/benchmark-test-files/${p}/${e.prefix}{1..${e.files}}` };
    };
    const elbCmd = (e, write) => ['elbencho', '--hostsfile "$HOME/.vast-test-bench/workbench.hosts"', write ? '-w' : '-r',
      '-t ' + e.threads, '-b ' + e.block, '-s ' + e.size_g + 'g', +e.iodepth > 1 ? '--iodepth ' + e.iodepth : '',
      e.direct && !elbTarget(e).s3 ? '--direct' : '', e.rand ? '--rand' : '', write ? '--blockvarpct ' + e.blockvarpct : '', '--lat --latpercent --latpercent9s 1',
      '--timelimit ' + (+s.round_seconds || 60), elbTarget(e).path].filter(Boolean).join(' ');
    const elbLive = () => {
      const e = s.elbencho, n = Math.max(1, s.clients.length), total = (+e.files || 0) * (+e.size_g || 0) * GiB;
      const free = wbv && wbv.cluster && wbv.cluster.quota_free;
      const fit = !free ? h`<span class="muted">${t('The space limit is checked when the plan runs.')}</span>`
        : total > free ? h`<span class="pill warn">${t('Needs {0}, but only {1} is free under the space limit (last check).', bytesTxt(total), bytesTxt(free))}</span>`
          : h`<span class="pill ok">${t('Fits: {0} is free under the space limit (last check).', bytesTxt(free))}</span>`;
      return h`<div><b>${t('Total data:')}</b> ${t('{0} files × {1} GiB = {2}', V2.fmt.num(+e.files || 0, 0), V2.fmt.num(+e.size_g || 0, 0), bytesTxt(total))} ${fit}</div>
        <div><b>${t('Total threads:')}</b> ${n === 1 ? t('{0} threads on one machine', V2.fmt.num(+e.threads || 0, 0)) : t('{0} per machine × {1} machines = {2} threads', V2.fmt.num(+e.threads || 0, 0), n, V2.fmt.num((+e.threads || 0) * n, 0))}</div>`;
    };
    const kept = (r) => { const c = r.settings || {}; const out = [];
      if (c.threads) out.push(V2.plural(+c.threads, '{0} thread per machine', '{0} threads per machine'));
      if (c.iodepth) out.push(t('queue depth {0}', c.iodepth)); if (c.block) out.push(t('block size {0}', c.block));
      if (c.direct === false) out.push(t('buffered')); if (c.rand) out.push(t('random offsets'));
      return out.join(' · '); };
    const elbCmds = () => {
      const e = s.elbencho;
      if (e.mode === 'manual') {
        const w = plan.goals.some((g) => /^write/.test(g.area)), r = plan.goals.some((g) => /^read/.test(g.area)) || !w;
        return h`${w ? V2.cmdCard(elbCmd(e, true), { title: t('elbencho · write rounds') }) : ''}
          ${r ? h`<div style="margin-top:8px">${V2.cmdCard(elbCmd(e, false), { title: t('elbencho · read rounds') })}</div>` : ''}
          <div class="small muted" style="margin-top:6px">${t('The files are first written once from start to end (the dataset); the rounds then run on them. The app adds its own --port and --nolive.')}</div>`;
      }
      const cmds = lr ? (lr.results || []).filter((r) => r.command) : [];
      return cmds.length ? h`${cmds.slice(0, 2).map((r, i) => h`<div style="${i ? 'margin-top:8px' : ''}">${V2.cmdCard(r.command, { title: t('Last run: {0}', r.name || '') })}</div>`)}`
        : h`<div class="small muted">${t('The app builds the command for each goal when the plan runs.')}</div>`;
    };
    const drawElb = () => {
      const lv = $('#elbLive', main); if (lv) V2.set(lv, elbLive());
      const c = $('#elbCmd', main); if (c) V2.set(c, elbCmds());
    };
    const ELB_FIELDS = [
      ['iodepth', '--iodepth (I/Os in flight per thread)', 'number', 1, 1024, 'I/Os each thread keeps in flight at once (asynchronous I/O). 4 means 4 per thread.'],
      ['size_g', '--size (GiB per file)', 'number', 1, 65536, 'The size of each file. 40 means 40 GiB per file.'],
      ['block', '-b (block size)', 'text', null, null, 'The size of each read or write. 1m means 1 MiB.'],
      ['threads', '--threads (per machine)', 'number', 1, 4096, 'I/O threads on each machine. The total is this times the number of machines: 256 on 2 machines is 512 threads.'],
      ['files', 'Number of files', 'number', 1, 100000, 'How many files. All threads of every machine share them.'],
      ['prefix', 'File name', 'text', null, null, 'The names of the files: file gives file1, file2 and so on, in the test folder of the mount.'],
      ['blockvarpct', '--blockvarpct (% of each block)', 'number', 0, 100, 'How much of each block gets new random data before every write. 100 stops compression and deduplication from making the writes smaller, so the result is real write throughput (100 is also elbencho\'s default).'],
    ];
    const elbCard = () => {
      const e = s.elbencho, man = e.mode === 'manual', dis = man ? '' : V2.raw('disabled');
      const lrKept = lr ? (lr.results || []).filter((r) => r.settings) : [];
      const ab = lr && lr.spread_ab;
      const abAreas = ab ? Object.entries(ab.areas || {}) : [];
      const hasNfs3 = plan.goals.some((g) => g.protocol === 'nfs3');
      return h`<section class="tile" id="elbCard" data-opt="settings.elbencho"><h2 class="h">${t('elbencho settings')}</h2>
        <div class="tabs" role="radiogroup" aria-label="${t('elbencho settings')}">
          <label class="btn sm"><input type="radio" name="elbmode" value="auto" ${man ? '' : V2.raw('checked')}> ${t('Auto')}</label>
          <label class="btn sm"><input type="radio" name="elbmode" value="manual" ${man ? V2.raw('checked') : ''}> ${t('Manual')}</label></div>
        <p class="small muted" style="margin:8px 0 0">${man ? t('Manual: every goal runs with these settings as they are. The app does not tune them; each result is the middle of its rounds.')
          : t('Auto: the app picks threads, queue depth and block size for each goal and tunes them while it runs.')}</p>
        ${!man && lrKept.length ? h`<div class="small" style="margin-top:6px">${t('Chosen in the last run:')} ${lrKept.map((r) => h`<div>${r.name || ''}: ${kept(r)}</div>`)}</div>` : ''}
        <div class="form" style="margin-top:12px">
          ${ELB_FIELDS.map(([k, label, type, lo, hi, hint]) => h`<label class="fld">${t(label)}<input class="in${type === 'text' ? ' mono' : ''}" type="${type}" ${lo != null ? V2.raw(`min="${lo}" max="${hi}"`) : ''}
            data-f="settings.elbencho.${k}" value="${man ? num(e[k]) : ''}" placeholder="${man ? '' : t('chosen per goal')}" ${dis}><span class="hint">${t(hint)}</span></label>`)}
          <label class="fld" style="justify-content:center"><span><input type="checkbox" data-f="settings.elbencho.direct" ${e.direct ? V2.raw('checked') : ''} ${dis}> --direct</span>
            <span class="hint">${t('Direct I/O (O_DIRECT): skips the page cache of each machine, so the result shows what the storage delivers, not the machine\'s memory.')}</span></label>
          <label class="fld" style="justify-content:center"><span><input type="checkbox" data-f="settings.elbencho.rand" ${e.rand ? V2.raw('checked') : ''} ${dis}> --rand</span>
            <span class="hint">${t('Read or write at random places in each file (lined up to the block size) instead of from start to end.')}</span></label></div>
        ${!man ? h`<div class="form" style="margin-top:10px"><label class="fld" data-opt="settings.elbencho.auto_files">${t('Files in the dataset')}<input class="in" type="number" min="0" max="4096" data-f="settings.elbencho.auto_files" value="${num(e.auto_files || 0)}">
          <span class="hint">${t('0: automatic (16, or 8 per machine). More files spread the reads over more of the cluster; 64 to 128 often read faster with many threads. The dataset size stays the same, so each file gets smaller.')}</span></label></div>` : ''}
        ${man ? h`<div id="elbLive" class="small" style="margin-top:10px;display:grid;gap:4px">${elbLive()}</div>` : ''}
        ${man && plan.goals.some((g) => /iops$/.test(g.area)) && !/k$/.test(e.block) ? h`<div class="small" style="color:var(--amber);margin-top:6px">${t('IOPS goals usually use small blocks such as 4k; these settings apply to every goal.')}</div>` : ''}
        <h3 class="h" style="margin-top:14px;display:flex;gap:10px;flex-wrap:wrap;align-items:center">${t('Command')} ${V2.cmdAllButtons()}</h3><div id="elbCmd">${elbCmds()}</div>
        ${hasNfs3 ? h`<div data-opt="settings.nfs3.spread_ab"><h3 class="h" style="margin-top:18px">${t('NFSv3: spread_reads and spread_writes')}</h3>
          <label class="row" style="border:0"><input type="checkbox" data-f="settings.nfs3.spread_ab" ${s.nfs3.spread_ab ? V2.raw('checked') : ''}> <b>${t('Compare with and without spread_reads and spread_writes')}</b>
            <span class="small muted">${t('After the NFSv3 goals, the app mounts again with the other setting and runs each goal\'s best settings {0} more times. The faster setting (at least 3 % faster on average) is used from the next run. Needs the VAST NFS driver; adds about {1}.', AB_ROUNDS, V2.fmt.mins(abMinutes({ ...plan, settings: { ...s, nfs3: { ...s.nfs3, spread_ab: true } } })))}</span></label>
          <label class="fld" style="max-width:420px">${t('spread_reads and spread_writes on the NFSv3 mount')}<select class="in" data-f="settings.nfs3.spread_rw">
            <option value="" ${s.nfs3.spread_rw == null ? V2.raw('selected') : ''}>${t('As the mount settings give them')}</option>
            <option value="true" ${s.nfs3.spread_rw === true ? V2.raw('selected') : ''}>${t('On')}</option>
            <option value="false" ${s.nfs3.spread_rw === false ? V2.raw('selected') : ''}>${t('Off')}</option></select>
            <span class="hint">${t('They let one file\'s reads and writes use every connection of the mount. The comparison sets this to the faster setting.')}</span></label>
          ${abAreas.length ? h`<div class="small" id="abLast" style="margin-top:6px"><b>${t('Last comparison:')}</b> ${abAreas.map(([a, x]) => h`<div>${V2.areaLabel(a) ? t(V2.areaLabel(a)) : a}: ${t('with {0}, without {1}', V2.value(a, x.with), V2.value(a, x.without))}${x.pct != null ? ` (${x.pct > 0 ? '+' : ''}${x.pct} %)` : ''}</div>`)}
            <div>${ab.winner === 'with' ? t('Kept: with spread_reads and spread_writes') : t('Kept: without spread_reads and spread_writes')}</div></div>` : ''}</div>` : ''}
      </section>`;
    };
    /* 2.1.26 (Alex's design): vperfcheck sets itself up when the plan runs. The plan lists what Run plan will do on
       the machines; Check the machines only reads, and the dry run only lists the commands. */
    const vmp = data.vpc_mount_point || '/mnt/<tenant>_vperf';
    s.vperfcheck = Object.assign({ prep: 'auto', prep_size: '', threads: '', block: '', iodepth: '', extra: '' }, s.vperfcheck || {});
    let vpcR = null, vpcBusy = false, vpcCmds = false;
    const first = () => plan.settings.clients[0] || t('the first machine');
    const others = () => plan.settings.clients.slice(1);
    const vpcDoes = () => h`<h2 class="h">${t('What Run plan does on the machines')} <span class="pill">${t('New')}</span></h2>
      <ol class="small" style="margin:0;padding-left:18px">
        <li>${t('Makes the folder {0} on {1} if it is missing, and checks that it is empty or already holds this test area.', vmp, plan.settings.clients.join(', ') || t('the plan\'s machines'))}</li>
        <li>${t('Mounts the test area\'s view there, with the site\'s mount options and this plan\'s NFS settings.')}</li>
        <li>${t('Installs vperfcheck in {0} if it isn\'t there yet.', vmp + '/vperfcheck')}</li>
        <li>${others().length ? t('Lets {0} sign in to {1} over SSH without a password, only if it can\'t yet. That adds one key to ~/.ssh/authorized_keys there.', first(), others().join(', ')) : t('Lets {0} sign in to itself over SSH without a password, only if it can\'t yet.', first())}</li>
        <li>${t('Runs each goal\'s profile, then collects the results and the full command log.')}</li>
        <li>${t('Deletes the test files and unmounts {0}. vperfcheck stays installed on the view for next time.', vmp)}</li></ol>
      <p class="small muted" style="margin:6px 0 0">${t('Nothing else changes on the machines. Every command is in the log on Live run and in the download.')}</p>
      <details style="margin-top:10px"><summary>${t('More vperfcheck options')} <span class="small muted">${t('(from the old VAST health check page; most people leave these)')}</span></summary>
        <div class="form" style="margin-top:8px">
          <label class="fld">${t('Test files')}<select class="in" data-f="settings.vperfcheck.prep">
            ${[['auto', t('Lay them out as needed (auto)')], ['keep', t('Reuse the last ones')], ['size', t('Lay out a set size')]].map(([k, l]) => h`<option value="${k}" ${s.vperfcheck.prep === k ? V2.raw('selected') : ''}>${l}</option>`)}</select></label>
          <label class="fld">${t('Set size')}<input class="in" data-f="settings.vperfcheck.prep_size" placeholder="100g" value="${s.vperfcheck.prep_size}"><span class="hint">${t('only for Lay out a set size')}</span></label>
          <label class="fld">${t('Threads per machine')}<input class="in" data-f="settings.vperfcheck.threads" placeholder="${t('profile default')}" value="${s.vperfcheck.threads}"></label>
          <label class="fld">${t('Block size')}<input class="in" data-f="settings.vperfcheck.block" placeholder="${t('profile default')}" value="${s.vperfcheck.block}"></label>
          <label class="fld">${t('I/O depth')}<input class="in" data-f="settings.vperfcheck.iodepth" placeholder="${t('profile default')}" value="${s.vperfcheck.iodepth}"></label>
          <label class="fld">${t('Extra elbencho options')}<input class="in" data-f="settings.vperfcheck.extra" value="${s.vperfcheck.extra}"></label></div>
        <div style="display:flex;gap:10px;align-items:center;margin-top:10px;flex-wrap:wrap">
          <button class="btn" data-act="vpc-check" ${vpcBusy ? V2.raw('disabled aria-busy="true"') : ''}>${t('Check the machines without running')}</button>
          <button class="btn" data-act="vpc-dry">${t('Show the commands only (dry run)')}</button></div>
        <p class="small muted" style="margin:6px 0 0">${t('Check the machines does steps 1 to 4 as a check only, and changes nothing. The dry run shows each command it would run.')}</p>
        <div id="vpcOut" aria-live="polite">${vpcOut()}</div></details>`;
    const vpcOut = () => {
      const parts = [];
      if (vpcBusy) parts.push(h`<p class="small muted" aria-busy="true">${t('Checking on the plan\'s machines…')}</p>`);
      else if (vpcR && vpcR.error) parts.push(h`<p class="small">${t('Could not check: {0}', vpcR.error)}</p>`);
      else if (vpcR) parts.push(h`<ul class="small" style="margin:8px 0 0;padding-left:18px">${vpcR.items.map((x) => h`<li><span class="dot ${x.state === 'ok' ? 'ok' : x.state === 'problem' ? 'bad' : 'warn'}"></span> ${x.machine}: ${x.text}</li>`)}</ul>
        <p class="small" style="margin:6px 0 0">${vpcR.ready ? t('Run plan can go ahead: it does the steps marked as to do by itself.') : t('Run plan would stop at the problems marked in red. Fix them first.')}</p>`);
      if (vpcCmds && vpcR && vpcR.commands) parts.push(h`<pre class="code small" style="margin-top:8px;white-space:pre-wrap">${vpcR.commands.join('\n')}</pre>`);
      return h`${parts}`;
    };
    const vpcDraw = () => { const el = $('#vpcOut', main); if (el) V2.set(el, vpcOut()); };
    const vpcLoad = async (cmdsOnly) => {
      if (dirty && !(await save())) return;
      vpcBusy = !cmdsOnly; vpcCmds = !!cmdsOnly; if (!cmdsOnly) vpcR = null; vpcDraw();
      try { const r = await V2.get('/api/v2/plans/' + encodeURIComponent(plan.id) + '/vperfcheck-ready', { quiet: true }); if (!cmdsOnly || !vpcR) vpcR = r; else vpcR.commands = r.commands; } catch (e) { vpcR = { error: e.message || String(e), items: [] }; }
      vpcBusy = false; vpcDraw();
    };
    /* Can this plan run now? The reasons the server refuses a run for, plus a failed environment check when the
       plan doesn't check first. mine: this plan is running; why: the one-line reason the Run buttons are off. */
    const runState = () => {
      if (running && running.plan_id === plan.id) return { mine: true };
      if (running) return { why: t('{0} is running. This plan can run when it ends.', running.plan_name || t('Another plan')), href: '#/site/run', link: t('Watch the run') };
      const ph = wbv && wbv.phase;
      if (['checking', 'preparing', 'tuning', 'restoring'].includes(ph)) return { why: t('A check or another test is running on this site. Run the plan when it ends.') };
      if (wbv && wbv.leftover) return { why: t('The last test left changes on the machines. Put them back first.'), href: '#/site', link: t('Open the overview') };
      const onSite = data.clients || [];
      if (!onSite.length) return { why: t('This site has no machines yet.'), href: '#/site/machines', link: t('Add machines') };
      if (!plan.settings.clients.length) return { why: t('Tick at least one machine under Machines.') };
      const gone = plan.settings.clients.filter((c) => !onSite.includes(c));
      if (gone.length) return { why: t('Untick the machines that are not on this site any more: {0}.', gone.join(', ')) };
      if (!plan.goals.length) return { why: t('Add at least one goal.') };
      if (plan.goals.some((g) => goalProblem(plan.tool, g, plan.goals))) return { why: t('Fix the goals marked "Fix" first.') };
      if (ph === 'check_failed') return plan.steps.env_check
        ? { note: t('The last environment check found problems. The plan checks again first and stops if they are still there.'), href: '#/site/preflight', link: t('Open the check') }
        : { why: t('The last environment check found problems. Fix them, or tick Environment check above so the plan checks first.'), href: '#/site/preflight', link: t('Open the check') };
      return {};
    };
    const runBtn = (id) => { const r = runState();
      return r.mine ? h`<a class="pri" id="${id}" href="#/site/run" aria-busy="true" title="${t('Open Live run')}">${t('Running…')}</a>`
        : h`<button class="pri" id="${id}" data-act="run" ${r.why ? V2.raw('disabled aria-describedby="runwhy"') : ''}>${t('Run plan')}</button>`; };
    const runWhy = () => { const r = runState(); const msg = r.mine ? t('This plan is running.') + (nowLine(running) ? ' ' + nowLine(running) : '') : (r.why || r.note);
      if (!msg) return '';
      return h`<span class="${r.why ? 'pill warn' : 'muted'}">${msg}</span>${r.mine ? h` <a href="#/site/run">${t('Watch it on Live run')}</a>` : r.href ? h` <a href="${r.href}">${r.link}</a>` : ''}`; };
    /* the Run buttons and their reason follow every edit, not only full redraws */
    const drawRun = () => {
      ['runTop', 'runBottom'].forEach((id) => { const el = $('#' + id, main); if (el) el.outerHTML = runBtn(id).s; });
      const why = $('#runwhy', main); if (why) V2.set(why, runWhy());
      const tile = $('#runTile', main); if (tile) V2.set(tile, runTile());
    };
    const runTile = () => running ? h`<div class="tile"><span class="dot run"></span> ${running.plan_id === plan.id ? t('This plan is running.') : t('{0} is running; this plan can run when it ends.', running.plan_name)} <a href="#/site/run">${t('Watch the run')}</a></div>` : '';
    /* the run can end while this screen is open: then Run plan comes back. Without unsaved changes the screen
       reloads, so the last run's results show too; with them, only the run state changes and the edits stay */
    followRun(running, (now) => { if (!dirty) return true; running = now; drawRun(); return false; });
    const draw = () => {
      const probs = plan.goals.map((g) => goalProblem(plan.tool, g, plan.goals)).filter(Boolean);
      V2.set(main, h`${V2.header({ crumb: V2.crumb(h`<a href="#/site/plans">${t('Test plans')}</a>`, plan.name), title: plan.name,
        lead: h`${planLead(plan)} ${V2.glossaryButton()}`,
        actions: h`<span id="dirty" class="pill warn" ${dirty ? '' : V2.raw('hidden')}>${t('Unsaved changes')}</span>
          <button class="btn" data-act="suggest">${t('Suggest settings')}</button>
          <button class="btn" data-act="save">${t('Save')}</button>
          ${runBtn('runTop')}` })}
        <div id="runTile" role="status">${runTile()}</div>
        <section class="tile"><h2 class="h">${t('Name')}</h2><div class="form">
          <label class="fld">${t('Plan name')}<input class="in" data-f="name" maxlength="80" value="${plan.name}"></label>
          <label class="fld">${t('Note (optional)')}<input class="in" data-f="note" maxlength="300" value="${plan.note || ''}"></label></div></section>
        <section class="tile">${toolPicker(plan.tool, 'tool')}</section>
        ${plan.tool === 'vperfcheck' ? h`<section class="tile" id="vpcReady">${vpcDoes()}</section>` : ''}
        <section class="tile"><h2 class="h">${t('Steps before the goals')}</h2>
          <label class="row" style="border:0"><input type="checkbox" data-f="steps.env_check" ${plan.steps.env_check ? V2.raw('checked') : ''}> <b>${t('Environment check')}</b>
            <span class="small muted">${t('machines, network, mounts, space and tools; a failed check stops the plan before any test data is written')}</span> <a class="small" href="#/site/preflight">${t('Open')}</a></label>
          ${plan.tool !== 'vperfcheck' ? h`<label class="row"><input type="checkbox" data-f="steps.vperfcheck" ${plan.steps.vperfcheck ? V2.raw('checked') : ''}> <b>${t('VAST health check (vperfcheck)')}</b>
            <span class="small muted">${t('VAST\'s standard test, about 5 minutes. It mounts {0}, installs vperfcheck and sets up SSH sign-in by itself where needed, then unmounts', vmp)}</span></label>`
            : h`<p class="small muted" style="margin:8px 0 0">${t('vperfcheck is the test tool, so the separate VAST health check step is off.')}</p>`}</section>
        <section class="tile"><h2 class="h">${t('Goals')}</h2><div id="goals">${goalsTable(plan)}</div>
          ${lr ? h`<div class="small muted" style="margin-top:10px">${t('Last run {0}:', V2.fmt.when(lr.started))} ${plan.goals.map((g) => { const r = goalOutcome(lr, g); return r ? h`<span style="margin-right:12px">${V2.goalName(g)} ${outcomePill(r)}${r.value != null ? ' ' + V2.value(g.area, r.value) : ''} <a href="#/site/goal/${encodeURIComponent(plan.id)}/${encodeURIComponent(lr.run_id)}/${encodeURIComponent(r.goal_id)}">${t('Result')}</a></span>` : ''; })}</div>` : ''}
          ${plan.goals.length > 1 ? h`<div class="small muted" style="margin-top:10px">${t('Run one goal only:')} ${plan.goals.map((g, i) => g.id ? h`<button class="btn sm" data-act="run-one" data-gid="${g.id}" ${running ? V2.raw('disabled') : ''}>${V2.goalName(g)}</button> ` : '')}</div>` : ''}</section>
        ${elbCard()}
        <section class="tile"><h2 class="h">${t('Machines')}</h2>
          ${(data.clients || []).length ? h`<div class="tabs">${data.clients.map((c) => h`<label class="btn sm"><input type="checkbox" class="pcl" value="${c}" ${s.clients.includes(c) ? V2.raw('checked') : ''}> ${c}${s.clients[0] === c ? ' ' + t('(coordinator)') : ''}</label>`)}</div>
            <div class="small muted" style="margin-top:6px">${t('The first ticked machine coordinates the test (it sends the commands to the others and adds up the results).')}</div>`
            : h`<div class="empty">${t('No machines on this site yet.')} <a href="#/site/machines">${t('Add machines')}</a></div>`}
          ${s.clients.filter((c) => !(data.clients || []).includes(c)).length ? h`<div class="small" style="color:var(--amber)">${t('Not on this site any more: {0}', s.clients.filter((c) => !(data.clients || []).includes(c)).join(', '))}</div>` : ''}</section>
        <details class="tile" ${sessionStorage.getItem('vtb.v2.more') === '1' ? V2.raw('open') : ''} id="more"><summary class="h" style="cursor:pointer">${t('More settings')}</summary>
          <div class="form" style="margin-top:12px">
            <label class="fld" data-opt="settings.round_seconds">${t('Round length (seconds)')}<input class="in" type="number" min="15" max="3600" data-f="settings.round_seconds" value="${s.round_seconds}"><span class="hint">${t('Each tuning round runs this long; 60 s or more gives steady figures.')}</span><span class="hint" id="roundsNote">${roundsNote(plan)}</span></label>
            <label class="fld" data-opt="settings.cooldown.round">${FIXED(plan.tool) ? t('Cool-down between goals (s)') : t('Cool-down between rounds (s)')}<input class="in" type="number" min="0" data-f="settings.cooldown.round" value="${num(s.cooldown && s.cooldown.round)}"></label>
            <label class="fld" data-opt="settings.cooldown.rw">${t('Cool-down from write to read (s)')}<input class="in" type="number" min="0" data-f="settings.cooldown.rw" value="${num(s.cooldown && s.cooldown.rw)}"><span class="hint">${t('Lets the cluster finish writing before reads are measured.')}</span></label>
            <label class="fld" data-opt="settings.cooldown.proto">${t('Cool-down between protocols (s)')}<input class="in" type="number" min="0" data-f="settings.cooldown.proto" value="${num(s.cooldown && s.cooldown.proto)}"></label>
            ${!FIXED(plan.tool) ? h`<label class="fld" data-opt="settings.cooldown.settle_max">${t('Longest wait for the cluster to settle before reads (s)')}<input class="in" type="number" min="0" max="3600" data-f="settings.cooldown.settle_max" value="${num(s.cooldown && s.cooldown.settle_max != null ? s.cooldown.settle_max : 600)}">
              <span class="hint">${t('Before reads that follow writes, the run waits at least 30 s per TB written (the cluster moves new writes to flash in the background), then until VMS shows the cluster near idle, at most this long. 0: only the cool-down above.')}</span></label>` : ''}</div>
          ${['nfs3', 'nfs4'].map((p) => h`<h3 class="h" style="margin-top:18px">${V2.protoLabel(p)}</h3><div class="form">
            <label class="fld" data-opt="settings.${p}.path">${t('Mount point on the machines')}<input class="in mono" data-f="settings.${p}.path" value="${(s[p] || {}).path || ''}"><span class="hint">${t('An empty folder the test mounts and removes again.')} ${t('It is meant to differ from the site\'s own mount point on Network and mounts: that one stays mounted (vperfcheck is installed there), this one is the test\'s own and is unmounted after it. Both show the same VAST view. Do not make them the same.')}</span></label>
            <label class="fld" data-opt="settings.${p}.read_ahead_kb">${t('Read-ahead (KB)')}<input class="in" type="number" min="0" data-f="settings.${p}.read_ahead_kb" value="${num((s[p] || {}).read_ahead_kb)}"><span class="hint">${t('How much the machine reads ahead for big files; 16384 is a good start.')}</span></label>
            <label class="fld" data-opt="settings.${p}.nconnect">${t('Connections per mount (nconnect)')}<input class="in" type="number" min="1" max="64" data-f="settings.${p}.nconnect" value="${num((s[p] || {}).nconnect)}" placeholder="${t('as in the mount settings')}"><span class="hint">${t('More TCP connections carry more data; empty keeps the site\'s mount settings.')}</span></label>
            <label class="fld" data-opt="settings.${p}.spread" style="justify-content:center"><span><input type="checkbox" data-f="settings.${p}.spread" ${(s[p] || {}).spread ? V2.raw('checked') : ''}> ${t('Use the whole address pool (VAST multipath)')}</span><span class="hint">${t('Spreads each mount over every address of the address pool (VIP pool), so every CNode serves it; needs the VAST NFS driver on the machines.')}</span></label></div>`)}
          <div data-opt="settings.s3.bucket"><h3 class="h" style="margin-top:18px">S3</h3><div class="form">
            <label class="fld">${t('Bucket')}<input class="in mono" data-f="settings.s3.bucket" value="${(s.s3 || {}).bucket || ''}" placeholder="${t('the view\'s bucket')}"><span class="hint">${t('Empty uses the bucket of the test area.')}</span></label></div></div>
          ${plan.tool === 'fio' ? h`<p class="small muted" style="margin:12px 0 0">${t('Settings that fio does not use are hidden while fio is the tool.')}</p>` : ''}
          ${plan.tool === 'vperfcheck' ? h`<p class="small muted" style="margin:12px 0 0">${t('Settings that vperfcheck does not use are hidden while vperfcheck is the tool.')}</p>` : ''}
        </details>
        <div class="tile" style="display:flex;flex-wrap:wrap;gap:12px;align-items:center">
          <span>${t('Estimated total time:')} <b id="est">${V2.fmt.mins(estimate(plan))}</b> <span class="small muted">${t('(goals, checks and cool-downs; an estimate)')}</span></span>
          ${probs.length ? h`<span class="pill warn">${V2.plural(probs.length, '{0} goal to fix', '{0} goals to fix')}</span>` : ''}
          <span style="margin-left:auto;display:flex;gap:10px;align-items:center"><a class="btn" href="#/site/plan/${encodeURIComponent(plan.id)}/suggest">${t('Suggested settings')}</a><button class="btn" data-act="save">${t('Save')}</button>${runBtn('runBottom')}</span>
          <div id="runwhy" class="small" role="status" aria-live="polite" style="flex-basis:100%;text-align:right">${runWhy()}</div></div>
        ${lr ? h`<details class="tile adv-only"><summary class="h" style="cursor:pointer">${t('Commands of the last run')}</summary>
          <div style="margin-top:8px">${V2.cmdAllButtons()}</div>
          ${(lr.results || []).filter((r) => r.command).map((r) => h`<div style="margin-top:10px">${V2.cmdCard(r.command, { title: r.name })}</div>`)}</details>` : ''}`);
      const more = $('#more', main); if (more) more.addEventListener('toggle', () => sessionStorage.setItem('vtb.v2.more', more.open ? '1' : '0'));
      hideForFio();
    };
    /* fio does not use some plan settings (the round length, the S3 bucket): hide them while fio is picked */
    const hideForFio = () => $$('[data-opt]', main).forEach((el) => { el.style.display = FIXED(plan.tool) && fioIgnored(el.dataset.opt, plan.tool) ? 'none' : ''; });
    const read = () => {
      $$('[data-f]', main).forEach((el) => {
        const k = el.dataset.f;
        if (el.disabled && k.startsWith('settings.elbencho.')) return;   // auto mode: the fields only show
        let v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? (el.value === '' ? null : +el.value) : el.value;
        if (k === 'name' || k === 'note') v = String(v).trim();
        setPath(plan, k, v);
      });
      const tl = $('input[name=tool]:checked', main); if (tl) plan.tool = tl.value;
      if (plan.tool === 'vperfcheck') plan.steps.vperfcheck = false;
      const em = $('input[name=elbmode]:checked', main); if (em) s.elbencho.mode = em.value;
      if (s.nfs3.spread_rw === 'true' || s.nfs3.spread_rw === 'false') s.nfs3.spread_rw = s.nfs3.spread_rw === 'true';
      else if (s.nfs3.spread_rw === '') s.nfs3.spread_rw = null;
      const ticked = $$('.pcl', main).filter((x) => x.checked).map((x) => x.value);
      // keep the order the plan had (the first is the coordinator), new ticks go to the end
      s.clients = s.clients.filter((c) => ticked.includes(c) || !(data.clients || []).includes(c)).concat(ticked.filter((c) => !s.clients.includes(c)));
      readGoals(main, plan);
    };
    const markDirty = () => {
      dirty = true; const d = $('#dirty', main); if (d) d.hidden = false; const est = $('#est', main); if (est) est.textContent = V2.fmt.mins(estimate(plan));
      const rn = $('#roundsNote', main); if (rn) V2.set(rn, roundsNote(plan));
      $$('[data-rounds]', main).forEach((el) => { const g = plan.goals[+el.dataset.rounds]; if (g) el.textContent = V2.plural(roundsFor(plan, g), 'about {0} round', 'about {0} rounds'); });
      drawElb();
      drawRun();
    };
    const save = async () => {
      read();
      if (!plan.goals.length) { V2.toast(t('Add at least one goal.'), 'bad'); return null; }
      const probs = plan.goals.map((g) => goalProblem(plan.tool, g, plan.goals)).filter(Boolean);
      if (probs.length) { V2.toast(t('Fix the goals marked "Fix" first.'), 'bad'); return null; }
      const p = await savePlan(plan);
      Object.assign(plan, clone(p)); Object.assign(s, plan.settings); plan.settings = s;
      dirty = false; Object.assign(orig, clone(p)); draw(); V2.toast(t('Plan saved'), 'ok');
      return p;
    };
    draw();
    on(main, 'click', async (e) => {
      const b = e.target.closest('button[data-act]'); if (!b) return;
      const act = b.dataset.act;
      if (act === 'vpc-check') { await vpcLoad(false); return; }
      if (act === 'vpc-dry') { await vpcLoad(true); return; }
      if (act === 'add-goal') { read(); addGoal(plan); markDirty(); draw(); return; }
      if (act === 'del-goal') { read(); plan.goals.splice(+b.closest('tr').dataset.i, 1); markDirty(); draw(); return; }
      if (act === 'save') { await busy(b, save); return; }
      if (act === 'suggest') {
        if (dirty && !(await busy(b, save))) return;
        V2.go('/site/plan/' + encodeURIComponent(plan.id) + '/suggest'); return;
      }
      if (act === 'run' || act === 'run-one') {
        if (dirty && !(await busy(b, save))) return;
        if (!plan.settings.clients.length) { V2.toast(t('Tick at least one machine first.'), 'bad'); return; }
        const only = act === 'run-one' ? [b.dataset.gid] : [];
        const g = only.length ? plan.goals.find((x) => x.id === only[0]) : null;
        const ok = await V2.ask({ title: g ? t('Run one goal: {0}?', V2.goalName(g)) : t('Run {0}?', plan.name),
          body: (plan.tool === 'vperfcheck' || plan.steps.vperfcheck ? t('On {0} it makes and mounts {1}, installs vperfcheck there if it is missing and sets up SSH sign-in from {2} if it is missing. ', plan.settings.clients.join(', '), vmp, first()) : '')
            + t('Test data is written to the cluster and removed afterwards; the machines are put back the way they were. You can stop at any time.'), ok: t('Run') });
        if (!ok) return;
        await busy(b, async () => { await V2.post('/api/v2/plans/' + encodeURIComponent(plan.id) + '/run', { only }); V2.go('/site/run'); });
      }
    });
    on(main, 'input', (e) => { if (e.target.closest('[data-f],[data-g],.pcl')) { read(); markDirty(); } });
    on(main, 'change', (e) => {
      if (e.target.name === 'tool' || e.target.dataset.g || e.target.classList.contains('pcl')) {
        const before = probSig(plan); read(); markDirty();
        if ((e.target.dataset.g === 'target' || e.target.dataset.g === 'minutes') && probSig(plan) === before) return;
        keepFocus(main, draw);
      } else if (e.target.name === 'elbmode' || e.target.dataset.f === 'settings.nfs3.spread_ab') { read(); markDirty(); keepFocus(main, draw); }
      else if (e.target.closest('[data-f]')) { read(); markDirty(); }
    });
  } });

  /* ---------- /site/plan/:id/suggest ---------- */
  const LEVELS = [['change', 'Suggested changes', 'pri'], ['warn', 'Worth a look before you run', 'warn'], ['info', 'Good to know', ''], ['ok', 'Already right', 'ok']];
  V2.route('/site/plan/:id/suggest', { nav: 'plans', site: true, title: 'Suggested settings', render: async (main, params) => {
    const data = await V2.get('/api/v2/plans');
    const found = data.plans.find((p) => p.id === params.id);
    if (!found) { V2.set(main, h`<div class="empty"><h2>${t('This plan is not on this site')}</h2><a class="pri" href="#/site/plans">${t('Back to test plans')}</a></div>`); return; }
    let plan = clone(found);
    lastPlan(plan.id);
    let adv = null;
    const fmtv = (v) => (v == null ? '–' : typeof v === 'boolean' ? (v ? t('on') : t('off')) : typeof v === 'object' ? JSON.stringify(v) : String(v));
    const draw = () => {
      const items = adv.advice || [];
      const applicable = items.filter((a) => a.apply && getPath(plan, planPath(a.apply.path)) !== a.apply.value);
      const real = Object.entries(adv.realistic || {}).filter(([a, r]) => r && r.value != null && plan.goals.some((g) => g.area === a && +g.target > r.value));
      V2.set(main, h`${V2.header({ crumb: V2.crumb(h`<a href="#/site/plans">${t('Test plans')}</a>`, h`<a href="#/site/plan/${encodeURIComponent(plan.id)}">${plan.name}</a>`, t('Suggested settings')),
        title: t('Suggested settings for this plan'),
        lead: t('These suggestions come from VAST\'s published testing best practice and from what the environment check found on this site\'s machines and cluster. Each one says why, so you can explain it to the customer.'),
        actions: h`<a class="btn" href="#/site/preflight">${t('Run the environment check')}</a><button class="btn" data-act="again">${t('Find again')}</button>
          <button class="pri" data-act="all" ${applicable.length ? '' : V2.raw('disabled')}>${t('Apply all changes ({0})', applicable.length)}</button>` })}
        ${!adv.checked ? h`<div class="tile" role="note"><b>${t('No environment check yet')}</b><p class="small muted" style="margin:4px 0 0">${t('Without it the suggestions are general. Run the environment check for advice that fits these machines (their cores, memory, network cards and NFS driver).')}</p></div>` : ''}
        ${real.length ? h`<div class="tile" style="border-color:var(--amber)"><b>${t('Some targets are above what this setup can reach')}</b>
          <ul class="small">${real.map(([a, r]) => h`<li>${t('{0}: realistic about {1}, limited by {2}', t(V2.areaLabel(a)), V2.value(a, r.value), r.limit || '–')}</li>`)}</ul>
          <button class="btn sm" data-act="realistic">${t('Use realistic goals')}</button> <span class="small muted">${t('or add machines to show the cluster\'s own limit')}</span></div>` : ''}
        ${LEVELS.map(([lvl, label, pill]) => { const list = items.filter((a) => a.level === lvl); if (!list.length) return ''; return h`<section class="tile"><h2 class="h">${t(label)} <span class="pill ${pill}">${list.length}</span></h2>
          ${list.map((a) => { const done = a.apply && getPath(plan, planPath(a.apply.path)) === a.apply.value; return h`<div class="row" style="align-items:flex-start" data-id="${a.id}">
            <div style="flex:1;min-width:260px"><b>${a.title}</b>${a.unverified ? h` <span class="pill warn" title="${t('We could not confirm this at a primary source; use your judgement.')}">${t('unverified')}</span>` : ''}
              <div class="why" style="margin-top:6px"><span class="small muted">${t('Why:')}</span> ${a.reason}</div>
              ${a.current != null || a.suggested != null ? h`<div class="small" style="margin-top:6px">${t('Now:')} <span class="mono">${fmtv(a.current != null ? a.current : a.apply ? getPath(plan, planPath(a.apply.path)) : null)}</span> → ${t('Suggested:')} <b class="mono">${fmtv(a.suggested != null ? a.suggested : a.apply && a.apply.value)}</b></div>` : ''}
              ${(a.sources || []).length ? h`<div class="small" style="margin-top:6px">${t('Sources:')} ${a.sources.map((s) => h`<a href="${/^https:\/\//.test(s.url) ? s.url : '#'}" target="_blank" rel="noopener noreferrer">${s.key}</a> `)}</div>` : ''}</div>
            ${a.apply ? (done ? h`<span class="pill ok">${t('applied')}</span>` : h`<button class="btn sm" data-act="apply" data-id="${a.id}">${t('Apply')}</button>`) : ''}</div>`; })}</section>`; })}
        ${!items.length ? h`<div class="empty">${t('No suggestions for this plan.')}</div>` : ''}
        <div><a class="btn" href="#/site/plan/${encodeURIComponent(plan.id)}">${t('Back to the plan')}</a></div>`);
    };
    const load = async () => { adv = await V2.post('/api/v2/advice', { plan }); draw(); };
    const applyAll = async (list) => {
      list.forEach((a) => setPath(plan, planPath(a.apply.path), a.apply.value));
      plan = await savePlan(plan);
      V2.toast(V2.plural(list.length, '{0} change saved in the plan', '{0} changes saved in the plan'), 'ok');
      await load();
    };
    await load();
    on(main, 'click', async (e) => {
      const b = e.target.closest('button[data-act]'); if (!b) return;
      const act = b.dataset.act;
      if (act === 'again') await busy(b, load);
      else if (act === 'apply') { const a = adv.advice.find((x) => x.id === b.dataset.id); if (a && a.apply) await busy(b, () => applyAll([a])); }
      else if (act === 'all') {
        const list = adv.advice.filter((a) => a.apply && getPath(plan, planPath(a.apply.path)) !== a.apply.value);
        const ok = await V2.ask({ title: V2.plural(list.length, 'Apply {0} change?', 'Apply {0} changes?'), body: list.map((a) => a.title).join(' · '), ok: t('Apply all') });
        if (ok) await busy(b, () => applyAll(list));
      } else if (act === 'realistic') {
        const n = plan.goals.filter((g) => { const r = (adv.realistic || {})[g.area]; if (r && r.value != null && +g.target > r.value) { g.target = r.value; return true; } return false; }).length;
        await busy(b, async () => { plan = await savePlan(plan); V2.toast(V2.plural(n, '{0} goal target lowered to what is realistic', '{0} goal targets lowered to what is realistic'), 'ok'); await load(); });
      }
    });
  } });
})();
