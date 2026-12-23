/* 2.1.26 (Alex's design): the vperfcheck plan lists what Run plan does on the machines (its own mount point, install,
   SSH sign-in, clean-up), keeps the old health check options folded inside, Check the machines only reads, the dry
   run lists the commands, the Run question names what changes, and Live run shows the set-up steps and the command
   log. Test plans has no VAST health check button and the old page opens Test plans. Needs jsdom and the mock lab
   started with VTB_MOCK_VPC_EMPTY=1 (see tests/e2e_vpc_setup.py).
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_vpc_setup.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => (await fetch(new URL(p, base), o)).json();
const errors = [];

(async () => {
  for (const s of await api('/api/sessions')) await fetch(new URL('/api/sessions/' + s.id, base), { method: 'DELETE' });
  for (const n of ['client-01', 'client-02']) {
    const s = await api('/api/sessions', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ client: n }) });
    await fetch(new URL('/api/sessions/' + s.id + '/reconnect', base), { method: 'POST' });
  }
  for (let i = 0; i < 30 && (await api('/api/sessions')).some((s) => s.status !== 'connected'); i++) await sleep(300);
  const saved = await api('/api/v2/plans', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ plan: {
    name: 'UI vperfcheck set-up', tool: 'vperfcheck', steps: { env_check: false, vperfcheck: false },
    goals: [{ protocol: 'nfs3', area: 'read_tp', target: 5, minutes: 1 }], settings: { clients: ['client-01', 'client-02'] } } }) });
  const pid = saved.plan.id;
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { if (!/getContext/.test(e.message || '')) errors.push('jsdom: ' + (e.message || e)); });
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/#/site/plan/' + encodeURIComponent(pid), runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', 'en');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.TextDecoder = TextDecoder;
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
  const waitFor = async (fn, ms = 20000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };

  const tile = await waitFor(() => /What Run plan does on the machines/.test(text($('#vpcReady'))) && $('#vpcReady'));
  check('the vperfcheck plan says what Run plan does on the machines', !!tile, text($('#vpcReady')));
  const items = [...doc.querySelectorAll('#vpcReady ol li')].map(text);
  check('six steps: folder at /mnt/<tenant>_vperf, mount, install, SSH, run, clean up',
    items.length === 6 && /\/mnt\/\S+_vperf/.test(items[0]) && /Mounts/.test(items[1]) && /Installs vperfcheck/.test(items[2])
      && /SSH/.test(items[3]) && /Deletes the test files and unmounts/.test(items[5]), items.join(' / '));
  check('the old health check options sit inside the plan, folded away',
    /More vperfcheck options/.test(text($('#vpcReady details summary'))) && !$('#vpcReady details').open && !!$('[data-f="settings.vperfcheck.threads"]'));
  check('no Set up vperfcheck button any more', ![...doc.querySelectorAll('button')].some((b) => /Set up vperfcheck/.test(text(b))));
  const run = $('#runBottom') || $('[data-act="run"]');
  check('Run plan is on: nothing has to be set up by hand first', run && !run.disabled, run && text($('#runwhy')));
  $('#vpcReady details').open = true;
  doc.querySelector('[data-act="vpc-check"]').click();
  const out = await waitFor(() => doc.querySelectorAll('#vpcOut li').length >= 3 && $('#vpcOut'));
  check('Check the machines lists the folder, install and SSH sign-in, and changes nothing', !!out && /changes nothing/.test(text($('#vpcReady'))), text($('#vpcOut')));
  doc.querySelector('[data-act="vpc-dry"]').click();
  const pre = await waitFor(() => $('#vpcOut pre'));
  check('the dry run shows the commands', !!pre && /mount -t nfs/.test(text(pre)) && /vperfcheck\.sh/.test(text(pre)), text(pre));
  run.click();
  const dlg = await waitFor(() => [...doc.querySelectorAll('dialog')].find((d) => d.open));
  check('the Run question names what changes on the machines', !!dlg && /makes and mounts \/mnt\/\S+_vperf/.test(text(dlg)) && /SSH sign-in/.test(text(dlg)), text(dlg));
  const ok = dlg && [...dlg.querySelectorAll('button')].find((b) => /^Run$/.test(text(b)));
  if (ok) ok.click();
  const live = await waitFor(() => /Live run/.test(text(doc.body)) && /Check it/.test(text(doc.body)) && /SSH sign-in between the machines/.test(text(doc.body)), 30000);
  check('Live run shows the set-up steps before the goals', !!live, text(doc.querySelector('#rbody')).slice(0, 300));
  const cmd = await waitFor(() => doc.querySelectorAll('#rcmd details').length >= 3, 60000);
  check('the command log on Live run lists the commands with their machine', !!cmd && /\$ /.test(text($('#rcmd'))), text($('#rcmd')).slice(0, 200));
  await waitFor(async () => false, 1);
  for (let i = 0; i < 300; i++) { const pr = await api('/api/v2/plan-run'); if (pr.run && pr.run.status !== 'running') break; await sleep(1000); }
  const zip = await waitFor(() => [...doc.querySelectorAll('a')].find((a) => /Download all logs and results/.test(text(a))), 20000);
  check('the finished run offers one download and Open in Results', !!zip && /results\/plan\/download/.test(zip.getAttribute('href'))
    && [...doc.querySelectorAll('a')].some((a) => /Open in Results/.test(text(a))));
  w.location.hash = '#/site/plans';
  await waitFor(() => /Test plans/.test(text(doc.body)) && doc.querySelector('[data-plan]'));
  check('Test plans has no VAST health check button', ![...doc.querySelectorAll('header a, .actions a')].some((a) => /VAST health check/.test(text(a)) && /vperfcheck/.test(a.getAttribute('href') || '')));
  w.location.hash = '#/site/vperfcheck';
  const back = await waitFor(() => w.location.hash === '#/site/plans');
  check('the old VAST health check page opens Test plans', !!back, w.location.hash);
  await fetch(new URL('/api/v2/plans/' + pid, base), { method: 'DELETE' });
  check('no script errors', !errors.length, errors.join(' | '));
  console.log(fails ? fails + ' failure(s)' : 'all passed');
  w.close();
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
