/* 2.1.26: Results by test plan. Pick a plan and a run on top; the best result per goal; every phase in the order it
   ran, each opening in place to its commands and output (2 clicks from the menu); old Goal result addresses land here;
   Runs not from a plan and Compare runs stay reachable; a failed and a stopped run say where.
   Needs jsdom and the app running against the mock site with finished plan runs (tests/e2e_mock.py makes them).
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_results_plan.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const errors = [];
const api = async (p) => (await fetch(new URL(p, base))).json();
async function open(hash) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/' + hash, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', 'en'); w.localStorage.setItem('vtb.adv', '0');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; });
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.close = function () { this.open = false; });
      w.URL.createObjectURL = () => 'blob:x'; w.URL.revokeObjectURL = () => {};
    } });
  await new Promise((r) => dom.window.addEventListener('load', r));
  return dom;
}
const waitFor = async (fn, ms = 15000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };
const ts = (s) => Date.parse(String(s).replace(/([+-]\d\d)(\d\d)$/, '$1:$2'));

(async () => {
  const list = await api('/api/v2/results/plans');
  const withRuns = list.plans.filter((p) => p.runs);
  check('the picker list comes newest run first', withRuns.every((p, i) => i === 0 || ts(p.last_run) <= ts(withRuns[i - 1].last_run)), withRuns.map((p) => p.last_run).join(' '));
  /* 1. from the menu: Results opens on the plan that ran last */
  const dom = await open('#/site'); const w = dom.window, doc = w.document; const $ = (s) => doc.querySelector(s); const $$ = (s) => [...doc.querySelectorAll(s)];
  const nav = await waitFor(() => $$('nav a.nv').find((a) => a.getAttribute('href') === '#/site/results'));
  nav.click();                                                             // click 1
  const sel = await waitFor(() => $('#rpPlan'));
  check('Results opens on the plan that ran last', sel && sel.value === withRuns[0].id, sel && sel.value + ' vs ' + withRuns[0].id);
  const opts = sel ? [...sel.options] : [];
  check('each plan in the picker shows its tool and last run date', opts.length === list.plans.length && opts.every((o) => / · (elbencho|fio|vperfcheck) · (last run|not run yet)/.test(o.textContent)), opts.map((o) => o.textContent).slice(0, 3).join(' | '));
  const shown = sel.value;
  const q = $('#rpPlanQ');
  q.value = withRuns[withRuns.length - 1].name.slice(0, 6); q.dispatchEvent(new w.Event('input'));
  check('typing filters the plans', opts.some((o) => o.hidden) && opts.some((o) => !o.hidden), opts.filter((o) => !o.hidden).length + ' shown');
  q.value = ''; q.dispatchEvent(new w.Event('input'));
  const run = $('#rpRun');
  check('the run picker starts with the best run, then every run newest first', run && /^Best/.test(run.options[0].textContent) && run.options.length >= 2, run && [...run.options].map((o) => o.textContent).join(' | '));
  check('the bar has Export runbook, Download all logs and results and Make report', /Export runbook/.test(($('#rpRunbook') || {}).textContent) && /Download all logs and results/.test(($('#rpZip') || {}).textContent) && /Make report/.test(($('#rpReport') || {}).textContent));
  check('filtering does not change the plan shown', sel.value === shown);
  const page = await api('/api/v2/results/plan?plan=' + encodeURIComponent(shown));
  check('the best result per goal shows every goal with its target', $$('table.rp-best tbody tr').length === page.best.length && page.best.length > 0);
  check('every phase shows, in the order it ran', $$('.rp-ph').length === page.parts.reduce((a, p) => a + p.phases.length, 0) && $$('.rp-ph').length > 2);
  /* 2. one more click: a phase with commands opens in place to its command and output */
  const phIdx = page.parts[0].phases.findIndex((p) => p.commands.length && p.commands[0].output);
  const ph = $$('.rp-part')[0].querySelectorAll('.rp-ph')[phIdx];
  ph.querySelector('.rp-hd').click();                                       // click 2
  await sleep(100);
  const body = ph.querySelector('.rp-body');
  check('2 clicks: a phase opens in place to its command and output (no Advanced mode)', !body.hidden && body.querySelector('.cmd') && body.querySelector('.rp-out') && body.querySelector('.rp-out').textContent.trim().length > 0,
    ph.textContent.slice(0, 80));
  check('each phase names where its data came from', $$('.rp-ph .rp-src').length >= $$('.rp-ph').filter((x) => x.dataset.st !== 'not_started').length - 2);
  /* a goal opens on its kept round with its command and output */
  const g = $$('.rp-ph[data-key="goal"]').find((x) => x.querySelector('.rp-item'));
  g.querySelector('.rp-hd').click(); await sleep(100);
  const openItem = g.querySelector('.rp-item .rp-hd[aria-expanded="true"]');
  check('a goal opens on its kept round, run or profile run with its command', openItem && !openItem.nextElementSibling.hidden && openItem.nextElementSibling.querySelector('.cmd'));
  /* filter */
  const only = $$('[data-filter^="goal:"]')[0];
  only.click(); await sleep(50);
  check('"<goal> only" shows that goal alone', $$('.rp-part')[0].querySelectorAll('.rp-ph:not([hidden])').length === 1);
  $$('[data-filter="all"]')[0].click();
  /* Export runbook calls the runbook of the run shown */
  $('#rpRunbook').click();
  const dlg = await waitFor(() => doc.querySelector('dialog #rbText') && doc.querySelector('dialog'));
  check('Export runbook opens the runbook of the run shown', dlg && /^# Runbook/.test(dlg.querySelector('#rbText').textContent));
  if (dlg) dlg.querySelector('[data-close]').click();
  /* the zip */
  const zr = await fetch(new URL($('#rpZip').getAttribute('href'), base));
  const zb = Buffer.from(await zr.arrayBuffer());
  check('Download all logs and results is one .zip', zr.ok && zb.subarray(0, 2).toString() === 'PK' && /\.zip"/.test(zr.headers.get('content-disposition') || ''), zr.status);
  /* Make report ticks the run(s) shown */
  $('#rpReport').click();
  await waitFor(() => doc.querySelector('#rpRuns'));
  const ticked = $$('#rpRuns input[data-run]:checked').map((x) => x.dataset.run);
  check('Make report opens Reports with the run shown ticked', ticked.length && ticked.every((id) => page.best_runs.includes(id)), ticked.join(','));
  /* the old Goal result address lands on the new page with that goal open */
  const p0 = page.parts[0], g0 = p0.phases.find((x) => x.key === 'goal' && x.items.length);
  w.location.hash = '#/site/goal/' + [shown, p0.run_id, g0.goal_id].map(encodeURIComponent).join('/');
  const landed = await waitFor(() => /#\/site\/results\/plan\//.test(w.location.hash) && $('#rpPlan') && $$('.rp-ph[data-goal="' + g0.goal_id + '"] > .rp-hd[aria-expanded="true"]').length);
  check('an old Goal result address opens Results with the plan, run and goal open', !!landed, w.location.hash);
  const detBtn = await waitFor(() => $('.rp-ph[data-goal="' + g0.goal_id + '"] [data-detail]'));
  if (detBtn) { detBtn.click(); }
  check('a goal row opens its rounds chart and reasons here', !!(await waitFor(() => $('[data-detail-box] #grRounds') && !/Loading the rounds/.test($('[data-detail-box] #grRounds').textContent))));
  /* Runs not from a plan and Compare runs */
  w.location.hash = '#/site/results/runs';
  const tabs = await waitFor(() => $('#rsSrc'));
  check('Runs not from a plan keeps today\'s list (consoles, vperfcheck, rounds), without plan cards', tabs && !tabs.querySelector('[data-src="plans"]') && tabs.querySelector('[data-src="console"]') && !$('.rs-run'));
  w.location.hash = '#/site/results/compare';
  check('Compare runs stays', !!(await waitFor(() => $('#rsCompare #rsCmpH'))));
  /* a failed and a stopped run */
  for (const want of ['failed', 'stopped']) {
    let hit = null;
    for (const p of withRuns) {
      const d = await api('/api/v2/results/plan?plan=' + encodeURIComponent(p.id));
      const r = d.runs.find((x) => x.status === want);
      if (r) { hit = { p, r }; break; }
    }
    if (!hit) { console.log('skip ' + want + ': no such run on this site'); continue; }
    w.location.hash = '#/site/results/plan/' + encodeURIComponent(hit.p.id) + '/' + encodeURIComponent(hit.r.run_id);
    const ban = await waitFor(() => $('#rpBanners .why') && $('#rpRun') && $('#rpRun').value === hit.r.run_id && $('#rpBanners .why'));
    check(`a ${want} run says ${want === 'failed' ? 'where it failed' : 'when and during which phase it stopped'}`, ban && (want === 'failed' ? /Failed at|The run failed/.test(ban.textContent) : /Stopped at \S+/.test(ban.textContent)), ban && ban.textContent.trim().slice(0, 160));
    if (want === 'failed') check('goals after the failure read not started', $$('.rp-ph[data-key="goal"]').some((x) => x.dataset.st === 'not_started') || $$('.rp-ph[data-key="goal"]').length === 0 || $$('.rp-ph[data-key="goal"]').every((x) => x.dataset.st !== 'ok'));
  }
  const errs = errors.filter((e) => !/Not implemented: HTMLCanvasElement|Could not load (link|script)/.test(e));
  check('no page errors', !errs.length, errs.join(' / '));
  dom.window.close();
  console.log(fails ? `${fails} check(s) failed` : 'all checks passed');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
