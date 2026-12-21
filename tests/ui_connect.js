/* 2.1.9: one click on Connect all on the Machines screen connects every machine (it used to fail on the first click,
   because a new console only connects when asked). Closes every console first, clicks Connect all once and checks
   that both mock machines are connected with no error. Leaves them connected, as the other UI tests expect.
   Needs jsdom and the app running against the mocks (./run.sh dev/mock-site).
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_connect.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => (await fetch(new URL(p, base), o)).json();
const errors = [];

(async () => {
  for (const s of await api('/api/sessions')) await fetch(new URL('/api/sessions/' + s.id, base), { method: 'DELETE' });
  check('every console closed before the test', (await api('/api/sessions')).length === 0);
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/#/site/machines', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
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
  const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };
  const btn = await waitFor(() => { const b = $('#connectAll'); return b && !b.disabled && b; });
  check('Machines shows an active Connect all button', !!btn);
  if (btn) {
    btn.click();
    await waitFor(() => /Connect all/.test(text($('#connectAll'))) && !/Connecting/.test(text($('#connectAll'))), 60000);
    await sleep(500);
    const sess = await api('/api/sessions');
    const up = sess.filter((s) => s.status === 'connected').map((s) => s.name).sort();
    check('one click on Connect all connects both machines', up.join(',') === 'client-01,client-02', JSON.stringify(sess.map((s) => [s.name, s.status])));
    const bad = [...doc.querySelectorAll('#toasts .toast.bad')].map(text);
    check('no "could not connect" message', !bad.some((x) => /could not connect/.test(x)), bad.join(' / '));
  }
  const errs = errors.filter((e) => !/Could not load (link|script)|HTMLCanvasElement\.prototype\.getContext|Not implemented/.test(e));
  check('no script errors', !errs.length, errs.slice(0, 3).join(' / '));
  console.log(fails ? fails + ' check(s) failed' : 'all connect checks ok');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
