/* UI smoke test for the v2 screens: loads the page from a running app in jsdom, opens each route and
   reports script errors and empty screens. Needs jsdom (npm i jsdom) and the app running (./run.sh dev/mock-site).
   Usage: [UI_LANG=ja] node tests/ui_smoke.js [base-url] [route ...]   e.g. node tests/ui_smoke.js http://127.0.0.1:8090 /site/plans */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const ROUTES = process.argv.slice(3).length ? process.argv.slice(3) : ['/', '/new-site', '/templates', '/recycle', '/settings', '/site',
  '/site/cluster', '/site/test-area', '/site/machines', '/site/network', '/site/plans', '/site/plans/new', '/site/run',
  '/site/results', '/site/report', '/site/logs', '/site/consoles', '/site/settings/access', '/site/settings/test-area',
  '/site/settings/tools', '/site/settings/run', '/site/settings/yaml', '/site/cleanup'];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const errors = []; const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  vc.on('error', (...a) => errors.push('console.error: ' + a.map(String).join(' ')));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      if (process.env.UI_LANG) w.localStorage.setItem('vtb.lang', process.env.UI_LANG);
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; });
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.close = function () { this.open = false; });
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
    } });
  const w = dom.window;
  await new Promise((r) => w.addEventListener('load', r));
  await sleep(800);
  let fails = 0;
  for (const r of ROUTES) {
    const before = errors.length;
    w.location.hash = '#' + r; await sleep(1500);
    const main = w.document.querySelector('main');
    const text = (main.textContent || '').replace(/\s+/g, ' ').trim();
    const h1 = main.querySelector('h1');
    const bad = errors.slice(before).filter((e) => !/Could not load (link|script)/.test(e));
    const broken = /Something went wrong on this screen|not built yet/.test(text);
    const ok = !bad.length && !broken && text.length > 40;
    if (!ok) fails++;
    console.log((ok ? 'ok   ' : 'FAIL ') + r.padEnd(26) + (h1 ? h1.textContent.trim() : '(no title)') + (broken ? ' | ' + text.slice(0, 200) : '') + (bad.length ? ' | ' + bad.join(' | ').slice(0, 400) : ''));
  }
  console.log(fails ? fails + ' screen(s) failed' : 'all screens ok');
  w.close(); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
