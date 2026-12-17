/* VAST Test Bench v2 · Get ready: Cluster connection, Test area, Machines, Network and mounts.
   Each screen is one guided step for a newcomer: what it is, whether it is done, and the next step. */
(function () {
  'use strict';
  const t = V2.t, h = V2.html, raw = V2.raw, enc = encodeURIComponent;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const GONE = (x) => x && (x.status === 'deleted' || x.status === 'vms record deleted');

  /* ---------- small helpers ---------- */
  const store = {
    key: (k) => 'vtb.ready.' + (V2.site ? V2.site.path : '') + '.' + k,
    get(k) { try { return JSON.parse(localStorage.getItem(store.key(k))); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(store.key(k), JSON.stringify(v)); } catch (e) { /* private mode */ } },
  };
  /* Disable a button and show progress while fn runs. */
  async function busy(btn, label, fn) {
    if (!btn) return fn();
    const old = btn.innerHTML; btn.disabled = true; btn.setAttribute('aria-busy', 'true');
    if (label) btn.textContent = label;
    try { return await fn(); } finally { btn.disabled = false; btn.removeAttribute('aria-busy'); btn.innerHTML = old; }
  }
  function errText(e) {
    const d = e && e.data && e.data.detail;
    if (d && Array.isArray(d.errors)) return d.errors.join(' · ');
    return (e && e.message) || String(e);
  }
  /* POST that answers with one JSON object per line (NDJSON). */
  async function ndjson(url, body, onEvent) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) { const d = (await r.json().catch(() => ({}))).detail; throw new Error(typeof d === 'string' ? d : 'HTTP ' + r.status); }
    const rd = r.body.getReader(), dec = new TextDecoder(); let buf = '';
    for (;;) {
      const { value, done } = await rd.read(); if (done) break;
      buf += dec.decode(value, { stream: true }); let i;
      while ((i = buf.indexOf('\n')) >= 0) { const ln = buf.slice(0, i).trim(); buf = buf.slice(i + 1); if (ln) await onEvent(JSON.parse(ln)); }
    }
    if (buf.trim()) await onEvent(JSON.parse(buf));
  }
  /* Start a command run on consoles and wait for it to finish. */
  async function runAndWait(url, body, onTick) {
    const { run_id: id } = await V2.post(url, body);
    let misses = 0;
    for (;;) {
      await sleep(1200);
      let run = null;
      try { run = await V2.get('/api/runs/' + enc(id), { quiet: true }); misses = 0; } catch (e) { if (++misses > 10) throw new Error(t('Lost track of the run. See Logs for its output.')); continue; }
      if (onTick) onTick(run);
      if (run.status !== 'running') return run;
    }
  }
  const pill = (cls, text) => h`<span class="pill ${cls}">${text}</span>`;
  const dot = (cls) => h`<span class="dot ${cls}" aria-hidden="true"></span>`;
  async function copy(text, btn) {
    try { await navigator.clipboard.writeText(text); if (btn) { const o = btn.textContent; btn.textContent = t('Copied'); setTimeout(() => { btn.textContent = o; }, 1200); } }
    catch (e) { V2.toast(t('Could not copy. Select the text and copy it by hand.'), 'bad'); }
  }
  function wireCopy(root) { V2.$$('[data-copy]', root).forEach((b) => { b.onclick = () => copy(b.dataset.copy, b); }); }
  const copyBtn = (v) => v ? h`<button class="btn sm" data-copy="${v}" aria-label="${t('Copy {0}', v)}">${t('Copy')}</button>` : '';
  const ip2n = (ip) => ip.split('.').reduce((a, o) => a * 256 + Number(o), 0);
  const n2ip = (n) => [n >>> 24, (n >>> 16) & 255, (n >>> 8) & 255, n & 255].join('.');
  const nconnectOf = (o) => { const m = /(?:^|,)nconnect=(\d+)/.exec(o || ''); return m ? +m[1] : null; };

  /* ---------- what is done: shared by the four screens ---------- */
  async function loadState() {
    const q = { quiet: true };
    const [cfg, prov, ten, sessions] = await Promise.all([
      V2.get('/api/config', q).catch(() => null), V2.get('/api/provision/state', q).catch(() => null),
      V2.get('/api/tenants', q).catch(() => ({ tenants: [] })), V2.get('/api/sessions', q).catch(() => [])]);
    const tenants = (ten && ten.tenants) || [];
    const active = [...tenants].reverse().find((x) => !GONE(x)) || null;
    const steps = (cfg && cfg.steps) || [];
    const res = (prov && prov.results) || {};
    const doneSteps = steps.filter((s) => res[s.id] && ['passed', 'reused'].includes(res[s.id].status)).length;
    const vms = store.get('vms');
    const clients = (cfg && cfg.clients) || [];
    const sess = (n) => sessions.find((s) => s.origin === n || s.name === n);
    const live = clients.filter((c) => { const s = sess(c.name); return s && s.status === 'connected'; }).length;
    const mounts = store.get('mounts') || {};
    const mountedOk = ['nfs3', 'nfs4'].some((p) => mounts[p] && mounts[p].ok && mounts[p].mounted);
    const st = {
      cluster: vms && cfg && vms.url === cfg.vms.url ? (vms.ok ? 'ok' : 'bad') : (active && active.verify_ok ? 'ok' : 'todo'),
      area: steps.length && doneSteps === steps.length ? 'ok' : active && active.status === 'active' ? 'ok'
        : Object.values(res).some((r) => r.status === 'failed') ? 'bad' : active || doneSteps ? 'warn' : 'todo',
      machines: !clients.length ? 'todo' : live === clients.length ? 'ok' : live ? 'warn' : 'todo',
      network: mountedOk ? 'ok' : Object.keys(mounts).length ? 'warn' : 'todo',
    };
    return { cfg, prov, tenants, active, sessions, steps, res, doneSteps, clients, sess, live, st, vms };
  }
  const STEP_TEXT = { ok: 'done', warn: 'partly done', bad: 'needs attention', todo: 'not done yet' };
  function stepper(cur, st) {
    const items = [['cluster', 'Cluster', '/site/cluster'], ['area', 'Test area', '/site/test-area'], ['machines', 'Machines', '/site/machines'], ['network', 'Network', '/site/network']];
    return h`<nav class="rd-steps" aria-label="${t('Get ready, 4 steps')}">${items.map(([k, label, href], i) => h`<a class="rd-step ${st[k]}" href="#${href}"${k === cur ? raw(' aria-current="step"') : ''}>
      <span class="rd-n" aria-hidden="true">${st[k] === 'ok' ? '✓' : i + 1}</span><span><b>${t(label)}</b><small>${t(STEP_TEXT[st[k]])}</small></span></a>`)}</nav>`;
  }
  const crumb = (n) => V2.crumb(t('Get ready · step {0} of 4', n));

  /* ======================================================================
     1. Cluster connection
     ====================================================================== */
  const AUTH = [['api_token', 'API token'], ['bearer', 'User name and password'], ['basic', 'User name and password (basic sign-in)']];
  V2.route('/site/cluster', { nav: 'cluster', site: true, title: 'Cluster connection', render: async (main) => {
    const [S, v] = await Promise.all([loadState(), V2.get('/api/vms/settings')]);
    const val = (k) => v[k] == null ? '' : v[k];
    V2.set(main, h`${V2.header({ crumb: crumb(1), title: t('Cluster connection'),
      lead: t("The app talks to the cluster's management service (VMS) to set up the test area and to read live speeds during a run."),
      actions: h`<a class="btn" href="#/site/test-area">${t('Next: test area')}</a>` })}
      ${stepper('cluster', S.st)}
      <div class="grid2">
        <form class="tile" id="vmsForm" autocomplete="off" novalidate>
          <h2>${t('How the app signs in')}</h2>
          <div class="form" style="margin-top:14px">
            <label class="fld" style="grid-column:1/-1">${t('Management address')}<input class="in" name="url" value="${val('url')}" placeholder="https://10.20.0.2" required><span class="hint">${t('The VMS address, starting with https://')}</span></label>
            <label class="fld">${t('Sign in with')}<select class="in" name="auth_type">${AUTH.map(([k, l]) => h`<option value="${k}"${(v.auth_type || 'api_token') === k ? raw(' selected') : ''}>${t(l)}</option>`)}</select></label>
            <label class="fld rd-auth-token">${t('API token')}<input class="in" type="password" name="api_token" value="${val('api_token')}" autocomplete="new-password" spellcheck="false"><span class="hint">${t('Or ${env:VMS_API_TOKEN} to read it from a variable')}</span></label>
            <label class="fld rd-auth-user">${t('User name')}<input class="in" name="username" value="${val('username')}" autocomplete="off" spellcheck="false"></label>
            <label class="fld rd-auth-user">${t('Password')}<input class="in" type="password" name="password" value="${val('password')}" autocomplete="new-password"></label>
          </div>
          <details style="margin-top:14px"><summary>${t('Advanced: API path, timeout, certificate')}</summary>
            <div class="form" style="margin-top:12px">
              <label class="fld">${t('API path')}<input class="in" name="api_base" value="${val('api_base')}" placeholder="/api/latest"><span class="hint">${t('VMS 5.5 uses /api/v8')}</span></label>
              <label class="fld">${t('Timeout (seconds)')}<input class="in" name="timeout_seconds" inputmode="numeric" value="${val('timeout_seconds')}"></label>
              <label class="fld rd-auth-user">${t('Token address')}<input class="in" name="token_endpoint" value="${val('token_endpoint')}"><span class="hint">${t('Only for user name and password')}</span></label>
              <label class="fld">${t('Address used by the test')}<input class="in" name="health_endpoint" value="${val('health_endpoint')}"></label>
              <label class="fld" style="flex-direction:row;align-items:center;gap:8px"><input type="checkbox" name="verify_ssl"${v.verify_ssl ? raw(' checked') : ''}> ${t('Check the certificate')}</label>
            </div></details>
          <div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:16px;align-items:center">
            <button type="button" class="btn" id="vmsTest">${t('Test connection')}</button>
            <button type="button" class="btn" id="vmsSave">${t('Save')}</button>
            <button type="button" class="pri" id="vmsSaveGo">${t('Save and go to test area')}</button>
            <span class="pill warn" id="vmsDirty" hidden>${t('Not saved yet')}</span>
          </div>
          <p class="small muted" style="margin-bottom:0">${t('The password stays in this site\'s folder on your laptop and is left out when you export the site.')}</p>
        </form>
        <div class="tile" id="vmsResult" aria-live="polite"></div>
      </div>
      <div class="tile" id="areaSummary"></div>`);

    const form = V2.$('#vmsForm', main);
    const values = () => {
      const o = {};
      for (const el of form.elements) if (el.name) o[el.name] = el.type === 'checkbox' ? el.checked : el.value.trim();
      return o;
    };
    const authVis = () => {
      const a = V2.$('[name=auth_type]', form).value;
      V2.$$('.rd-auth-token', form).forEach((x) => { x.hidden = a !== 'api_token'; });
      V2.$$('.rd-auth-user', form).forEach((x) => { x.hidden = a === 'api_token'; });
    };
    authVis();
    form.addEventListener('input', () => { V2.$('#vmsDirty', main).hidden = false; authVis(); });
    form.addEventListener('change', authVis);

    const box = V2.$('#vmsResult', main);
    function showResult(r) {
      if (!r) {
        V2.set(box, h`<h2>${t('Not tested yet')}</h2><p class="lead">${t('Fill in the address and how to sign in, then click Test connection. Nothing on the cluster changes.')}</p>`);
        return;
      }
      if (r.ok) {
        V2.set(box, h`<div style="display:flex;align-items:center;gap:10px">${dot('ok')}<h2>${t('Connected')}</h2>
            <span class="small muted" style="margin-left:auto">${t('checked {0}', V2.fmt.when(r.at))}</span></div>
          <table style="margin-top:10px"><tbody>
            <tr><th scope="row">${t('Cluster')}</th><td>${r.name || '–'}</td></tr>
            <tr><th scope="row">${t('Software')}</th><td>${r.ver || '–'}</td></tr>
            ${r.state ? h`<tr><th scope="row">${t('State')}</th><td>${r.state}</td></tr>` : ''}
            <tr><th scope="row">${t('Address')}</th><td class="mono">${r.url}</td></tr></tbody></table>
          <p class="why" style="margin-top:12px">${t('Other traffic on the cluster lowers your results. The live run shows it next to your own speeds.')}</p>`);
      } else {
        const expired = /expired|invalid.*token/i.test(r.error || '');
        V2.set(box, h`<div style="display:flex;align-items:center;gap:10px">${dot('bad')}<h2>${t('Could not connect')}</h2></div>
          <p class="lead">${V2.errorHtml(r.error)}</p>${r.full ? h`<p class="small muted mono adv-only">${r.full}</p>` : ''}
          <ul class="small" style="color:var(--text2)">${expired ? h`<li>${t('The token has expired or is wrong. Ask a cluster admin for a new API token and paste it above.')}</li>` : ''}
            <li>${t('Check the address: it must start with https:// and be reachable from this laptop (VPN on?).')}</li>
            <li>${t('Check the user name and password, or the token.')}</li>
            <li>${t('A self-signed certificate needs "Check the certificate" switched off.')}</li></ul>`);
      }
    }
    const last = store.get('vms');
    showResult(last && last.url === v.url ? last : null);

    V2.$('#vmsTest', main).onclick = (e) => busy(e.currentTarget, t('Testing…'), async () => {
      const vals = values();
      if (!/^https?:\/\//.test(vals.url)) { V2.toast(t('The address must start with https:// (or http://).'), 'bad'); return; }
      V2.set(box, h`<p class="lead">${pill('run', t('testing'))} ${t('Asking the cluster…')}</p>`);
      try {
        const r = await V2.post('/api/vms/test', { vms: vals });
        const s = r.summary || {};
        const rec = r.ok ? { ok: true, url: vals.url, at: Date.now(), name: s.name, ver: s.sw_version, state: s.state }
          : { ok: false, url: vals.url, at: Date.now(), error: r.error || ('HTTP ' + r.status + (s && s.detail ? ': ' + s.detail : '')), full: r.url };
        store.set('vms', rec); showResult(rec);
      } catch (err) { showResult({ ok: false, error: errText(err) }); }
    });
    async function save() {
      const r = await V2.put('/api/vms/settings', { vms: values() });
      V2.$('#vmsDirty', main).hidden = true;
      V2.toast(t('Saved.') + (r.backup ? ' ' + t('The earlier settings were kept as a backup.') : ''), 'ok');
      (r.warnings || []).forEach((w) => V2.toast(w));
    }
    V2.$('#vmsSave', main).onclick = (e) => busy(e.currentTarget, t('Saving…'), save);
    V2.$('#vmsSaveGo', main).onclick = (e) => busy(e.currentTarget, t('Saving…'), async () => { await save(); V2.go('/site/test-area'); });

    /* test area summary: setup steps from here, the details on the next screen */
    const sum = V2.$('#areaSummary', main);
    function drawSummary(state) {
      const total = state.steps.length, done = state.doneSteps;
      const failed = state.steps.find((s) => state.res[s.id] && state.res[s.id].status === 'failed');
      V2.set(sum, h`<div style="display:flex;flex-wrap:wrap;gap:12px;align-items:center">
          <div style="flex:1;min-width:260px"><div class="h">${t('Next: the test area')}</div>
            <h2>${state.active ? t('Test area {0}', state.active.name) : t('No test area on this cluster yet')}</h2>
            <p class="lead">${state.running_all ? t('Setting up now…') : done === total && total ? V2.plural(total, 'The {0} setup step is done.', 'All {0} setup steps are done.')
              : V2.plural(total, '{1} of {0} setup step done. Setting up creates a separate tenant, addresses, a folder and a bucket just for testing.', '{1} of {0} setup steps done. Setting up creates a separate tenant, addresses, a folder and a bucket just for testing.', done)}</p>
            ${failed ? h`<p class="small" style="color:var(--red)">${t('Step "{0}" failed:', t(failed.name))} ${V2.errorHtml(state.res[failed.id].error || '')}</p>` : ''}
            <div class="steps" aria-hidden="true">${state.steps.map((s) => { const r = state.res[s.id]; const c = !r ? '' : ['passed', 'reused'].includes(r.status) ? 'ok' : r.status === 'failed' ? 'bad' : ['running', 'queued'].includes(r.status) ? 'run' : ''; return h`<span class="seg ${c}"></span>`; })}</div>
          </div>
          <div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn" id="runAllHere"${state.running_all ? raw(' disabled') : ''}>${done ? t('Run setup again') : t('Set up test area')}</button>
            <a class="btn" href="#/site/test-area">${t('See every step')}</a></div></div>`);
      V2.$('#runAllHere', sum).onclick = (e) => runAll(e.currentTarget, async () => drawSummary(await refreshProv(state)));
    }
    S.running_all = S.prov && S.prov.running_all;
    drawSummary(S);
    async function refreshProv(state) {
      const p = await V2.get('/api/provision/state', { quiet: true });
      state.res = p.results || {}; state.running_all = p.running_all;
      state.doneSteps = state.steps.filter((s) => state.res[s.id] && ['passed', 'reused'].includes(state.res[s.id].status)).length;
      return state;
    }
    async function runAll(btn, redraw) {
      const ok = await V2.ask({ title: t('Set up the test area on the cluster?'), ok: t('Set up'),
        body: t('The app creates a tenant, logins, an address pool (VIP pool), a space limit, a speed limit, access rules, a folder and a bucket, one after another. Nothing else on the cluster is touched. If a name is already taken, the step stops and tells you.') });
      if (!ok) return;
      await busy(btn, t('Setting up…'), async () => {
        let stop = false;
        (async () => { while (!stop) { await sleep(800); if (!stop) { try { await redraw(); } catch (e) { /* keep going */ } } } })();
        try { const r = await V2.post('/api/provision/run-all'); const bad = (r.results || []).filter((x) => x.status === 'failed');
          V2.toast(bad.length ? t('Setup stopped: {0}', bad[0].name) : t('The test area is ready.'), bad.length ? 'bad' : 'ok'); }
        catch (e) { /* toast shown */ } finally { stop = true; }
        await redraw();
      });
    }
  } });

  /* ======================================================================
     2. Test area
     ====================================================================== */
  const NAME_FIELDS = [
    ['tenant_name', 'Test area (tenant) name', 'Every other name below follows it.'],
    ['tenant_admin_username', 'Admin login', ''], ['tenant_admin_password', 'Admin password', 'Empty = a random one is made'],
    ['tenant_admin_role', 'Admin role', ''], ['s3_user_name', 'S3 user', ''], ['vip_pool_name', 'Address pool name', ''],
    ['quota_name', 'Space limit name', ''], ['quota_hard_limit', 'Space limit', 'For example 20 TB. Room for every plan\'s data.'],
    ['quota_soft_limit', 'Soft space limit', '0 = none'], ['qos_name', 'Speed limit name', ''],
    ['qos_read_limit', 'Read speed limit', '0 = no limit (best for testing); at least 100 MB/s when set'],
    ['qos_write_limit', 'Write speed limit', '0 = no limit (best for testing); at least 100 MB/s when set'],
    ['view_policy_name', 'Access rules name', ''], ['view_policy_flavor', 'Access rules type', ''],
    ['view_name', 'Folder (view) name', ''], ['view_path', 'Folder path', ''], ['view_protocols', 'Protocols on the folder', 'NFSv4 tests need NFS4 here.'],
    ['bucket_name', 'Bucket name', '']];
  const FLAVORS = [['MIXED_LAST_WINS', 'Mixed, last write wins'], ['NFS', 'NFS only'], ['SMB', 'SMB only'], ['S3_NATIVE', 'S3 native'], ['BLOCK', 'Block']];
  const OBJECTS = [
    { key: 'tenant', label: 'Tenant', steps: ['tenant'], val: (r) => r.tenant_name, note: 'holds everything below' },
    { key: 'logins', label: 'Logins', steps: ['admin_role', 'tenant_admin', 's3_user', 's3_keys'], val: (r) => r.tenant_admin_username + ', ' + t('S3 user {0}', r.s3_user_name), note: 'admin login, its role, S3 user and keys' },
    { key: 'vip', label: 'Address pool', steps: ['vip', 'vippool'], val: (r, x) => x.vipText || r.vip_pool_name, note: 'the address pool (VIP pool) the machines connect through' },
    { key: 'quota', label: 'Space limit', steps: ['quota'], val: (r) => V2.t('{0} (hard)', raw0(r.quota_hard_limit)), note: 'room for every plan' },
    { key: 'qos', label: 'Speed limits', steps: ['qos'], val: (r) => t('read {0}, write {1}', raw0(r.qos_read_limit), raw0(r.qos_write_limit)), note: 'lift them while testing' },
    { key: 'vp', label: 'Access rules', steps: ['view_policy'], val: (r) => r.view_policy_name, note: 'who may use the folder' },
    { key: 'view', label: 'Folder and bucket', steps: ['view'], val: (r) => r.view_path + ' · ' + r.bucket_name, note: '' }];
  function raw0(v) { return v == null || v === '' ? '–' : String(v); }
  const STEP_STATE = { passed: ['ok', 'done'], reused: ['ok', 're-used'], failed: ['bad', 'failed'], running: ['run', 'running'], queued: ['run', 'waiting'], skipped: ['', 'skipped'], pending: ['', 'not run'] };

  V2.route('/site/test-area', { nav: 'test-area', site: true, title: 'Test area', render: async (main) => {
    let S = await loadState();
    let vipCur = await V2.get('/api/vip/current', { quiet: true }).catch(() => null);
    let vipSet = await V2.get('/api/vip/settings', { quiet: true }).catch(() => ({ ip_count: 5, subnet_cidr: 16, vlan: 0, auto_select: true }));
    let vipData = null; let openStep = new Set(); let editNames = false;

    V2.set(main, h`${V2.header({ crumb: crumb(2), title: t('Test area'),
      lead: t('A walled-off space on the cluster just for testing: its own tenant, addresses, folder and bucket. Nothing else on the cluster is touched.'),
      actions: h`<button class="btn" id="showLogins" aria-expanded="false">${t('Show logins')}</button><button class="btn" id="exportRec">${t('Export setup record')}</button><a class="btn" id="nextMachines" href="#/site/machines">${t('Next: machines')}</a>` })}
      <div id="stepper"></div>
      <div class="tile" id="logins" hidden aria-live="polite"></div>
      <div class="tile" id="objects"></div>
      <div class="tile" id="vipTile"></div>
      <div class="tile" id="stepsTile"></div>
      <div class="grid2"><div class="tile" id="limitsTile"></div><div class="tile" id="detailTile"></div></div>
      <div class="tile" id="historyTile"></div>
      <div class="tile"><div class="h">${t('Done testing?')}</div><p class="lead">${t('Clean up removes only what the app made here, after a preview of each item.')}</p>
        <a class="btn" href="#/site/cleanup">${t('Clean up test area')}</a></div>`);
    const $ = (s) => V2.$(s, main);
    /* one primary action: "Set up" until the test area is ready, then "Next: machines" */
    const drawStepper = () => { V2.set($('#stepper'), stepper('area', S.st)); const nx = $('#nextMachines'); if (nx) nx.className = S.st.area === 'ok' ? 'pri' : 'btn'; };
    drawStepper();

    /* --- logins (secrets on demand) --- */
    $('#showLogins').onclick = (e) => busy(e.currentTarget, null, async () => {
      const box = $('#logins');
      if (!box.hidden) { box.hidden = true; e.currentTarget.setAttribute('aria-expanded', 'false'); V2.set(box, ''); return; }
      const sec = await V2.get('/api/provision/secrets').catch(() => ({}));
      let ts = {};
      if (S.active) ts = await V2.get('/api/tenants/secrets?key=' + enc(S.active.key), { quiet: true }).catch(() => ({}));
      const r = S.cfg.resolved_vars || {};
      const row = (k, v) => h`<tr><th scope="row">${k}</th><td class="mono">${v || '–'}</td><td>${copyBtn(v)}</td></tr>`;
      V2.set(box, h`<div class="h">${t('Logins for this test area')}</div>
        <table><tbody>${row(t('Admin login'), (S.active && S.active.admin && S.active.admin.username) || r.tenant_admin_username)}
          ${row(t('Admin password'), ts.admin_password || sec.tenant_admin_password)}
          ${row(t('S3 access key'), ts.s3_access_key || sec.s3_access_key)}${row(t('S3 secret key'), ts.s3_secret_key || sec.s3_secret_key)}
          ${S.active && S.active.admin && S.active.admin.login_url ? h`<tr><th scope="row">${t('Sign-in page')}</th><td><a href="${S.active.admin.login_url}" target="_blank" rel="noopener">${S.active.admin.login_url}</a></td><td></td></tr>` : ''}
        </tbody></table><p class="small muted">${t('Shown only on this screen. Keep them private.')}</p>`);
      wireCopy(box); box.hidden = false; e.currentTarget.setAttribute('aria-expanded', 'true');
    });
    $('#exportRec').onclick = (e) => busy(e.currentTarget, t('Exporting…'), async () => {
      const r = await V2.post('/api/provision/export');
      V2.toast(t('Setup record saved: {0}', r.files.join(', ')), 'ok');
      r.files.forEach((f) => { const a = document.createElement('a'); a.href = '/api/results/' + enc(f); a.download = f; document.body.appendChild(a); a.click(); a.remove(); });
    });

    /* --- what the app creates --- */
    function drawObjects() {
      const r = S.cfg.resolved_vars || {}, vars = S.cfg.vars || {};
      const p = vipCur && vipCur.pool, c = vipCur && (vipCur.choice || (vipData && vipData.proposal));
      const vipText = p && p.ips && p.ips.length ? V2.plural(p.ips.length, '{1} – {2} ({0} address)', '{1} – {2} ({0} addresses)', p.ips[0], p.ips[p.ips.length - 1])
        : c ? V2.plural(c.count, '{1} – {2} ({0} address, not created yet)', '{1} – {2} ({0} addresses, not created yet)', c.start, c.end) : '';
      const all = S.steps.length, done = S.doneSteps;
      const state = (steps) => {
        const st = steps.map((id) => (S.res[id] || {}).status || 'pending');
        if (st.includes('failed')) return ['bad', t('failed')];
        if (st.some((x) => x === 'running' || x === 'queued')) return ['run', t('working…')];
        const ok = st.filter((x) => x === 'passed' || x === 'reused').length;
        if (ok === st.length) return ['ok', t('created')];
        return ok ? ['warn', t('{0} of {1} created', ok, st.length)] : ['', t('not created yet')];
      };
      V2.set($('#objects'), h`<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center">
          <h2 style="flex:1">${t('What the app creates')}</h2>
          <span class="pill ${done === all && all ? 'ok' : done ? 'warn' : ''}">${done === all && all ? V2.plural(all, 'The {0} step is done', 'All {0} steps done') : V2.plural(all, '{1} of {0} step done', '{1} of {0} steps done', done)}</span>
          <button class="btn sm" id="avail">${t('Check names are free')}</button>
          <button class="btn sm" id="editNames" aria-expanded="${editNames}">${editNames ? t('Close names') : t('Edit names')}</button></div>
        <div id="availOut" aria-live="polite"></div>
        <div style="margin-top:8px">${OBJECTS.map((o) => { const [cls, txt] = state(o.steps); return h`<div class="row">${dot(cls)}
          <b style="min-width:150px">${t(o.label)}</b><span class="mono" style="flex:1;min-width:200px">${o.val(r, { vipText })}</span>
          <span class="small muted">${o.note ? t(o.note) : ''}</span>${pill(cls, txt)}</div>`; })}</div>
        <div id="namesForm"></div>`);
      $('#editNames').onclick = () => { editNames = !editNames; drawObjects(); };
      $('#avail').onclick = (e) => busy(e.currentTarget, t('Checking…'), async () => {
        const out = $('#availOut');
        try {
          const a = await V2.post('/api/vars/availability', { tenant_name: vars.tenant_name || r.tenant_name }, { quiet: true });
          const bad = (a.items || []).filter((i) => ['in_use', 'leftover', 'error'].includes(i.state));
          const head = a.status === 'available' ? [dot('ok'), t('Every name is free on the cluster.')] : a.status === 'mine' ? [dot('ok'), t('These names were made by this site already.')]
            : a.status === 'in_use' ? [dot('bad'), t('Some names are already taken on the cluster. Change the test area name, or re-use them (Site settings › Test area › If an item already exists).')] : [dot('warn'), t('The names could not all be checked.')];
          V2.set(out, h`<div class="why" style="margin-top:10px">${head[0]} ${head[1]}
            ${bad.length ? h`<ul class="small">${bad.map((i) => h`<li>${i.what}: <span class="mono">${i.name}</span> · ${i.state === 'leftover' ? t('left over from an earlier delete') : i.state === 'in_use' ? t('in use') : t('could not be checked')}${i.msg ? h` · ${V2.errorHtml(i.msg)}` : ''}</li>`)}</ul>` : ''}</div>`);
        } catch (err) { V2.set(out, h`<div class="why" style="margin-top:10px">${dot('bad')} ${V2.errorHtml(err.raw || errText(err))}</div>`); }
      });
      if (editNames) drawNames();
    }
    function drawNames() {
      const vars = S.cfg.vars || {}, r = S.cfg.resolved_vars || {};
      const field = ([k, label, hint]) => {
        if (!(k in vars)) return '';
        const v = vars[k];
        let ctl;
        if (k === 'view_policy_flavor') ctl = h`<select class="in" data-var="${k}">${FLAVORS.map(([x, l]) => h`<option value="${x}"${x === v ? raw(' selected') : ''}>${t(l)}</option>`)}</select>`;
        else if (k === 'view_protocols') ctl = h`<span style="display:flex;gap:14px;padding:8px 0" role="group" aria-label="${t(label)}">${[['NFS', 'NFSv3'], ['NFS4', 'NFSv4'], ['S3', 'S3']].map(([x, l]) => h`<label><input type="checkbox" data-proto="${x}"${(Array.isArray(v) ? v : []).includes(x) ? raw(' checked') : ''}> ${l}</label>`)}</span>`;
        else ctl = h`<input class="in" data-var="${k}" value="${typeof v === 'object' ? JSON.stringify(v) : v}"${/password/.test(k) ? raw(' type="password" autocomplete="new-password"') : ''} spellcheck="false">`;
        const shown = typeof v === 'string' && v.includes('${') ? h`<span class="hint adv-only">${t('Becomes {0}', String(r[k] == null ? '' : r[k]))}</span>` : '';
        return h`<label class="fld">${t(label)}${ctl}${hint ? h`<span class="hint">${t(hint)}</span>` : ''}${shown}</label>`;
      };
      V2.set($('#namesForm'), h`<div style="margin-top:14px;border-top:1px solid var(--line2);padding-top:14px">
        <p class="small muted">${t('Changes apply to the next setup run at once. Names that contain the test area name follow it when it changes. Save as site default to keep them after a restart.')}</p>
        <p class="small muted adv-only">${t('${vars.tenant_name} in a name is replaced by the test area name.')}</p>
        <div class="form">${NAME_FIELDS.map(field)}</div>
        <div style="margin-top:12px;display:flex;gap:10px;align-items:center"><button class="btn" id="saveNames">${t('Save as site default')}</button><span class="small muted" id="namesMsg" aria-live="polite"></span></div></div>`);
      const setVar = async (k, val) => {
        try { const res = await V2.put('/api/vars', { vars: { [k]: val } }); S.cfg.vars = res.vars; S.cfg.resolved_vars = res.resolved_vars;
          V2.set($('#namesMsg'), t('Updated for this session. Not saved as default yet.')); drawObjects(); }
        catch (e) { /* toast shown */ }
      };
      V2.$$('[data-var]', main).forEach((el) => { el.onchange = () => setVar(el.dataset.var, el.value); });
      V2.$$('[data-proto]', main).forEach((cb) => { cb.onchange = () => {
        const sel = V2.$$('[data-proto]', main).filter((x) => x.checked).map((x) => x.dataset.proto);
        if (!sel.length) { cb.checked = true; V2.toast(t('Pick at least one protocol.'), 'bad'); return; }
        setVar('view_protocols', JSON.stringify(sel)); }; });
      $('#saveNames').onclick = (e) => busy(e.currentTarget, t('Saving…'), async () => {
        const res = await V2.post('/api/vars/save');
        V2.set($('#namesMsg'), res.changed.length ? V2.plural(res.changed.length, 'Saved {0} value as this site\'s default.', 'Saved {0} values as this site\'s defaults.') : t('Nothing changed.'));
      });
    }
    drawObjects();

    /* --- VIP range --- */
    function drawVip() {
      const pool = vipCur && vipCur.pool, d = vipData;
      const cur = pool && pool.ips && pool.ips.length ? { start: pool.ips[0], end: pool.ips[pool.ips.length - 1], count: pool.ips.length }
        : vipCur && !vipCur.auto && vipCur.choice ? vipCur.choice : d && d.proposal;
      const own = new Set((pool && pool.ips) || []);
      let map = '';
      if (d && d.cells) {
        const nets = []; d.cells.forEach((c, i) => { if (i % 256 === 0) nets.push([]); nets[nets.length - 1].push(c); });
        const cell = (c0) => {
          const c = !own.size ? c0 : own.has(c0.ip) ? Object.assign({}, c0, { state: 'proposed', holder: t("this test area's address pool") }) : c0.state === 'proposed' ? Object.assign({}, c0, { state: 'free' }) : c0;
          const last = c.ip.split('.').pop();
          const what = c.holder || (c.state === 'proposed' ? t('your test address') : c.state === 'outside' ? t('outside the allowed ranges') : t('free: click to start the block here'));
          return h`<button type="button" class="rd-ip ${c.state}" data-ip="${c.ip}" title="${c.ip}: ${what}" aria-label="${c.ip}: ${what}"${c.state === 'used' || c.state === 'outside' ? raw(' disabled') : ''}>${last}</button>`;
        };
        map = h`<div class="rd-legend small"><span><i class="rd-ip used"></i>${t('Used by the cluster')}</span><span><i class="rd-ip proposed"></i>${V2.plural(d.ip_count, 'Your {0} test address', 'Your {0} test addresses')}</span><span><i class="rd-ip free"></i>${t('Free')}</span><span><i class="rd-ip outside"></i>${t('Not allowed')}</span></div>
          ${nets.map((net) => h`<div class="small muted mono" style="margin-top:8px">${net[0].ip.split('.').slice(0, 3).join('.')}.0/24</div><div class="rd-ipgrid">${net.map(cell)}</div>`)}
          ${d.warnings && d.warnings.length ? h`<p class="small" style="color:var(--amber)">${d.warnings.join(' · ')}</p>` : ''}`;
      }
      V2.set($('#vipTile'), h`<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center"><h2 style="flex:1">${t('Choose the address pool (VIP pool)')}</h2>
          <button class="btn sm" id="vipCheck">${d ? t('Check again') : t('Show the address map')}</button></div>
        <p class="lead">${pool ? t('The address pool exists on the cluster. You can move it to another free range below; machines must mount again afterwards.')
          : t('The app reads every address the cluster already uses and picks a free block. Click a free address to start the block there instead.')}</p>
        <div class="row" style="border:0">${cur ? h`${dot('ok')}<b>${pool ? t('On the cluster') : vipCur && vipCur.auto ? t('Picked for you') : t('Chosen by you')}</b><span class="mono">${cur.start} – ${cur.end}</span><span class="muted">${V2.plural(cur.count, '{0} address', '{0} addresses')}</span>`
          : h`${dot('warn')}<span>${vipSet.auto_select ? t('The first free block is picked when setup runs.') : t('No range chosen yet. Open the map and click a free address.')}</span>`}</div>
        <div class="form" style="margin-top:8px">
          <label class="fld">${t('How many')}<input class="in" id="vipCount" inputmode="numeric" value="${vipSet.ip_count}"><span class="hint">${t('At least 5')}</span></label>
          <label class="fld">${t('Subnet size (CIDR)')}<input class="in" id="vipCidr" inputmode="numeric" value="${vipSet.subnet_cidr}"></label>
          <label class="fld">${t('VLAN')}<input class="in" id="vipVlan" inputmode="numeric" value="${vipSet.vlan}"><span class="hint">${t('0 = none')}</span></label>
          <label class="fld" style="flex-direction:row;align-items:center;gap:8px;padding-top:22px"><input type="checkbox" id="vipAuto"${vipSet.auto_select ? raw(' checked') : ''}> ${t('Pick a free block for me')}</label>
        </div>
        <div style="display:flex;gap:10px;margin-top:10px;flex-wrap:wrap;align-items:center"><button class="btn sm" id="vipApply">${t('Use these settings')}</button><button class="btn sm" id="vipSaveDef">${t('Save as site default')}</button><span class="small muted" id="vipMsg" aria-live="polite"></span></div>
        <p class="why" style="margin-top:12px">${t('Rule of thumb: at least one address per machine, plus one. More addresses spread the load over more compute nodes (CNodes).')}</p>
        <form id="vipRange" class="form" style="margin-top:12px" autocomplete="off">
          <label class="fld">${t('Start address')}<input class="in mono" name="start" value="${cur ? cur.start : ''}" placeholder="10.20.0.10"></label>
          <label class="fld">${t('End address')}<input class="in mono" name="end" value="${cur ? cur.end : ''}" placeholder="10.20.0.14"></label>
          <div style="display:flex;align-items:flex-end"><button class="${pool ? 'danger' : 'btn'}" type="submit">${pool ? t('Change range on the cluster') : t('Use this range')}</button></div>
        </form>
        <div id="vipMap">${map}</div>`);
      const vs = () => ({ ip_count: $('#vipCount').value, subnet_cidr: $('#vipCidr').value, vlan: $('#vipVlan').value, auto_select: $('#vipAuto').checked });
      const apply = async (save) => {
        try { vipSet = await V2.put('/api/vip/settings', Object.assign(vs(), { save }));
          if ($('#vipAuto').checked) await V2.post('/api/vip/select', { start: null }, { quiet: true }).catch(() => null);
          vipCur = await V2.get('/api/vip/current', { quiet: true }).catch(() => vipCur);
          if (vipData) vipData = await V2.post('/api/vip/check', {}, { quiet: true }).catch(() => vipData);
          drawVip(); drawObjects(); V2.set($('#vipMsg'), save ? t('Saved as this site\'s default.') : t('Used for this session.'));
        } catch (e) { /* toast shown */ }
      };
      $('#vipApply').onclick = (e) => busy(e.currentTarget, null, () => apply(false));
      $('#vipSaveDef').onclick = (e) => busy(e.currentTarget, null, () => apply(true));
      $('#vipCheck').onclick = (e) => busy(e.currentTarget, t('Reading the cluster…'), async () => { vipData = await V2.post('/api/vip/check'); drawVip(); });
      $('#vipRange').onsubmit = async (e) => {
        e.preventDefault();
        const f = e.currentTarget, start = f.start.value.trim(), end = f.end.value.trim();
        if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(start) || !/^\d{1,3}(\.\d{1,3}){3}$/.test(end)) { V2.toast(t('Type two IPv4 addresses, for example 10.20.0.10 and 10.20.0.14.'), 'bad'); return; }
        const n = ip2n(end) - ip2n(start) + 1;
        if (n < 5) { V2.toast(t('A range needs at least 5 addresses; this one has {0}.', n), 'bad'); return; }
        if (pool && !(await V2.ask({ title: t('Change the address pool on the cluster?'), danger: true, ok: t('Change range'),
          body: t('From {0} – {1} to {2} – {3}. Machines mounted through the old addresses lose their connection: unmount first, then mount again.', cur.start, cur.end, start, end) }))) return;
        await busy(V2.$('button[type=submit]', f), t('Working…'), async () => {
          try { const r = await V2.post('/api/vip/range', { start, end });
            vipCur = { auto: r.auto, count: r.count, pool: r.pool, choice: r.choice };
            vipData = r.check || await V2.post('/api/vip/check', {}, { quiet: true }).catch(() => vipData);
            vipSet = await V2.get('/api/vip/settings', { quiet: true }).catch(() => vipSet);
            V2.toast(r.changed_on_vms ? t('Address pool changed on the cluster: {0} – {1}.', start, end) : V2.plural(r.count, 'Setup will use {1} – {2} ({0} address).', 'Setup will use {1} – {2} ({0} addresses).', start, end), 'ok');
            drawVip(); drawObjects();
          } catch (err) { /* toast shown */ }
        });
      };
      V2.$$('.rd-ip.free, .rd-ip.proposed', $('#vipMap')).forEach((b) => { b.onclick = async () => {
        const ip = b.dataset.ip;
        if (pool) { const f = $('#vipRange'); f.start.value = ip; f.end.value = n2ip(ip2n(ip) + pool.ips.length - 1); f.start.focus(); V2.toast(t('Check the range, then click Change range on the cluster.')); return; }
        try { vipData = await V2.post('/api/vip/select', { start: ip }); vipSet.auto_select = false;
          vipCur = await V2.get('/api/vip/current', { quiet: true }).catch(() => vipCur); drawVip(); drawObjects(); } catch (e) { /* toast shown */ }
      }; });
    }
    drawVip();

    /* --- setup steps --- */
    function drawSteps() {
      const res = S.res, running = S.prov && S.prov.running_all;
      const done = S.doneSteps, all = S.steps.length;
      const secs = (r) => { if (!r) return ''; if (r.response && r.response.duration_s != null) return r.response.duration_s + ' s';
        const a = Date.parse(r.started_at || ''), b = Date.parse(r.finished_at || ''); return a && b ? ((b - a) / 1000).toFixed(1) + ' s' : ''; };
      V2.set($('#stepsTile'), h`<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center"><h2 style="flex:1">${t('Setup steps')}</h2>
          <span class="small muted">${V2.plural(all, '{1} of {0} done', '{1} of {0} done', done)}</span></div>
        ${running ? h`<div class="bar" style="margin:10px 0" role="progressbar" aria-valuemin="0" aria-valuemax="${all}" aria-valuenow="${done}"><i style="width:${Math.round(done / Math.max(1, all) * 100)}%"></i></div>` : ''}
        <ol style="list-style:none;padding:0;margin:8px 0 0">${S.steps.map((s, i) => { const r = res[s.id] || { status: 'pending' }; const [cls, txt] = STEP_STATE[r.status] || ['', r.status];
          return h`<li class="row" style="align-items:flex-start">${dot(cls)}<span class="muted" style="width:22px">${i + 1}</span>
            <div style="flex:1;min-width:240px"><b>${t(s.name)}</b>${r.detail ? h`<div class="small muted">${V2.errorHtml(r.detail)}</div>` : ''}${r.error ? h`<div class="small" style="color:var(--red)">${V2.errorHtml(r.error)}</div>` : ''}
              ${openStep.has(s.id) ? h`<div class="small muted" style="margin-top:6px">${s.type === 'vip_check' ? t('Reads the address pools and compute clusters (GET only).') : (s.method + ' ' + ((r.request && r.request.url) || s.endpoint))}</div>
                ${r.request ? h`<pre style="margin-top:6px">${JSON.stringify(r.request.body == null ? t('(no body)') : r.request.body, null, 2)}</pre>` : ''}
                ${r.response ? h`<div class="small muted" style="margin-top:6px">${t('Answer · HTTP {0}', r.response.status)}</div><pre>${JSON.stringify(r.response.body, null, 2)}</pre>` : ''}
                ${r.vip_check ? h`<pre style="margin-top:6px">${JSON.stringify(r.vip_check, null, 2)}</pre>` : ''}
                ${r.verify ? h`<div class="small" style="margin-top:6px">${(r.verify.checks || []).map((c) => h`<div>${c.passed ? t('Check passed: {0}', c.field) : t('Check failed: {0}', c.field)}</div>`)}</div>` : ''}
                ${!r.request && !r.response && !r.vip_check ? h`<div class="small muted">${t('Not run yet.')}</div>` : ''}` : ''}</div>
            <span class="small muted" style="width:60px">${secs(r)}</span>${pill(cls, t(txt))}
            <button class="btn sm" data-run="${s.id}"${running ? raw(' disabled') : ''}>${t('Run this step')}</button>
            <button class="btn sm adv-only" data-det="${s.id}" aria-expanded="${openStep.has(s.id)}">${openStep.has(s.id) ? t('Hide request') : t('Show request')}</button></li>`; })}</ol>
        <div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:14px">
          <button class="${done === all && all ? 'btn' : 'pri'}" id="runAll"${running ? raw(' disabled') : ''}>${running ? t('Setting up…') : done ? t('Run all again') : t('Set up test area')}</button>
          <button class="btn" id="verify"${S.active ? '' : raw(' disabled')}>${t('Check on cluster')}</button>
          <button class="btn" id="resetState">${t('Reset state')}</button></div>
        <p class="small muted">${t('Check on cluster only reads: it confirms every item still exists. Reset state makes the app forget what it created; nothing is deleted on the cluster.')}</p>
        <div id="verifyOut" aria-live="polite"></div>`);
      V2.$$('[data-det]', main).forEach((b) => { b.onclick = () => { const id = b.dataset.det; openStep.has(id) ? openStep.delete(id) : openStep.add(id); drawSteps(); }; });
      V2.$$('[data-run]', main).forEach((b) => { b.onclick = () => busy(b, t('Running…'), async () => {
        const id = b.dataset.run; S.res[id] = Object.assign({}, S.res[id], { status: 'running', started_at: new Date().toISOString() });
        try { S.res[id] = await V2.post('/api/provision/step/' + enc(id)); if (S.res[id].status === 'failed') openStep.add(id); } catch (e) { /* toast shown */ }
        await refreshAll();
      }); });
      $('#runAll').onclick = (e) => runAllSteps(e.currentTarget);
      $('#resetState').onclick = async (e) => {
        if (!(await V2.ask({ title: t('Reset the setup state?'), ok: t('Reset'), body: t('The app forgets what it created. Nothing is deleted on the cluster, and the test area stays in the list below.') }))) return;
        busy(e.currentTarget, null, async () => { await V2.post('/api/provision/reset'); await refreshAll(); });
      };
      $('#verify').onclick = (e) => busy(e.currentTarget, t('Checking…'), () => verify());
    }
    async function verify() {
      const out = $('#verifyOut'); const rows = {};
      const draw = (final) => V2.set(out, h`<div class="why" style="margin-top:10px"><b>${final || t('Checking each item on the cluster…')}</b>
        <ul class="small" style="margin:6px 0 0;padding-left:18px">${Object.values(rows).map((r) => h`<li>${r.name}: ${r.s === 'checking' ? t('checking…') : r.s === 'present' ? t('still there') : r.s === 'missing' ? t('missing') : r.s}${r.ms != null ? ' · ' + r.ms + ' ms' : ''}</li>`)}</ul></div>`);
      try {
        await ndjson('/api/tenants/verify/stream', { key: S.active.key }, (ev) => {
          if (ev.t === 'start') ev.objects.forEach((o) => { rows[o.step] = { name: o.name, s: t('waiting') }; });
          else if (ev.t === 'connect' && ev.s === 'failed') rows._c = { name: t('Connection'), s: ev.detail };
          else if (ev.t === 'check') Object.assign(rows[ev.step] || (rows[ev.step] = { name: ev.step }), { s: ev.s, ms: ev.ms });
          else if (ev.t === 'done') { draw(ev.connect_failed ? t('Could not reach the cluster.') : ev.ok ? V2.plural(ev.total, 'The {0} item is still on the cluster.', 'All {0} items are still on the cluster.') : V2.plural(ev.total, '{1} of {0} item found. The missing ones need setup again.', '{1} of {0} items found. The missing ones need setup again.', ev.present)); return; }
          draw();
        });
      } catch (err) { V2.set(out, h`<div class="why">${dot('bad')} ${V2.errorHtml(err.message)}</div>`); }
    }
    async function runAllSteps(btn) {
      const ok = await V2.ask({ title: t('Set up the test area on the cluster?'), ok: t('Set up'),
        body: t('The app runs every step in order. Nothing else on the cluster is touched. If a name is already taken, the step stops and tells you.') });
      if (!ok) return;
      await busy(btn, t('Setting up…'), async () => {
        let stop = false;
        (async () => { while (!stop) { await sleep(700); if (stop) break; try { const p = await V2.get('/api/provision/state', { quiet: true }); S.prov = p; S.res = p.results || {};
          S.doneSteps = S.steps.filter((s) => S.res[s.id] && ['passed', 'reused'].includes(S.res[s.id].status)).length; drawSteps(); drawObjects(); } catch (e) { /* keep going */ } } })();
        try { const r = await V2.post('/api/provision/run-all'); const bad = (r.results || []).filter((x) => x.status === 'failed');
          bad.forEach((x) => openStep.add(x.id));
          V2.toast(bad.length ? t('Setup stopped at "{0}". Open the step to see why.', bad[0].name) : t('The test area is ready.'), bad.length ? 'bad' : 'ok');
        } catch (e) { /* toast shown */ } finally { stop = true; }
        await refreshAll();
      });
    }

    /* --- limits and the tenant card --- */
    async function drawLimits() {
      const box = $('#limitsTile');
      if (!S.active) { V2.set(box, h`<div class="h">${t('Space and speed limits')}</div><p class="lead">${t('Shown once the test area exists.')}</p>`); return; }
      V2.set(box, h`<div class="h">${t('Space and speed limits')}</div><p class="muted">${t('Reading the cluster…')}</p>`);
      let L;
      try { L = await V2.get('/api/tenants/limits?key=' + enc(S.active.key), { quiet: true }); }
      catch (e) { V2.set(box, h`<div class="h">${t('Space and speed limits')}</div><p class="lead">${dot('bad')} ${V2.errorHtml(e.raw || errText(e))}</p>`); return; }
      S.view = L.view;
      const dec = (b) => { if (b == null) return '–'; const u = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']; let i = 0; while (b >= 1000 && i < u.length - 1) { b /= 1000; i++; } return +b.toFixed(2) + ' ' + u[i]; };
      const q = L.qos || {}, s = L.quota || {};
      const qText = q.error ? V2.errorHtml(q.error) : q.enabled ? t('On: read {0} MB/s, write {1} MB/s', q.read_mbps || t('no limit'), q.write_mbps || t('no limit')) : t('Off: no speed limit on the folder');
      const sText = s.error ? V2.errorHtml(s.error) : s.enabled ? t('On: {0}', dec(s.hard_limit)) : t('Off: no space limit');
      V2.set(box, h`<div class="h">${t('Space and speed limits')}</div>
        <div class="row">${dot(q.error ? 'bad' : q.enabled ? 'warn' : 'ok')}<b style="min-width:110px">${t('Speed limits')}</b><span style="flex:1">${qText}</span>
          ${q.error ? '' : h`<button class="btn sm" data-lim="qos" data-on="${q.enabled ? '0' : '1'}">${q.enabled ? t('Lift for testing') : t('Put limits back')}</button>`}</div>
        <div class="row">${dot(s.error ? 'bad' : 'ok')}<b style="min-width:110px">${t('Space limit')}</b><span style="flex:1">${sText}</span>
          ${s.error ? '' : h`<button class="btn sm" data-lim="quota" data-on="${s.enabled ? '0' : '1'}">${s.enabled ? t('Lift') : t('Put back')}</button>`}</div>
        <p class="why" style="margin-top:10px">${t('A speed limit caps every result, so lift it while testing. The app keeps the values and can put them back when you are done.')}</p>`);
      V2.$$('[data-lim]', box).forEach((b) => { b.onclick = () => busy(b, t('Working…'), async () => {
        try { await V2.post('/api/tenants/limits', { key: S.active.key, kind: b.dataset.lim, enabled: b.dataset.on === '1' });
          V2.toast(b.dataset.on === '1' ? t('Limits are back on.') : t('Limits lifted. The values are saved.'), 'ok'); } catch (e) { /* toast */ }
        await drawLimits(); drawDetail();
      }); });
      drawDetail();
    }
    function drawDetail() {
      const box = $('#detailTile'), x = S.active;
      if (!x) { V2.set(box, h`<div class="h">${t('Test area details')}</div><p class="lead">${t('Run the setup steps to create the test area.')}</p>`); return; }
      const protos = (S.view && S.view.protocols) || (x.view && x.view.protocols) || [];
      const row = (k, v, cp) => v == null || v === '' ? '' : h`<tr><th scope="row">${k}</th><td class="mono" style="word-break:break-all">${v}</td><td>${cp ? copyBtn(v) : ''}</td></tr>`;
      V2.set(box, h`<div class="h">${t('Test area details')}</div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><h2>${x.name}</h2>${pill(x.status === 'active' ? 'ok' : 'warn', t(x.status))}
          ${x.verified_at ? pill(x.verify_ok ? 'ok' : 'bad', x.verify_ok ? t('checked on cluster') : t('check found problems')) : ''}</div>
        <table style="margin-top:8px"><tbody>${row(t('Tenant ID'), x.tenant_id)}${row(t('Admin login'), x.admin && x.admin.username, true)}
          ${x.admin && x.admin.login_url ? h`<tr><th scope="row">${t('Sign-in page')}</th><td><a href="${x.admin.login_url}" target="_blank" rel="noopener">${x.admin.login_url}</a></td><td></td></tr>` : ''}
          ${row(t('Addresses'), x.vip_pool && x.vip_pool.range, true)}${row(t('Folder'), x.view && x.view.path, true)}
          <tr><th scope="row">${t('Protocols')}</th><td>${['NFS', 'NFS4', 'S3'].map((p) => h`<span class="pill ${protos.includes(p) ? 'ok' : ''}" style="margin-right:4px">${V2.protoLabel({ NFS: 'nfs3', NFS4: 'nfs4', S3: 's3' }[p])}${protos.includes(p) ? '' : ' ' + t('off')}</span>`)}</td><td></td></tr>
          ${row(t('NFS export'), x.nfs && x.nfs.export, true)}${row(t('Mount example'), x.nfs && x.nfs.mount_example, true)}
          ${row(t('S3 address'), x.s3 && x.s3.endpoint, true)}${row(t('Bucket'), x.s3 && x.s3.bucket, true)}${row(t('S3 access key'), x.s3 && x.s3.access_key, true)}</tbody></table>
        ${!protos.includes('NFS4') ? h`<p class="small muted">${t('NFSv4 is off on this folder. Turn on NFS4 in Edit names › Protocols before setup, or on the cluster, to run NFSv4 goals.')}</p>` : ''}`);
      wireCopy(box);
    }
    function drawHistory() {
      const others = S.tenants.filter((x) => !S.active || x.key !== S.active.key);
      V2.set($('#historyTile'), h`<div class="h">${t('Earlier test areas on this site')}</div>
        ${!others.length ? h`<p class="muted" style="margin:0">${t('None. One test area per site; earlier ones are listed here with their results kept.')}</p>`
          : others.map((x) => h`<div class="row">${dot(GONE(x) ? '' : 'warn')}<b>${x.name}</b><span class="muted small">${x.vms}</span>
            <span class="muted small">${GONE(x) ? t('removed {0}', V2.fmt.when(x.deleted_at)) : t('still on the cluster')} · ${t('results kept')}</span>
            <button class="btn sm" data-forget="${x.key}" style="margin-left:auto">${t('Remove from list')}</button></div>`)}`);
      V2.$$('[data-forget]', main).forEach((b) => { b.onclick = async () => {
        if (!(await V2.ask({ title: t('Remove this test area from the list?'), danger: true, ok: t('Remove from list'), body: t('Only the record in this app is removed. Nothing is deleted on the cluster.') }))) return;
        busy(b, null, async () => { await V2.del('/api/tenants?key=' + enc(b.dataset.forget)); await refreshAll(); });
      }; });
    }
    async function refreshAll() {
      S = await loadState();
      vipCur = await V2.get('/api/vip/current', { quiet: true }).catch(() => vipCur);
      drawStepper(); drawObjects(); drawSteps(); drawVip(); drawHistory(); drawLimits();
    }
    drawSteps(); drawHistory(); drawLimits();
  } });

  /* ======================================================================
     3. Machines
     ====================================================================== */
  const CT_STEPS = [['dns', 'Find the machine by name'], ['tcp', 'Reach the SSH port'], ['auth', 'Sign in'], ['cmd', 'Run a command'], ['sudo', 'Check sudo']];
  V2.route('/site/machines', { nav: 'machines', site: true, title: 'Machines', render: async (main) => {
    let S = await loadState();
    let pkg = await V2.get('/api/packages/status', { quiet: true }).catch(() => ({}));
    const wb = await V2.get('/api/workbench', { quiet: true }).catch(() => null);
    const facts = (wb && wb.facts) || {};
    const plans = await V2.get('/api/v2/plans', { quiet: true }).catch(() => null);
    let picked = null, ticked = new Set(), editing = null;

    V2.set(main, h`${V2.header({ crumb: crumb(3), title: t('Machines'),
      lead: t("The Linux machines that make the load. The app signs in to each one, checks its software and installs what's missing."),
      actions: h`<button class="btn" id="checkAll">${t('Check all again')}</button><button class="btn" id="updAll">${t('Update software')}</button><a class="${S.st.machines === 'ok' ? 'pri' : 'btn'}" id="nextNet" href="#/site/network">${t('Next: network')}</a>` })}
      <div id="stepper"></div>
      <div class="tile" id="list"></div>
      <div class="tile" id="detail" hidden></div>
      <div class="grid2"><div class="tile" id="addTile"></div><div class="tile" id="howMany"></div></div>`);
    const $ = (s) => V2.$(s, main);
    const name2sid = (n) => { const s = S.sess(n); return s ? s.id : null; };
    const pkgOf = (n) => { const sid = name2sid(n); return sid && pkg[sid] ? pkg[sid] : null; };
    const factOf = (n) => { const c = S.clients.find((x) => x.name === n); return facts[n] || (c && facts[c.host]) || null; };
    const pkgNames = () => (S.cfg && S.cfg.packages) || [];

    function softwareSummary(n) {
      const p = pkgOf(n);
      if (!p) return [S.sess(n) && S.sess(n).status === 'connected' ? 'warn' : '', t('not checked')];
      const all = Object.values(p.packages), miss = all.filter((x) => !x.installed).length;
      return miss ? ['bad', t('{0} missing', miss)] : ['ok', t('ready')];
    }
    const verOf = (n, name) => { const p = pkgOf(n); const x = p && p.packages[name]; return !x ? '–' : x.installed ? (x.version || t('installed')).split(' ').slice(-1)[0] : t('missing'); };
    function drawList() {
      const cl = S.clients;
      const ready = cl.filter((c) => softwareSummary(c.name)[0] === 'ok' && S.sess(c.name) && S.sess(c.name).status === 'connected').length;
      V2.set($('#stepper'), stepper('machines', S.st));
      const nx = $('#nextNet'); if (nx) nx.className = S.st.machines === 'ok' ? 'pri' : 'btn';
      if (!cl.length) {
        V2.set($('#list'), h`<div class="empty">${t('No machines yet. Add the first one below: its name, address and how to sign in.')}<div style="margin-top:12px"><a class="btn" href="#add" data-focus-add>${t('Add a machine')}</a></div></div>`);
        return;
      }
      const hasDrv = pkgNames().includes('vastnfs');
      V2.set($('#list'), h`<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center">
          <h2 style="flex:1">${ready === cl.length ? V2.plural(cl.length, '{0} machine · ready', '{0} machines · all ready') : V2.plural(cl.length, '{0} machine · {1} ready', '{0} machines · {1} ready', ready)}</h2>
          <span class="small muted">${t('Coordinator = the machine that drives the others during a run (the first in the list)')}</span></div>
        <div style="overflow-x:auto"><table style="margin-top:10px"><thead><tr><th scope="col"><span class="skip">${t('Tick')}</span></th><th scope="col">${t('Machine')}</th><th scope="col">${t('Address')}</th>
          <th scope="col">${t('Size')}</th><th scope="col">${t('Network card')}</th><th scope="col">elbencho</th><th scope="col">fio</th><th scope="col">${t('VAST NFS driver')}</th><th scope="col">${t('Console')}</th><th scope="col">${t('Software')}</th><th scope="col"><span class="skip">${t('Actions')}</span></th></tr></thead>
        <tbody>${cl.map((c, i) => { const s = S.sess(c.name), f = factOf(c.name), [sc, st] = softwareSummary(c.name);
          const nic = f && f.route && f.route.speed ? Math.round(f.route.speed / 1000) + ' Gb/s' : '–';
          const drv = hasDrv ? verOf(c.name, 'vastnfs') : f && f.vastnfs ? f.vastnfs : '–';
          return h`<tr${picked === c.name ? raw(' style="background:var(--cur)"') : ''}><td><input type="checkbox" data-tick="${c.name}" aria-label="${t('Tick {0}', c.name)}"${ticked.has(c.name) ? raw(' checked') : ''}></td>
            <td><b>${c.name}</b>${i === 0 ? h` <span class="pill pri">${t('Coordinator')}</span>` : ''}</td>
            <td class="mono small">${c.username}@${c.host}${c.port && c.port !== 22 ? ':' + c.port : ''}</td>
            <td class="small">${f ? V2.plural(f.nproc || '?', '{0} core · {1} GB', '{0} cores · {1} GB', f.mem ? Math.round(f.mem / 1e9) : '?') : '–'}</td><td class="small">${nic}</td>
            <td class="small">${verOf(c.name, 'elbencho')}</td><td class="small">${verOf(c.name, 'fio')}</td><td class="small">${drv}</td>
            <td>${s ? pill(s.status === 'connected' ? 'ok' : s.status === 'connecting' ? 'run' : 'warn', t(s.status)) : pill('', t('not open'))}
              ${s && s.status === 'connected' ? '' : h` <button class="btn sm" data-connect="${c.name}">${s ? t('Reconnect') : t('Connect')}</button>`}</td>
            <td>${pill(sc, st)}</td>
            <td><button class="btn sm" data-pick="${c.name}" aria-expanded="${picked === c.name}">${t('Details')}</button></td></tr>`; })}</tbody></table></div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:12px;align-items:center">
          <button class="btn sm" id="connectAll">${t('Connect all')}</button><button class="btn sm" id="installMissing">${t('Install missing software')}</button>
          <a class="btn sm adv-only" href="#/site/consoles">${t('Open consoles')}</a>
          <span class="small muted">${ticked.size ? V2.plural(ticked.size, 'Acts on the {0} ticked machine.', 'Acts on the {0} ticked machines.') : t('Acts on every machine. Tick machines to act on some only.')}</span></div>
        <p class="why" style="margin-top:12px">${t("Installing the VAST NFS driver builds it for the machine's kernel. It takes a few minutes. Restart the machine afterwards to load it; the app never restarts a machine for you.")}</p>
        <div id="runMsg" aria-live="polite"></div>`);
      V2.$$('[data-tick]', main).forEach((cb) => { cb.onchange = () => { cb.checked ? ticked.add(cb.dataset.tick) : ticked.delete(cb.dataset.tick); drawList(); }; });
      V2.$$('[data-pick]', main).forEach((b) => { b.onclick = () => { picked = picked === b.dataset.pick ? null : b.dataset.pick; editing = null; drawList(); drawDetail(); }; });
      V2.$$('[data-connect]', main).forEach((b) => { b.onclick = () => busy(b, t('Connecting…'), async () => { await connect([b.dataset.connect]); await refresh(); }); });
      $('#connectAll').onclick = (e) => busy(e.currentTarget, t('Connecting…'), async () => { await connect(targets()); await refresh(); });
      $('#installMissing').onclick = (e) => busy(e.currentTarget, t('Installing…'), async () => {
        const ids = await connect(targets());
        if (!Object.keys(pkg).some((sid) => ids.includes(sid))) await check(ids);
        await runMsg(t('Installing missing software'), '/api/packages/install', { session_ids: ids.filter((id) => pkg[id]), mode: 'missing' });
        await check(ids);
      });
    }
    const targets = () => (ticked.size ? S.clients.filter((c) => ticked.has(c.name)) : S.clients).map((c) => c.name);
    /* Open (or reconnect) a console for each named machine; returns the session ids that are connected. */
    async function connect(names) {
      const ids = [];
      for (const n of names) {
        let s = S.sess(n);
        try {
          if (!s) s = await V2.post('/api/sessions', { client: n });
          else if (s.status !== 'connected') s = await V2.post('/api/sessions/' + s.id + '/reconnect');
        } catch (e) { continue; }
        for (let i = 0; i < 20 && s && s.status === 'connecting'; i++) {
          await sleep(500); const all = await V2.get('/api/sessions', { quiet: true }).catch(() => []); s = all.find((x) => x.id === s.id) || s;
        }
        if (s && s.status === 'connected') ids.push(s.id); else V2.toast(t('{0}: could not connect. Use Details › Test sign-in step by step to see why.', n), 'bad');
      }
      S.sessions = await V2.get('/api/sessions', { quiet: true }).catch(() => S.sessions);
      return ids;
    }
    async function runMsg(label, url, body) {
      const box = $('#runMsg');
      if (!body.session_ids || !body.session_ids.length) { V2.toast(t('No connected machine to run this on.'), 'bad'); return null; }
      V2.set(box, h`<p class="lead">${pill('run', t('running'))} ${label}…</p>`);
      try {
        const run = await runAndWait(url, body, (r) => { const w = Object.entries(r.waiting || {});
          V2.set(box, h`<p class="lead">${pill('run', t('running'))} ${label}…${w.length ? h` <span style="color:var(--amber)">${t('Waiting for an answer on {0}: open its console.', w.map((x) => x[0]).join(', '))}</span>` : ''}</p>`); });
        const bad = run.clients.filter((c) => c.status !== 'ok');
        V2.set(box, h`<p class="lead">${pill(bad.length ? 'bad' : 'ok', bad.length ? t('problems') : t('done'))} ${bad.length ? t('{0}: {1} failed. See Logs for the output.', label, bad.map((c) => c.client).join(', ')) : label}</p>`);
        return run;
      } catch (e) { V2.set(box, h`<p class="lead">${pill('bad', t('failed'))} ${V2.errorHtml(e.raw || errText(e))}</p>`); return null; }
    }
    async function check(ids) {
      if (!ids.length) return;
      await runMsg(t('Checking software'), '/api/packages/check', { session_ids: ids });
      pkg = await V2.get('/api/packages/status', { quiet: true }).catch(() => pkg);
    }
    $('#checkAll').onclick = (e) => busy(e.currentTarget, t('Checking…'), async () => { const ids = await connect(targets()); await check(ids); await refresh(); });
    $('#updAll').onclick = async (e) => {
      if (!(await V2.ask({ title: t('Update the software on the machines?'), ok: t('Update'), body: t('Updates the required packages with each machine\'s own package manager. It can take several minutes.') }))) return;
      busy(e.currentTarget, t('Updating…'), async () => { const ids = await connect(targets()); await runMsg(t('Updating software'), '/api/packages/install', { session_ids: ids, mode: 'update' }); await check(ids); await refresh(); });
    };

    /* --- one machine: software, edit, step-by-step sign-in test --- */
    function drawDetail() {
      const box = $('#detail');
      const c = S.clients.find((x) => x.name === picked);
      if (!c) { box.hidden = true; return; }
      box.hidden = false;
      const p = pkgOf(c.name), info = (S.cfg && S.cfg.package_info) || {};
      V2.set(box, h`<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center"><h2 style="flex:1">${t('Software on {0}', c.name)}</h2>
          <button class="btn sm" id="dEdit" aria-expanded="${editing === c.name}">${t('Edit machine')}</button><button class="btn sm" id="dTest">${t('Test sign-in step by step')}</button>
          <button class="btn sm" id="dCheck">${t('Check software')}</button><button class="danger sm" id="dRemove">${t('Remove')}</button></div>
        <div id="dEditBox"></div><div id="dTestBox" aria-live="polite"></div>
        ${!p ? h`<p class="lead">${t('Not checked yet. Click Check software: the app connects and looks for each package. Nothing is installed without you asking.')}</p>`
          : h`<p class="small muted">${t('Package manager: {0} · checked {1}', p.pm || '?', V2.fmt.when(p.checked_at))}</p><table><thead><tr><th scope="col">${t('Package')}</th><th scope="col">${t('Version')}</th><th scope="col"><span class="skip">${t('Actions')}</span></th></tr></thead><tbody>
          ${pkgNames().map((n) => { const x = p.packages[n] || {}; const i = info[n] || {};
            return h`<tr><td><b>${n === 'vastnfs' ? t('VAST NFS driver') : n}</b>${i.system ? h` <span class="small muted">${t('system')}</span>` : ''}</td>
              <td>${x.installed ? h`${dot('ok')} <span class="small">${x.version || t('installed')}</span>${x.update_available ? h` ${pill('warn', t('update available'))}` : ''}` : h`${dot('bad')} <span class="small">${t('missing')}</span>`}</td>
              <td style="white-space:nowrap">${x.installed ? h`<button class="btn sm" data-pa="reinstall" data-pk="${n}">${t('Reinstall')}</button>${i.uninstall ? h` <button class="danger sm" data-pa="uninstall" data-pk="${n}">${t('Remove')}</button>` : ''}`
                : h`<button class="btn sm" data-pa="install" data-pk="${n}">${t('Install')}</button>`}</td></tr>`; })}</tbody></table>
          ${pkgNames().includes('vastnfs') ? h`<p class="small muted">${t('A new VAST NFS driver is loaded only after the machine restarts. Unmount VAST before you remove or reinstall it.')}</p>` : ''}`}
        <div id="dMsg" aria-live="polite"></div>`);
      const sid = name2sid(c.name);
      V2.$$('[data-pa]', box).forEach((b) => { b.onclick = async () => {
        const a = b.dataset.pa, n = b.dataset.pk;
        if (a !== 'install' && !(await V2.ask({ title: a === 'uninstall' ? t('Remove {0} from {1}?', n, c.name) : t('Reinstall {0} on {1}?', n, c.name), danger: a === 'uninstall', ok: a === 'uninstall' ? t('Remove') : t('Reinstall'),
          body: /nfs/.test(n) ? t('Unmount the VAST folder first. A driver change needs a restart of the machine.') : t('Runs the package manager on the machine.') }))) return;
        busy(b, t('Working…'), async () => {
          const ids = await connect([c.name]);
          const what = { install: 'Install {0} on {1}', reinstall: 'Reinstall {0} on {1}', uninstall: 'Remove {0} from {1}' }[a] || 'Change {0} on {1}';
          await runMsg(t(what, n, c.name), '/api/packages/action', { session_ids: ids, package: n, action: a });
          await check(ids); drawList(); drawDetail();
        });
      }; });
      $('#dCheck').onclick = (e) => busy(e.currentTarget, t('Checking…'), async () => { const ids = await connect([c.name]); await check(ids); await refresh(); });
      $('#dRemove').onclick = async (e) => {
        if (!(await V2.ask({ title: t('Remove {0} from this site?', c.name), danger: true, ok: t('Remove'), body: t('Removes it from the machine list and forgets its saved password. Nothing changes on the machine. Its console stays open until you close it.') }))) return;
        busy(e.currentTarget, null, async () => { await V2.del('/api/clients/' + enc(c.name)); picked = null; await refresh(); });
      };
      $('#dEdit').onclick = () => { editing = editing === c.name ? null : c.name; drawDetail(); };
      $('#dTest').onclick = (e) => busy(e.currentTarget, t('Testing…'), () => signInTest($('#dTestBox'), { saved: c.name }));
      if (editing === c.name) {
        V2.set($('#dEditBox'), h`<form class="form" id="editForm" autocomplete="off" style="margin:12px 0;padding:12px;border:1px solid var(--line2);border-radius:10px">
          <label class="fld">${t('Name')}<input class="in" name="name" value="${c.name}" spellcheck="false"></label>
          <label class="fld">${t('Address')}<input class="in" name="host" value="${c.host}" required spellcheck="false"></label>
          <label class="fld">${t('User')}<input class="in" name="username" value="${c.username || ''}" spellcheck="false"></label>
          <label class="fld">${t('Port')}<input class="in" name="port" inputmode="numeric" value="${c.port || 22}"></label>
          <label class="fld">${t('Password')}<input class="in" type="password" name="password" autocomplete="new-password" placeholder="${c.password_saved ? t('unchanged (saved)') : t('unchanged (site default)')}"><span class="hint">${t('Empty = keep it. Machines that accept your SSH key need none.')}</span></label>
          ${c.password_saved ? h`<label class="fld" style="flex-direction:row;align-items:center;gap:8px"><input type="checkbox" name="clear_password"> ${t('Forget the saved password')}</label>` : ''}
          <div style="display:flex;gap:10px;align-items:flex-end"><button class="btn" type="submit">${t('Save machine')}</button><button class="btn" type="button" id="editCancel">${t('Cancel')}</button></div>
          <p class="small muted" style="grid-column:1/-1;margin:0">${t('Open consoles keep their connection: reconnect them to use the new settings.')}</p></form>`);
        $('#editCancel').onclick = () => { editing = null; drawDetail(); };
        $('#editForm').onsubmit = (e) => { e.preventDefault(); const f = e.currentTarget;
          busy(V2.$('button[type=submit]', f), t('Saving…'), async () => {
            const body = { name: f.name.value.trim(), host: f.host.value.trim(), port: f.port.value.trim(), username: f.username.value.trim(), password: f.password.value, clear_password: !!(f.clear_password && f.clear_password.checked) };
            const r = await V2.put('/api/clients/' + enc(c.name), body); picked = r.client.name; editing = null; V2.toast(t('Saved {0}.', r.client.name), 'ok'); await refresh();
          }); };
      }
      void sid;
    }
    async function signInTest(box, body) {
      const rows = {}; CT_STEPS.forEach(([id, l]) => { rows[id] = { l, s: 'waiting' }; });
      let head = t('Starting…'), done = null;
      const draw = () => V2.set(box, h`<div class="why" style="margin:12px 0"><b>${head}</b><ol style="margin:6px 0 0;padding-left:20px">${CT_STEPS.map(([id]) => { const r = rows[id];
        return h`<li>${dot(r.s === 'ok' ? 'ok' : r.s === 'warn' ? 'warn' : r.s === 'failed' ? 'bad' : r.s === 'running' ? 'run' : '')} ${t(r.l)}: <span class="small">${r.s === 'waiting' ? t('waiting') : r.s === 'running' ? t('checking…') : r.detail || t(r.s)}${r.ms != null ? ' · ' + r.ms + ' ms' : ''}</span></li>`; })}</ol>
        ${done ? h`<p style="margin:8px 0 0">${done}</p>` : ''}</div>`);
      draw();
      try {
        await ndjson('/api/clients/test', body, (ev) => {
          if (ev.t === 'start') head = t('Signing in to {0}@{1}:{2}', ev.username, ev.host, ev.port);
          else if (ev.t === 'step') Object.assign(rows[ev.id], { s: ev.s, detail: ev.detail, ms: ev.ms });
          else if (ev.t === 'done') done = ev.ok ? t('The app can sign in and run commands.') : t('Stopped at the red step. Its line says why.');
          draw();
        });
      } catch (e) { done = V2.errorHtml(e.raw || errText(e)); draw(); }
    }

    /* --- add machines --- */
    function drawAdd() {
      V2.set($('#addTile'), h`<h2 id="add">${t('Add a machine')}</h2>
        <form id="addForm" autocomplete="off" style="margin-top:12px"><div class="form">
          <label class="fld">${t('Name')}<input class="in" name="name" placeholder="client-05" spellcheck="false"><span class="hint">${t('Empty = the address')}</span></label>
          <label class="fld">${t('Address')}<input class="in" name="host" placeholder="10.20.1.15" spellcheck="false"></label>
          <label class="fld">${t('User')}<input class="in" name="username" placeholder="${S.cfg && S.cfg.clients[0] ? S.cfg.clients[0].username : 'root'}" spellcheck="false"></label>
          <label class="fld">${t('Port')}<input class="in" name="port" inputmode="numeric" placeholder="22"></label>
          <label class="fld" style="grid-column:1/-1">${t('Password')}<input class="in" type="password" name="password" autocomplete="new-password"><span class="hint">${t('Leave empty to sign in with the SSH key on this laptop, or the site default password.')}</span></label>
          <label class="fld" style="grid-column:1/-1">${t('Or paste a list, one machine per line')}<textarea class="in" name="list" rows="4" placeholder="client-05 10.20.1.15&#10;root@10.20.1.16&#10;10.20.1.17:2222"></textarea><span class="hint">${t('Each line: [name] [user@]address[:port]. They all use the password above, if any.')}</span></label>
        </div>
        <div style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap"><button class="btn" type="button" id="addTest">${t('Test sign-in')}</button><button class="${S.clients.length ? 'btn' : 'pri'}" type="submit">${t('Add and check')}</button></div>
        <div id="addOut" aria-live="polite"></div></form>`);
      const f = $('#addForm');
      const parse = () => {
        const pw = f.password.value;
        const lines = f.list.value.split('\n').map((x) => x.trim()).filter(Boolean);
        if (!lines.length) return f.host.value.trim() ? [{ name: f.name.value.trim(), host: f.host.value.trim(), username: f.username.value.trim(), port: f.port.value.trim(), password: pw }] : [];
        return lines.map((ln) => { const parts = ln.split(/\s+/); const addr = parts.pop(); const name = parts[0] || '';
          const m = /^(?:([^@]+)@)?([^:]+)(?::(\d+))?$/.exec(addr) || [];
          return { name, host: m[2] || addr, username: m[1] || f.username.value.trim(), port: m[3] || f.port.value.trim(), password: pw }; });
      };
      $('#addTest').onclick = (e) => busy(e.currentTarget, t('Testing…'), async () => {
        const list = parse(); if (!list.length) { V2.toast(t('Type an address first.'), 'bad'); return; }
        const x = list[0]; await signInTest($('#addOut'), { host: x.host, port: x.port, username: x.username, password: x.password });
      });
      f.onsubmit = (e) => { e.preventDefault(); busy(V2.$('button[type=submit]', f), t('Adding…'), async () => {
        const list = parse(); if (!list.length) { V2.toast(t('Type an address first.'), 'bad'); return; }
        const added = [];
        for (const x of list) { try { const r = await V2.post('/api/clients', x); added.push(r.client.name); } catch (err) { /* toast shown */ } }
        if (!added.length) return;
        V2.toast(t('Added {0}. Connecting and checking software…', added.join(', ')), 'ok');
        S = await loadState(); const ids = await connect(added); await check(ids); f.reset(); await refresh();
      }); };
    }
    function drawHowMany() {
      const nics = S.clients.map((c) => { const f = factOf(c.name); return f && f.route && f.route.speed ? f.route.speed / 1000 : null; });
      const known = nics.filter((x) => x);
      const gbs = known.reduce((a, g) => a + g / 8 * 0.95, 0);
      const goals = ((plans && plans.plans) || []).flatMap((p) => p.goals || []).filter((g) => g.area === 'read_tp' && g.target);
      const goal = goals.length ? Math.max(...goals.map((g) => +g.target)) : null;
      V2.set($('#howMany'), h`<h2>${t('How many machines?')}</h2>
        <p class="lead">${t('Each 100 Gb/s machine moves about 12 GB/s at most. For small-file and IOPS tests the CPU runs out first, so add machines when the live view shows them all near 100% CPU.')}</p>
        ${goal ? h`<div class="row"><b>${t('Biggest read goal in your plans')}</b><span>${V2.fmt.gbs(goal)}</span></div>` : ''}
        <div class="row"><b>${t('Machines can move about')}</b><span>${known.length ? V2.plural(S.clients.length, '{1} with {0} machine (estimate from network card speed)', '{1} with {0} machines (estimate from network card speed)', V2.fmt.gbs(gbs)) : t('unknown until the environment check has run')}</span></div>
        ${goal && known.length ? h`<p class="why">${gbs >= goal ? t('Enough network for the goal, if the cluster can deliver it.') : V2.plural(Math.ceil((goal - gbs) / 11.9), 'About {0} more 100 Gb/s machine is needed for this goal.', 'About {0} more 100 Gb/s machines are needed for this goal.')}</p>` : ''}
        ${!known.length ? h`<p class="small muted">${t('Card speeds come from the environment check of a plan.')} <a href="#/site/preflight">${t('Run the environment check')}</a></p>` : ''}`);
    }
    async function refresh() {
      S = await loadState();
      pkg = await V2.get('/api/packages/status', { quiet: true }).catch(() => pkg);
      drawList(); drawDetail(); drawHowMany();
    }
    drawList(); drawDetail(); drawAdd(); drawHowMany();
  } });

  /* ======================================================================
     4. Network and mounts
     ====================================================================== */
  const PROTOS = [
    { p: 'nfs3', tab: 'mount3', sec: 'mount', mount: 'mount', unmount: 'unmount', ra: 'readahead', status: 'mount_status' },
    { p: 'nfs4', tab: 'mount4', sec: 'mount_nfs4', mount: 'mount_nfs4', unmount: 'unmount_nfs4', ra: 'readahead_nfs4', status: 'mount_status_nfs4' }];
  V2.route('/site/network', { nav: 'network', site: true, title: 'Network and mounts', render: async (main) => {
    let S = await loadState();
    const [wb, ES0] = await Promise.all([V2.get('/api/workbench', { quiet: true }).catch(() => null), V2.get('/api/elbencho-settings', { quiet: true }).catch(() => null)]);
    let ES = ES0;
    const facts = (wb && wb.facts) || {}, checks = (wb && wb.checks) || [];
    let mounts = store.get('mounts') || {};
    let edits = {};
    let advice = null;

    V2.set(main, h`${V2.header({ crumb: crumb(4), title: t('Network and mounts'),
      lead: t('Checks the path from each machine to the cluster, then connects the test folder on every machine.'),
      actions: h`<a class="${S.st.network === 'ok' || !S.envHas ? 'btn' : 'pri'}" id="againNet" href="#/site/preflight">${t('Run checks again')}</a><a class="${S.st.network === 'ok' ? 'pri' : 'btn'}" id="doneNet" href="#/site/plans">${t('Done: go to test plans')}</a>` })}
      <div id="stepper"></div>
      <div class="grid" id="path"></div>
      <div class="tile" id="checks"></div>
      <div class="tile" id="mounts"></div>
      <div class="grid2"><div class="tile" id="settings"></div><div class="tile" id="advice"></div></div>`);
    const $ = (s) => V2.$(s, main);
    const groups = new Set(((S.cfg && S.cfg.groups) || []).map((g) => g.id));
    const esVal = (sec, key) => { if (!ES) return ''; for (const tab of Object.values(ES.tabs)) { const f = tab.find((x) => x.section === sec && x.key === key); if (f) return f.value; } return ''; };
    const cur = (sec, key) => (edits[sec + '.' + key] != null ? edits[sec + '.' + key] : esVal(sec, key));

    function drawPath() {
      V2.set($('#stepper'), stepper('network', S.st));
      const dn = $('#doneNet'); if (dn) dn.className = S.st.network === 'ok' ? 'pri' : 'btn';
      const ag = $('#againNet'); if (ag) ag.className = S.st.network === 'ok' || !S.envHas ? 'btn' : 'pri';
      const names = S.clients.map((c) => c.name);
      const sp = names.map((n) => facts[n] && facts[n].route && facts[n].route.speed).filter(Boolean);
      const mtus = names.map((n) => facts[n] && facts[n].route && facts[n].route.mtu).filter(Boolean);
      const ips = (S.prov && S.prov.vip_ips) || [];
      const vms = S.vms;
      const est = sp.reduce((a, s) => a + s / 1000 / 8 * 0.95, 0);
      const card = (h2, big, small) => h`<div class="card"><div class="h">${h2}</div><div class="big">${big}</div><div class="small muted">${small}</div></div>`;
      V2.set($('#path'), h`${card(t('Machines'), sp.length ? t('{0} × {1} Gb/s', names.length, Math.round(sp[0] / 1000)) : names.length, sp.length ? t('≈ {0} together (estimate)', V2.fmt.gbs(est)) : t('card speed unknown until the environment check'))}
        ${card(t('Switch'), mtus.length ? 'MTU ' + Math.min(...mtus) : 'MTU –', mtus.length ? (Math.min(...mtus) >= 9000 ? t('jumbo frames end to end') : t('standard frames: fine, jumbo frames can help')) : t('not measured yet'))}
        ${card(t('Address pool'), V2.plural(ips.length, '{0} address', '{0} addresses'), ips.length ? ips[0] + ' – ' + ips[ips.length - 1] : t('set up the test area first'))}
        ${card(t('Cluster'), vms && vms.name ? vms.name : '–', vms && vms.ver ? t('software {0}', vms.ver) : t('test the connection to see it'))}`);
    }
    function drawChecks() {
      const names = S.clients.map((c) => c.name);
      const byGroup = (n) => checks.filter((c) => c.group === n);
      const has = names.some((n) => facts[n] || byGroup(n).length);
      S.envHas = has;
      const ag = $('#againNet'); if (ag) ag.className = S.st.network === 'ok' || !has ? 'btn' : 'pri';
      V2.set($('#checks'), h`<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center"><h2 style="flex:1">${t('Network checks')}</h2>
          <span class="small muted">${t('From the last environment check')}</span></div>
        ${!has ? h`<div class="empty" style="margin-top:10px">${t('No check has run on these machines yet. The environment check signs in to each machine and reads its network card, MTU and whether it reaches the address pool. It changes nothing.')}
            <div style="margin-top:12px"><a class="${S.st.network === 'ok' ? 'btn' : 'pri'}" href="#/site/preflight">${t('Run the environment check')}</a></div></div>`
          : h`<div style="overflow-x:auto"><table style="margin-top:10px"><thead><tr><th scope="col">${t('Machine')}</th><th scope="col">${t('Reaches the address pool (NFS port)')}</th><th scope="col">MTU</th><th scope="col">${t('Link')}</th><th scope="col">${t('Data network card')}</th></tr></thead><tbody>
            ${names.map((n) => { const f = facts[n] || {}; const vip = byGroup(n).find((c) => /VIP/.test(c.item)); const nic = byGroup(n).find((c) => c.item === 'Data NIC');
              const tcp = f.tcp ? Object.values(f.tcp).every(Boolean) : null;
              return h`<tr><td><b>${n}</b></td><td>${vip ? h`${dot(vip.status === 'ok' ? 'ok' : vip.status === 'warn' ? 'warn' : 'bad')} <span class="small">${vip.detail}</span>` : tcp == null ? '–' : h`${dot(tcp ? 'ok' : 'bad')} ${tcp ? t('yes') : t('no')}`}</td>
                <td>${f.route && f.route.mtu ? h`${dot(f.route.mtu >= 9000 ? 'ok' : 'warn')} ${f.route.mtu}` : '–'}</td>
                <td>${f.route && f.route.speed ? Math.round(f.route.speed / 1000) + ' Gb/s' : '–'}</td><td class="small">${nic ? nic.detail : (f.route && f.route.dev) || '–'}</td></tr>`; })}</tbody></table></div>
            <p class="small muted">${t('Round-trip time is measured in the vperfcheck step of a plan.')}</p>`}`);
    }
    function drawMounts() {
      const names = S.clients.map((c) => c.name);
      const view = S.active && S.active.view ? S.active.view : {};
      const protos = view.protocols || [];
      const row = (x) => {
        const m = mounts[x.p] || null; const label = V2.protoLabel(x.p);
        const mp = cur(x.sec, 'mount_point'), opts = String(cur(x.sec, 'options') || ''), ra = cur(x.sec, 'read_ahead_kb');
        const off = x.p === 'nfs4' && S.active && !protos.includes('NFS4');
        const st = !m ? ['', t('not checked')] : m.mounted && m.ok ? ['ok', t('mounted on {0} of {1}', m.okCount, m.total)] : m.ok ? ['', t('not mounted')] : ['bad', t('problem on {0}', (m.bad || []).join(', '))];
        return h`<div class="row" style="align-items:flex-start">${dot(st[0])}<b style="min-width:70px">${label}</b>
          <div style="flex:1;min-width:240px"><span class="mono">${mp || '–'}</span>
            <div class="small muted">${V2.plural(nconnectOf(opts) || 1, '{0} connection per mount (nconnect)', '{0} connections per mount (nconnect)')} · ${t('read-ahead {0}', ra ? Math.round(ra / 1024) + ' MB' : '–')}${/remoteports/.test(opts) ? ' · ' + t('spread over the whole address pool') : ''}</div>
            ${off ? h`<div class="small" style="color:var(--amber)">${t('NFSv4 is off on the test folder. Turn on NFS4 for the folder first (Test area › Edit names › Protocols).')}</div>` : ''}
            ${m && m.at ? h`<div class="small muted">${t('last action: {0}, {1}', m.what, V2.fmt.when(m.at))}</div>` : ''}</div>
          ${pill(st[0], st[1])}
          <span style="display:flex;gap:6px;flex-wrap:wrap">${groups.has(x.mount) ? h`<button class="btn sm" data-act="mount" data-p="${x.p}">${t('Mount')}</button>` : ''}
            ${groups.has(x.ra) ? h`<button class="btn sm" data-act="ra" data-p="${x.p}">${t('Set read-ahead')}</button>` : ''}
            ${groups.has(x.status) ? h`<button class="btn sm" data-act="status" data-p="${x.p}">${t('Check')}</button>` : ''}
            ${groups.has(x.unmount) ? h`<button class="btn sm" data-act="unmount" data-p="${x.p}">${t('Unmount')}</button>` : ''}</span></div>`;
      };
      const s3 = S.active && S.active.s3;
      V2.set($('#mounts'), h`<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center"><h2 style="flex:1">${t('Mounts on every machine')}</h2>
          <button class="btn sm" id="unAll">${t('Disconnect all')}</button></div>
        <p class="small muted">${t('Runs on every machine with an open console ({0} of {1} connected).', S.live, names.length)} ${S.live < names.length ? h`<a href="#/site/machines">${t('Connect the others on Machines')}</a>` : ''}</p>
        ${PROTOS.map(row)}
        <div class="row" style="align-items:flex-start">${dot(s3 && s3.access_key ? 'ok' : '')}<b style="min-width:70px">S3</b>
          <div style="flex:1;min-width:240px"><span class="mono">${s3 ? s3.bucket : '–'}</span><div class="small muted">${s3 ? V2.plural(((S.prov && S.prov.vip_ips) || []).length, 'through the address pool ({0} address) · keys made: {1}', 'through the address pool ({0} addresses) · keys made: {1}', s3.access_key ? t('yes') : t('no')) : t('set up the test area first')}</div>
            <div class="small muted">${t('Nothing to mount: S3 tests reach the bucket over HTTP through the address pool. Keys are handed to each run and not stored on the machines.')}</div></div></div>
        <details class="adv-only" style="margin-top:10px"><summary>${t('Show the mount command')}</summary>
          ${PROTOS.map((x) => h`<div class="small muted" style="margin-top:8px">${V2.protoLabel(x.p)}</div><pre>${String(cur(x.sec, 'command') || '')}\n${t('options:')} ${String(cur(x.sec, 'options') || '')}</pre>`)}
          ${S.active && S.active.nfs && S.active.nfs.mount_example ? h`<div class="small muted" style="margin-top:8px">${t('Example with the values filled in')}</div><pre>${S.active.nfs.mount_example}</pre>` : ''}</details>
        <div id="mountMsg" aria-live="polite"></div>`);
      V2.$$('[data-act]', $('#mounts')).forEach((b) => { b.onclick = () => mountAct(b, b.dataset.act, PROTOS.find((x) => x.p === b.dataset.p)); });
      $('#unAll').onclick = async (e) => {
        if (!(await V2.ask({ title: t('Unmount the test folder on every machine?'), ok: t('Unmount all'), body: t('Unmounts NFSv3 and NFSv4 on every connected machine. Data on the cluster is not touched.') }))) return;
        busy(e.currentTarget, t('Unmounting…'), async () => { for (const x of PROTOS) if (groups.has(x.unmount)) await mountAct(null, 'unmount', x); });
      };
    }
    const liveIds = () => S.sessions.filter((s) => s.status === 'connected' && S.clients.some((c) => c.name === s.origin || c.name === s.name)).map((s) => s.id);
    async function mountAct(btn, act, x) {
      const gid = { mount: x.mount, unmount: x.unmount, ra: x.ra, status: x.status }[act];
      const ids = liveIds();
      if (!ids.length) { V2.toast(t('No machine is connected. Connect them on the Machines screen first.'), 'bad'); return; }
      const label = { mount: t('Mounting {0}', V2.protoLabel(x.p)), unmount: t('Unmounting {0}', V2.protoLabel(x.p)), ra: t('Setting read-ahead for {0}', V2.protoLabel(x.p)), status: t('Checking {0}', V2.protoLabel(x.p)) }[act];
      const box = $('#mountMsg');
      await busy(btn, t('Working…'), async () => {
        V2.set(box, h`<p class="lead">${pill('run', t('running'))} ${label}…</p>`);
        let run;
        try { run = await runAndWait('/api/runs', { group: gid, session_ids: ids }, (r) => { const w = Object.keys(r.waiting || {}); if (w.length) V2.set(box, h`<p class="lead">${pill('warn', t('waiting'))} ${t('{0} is waiting for an answer: open its console.', w.join(', '))}</p>`); }); }
        catch (e) { V2.set(box, h`<p class="lead">${pill('bad', t('failed'))} ${V2.errorHtml(e.raw || errText(e))}</p>`); return; }
        const bad = run.clients.filter((c) => c.status !== 'ok').map((c) => c.client);
        const out = run.clients.map((c) => h`<div class="small"><b>${c.client}</b>: ${c.status === 'ok' ? t('ok') : t('failed')} <span class="mono muted adv-only">${String(((c.commands || []).slice(-1)[0] || {}).output || '').trim().split('\n').slice(-1)[0].slice(0, 160)}</span></div>`);
        V2.set(box, h`<div class="why" style="margin-top:10px"><b>${label}: ${bad.length ? t('problems on {0}', bad.join(', ')) : V2.plural(run.clients.length, 'done on {0} machine', 'done on {0} machines')}</b>${out}<div class="small muted">${t('Full output is in Logs.')}</div></div>`);
        const prev = mounts[x.p] || {};
        const mounted = act === 'mount' ? !bad.length : act === 'unmount' ? false : act === 'status' ? !bad.length : prev.mounted;
        mounts[x.p] = { ok: !bad.length, mounted, bad, okCount: run.clients.length - bad.length, total: run.clients.length, at: Date.now(), what: { mount: t('mount'), unmount: t('unmount'), ra: t('read-ahead'), status: t('check') }[act] };
        store.set('mounts', mounts);
        S = await loadState(); drawPath(); drawMounts();
      });
    }

    /* mount settings: saved through the same checks as the classic Mount cards */
    function drawSettings() {
      const dirty = Object.keys(edits).length;
      V2.set($('#settings'), h`<div style="display:flex;gap:10px;align-items:center"><h2 style="flex:1">${t('Mount settings')}</h2>${dirty ? pill('warn', t('{0} unsaved', dirty)) : ''}</div>
        <p class="small muted">${t('Saved settings are used the next time you mount. Machines already mounted keep the old settings until you mount again.')}</p>
        ${PROTOS.map((x) => { const opts = String(cur(x.sec, 'options') || '');
          return h`<fieldset style="border:1px solid var(--line2);border-radius:10px;padding:12px;margin:10px 0"><legend class="small muted">${V2.protoLabel(x.p)}</legend><div class="form">
            <label class="fld">${t('Connections per mount (nconnect)')}<input class="in" inputmode="numeric" data-nc="${x.sec}" value="${nconnectOf(opts) || ''}"><span class="hint">${t('More TCP connections per mount. Up to 16 with the Linux client.')}</span></label>
            <label class="fld">${t('Read-ahead (KB)')}<input class="in" inputmode="numeric" data-k="${x.sec}.read_ahead_kb" value="${cur(x.sec, 'read_ahead_kb')}"><span class="hint">${t('16384 (16 MB) suits large sequential reads')}</span></label>
            <label class="fld">${t('Mount point')}<input class="in mono" data-k="${x.sec}.mount_point" value="${cur(x.sec, 'mount_point')}"></label>
            <label class="fld adv-only" style="grid-column:1/-1">${t('Mount options')}<input class="in mono" data-k="${x.sec}.options" value="${opts}" spellcheck="false"><span class="hint">${x.p === 'nfs3' ? t('remoteports= and spread_reads need the VAST NFS driver; use proto=rdma,port=20049 for RDMA cards') : t('Must contain vers=4.1 (or another vers=4.x)')}</span></label>
          </div></fieldset>`; })}
        <div style="display:flex;gap:10px"><button class="btn" id="saveMs"${dirty ? '' : raw(' disabled')}>${t('Save mount settings')}</button><button class="btn" id="undoMs"${dirty ? '' : raw(' disabled')}>${t('Undo')}</button></div>`);
      V2.$$('[data-k]', $('#settings')).forEach((el) => { el.onchange = () => { const [sec, key] = el.dataset.k.split('.'); setEdit(sec, key, el.value.trim()); }; });
      V2.$$('[data-nc]', $('#settings')).forEach((el) => { el.onchange = () => {
        const sec = el.dataset.nc, n = el.value.trim(); let o = String(cur(sec, 'options') || '');
        if (!/^\d*$/.test(n)) { V2.toast(t('nconnect must be a whole number.'), 'bad'); return; }
        o = /(^|,)nconnect=\d+/.test(o) ? (n ? o.replace(/(^|,)nconnect=\d+/, '$1nconnect=' + n) : o.replace(/(^|,)nconnect=\d+/, '').replace(/^,/, '')) : n ? o + (o ? ',' : '') + 'nconnect=' + n : o;
        setEdit(sec, 'options', o); }; });
      $('#undoMs').onclick = () => { edits = {}; drawSettings(); drawMounts(); };
      $('#saveMs').onclick = (e) => busy(e.currentTarget, t('Saving…'), async () => {
        const byTab = {};
        for (const [k, v] of Object.entries(edits)) { const x = PROTOS.find((p) => p.sec === k.split('.')[0]); (byTab[x.tab] = byTab[x.tab] || {})[k] = String(v); }
        let first = true;
        try {
          for (const [tab, values] of Object.entries(byTab)) { await V2.put('/api/elbencho-settings', { tab, values, base_mtime: first ? ES.mtime : null }); first = false; }
          V2.toast(t('Mount settings saved. Mount again to use them.'), 'ok'); edits = {};
        } catch (err) { /* toast shown */ }
        ES = await V2.get('/api/elbencho-settings', { quiet: true }).catch(() => ES);
        drawSettings(); drawMounts(); drawAdvice();
      });
    }
    function setEdit(sec, key, v) {
      if (String(v) === String(esVal(sec, key))) delete edits[sec + '.' + key]; else edits[sec + '.' + key] = v;
      drawSettings();
    }

    /* suggestions from the tuning advisor (VAST guides) */
    async function drawAdvice() {
      const box = $('#advice');
      if (!advice) {
        V2.set(box, h`<h2>${t('Suggestions')}</h2><p class="muted">${t('Reading the VAST guides for your setup…')}</p>`);
        try { advice = await V2.post('/api/v2/advice', { plan: { name: 'mounts', tool: 'elbencho', goals: [{ protocol: 'nfs3', area: 'read_tp', target: null, minutes: 15 }, { protocol: 'nfs4', area: 'read_tp', target: null, minutes: 15 }], settings: { clients: S.clients.map((c) => c.name) } } }, { quiet: true }); }
        catch (e) { V2.set(box, h`<h2>${t('Suggestions')}</h2><p class="lead">${V2.errorHtml(e.raw || errText(e))}</p>`); return; }
      }
      const items = (advice.advice || []).filter((a) => a.area === 'mount' || a.area === 'network');
      const fix = (a) => {
        const p = /^nfs4/.test(a.id) ? PROTOS[1] : /^nfs3/.test(a.id) ? PROTOS[0] : null;
        if (!p || a.level !== 'change') return null;
        const s = String(a.suggested || '');
        const o = String(cur(p.sec, 'options') || '');
        let m;
        if ((m = /nconnect=(\d+)/.exec(s))) return () => setEdit(p.sec, 'options', /(^|,)nconnect=\d+/.test(o) ? o.replace(/(^|,)nconnect=\d+/, '$1nconnect=' + m[1]) : o + ',nconnect=' + m[1]);
        if (/spread_reads/.test(s) && p.p === 'nfs3') return () => setEdit(p.sec, 'options', o + (/spread_reads/.test(o) ? '' : ',spread_reads') + (/spread_writes/.test(o) ? '' : ',spread_writes'));
        if (/remoteports/.test(s)) return () => setEdit(p.sec, 'options', o + ',remoteports=${tenant_vip.start}-${tenant_vip.end}');
        if (/read.?ahead/i.test(a.title) && a.apply) return () => setEdit(p.sec, 'read_ahead_kb', String(a.apply.value));
        return null;
      };
      V2.set(box, h`<h2>${t('Suggestions')}</h2>
        <p class="small muted">${advice.checked ? t('Based on VAST guides and what the last environment check found.') : t('Based on VAST guides. Run the environment check for advice that fits your machines.')}</p>
        ${!items.length ? h`<p class="lead">${t('No mount changes suggested.')}</p>` : items.map((a, i) => h`<div class="row" style="align-items:flex-start">${dot(a.level === 'ok' ? 'ok' : a.level === 'change' ? 'warn' : a.level === 'warn' ? 'bad' : '')}
          <div style="flex:1;min-width:220px"><b>${a.title}</b>${a.unverified ? h` ${pill('', t('not confirmed by VAST'))}` : ''}<div class="small" style="color:var(--text2)">${a.reason}</div>
            ${a.current || a.suggested ? h`<div class="small mono muted">${a.current ? t('now {0}', a.current) : ''}${a.current && a.suggested ? ' · ' : ''}${a.suggested ? t('suggested {0}', a.suggested) : ''}</div>` : ''}
            <div class="small">${(a.sources || []).map((s) => h`<a href="${s.url}" target="_blank" rel="noopener">${s.key}</a> `)}</div></div>
          ${fix(a) ? h`<button class="btn sm" data-fix="${i}">${t('Use this')}</button>` : ''}</div>`)}
        <p class="small muted">${t('Use this fills in the mount settings; nothing is saved until you click Save mount settings.')}</p>`);
      V2.$$('[data-fix]', box).forEach((b) => { b.onclick = () => { const f = fix(items[+b.dataset.fix]); if (f) { f(); V2.toast(t('Filled in. Check it, then save.')); } }; });
    }
    drawPath(); drawChecks(); drawMounts(); drawSettings(); drawAdvice();
  } });
})();
