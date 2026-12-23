/* 2.1.19: Export runbook on each run card of Results, and Runbook of the best runs in the page header.
   Needs jsdom, the app running against the mocks (./run.sh dev/mock-site) and at least one finished plan run
   (tests/e2e_mock.py makes them).
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_runbook.js [base-url] */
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
      w.sessionStorage.setItem('vtb.rs.src', 'plans');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; });
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.close = function () { this.open = false; });
      Object.defineProperty(w.navigator, 'clipboard', { value: { writeText: async (s) => { copied.push(s); } } });
      w.URL.createObjectURL = (b) => { saved.push(b); return 'blob:x'; }; w.URL.revokeObjectURL = () => {};
      w.HTMLAnchorElement.prototype.click = function () { saved.push(this.download); };
    } });
  await new Promise((r) => dom.window.addEventListener('load', r));
  return dom;
}
const waitFor = async (fn, ms = 15000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(200); } return null; };

(async () => {
  /* 2.1.26: Results shows one plan at a time: open an elbencho plan's results (the checks below read elbencho steps) */
  const pl = await (await fetch(new URL('/api/v2/results/plans', base))).json();
  const elb = (pl.plans || []).find((x) => x.runs && x.tool === 'elbencho');
  const dom = await open(elb ? '#/site/results/plan/' + encodeURIComponent(elb.id) : '#/site/results'); const doc = dom.window.document; const $ = (s) => doc.querySelector(s);
  const btns = await waitFor(() => doc.querySelectorAll('[data-runbook]').length && doc.querySelectorAll('[data-runbook]'));
  check('Results has Export runbook for the run shown', btns && [...btns].every((b) => /Export runbook/.test(b.textContent)), btns ? btns.length : 0);
  /* 2.1.26: Results by test plan: Export runbook sits in the bar under the plan and run pickers */
  const bar = btns && btns[0].closest('.rp-bar');
  check('Export runbook sits in the bar under the pickers, with Download all logs and results', bar && bar.querySelector('#rpZip') && bar.querySelector('#rpReport'));
  btns[0].click();
  const dlg = await waitFor(() => doc.querySelector('dialog #rbText') && doc.querySelector('dialog'));
  const text = dlg ? dlg.querySelector('#rbText').textContent : '';
  check('the runbook opens in a window', !!dlg && /^# Runbook: /.test(text), text.slice(0, 80));
  check('it says what best means', /steady figure/.test(text) && /best single round/i.test(text));
  check('it has numbered steps with commands to paste', /### Step 1\./.test(text) && /```bash/.test(text) && /elbencho|fio/.test(text));
  check('2.1.20: each command has a table of its parameters', /\| Parameter \| Value \| What it does \|/.test(text) && /\| `--hostsfile` \|/.test(text) && /\| `nconnect` \|/.test(text));
  check('it has the mount and the read-ahead', /mount -t nfs/.test(text) && /read_ahead_kb/.test(text), text.slice(0, 400));
  dlg.querySelector('#rbCopy').click(); await sleep(300);
  check('Copy puts the whole runbook on the clipboard', copied[0] === text);
  dlg.querySelector('#rbSave').click(); await sleep(300);
  const name = saved.find((x) => typeof x === 'string'), blob = saved.find((x) => x && typeof x !== 'string');
  check('Save as .md saves a Markdown file named after the site and run', name && /^runbook-.+\.md$/.test(name) && blob && blob.type === 'text/markdown', name);
  // 2.1.22: Save as PDF downloads the same runbook as a PDF
  const pdfBtn = dlg.querySelector('#rbPdf');
  check('the runbook window has Save as PDF', pdfBtn && /Save as PDF/.test(pdfBtn.textContent));
  const before = saved.length;
  pdfBtn.click();
  await waitFor(() => saved.length >= before + 2, 30000);
  const pname = saved.slice(before).find((x) => typeof x === 'string'), pblob = saved.slice(before).find((x) => x && typeof x !== 'string');
  let head = '';
  if (pblob) head = Buffer.from(await pblob.arrayBuffer()).subarray(0, 5).toString();
  check('Save as PDF saves a PDF named like the .md file', pname && /^runbook-.+\.pdf$/.test(pname) && pname.replace(/\.pdf$/, '.md') === name && head === '%PDF-', `${pname} ${head}`);
  dlg.querySelector('[data-close]').click(); await sleep(200);
  dom.window.location.hash = '#/site/results/compare';   // 2.1.26: Runbook of the best runs stays on Compare runs
  const best = await waitFor(() => $('#rsBestRb'));
  check('the header has Runbook of the best runs', best && /Runbook of the best runs/.test(best.textContent));
  best.click();
  const dlg2 = await waitFor(() => { const d = [...doc.querySelectorAll('dialog')].pop(); return d && d.querySelector('#rbText') && d; });
  const t2 = dlg2 ? dlg2.querySelector('#rbText').textContent : '';
  check('the best-runs runbook picks each goal from its best run', /# Runbook: the best run of each goal/.test(t2) && /read and\s+write can come from different runs/.test(t2), t2.slice(0, 300));
  dlg2.querySelector('[data-close]').click(); await sleep(200);
  // 2.1.21: on the report screen, a tick box puts the runbook in the slides (on by default, remembered)
  dom.window.location.hash = '#/site/report';
  const rb = await waitFor(() => $('#rpRbSlides'));
  check('the report screen has Add the runbook slides, ticked', rb && rb.checked && /Add the runbook slides/.test(rb.closest('label').textContent));
  const ppt = $('.rpFmt[value="pptx"]');
  if (ppt && !ppt.checked) { ppt.click(); ppt.dispatchEvent(new dom.window.Event('change', { bubbles: true })); await sleep(200); }
  rb.click(); rb.dispatchEvent(new dom.window.Event('change', { bubbles: true })); await sleep(200);
  check('unticking it is remembered', dom.window.localStorage.getItem('vtb.rp.rbslides') === '0');
  ppt.click(); ppt.dispatchEvent(new dom.window.Event('change', { bubbles: true })); await sleep(200);
  check('it is greyed out when PowerPoint is not ticked', $('#rpRbSlides').disabled === true);
  ppt.click(); ppt.dispatchEvent(new dom.window.Event('change', { bubbles: true })); await sleep(200);
  rb.click(); rb.dispatchEvent(new dom.window.Event('change', { bubbles: true })); await sleep(200);
  check('ticking it again is remembered', dom.window.localStorage.getItem('vtb.rp.rbslides') === '1' && !$('#rpRbSlides').disabled);
  const errs = errors.filter((e) => !/Not implemented: HTMLCanvasElement/.test(e));
  check('no page errors', !errs.length, errs.join(' / '));
  dom.window.close();
  console.log(fails ? `${fails} check(s) failed` : 'all checks passed');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
