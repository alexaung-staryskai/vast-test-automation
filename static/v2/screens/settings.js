/* VAST Test Bench v2 · Site settings (/site/settings/:tab) and App settings (/settings).
   Site settings edit this site's config.yaml, grouped by job. Every value of the classic Configuration tab is here:
   the curated fields first, then "More settings in this section" for anything else. Form edits are kept while you
   move between tabs; Save writes only what changed (mount and elbencho values go through the same checks as the
   classic Mount and elbencho cards). The Text (YAML) tab edits the file as text. */
(function () {
  'use strict';
  const t = V2.t, h = V2.html, raw = V2.raw, enc = encodeURIComponent;
  const clone = (o) => (o === undefined ? undefined : JSON.parse(JSON.stringify(o)));
  const isObj = (x) => x != null && typeof x === 'object' && !Array.isArray(x);
  const getAt = (o, p) => p.split('.').reduce((a, k) => (a == null ? undefined : a[k]), o);
  function setAt(o, p, v) {
    const ks = p.split('.'); let x = o;
    for (const k of ks.slice(0, -1)) { if (!isObj(x[k])) x[k] = {}; x = x[k]; }
    if (v === undefined) delete x[ks[ks.length - 1]]; else x[ks[ks.length - 1]] = v;
  }
  /* Changed leaf paths between the edited copy and the file (lists count as one value). */
  function diff(a, b, base, out) {
    out = out || [];
    const empty = (x) => x === undefined || (isObj(x) && !Object.keys(x).length);
    if (empty(a) && empty(b)) return out;
    if ((isObj(a) || a === undefined) && (isObj(b) || b === undefined)) {
      const A = a || {}, B = b || {};
      for (const k of new Set([...Object.keys(A), ...Object.keys(B)])) diff(A[k], B[k], base ? base + '.' + k : k, out);
    } else if (JSON.stringify(a) !== JSON.stringify(b)) out.push(base);
    return out;
  }
  function errText(e) {
    const d = e && e.data && e.data.detail;
    if (d && Array.isArray(d.errors)) return d.errors.join(' · ');
    return (e && e.message) || String(e);
  }
  async function busy(btn, label, fn) {
    if (!btn) return fn();
    const old = btn.innerHTML; btn.disabled = true; btn.setAttribute('aria-busy', 'true'); if (label) btn.textContent = label;
    try { return await fn(); } finally { btn.disabled = false; btn.removeAttribute('aria-busy'); btn.innerHTML = old; }
  }
  function download(name, text, type) {
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type: type || 'text/plain' })); a.download = name;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  /* ---------- editor state (kept while moving between tabs) ---------- */
  const ST = { site: null, data: null, orig: null, mtime: null, text: '', fileText: '', es: null, esMap: {}, esDef: {}, cc: null, msg: null };
  const dirtyPaths = () => (ST.data ? diff(ST.data, ST.orig, '') : []);
  const textDirty = () => ST.text !== ST.fileText;
  async function load(force) {
    const site = V2.site ? V2.site.path : '';
    if (!force && ST.site === site && ST.data) return;
    const [r, es] = await Promise.all([V2.get('/api/config/raw'), V2.get('/api/elbencho-settings', { quiet: true }).catch(() => null)]);
    Object.assign(ST, { site, data: clone(r.data), orig: clone(r.data), mtime: r.mtime, text: r.text, fileText: r.text, path: r.path, es, esMap: {}, esDef: {} });
    if (es) for (const [tab, list] of Object.entries(es.tabs)) for (const f of list) { ST.esMap[f.section + '.' + f.key] = tab; ST.esDef[f.section + '.' + f.key] = f.value; }
  }
  window.addEventListener('beforeunload', (e) => { if ((ST.data && dirtyPaths().length) || (ST.data && textDirty())) { e.preventDefault(); e.returnValue = ''; } });

  /* ---------- fields ---------- */
  /* f = {p: path, l: label, hint, type: text|secret|num|bool|select|list|long|json|checks, opts: [[value, label]], def, adv, wide, ph} */
  function cur(f) { const v = getAt(ST.data, f.p); return v !== undefined ? v : ST.esDef[f.p] !== undefined ? ST.esDef[f.p] : f.def; }
  function field(f) {
    const v = cur(f), id = 'f-' + f.p.replace(/[^\w]/g, '-');
    const changed = dirtySet.has(f.p) ? ' st-changed' : '';
    const cls = (f.adv ? 'adv-only ' : '') + 'fld';
    const style = f.wide || f.type === 'long' || f.type === 'json' || f.type === 'checks' ? raw(' style="grid-column:1/-1"') : '';
    const hint = f.hint ? h`<span class="hint${f.hint.includes('${') ? ' adv-only' : ''}">${t(f.hint)}</span>` : '';
    const s = v == null ? '' : v;
    if (f.type === 'bool') return h`<label class="${cls} st-chk"${style}><input type="checkbox" data-p="${f.p}" data-type="bool" id="${id}"${v ? raw(' checked') : ''}> ${t(f.l)}${hint}</label>`;
    if (f.type === 'select') {
      const opts = f.opts.slice(); if (!opts.some(([x]) => JSON.stringify(x) === JSON.stringify(v)) && v !== undefined) opts.push([v, String(v)]);
      return h`<label class="${cls}"${style}>${t(f.l)}<select class="in${changed}" data-p="${f.p}" data-type="select" id="${id}">${opts.map(([x, l]) => h`<option value="${JSON.stringify(x)}"${JSON.stringify(x) === JSON.stringify(v) ? raw(' selected') : ''}>${t(l)}</option>`)}</select>${hint}</label>`;
    }
    if (f.type === 'checks') {
      const arr = Array.isArray(v) ? v : [];
      const opts = f.opts.concat(arr.filter((x) => !f.opts.some(([o]) => o === x)).map((x) => [x, x]));
      return h`<fieldset class="${cls}"${style} style="grid-column:1/-1;border:0;padding:0;margin:0"><legend>${t(f.l)}</legend><span style="display:flex;flex-wrap:wrap;gap:14px;padding:6px 0">
        ${opts.map(([x, l]) => h`<label class="st-chk"><input type="checkbox" data-pc="${f.p}" value="${x}"${arr.includes(x) ? raw(' checked') : ''}> ${l}</label>`)}</span>${hint}</fieldset>`;
    }
    if (f.type === 'list') return h`<label class="${cls}"${style}>${t(f.l)}<textarea class="in${changed}" rows="${Math.min(8, Math.max(2, (Array.isArray(v) ? v.length : 1) + 1))}" data-p="${f.p}" data-type="list" id="${id}">${Array.isArray(v) ? v.join('\n') : s}</textarea><span class="hint">${t('One per line')}${f.hint ? ' · ' + t(f.hint) : ''}</span></label>`;
    if (f.type === 'long') return h`<label class="${cls}"${style}>${t(f.l)}<textarea class="in${changed}" rows="3" data-p="${f.p}" data-type="text" spellcheck="false" id="${id}">${s}</textarea>${hint}</label>`;
    if (f.type === 'json') return h`<label class="${cls}"${style}>${t(f.l)}<textarea class="in${changed}" rows="${Math.min(14, JSON.stringify(v, null, 2).split('\n').length + 1)}" data-p="${f.p}" data-type="json" spellcheck="false" id="${id}">${JSON.stringify(v === undefined ? null : v, null, 2)}</textarea><span class="hint">${t('Written as JSON')}${f.hint ? ' · ' + t(f.hint) : ''}</span></label>`;
    const typ = f.type === 'secret' ? raw(' type="password" autocomplete="new-password"') : raw(' type="text"');
    const im = f.type === 'num' ? raw(' inputmode="decimal"') : '';
    return h`<label class="${cls}"${style}>${t(f.l)}<input class="in${changed}${f.mono ? ' mono' : ''}"${typ}${im} data-p="${f.p}" data-type="${f.type || 'text'}" id="${id}" value="${s}" placeholder="${f.ph || ''}" spellcheck="false">${hint}</label>`;
  }
  let dirtySet = new Set();
  function readInput(el) {
    const ty = el.dataset.type, v = el.value;
    if (ty === 'bool') return el.checked;
    if (ty === 'select') return JSON.parse(v);
    if (ty === 'num') { const s = v.trim(); return /^-?\d+(\.\d+)?$/.test(s) ? Number(s) : s; }
    if (ty === 'list') { const items = v.split('\n').map((x) => x.trim()).filter(Boolean); return items.every((x) => /^-?\d+(\.\d+)?$/.test(x)) && items.length ? items.map(Number) : items; }
    if (ty === 'json') return JSON.parse(v);
    return v;
  }
  function setValue(p, v) {
    const orig = getAt(ST.orig, p);
    if (orig === undefined && ST.esDef[p] !== undefined && String(v) === String(ST.esDef[p])) v = undefined;   // back to the default: leave the file as it was
    if (orig !== undefined && JSON.stringify(orig) === JSON.stringify(v)) v = clone(orig);
    setAt(ST.data, p, v);
  }

  /* generic "More settings": every key in a section that the curated fields above do not show */
  function more(section, covered, label) {
    const obj = getAt(ST.data, section);
    if (!isObj(obj)) return '';
    const keys = Object.keys(obj).filter((k) => !covered.includes(k));
    if (!keys.length) return '';
    const fs = keys.map((k) => { const v = obj[k], p = section + '.' + k;
      const type = typeof v === 'boolean' ? 'bool' : typeof v === 'number' ? 'num' : Array.isArray(v) && v.every((x) => x == null || typeof x !== 'object') ? 'list'
        : v && typeof v === 'object' ? 'json' : String(v).length > 60 ? 'long' : /password|token|secret/i.test(k) && !String(v).startsWith('${env:') ? 'secret' : 'text';
      return field({ p, l: k, type }); });
    return h`<details style="margin-top:14px"><summary>${label ? t(label) : t('More settings in this section ({0})', keys.length)}</summary><div class="form" style="margin-top:12px">${fs}</div></details>`;
  }
  const card = (title, lead, body, opts) => h`<section class="tile${opts && opts.adv ? ' adv-only' : ''}"${opts && opts.id ? raw(' id="' + opts.id + '"') : ''}><h2>${t(title)}</h2>${lead ? h`<p class="lead" style="margin-bottom:12px">${t(lead)}</p>` : ''}${body}</section>`;
  const form = (fs) => h`<div class="form">${fs.map(field)}</div>`;

  /* rows editor for a list of small objects (machines, VIP ranges) */
  function rows(path, cols, blank, opts) {
    const list = Array.isArray(getAt(ST.data, path)) ? getAt(ST.data, path) : [];
    return h`<div style="overflow-x:auto"><table><thead><tr>${cols.map(([, l]) => h`<th scope="col">${t(l)}</th>`)}${opts && opts.role ? h`<th scope="col">${t('Role')}</th>` : ''}<th scope="col"><span class="skip">${t('Actions')}</span></th></tr></thead>
      <tbody>${list.map((it, i) => h`<tr>${cols.map(([k, l, ty]) => h`<td><input class="in${ty === 'mono' ? ' mono' : ''}" style="width:100%" data-row="${path}" data-i="${i}" data-k="${k}" data-num="${ty === 'num' ? '1' : ''}" aria-label="${t(l)} ${i + 1}" value="${it && it[k] != null ? it[k] : ''}" spellcheck="false"></td>`)}
        ${opts && opts.role ? h`<td class="small">${i === 0 ? t('Coordinator') : t('Test machine')}</td>` : ''}
        <td style="white-space:nowrap"><button class="btn sm" data-rowact="up" data-row="${path}" data-i="${i}"${i ? '' : raw(' disabled')} aria-label="${t('Move up')}">${t('Up')}</button>
          <button class="danger sm" data-rowact="del" data-row="${path}" data-i="${i}">${t('Remove')}</button></td></tr>`)}</tbody></table></div>
      <button class="btn sm" data-rowact="add" data-row="${path}" data-blank="${JSON.stringify(blank)}" style="margin-top:8px">${t(opts && opts.addLabel ? opts.addLabel : 'Add')}</button>`;
  }

  /* ---------- tab contents ---------- */
  const AREAS = ['applications', 'database', 'events', 'hardware', 'logical', 'monitoring', 'security', 'settings', 'support'];
  const VERBS = ['view', 'create', 'edit', 'delete'];
  const ES_LABELS = {
    mount_point: ['Mount point', 'An absolute path with two levels or more'], export_path: ['Folder to mount', '${vars.view_path} = the test area folder'],
    vip: ['Address to mount from', 'auto = spread the machines over the test addresses'], options: ['Mount options', 'Comma-separated, no spaces'],
    command: ['Mount command', ''], read_ahead_kb: ['Read-ahead (KB)', '16384 = 16 MB'], read_ahead_command: ['Read-ahead command', ''],
    dir: ['Folder on each machine', '${client.name} = the machine name'], threads: ['Threads per machine (-t)', ''], dirs: ['Folders per thread (-n)', ''],
    files: ['Files per folder (-N)', ''], file_size: ['File size (-s)', 'For example 4g'], block_size: ['Block size (-b)', 'For example 1m'],
    flags: ['Extra flags', 'For example --direct'], idle_before_read_seconds: ['Wait between write and read (s)', 'Lets the cluster settle so reads are fair'],
    endpoint: ['Endpoint', 'auto = the test addresses'], bucket: ['Bucket', ''], object_size: ['Object size', ''],
    write_objects: ['Objects to write', 'For example file[1-2048]'], read_objects: ['Objects to read', ''], port: ['Service port', ''], timeout_seconds: ['Stop after (s)', ''],
  };
  const isCmd = (k) => /command$|^check_mount$|^options$/.test(k) && k !== 'options';
  function esCard(tab, title, lead) {
    const list = (ST.es && ST.es.tabs[tab]) || [];
    if (!list.length) return card(title, lead, h`<p class="muted">${tab === 'nfs3' ? t("This site's NFSv3 presets hold their own elbencho commands, so there is nothing to set here. Test plans use their own settings.") : t('Nothing to set here for this site.')}</p>`);
    const sec = list[0].section;
    const fs = list.map((f) => { const L = ES_LABELS[f.key] || [f.key, ''];
      const long = isCmd(f.key) || (sec.startsWith('elbencho') && f.key === 'options');
      return { p: sec + '.' + f.key, l: L[0], hint: L[1], type: long ? 'long' : ['threads', 'dirs', 'files', 'idle_before_read_seconds', 'read_ahead_kb', 'port', 'timeout_seconds'].includes(f.key) ? 'num' : 'text', adv: long, mono: true }; });
    const covered = list.map((f) => f.key);
    return card(title, lead, h`${form(fs)}<p class="small muted adv-only">${t('Commands are shown in Advanced mode only.')}</p>${more(sec, covered)}`);
  }

  const TABS = [['access', 'Access'], ['test-area', 'Test area'], ['tools', 'Tools'], ['run', 'Running and reports'], ['yaml', 'Text (YAML)']];
  function tabAccess() {
    return h`${card('Cluster connection (VMS)', 'How the app signs in to the cluster API.', h`${form([
      { p: 'vms.url', l: 'Cluster address (VMS)', ph: 'https://10.20.0.2', wide: true, mono: true },
      { p: 'vms.api_base', l: 'API path', hint: 'VMS 5.5 uses /api/v8', mono: true },
      { p: 'vms.auth_type', l: 'Sign in with', type: 'select', opts: [['api_token', 'API token'], ['bearer', 'User name and password'], ['basic', 'Basic sign-in']] },
      { p: 'vms.api_token', l: 'API token', type: 'secret', hint: 'Or ${env:VMS_API_TOKEN} to read it from a variable' },
      { p: 'vms.username', l: 'User name' }, { p: 'vms.password', l: 'Password', type: 'secret' },
      { p: 'vms.token_endpoint', l: 'Token address', hint: 'Only for user name and password', mono: true },
      { p: 'vms.timeout_seconds', l: 'Wait for an answer (seconds)', type: 'num' },
      { p: 'vms.health_endpoint', l: 'Address used by Test connection', mono: true },
      { p: 'vms.verify_ssl', l: 'Check the certificate', type: 'bool' }])}
      <div style="display:flex;gap:10px;align-items:center;margin-top:12px"><button class="btn" id="vmsTest">${t('Test connection')}</button><span id="vmsOut" class="small" aria-live="polite"></span></div>
      ${more('vms', ['url', 'api_base', 'auth_type', 'api_token', 'username', 'password', 'token_endpoint', 'timeout_seconds', 'health_endpoint', 'verify_ssl'])}`)}
    ${card('Signing in to the test machines (SSH)', 'Used for every console and every test. A machine can have its own user and password on the Machines screen.', h`${form([
      { p: 'ssh.username', l: 'User name' }, { p: 'ssh.password', l: 'Password', type: 'secret', hint: 'Or ${env:SSH_PASSWORD}; empty = SSH keys only' },
      { p: 'ssh.port', l: 'Port', type: 'num', def: 22 },
      { p: 'ssh.use_sudo', l: 'Use sudo', type: 'select', def: 'auto', opts: [['auto', 'Automatic: when the user is not root'], [true, 'Always'], [false, 'Never']] },
      { p: 'ssh.connect_timeout_seconds', l: 'Wait to connect (seconds)', type: 'num', def: 15 },
      { p: 'ssh.connect_retries', l: 'Retries when connecting', type: 'num', def: 2, hint: 'Helps on a slow VPN' },
      { p: 'ssh.idle_close_minutes', l: 'Close idle consoles after (minutes)', type: 'num', def: 60, hint: '0 = never' }])}
      ${more('ssh', ['username', 'password', 'port', 'use_sudo', 'connect_timeout_seconds', 'connect_retries', 'idle_close_minutes'])}`)}
    ${card('Test machines', 'Same list as the Machines screen. The first machine is the coordinator. Passwords for single machines are set on the Machines screen.',
      h`${rows('clients', [['name', 'Name'], ['host', 'Address', 'mono'], ['port', 'Port', 'num'], ['username', 'User']], { name: '', host: '' }, { role: true, addLabel: 'Add machine' })}
      <p class="small muted"><a href="#/site/machines">${t('Test, connect and check software on the Machines screen')}</a></p>`)}
    ${card('This app', 'Where the app runs and where it keeps files.', h`${form([
      { p: 'app.host', l: 'App address', hint: 'Keep 127.0.0.1: the app holds passwords and shell access', mono: true },
      { p: 'app.port', l: 'Port', type: 'num' }, { p: 'app.results_dir', l: 'Results folder', mono: true }, { p: 'app.tenants_file', l: 'Test areas file', mono: true },
      { p: 'app.store_secrets', l: 'Also save the test area passwords and S3 keys', type: 'bool' }])}
      <p class="small muted">${t('A new address or port is used after the app restarts.')}</p>${more('app', ['host', 'port', 'results_dir', 'tenants_file', 'store_secrets'])}`)}`;
  }
  const NAMES = [['tenant_name', 'Test area (tenant) name'], ['tenant_admin_username', 'Admin login'], ['tenant_admin_password', 'Admin password', 'secret', 'Empty = a random one is made'],
    ['tenant_admin_role', 'Admin role name'], ['vip_pool_name', 'Address pool name'], ['s3_user_name', 'S3 user name'], ['view_name', 'Folder (view) name'],
    ['view_path', 'Folder path'], ['bucket_name', 'Bucket name'], ['view_policy_name', 'Access rules (view policy) name']];
  const LIMITS = [['quota_name', 'Space limit name'], ['quota_hard_limit', 'Hard space limit', '', 'For example 20 TB'], ['quota_soft_limit', 'Soft space limit', '', '0 TB = none'],
    ['qos_name', 'Speed limit name'], ['qos_read_limit', 'Read speed limit', '', '0 = no limit (best for testing); at least 100 MB/s when set'], ['qos_write_limit', 'Write speed limit', '', '0 = no limit; at least 100 MB/s when set']];
  function tabTestArea() {
    const v = (list) => list.map(([k, l, ty, hint]) => ({ p: 'vars.' + k, l, type: ty || 'text', hint: hint || (k !== 'tenant_name' ? '${vars.tenant_name} is filled in for you' : 'Every other name follows it') }));
    const perms = getAt(ST.data, 'tenant_admin.role_permissions');
    const permSet = new Set(Array.isArray(perms) ? perms : []);
    const steps = getAt(ST.data, 'provisioning.steps') || [];
    return h`${card('Names', 'Names the setup steps give each item.', h`${form(v(NAMES).concat([
      { p: 'vars.view_policy_flavor', l: 'Access rules type', type: 'select', opts: [['MIXED_LAST_WINS', 'Mixed, last write wins'], ['NFS', 'NFS only'], ['SMB', 'SMB only'], ['S3_NATIVE', 'S3 native'], ['BLOCK', 'Block']] },
      { p: 'vars.view_protocols', l: 'Protocols on the folder', type: 'checks', opts: [['NFS', 'NFSv3'], ['NFS4', 'NFSv4'], ['S3', 'S3']], hint: 'NFSv4 goals need NFS4 here' }]))}`)}
    ${card('Space and speed limits', 'Leave speed limits off while testing: they cap every result.', h`${form(v(LIMITS))}
      ${more('vars', NAMES.concat(LIMITS).map((x) => x[0]).concat(['view_policy_flavor', 'view_protocols']), 'Other values')}`)}
    ${card('Address pool (VIPs)', 'Where the test addresses come from.', h`<div class="h">${t('Ranges the pool may use')}</div>${rows('vip_pool.ranges', [['start', 'Start', 'mono'], ['end', 'End', 'mono']], { start: '', end: '' }, { addLabel: 'Add range' })}
      <div style="margin-top:14px">${form([{ p: 'vip_pool.ip_count', l: 'Addresses in the pool', type: 'num', hint: 'At least 5' }, { p: 'vip_pool.subnet_cidr', l: 'Subnet size (CIDR)', type: 'num' },
        { p: 'vip_pool.gateway', l: 'Gateway', hint: 'Optional' }, { p: 'vip_pool.vlan', l: 'VLAN', type: 'num', hint: '0 = none' },
        { p: 'vip_pool.role', l: 'Role', type: 'select', opts: [['PROTOCOLS', 'Protocols'], ['REPLICATION', 'Replication']] },
        { p: 'vip_pool.auto_select', l: 'Pick a free block for me', type: 'bool', def: true },
        { p: 'vip_pool.ping_check', l: 'Also ping free addresses from this laptop', type: 'bool' }])}</div>
      ${more('vip_pool', ['ranges', 'ip_count', 'subnet_cidr', 'gateway', 'vlan', 'role', 'auto_select', 'ping_check'])}`)}
    ${card('Admin role permissions', 'What the test area admin may do.', h`<div style="overflow-x:auto"><table class="st-perm"><thead><tr><th scope="col">${t('Area')}</th>${VERBS.map((x) => h`<th scope="col">${t({ view: 'View', create: 'Create', edit: 'Edit', delete: 'Delete' }[x])}</th>`)}</tr></thead>
      <tbody>${AREAS.map((a) => h`<tr><th scope="row">${((s) => s.charAt(0).toUpperCase() + s.slice(1))(t(a))}</th>${VERBS.map((x) => h`<td><input type="checkbox" data-perm="${x}_${a}" aria-label="${t(x)} ${t(a)}"${permSet.has(x + '_' + a) ? raw(' checked') : ''}></td>`)}</tr>`)}</tbody></table></div>
      <div style="margin-top:10px">${form([{ p: 'tenant_admin.user_type', l: 'Admin user type' }, { p: 'tenant_admin.password_length', l: 'Length of a made-up password', type: 'num' }])}</div>
      ${more('tenant_admin', ['role_permissions', 'user_type', 'password_length'])}`)}
    ${card('Setup steps', 'Run in this order by Set up test area. In Advanced mode you can edit the API call behind a step.', h`${form([
      { p: 'provisioning.on_existing', l: 'If an item already exists', type: 'select', def: 'fail', opts: [['fail', 'Stop and tell me'], ['reuse', 'Re-use it']] },
      { p: 'provisioning.continue_on_error', l: 'Carry on after a failed step', type: 'bool' }])}
      <ol style="list-style:none;padding:0;margin:12px 0 0">${steps.map((s, i) => h`<li class="row" style="align-items:flex-start"><span class="muted" style="width:22px">${i + 1}</span>
        <div style="flex:1;min-width:220px"><b>${s.name || s.id}</b>${s.type === 'vip_check' ? h`<div class="small muted">${t('reads the address map')}</div>` : h`<div class="small muted mono adv-only">${(s.method || 'POST') + ' ' + (s.endpoint || '')}</div>`}
          <details class="adv-only"><summary class="small">${t('Edit API call')}</summary><textarea class="in" style="width:100%;margin-top:6px" rows="${Math.min(24, JSON.stringify(s, null, 2).split('\n').length + 1)}" data-step="${i}" spellcheck="false" aria-label="${t('API call of step {0}', i + 1)}">${JSON.stringify(s, null, 2)}</textarea></details></div>
        <button class="btn sm adv-only" data-rowact="up" data-row="provisioning.steps" data-i="${i}"${i ? '' : raw(' disabled')}>${t('Up')}</button>
        <button class="danger sm adv-only" data-rowact="del" data-row="provisioning.steps" data-i="${i}">${t('Remove')}</button></li>`)}</ol>
      ${more('provisioning', ['on_existing', 'continue_on_error', 'steps'])}`)}`;
  }
  function tabTools() {
    const vp = (k, l, ty, hint, extra) => Object.assign({ p: 'vperfcheck.' + k, l, type: ty || 'text', hint }, extra || {});
    return h`${esCard('mount3', 'Mounts: NFSv3', 'How each machine mounts the test folder.')}
    ${esCard('mount4', 'Mounts: NFSv4', 'Used by NFSv4 goals and the NFSv4 menu commands. NFSv3 stays mounted at its own place.')}
    ${esCard('nfs3', 'elbencho: files (NFSv3)', 'Defaults for the NFSv3 elbencho menu commands.')}
    ${esCard('nfs4', 'elbencho: files (NFSv4)', 'Defaults for the NFSv4 elbencho menu commands.')}
    ${esCard('s3', 'elbencho: S3', 'Defaults for S3 runs.')}
    ${card('fio: files', 'Plans can pick fio or elbencho. fio follows VAST\'s recommended settings, set per plan, so there is nothing to change here.', h`<table><tbody>
      <tr><th scope="row">${t('IO engine')}</th><td>libaio</td></tr><tr><th scope="row">${t('Jobs per machine')}</th><td>${t('one per CPU core')}</td></tr>
      <tr><th scope="row">${t('Queue depth')}</th><td>16</td></tr><tr><th scope="row">${t('Block size')}</th><td>${t('1 MiB for throughput, 4 KiB random for IOPS')}</td></tr>
      <tr><th scope="row">${t('Direct IO')}</th><td>${t('on')}</td></tr></tbody></table>
      <p class="small"><a href="https://docs.vastdata.com/docs/how-to-benchmark-vast-data-with-fio" target="_blank" rel="noopener">${t('VAST guide: how to benchmark with fio')}</a></p>`)}
    ${card('vperfcheck: VAST health check', 'Settings for the vperfcheck step in a plan.', h`${form([
      vp('url', 'Download from', 'text', '', { wide: true, mono: true }), vp('install_dir', 'Install folder', 'text', 'On the shared VAST folder, so every machine sees it', { mono: true }),
      vp('dir', 'Data folder', 'text', '', { mono: true }), vp('prep', 'Prepare data', 'text', 'auto, keep (check existing data) or a size such as 1t'),
      vp('time', 'Time per profile', 'text', 'For example 1m'), vp('threads', 'Threads per machine', 'text', 'Empty = the profile decides'),
      vp('elbencho_args', 'Extra elbencho arguments', 'text', '', { mono: true }), vp('timeout_seconds', 'Stop after (s)', 'num'),
      vp('s3.bucket', 'S3 bucket', 'text', '', { mono: true }), vp('s3.prefix', 'S3 prefix'), vp('s3.endpoint', 'S3 endpoint', 'text', 'auto = the test addresses'),
      vp('file_tests', 'File profiles', 'checks', '', { opts: ['file-read-bw', 'file-read-iops', 'file-write-bw', 'file-write-iops'].map((x) => [x, x]) }),
      vp('s3.tests', 'S3 profiles', 'checks', '', { opts: ['s3-read-bw', 's3-read-iops', 's3-write-bw'].map((x) => [x, x]) }),
      vp('noloop', 'Run each profile once', 'bool'), vp('lat', 'Measure latency', 'bool'), vp('verbose', 'Show elbencho commands', 'bool'), vp('stop_services_after', 'Stop services after', 'bool')])}
      ${more('vperfcheck', ['url', 'install_dir', 'dir', 'prep', 'time', 'threads', 'elbencho_args', 'timeout_seconds', 's3', 'file_tests', 'noloop', 'lat', 'verbose', 'stop_services_after'])}`)}`;
  }
  function tabRun() {
    const sys = getAt(ST.data, 'packages.system'), req = getAt(ST.data, 'packages.required');
    const groups = (getAt(ST.data, 'command_groups') || []).map((g, i) => [g, i]).filter(([g]) => !isCustom(g));
    const byMenu = {};
    groups.forEach(([g, i]) => { const m = g.menu || (g.section === 'packages' ? 'Machine commands' : 'Presets'); (byMenu[m] = byMenu[m] || []).push([g, i]); });
    return h`${card('Software on the machines', 'Checked and installed from the Machines screen, with each machine\'s own package manager (dnf, apt or zypper).', h`
      <div class="h">${t('System packages')}</div><div>${(Array.isArray(sys) ? sys : []).map((n, i) => h`<span class="st-chip">${typeof n === 'string' ? n : n && n.name}<button data-sysdel="${i}" aria-label="${t('Remove {0}', typeof n === 'string' ? n : n && n.name)}">×</button></span>`)}
        <span style="display:inline-flex;gap:6px"><input class="in" id="sysAdd" placeholder="${t('package name')}" aria-label="${t('Add a system package')}" style="width:160px"><button class="btn sm" id="sysAddBtn">${t('Add')}</button></span></div>
      <div class="h" style="margin-top:14px">${t('Tools checked by a command')}</div>
      <table><thead><tr><th scope="col">${t('Name')}</th><th scope="col">${t('Check command')}</th><th scope="col"><span class="skip">${t('Actions')}</span></th></tr></thead><tbody>
        ${(Array.isArray(req) ? req : []).map((p, i) => h`<tr><td><b>${p.name}</b>${p.install ? h` <span class="small muted">${t('own install command')}</span>` : ''}</td>
          <td><input class="in mono" style="width:100%" data-row="packages.required" data-i="${i}" data-k="check" value="${p.check || ''}" aria-label="${t('Check command for {0}', p.name)}"></td>
          <td><button class="danger sm" data-rowact="del" data-row="packages.required" data-i="${i}">${t('Remove')}</button></td></tr>`)}</tbody></table>
      <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap"><input class="in" id="reqName" placeholder="${t('name, e.g. fio')}" aria-label="${t('New tool name')}"><input class="in mono" id="reqCheck" placeholder="fio --version" aria-label="${t('New tool check command')}" style="flex:1;min-width:200px"><button class="btn sm" id="reqAdd">${t('Add tool')}</button></div>
      <div class="adv-only">${(Array.isArray(req) ? req : []).length ? field({ p: 'packages.required', l: 'Tools as JSON (install, uninstall and package names)', type: 'json' }) : ''}</div>
      ${more('packages', ['system', 'required'], 'Package managers and other values')}`)}
    ${card('Running commands', 'How commands run on the machines.', h`${form([
      { p: 'execution.delay_between_commands_seconds', l: 'Pause between commands (s)', type: 'num' }, { p: 'execution.command_timeout_seconds', l: 'Stop a command after (s)', type: 'num' },
      { p: 'execution.stop_on_error', l: 'Stop at the first error', type: 'bool' }, { p: 'execution.parallel_clients', l: 'Run on all machines at once', type: 'bool' },
      { p: 'execution.use_pty', l: 'Let commands ask questions (terminal mode)', type: 'bool' }, { p: 'execution.input_idle_seconds', l: 'Wait before asking you to answer (s)', type: 'num' },
      { p: 'execution.input_prompt_regex', l: 'What counts as a question', wide: true, mono: true, hint: 'A regular expression', adv: true }])}
      ${more('execution', ['delay_between_commands_seconds', 'command_timeout_seconds', 'stop_on_error', 'parallel_clients', 'use_pty', 'input_idle_seconds', 'input_prompt_regex'])}`)}
    ${card('Command menus', 'The menus of the consoles in Advanced mode. Your own commands are in My commands below.', h`
      ${Object.entries(byMenu).map(([m, list]) => h`<div class="row" style="align-items:flex-start"><b style="min-width:140px">${t(m)}</b><div style="flex:1">${list.map(([g, i]) => h`<div style="margin-bottom:6px">
        <input class="in" data-row="command_groups" data-i="${i}" data-k="label" value="${g.label || g.id}" aria-label="${t('Menu name of {0}', g.id)}" style="min-width:240px">
        <span class="small muted">${V2.plural((g.commands || []).length, '{0} command', '{0} commands')}</span>
        <details class="adv-only"><summary class="small">${t('Edit')}</summary><textarea class="in" style="width:100%" rows="${Math.min(20, JSON.stringify(g, null, 2).split('\n').length + 1)}" data-group="${i}" spellcheck="false" aria-label="${t('Commands of {0}', g.label || g.id)}">${JSON.stringify(g, null, 2)}</textarea></details></div>`)}</div></div>`)}
      <p class="small muted">${t('Values like ${mount.mount_point}, ${tenant_vip.start} and ${client.name} are filled in on each machine.')}</p>`)}
    <section class="tile" id="ccTile"></section>
    <section class="tile" id="rtTile"></section>
    ${card('Report labels', 'Shown in reports: the network diagram and the cover.', form([
      { p: 'report.labels.front_switch', l: 'Front-end switch name' }, { p: 'report.labels.back_switch', l: 'Back-end switch name' },
      { p: 'report.labels.dbox_model', l: 'DBox model' }, { p: 'report.labels.author', l: 'Report author' }]))}
    <section class="tile"><h2>${t('Export or import site settings')}</h2><p class="lead">${t('Export makes a zip of this site\'s settings to set up the same test elsewhere. Import makes a new site from such a zip; it never overwrites a site.')}</p>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:10px">
        <label class="st-chk fld"><input type="checkbox" id="expPw"> ${t('Include saved passwords')}</label>
        <button class="btn" id="expCfg">${t('Export site settings')}</button><a class="btn" href="/api/sites/export?include_results=true">${t('Download the whole site')}</a>
        <button class="btn" id="impBtn">${t('Import a site zip')}</button><input type="file" id="impFile" accept=".zip" hidden></div>
      <p class="small muted">${t('Without the tick, passwords and keys are left out of the export.')}</p><div id="impOut" aria-live="polite"></div></section>`;
  }
  const isCustom = (g) => (g && g.menu ? String(g.menu).trim().toLowerCase() === 'customs' : !BUILTIN.has(g && g.id) && (g && g.section || 'presets') !== 'packages');
  const BUILTIN = new Set(['precheck', 'client_info', 'vastnfs_version', 'ping_vip', 'mount', 'mount_status', 'readahead', 'unmount', 'elbencho_write', 'elbencho_read', 'elbencho',
    'elbencho_s3_write', 'elbencho_s3_read', 'elbencho_nfs4_write', 'elbencho_nfs4_read', 'elbencho_nfs4', 'elbencho_nfs4_delete', 'mount_nfs4', 'mount_status_nfs4', 'readahead_nfs4', 'unmount_nfs4', 'elbencho_delete', 'drop_caches']);

  /* ---------- My commands (own save: it rewrites only the custom menu items) ---------- */
  async function drawCustom(box) {
    if (!ST.cc) { try { const r = await V2.get('/api/custom-commands'); ST.cc = { list: r.commands, mtime: r.mtime, dirty: false }; } catch (e) { V2.set(box, h`<h2>${t('My commands')}</h2><p>${errText(e)}</p>`); return; } }
    const cc = ST.cc;
    V2.set(box, h`<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center"><h2 style="flex:1">${t('My commands')}</h2>${cc.dirty ? h`<span class="pill warn">${t('Not saved yet')}</span>` : ''}
        <button class="btn sm" id="ccImport">${t('Import')}</button><button class="btn sm" id="ccExport">${t('Export')}</button><input type="file" id="ccFile" accept=".yaml,.yml,.json,.txt" hidden></div>
      <p class="lead">${t('Added to the Customs menu of the consoles.')}</p>
      ${!cc.list.length ? h`<div class="empty">${t('No commands yet. Click New command, give it a name and the Linux commands, then Save my commands.')}</div>` : ''}
      ${cc.list.map((c, i) => c.editable === false ? h`<div class="row" style="align-items:flex-start"><b>${c.label}</b><span class="small muted">${t('Written by hand in the settings file: edit it in Text (YAML).')}</span><pre style="flex-basis:100%">${c.text}</pre></div>`
        : h`<div class="row" style="align-items:flex-start;flex-direction:column" data-cc="${i}">
          <div style="display:flex;gap:10px;flex-wrap:wrap;width:100%;align-items:flex-end">
            <label class="fld" style="flex:1;min-width:200px">${t('Name in the Customs menu')}<input class="in" data-ck="label" value="${c.label}" maxlength="60"></label>
            <label class="fld">${t('How it runs')}<select class="in" data-ck="mode"><option value="lines"${c.mode !== 'script' ? raw(' selected') : ''}>${t('One command per line')}</option><option value="script"${c.mode === 'script' ? raw(' selected') : ''}>${t('One script')}</option></select></label>
            <button class="btn sm" data-cact="up"${i ? '' : raw(' disabled')}>${t('Up')}</button><button class="danger sm" data-cact="del">${t('Remove')}</button></div>
          <label class="fld" style="width:100%">${c.mode === 'script' ? t('Script (runs as one bash script)') : t('Linux commands (one per line, run in order)')}<textarea class="in" data-ck="text" rows="${Math.min(12, Math.max(3, (c.text || '').split('\n').length + 1))}" spellcheck="false">${c.text}</textarea></label>
          <div style="display:flex;gap:16px;flex-wrap:wrap;align-items:center"><label class="st-chk"><input type="checkbox" data-ck="sudo"${c.sudo ? raw(' checked') : ''}> ${t('Run with sudo')}</label>
            <label class="st-chk"><input type="checkbox" data-ck="results"${c.results ? raw(' checked') : ''}> ${t('Save elbencho results')}</label>
            <label class="fld" style="flex-direction:row;align-items:center;gap:8px">${t('Ask before running')}<input class="in" data-ck="confirm" value="${c.confirm || ''}" placeholder="${t('Message shown first (empty = do not ask)')}" style="min-width:260px"></label></div></div>`)}
      <div style="display:flex;gap:10px;margin-top:12px"><button class="btn" id="ccAdd">${t('New command')}</button><button class="btn" id="ccSave"${cc.dirty ? '' : raw(' disabled')}>${t('Save my commands')}</button><button class="btn" id="ccUndo"${cc.dirty ? '' : raw(' disabled')}>${t('Undo')}</button></div>
      <div id="ccMsg" class="small" aria-live="polite"></div>`);
    const payload = () => cc.list.map((c) => c.editable === false ? { id: c.id, keep: true } : { id: c.id, label: c.label, mode: c.mode === 'script' ? 'script' : 'lines', text: c.text || '', sudo: !!c.sudo, confirm: c.confirm || '', results: !!c.results });
    const mark = () => { if (!cc.dirty) { cc.dirty = true; drawCustom(box); } };
    V2.$$('[data-cc]', box).forEach((row) => { const c = cc.list[+row.dataset.cc];
      V2.$$('[data-ck]', row).forEach((el) => { el.addEventListener(el.type === 'checkbox' || el.tagName === 'SELECT' ? 'change' : 'input', () => {
        c[el.dataset.ck] = el.type === 'checkbox' ? el.checked : el.value;
        if (el.dataset.ck === 'mode') { cc.dirty = true; drawCustom(box); } else mark(); }); });
      V2.$$('[data-cact]', row).forEach((b) => { b.onclick = async () => { const i = +row.dataset.cc;
        if (b.dataset.cact === 'del') { if (!(await V2.ask({ title: t('Remove {0}?', c.label || t('this command')), danger: true, ok: t('Remove'), body: t('Takes effect when you click Save my commands.') }))) return; cc.list.splice(i, 1); }
        else if (i > 0) [cc.list[i - 1], cc.list[i]] = [cc.list[i], cc.list[i - 1]];
        cc.dirty = true; drawCustom(box); }; }); });
    V2.$('#ccAdd', box).onclick = () => { cc.list.push({ id: null, label: '', mode: 'lines', text: '', sudo: false, confirm: '', results: false, editable: true }); cc.dirty = true; drawCustom(box); };
    V2.$('#ccUndo', box).onclick = async () => { ST.cc = null; await drawCustom(box); };
    V2.$('#ccSave', box).onclick = (e) => busy(e.currentTarget, t('Saving…'), async () => {
      try { const r = await V2.put('/api/custom-commands', { commands: payload(), base_mtime: cc.mtime }, { quiet: true });
        ST.cc = { list: r.commands, mtime: r.mtime, dirty: false };
        await refreshFileOnly();
        V2.toast(V2.plural(r.commands.length, 'Saved {0} command. It is in the Customs menu.', 'Saved {0} commands. They are in the Customs menu.'), 'ok'); drawCustom(box);
      } catch (err) { V2.set(V2.$('#ccMsg', box), h`<span style="color:var(--red)">${t('Not saved:')} ${errText(err)}</span>`); }
    });
    V2.$('#ccExport', box).onclick = (e) => busy(e.currentTarget, null, async () => {
      if (!cc.list.some((c) => c.editable !== false)) { V2.toast(t('Nothing to export yet: add a command first.')); return; }
      const r = await V2.post('/api/custom-commands/export', { commands: payload() }); download(r.filename, r.text, 'text/yaml');
    });
    V2.$('#ccImport', box).onclick = () => { V2.$('#ccFile', box).value = ''; V2.$('#ccFile', box).click(); };
    V2.$('#ccFile', box).onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      try { const r = await V2.post('/api/custom-commands/import', { text: await f.text() }, { quiet: true });
        let added = 0;
        for (const c of r.commands) { let label = c.label, k = 2; while (cc.list.some((x) => String(x.label).toLowerCase() === label.toLowerCase())) label = (c.label + ' (' + (k++) + ')').slice(0, 60); cc.list.push(Object.assign({}, c, { label })); added++; }
        cc.dirty = true; await drawCustom(box);
        V2.set(V2.$('#ccMsg', box), V2.plural(added, 'Imported {0} command from {1}. Check it, then click Save my commands.', 'Imported {0} commands from {1}. Check them, then click Save my commands.', f.name) + (r.skipped.length ? ' ' + t('Skipped: {0}', r.skipped.join('; ')) : ''));
      } catch (err) { V2.set(V2.$('#ccMsg', box), h`<span style="color:var(--red)">${t('Not imported:')} ${errText(err)}</span>`); }
    };
  }
  /* After a save made by another card: take the new file as the base, keep the unsaved form edits on top. */
  async function refreshFileOnly() {
    const keep = dirtyPaths().map((p) => [p, clone(getAt(ST.data, p))]);
    const r = await V2.get('/api/config/raw');
    Object.assign(ST, { orig: clone(r.data), data: clone(r.data), mtime: r.mtime, fileText: r.text });
    if (!textDirty()) ST.text = r.text;
    keep.forEach(([p, v]) => setAt(ST.data, p, v));
  }

  /* ---------- Word report template ---------- */
  async function drawTemplate(box) {
    const ti = await V2.get('/api/reports/word-template', { quiet: true }).catch(() => ({ exists: false }));
    V2.set(box, h`<h2>${t('Report template (Word)')}</h2><p class="lead">${t('Saved in this site and included in Export site settings.')}</p>
      ${ti.exists ? h`<p>${t('Word reports use {0}: its page size, header and footer, logo, fonts and the styles Title, Heading 1, Heading 2, List Bullet and Table Grid.', ti.name)}</p>
        ${ti.error ? h`<p style="color:var(--red)">${V2.errorHtml(ti.error)}</p>` : ''}${ti.missing_styles && ti.missing_styles.length ? h`<p class="small" style="color:var(--amber)">${t('Missing styles: {0}. Plain formatting is used for them.', ti.missing_styles.join(', '))}</p>` : ''}
        ${ti.placeholders && ti.placeholders.length ? h`<p class="small muted">${t('Labels found: {0}', ti.placeholders.map((x) => '{{' + x + '}}').join(' '))}</p>` : ''}`
        : h`<p>${t('No template yet: the Word report uses a plain built-in layout. Start from the starter template or upload your company\'s .docx.')}</p>`}
      <p class="small muted">${t('Labels filled in anywhere: {{title}} {{site}} {{tenant}} {{date}} {{author}} {{vms}} {{period}}. A paragraph with only {{content}} is where the report goes.')}</p>
      <div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn" id="rtUp">${t('Upload template')}</button><input type="file" id="rtFile" accept=".docx" hidden>
        ${ti.exists ? h`<a class="btn" href="/api/reports/word-template/file">${t('Download current')}</a>` : ''}<a class="btn" href="/api/reports/word-template/starter">${t('Download a starter')}</a>
        ${ti.exists ? h`<button class="danger" id="rtDel">${t('Remove')}</button>` : ''}</div><div id="rtMsg" class="small" aria-live="polite"></div>`);
    V2.$('#rtUp', box).onclick = () => { V2.$('#rtFile', box).value = ''; V2.$('#rtFile', box).click(); };
    V2.$('#rtFile', box).onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      V2.set(V2.$('#rtMsg', box), t('Checking {0}…', f.name));
      try { const r = await fetch('/api/reports/word-template?filename=' + enc(f.name), { method: 'PUT', body: f }); const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'HTTP ' + r.status);
        V2.toast(t('Template {0} saved. The next Word report uses it.', f.name), 'ok'); await refreshFileOnly(); drawTemplate(box);
      } catch (err) { V2.set(V2.$('#rtMsg', box), h`<span style="color:var(--red)">${t('Not uploaded:')} ${err.message}</span>`); }
    };
    const del = V2.$('#rtDel', box);
    if (del) del.onclick = async () => {
      if (!(await V2.ask({ title: t('Remove the report template?'), danger: true, ok: t('Remove'), body: t('Word reports go back to the built-in layout. Reports already made do not change.') }))) return;
      busy(del, null, async () => { await V2.del('/api/reports/word-template'); await refreshFileOnly(); drawTemplate(box); });
    };
  }

  /* ---------- the Site settings screen ---------- */
  V2.route('/site/settings/:tab', { nav: 'settings', site: true, title: 'Site settings', render: async (main, params) => {
    const tab = TABS.some((x) => x[0] === params.tab) ? params.tab : 'access';
    await load(false);
    const textMode = tab === 'yaml';
    function bar() {
      const n = dirtyPaths().length, td = textDirty();
      return h`<div class="st-bar" role="region" aria-label="${t('Save bar')}">
        <span class="tabs" role="group" aria-label="${t('Edit as')}"><a class="btn sm" href="#/site/settings/${textMode ? (ST.lastTab || 'access') : tab}" aria-pressed="${!textMode}">${t('Form')}</a><a class="btn sm${textMode ? '' : ' adv-only'}" href="#/site/settings/yaml" aria-pressed="${textMode}">${t('Text (YAML)')}</a></span>
        <span id="stCount">${textMode ? (td ? h`<span class="pill warn">${t('Text changed, not saved')}</span>` : h`<span class="pill ok">${t('No unsaved changes')}</span>`)
          : n ? h`<span class="pill warn">${V2.plural(n, '{0} unsaved change', '{0} unsaved changes')}</span>` : h`<span class="pill ok">${t('No unsaved changes')}</span>`}</span>
        <span id="stMsg" class="small" style="flex:1" aria-live="polite"></span>
        <button class="btn" id="stCheck">${t('Check')}</button><button class="btn" id="stUndo">${t('Undo')}</button><button class="pri" id="stSave">${t('Save')}</button></div>`;
    }
    if (!textMode) ST.lastTab = tab;
    dirtySet = new Set(dirtyPaths());
    const blockForm = !textMode && textDirty();
    const blockText = textMode && dirtyPaths().length > 0;
    const body = textMode ? yamlTab(blockText) : tab === 'access' ? tabAccess() : tab === 'test-area' ? tabTestArea() : tab === 'tools' ? tabTools() : tabRun();
    V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Site settings')), title: t('Site settings'),
      lead: t('Every setting of this site, grouped by job. The Get ready screens change the same settings step by step.') })}
      <nav class="tabs" aria-label="${t('Settings sections')}">${TABS.map(([k, l]) => h`<a class="btn${k === 'yaml' ? ' adv-only' : ''}" href="#/site/settings/${k}"${k === tab ? raw(' aria-current="page"') : ''}>${t(l)}${k === 'yaml' ? h` <span class="small muted">${t('for experts')}</span>` : ''}</a>`)}</nav>
      <div id="stBar">${bar()}</div>
      ${blockForm ? h`<div class="why">${t('The text in Text (YAML) has unsaved changes. Save or undo them there before you change the form.')} <a href="#/site/settings/yaml">${t('Go to the text')}</a></div>` : ''}
      <div id="stBody"${blockForm ? raw(' inert aria-disabled="true" style="opacity:.6"') : ''} style="display:flex;flex-direction:column;gap:18px">${body}</div>`);
    const $ = (s) => V2.$(s, main);
    const msg = (html) => V2.set($('#stMsg'), html);
    const redrawBar = () => { V2.set($('#stBar'), bar()); wireBar(); };
    const rerender = () => { const y = window.scrollY; V2.reload(); setTimeout(() => window.scrollTo(0, y), 0); };

    /* form edits */
    const after = (el, p) => { dirtySet = new Set(dirtyPaths()); if (el) el.classList.toggle('st-changed', dirtySet.has(p)); redrawBar(); };
    main.addEventListener('change', (e) => {
      const el = e.target;
      try {
        if (el.dataset.p) { setValue(el.dataset.p, readInput(el)); after(el, el.dataset.p); return; }
        if (el.dataset.pc) { const p = el.dataset.pc; const cur0 = Array.isArray(getAt(ST.data, p)) ? getAt(ST.data, p) : [];
          const boxes = V2.$$('[data-pc="' + p + '"]', main); const want = boxes.filter((b) => b.checked).map((b) => b.value);
          const out = cur0.filter((x) => want.includes(x)).concat(want.filter((x) => !cur0.includes(x))); setValue(p, out); after(null, p); return; }
        if (el.dataset.perm) { const p = 'tenant_admin.role_permissions'; const cur0 = (getAt(ST.data, p) || []).slice();
          const out = el.checked ? cur0.concat(cur0.includes(el.dataset.perm) ? [] : [el.dataset.perm]) : cur0.filter((x) => x !== el.dataset.perm); setValue(p, out); after(null, p); return; }
        if (el.dataset.row && el.dataset.k) { const p = el.dataset.row; const list = clone(getAt(ST.data, p) || []); const it = list[+el.dataset.i] || {};
          let v = el.value.trim(); if (el.dataset.num && /^\d+$/.test(v)) v = Number(v);
          if (v === '' && el.dataset.k !== 'name' && el.dataset.k !== 'host') delete it[el.dataset.k]; else it[el.dataset.k] = v;
          list[+el.dataset.i] = it; setValue(p, list); after(el, p); return; }
        if (el.dataset.step) { const list = clone(getAt(ST.data, 'provisioning.steps')); const s = JSON.parse(el.value);
          if (!isObj(s) || !s.id) throw new Error(t('A step needs an id')); list[+el.dataset.step] = s; setValue('provisioning.steps', list); after(el, 'provisioning.steps'); return; }
        if (el.dataset.group) { const list = clone(getAt(ST.data, 'command_groups')); const g = JSON.parse(el.value);
          if (!isObj(g) || !g.id) throw new Error(t('A menu item needs an id')); list[+el.dataset.group] = g; setValue('command_groups', list); after(el, 'command_groups'); return; }
      } catch (err) { msg(h`<span style="color:var(--red)">${t('Not taken: {0}', err.message)}</span>`); el.classList.add('st-changed'); }
    });
    /* sign-in to the cluster: show only the fields of the chosen method, and offer to clear the one no longer used */
    const AUTH_FIELDS = { 'vms.api_token': (a) => a === 'api_token', 'vms.username': (a) => a !== 'api_token', 'vms.password': (a) => a !== 'api_token', 'vms.token_endpoint': (a) => a === 'bearer' };
    const authVis = () => { const a = getAt(ST.data, 'vms.auth_type') || 'api_token';
      Object.entries(AUTH_FIELDS).forEach(([p, ok]) => { const el = V2.$('[data-p="' + p + '"]', main); const w = el && el.closest('.fld'); if (w) w.hidden = !ok(a); }); };
    authVis();
    main.addEventListener('change', async (e) => {
      if (!e.target.dataset || e.target.dataset.p !== 'vms.auth_type') return;
      authVis();
      const a = getAt(ST.data, 'vms.auth_type') || 'api_token';
      const unused = a === 'api_token' ? ['vms.password'] : ['vms.api_token'];
      const left = unused.filter((p) => getAt(ST.data, p));
      if (!left.length) return;
      const tok = left[0] === 'vms.api_token';
      if (await V2.ask({ title: tok ? t('Clear the saved API token?') : t('Clear the saved password?'), ok: t('Clear it'), cancel: t('Keep it'), body: tok ? t('You now sign in with a user name and password, so the API token is not used. Clearing it means it is no longer kept in this site\'s settings.') : t('You now sign in with an API token, so the password is not used. Clearing it means it is no longer kept in this site\'s settings.') })) {
        left.forEach((p) => { setValue(p, ''); const el = V2.$('[data-p="' + p + '"]', main); if (el) el.value = ''; after(el, p); });
        msg(t('Cleared. Click Save to keep the change.'));
      }
    });
    main.addEventListener('click', async (e) => {
      const b = e.target.closest('[data-rowact]');
      if (b) {
        const p = b.dataset.row, i = +b.dataset.i, list = clone(getAt(ST.data, p) || []);
        if (b.dataset.rowact === 'add') list.push(JSON.parse(b.dataset.blank));
        else if (b.dataset.rowact === 'up' && i > 0) [list[i - 1], list[i]] = [list[i], list[i - 1]];
        else if (b.dataset.rowact === 'del') { if (!(await V2.ask({ title: t('Remove this item?'), danger: true, ok: t('Remove'), body: t('Takes effect when you click Save.') }))) return; list.splice(i, 1); }
        setValue(p, list); rerender(); return;
      }
      const sd = e.target.closest('[data-sysdel]');
      if (sd) { const list = clone(getAt(ST.data, 'packages.system') || []); list.splice(+sd.dataset.sysdel, 1); setValue('packages.system', list); rerender(); }
    });

    function wireBar() {
      $('#stCheck').onclick = (e) => busy(e.currentTarget, t('Checking…'), async () => {
        const text = textMode ? (V2.$('#yamlText', main) || {}).value || ST.text : JSON.stringify(ST.data);
        const r = await V2.post('/api/config/validate', { text });
        msg(r.ok ? h`<span style="color:var(--green)">${t('Checked: no problems.')}</span>` : h`<span style="color:var(--red)">${r.errors.join(' · ')}</span>`);
      });
      $('#stUndo').onclick = async () => {
        if (textMode) { if (textDirty() && !(await V2.ask({ title: t('Undo your text changes?'), ok: t('Undo'), body: t('The text goes back to the file as saved.') }))) return; ST.text = ST.fileText; rerender(); return; }
        const n = dirtyPaths().length; if (!n) { msg(t('Nothing to undo.')); return; }
        if (!(await V2.ask({ title: t('Undo {0} unsaved changes?', n), ok: t('Undo'), body: t('Every field goes back to the saved value, on all tabs.') }))) return;
        ST.data = clone(ST.orig); rerender();
      };
      $('#stSave').onclick = (e) => busy(e.currentTarget, t('Saving…'), () => (textMode ? saveText() : saveForm()));
    }
    wireBar();

    async function saveForm() {
      const changed = dirtyPaths();
      if (!changed.length) { msg(t('Nothing to save.')); return; }
      const v = await V2.post('/api/config/validate', { text: JSON.stringify(ST.data) });
      if (!v.ok) { msg(h`<span style="color:var(--red)">${t('Not saved:')} ${v.errors.join(' · ')}</span>`); return; }
      const esCh = {}, other = [];
      for (const p of changed) { const tabk = ST.esMap[p]; if (tabk) { const val = getAt(ST.data, p); (esCh[tabk] = esCh[tabk] || {})[p] = val == null ? String(ST.esDef[p] == null ? '' : ST.esDef[p]) : String(val); } else other.push(p); }
      let backup = null, warnings = [];
      try {
        let first = true;
        for (const [tabk, values] of Object.entries(esCh)) { const r = await V2.put('/api/elbencho-settings', { tab: tabk, values, base_mtime: first ? ST.mtime : null }, { quiet: true }); first = false; backup = backup || r.backup; }
        if (other.length) {
          const fresh = await V2.get('/api/config/raw');
          if (!Object.keys(esCh).length && ST.mtime && Math.abs(fresh.mtime - ST.mtime) > 0.001) {
            const go = await V2.ask({ title: t('The settings file changed since you opened it'), ok: t('Save my changes on top'), body: V2.plural(other.length, 'Another screen or tab saved it. Your {0} change is written on top of the new file; everything else in it stays.', 'Another screen or tab saved it. Your {0} changes are written on top of the new file; everything else in it stays.') });
            if (!go) { msg(t('Not saved.')); return; }
          }
          for (const p of other) setAt(fresh.data, p, clone(getAt(ST.data, p)));
          const r = await V2.put('/api/config/data', { data: fresh.data, base_mtime: fresh.mtime }, { quiet: true });
          backup = r.backup || backup; warnings = r.warnings || [];
        }
      } catch (err) { msg(h`<span style="color:var(--red)">${t('Not saved:')} ${errText(err)}</span>`); await refreshFileOnly().catch(() => null); redrawBar(); return; }
      await load(true);
      ST.cc = null;
      V2.toast(V2.plural(changed.length, 'Saved {0} change.', 'Saved {0} changes.') + (backup ? ' ' + t('The earlier file was kept as a backup.') : ''), 'ok');
      warnings.forEach((w) => V2.toast(w));
      rerender();
    }
    async function saveText() {
      const text = V2.$('#yamlText', main).value; ST.text = text;
      if (!textDirty()) { msg(t('Nothing to save.')); return; }
      const v = await V2.post('/api/config/validate', { text });
      if (!v.ok) { msg(h`<span style="color:var(--red)">${t('Not saved:')} ${v.errors.join(' · ')}</span>`); return; }
      try { const r = await V2.put('/api/config/raw', { text, base_mtime: ST.mtime }, { quiet: true });
        await load(true); ST.cc = null; V2.toast(t('Saved.') + (r.backup ? ' ' + t('The earlier file was kept as a backup.') : ''), 'ok'); (r.warnings || []).forEach((w) => V2.toast(w)); rerender();
      } catch (err) { msg(h`<span style="color:var(--red)">${t('Not saved:')} ${errText(err)}</span>`); }
    }

    /* tab-specific wiring */
    if (tab === 'access') {
      $('#vmsTest').onclick = (e) => busy(e.currentTarget, t('Testing…'), async () => {
        const out = $('#vmsOut');
        try { const r = await V2.post('/api/vms/test', { vms: Object.fromEntries(['url', 'api_base', 'auth_type', 'api_token', 'username', 'password', 'token_endpoint', 'verify_ssl', 'timeout_seconds', 'health_endpoint'].map((k) => [k, getAt(ST.data, 'vms.' + k)]).filter(([, x]) => x !== undefined)) });
          const s = r.summary || {};
          V2.set(out, r.ok ? h`<span style="color:var(--green)">${t('Connected')}</span> · ${s.name || ''} ${s.sw_version ? '· ' + s.sw_version : ''}` : h`<span style="color:var(--red)">${t('Could not connect:')} ${V2.errorHtml(r.error || 'HTTP ' + r.status)}</span>`);
        } catch (err) { V2.set(out, h`<span style="color:var(--red)">${errText(err)}</span>`); }
      });
    }
    if (tab === 'run') {
      drawCustom($('#ccTile')); drawTemplate($('#rtTile'));
      $('#sysAddBtn').onclick = () => { const n = $('#sysAdd').value.trim(); if (!n) return; const list = clone(getAt(ST.data, 'packages.system') || []); if (!list.includes(n)) list.push(n); setValue('packages.system', list); rerender(); };
      $('#reqAdd').onclick = () => { const n = $('#reqName').value.trim(), c = $('#reqCheck').value.trim(); if (!n || !c) { V2.toast(t('Give the tool a name and a command that prints its version.'), 'bad'); return; }
        const list = clone(getAt(ST.data, 'packages.required') || []); list.push({ name: n, check: c }); setValue('packages.required', list); rerender(); };
      $('#expCfg').onclick = () => { location.href = '/api/sites/export-config?include_secrets=' + ($('#expPw').checked ? 'true' : 'false'); };
      $('#impBtn').onclick = () => { $('#impFile').value = ''; $('#impFile').click(); };
      $('#impFile').onchange = async (e) => {
        const f = e.target.files[0]; if (!f) return;
        V2.set($('#impOut'), t('Importing {0}…', f.name));
        try { const r = await fetch('/api/sites/import?filename=' + enc(f.name), { method: 'POST', body: f }); const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'HTTP ' + r.status);
          V2.set($('#impOut'), h`<p>${t('New site made: {0}. Open it from All sites.', d.name || (d.site && d.site.name) || f.name)} <a href="#/">${t('All sites')}</a></p>`);
        } catch (err) { V2.set($('#impOut'), h`<p style="color:var(--red)">${t('Not imported:')} ${err.message}</p>`); }
      };
    }
    if (textMode) {
      const ta = $('#yamlText');
      if (ta) {
        ta.addEventListener('input', () => { ST.text = ta.value; V2.set($('#stCount'), textDirty() ? h`<span class="pill warn">${t('Text changed, not saved')}</span>` : h`<span class="pill ok">${t('No unsaved changes')}</span>`); });
        ta.addEventListener('keydown', (e) => { if (e.key === 'Tab' && !e.shiftKey) { e.preventDefault(); const p = ta.selectionStart; ta.setRangeText('  ', p, ta.selectionEnd, 'end'); ST.text = ta.value; } });
        V2.$$('[data-jump]', main).forEach((b) => { b.onclick = () => { const i = ta.value.search(new RegExp('^' + b.dataset.jump + ':', 'm')); if (i < 0) return; ta.focus(); ta.setSelectionRange(i, i);
          const line = ta.value.slice(0, i).split('\n').length; ta.scrollTop = Math.max(0, (line - 2) * parseFloat(getComputedStyle(ta).lineHeight || '19')); }; });
      }
      const rr = $('#reread');
      if (rr) rr.onclick = (e) => busy(e.currentTarget, null, async () => {
        if (textDirty() && !(await V2.ask({ title: t('Read the file again?'), ok: t('Read again'), body: t('Your unsaved text changes are lost.') }))) return;
        await V2.post('/api/config/reload'); await load(true); ST.cc = null; V2.toast(t('Read the file from disk again.'), 'ok'); rerender();
      });
      const sf = $('#saveFormFirst'); if (sf) sf.onclick = () => V2.go('/site/settings/' + (ST.lastTab || 'access'));
      drawBackups();
    }

  async function drawBackups() {
    const box = $('#bkList'); if (!box) return;
    let list = [];
    try { list = (await V2.get('/api/config/backups', { quiet: true })).backups || []; } catch (_) { box.textContent = t('Could not read the backups folder.'); return; }
    if (!$('#bkList')) return;
    if (!list.length) { box.textContent = t('No backups yet. One is kept each time you save.'); return; }
    const shown = list.slice(0, 8);
    const when = (b) => new Date(b.mtime * 1000).toLocaleString(V2.lang);
    const tile = $('#bkTile'); if (!tile) return;
    V2.set(tile, h`<div class="h">${t('Backups')}</div>
      <p class="small muted">${t('Put an earlier copy back. The current file is kept as a backup first, so you can undo this.')}</p>
      <div style="display:flex;flex-direction:column;gap:6px;margin-top:8px">${shown.map((b) => h`<div style="display:flex;align-items:center;gap:8px;justify-content:space-between"><span class="small">${when(b)}</span><button class="btn sm" data-restore="${b.name}">${t('Restore')}</button></div>`)}</div>
      ${list.length > shown.length ? h`<p class="small muted">${t('{0} older backups are in the folder.', list.length - shown.length)}</p>` : ''}`);
    tile.querySelectorAll('[data-restore]').forEach((b) => { b.onclick = (e) => busy(e.currentTarget, null, async () => {
      const name = e.currentTarget.dataset.restore;
      const it = list.find((x) => x.name === name);
      if ((textDirty() || dirtyPaths().length) && !(await V2.ask({ title: t('Discard your unsaved changes?'), ok: t('Discard and restore'), body: t('Your unsaved changes are lost.') }))) return;
      if (!(await V2.ask({ title: t('Restore the settings from {0}?', it ? when(it) : name), ok: t('Restore'), body: t('The site settings go back to this copy. The current file is kept as a backup first.') }))) return;
      const r = await V2.post('/api/config/restore', { name });
      await load(true); ST.cc = null; V2.toast(t('Restored the settings from the backup.'), 'ok'); (r.warnings || []).forEach((w) => V2.toast(w)); rerender();
    }); });
  }
  } });
  function yamlTab(block) {
    const sections = (ST.fileText.match(/^[A-Za-z_][\w-]*(?=:)/gm) || []);
    return h`<div class="grid2" style="grid-template-columns:minmax(0,3fr) minmax(240px,1fr)">
      <section class="tile"><h2>${t('Site settings as text')}</h2><p class="lead">${t('For experts. The form and this text are the same settings. Changes are checked before they are saved.')}</p>
        ${block ? h`<div class="why" style="margin:10px 0">${t('The form has {0} unsaved changes. Save or undo them before you edit the text.', dirtyPaths().length)} <button class="btn sm" id="saveFormFirst">${t('Back to the form')}</button></div>` : ''}
        <label class="skip" for="yamlText">${t('Settings file as YAML')}</label>
        <textarea class="in st-yaml" id="yamlText" spellcheck="false"${block ? raw(' readonly') : ''}>${ST.text}</textarea>
        <p class="small muted">${t('Secrets can come from variables like ${env:VMS_API_TOKEN}; the variable\'s value is never shown here.')}</p></section>
      <aside style="display:flex;flex-direction:column;gap:14px">
        <section class="tile"><div class="h">${t('Jump to')}</div><div style="display:flex;flex-wrap:wrap;gap:6px">${sections.map((s) => h`<button class="btn sm mono" data-jump="${s}">${s}</button>`)}</div></section>
        <section class="tile"><div class="h">${t('The file')}</div><p class="small mono" style="word-break:break-all">${ST.path || ''}</p>
          <p class="small muted">${t('Every save keeps the one before in the config-backups folder next to it.')}</p>
          <button class="btn sm" id="reread">${t('Re-read the file from disk')}</button></section>
        <section class="tile" id="bkTile"><div class="h">${t('Backups')}</div><p class="small muted" id="bkList">${t('Loading…')}</p></section></aside></div>`;
  }

  /* ======================================================================
     App settings (/settings)
     ====================================================================== */
  V2.route('/settings', { nav: 'app-settings', site: false, title: 'App settings', render: async (main) => {
    const [ver, sites, rs] = await Promise.all([V2.get('/api/version', { quiet: true }).catch(() => ({})), V2.get('/api/sites', { quiet: true }).catch(() => ({})), V2.get('/api/restart', { quiet: true }).catch(() => ({}))]);
    V2.set(main, h`${V2.header({ crumb: t('App'), title: t('App settings'), lead: t('Settings for the whole app. Each site keeps its own connection, test area and machines.') })}
      <div class="grid2">
        <section class="tile"><h2>${t('General')}</h2><div class="form" style="margin-top:12px">
          <label class="fld">${t('Language')}<select class="in" id="aLang">${V2.LANGS.map(([c, n]) => h`<option value="${c}"${c === V2.lang ? raw(' selected') : ''}>${n}</option>`)}</select><span class="hint">${t('Also in the side menu')}</span></label>
          <label class="fld st-chk" style="padding-top:22px"><input type="checkbox" id="aAdv"${V2.adv ? raw(' checked') : ''}> ${t('Advanced mode')}</label>
          <div class="fld">${t('Look')}<span style="color:var(--text2);padding:9px 0">${t('Dark')}</span><span class="hint">${t('The new screens come in a dark look for now. The classic screens follow your computer.')}</span></div></div>
          <p class="small muted">${t('Advanced mode shows the consoles, the command menus and the raw settings (Text YAML, API calls).')}</p></section>
        <section class="tile"><h2>${t('Version')}</h2>
          <p class="big" style="margin:8px 0">VAST Test Bench ${ver.running || '–'}</p>
          ${ver.on_disk && ver.on_disk !== ver.running ? h`<p class="why">${t('Version {0} is installed on disk. Restart the app to use it.', ver.on_disk)}</p>` : h`<p class="small muted">${t('This is the version on disk too.')}</p>`}
          <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px"><button class="btn" id="restart">${t('Restart app')}</button></div>
          <p class="small muted">${t('A restart loads new code and opens the same site again. Open consoles reconnect.')}</p><div id="rsOut" aria-live="polite"></div></section>
        <section class="tile"><h2>${t('Where sites are kept')}</h2><p class="mono small" style="word-break:break-all">${sites.sites_dir || '–'}</p>
          <p class="small muted">${t('Each site is a folder here: its settings, test area records, logs and results. Back up this folder to keep everything.')}</p>
          <a class="btn sm" href="#/">${t('All sites')}</a></section>
        <section class="tile"><h2>${t('Per-site settings')}</h2>
          <p class="lead">${t('Standard test settings, your own commands and the Word report template belong to a site.')}</p>
          ${V2.site ? h`<div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px"><a class="btn" href="#/site/settings/tools">${t('Test tools of {0}', V2.site.name)}</a><a class="btn" href="#/site/settings/run">${t('My commands and report template')}</a><a class="btn" href="#/templates">${t('Plan templates')}</a></div>`
            : h`<p class="small muted">${t('Open a site to change them.')}</p>`}</section>
        <section class="tile"><h2>${t('Classic screens')}</h2><p class="lead">${t('The screens of version 1 are still there, with every feature, while the new screens settle in.')}</p>
          <a class="btn" href="/classic">${t('Open the classic screens')}</a></section>
      </div>`);
    V2.$('#aLang', main).onchange = (e) => { const s = V2.$('#langsel'); if (s) { s.value = e.target.value; s.dispatchEvent(new Event('change')); } };
    V2.$('#aAdv', main).onchange = (e) => { const sw = V2.$('#advsw'); if (sw && V2.adv !== e.target.checked) sw.click(); };
    V2.$('#restart', main).onclick = async (e) => {
      const info = await V2.get('/api/restart', { quiet: true }).catch(() => rs);
      if (info.blockers && info.blockers.length) { V2.toast(t('Not now: {0}. Wait for it to finish, then restart.', info.blockers[0]), 'bad'); return; }
      const cons = (info.consoles || []).length;
      if (!(await V2.ask({ title: t('Restart the app?'), ok: t('Restart'), body: t('The app stops for a few seconds and opens {0} again.', info.site || t('the same site')) + (cons ? ' ' + t('{0} open consoles lose their connection and reconnect.', cons) : '') }))) return;
      const btn = e.currentTarget, out = V2.$('#rsOut', main);
      await busy(btn, t('Restarting…'), async () => {
        try { await V2.post('/api/restart'); } catch (err) { return; }
        V2.set(out, h`<p class="lead">${t('Restarting… this page reloads when the app is back.')}</p>`);
        await new Promise((r) => setTimeout(r, 2500));
        for (let i = 0; i < 60; i++) {
          try { const r = await fetch('/api/version', { cache: 'no-store' }); if (r.ok) { location.reload(); return; } } catch (err) { /* not back yet */ }
          await new Promise((r) => setTimeout(r, 1000));
        }
        V2.set(out, h`<p class="lead" style="color:var(--red)">${t('The app did not come back within a minute. Look at the window where it runs.')}</p>`);
      });
    };
  } });
})();
