/* UI click-through test for the 2.1.0 screens: loads the page from a running app in jsdom (like ui_smoke.js), opens
   screens and clicks through dialogs and forms. It saves nothing: dialogs are closed, form edits are undone, and no
   check, mount, restore or test is started. Needs jsdom and the app running (./run.sh dev/mock-site).
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_flows.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p) => (await fetch(new URL(p, base))).json();

(async () => {
  const errors = []; const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  vc.on('error', (...a) => errors.push('console.error: ' + a.map(String).join(' ')));

  /* ---- server side, no screen */
  const classic = await fetch(base + '/classic');
  const classicHtml = await classic.text();
  check('/classic loads', classic.ok && /<script[^>]+app\.js/.test(classicHtml), 'status ' + classic.status);
  const appJs = await fetch(new URL('/static/app.js', base));
  check('classic app.js is served', appJs.ok && (await appJs.text()).length > 1000, 'status ' + appJs.status);
  const tenants = await api('/api/tenants');
  const leaks = (tenants.tenants || []).filter((x) => (x.s3 && 'secret_key' in x.s3) || (x.admin && 'password' in x.admin));
  check('/api/tenants sends no secrets', !leaks.length, leaks.map((x) => x.key).join(', '));
  const on = new Set(((await api('/api/v2/site-protocols')).protocols) || []);
  const backups = ((await api('/api/config/backups')).backups) || [];
  const vms = await api('/api/vms/settings');

  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', process.env.UI_LANG || 'en');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; });
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.close = function () { this.open = false; });
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
      w.navigator.clipboard = { writeText: async () => {} };
      /* Browsers let form.<name> reach a named field even where it shadows a built-in (form.name, form.prefix:
         HTMLFormElement is [LegacyOverrideBuiltIns]); jsdom does not, so the screens' forms are given that here. */
      const FP = w.HTMLFormElement.prototype;
      ['name', 'host', 'username', 'port', 'password', 'list', 'clear_password', 'prefix', 'start', 'end'].forEach((k) => {
        let p = FP, d; while (p && !(d = Object.getOwnPropertyDescriptor(p, k))) p = Object.getPrototypeOf(p);
        Object.defineProperty(FP, k, { configurable: true, get() { const el = this.elements.namedItem(k); return el || (d ? (d.get ? d.get.call(this) : d.value) : undefined); },
          set(v) { if (d && d.set) d.set.call(this, v); } });
      });
    } });
  const w = dom.window, doc = w.document;
  await new Promise((r) => w.addEventListener('load', r));
  await sleep(800);
  const $ = (s, root) => (root || doc).querySelector(s);
  const $$ = (s, root) => [...(root || doc).querySelectorAll(s)];
  const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  async function waitFor(fn, ms = 6000) { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(100); } return null; }
  /* wait for the new screen, not the old one still showing: its h1 changes (or main is redrawn), then it settles */
  async function go(route) {
    const old = $('main h1'); w.location.hash = '#' + route; await sleep(300);
    await waitFor(() => { const h = $('main h1'); return h && h !== old && h.isConnected; }, 10000);
    await sleep(1500);
  }
  const change = (el, v) => { if (v !== undefined) el.value = v; el.dispatchEvent(new w.Event('change', { bubbles: true })); };
  const openDialogs = () => $$('dialog').filter((d) => d.open);
  const errsSince = (n) => errors.slice(n).filter((e) => !/Could not load (link|script)/.test(e));

  /* ---- Machines: add/edit dialogs, row buttons, missing packages */
  let e0 = errors.length;
  await go('/site/machines');
  const rowsBefore = $$('[data-edit]').length;
  check('machines: every row has Edit, Connect or Disconnect, Delete', rowsBefore > 0 && $$('#list tbody tr').every((tr) => $('[data-edit]', tr) && $('[data-del]', tr) && ($('[data-connect]', tr) || $('[data-disconnect]', tr))),
    rowsBefore + ' rows');
  check('machines: Connect all and Disconnect all', !!$('#connectAll') && !!$('#disconnectAll'));
  check('machines: Missing packages card', /Missing packages/.test(text($('#pkgCard'))) && !!$('#installAll'), text($('#pkgCard')).slice(0, 120));
  $('[data-add]').click(); await sleep(300);
  let dlg = openDialogs()[0];
  check('machines: + Add machine opens a dialog with the form', !!(dlg && $('#mForm', dlg) && $('[name=host]', dlg)), dlg ? text(dlg).slice(0, 80) : 'no dialog');
  if (dlg) { $('[name=host]', dlg).value = '192.0.2.99'; $('[name=name]', dlg).value = 'demo-not-saved'; $('[data-close]', dlg).click(); await sleep(400); }
  check('machines: Close shuts the dialog', !openDialogs().length && !$('#mForm'));
  const cl = await api('/api/config/raw').then((r) => (r.data && r.data.clients) || []).catch(() => []);
  check('machines: closing the dialog saved nothing', $$('[data-edit]').length === rowsBefore && !cl.some((c) => c.name === 'demo-not-saved' || c.host === '192.0.2.99'), cl.length + ' clients in the file');
  const firstEdit = $('[data-edit]');
  if (firstEdit) {
    firstEdit.click(); await sleep(300); dlg = openDialogs()[0];
    check('machines: Edit opens the dialog filled in', !!(dlg && $('[name=name]', dlg) && $('[name=name]', dlg).value === firstEdit.dataset.edit && !$('[name=list]', dlg)), dlg ? $('[name=name]', dlg).value : 'no dialog');
    if (dlg) { dlg.dispatchEvent(new w.Event('cancel', { cancelable: true })); await sleep(300); }
    check('machines: Esc shuts the edit dialog', !openDialogs().length);
  }
  check('machines: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- Network and mounts: site checks tile, protocols that are on, transport and the preview */
  e0 = errors.length;
  await go('/site/network');
  check('network: Checks for this site tile, no plan needed', /Checks for this site/.test(text($('#checks'))) && !!$('#runAll'), text($('#checks')).slice(0, 100));
  check('network: RDMA ready column', /RDMA ready/.test(text($('#checks'))) || /No check has run/.test(text($('#checks'))));
  const mountsTxt = text($('#mounts'));
  check('network: Mounts shows only the protocols that are on (' + [...on].join(', ') + ')',
    /NFSv3/.test(mountsTxt) === on.has('nfs3') && /NFSv4\.1/.test(mountsTxt) === on.has('nfs4') && /\bS3\b/.test(mountsTxt) === on.has('s3'), mountsTxt.slice(0, 200));
  const legends = $$('#settings legend').map(text);
  check('network: Mount settings shows only the NFS protocols that are on', legends.includes('NFSv3') === on.has('nfs3') && legends.includes('NFSv4.1') === on.has('nfs4'), legends.join(', '));
  const nfs = on.has('nfs3') ? 'mount' : on.has('nfs4') ? 'mount_nfs4' : null;
  if (!nfs) check('network: an NFS protocol is on to test the transport', false, 'no NFS protocol on');
  else {
    const fs = () => $$('#settings fieldset').find((f) => $(`[data-tr="${nfs}"]`, f));
    const pre = () => text($('pre', fs()));
    const startPreview = pre();
    const rdma = $(`[data-tr="${nfs}"][value=rdma]`, fs());
    check('network: Transport choice TCP or RDMA', !!rdma && !!$(`[data-tr="${nfs}"][value=tcp]`, fs()));
    rdma.checked = true; change(rdma); await sleep(200);
    check('network: RDMA puts proto=rdma,port=20049 in the preview', /proto=rdma,port=20049/.test(pre()) && !/proto=tcp/.test(pre()), pre());
    check('network: RDMA shows the RDMA port', !!$(`[data-rport="${nfs}"]`, fs()) && $(`[data-rport="${nfs}"]`, fs()).value === '20049');
    check('network: Save is offered, nothing saved yet', !!$('#saveMs') && !$('#saveMs').disabled && /unsaved/.test(text($('#settings'))));
    const tcp = $(`[data-tr="${nfs}"][value=tcp]`, fs());
    tcp.checked = true; change(tcp); await sleep(200);
    check('network: back to TCP hides the RDMA port', !$(`[data-rport="${nfs}"]`, fs()) && /proto=tcp/.test(pre()) && !/proto=rdma|port=20049/.test(pre()), pre());
    if ($('#undoMs') && !$('#undoMs').disabled) { $('#undoMs').click(); await sleep(200); }
    check('network: Undo puts the preview back', pre() === startPreview && $('#saveMs').disabled, pre() + ' vs ' + startPreview);
  }
  check('network: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- Test area: mount examples, S3 sign-in with a masked secret, address pool prefix */
  e0 = errors.length;
  await go('/site/test-area');
  await waitFor(() => /Mount examples/.test(text($('#mountExTile'))));
  const ex = text($('#mountExTile'));
  check('test area: Mount examples tile', /Mount examples/.test(ex), ex.slice(0, 120));
  const vers = $$('#mountExTile pre').map(text);
  check('test area: an example over TCP and over RDMA for each NFS version that is on',
    vers.length === 2 * ['nfs3', 'nfs4'].filter((p) => on.has(p)).length && vers.some((c) => /proto=rdma,port=20049/.test(c)) && vers.some((c) => /proto=tcp/.test(c))
    && vers.every((c) => (on.has('nfs3') || !/vers=3/.test(c)) && (on.has('nfs4') || !/vers=4/.test(c))), vers.join(' || '));
  check('test area: each example has Copy', $$('#mountExTile pre').length > 0 && $$('#mountExTile [data-copy], #mountExTile button').length >= $$('#mountExTile pre').length);
  const s3 = text($('#s3Tile'));
  if (on.has('s3')) {
    check('test area: S3 sign-in tile with endpoint, bucket and access key', /S3 sign-in/.test(s3) && /Endpoint/.test(s3) && /Bucket/.test(s3) && /Access key/.test(s3), s3.slice(0, 160));
    check('test area: secret key masked', /^•+$/.test(text($('#s3Sec'))) && !!$('#s3Show') && !!$('#s3Copy'), text($('#s3Sec')));
    const key = (tenants.tenants || [])[0] && tenants.tenants[0].key;
    const sec = key ? ((await api('/api/tenants/secrets?key=' + encodeURIComponent(key))).s3_secret_key || '') : '';
    check('test area: the secret is not in the page until Show', !sec || !doc.body.innerHTML.includes(sec));
    $('#s3Show').click(); await waitFor(() => !/^•+$/.test(text($('#s3Sec'))), 4000);
    check('test area: Show reveals the secret key', !!sec && text($('#s3Sec')) === sec && $('#s3Show').getAttribute('aria-pressed') === 'true', text($('#s3Sec')).slice(0, 4) + '…');
    if (!process.env.QUICK) {
      await sleep(31000);
      check('test area: the secret is hidden again after 30 s', /^•+$/.test(text($('#s3Sec'))) && $('#s3Show').getAttribute('aria-pressed') === 'false');
    } else { $('#s3Show').click(); await sleep(200); check('test area: Hide masks the secret again', /^•+$/.test(text($('#s3Sec')))); }
  } else check('test area: S3 tile says S3 is off', /S3 is off/.test(s3), s3);

  const pfx = () => $('#vipPfx [name=prefix]');
  const ranges = (await api('/api/vip/settings')).ranges || [];
  const okPfx = ranges.length ? ranges[0].start.split('.').slice(0, 3).join('.') : '10.20.0';
  check('test area: address pool card asks for one network prefix', !!pfx());
  pfx().value = okPfx; $('#vipPfx').dispatchEvent(new w.Event('submit', { cancelable: true, bubbles: true }));
  await waitFor(() => $$('#vipMap button.rd-ip').length, 8000); await sleep(300);
  check('address pool: an allowed prefix opens its /24 map', $$('#vipMap button.rd-ip').length > 0 && text($('#vipMap')).includes(okPfx + '.0/24'), text($('#vipMap')).slice(0, 120));
  check('address pool: the typed prefix stays', pfx().value === okPfx, pfx().value);
  const free = $$('#vipMap button.rd-ip.free[data-ip]');
  if (free.length >= 6) {
    const runOk = (i) => { const a = +free[i].dataset.ip.split('.')[3]; for (let k = 1; k < 5; k++) if (+free[i + k].dataset.ip.split('.')[3] !== a + k) return false; return true; };
    let i = 0; while (i + 4 < free.length && !runOk(i)) i++;
    const first = free[i].dataset.ip, last = free[i + 4].dataset.ip;
    $(`#vipMap .rd-ip[data-ip="${first}"]`).click(); await sleep(200);
    $(`#vipMap .rd-ip[data-ip="${last}"]`).click(); await sleep(200);
    check('address pool: clicking the first and last free address fills Start and End', $('#vipStart').value === first && $('#vipEnd').value === last && !$('#vipUse').disabled,
      $('#vipStart').value + ' – ' + $('#vipEnd').value);
    if ($('#vipClear')) { $('#vipClear').click(); await sleep(200); }
  } else check('address pool: free addresses on the map', false, free.length + ' free');
  const bad = '198.51.100';
  pfx().value = bad; $('#vipPfx').dispatchEvent(new w.Event('submit', { cancelable: true, bubbles: true })); await sleep(500);
  check('address pool: a prefix outside the allowed ranges gets a message that stays', /not in the ranges/.test(text($('#vipOut'))), text($('#vipOut')));
  check('address pool: the outside prefix is kept in the box', pfx().value === bad, pfx().value);
  await waitFor(() => $$(`#vipMap button.rd-ip[data-ip^="${bad}."]`).length, 8000); await sleep(200);
  const outCells = $$(`#vipMap button.rd-ip[data-ip^="${bad}."]`);
  check('address pool: Show the address map opens the map of a network outside the allowed ranges', outCells.length === 256 && text($('#vipMap')).includes(bad + '.0/24'),
    outCells.length + ' cells | ' + text($('#vipMap')).slice(0, 120));
  check('address pool: nothing on that map can be picked', outCells.every((b) => b.disabled && /(^| )(outside|used)( |$)/.test(b.className)) && $('#vipFree').disabled && $('#vipUse').disabled);
  check('address pool: offers Allow this network and the settings link', !!$('#vipAllow') && !!$('#vipOut a[href="#/site/settings/test-area"]'), text($('#vipOut')).slice(0, 160));
  const rangesBefore = JSON.stringify((await api('/api/vip/settings')).ranges || []);
  $('#vipAllow').click(); await sleep(300);
  const allowDlg = openDialogs()[0];
  check('address pool: Allow this network asks first and names the addresses', !!allowDlg && text(allowDlg).includes(bad + '.1') && text(allowDlg).includes(bad + '.254'), allowDlg ? text(allowDlg).slice(0, 200) : 'no dialog');
  if (allowDlg) { $('[value=no]', allowDlg).click(); await sleep(300); }
  check('address pool: Cancel adds no range', JSON.stringify((await api('/api/vip/settings')).ranges || []) === rangesBefore);
  await sleep(5000);
  check('address pool: the message is still there after 5 s', /not in the ranges/.test(text($('#vipOut'))));
  pfx().value = '10.20'; $('#vipPfx').dispatchEvent(new w.Event('submit', { cancelable: true, bubbles: true })); await sleep(300);
  check('address pool: a short prefix is kept and explained', pfx().value === '10.20' && /first three parts/.test(text($('#vipOut'))), pfx().value + ' | ' + text($('#vipOut')));
  w.localStorage.clear(); w.localStorage.setItem('vtb.lang', process.env.UI_LANG || 'en');
  check('test area: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- Cluster connection: only the chosen sign-in method's fields */
  e0 = errors.length;
  await go('/site/cluster');
  const fldOf = (n) => { const el = $(`main [name=${n}]`); return el && el.closest('.fld'); };
  const shown = (n) => { const f = fldOf(n); return !!f && !f.hidden; };
  const at = vms.auth_type || 'api_token';
  check('cluster: fields for ' + at, at === 'api_token' ? shown('api_token') && !shown('username') && !shown('password') && !shown('token_endpoint')
    : !shown('api_token') && shown('username') && shown('password'), ['api_token', 'username', 'password', 'token_endpoint'].map((n) => n + '=' + shown(n)).join(' '));
  check('cluster: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- Site settings › Access: user name and password hides the API token; the offer to clear is answered Keep it */
  e0 = errors.length;
  await go('/site/settings/access');
  const sel = $('[data-p="vms.auth_type"]');
  const wrap = (p) => { const el = $(`[data-p="${p}"]`); return el && el.closest('.fld'); };
  const vis = (p) => { const f = wrap(p); return !!f && !f.hidden; };
  check('access: API token shown for API token sign-in', at !== 'api_token' || (vis('vms.api_token') && !vis('vms.password')),
    ['vms.api_token', 'vms.username', 'vms.password', 'vms.token_endpoint'].map((p) => p + '=' + vis(p)).join(' '));
  const before = sel.value;
  change(sel, JSON.stringify('bearer')); await sleep(300);
  check('access: user name and password hides the API token', !vis('vms.api_token') && vis('vms.username') && vis('vms.password') && vis('vms.token_endpoint'),
    ['vms.api_token', 'vms.username', 'vms.password', 'vms.token_endpoint'].map((p) => p + '=' + vis(p)).join(' '));
  const ask = openDialogs()[0];
  if (vms.api_token) check('access: offers to clear the unused API token', !!ask && /API token/.test(text(ask)), ask ? text(ask) : 'no question');
  if (ask) { $('[value=no]', ask).click(); await sleep(200); }
  check('access: Keep it keeps the token', !vms.api_token || $('[data-p="vms.api_token"]').value !== '' || $('[data-p="vms.api_token"]').type === 'password');
  change(sel, JSON.stringify('basic')); await sleep(300);
  check('access: basic sign-in hides the API token and the token address', !vis('vms.api_token') && vis('vms.username') && !vis('vms.token_endpoint'));
  while (openDialogs().length) { $('[value=no]', openDialogs()[0]).click(); await sleep(150); }
  change($('[data-p="vms.auth_type"]'), before); await sleep(300);
  while (openDialogs().length) { $('[value=no]', openDialogs()[0]).click(); await sleep(150); }
  if ($('#stUndo')) { $('#stUndo').click(); await sleep(200); const u = openDialogs()[0]; if (u) { $('[value=yes]', u).click(); await sleep(800); } }
  check('access: nothing left unsaved', /No unsaved changes/.test(text($('#stBar'))), text($('#stBar')));
  check('access: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- Site settings › Text (YAML): backups with Restore (not clicked) */
  e0 = errors.length;
  await go('/site/settings/yaml');
  await waitFor(() => $$('[data-restore]').length || /No backups/.test(text($('#bkTile'))));
  const rb = $$('#bkTile [data-restore]');
  check('yaml: Backups lists ' + Math.min(8, backups.length) + ' backup(s) with Restore', rb.length === Math.min(8, backups.length) && (!backups.length || rb[0].dataset.restore === backups[0].name),
    rb.length + ' buttons: ' + text($('#bkTile')).slice(0, 160));
  check('yaml: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- Environment check page: the whole site, no plan */
  e0 = errors.length;
  await go('/site/preflight');
  const pf = $('#pfplan');
  check('preflight: can check the whole site without a plan', !!pf && !!$('option[value=""]', pf) && /whole site/i.test(text($('option[value=""]', pf))), pf ? text(pf).slice(0, 120) : 'no select');
  if (pf && pf.value !== '') { change(pf, ''); await sleep(500); }
  const runBtn = $('main button[data-act=check]');
  check('preflight: Run is offered for the whole site', !!runBtn && (!runBtn.disabled || /test is running/.test(text($('main')))), runBtn ? runBtn.outerHTML.slice(0, 120) : 'no button');
  check('preflight: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- Advanced mode: the "advanced" label is a separate badge, and Advanced-only parts keep their layout */
  e0 = errors.length;
  const advWasOn = doc.body.classList.contains('adv');
  if (!advWasOn) { $('#advsw').click(); await sleep(300); }
  const cons = $('a.nv[href="#/site/consoles"]');
  const badge = cons && $('.tail', cons);
  const cs = (el) => (el ? w.getComputedStyle(el) : {});
  check('advanced: Consoles in the menu has its "advanced" label as a badge', !!badge && badge.classList.contains('badge') && text(badge) === 'advanced',
    cons ? cons.outerHTML.slice(0, 200) : 'no Consoles link');
  check('advanced: the Consoles menu row is laid out as a row with a gap', cs(cons).display === 'flex' && parseFloat(cs(cons).gap || cs(cons).columnGap || '0') > 0 && cs(badge).marginLeft === 'auto',
    'display=' + cs(cons).display + ' gap=' + cs(cons).gap + ' badge margin-left=' + cs(badge).marginLeft);
  const advBad = [['.nv.adv-only', 'flex'], ['.btn.adv-only', 'inline-flex'], ['.fld.adv-only', 'flex']]
    .flatMap(([sel, want]) => $$(sel).filter((el) => cs(el).display !== want).map((el) => sel + ' is ' + cs(el).display));
  check('advanced: Advanced-only menu rows, buttons and fields keep their own layout', !advBad.length, advBad.join(', '));
  if (!advWasOn) { $('#advsw').click(); await sleep(300); }
  check('advanced: switched off again hides them', advWasOn || $$('.adv-only').every((el) => cs(el).display === 'none'));
  check('advanced: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));


  /* ---- 2.1.2: progress while checks run (the workbench answer is replaced so the check looks busy) */
  e0 = errors.length;
  const realFetch = w.fetch; let fakeWb = null;
  w.fetch = async (u, i) => {
    if (fakeWb && /^\/api\/workbench(\?|$)/.test(String(u))) {
      const j = await (await realFetch(u, i)).json();
      return new Response(JSON.stringify(fakeWb(j)), { status: 200, headers: { 'content-type': 'application/json' } });
    }
    return realFetch(u, i);
  };
  const nowS = Date.now() / 1000;
  fakeWb = (j) => ({ ...j, phase: 'checking', now: Date.now() / 1000, progress: { env: { started: nowS - 65, finished: null, done: 1, total: 3, step: 'Reading the machines (1 of 2 done)',
    machines: { 'client-01': 'ok', 'client-02': 'running' } } } });
  await go('/site/network');
  await waitFor(() => $('#checks .prog'), 4000);
  const pb = $('#checks [role=progressbar]');
  check('progress: the running check shows a progress bar with its step count', !!pb && pb.getAttribute('aria-valuenow') === '1' && pb.getAttribute('aria-valuemax') === '3',
    pb ? pb.outerHTML.slice(0, 200) : text($('#checks')).slice(0, 200));
  check('progress: step x of y, the step and the elapsed time', /Step 2 of 3/.test(text($('#checks .prog'))) && /1 of 2 done/.test(text($('#checks .prog'))) && /1:0\d elapsed/.test(text($('#checks .prog'))),
    text($('#checks .prog')).slice(0, 200));
  check('progress: each machine with its state, a spinner on the one still running', $$('#checks .prog-chip').length === 2 && !!$('#checks .prog-chip.running .spin') && /client-01 done/.test(text($('#checks .prog'))),
    text($('#checks .prog-m')));
  const envBtn = $('#checks [data-run=env]');
  check('progress: the Run button is turned off and says it is running', !!envBtn && envBtn.disabled && envBtn.getAttribute('aria-busy') === 'true' && /Running/.test(text(envBtn)) && /Checking/.test(text($('#runAll'))),
    envBtn ? envBtn.outerHTML.slice(0, 160) : 'no button');
  check('progress: only the step text is announced to screen readers', $$('#checks .prog [aria-live]').length === 1 && !!$('#checks .prog .prog-step[aria-live=polite]'));
  const el0 = text($('#checks [data-since]')); await sleep(2100);
  check('progress: the elapsed time keeps counting', !!$('#checks [data-since]') && text($('#checks [data-since]')) !== el0, el0 + ' → ' + text($('#checks [data-since]')));
  await go('/site/preflight');
  check('progress: the environment check screen shows the same progress', !!$('main .prog [role=progressbar]') && !!$('main button[data-act=check][aria-busy=true]'),
    text($('main')).slice(0, 160));
  fakeWb = null;
  await go('/site/network'); await sleep(1500);
  check('progress: gone when the check has ended', !$('#checks .prog') && !$('#checks [aria-busy=true]'));
  const css = await (await fetch(new URL('/static/v2/v2.css', base))).text();
  check('progress: the animations stop for people who ask for less motion', /@media \(prefers-reduced-motion:reduce\)\{[^}]*\.prog\.live \.prog-bar>i[^}]*animation:none/.test(css));
  check('progress: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- 2.1.2: commands on their own card */
  e0 = errors.length;
  const elb = 'elbencho --hostsfile "$HOME/h" --port 1619 -w -t 64 -b 1m -s 4g --iodepth 4 --direct --timelimit 60 /mnt/x/f{1..8}';
  const lines = w.V2.cmdLines(elb);
  check('command card: elbencho shows one option per line with its value', lines.length === 11 && lines.includes('-t 64') && lines.includes('--direct') && lines[0] === 'elbencho'
    && lines[lines.length - 1] === '/mnt/x/f{1..8}', lines.join(' | '));
  const keys = w.V2.cmdKeys(elb).join(' | ');
  check('command card: the main settings in plain words', /writes/.test(keys) && /64 threads per machine/.test(keys) && /block size 1m/.test(keys) && /file size 4g/.test(keys) && /direct I\/O/.test(keys), keys);
  const fioK = w.V2.cmdKeys("fio --name=vtb --rw=randread --bs=4k --iodepth=16 --numjobs=$(nproc) --direct=1").join(' | ');
  check('command card: fio settings in plain words', /randread/.test(fioK) && /block size 4k/.test(fioK) && /one job per CPU core/.test(fioK) && /queue depth 16/.test(fioK), fioK);
  check('command card: quotes and $(…) stay in one word', w.V2.cmdWords("a 'b c' \"d e\" $(f g) x&&y").join('|') === "a|'b c'|\"d e\"|$(f g)|x|&&|y", w.V2.cmdWords("a 'b c' \"d e\" $(f g) x&&y").join('|'));
  const box = doc.createElement('div'); w.V2.set(box, w.V2.cmdCard(elb)); doc.body.appendChild(box);
  const body = $('.cmd-body', box);
  check('command card: a card with Copy, the tool name and continuation marks', !!$('.cmd [data-cmd-copy]', box) && text($('.cmd-tool', box)) === 'elbencho' && (body.textContent.match(/\\\n/g) || []).length === 10,
    body.textContent.slice(0, 120));
  let copied = null; w.navigator.clipboard = { writeText: async (s) => { copied = s; } };
  $('[data-cmd-copy]', box).click(); await sleep(100);
  check('command card: Copy copies the command as one line, exactly', copied === elb, String(copied).slice(0, 80));
  $('[data-cmd-one]', box).click(); await sleep(50);
  check('command card: Show as one line', body.textContent === elb && $('[data-cmd-one]', box).getAttribute('aria-pressed') === 'true', body.textContent.slice(0, 80));
  $('[data-cmd-one]', box).click(); await sleep(50);
  check('command card: and back to one option per line', body.textContent.split('\n').length === 11, JSON.stringify(body.textContent.slice(0, 120)));
  box.remove();
  check('command card: colours are variables, set again for a light theme', /:root\{--cmd-bg:/.test(css) && /body\.light\{--cmd-bg:/.test(css) && /\.cmd\{[^}]*var\(--cmd-bg\)/.test(css));
  await go('/site/test-area');
  await waitFor(() => $$('#mountExTile .cmd').length, 4000);
  check('command card: mount examples are on command cards with their settings in words', $$('#mountExTile .cmd').length >= 2 && /NFS version/.test(text($('#mountExTile .cmd-keys'))),
    text($('#mountExTile')).slice(0, 160));
  /* ---- 2.1.6: the names form has Close next to Save as site default */
  $('#editNames').click(); await sleep(300);
  const saveBtn = $('#saveNames'), closeBtn = $('#closeNames');
  check('names: Close sits right of Save as site default', !!saveBtn && !!closeBtn && saveBtn.nextElementSibling === closeBtn && /Close names/.test(text(closeBtn)), closeBtn ? text(closeBtn) : 'no Close button');
  if (closeBtn) { closeBtn.click(); await sleep(300); }
  check('names: Close hides the form and puts focus back on Edit names', !$('#saveNames') && !!$('#editNames') && w.document.activeElement === $('#editNames')
    && $('#editNames').getAttribute('aria-expanded') === 'false', w.document.activeElement ? w.document.activeElement.id : 'none');
  await go('/site/network');
  check('command card: the mount preview is a command card', !on.has('nfs3') && !on.has('nfs4') || $$('#settings .cmd').length >= 1, $$('#settings .cmd').length + ' cards');
  check('command card: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));

  /* ---- 2.1.2: cards keep a gap between them on Live run */
  await go('/site/run');
  const rbd = $('#rbody');
  check('spacing: Live run lays its cards out with a gap', !!rbd && rbd.classList.contains('stack') && cs(rbd).display === 'flex' && parseFloat(cs(rbd).gap || cs(rbd).rowGap || '0') >= 12,
    rbd ? 'display=' + cs(rbd).display + ' gap=' + cs(rbd).gap : 'no #rbody');

  /* ---- 2.1.2: Logs as a list on the left and a reader on the right */
  e0 = errors.length;
  await go('/site/logs');
  await waitFor(() => $('#logread .lg-pre') && !/Loading/.test(text($('#logread .lg-pre'))), 6000);
  const lb = $('#loglist'), opts = $$('#loglist [role=option]');
  check('logs: the list is a listbox and the newest log is picked', lb.getAttribute('role') === 'listbox' && opts.length > 1 && opts[0].getAttribute('aria-selected') === 'true'
    && lb.getAttribute('aria-activedescendant') === opts[0].id, opts.length + ' options');
  check('logs: the reader shows the picked log', !!$('#logread .lg-head') && text($('#logread .lg-head')).includes(text($('.lg-l2', opts[0]))), text($('#logread')).slice(0, 120));
  lb.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })); await sleep(200);
  await waitFor(() => $('#logread .lg-pre') && !/Loading/.test(text($('#logread .lg-pre'))), 6000);
  const opts2 = $$('#loglist [role=option]');
  check('logs: the down arrow moves to the next log and opens it', opts2[1].getAttribute('aria-selected') === 'true' && opts2[0].getAttribute('aria-selected') === 'false'
    && text($('#logread .lg-head')).includes(text($('.lg-l2', opts2[1]))));
  lb.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true })); await sleep(200);
  check('logs: the up arrow moves back', $$('#loglist [role=option]')[0].getAttribute('aria-selected') === 'true');
  // a run log with a part per machine
  const multi = (await api('/api/logs')).logs.find((l) => (l.clients || []).length > 1 && l.files.some((x) => x.name.endsWith('.txt')));
  if (multi) {
    $('#fq').value = multi.id; $('#fq').dispatchEvent(new w.Event('input', { bubbles: true })); await sleep(300);
    await waitFor(() => $$('#logread .lg-sec').length > 1, 6000);
    check('logs: each machine\'s output is a part of its own', $$('#logread .lg-sec').length >= 3 && $$('#logread .lg-sh').some((x) => /client-01/.test(text(x))) && $$('#logread .lg-jump button').length >= 3,
      $$('#logread .lg-sh').map(text).join(' | '));
    const q = $('#lgq'); q.value = 'exit='; q.dispatchEvent(new w.Event('input', { bubbles: true })); await sleep(500);
    const hits = $$('#logread mark.lg-hit');
    check('logs: Find marks every match and counts them', hits.length >= 2 && /\d+ match/.test(text($('#lgcount'))), hits.length + ' · ' + text($('#lgcount')));
    $('#lgnext').click(); await sleep(100);
    check('logs: Next moves to the next match', $$('#logread mark.lg-hit.cur').length === 1 && /^2 of /.test(text($('#lgcount'))), text($('#lgcount')));
    $('#lgwrap').click(); await sleep(100);
    check('logs: Wrap long lines can be turned off', $('#lgbody').classList.contains('nowrap') && $('#lgwrap').getAttribute('aria-pressed') === 'false');
    $('#lgwrap').click(); await sleep(100);
    copied = null; $('#lgcopy').click(); await sleep(100);
    check('logs: Copy text copies the whole file', typeof copied === 'string' && copied.includes('CLIENT client-01'), String(copied).slice(0, 80));
    $('#fq').value = ''; $('#fq').dispatchEvent(new w.Event('input', { bubbles: true })); await sleep(300);
  } else check('logs: a run log with two machines to read', false, 'none in the mock site');
  const badLog = (await api('/api/logs')).logs.find((l) => /fail/.test(l.status || '') && l.files.some((x) => x.name.endsWith('.txt')));
  if (badLog) {
    $('#fs').value = 'bad'; change($('#fs')); await sleep(300);
    const o = $$('#loglist [role=option]').find((x) => x.dataset.row === badLog.id);
    if (o) { o.click(); await sleep(200); }
    await waitFor(() => $('#logread .lg-pre') && !/Loading/.test(text($('#logread .lg-pre'))), 6000);
    check('logs: a failed log is marked in the list and shows the failed command', !!o && o.classList.contains('bad') && (!!$('#logread mark.lg-err') || !/exit=[1-9]/.test(text($('#logread')))),
      o ? text($('#logread')).slice(0, 160) : 'not in the list');
    $('#fs').value = ''; change($('#fs')); await sleep(300);
  }
  check('logs: on a narrow screen the list opens the reader and Back returns', (() => { const p = $('#logpanes'); $$('#loglist [role=option]')[0].click();
    const opened = p.classList.contains('reading'); $('#logread [data-back]').click(); return opened && !p.classList.contains('reading'); })());
  const nar = /@media \(max-width:860px\)\{\.logs2\{grid-template-columns:1fr\}[^}]*\}[^@]*\.logs2:not\(\.reading\) \.lg-read\{display:none\}/.test(css);
  check('logs: the two panes stack on a narrow screen', nar);
  check('logs: Archives stays on the screen', /Archives/.test(text($('main'))));
  check('logs: no script errors', !errsSince(e0).length, errsSince(e0).join(' | ').slice(0, 300));
  w.fetch = realFetch;

  console.log(fails ? fails + ' check(s) failed' : 'all flows ok');
  w.close(); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
