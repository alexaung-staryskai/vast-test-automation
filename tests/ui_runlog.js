/* 2.1.15: Copy and Export to .txt on the run's Full log card, and the latency columns of the rounds.
   Needs jsdom, the app running against the mocks (./run.sh dev/mock-site) and at least one finished elbencho plan run
   (tests/e2e_mock.py makes one).
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_runlog.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const errors = [];
const copied = [], saved = [];
async function open(hash) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/' + hash, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', 'en'); w.localStorage.setItem('vtb.adv', '1');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
      Object.defineProperty(w.navigator, 'clipboard', { value: { writeText: async (s) => { copied.push(s); } } });
      w.URL.createObjectURL = (b) => { saved.push(b); return 'blob:x'; }; w.URL.revokeObjectURL = () => {};
      w.HTMLAnchorElement.prototype.click = function () { saved.push(this.download); };
    } });
  await new Promise((r) => dom.window.addEventListener('load', r));
  return dom;
}
const waitFor = async (fn, ms = 15000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(200); } return null; };

(async () => {
  const dom = await open('#/site/run'); const doc = dom.window.document; const $ = (s) => doc.querySelector(s);
  const log = await waitFor(() => $('#rlog') && $('#rlog').textContent.length > 20 && $('#rlog'));
  check('the Full log card has text', !!log);
  check('the Full log card has Copy and Export to .txt', $('#rlogCopy') && $('#rlogTxt') && /Copy/.test($('#rlogCopy').textContent) && /Export to \.txt/.test($('#rlogTxt').textContent));
  const box = $('#rlog-box'); const was = box.open;
  $('#rlogCopy').click(); await sleep(300);
  check('Copy puts the log with its times on the clipboard', copied.length === 1 && /Full log/.test(copied[0]) && /\d{1,2}:\d{2}:\d{2}/.test(copied[0]) && copied[0].includes(log.textContent.trim().split('\n')[0]),
    (copied[0] || '').slice(0, 200));
  check('pressing Copy does not open or close the card', box.open === was);
  $('#rlogTxt').click(); await sleep(300);
  const name = saved.find((x) => typeof x === 'string');
  const blob = saved.find((x) => x && typeof x !== 'string');
  check('Export saves a .txt named with the site, plan and run', !!name && /^vast-test-bench-log-.+-.+-\d{8}-\d{6}.*\.txt$/.test(name), name);
  check('the saved file is plain text', blob && blob.type === 'text/plain');
  const lat = await waitFor(() => [...doc.querySelectorAll('#rrounds th')].some((th) => /Latency average/.test(th.textContent)));
  check('the rounds table has latency columns', !!lat);
  const wb = await (await fetch(new URL('/api/workbench?since=0', base))).json();
  if ((wb.rounds || []).some((r) => r.kind === 'baseline')) {     // 2.1.16
    const baseRows = await waitFor(() => doc.querySelectorAll('#rrounds tr.rd-base').length && doc.querySelectorAll('#rrounds tr.rd-base'));
    check('baseline rounds are highlighted with a baseline mark', baseRows && [...baseRows].some((tr) => /baseline/.test(tr.textContent)));
    const nSpread = (wb.rounds || []).filter((r) => r.spread && (r.spread.reads || r.spread.writes)).length;
    const marks = doc.querySelectorAll('#rrounds tbody .pill.spread').length;
    check('rounds with spread_reads/spread_writes on the mount are marked', marks === nSpread, `${marks} marks, ${nSpread} rounds`);
    check('a legend explains the marks', /the goal's first measurement/.test(($('#rrounds') || {}).textContent || ''));
  } else console.log('(no rounds with a kind yet: run tests/e2e_mock.py first for the 2.1.16 checks)');
  const errs = errors.filter((e) => !/Not implemented: HTMLCanvasElement/.test(e));
  check('no page errors', !errs.length, errs.join(' / '));
  dom.window.close();
  console.log(fails ? `${fails} run log check(s) failed` : 'all run log checks ok');
  process.exit(fails ? 1 : 0);
})();
