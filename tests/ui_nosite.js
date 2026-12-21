/* 2.1.8: the screens that need no test site work when the app starts with none open (a plain ./run.sh):
   All sites lists the sites and opens one; New site, Plan templates, Recycle bin and App settings show no error.
   Needs jsdom and the app running with NO site open and at least one site in its sites folder, for example:
     VAST_SITES_DIR=/tmp/demo-sites .venv/bin/uvicorn app.main:app --port 8091
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_nosite.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8091';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const errors = [];

(async () => {
  const s0 = await (await fetch(base + '/api/sites')).json();
  if (s0.current) { await fetch(base + '/api/sites/close', { method: 'POST' }); }
  check('the app has no site open and at least one site on disk', (s0.sites || []).length > 0, JSON.stringify(s0).slice(0, 120));
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', 'en');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; });
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
    } });
  const w = dom.window, doc = w.document;
  await new Promise((r) => w.addEventListener('load', r));
  const $ = (s) => doc.querySelector(s);
  const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const waitFor = async (fn, ms = 8000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };
  const broken = () => /Something went wrong on this screen/.test(text($('main')));
  await waitFor(() => $('main h1') || broken()); await sleep(1200);
  check('All sites shows the sites with none open', !broken() && s0.sites.every((s) => text($('main')).includes(s.name)), text($('main')).slice(0, 160));
  for (const [route, name] of [['/new-site', 'New site'], ['/templates', 'Plan templates'], ['/recycle', 'Recycle bin'], ['/settings', 'App settings']]) {
    w.location.hash = '#' + route; await sleep(300); await waitFor(() => $('main h1') || broken()); await sleep(1000);
    check(name + ' opens with no site open', !broken() && !!$('main h1'), text($('main')).slice(0, 160));
  }
  w.location.hash = '#/'; await sleep(300); await waitFor(() => $('main h1')); await sleep(1000);
  const open = await waitFor(() => [...doc.querySelectorAll('main button, main a')].find((b) => /^Open/.test(text(b))));
  check('All sites has an Open button for a site', !!open);
  if (open) {
    open.click();
    let cur = null; const end = Date.now() + 10000;
    while (Date.now() < end && !cur) { cur = (await (await fetch(base + '/api/sites')).json()).current; await sleep(300); }
    check('opening a site from All sites works', !!cur);
  }
  const errs = errors.filter((e) => !/Could not load (link|script)|HTMLCanvasElement\.prototype\.getContext|Not implemented/.test(e));
  check('no script errors', !errs.length, errs.slice(0, 3).join(' / '));
  await fetch(base + '/api/sites/close', { method: 'POST' });
  console.log(fails ? fails + ' check(s) failed' : 'all no-site checks ok');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
