/* 2.1.14: every command on the machines on the Logs screen, and the "Show all as one line / multiline" buttons of the
   command cards. Types a line in client-01's console, checks it and the test's own commands are on Logs, then
   switches every command card of a plan to one line and back, through a reload.
   Needs jsdom, the app running against the mocks (./run.sh dev/mock-site), consoles connected and at least one run.
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_cmdlog.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => (await fetch(new URL(p, base), o)).json();
const send = (m, p, b) => api(p, { method: m, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
const errors = [];
async function open(hash, ls) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/' + hash, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', 'en'); w.localStorage.setItem('vtb.adv', '1');
      Object.entries(ls || {}).forEach(([k, v]) => w.localStorage.setItem(k, v));
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; });
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
    } });
  await new Promise((r) => dom.window.addEventListener('load', r));
  return dom;
}
const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };

(async () => {
  const sess = (await api('/api/sessions')).find((s) => s.name === 'client-01' && s.status === 'connected');
  check('client-01 console connected', !!sess);
  const mark = 'echo journal-check-' + Date.now();
  await new Promise((resolve) => {
    const ws = new WebSocket(base.replace(/^http/, 'ws') + '/ws/terminal/' + sess.id);
    ws.onopen = () => { ws.send(JSON.stringify({ type: 'input', data: mark + '\r' })); setTimeout(() => { ws.close(); resolve(); }, 800); };
    ws.onerror = () => resolve();
  });
  await sleep(500);
  const log = await api('/api/v2/commands?limit=5000');
  const typed = log.entries.find((r) => r.command === mark);
  check('a line typed in a console is in the command log', typed && typed.source === 'Typed in the console' && typed.client === 'client-01', JSON.stringify(typed));
  const mnt = log.entries.find((r) => /^(sudo )?mount -t nfs/.test(r.command));
  check('a test\'s mount command is in the command log with who started it and its exit code', mnt && /test run/.test(mnt.source) && mnt.exit === 0, JSON.stringify(mnt || {}).slice(0, 300));
  const elb = log.entries.find((r) => /^elbencho --hostsfile/.test(r.command) && r.stage && r.stage.round);
  check('an elbencho round is in the command log with its protocol, goal and round', !!elb && elb.secs != null && !!elb.output, JSON.stringify(elb || {}).slice(0, 300));

  let dom = await open('#/site/logs'); let doc = dom.window.document; const $ = (s) => doc.querySelector(s);
  const rows = await waitFor(() => doc.querySelectorAll('#clrows tbody tr').length && doc.querySelectorAll('#clrows tbody tr'));
  const txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  check('Logs shows every command on the machines', rows && rows.length > 3 && /Every command on the machines/.test(txt($('#cmdlog'))));
  check('the newest command is first: the typed line', rows && txt(rows[0]).includes(mark), rows && txt(rows[0]).slice(0, 200));
  const q = $('#clq'); q.value = 'mount -t'; q.dispatchEvent(new dom.window.Event('input')); await sleep(900);
  const after = [...doc.querySelectorAll('#clrows tbody tr')];
  check('searching narrows the list to mount commands', after.length >= 1 && after.every((tr) => /mount -t/.test(txt(tr))), after.map(txt).join(' / ').slice(0, 300));
  check('the machine filter lists the machines', [...$('#clm').options].some((o) => o.value === 'client-01'));
  dom.window.close();

  /* the command cards: all one line, all multiline, kept through a reload */
  const clients = ((await api('/api/v2/plans')).clients || []).slice(0, 2);
  const made = await send('POST', '/api/v2/plans', { plan: { name: 'ui-cmdlog-test', tool: 'elbencho', steps: { env_check: false },
    goals: [{ protocol: 'nfs3', area: 'write_tp', target: 5, minutes: 3 }, { protocol: 'nfs3', area: 'read_tp', target: 10, minutes: 3 }],
    settings: { clients, elbencho: { mode: 'manual' } } } });
  const id = made.plan.id;
  try {
    dom = await open('#/site/plan/' + id, { 'vtb.v2.cmdOneLine': '0' }); doc = dom.window.document;
    await waitFor(() => doc.querySelectorAll('#elbCmd .cmd').length === 2);
    const multi = () => [...doc.querySelectorAll('#elbCmd .cmd-body')].every((b) => /\\/.test(b.textContent));
    const one = () => [...doc.querySelectorAll('#elbCmd .cmd-body')].every((b) => !/\\/.test(b.textContent));
    check('the plan\'s two command cards start as multiline', multi());
    doc.querySelector('[data-cmd-all="one"]').click(); await sleep(200);
    check('Show all as one line switches every card', one() && doc.querySelector('[data-cmd-all="one"]').getAttribute('aria-pressed') === 'true');
    const saved = dom.window.localStorage.getItem('vtb.v2.cmdOneLine'); dom.window.close();
    dom = await open('#/site/plan/' + id, { 'vtb.v2.cmdOneLine': saved }); doc = dom.window.document;
    await waitFor(() => doc.querySelectorAll('#elbCmd .cmd').length === 2);
    check('the choice stays after a reload', saved === '1' && one());
    const b = doc.querySelector('#elbCmd [data-cmd-one]'); b.click(); await sleep(150);
    check('each card\'s own button still works', /\\/.test(doc.querySelector('#elbCmd .cmd-body').textContent));
    doc.querySelector('[data-cmd-all="multi"]').click(); await sleep(200);
    check('Show all as multiline switches every card back', multi() && dom.window.localStorage.getItem('vtb.v2.cmdOneLine') === '0');
    dom.window.close();
  } finally { await send('DELETE', '/api/v2/plans/' + encodeURIComponent(id)); }
  const real = errors.filter((e) => !/Could not load|Not implemented/.test(e));
  check('no script errors', !real.length, real.slice(0, 3).join(' | '));
  console.log(fails ? `${fails} check(s) failed` : 'all command log checks ok');
  process.exit(fails ? 1 : 0);
})();
