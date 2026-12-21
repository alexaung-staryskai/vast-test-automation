/* 2.1.11: localports on the Network and mounts screen. Turns localports on for the NFSv3 mount, finds each machine's
   data ports, saves them, checks the preview and the real mount command of each machine carries its own ports, then
   puts everything back (switch off, ports cleared, unmounted).
   Needs jsdom and the app running against the mocks (./run.sh dev/mock-site) with both consoles connected.
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_localports.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => (await fetch(new URL(p, base), o)).json();
const send = (m, p, b) => api(p, { method: m, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
const errors = [];

async function runGroup(group, ids) {
  const { run_id: id } = await send('POST', '/api/runs', { group, session_ids: ids });
  for (let i = 0; i < 60; i++) { await sleep(500); const r = await api('/api/runs/' + encodeURIComponent(id)); if (r.status !== 'running') return r; }
  return null;
}

(async () => {
  const sess = (await api('/api/sessions')).filter((s) => s.status === 'connected');
  check('both consoles connected before the test', sess.length === 2, sess.map((s) => s.name).join(','));
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/#/site/network', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', 'en');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; }) && (w.HTMLDialogElement.prototype.close = function () { this.open = false; });
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
    } });
  const w = dom.window, doc = w.document;
  await new Promise((r) => w.addEventListener('load', r));
  const $ = (s) => doc.querySelector(s);
  const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };
  const idle = (id) => waitFor(() => { const b = $(id); return b && b.getAttribute('aria-busy') !== 'true' && b; }, 60000);
  try {
    const sw = await waitFor(() => $('[data-lp="mount"]'));
    check('the NFSv3 mount settings have a localports switch, off at first', !!sw && !sw.checked);
    check('the Data ports panel is hidden while localports is off', $('#dataPorts').hidden);
    sw.checked = true; sw.dispatchEvent(new w.Event('change')); await sleep(300);
    check('turning localports on shows the Data ports panel', !$('#dataPorts').hidden && /Data ports/.test(text($('#dataPorts'))));
    $('#lpFind').click(); await sleep(300); await idle('#lpFind'); await sleep(300);
    const dp = text($('#dataPorts'));
    check('Find data ports shows each machine\'s two data ports and the localports it would use', /2 data ports: ens1f0, ens1f1/.test(dp)
      && /localports=10\.20\.1\.11~10\.20\.2\.11/.test(dp) && /localports=10\.20\.1\.12~10\.20\.2\.12/.test(dp), dp.slice(0, 400));
    check('Find data ports shows the ARP warning (needed over TCP and RDMA)', /arp_ignore=1/.test(dp));
    /* 2.1.15: Find data ports fills each empty box; the badge counts the boxes that differ from what is saved */
    check('Find data ports fills each box with the ports it found', $('[data-lpc="client-01"]').value === '10.20.1.11~10.20.2.11'
      && $('[data-lpc="client-02"]').value === '10.20.1.12~10.20.2.12', $('[data-lpc="client-01"]').value + ' / ' + $('[data-lpc="client-02"]').value);
    check('the unsaved badge matches the filled boxes and Save data ports is on', /2 unsaved/.test(text($('#dataPorts'))) && !$('#lpSave').disabled);
    for (const n of ['client-01', 'client-02']) { const b = $(`[data-lpc="${n}"]`); b.value = ''; b.dispatchEvent(new w.Event('change')); await sleep(150); }
    check('emptying the boxes again clears the badge', !/unsaved/.test(text($('#dataPorts'))) && $('#lpSave').disabled);
    $('#saveMs').click(); await sleep(300); await idle('#saveMs'); await sleep(500);
    const lp = await api('/api/v2/localports');
    check('saved: the switch is on, no ports saved by hand', lp.on.nfs3 === true && lp.clients.every((c) => !c.localports), JSON.stringify(lp));
    check('the mounts list says every data port is used', /every data port \(localports\)/.test(text($('#mounts'))));
    /* 2.1.12: with no ports saved, each machine's ports are found right before it mounts */
    let run = await runGroup('mount', sess.map((s) => s.id));
    let cmds = Object.fromEntries((run && run.clients || []).map((c) => [c.client, (c.commands || []).map((x) => x.command).join(' ')]));
    check('each machine mounts with the ports found right before mounting', /localports=10\.20\.1\.11~10\.20\.2\.11/.test(cmds['client-01'] || '')
      && /localports=10\.20\.1\.12~10\.20\.2\.12/.test(cmds['client-02'] || ''), JSON.stringify(cmds).slice(0, 400));
    const replay = await new Promise((res) => { const ws = new WebSocket(base.replace(/^http/, 'ws') + '/ws/terminal/' + sess[0].id);
      ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.type === 'replay') { ws.close(); res(d.data); } }; ws.onerror = () => res(''); setTimeout(() => res(''), 5000); });
    check('the console shows the three commands and what was picked', /\$ ip -br addr/.test(replay) && /\$ ibdev2netdev/.test(replay) && /\$ ip route get/.test(replay)
      && /localports=10\.20\.1\.1[12]~10\.20\.2\.1[12]/.test(replay), replay.slice(-300));
    await runGroup('unmount', sess.map((s) => s.id));
    /* a value saved by hand wins over what is found */
    const box = $('[data-lpc="client-01"]'); box.value = 'ens1f0~ens1f1'; box.dispatchEvent(new w.Event('change')); await sleep(200);
    $('#lpFind').click(); await sleep(300); await idle('#lpFind'); await sleep(300);
    check('Find keeps a box that holds other ports and offers the found ones with a Use button', $('[data-lpc="client-01"]').value === 'ens1f0~ens1f1'
      && !!$('[data-lpuse="client-01"]') && $('[data-lpc="client-02"]').value === '10.20.1.12~10.20.2.12');
    $('#lpSave').click(); await sleep(300); await idle('#lpSave'); await sleep(300);
    run = await runGroup('mount', sess.map((s) => s.id));
    cmds = Object.fromEntries((run && run.clients || []).map((c) => [c.client, (c.commands || []).map((x) => x.command).join(' ')]));
    check('a value saved on Data ports wins; the other machine still finds its own', /localports=ens1f0~ens1f1/.test(cmds['client-01'] || '')
      && /localports=10\.20\.1\.12~10\.20\.2\.12/.test(cmds['client-02'] || ''), JSON.stringify(cmds).slice(0, 400));
    await runGroup('unmount', sess.map((s) => s.id));
    /* 2.1.17: Apply local ports finds, fills and saves every machine's ports in one click */
    check('Apply local ports sits right of Find data ports', $('#lpFind').nextElementSibling === $('#lpApply') && /Apply local ports/.test(text($('#lpApply'))));
    $('#lpApply').click(); await sleep(300); await idle('#lpApply'); await sleep(500);
    const lpa = await api('/api/v2/localports');
    const saved = Object.fromEntries(lpa.clients.map((c) => [c.name, c.localports]));
    check('Apply local ports saves the found ports for every machine', saved['client-01'] === '10.20.1.11~10.20.2.11' && saved['client-02'] === '10.20.1.12~10.20.2.12', JSON.stringify(saved));
    check('after Apply nothing is left unsaved', !/unsaved/.test(text($('#dataPorts'))) && $('[data-lpc="client-01"]').value === '10.20.1.11~10.20.2.11');
    for (const n of ['client-01', 'client-02']) await send('PUT', '/api/v2/localports', { client: n, localports: '' });
    /* 2.1.15: Set ARP / Remove ARP, only on a click, after showing the exact commands */
    const arpVals = async () => (await send('POST', '/api/v2/arp/preview', { clients: ['client-01'], action: 'set' })).clients[0];
    check('ARP is not set on the mock machine at first', (await arpVals()).is_set === false);
    doc.querySelector('[data-arp="set"][data-arpall]').click();
    const yes = await waitFor(() => { const b = doc.querySelector('#arpYes'); return b && !b.disabled && b; }, 15000);
    const dlg = text(doc.querySelector('dialog'));
    check('Set ARP shows the exact commands for each machine first', !!yes && /sysctl -w net\.ipv4\.conf\.all\.arp_ignore=1/.test(dlg)
      && /client-01/.test(dlg) && /client-02/.test(dlg) && /Set ARP on 2 machines/.test(dlg), dlg.slice(0, 300));
    yes.click();
    await waitFor(() => !doc.querySelector('dialog'), 30000); await sleep(1500);
    let a = await arpVals();
    check('after Set ARP the machine answers ARP per port (arp_ignore=1, arp_announce=2)', a.is_set === true, JSON.stringify(a.current));
    const log = await api('/api/v2/commands?limit=200&q=sysctl -w');
    check('the Set ARP commands are in Logs with who started them', log.entries.some((r) => /Set ARP/.test(r.source) && /arp_announce=2/.test(r.command)), JSON.stringify(log.entries.slice(-1)).slice(0, 300));
    check('the ARP column says set', /set/.test(text(doc.querySelector('#dataPorts'))) && !/ARP is not set for several ports/.test(text(doc.querySelector('#dataPorts'))));
    doc.querySelector('[data-arp="remove"][data-arpone="client-01"]').click();
    const yes2 = await waitFor(() => { const b = doc.querySelector('#arpYes'); return b && !b.disabled && b; }, 15000);
    check('Remove ARP shows the values it puts back', /arp_ignore=0/.test(text(doc.querySelector('dialog'))) && /rm -f \/etc\/sysctl\.d/.test(text(doc.querySelector('dialog'))));
    yes2.click();
    await waitFor(() => !doc.querySelector('dialog'), 30000); await sleep(1500);
    a = await arpVals();
    check('after Remove ARP the recorded values are back', a.is_set === false && a.current['net.ipv4.conf.all.arp_ignore'] === 0, JSON.stringify(a.current));
    await send('POST', '/api/v2/arp/apply', { clients: ['client-02'], action: 'remove' });   // put client-02 back too
    await sleep(1500);
  } finally {
    for (const n of ['client-01', 'client-02']) await send('PUT', '/api/v2/localports', { client: n, localports: '' });
    const es = await api('/api/elbencho-settings');
    await send('PUT', '/api/elbencho-settings', { tab: 'mount3', values: { 'mount.localports': 'off' }, base_mtime: es.mtime });
  }
  const after = await api('/api/v2/localports');
  check('put back: localports off and no ports saved', !after.on.nfs3 && after.clients.every((c) => !c.localports), JSON.stringify(after));
  const errs = errors.filter((e) => !/Could not load (link|script)|HTMLCanvasElement\.prototype\.getContext|Not implemented/.test(e));
  check('no script errors', !errs.length, errs.slice(0, 3).join(' / '));
  console.log(fails ? fails + ' check(s) failed' : 'all localports checks ok');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
