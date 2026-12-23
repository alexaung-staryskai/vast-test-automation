/* 2.1.3: a running test and the consoles survive a page refresh and moving between screens. Starts a short fio
   plan on the mock site from the plan editor's bottom Run plan button, reloads the page during the run, moves to
   other screens and back, and checks the console reattaches with its text. The plan is deleted at the end.
   Needs jsdom and the app running against the mocks (./run.sh dev/mock-site) with both consoles connected.
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_persist.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => { const r = await fetch(new URL(p, base), o); return r.json(); };
const post = (p, b) => api(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
const errors = [];

/* one browser tab: a new JSDOM is a page reload */
async function openTab(hash) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  vc.on('error', (...a) => errors.push('console.error: ' + a.map(String).join(' ')));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/' + (hash || ''), runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', 'en');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; });
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.close = function () { this.open = false; });
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
    } });
  const w = dom.window, doc = w.document;
  await new Promise((r) => w.addEventListener('load', r));
  const $ = (s, root) => (root || doc).querySelector(s);
  const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const waitFor = async (fn, ms = 8000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };
  const go = async (route) => { w.location.hash = '#' + route; await sleep(300); await waitFor(() => $('main h1')); await sleep(1500); };
  await waitFor(() => $('main h1')); await sleep(1500);
  return { w, doc, $, text, waitFor, go, close: () => w.close() };
}

(async () => {
  const sess = await api('/api/sessions');
  const names = sess.filter((s) => s.status === 'connected').map((s) => s.name);
  check('both consoles connected before the test', names.includes('client-01') && names.includes('client-02'), names.join(','));
  const pr0 = await api('/api/v2/plan-run');
  if (pr0.run && pr0.run.status === 'running') { console.log('a plan is already running; stop it first'); process.exit(2); }
  const saved = await post('/api/v2/plans', { plan: { name: 'Persist check', tool: 'fio', steps: { env_check: false, vperfcheck: false },
    goals: [{ protocol: 'nfs3', area: 'write_tp', target: 8, minutes: 1 }, { protocol: 'nfs3', area: 'read_tp', target: 8, minutes: 1 }],
    settings: { clients: ['client-01', 'client-02'] } } });
  const pid = saved.plan && saved.plan.id;
  check('plan saved for the test', !!pid, JSON.stringify(saved).slice(0, 160));
  try {
    /* ---- the plan editor's bottom bar */
    let tab, $, text, go, waitFor, w;
    const wb0 = await api('/api/workbench?since=999999999&ssince=999999999');
    if (wb0.phase === 'check_failed') {
      // the mock's two machines share one address, so its environment check fails: Run plan must say so
      tab = await openTab('#/site/plan/' + pid); ({ $, text } = tab);
      check('editor: a failed environment check turns Run plan off with a reason and a link',
        $('#runBottom').disabled && /environment check found problems/.test(text($('#runwhy'))) && !!$('#runwhy a[href="#/site/preflight"]'), text($('#runwhy')));
      tab.close();
      // clear that result for the rest of the test (making the workbench plan again starts over)
      await post('/api/workbench/plan', { settings: wb0.settings });
    }
    tab = await openTab('#/site/plan/' + pid);
    ({ $, text, go, waitFor, w } = tab);
    const bottom = $('#runBottom');
    check('editor: Run plan sits in the bottom bar with Suggested settings and Save',
      !!bottom && bottom.tagName === 'BUTTON' && /Run plan/.test(text(bottom)) && !bottom.disabled && bottom.closest('.tile') && /Estimated total time/.test(text(bottom.closest('.tile'))),
      bottom ? bottom.outerHTML.slice(0, 160) : 'missing');
    check('editor: the header keeps its Run plan too', !!$('#runTop') && /Run plan/.test(text($('#runTop'))));
    // untick every machine: both Run buttons turn off with a reason
    const machines = [...tab.doc.querySelectorAll('.pcl')].map((x) => x.value);
    // a change can redraw the list, so find each box again before clicking it
    machines.forEach((v) => { const x = $('.pcl[value="' + v + '"]'); if (x.checked) x.click(); });
    await sleep(500);
    check('editor: no machine ticked turns Run plan off with a one-line reason',
      $('#runBottom').disabled && $('#runTop').disabled && /Tick at least one machine/.test(text($('#runwhy'))), text($('#runwhy')));
    check('editor: the reason is tied to the button for screen readers', $('#runBottom').getAttribute('aria-describedby') === 'runwhy');
    machines.forEach((v) => { const x = $('.pcl[value="' + v + '"]'); if (!x.checked) x.click(); });
    await sleep(500);
    check('editor: ticking them again turns it back on', !$('#runBottom').disabled && !text($('#runwhy')), text($('#runwhy')));
    // an unsaved edit is saved first, then the run starts (the same path as the header button)
    const note = $('[data-f=note]'); note.value = 'saved by Run plan'; note.dispatchEvent(new w.Event('input', { bubbles: true }));
    await sleep(200);
    $('#runBottom').click();
    const dlg = await waitFor(() => [...tab.doc.querySelectorAll('dialog')].find((d) => d.open));
    check('editor: Run plan asks before it starts', !!dlg && /Run Persist check\?/.test(text(dlg)), dlg ? text(dlg).slice(0, 100) : 'no dialog');
    if (dlg) dlg.querySelector('[value=yes]').click();
    await waitFor(() => w.location.hash === '#/site/run', 10000);
    check('editor: Run plan opens Live run', w.location.hash === '#/site/run', w.location.hash);
    const stored = (await api('/api/v2/plans')).plans.find((p) => p.id === pid);
    check('editor: the unsaved change was saved before the run', stored && stored.note === 'saved by Run plan', stored && stored.note);
    const keepEditor = await openTab('#/site/plan/' + pid), keepList = await openTab('#/site/plans');
    check('editor kept open: says what the run is doing now', /This plan is running\./.test(keepEditor.text(keepEditor.$('#runwhy'))) && /Now:/.test(keepEditor.text(keepEditor.$('#runwhy'))),
      keepEditor.text(keepEditor.$('#runwhy')));
    const run1 = (await api('/api/v2/plan-run')).run || {};
    check('the run started on the server', run1.status === 'running' && run1.plan_id === pid, run1.status);
    await sleep(6000);
    tab.close();

    /* ---- refresh in the middle of the run */
    tab = await openTab('#/site/run'); ({ $, text, go, waitFor, w } = tab);
    await waitFor(() => /Persist check/.test(text($('main'))), 10000); await sleep(2500);
    const runNow = (await api('/api/v2/plan-run')).run || {};
    check('refresh: the run is still running on the server', runNow.status === 'running', runNow.status);
    check('refresh: Live run reattaches to the plan', /Persist check/.test(text($('main'))), text($('main')).slice(0, 160));
    const goalShown = (runNow.results || []).some((g) => g.status === 'running' && text($('main')).includes(g.name));
    check('refresh: Live run shows the goal being measured', goalShown, (runNow.results || []).map((g) => g.name + ':' + g.status).join(', '));
    const wbAll = await api('/api/workbench?since=0&ssince=0');
    check('refresh: the log and chart history from before the reload are there to show', (wbAll.events || []).length > 0, (wbAll.events || []).length + ' lines, ' + (wbAll.points || []).length + ' points');
    check('refresh: the menu shows the running test with a link back', !!$('#activity a.act-now[href="#/site/run"]') && /Test plan running/.test(text($('#activity'))) && /Persist check/.test(text($('#activity'))), text($('#activity')));

    /* ---- move to other screens and back */
    await go('/site/machines');
    check('away: the running test shows on another screen', !!$('#activity a.act-now[href="#/site/run"]') && !$('#activity').hidden, text($('#activity')));
    await go('/site/plan/' + pid);
    const rb = $('#runBottom'), rt = $('#runTop');
    check('away: the plan editor shows Running… as a link to Live run', rb && rb.tagName === 'A' && rb.getAttribute('href') === '#/site/run' && /Running/.test(text(rb)) && rt && rt.tagName === 'A',
      rb ? rb.outerHTML.slice(0, 120) : 'missing');
    check('away: the editor says this plan is running', /This plan is running/.test(text($('#runwhy'))), text($('#runwhy')));
    const second = await fetch(new URL('/api/v2/plans/' + pid + '/run', base), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    check('a second run is refused while one runs', second.status === 409, 'status ' + second.status);
    await go('/site/run');
    check('back: Live run still follows the run', /Persist check/.test(text($('main'))) && ((await api('/api/v2/plan-run')).run || {}).status === 'running');
    tab.close();

    /* ---- the run ends on its own; the indicator goes away */
    let end = Date.now() + 420000, fin = {};
    while (Date.now() < end) { fin = (await api('/api/v2/plan-run')).run || {}; if (fin.status !== 'running') break; await sleep(2000); }
    check('the run finished on the server with every goal measured', fin.status === 'done' && (fin.results || []).every((g) => g.value != null), fin.status + ' ' + (fin.error || ''));
    /* 2.1.7: screens opened during the run follow its end without a reload */
    const back = await keepEditor.waitFor(() => { const b = keepEditor.$('#runBottom'); return b && b.tagName === 'BUTTON' && /Run plan/.test(keepEditor.text(b)); }, 12000);
    check('editor kept open: Run plan comes back by itself when the run ends', !!back && !/running/i.test(keepEditor.text(keepEditor.$('#runwhy'))),
      (keepEditor.$('#runBottom') || {}).outerHTML);
    const listOk = await keepList.waitFor(() => !keepList.$('.pill.run') && /Persist check/.test(keepList.text(keepList.$('main'))), 12000);
    check('plans list kept open: no plan shows running after the run ends', !!listOk && !keepList.$('.pill.run'), keepList.text(keepList.$('main')).slice(0, 120));
    keepEditor.close(); keepList.close();
    tab = await openTab('#/site/machines'); ({ $ } = tab);
    check('after the run nothing is shown as running', !$('#activity') || $('#activity').hidden);
    tab.close();
    /* 2.1.8: in the presenter view every bar of one unit shares one scale, so the two equal 8 GB/s goals
       put their marks in the same place, and each bar is as long as its value on that scale */
    tab = await openTab('#/site/present'); ({ $, text, waitFor, w } = tab);
    const sel = await waitFor(() => $('#pvPlan'));
    if (sel) { sel.value = pid; sel.dispatchEvent(new w.Event('change')); await sleep(300); }
    for (let i = 0; i < 6 && !/Results against goals/.test(text($('.vp-slide h2'))); i++) { const nb = $('#pvNext'); if (!nb || nb.disabled) break; nb.click(); await sleep(200); }
    const rows = [...tab.doc.querySelectorAll('.vp-slide .vp-g:not(.vp-axis)')];
    const pctOf = (el, prop) => el ? parseFloat(el.style[prop]) : NaN;
    const marks = rows.map((r) => pctOf(r.querySelector('.vp-m'), 'left'));
    const bars = rows.map((r) => pctOf(r.querySelector('.vp-t i'), 'width'));
    const vals = (fin.results || []).map((g) => g.value);
    check('presenter: equal goals put their marks in the same place', rows.length === 2 && marks[0] === marks[1] && marks[0] > 0 && marks[0] < 100, marks.join(','));
    check('presenter: bars share one scale (length follows the value)', rows.length === 2 && vals[0] > 0 && vals[1] > 0 &&
      Math.abs(bars[0] / bars[1] - vals[0] / vals[1]) < 0.03 * (vals[0] / vals[1]), bars.join(',') + ' / ' + vals.join(','));
    const ticks = [...tab.doc.querySelectorAll('.vp-slide .vp-axis .vp-x > span')].map((x) => x.textContent.trim());
    check('presenter: the shared scale has tick labels from 0 to the top', ticks.length === 5 && ticks[0] === '0' && /GB\/s/.test(ticks[4]), ticks.join(' | '));
    $('#pvNext').click(); await sleep(200);
    check('presenter: a goal page uses the same scale', pctOf($('.vp-slide .vp-m'), 'left') === marks[0], String(pctOf($('.vp-slide .vp-m'), 'left')));
    tab.close();
    /* 2.1.10: Compare runs opens on "Show all goals": one group per goal, each with its own goal line, on one scale */
    tab = await openTab('#/site/results/compare'); ({ $, text, waitFor, w } = tab);   // 2.1.26: Compare runs has its own page
    const planSel = await waitFor(() => $('#rsPlan'));
    if (planSel) { planSel.value = pid; planSel.dispatchEvent(new w.Event('change')); await sleep(400); }
    const gsel = await waitFor(() => $('#rsGoal'));
    check('compare runs: "Show all goals" is the first choice and is picked', !!gsel && gsel.options[0].value === 'all' && gsel.value === 'all',
      gsel ? [...gsel.options].map((o) => o.textContent).join(' | ') : 'no select');
    const grps = [...tab.doc.querySelectorAll('.rs-panel[data-kind="tp"] .rs-grp')];
    const goalY = grps.map((g) => { const l = g.querySelector('.rs-goal'); return l ? l.getAttribute('y1') : null; });
    check('compare runs: every goal shows as its own group with its own goal line', grps.length === 2 && grps.every((g) => g.querySelectorAll('rect').length >= 1) && goalY.every((v) => v),
      grps.length + ' groups, lines ' + goalY.join(','));
    check('compare runs: equal goals sit at the same height (one shared scale)', goalY.length === 2 && goalY[0] === goalY[1], goalY.join(','));
    /* 2.1.14: no label collisions: group names don't overlap, each group is as wide as its name, and the goal is
       written under the group's name, never on the dashed line next to a bar's value */
    const svg = tab.doc.querySelector('.rs-panel[data-kind="tp"] svg');
    const H = svg ? +svg.getAttribute('viewBox').split(' ')[3] : 0;
    const spans = grps.map((g) => { const tx = g.querySelector('.rs-glbl'); const cx = +tx.getAttribute('x'); const wdt = [...tx.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').length * 6.6; return [cx - wdt / 2, cx + wdt / 2]; });
    check('compare runs: group names do not overlap', spans.every((sp, i) => i === 0 || sp[0] > spans[i - 1][1]), JSON.stringify(spans));
    const gt = grps.map((g) => g.querySelector('.rs-gtgt'));
    check('compare runs: each goal is written under its group name, below the bars', gt.every((x) => x && +x.getAttribute('y') > H - 70 && /^goal /.test(x.textContent))
      && grps.every((g) => ![...g.querySelectorAll('text')].some((x) => /^goal /.test(x.textContent) && +x.getAttribute('y') < H - 70)), gt.map((x) => x && x.getAttribute('y')).join(','));
    if (gsel) { gsel.value = gsel.options[1].value; gsel.dispatchEvent(new w.Event('change')); await sleep(300); }
    check('compare runs: picking one goal still shows that goal alone', !$('.rs-panel') && !!$('#rsCompare .rs-chart svg'));
    tab.close();
  } finally {
    if (pid) await fetch(new URL('/api/v2/plans/' + pid, base), { method: 'DELETE' }).catch(() => {});
  }
  const errs = errors.filter((e) => !/Could not load (link|script)|HTMLCanvasElement\.prototype\.getContext/.test(e));
  check('no script errors', !errs.length, errs.slice(0, 3).join(' / '));
  console.log(fails ? fails + ' check(s) failed' : 'all persistence checks ok');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
