/* 2.1.25: vperfcheck as the third Test tool in the plan editor. The editor shows three tool cards, the facts box for the
   picked tool, the vperfcheck profile of each goal, hides the separate VAST health check tick and the settings
   vperfcheck does not use, and saves the tool. Needs jsdom and the app running against the mocks.
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_vperfcheck_tool.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => (await fetch(new URL(p, base), o)).json();
const errors = [];

(async () => {
  const saved = await api('/api/v2/plans', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ plan: {
    name: 'UI vperfcheck', tool: 'elbencho', steps: { env_check: false, vperfcheck: true },
    goals: [{ protocol: 'nfs3', area: 'read_tp', target: 20, minutes: 2 }, { protocol: 's3', area: 'write_tp', target: 5, minutes: 1 }],
    settings: { clients: ['client-01', 'client-02'] } } }) });
  const pid = saved.plan.id;
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/#/site/plan/' + encodeURIComponent(pid), runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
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
  const visible = (el) => { for (let e = el; e; e = e.parentElement) if (e.style && e.style.display === 'none') return false; return true; };

  await waitFor(() => doc.querySelectorAll('input[name=tool]').length);
  const tools = [...doc.querySelectorAll('input[name=tool]')].map((x) => x.value);
  check('Test tool has three choices: elbencho, fio and vperfcheck', tools.join() === 'elbencho,fio,vperfcheck', tools.join());
  check('with elbencho, no facts box for another tool', !/What (fio|vperfcheck) results can and cannot do/.test(text(doc.body)));
  check('with elbencho, the VAST health check tick is there', !!$('[data-f="steps.vperfcheck"]'));

  const pick = doc.querySelector('input[name=tool][value=vperfcheck]');
  pick.checked = true; pick.dispatchEvent(new w.Event('change', { bubbles: true }));
  await waitFor(() => /What vperfcheck results can and cannot do/.test(text(doc.body)));
  const body = text(doc.body);
  check('picking vperfcheck shows what its results can and cannot do', /What vperfcheck results can and cannot do/.test(body) && /no rounds/.test(body) && /SSH sign-in/.test(body));
  check('the separate VAST health check tick is gone, with a line saying why', !$('[data-f="steps.vperfcheck"]') && /separate VAST health check step is off/.test(body));
  check('each goal shows its vperfcheck profile', /vperfcheck profile: file-read-bw/.test(body) && /vperfcheck profile: s3-write-bw/.test(body));
  check('no "about N rounds" under the goals', !doc.querySelector('[data-rounds]'));
  const elb = $('#elbCard'), rs = $('[data-opt="settings.round_seconds"]');
  check('elbencho settings and the round length are hidden', (!elb || !visible(elb)) && (!rs || !visible(rs)));
  check('the cool-down between rounds reads as between goals', /Cool-down between goals/.test(body));

  doc.querySelector('[data-act=save]').click();
  await sleep(1500);
  const stored = (await api('/api/v2/plans')).plans.find((p) => p.id === pid);
  check('Save keeps vperfcheck as the tool and the health check step off', stored && stored.tool === 'vperfcheck' && stored.steps.vperfcheck === false,
    stored ? stored.tool + ' ' + JSON.stringify(stored.steps) : 'missing');

  const fio = doc.querySelector('input[name=tool][value=fio]');
  fio.checked = true; fio.dispatchEvent(new w.Event('change', { bubbles: true }));
  await waitFor(() => /What fio results can and cannot do/.test(text(doc.body)));
  check('picking fio shows the fio facts and not the vperfcheck ones', /What fio results can and cannot do/.test(text(doc.body)) && !/What vperfcheck results/.test(text(doc.body)));
  check('with fio the S3 goal is marked to fix', /fio cannot test S3/.test(text(doc.body)));

  await fetch(new URL('/api/v2/plans/' + encodeURIComponent(pid), base), { method: 'DELETE' });
  const errs = errors.filter((e) => !/Could not load (link|script)|HTMLCanvasElement\.prototype\.getContext|Not implemented/.test(e));
  check('no script errors', !errs.length, errs.slice(0, 3).join(' / '));
  console.log(fails ? fails + ' check(s) failed' : 'all vperfcheck tool checks ok');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
