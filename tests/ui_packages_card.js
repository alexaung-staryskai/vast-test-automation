/* 2.1.24: the Missing packages card's own buttons (Alex's report: Check all and Install all on the card did nothing).
   The card's Check all shared its id with the header's "Check all again", so it never got a click handler, and
   Install all said "Nothing is missing" when a machine could not be checked. This test clicks the card's own buttons
   (not the header's), runs each machine's Check, and checks what the card says when a machine can't be reached.
   Needs jsdom and the app running against the mocks (./run.sh dev/mock-site, mock SSH on 2222 and 2223).
   With a second argument "down", it expects client-02's mock SSH to be stopped.
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_packages_card.js [base-url] [up|down] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const mode = process.argv[3] || 'up';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => (await fetch(new URL(p, base), o)).json();
const post = (p, b) => api(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
const errors = [];

(async () => {
  for (const s of await api('/api/sessions')) await fetch(new URL('/api/sessions/' + s.id, base), { method: 'DELETE' });
  if (mode === 'up') {   // as in Alex's screenshot: both machines connected, nothing checked yet
    for (const n of ['client-01', 'client-02']) { const s = await post('/api/sessions', { client: n }); await post('/api/sessions/' + s.id + '/reconnect'); }
    for (let i = 0; i < 20 && (await api('/api/sessions')).some((s) => s.status !== 'connected'); i++) await sleep(300);
  }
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
  const card = (s) => doc.querySelector('#pkgCard ' + s);
  const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };
  const idle = (s) => waitFor(() => { const b = card(s); return b && b.getAttribute('aria-busy') !== 'true' && !/…/.test(text(b)) && b; }, 120000);
  const toasts = [];
  new w.MutationObserver(() => doc.querySelectorAll('.toast').forEach((t) => { const x = text(t); if (x && !toasts.includes(x)) toasts.push(x); }))
    .observe(doc.body, { childList: true, subtree: true });

  await waitFor(() => $('#pkgState'));
  check('every id on the Machines screen is used once', [...doc.querySelectorAll('[id]')].every((e) => doc.querySelectorAll('#' + e.id).length === 1),
    [...new Set([...doc.querySelectorAll('[id]')].map((e) => e.id).filter((id) => doc.querySelectorAll('#' + id).length > 1))].join(', '));
  check('the card has its own Check all, with a click handler', !!card('#pkgCheckAll') && !!card('#pkgCheckAll').onclick);
  check('the card says "Not checked yet"', /Not checked yet/.test(text($('#pkgState'))), text($('#pkgState')));

  if (mode === 'up') {
    /* each machine's own Check */
    const one = card('[data-pcheck="client-01"]');
    check('a connected, unchecked machine has its own Check', !!one);
    if (one) { one.click(); await sleep(300); await waitFor(() => !doc.querySelector('#pkgCard [aria-busy="true"]'), 60000); await sleep(500); }
    let st = await api('/api/packages/status');
    check('Check on one row checks that machine only', Object.values(st).map((x) => x.client).join() === 'client-01', JSON.stringify(Object.values(st).map((x) => x.client)));
    check('the check\'s result shows on the card', /Checking software/.test(text(card('#pkgMsg'))), text(card('#pkgMsg')));

    /* the card's Check all */
    card('#pkgCheckAll').click();
    await sleep(300); await idle('#pkgCheckAll'); await sleep(600);
    st = await api('/api/packages/status');
    check('the card\'s Check all checks every machine', Object.values(st).map((x) => x.client).sort().join() === 'client-01,client-02', JSON.stringify(Object.values(st).map((x) => x.client)));
    check('the card no longer says "Not checked yet"', !/Not checked yet/.test(text($('#pkgState'))), text($('#pkgState')));

    /* Install all: asks, then installs; the mock installer waits for "y", and the card says so */
    const sess = await api('/api/sessions');
    const missing = sess.filter((s) => st[s.id] && Object.values(st[s.id].packages).some((p) => !p.installed));
    card('#installAll').click();
    const dlg = await waitFor(() => doc.querySelector('dialog[open]'));
    check('Install all asks first, naming each machine and what it lacks', !!dlg && missing.length && missing.every((s) => text(dlg).includes(s.name + ':')), dlg ? text(dlg).slice(0, 160) : 'no dialog');
    if (dlg) dlg.querySelector('[value=yes]').click();
    let sawWait = false, answered = 0;
    for (let i = 0; i < 80 && answered < missing.length; i++) {
      await sleep(500);
      if (/Waiting for an answer on/.test(text(card('#pkgMsg')))) sawWait = true;
      const run = ((await api('/api/runs')) || []).slice(-1)[0];
      const full = run && await api('/api/runs/' + encodeURIComponent(run.run_id));
      for (const s of missing) {
        if (full && full.waiting && full.waiting[s.name] && !s.answered) {
          if (await waitFor(() => /Waiting for an answer on/.test(text(card('#pkgMsg'))), 4000)) sawWait = true;
          const ws = new WebSocket(base.replace(/^http/, 'ws') + '/ws/terminal/' + s.id);
          await new Promise((r) => { ws.onopen = r; ws.onerror = r; });
          ws.send(JSON.stringify({ type: 'input', data: 'y\r' })); await sleep(200); ws.close();
          s.answered = true; answered++;
        }
      }
    }
    check('while the install waits for an answer, the card itself says so', sawWait, text(card('#pkgMsg')));
    await sleep(300); await idle('#installAll'); await sleep(800);
    const after = await api('/api/packages/status');
    check('Install all installs what was missing on both machines', missing.every((s) => Object.values(after[s.id].packages).every((p) => p.installed)));
    check('the card ends with the result of the install and the check after it', /done/.test(text(card('#pkgMsg'))), text(card('#pkgMsg')));
    check('the card then says nothing is missing', /Nothing missing/.test(text($('#pkgState'))), text($('#pkgState')));
  } else if (mode === 'fresh') {
    /* every console closed (as after the app's 60-minute idle close): Install all connects, checks, then asks */
    card('#installAll').click();
    const dlg = await waitFor(() => doc.querySelector('dialog[open]'), 60000);
    check('with every console closed, Install all connects, checks and then asks', !!dlg && /Install the missing packages/.test(text(dlg)),
      dlg ? text(dlg).slice(0, 120) : 'no dialog; toasts: ' + toasts.join(' / ') + ' | ' + text(card('#pkgMsg')));
    if (dlg) dlg.querySelector('button:not([value=yes])').click();
    await sleep(300); await idle('#installAll');
    check('it never says "Nothing is missing" while something is missing', !toasts.some((x) => /Nothing is missing/.test(x)), toasts.join(' / '));
  } else {
    /* client-02 can't be reached: Install all must not say "nothing is missing" */
    card('#installAll').click();
    const dlg = await waitFor(() => doc.querySelector('dialog[open]'), 60000);
    if (dlg) dlg.querySelector('[value=no]') ? dlg.querySelector('[value=no]').click() : dlg.querySelector('button:not([value=yes])').click();
    await sleep(300); await idle('#installAll'); await sleep(800);
    check('Install all never says "Nothing is missing" when a machine could not be checked', !toasts.some((x) => /Nothing is missing/.test(x)), toasts.join(' / '));
    check('the card names the machine it could not check', /Could not check client-02/.test(text(card('#pkgMsg'))), text(card('#pkgMsg')));
  }
  const errs = errors.filter((e) => !/Could not load (link|script)|HTMLCanvasElement\.prototype\.getContext|Not implemented/.test(e));
  check('no script errors', !errs.length, errs.slice(0, 3).join(' / '));
  console.log(fails ? fails + ' check(s) failed' : 'all card checks ok');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
