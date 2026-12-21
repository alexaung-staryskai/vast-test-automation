/* 2.1.10: the Missing packages card on the Machines screen. With every console closed it says "Not checked yet";
   Check all connects and checks every machine at once; the run reports each machine's progress; Install all asks
   first, then installs what is missing on every machine (or is off when nothing is missing).
   Needs jsdom and the app running against the mocks (./run.sh dev/mock-site). Leaves both consoles connected.
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_packages.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => (await fetch(new URL(p, base), o)).json();
const errors = [];

(async () => {
  for (const s of await api('/api/sessions')) await fetch(new URL('/api/sessions/' + s.id, base), { method: 'DELETE' });
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/#/site/machines', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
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
  const $ = (s) => doc.querySelector(s);
  const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };
  const idle = (id) => waitFor(() => { const b = $(id); return b && b.getAttribute('aria-busy') !== 'true' && !/…/.test(text(b)) && b; }, 120000);

  await waitFor(() => $('#pkgState'));
  check('before any check the card says "Not checked yet"', /Not checked yet/.test(text($('#pkgState'))), text($('#pkgState')));
  check('Check all and Install all are there', !!$('#checkAll') && /Install all/.test(text($('#installAll'))) && !$('#installAll').disabled,
    text($('#checkAll')) + ' / ' + text($('#installAll')));

  /* the per-machine progress shows while a run goes */
  let sawProgress = false, sawWaiting = false;
  const watch = setInterval(() => {
    if ($('#runProg') && /client-01/.test(text($('#runProg'))) && /client-02/.test(text($('#runProg')))) sawProgress = true;
    if (/Waiting for an answer on/.test(text($('#runMsg')))) sawWaiting = true;
  }, 100);
  $('#checkAll').click();
  await sleep(300); await idle('#checkAll'); await sleep(800);
  const sess = await api('/api/sessions');
  const status = await api('/api/packages/status');
  check('Check all connects both machines', sess.filter((s) => s.status === 'connected').length === 2, JSON.stringify(sess.map((s) => [s.name, s.status])));
  check('Check all checks both machines in one go', sess.every((s) => status[s.id]), Object.keys(status).join(','));
  check('the card no longer says "Not checked yet"', !/Not checked yet/.test(text($('#pkgState'))), text($('#pkgState')));

  const missing = sess.filter((s) => status[s.id] && Object.values(status[s.id].packages || {}).some((p) => !p.installed));
  if (missing.length) {
    $('#installAll').click();
    const dlg = await waitFor(() => doc.querySelector('dialog[open]'));
    check('Install all asks before installing', !!dlg && /Install the missing packages/.test(text(dlg)), dlg ? text(dlg).slice(0, 120) : 'no dialog');
    if (dlg) dlg.querySelector('[value=yes]').click();
    /* the mock installer asks "Do you want to continue?": answer it in each console, as a person would, and check
       that the run shows both machines while it waits */
    let answered = 0, prog = null;
    for (let i = 0; i < 60 && answered < missing.length; i++) {
      await sleep(500);
      const run = ((await api('/api/runs')) || []).slice(-1)[0];
      const full = run && await api('/api/runs/' + encodeURIComponent(run.run_id));
      if (!full) continue;
      prog = prog || full.progress;
      for (const s of missing) {
        if (full.waiting && full.waiting[s.name] && !s.answered) {
          const ws = new WebSocket(base.replace(/^http/, 'ws') + '/ws/terminal/' + s.id);
          await new Promise((r) => { ws.onopen = r; ws.onerror = r; });
          ws.send(JSON.stringify({ type: 'input', data: 'y\r' })); await sleep(200); ws.close();
          s.answered = true; answered++;
        }
      }
    }
    check('the install run reports each machine\'s progress', !!prog && missing.every((s) => prog[s.name]), JSON.stringify(prog));
    check('the screen says which machines wait for an answer', sawWaiting, text($('#runMsg')).slice(0, 160));
    await sleep(300); await idle('#installAll'); await sleep(800);
    const after = await api('/api/packages/status');
    check('Install all installs on every machine that needed it', missing.every((s) => after[s.id] && Object.values(after[s.id].packages).every((p) => p.installed)),
      JSON.stringify(missing.map((s) => [s.name, Object.entries(after[s.id].packages).filter((p) => !p[1].installed).map((p) => p[0])])));
  } else {
    check('with nothing missing, the card says so and Install all is off', /Nothing missing/.test(text($('#pkgState'))) && $('#installAll').disabled, text($('#pkgState')));
  }
  clearInterval(watch);
  if (missing.length) check('each machine\'s progress shows on the screen while the install runs', sawProgress);
  const errs = errors.filter((e) => !/Could not load (link|script)|HTMLCanvasElement\.prototype\.getContext|Not implemented/.test(e));
  check('no script errors', !errs.length, errs.slice(0, 3).join(' / '));
  console.log(fails ? fails + ' check(s) failed' : 'all package checks ok');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
