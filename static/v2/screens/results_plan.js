/* VAST Test Bench v2 (2.1.26): Results by test plan. Routes: /site/results (the plan that ran last),
   /site/results/plan/:plan (its best run of each goal), /site/results/plan/:plan/:run and .../:run/:goal.
   Pick a plan and a run on top; the page shows the best result per goal against its target, then every phase in the
   order it ran (laid out like Live run), each opening in place to its commands and output per machine.
   The data comes from /api/v2/results/plan (app/plan_results.py). Today's lists stay at /site/results/runs (runs not
   from a plan) and /site/results/compare (Compare runs), both in results.js. */
(function () {
  'use strict';
  const t = V2.t, h = V2.html, $ = V2.$, $$ = V2.$$;

  function styles() {
    if (document.getElementById('rp-style')) return;
    const s = document.createElement('style'); s.id = 'rp-style';
    s.textContent = `
.rp-pick{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-end}
.rp-pick .fld{flex:1 1 280px;min-width:220px}
.rp-bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:12px}
.rp-bar .sp{flex:1}
.rp-ph{border-top:1px solid var(--line2)}
.rp-ph:first-child{border-top:0}
.rp-hd{all:unset;box-sizing:border-box;display:flex;flex-wrap:wrap;align-items:center;gap:12px;width:100%;padding:10px 4px;cursor:pointer;font-size:14px}
.rp-hd:focus-visible{outline:2px solid var(--pri);outline-offset:2px;border-radius:6px}
.rp-hd .nm{flex:1 1 260px;min-width:0}
.rp-hd .nm .small{display:block}
.rp-hd .car{width:14px;color:var(--muted);transition:transform .15s}
.rp-hd[aria-expanded="true"] .car{transform:rotate(90deg)}
.rp-body{padding:0 4px 12px 30px;display:flex;flex-direction:column;gap:10px}
.rp-item{border-left:2px solid var(--line2);padding-left:10px}
.rp-item.kept{border-left-color:var(--cyan)}
.rp-cmd{display:flex;flex-direction:column;gap:6px}
.rp-out{max-height:340px;overflow:auto;white-space:pre-wrap;font-size:12px;margin:0;background:#05080C;border:1px solid var(--line2);border-radius:8px;padding:8px 10px}
.rp-src{font-size:11px}
.rp-ph.bad .rp-hd .nm b{color:#FCA5A5}
.rp-ph.dim{opacity:.7}
.rp-miss{margin:6px 0 0;padding-left:18px}
.rp-part-h{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:8px}
table.rp-best td,table.rp-best th{vertical-align:top}
`;
    document.head.appendChild(s);
  }

  const isoMs = (s) => { if (!s) return NaN; if (typeof s === 'number') return s < 1e12 ? s * 1000 : s; return Date.parse(String(s).replace(/([+-]\d\d)(\d\d)$/, '$1:$2')); };
  const dayTime = (s) => { const m = isoMs(s); return isNaN(m) ? '–' : new Date(m).toLocaleString(V2.locale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }); };
  const day = (s) => { const m = isoMs(s); return isNaN(m) ? '–' : new Date(m).toLocaleDateString(V2.locale(), { month: 'short', day: 'numeric' }); };
  const clock = (s) => { const m = isoMs(s); return isNaN(m) ? '–' : new Date(m).toLocaleTimeString(V2.locale(), { hour: '2-digit', minute: '2-digit' }); };
  const dur = (secs) => {
    if (secs == null) return '';
    const s = Math.round(+secs);
    if (s < 1) return t('under 1 s');
    if (s < 90) return t('{0} s', s);
    if (s < 3600) return t('{0} min', Math.round(s / 60));
    return t('{0} h {1} min', Math.floor(s / 3600), Math.round((s % 3600) / 60));
  };
  const val = (area, v) => (v == null ? '–' : V2.value(area || '', v));
  const goalLabel = (g) => V2.goalName(g) || g.name || '';
  const SRC = { 'recorded with the run': 'recorded with the run', 'round file': 'round file', 'run file': 'run file', 'command log': 'command log', 'run log': 'run log', 'not kept': 'not kept' };
  const srcPill = (lbl) => (lbl ? h`<span class="pill rp-src">${t(SRC[lbl] || lbl)}</span>` : '');
  const ST = { ok: ['ok', 'done'], warn: ['warn', 'passed with warnings'], failed: ['bad', 'failed'], stopped: ['warn', 'stopped'],
    not_started: ['', 'not started'], skipped: ['', 'skipped'], running: ['run', 'running'], pending: ['', 'not started'] };
  const stPill = (st) => { const [c, l] = ST[st] || ['', st || '']; return h`<span class="pill ${c}">${t(l)}</span>`; };
  const goalPill = (p) => (p.status === 'ok' ? h`<span class="pill ok">${t('met')}</span>` : p.status === 'warn' ? h`<span class="pill warn">${t('below')}</span>` : stPill(p.status));
  const bestPill = (b) => (b.status !== 'done' || b.value == null ? h`<span class="pill">${t('not measured')}</span>` : b.reached ? h`<span class="pill ok">${t('met')}</span>` : h`<span class="pill warn">${t('below')}</span>`);
  const protoName = (p) => (p ? V2.protoLabel(p) : '');
  const machinesTxt = (n) => (n ? V2.plural(n, '{0} machine', '{0} machines') : '');

  /* The name of a phase, as the person reads it */
  function phaseName(p) {
    const pr = protoName(p.proto);
    switch (p.key) {
      case 'env_check': return t('Environment check');
      case 'vperfcheck': return t('VAST health check (vperfcheck)');
      case 'services': return t('Start the elbencho service');
      case 'mount': return p.name === 'Check the folder' ? t('Check the folder') : pr ? (p.machines ? V2.plural(p.machines, 'Mount {1} on {0} machine', 'Mount {1} on {0} machines', pr) : t('Mount {0}', pr)) : t('Mount');
      case 'readahead': return pr ? t('Read-ahead for {0}', pr) : t('Read-ahead');
      case 'dataset': return t('Write the read files');
      case 'laydown': return t('Lay down the read files');
      case 'cool': return t('Cool-down');
      case 'settle': return t('Settle wait');
      case 'cleanup': return pr ? t('Clean up {0} and put the machines back', pr) : t('Clean up and put the machines back');
      case 'cleanup_files': return t('Delete the test files');
      case 'vpc_setup': return t('Get vperfcheck ready');
      case 'vpc_collect': return t('Collect the vperfcheck results');
      case 'setup': return t('Look at the machines');
      case 'other_after': return t('Other commands');
      case 'goal': return goalLabel({ protocol: p.proto, area: p.area, name: p.name });
      default: return p.name || p.key;
    }
  }
  /* The short line under a goal phase's name: rounds, timed runs or the profile, and its time */
  function goalLine(p) {
    const n = (p.items || []).length;
    const bits = [];
    if (p.tool === 'fio') bits.push(n ? V2.plural(n, '{0} timed run of the same command', '{0} timed runs of the same command') : '');
    else if (p.tool === 'vperfcheck') bits.push(p.profile || ((p.items || [])[0] || {}).name || '');
    else bits.push(n ? V2.plural(n, '{0} round', '{0} rounds') : '');
    if (p.minutes) bits.push(V2.fmt.mins(p.minutes));
    if (p.value != null) bits.push(p.tool === 'fio' ? t('median {0}', val(p.area, p.value)) : p.tool === 'vperfcheck' ? val(p.area, p.value) : t('steady {0}', val(p.area, p.value)));
    if (p.tool === 'fio' && n) bits.push(t('no tuning'));
    return bits.filter(Boolean).join(' · ');
  }

  function cmdBlock(c, ctx) {
    const head = [c.machine || t('the app'), c.exit_code != null ? t('exit {0}', c.exit_code) : '', c.secs != null ? dur(c.secs) : ''].filter(Boolean).join(' · ');
    return h`<div class="rp-cmd">
      <div class="small muted">${head}${c.error ? h` · <span style="color:var(--red)">${c.error}</span>` : ''}</div>
      ${c.command ? V2.cmdCard(c.command, { keys: false }) : ''}
      ${c.output ? h`<pre class="rp-out" tabindex="0">${c.output}</pre>` : h`<div class="small muted">${c.ref ? t('No output.') : t('Output not kept.')}</div>`}
      ${c.truncated && c.ref ? h`<div><button class="btn sm" data-full="${JSON.stringify(Object.assign({ plan: ctx.plan, run: ctx.run }, c.ref))}">${t('Show the whole output')}</button></div>` : ''}</div>`;
  }
  const itemName = (it) => (it.kind === 'round' && it.n != null ? t('Round {0}', it.n) : it.kind === 'run' && it.n != null && it.of ? t('Run {0} of {1}', it.n, it.of) : it.name || '');
  function itemHtml(it, p, ctx, open) {
    const vtxt = it.value != null ? val(p.area, it.value) : '';
    const marks = [it.kept ? h`<span class="pill pri">${p.tool === 'fio' ? t('median run') : t('kept')}</span>` : '', it.same ? h`<span class="pill">${t('same settings')}</span>` : '',
      it.round_kind === 'baseline' ? h`<span class="pill base">${t('baseline')}</span>` : '', it.round_kind === 'spread_ab' ? h`<span class="pill">${t('comparison')}</span>` : ''];
    return h`<div class="rp-item${it.kept ? ' kept' : ''}">
      <button class="rp-hd" type="button" aria-expanded="${open ? 'true' : 'false'}" data-tog><span class="car" aria-hidden="true">▸</span>
        <span class="nm"><b>${itemName(it)}</b>${it.detail ? h` · <span class="muted">${it.detail}</span>` : ''} ${marks}
          ${it.note ? h`<span class="small muted">· ${t(it.note)}</span>` : ''}</span>
        ${vtxt ? h`<b class="mono">${vtxt}</b>` : ''}<span class="small muted">${machinesTxt(it.machines)}</span>
        ${srcPill(it.source_label)}${it.status && it.status !== 'ok' ? stPill(it.status) : ''}</button>
      <div class="rp-body"${open ? '' : V2.raw(' hidden')}>
        ${(it.why || []).length ? h`<div class="stack">${it.why.map((w) => h`<div class="why">${V2.tmsg(w)}</div>`)}</div>` : ''}
        ${it.limit ? h`<div class="small muted">${t('Limited by: {0}', V2.tmsg(it.limit))}</div>` : ''}
        ${(it.commands || []).length ? (it.commands || []).map((c) => cmdBlock(c, ctx)) : h`<div class="small muted">${t('No commands kept for this one.')}</div>`}</div></div>`;
  }
  function phaseHtml(p, i, ctx, open) {
    const name = phaseName(p);
    const sub = p.key === 'goal' ? goalLine(p) : p.detail || '';
    const bad = p.status === 'failed';
    const keptIdx = (p.items || []).findIndex((it) => it.kept);
    const openItem = keptIdx >= 0 ? keptIdx : (p.items || []).length ? (p.items || []).length - 1 : -1;
    return h`<div class="rp-ph${bad ? ' bad' : ''}${p.status === 'not_started' ? ' dim' : ''}" data-ph="${i}" data-key="${p.key}" data-goal="${p.goal_id || ''}" data-st="${p.status}" id="ph-${ctx.part}-${i}">
      <button class="rp-hd" type="button" aria-expanded="${open ? 'true' : 'false'}" data-tog><span class="car" aria-hidden="true">▸</span>
        <span class="muted small" style="width:20px">${i + 1}</span>
        <span class="nm"><b>${name}</b>${sub ? h`<span class="small muted">${sub}</span>` : ''}${p.other_best ? h`<span class="small" style="color:var(--amber)">${t('Not this goal\'s best run: its best is in the other part below.')}</span>` : ''}</span>
        <span class="small muted">${machinesTxt(p.machines)}</span><span class="small muted">${p.started ? clock(p.started * 1000) : ''}${p.secs != null ? ' · ' + dur(p.secs) : ''}</span>
        ${p.status === 'not_started' ? '' : srcPill(p.source_label)}${p.key === 'goal' ? goalPill(p) : stPill(p.status)}</button>
      <div class="rp-body"${open ? '' : V2.raw(' hidden')}>
        ${p.note ? h`<div class="small muted">${t(p.note)}</div>` : ''}
        ${p.error ? h`<div class="why" style="border-left-color:var(--red)">${V2.errorHtml(p.error)}</div>` : ''}
        ${p.key === 'goal' && p.status === 'not_started' ? h`<div class="small muted">${t('Not started: the run ended before this goal.')}</div>` : ''}
        ${p.key === 'goal' && p.value != null ? h`<div>${t('Result {0}, target {1}', val(p.area, p.value), val(p.area, p.target))} ${goalPill(p)}
          <button class="btn sm" type="button" data-detail="${p.goal_id}">${p.tool === 'elbencho' ? t('Rounds chart and reasons') : t('Goal details')}</button></div><div data-detail-box="${p.goal_id}"></div>` : ''}
        ${(p.commands || []).map((c) => cmdBlock(c, ctx))}
        ${(p.items || []).map((it, k) => itemHtml(it, p, ctx, open && k === openItem))}
        ${!(p.commands || []).length && !(p.items || []).length && p.status !== 'not_started' && !p.note && p.key !== 'goal' ? h`<div class="small muted">${p.key === 'cool' || p.key === 'settle' ? t('Nothing runs here: the cluster rests. From the run log.') : t('No commands kept for this phase.')}</div>` : ''}</div></div>`;
  }

  function bannerHtml(part, page) {
    if (part.fail) {
      const f = part.fail;
      const where = f.phase ? (f.key === 'goal' ? goalLabel({ protocol: f.proto, name: f.phase }) : phaseName({ key: f.key, proto: f.proto, name: f.phase })) : '';
      return h`<div class="why" style="border-left-color:var(--red)" role="alert"><b>${where ? (f.machine ? t('Failed at: {0} on {1}.', where, f.machine) : t('Failed at: {0}.', where)) : t('The run failed.')}</b>
        ${f.message ? h` <span class="mono">${f.message}</span>.` : ''} ${f.measured ? t('Goals measured before it are shown.') : t('Nothing was measured.')}
        ${f.error && f.error !== f.message ? h`<div class="small" style="margin-top:6px">${V2.errorHtml(f.error)}</div>` : ''}</div>`;
    }
    if (part.stop) {
      const s = part.stop;
      const where = s.phase ? (s.key === 'goal' ? goalLabel({ protocol: s.proto, name: s.phase }) : phaseName({ key: s.key, proto: s.proto, name: s.phase })) : '';
      return h`<div class="why" style="border-left-color:var(--amber)" role="status"><b>${where ? (s.item ? t('Stopped at {0}, during {1}, {2}.', clock(s.at * 1000), where, s.item) : t('Stopped at {0}, during {1}.', clock(s.at * 1000), where)) : t('Stopped at {0}.', clock(s.at * 1000))}</b>
        ${s.measured.length ? ' ' + t('Measured: {0}.', s.measured.join(', ')) : ''} ${s.not_finished.length ? ' ' + t('Not finished: {0}.', s.not_finished.join(', ')) : ''}</div>`;
    }
    return '';
  }

  function bestHtml(page) {
    const tool = page.plan.tool;
    const head = tool === 'fio' ? [t('Median of 3 runs'), t('Runs varied by')] : tool === 'vperfcheck' ? [t('Result'), t('vperfcheck')] : [t('Steady result'), t('Rounds varied by')];
    return h`<section class="tile" aria-labelledby="rpBestH"><h2 class="h" id="rpBestH">${t('Best result per goal')}</h2>
      <div style="overflow-x:auto"><table class="rp-best"><thead><tr><th>${t('Goal')}</th><th>${head[0]}</th><th>${t('Target')}</th><th>${head[1]}</th><th></th><th>${t('From')}</th></tr></thead><tbody>
      ${page.best.map((b) => h`<tr data-best="${b.goal_id}"><td><a href="#" data-goto="${b.goal_id}" data-run="${b.run_id}">${goalLabel(b)}</a></td>
        <td><b>${val(b.area, b.value)}</b></td><td>${val(b.area, b.target)}</td>
        <td class="small">${tool === 'vperfcheck' ? t('one run') : b.spread_pct != null && b.steady_rounds ? (tool === 'fio' ? V2.plural(b.steady_rounds, '{1} % over {0} run', '{1} % over {0} runs', V2.fmt.num(b.spread_pct, 1)) : V2.plural(b.steady_rounds, '{1} % over {0} round', '{1} % over {0} rounds', V2.fmt.num(b.spread_pct, 1))) : '–'}</td>
        <td>${bestPill(b)}${b.error && b.status !== 'done' ? h`<div class="small muted">${V2.tmsg(b.error)}</div>` : ''}</td><td class="small">${dayTime(b.run_started)}</td></tr>`)}
      </tbody></table></div></section>`;
  }

  async function render(main, p) {
    styles();
    const here = location.hash;      // the person may leave before the data comes: then draw nothing over the next screen
    const left = () => location.hash !== here || !main.isConnected;
    let list;
    try { list = await V2.get('/api/v2/results/plans'); } catch (e) { return; }
    if (left()) return;
    const plans = list.plans || [];
    const withRuns = plans.filter((x) => x.runs);
    const live = list.running;
    if (!withRuns.length) {
      V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Results')), title: t('Results') })}
        ${live ? h`<div class="tile"><span class="dot run" aria-hidden="true"></span> ${t('{0} is running now.', live.plan_name)} <a href="#/site/run">${t('Watch the live run')}</a></div>` : ''}
        <div class="empty"><p>${t('No test plan has run on this site yet. Run a plan and its results, with every phase and command, show here.')}</p>
          <a class="pri" href="#/site/plans">${t('Open test plans')}</a></div>
        <p class="small"><a href="#/site/results/runs" id="rpOther">${t('Runs not from a plan')}</a></p>`);
      return;
    }
    const pid = p.plan && plans.some((x) => x.id === p.plan) ? p.plan : withRuns[0].id;
    const runPick = p.run || 'best';
    let page;
    try { page = await V2.get('/api/v2/results/plan?plan=' + encodeURIComponent(pid) + '&run=' + encodeURIComponent(runPick)); } catch (e) { return; }
    if (left()) return;
    const planOpt = (x) => `${x.name}${x.deleted ? ' ' + t('(deleted plan)') : ''} · ${x.tool} · ${x.last_run ? t('last run {0}', day(x.last_run)) : t('not run yet')}`;
    const bestRun = page.best_runs.length === 1 ? page.runs.find((r) => r.run_id === page.best_runs[0]) : null;
    const runOpt = (r) => (r.status === 'done' ? V2.plural(r.total, '{1} · {2} of {0} goal met', '{1} · {2} of {0} goals met', dayTime(r.started), r.met)
      : t('{0} · {1}', dayTime(r.started), t(r.status === 'failed' ? 'failed' : r.status === 'stopped' ? 'stopped' : r.status)));
    const bestOpt = bestRun ? t('Best: {0}', runOpt(bestRun)) : t('Best per goal: {0}', page.best_runs.map((id) => dayTime((page.runs.find((r) => r.run_id === id) || {}).started)).join(' + '));
    const ctx = { plan: pid };

    V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Results')), title: t('Results'),
      lead: t('Pick a test plan and a run: the best result per goal, then every phase in the order it ran. Open a phase to read its commands and output.') })}
      ${live ? h`<div class="tile"><span class="dot run" aria-hidden="true"></span> ${t('{0} is running now. Its results show here when it ends.', live.plan_name)} <a href="#/site/run">${t('Watch the live run')}</a></div>` : ''}
      <section class="tile" aria-label="${t('Pick a plan and a run')}">
        <div class="rp-pick">
          <label class="fld">${t('Test plan')}<input class="in" id="rpPlanQ" type="search" placeholder="${t('Type to filter')}" aria-label="${t('Filter the plans')}" autocomplete="off">
            <select class="in" id="rpPlan">${plans.map((x) => h`<option value="${x.id}"${x.id === pid ? V2.raw(' selected') : ''}${x.runs ? '' : V2.raw(' disabled')}>${planOpt(x)}</option>`)}</select></label>
          <label class="fld">${t('Run')}<select class="in" id="rpRun"><option value="best"${page.pick === 'best' ? V2.raw(' selected') : ''}>${bestOpt}</option>
            ${page.runs.map((r) => h`<option value="${r.run_id}"${page.pick === r.run_id ? V2.raw(' selected') : ''}>${runOpt(r)}</option>`)}</select></label>
        </div>
        <div class="rp-bar">
          <button class="btn" id="rpRunbook" data-runbook="${page.parts.length === 1 ? page.parts[0].run_id : ''}"${page.best.some((b) => b.status === 'done' && b.value != null) ? '' : V2.raw(' disabled')}>${t('Export runbook')}</button>
          <a class="btn" id="rpZip" href="/api/v2/results/plan/download?plan=${encodeURIComponent(pid)}&run=${encodeURIComponent(page.pick)}" download>${t('Download all logs and results')}</a>
          <button class="btn" id="rpReport">${t('Make report')}</button>
          <span class="sp"></span><a class="btn sm" href="#/site/results/compare" id="rpCompare">${t('Compare runs')}</a>
          ${page.plan.deleted ? '' : h`<a class="btn sm" href="#/site/plan/${encodeURIComponent(pid)}">${t('Open the plan')}</a>`}</div>
      </section>
      <div id="rpBanners" class="stack">${page.parts.map((part) => bannerHtml(part, page))}</div>
      ${bestHtml(page)}
      ${page.split ? h`<div class="why">${t('The best results come from different runs, so the phases are listed per run, with the run named on each part.')}</div>` : ''}
      ${page.parts.map((part, pi) => { const pctx = Object.assign({}, ctx, { run: part.run_id, part: pi }); const goals = part.phases.filter((x) => x.key === 'goal');
        return h`<section class="tile rp-part" data-part="${pi}" aria-labelledby="rpPh${pi}">
        <div class="rp-part-h"><h2 class="h" id="rpPh${pi}" style="margin:0">${page.split ? t('Every phase of the run of {0}', dayTime(part.started)) : t('Every phase, in the order it ran')}</h2>
          ${page.split && part.best_for ? h`<span class="small muted">${t('best run for: {0}', part.best_for.join(', '))}</span>` : ''}
          <span style="flex:1"></span>
          <div class="tabs" role="group" aria-label="${t('Show')}">
            <button class="btn sm" data-filter="all" aria-pressed="true">${t('All phases')}</button>
            ${goals.map((g) => h`<button class="btn sm" data-filter="goal:${g.goal_id}" aria-pressed="false">${t('{0} only', phaseName(g))}</button>`)}
            <button class="btn sm" data-filter="bad" aria-pressed="false">${t('Only problems')}</button></div></div>
        <div class="steps" aria-hidden="true">${part.phases.map((x) => h`<span class="seg ${x.status === 'ok' ? 'ok' : x.status === 'failed' ? 'bad' : x.status === 'running' ? 'run' : ''}" style="${x.status === 'warn' || x.status === 'stopped' ? 'background:var(--amber)' : ''}" title="${phaseName(x)}"></span>`)}</div>
        <div class="rp-list" style="margin-top:8px">${part.phases.map((x, i) => phaseHtml(x, i, pctx, false))}</div>
        ${part.hidden ? h`<p class="small muted" style="margin:8px 0 0">${V2.plural(part.hidden, '{0} command that only watched a round (live figures, CPU, port counters) is left out.', '{0} commands that only watched the rounds (live figures, CPU, port counters) are left out.')}</p>` : ''}
        ${(part.missing || []).length ? h`<div style="margin-top:10px"><div class="small"><b>${t('What this run did not keep')}</b></div><ul class="small muted rp-miss">${part.missing.map((m) => h`<li>${t(m)}</li>`)}</ul></div>` : ''}
        ${(part.notes || []).length ? h`<details style="margin-top:8px"><summary class="small">${t('Notes from the run')}</summary><ul class="small muted rp-miss">${part.notes.map((m) => h`<li>${V2.tmsg(m)}</li>`)}</ul></details>` : ''}
        </section>`; })}
      <p class="small"><a href="#/site/results/runs" id="rpOther">${t('Runs not from a plan')}</a> · <a href="#/site/results/compare">${t('Compare runs')}</a> · <a href="#" id="rpBestAll">${t('Runbook of the best runs (every plan)')}</a></p>`);

    /* plan picker: type to filter, pick to open */
    const sel = $('#rpPlan', main), q = $('#rpPlanQ', main);
    q.addEventListener('input', () => {
      const s = q.value.trim().toLowerCase();
      $$('option', sel).forEach((o) => { o.hidden = !(!s || o.textContent.toLowerCase().includes(s)); });
    });
    /* Enter opens the first plan that matches */
    q.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const first = $$('option', sel).find((o) => !o.hidden && !o.disabled);
      if (first && first.value !== pid) V2.go('/site/results/plan/' + encodeURIComponent(first.value));
    });
    sel.onchange = () => V2.go('/site/results/plan/' + encodeURIComponent(sel.value));
    $('#rpRun', main).onchange = (e) => V2.go('/site/results/plan/' + encodeURIComponent(pid) + (e.target.value === 'best' ? '' : '/' + encodeURIComponent(e.target.value)));

    /* the bar */
    $('#rpRunbook', main).onclick = () => {
      if (!V2.openRunbook) return;
      if (page.parts.length === 1) V2.openRunbook('run_id=' + encodeURIComponent(page.parts[0].run_id));
      else V2.openRunbook('best=1&plan=' + encodeURIComponent(pid));
    };
    $('#rpReport', main).onclick = () => { sessionStorage.setItem('vtb.rp.pick', JSON.stringify(page.best_runs)); V2.go('/site/report'); };
    $('#rpBestAll', main).onclick = (e) => { e.preventDefault(); if (V2.openRunbook) V2.openRunbook('best=1'); };

    /* open and close phases and rounds in place; whole outputs and goal details on demand */
    const onClick = async (e) => {
      const tog = e.target.closest('[data-tog]');
      if (tog && main.contains(tog)) {
        const body = tog.nextElementSibling, open = tog.getAttribute('aria-expanded') !== 'true';
        tog.setAttribute('aria-expanded', String(open)); body.hidden = !open;
        if (open && tog.parentElement.classList.contains('rp-ph')) {     // a goal opens on its kept round (or the last one)
          const items = $$(':scope > .rp-body > .rp-item', tog.parentElement);
          if (items.length && !items.some((it) => $('.rp-hd', it).getAttribute('aria-expanded') === 'true')) {
            const k = items.find((it) => it.classList.contains('kept')) || items[items.length - 1];
            const hd = $('.rp-hd', k); hd.setAttribute('aria-expanded', 'true'); hd.nextElementSibling.hidden = false;
          }
        }
        return;
      }
      const full = e.target.closest('[data-full]');
      if (full) {
        const ref = JSON.parse(full.dataset.full);
        const qs = Object.entries(ref).filter(([, v]) => v != null).map(([k, v]) => encodeURIComponent(k === 'id' ? 'id' : k) + '=' + encodeURIComponent(v)).join('&');
        full.disabled = true;
        try {
          const r = await V2.get('/api/v2/results/plan/output?' + qs);
          const pre = full.closest('.rp-cmd').querySelector('.rp-out'); if (pre) pre.textContent = r.output;
          full.remove();
        } catch (err) { full.disabled = false; }
        return;
      }
      const det = e.target.closest('[data-detail]');
      if (det && V2.goalDetail) {
        const part = det.closest('.rp-part'), box = part && $$('[data-detail-box]', part).find((b) => b.dataset.detailBox === det.dataset.detail);
        if (!box) return;
        if (box.dataset.open) { box.innerHTML = ''; delete box.dataset.open; return; }
        box.dataset.open = '1';
        V2.set(box, h`<div class="muted small">${t('Loading…')}</div>`);
        const run = page.parts[+part.dataset.part].run_id;
        await V2.goalDetail(box, { plan: pid, run, goal: det.dataset.detail }, true);
        return;
      }
      const go = e.target.closest('[data-goto]');
      if (go) { e.preventDefault(); openGoal(go.dataset.goto, go.dataset.run); return; }
      const f = e.target.closest('[data-filter]');
      if (f) {
        const part = f.closest('.rp-part');
        $$('[data-filter]', part).forEach((b) => b.setAttribute('aria-pressed', String(b === f)));
        const v = f.dataset.filter;
        $$('.rp-ph', part).forEach((ph) => {
          const st = ph.dataset.st;
          ph.hidden = v === 'all' ? false : v === 'bad' ? !(st === 'failed' || st === 'stopped' || st === 'warn' || ph.querySelector('.rp-item .pill.bad')) : ph.dataset.goal !== v.slice(5);
        });
      }
    };
    /* <main> stays from screen to screen: the listener goes when this screen does */
    main.addEventListener('click', onClick);
    V2.onLeave(() => main.removeEventListener('click', onClick));
    function openGoal(gid, rid) {
      const part = $$('.rp-part', main).find((x) => page.parts[+x.dataset.part].run_id === rid) || $('.rp-part', main);
      const ph = part && $$('.rp-ph', part).find((x) => x.dataset.goal === gid);
      if (!ph) return;
      const hd = $('.rp-hd', ph);
      if (hd.getAttribute('aria-expanded') !== 'true') hd.click();
      ph.scrollIntoView({ block: 'start' }); hd.focus();
    }
    if (p.goal) openGoal(p.goal, page.parts.length === 1 ? page.parts[0].run_id : (page.best.find((b) => b.goal_id === p.goal) || {}).run_id);

    /* a run going on for this plan: reload when it ends */
    if (live && live.plan_id === pid) {
      V2.every(10000, async () => { const l = await V2.get('/api/v2/results/plans', { quiet: true }); if (!l.running) { V2.reload(); return false; } return true; });
    }
  }

  V2.route('/site/results', { nav: 'results', site: true, title: 'Results', render: (main) => render(main, {}) });
  V2.route('/site/results/plan/:plan', { nav: 'results', site: true, title: 'Results', render: (main, p) => render(main, p) });
  V2.route('/site/results/plan/:plan/:run', { nav: 'results', site: true, title: 'Results', render: (main, p) => render(main, p) });
  V2.route('/site/results/plan/:plan/:run/:goal', { nav: 'results', site: true, title: 'Results', render: (main, p) => render(main, p) });
})();
