/* VAST Test Bench v2 · app-level site screens: All sites (/), New site (/new-site), Plan templates (/templates),
   Recycle bin (/recycle) and the site overview (/site). Uses /api/v2/sites, /api/sites*, /api/v2/plans, /api/provision/state,
   /api/sessions, /api/workbench. */
(function () {
  'use strict';
  const t = V2.t, h = V2.html;
  const VMS_DELETED = 'vms record deleted';

  /* ---------- shared helpers (this file only) ---------- */
  /* A dialog with our own markup. wire(d, close) sets up the buttons; returns a promise resolved by close(value). */
  function dialog(content, wire) {
    return new Promise((resolve) => {
      const d = document.createElement('dialog');
      V2.set(d, content);
      document.body.appendChild(d);
      let done = false;
      const close = (v) => { if (done) return; done = true; d.close(); d.remove(); resolve(v); };
      d.addEventListener('cancel', (e) => { if (d.dataset.busy) { e.preventDefault(); return; } close(false); });
      wire(d, close);
      d.showModal();
      const f = d.querySelector('input:not([type=hidden]):not([type=radio]):not([type=checkbox]), select, textarea');
      if (f) f.focus();
    });
  }
  function download(url) {
    const a = document.createElement('a'); a.href = url; a.download = ''; document.body.appendChild(a); a.click(); a.remove();
  }
  const pathOf = (s) => (s && s.path) || '';
  const isDeleted = (s) => s && s.status === VMS_DELETED;
  const runStep = (r) => { const st = ((r && r.steps) || []).find((x) => x.status === 'running'); return st ? t(st.name) + (st.detail ? ' · ' + st.detail : '') : ''; };
  const plural = V2.plural;

  async function busy(btn, label, fn) {
    const old = btn.innerHTML; btn.disabled = true; btn.textContent = label;
    try { return await fn(); } finally { if (btn.isConnected) { btn.disabled = false; btn.innerHTML = old; } }
  }

  async function openSite(path, to) {
    await V2.post('/api/sites/open', { path });
    V2.toast(t('Site opened.'), 'ok');
    V2.go(to || '/site');
  }

  /* Export: settings only (with or without saved passwords), or everything with results (open site only). */
  async function exportDialog(site, isCurrent) {
    const choice = await dialog(h`<h2>${t('Export {0}', site.name)}</h2>
      <p class="lead">${t('Save the site as a .zip so a colleague can open it and repeat the same tests.')}</p>
      <fieldset style="border:0;padding:0;margin:12px 0;display:flex;flex-direction:column;gap:10px">
        <legend class="small muted">${t('What to put in the .zip')}</legend>
        <label><input type="radio" name="what" value="config" checked> ${t('Settings only (no logs or results)')}</label>
        ${isCurrent ? h`<label><input type="radio" name="what" value="all"> ${t('Everything, with results and logs')}</label>` : ''}
        <label class="why" style="display:block"><input type="checkbox" id="exsec"> ${t('Also include saved passwords and S3 keys')}
          <span class="small muted" style="display:block">${t('Anyone with the .zip can read them. Leave this off unless you send it to yourself.')}</span></label>
      </fieldset>
      <div style="display:flex;gap:10px;justify-content:flex-end"><button class="btn" data-a="no">${t('Cancel')}</button>
        <button class="pri" data-a="go">${t('Download .zip')}</button></div>`, (d, close) => {
      const sec = d.querySelector('#exsec');
      d.querySelectorAll('input[name=what]').forEach((r) => { r.onchange = () => { sec.disabled = r.value === 'all' && r.checked; }; });
      d.querySelector('[data-a=no]').onclick = () => close(false);
      d.querySelector('[data-a=go]').onclick = () => close({ what: d.querySelector('input[name=what]:checked').value, secrets: sec.checked && !sec.disabled });
    });
    if (!choice) return;
    if (choice.what === 'all') download('/api/sites/export?include_results=true');
    else download('/api/sites/export-config?path=' + encodeURIComponent(site.path) + '&include_secrets=' + (choice.secrets ? 'true' : 'false'));
    V2.toast(t('The download has started.'), 'ok');
  }

  /* Import a site .zip: never overwrites, a name clash gets a new name. */
  function importZip(after) {
    const inp = document.createElement('input');
    inp.type = 'file'; inp.accept = '.zip,application/zip';
    inp.onchange = async () => {
      const f = inp.files && inp.files[0];
      if (!f) return;
      V2.toast(t('Importing {0}…', f.name));
      let d;
      try {
        const r = await fetch('/api/sites/import?filename=' + encodeURIComponent(f.name), { method: 'POST', headers: { 'Content-Type': 'application/zip' }, body: f });
        d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'HTTP ' + r.status);
      } catch (e) { V2.toast(t('Import failed: {0}', e.message), 'bad'); return; }
      const open = await V2.ask({ title: t('Imported {0}', d.name), ok: t('Open site'),
        body: [d.renamed ? t('A site with that name already exists, so it was renamed.') : '',
          t('Files imported: {0}.', (d.files || []).length),
          (d.skipped || []).length ? V2.plural(d.skipped.length, 'Logs, results and backups in the .zip were not imported ({0} file).', 'Logs, results and backups in the .zip were not imported ({0} files).') : '',
          d.includes_secrets ? '' : t('No saved passwords were in the .zip: enter the machine passwords on the Machines screen.')].filter(Boolean).join(' ') });
      if (open) await openSite(d.path); else if (after) after();
    };
    inp.click();
  }

  /* Site status for a card. */
  function siteState(s, running, isCur) {
    if (isDeleted(s)) return ['', t('Test area removed'), 'pill'];
    if (isCur && running) return ['run', t('Testing now'), 'pill run'];
    if (!s.plans) return ['warn', t('No test plans yet'), 'pill warn'];
    if (!s.last_run) return ['', t('Ready to test'), 'pill pri'];
    if (s.goals_total && s.goals_met === s.goals_total) return ['ok', t('All goals met'), 'pill ok'];
    return ['warn', t('Some goals below target'), 'pill warn'];
  }

  /* ================= / All sites ================= */
  V2.route('/', { nav: 'home', title: 'All sites', render: async (main) => {
    const data = await V2.get('/api/v2/sites');
    const cur = data.current;
    let list = (data.sites || []).slice();
    if (cur && !list.some((s) => s.path === cur.path)) {
      // the open site may live outside the sites folder (e.g. started with ./run.sh <folder>)
      const pd = await V2.get('/api/v2/plans', { quiet: true }).catch(() => ({ plans: [] }));
      const runs = (pd.plans || []).flatMap((p) => p.runs || []);
      const last = runs.sort((a, b) => String(b.started || '').localeCompare(String(a.started || '')))[0] || null;
      const res = (last && last.results) || [];
      list.unshift(Object.assign({}, cur, { plans: (pd.plans || []).length, outside: true, last_run: last && { plan_name: last.plan_name, status: last.status, started: last.started, finished: last.finished },
        goals_met: res.filter((r) => r.reached).length, goals_total: res.length }));
    }
    const live = list.filter((s) => !isDeleted(s)), binned = list.filter(isDeleted);
    const totalPlans = live.reduce((a, s) => a + (s.plans || 0), 0);
    const running = data.running;
    const draw = (q) => {
      const ql = (q || '').trim().toLowerCase();
      const shown = live.filter((s) => !ql || [s.name, s.description, s.vms].join(' ').toLowerCase().includes(ql));
      const cards = shown.map((s) => {
        const isCur = cur && s.path === cur.path;
        const [dot, label, pill] = siteState(s, running, isCur);
        const lr = s.last_run;
        return h`<article class="card" aria-label="${s.name}">
          <div style="display:flex;align-items:center;gap:8px"><span class="dot ${dot}"></span><span class="${pill}">${label}</span>
            ${isCur ? h`<span class="pill ok" style="margin-left:auto">${t('Open now')}</span>` : s.path === data.last ? h`<span class="small muted" style="margin-left:auto">${t('Last used')}</span>` : ''}</div>
          <div><h2>${s.name}</h2><div class="small muted">${s.description || s.vms || t('No description')}</div></div>
          <div class="small">${plural(s.plans || 0, '{0} test plan', '{0} test plans')} · ${plural(s.results || 0, '{0} saved run', '{0} saved runs')}</div>
          ${lr ? h`<div class="small">${t('Last run: {0}, {1}', lr.plan_name || t('plan'), V2.fmt.when(lr.started))}</div>
            ${s.goals_total ? h`<div class="bar" role="img" aria-label="${V2.plural(s.goals_total, '{1} of {0} goal met', '{1} of {0} goals met', s.goals_met)}"><i style="width:${Math.round(100 * s.goals_met / s.goals_total)}%;background:var(--green)"></i></div>
              <div class="small muted">${V2.plural(s.goals_total, '{1} of {0} goal met in the last run', '{1} of {0} goals met in the last run', s.goals_met)}</div>` : ''}`
            : h`<div class="small muted">${t('No plan has run yet.')}</div>`}
          <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:auto">
            ${isCur ? h`<a class="${running ? 'btn' : 'pri'} sm" href="#/site">${t('Go to site')}</a><button class="btn sm" data-close>${t('Close site')}</button>`
              : h`<button class="btn sm" data-open="${s.path}">${t('Open site')}</button>`}
            <button class="btn sm" data-export="${s.path}">${t('Export')}</button></div></article>`;
      });
      V2.set(V2.$('#sitecards', main), cards.length ? h`${cards}` : h`<div class="empty" style="grid-column:1/-1">${ql ? t('No site matches “{0}”.', q)
        : h`${t('No test sites yet. A site is one customer cluster: start one, or import a .zip a colleague sent you.')}
          <div style="margin-top:12px;display:flex;gap:10px;justify-content:center"><a class="pri" href="#/new-site">${t('+ New site')}</a><button class="btn" data-import>${t('Import site')}</button></div>`}</div>`);
    };
    const activity = list.filter((s) => s.last_run).sort((a, b) => String(b.last_run.started).localeCompare(String(a.last_run.started))).slice(0, 6);
    V2.set(main, h`${V2.header({ title: t('All sites'), lead: h`${plural(live.length, '{0} site', '{0} sites')} · ${plural(totalPlans, '{0} test plan', '{0} test plans')}${binned.length ? h` · <a href="#/recycle">${plural(binned.length, '{0} in the recycle bin', '{0} in the recycle bin')}</a>` : ''}`,
      actions: h`<label class="fld" style="flex-direction:row;align-items:center"><span class="skip">${t('Search sites')}</span><input class="in" id="sq" type="search" placeholder="${t('Search sites')}" aria-label="${t('Search sites')}"></label>
        <button class="btn" data-import>${t('Import site')}</button><a class="${running || (cur && live.some((x) => x.path === cur.path)) ? 'btn' : 'pri'}" href="#/new-site">${t('+ New site')}</a>` })}
      ${running ? h`<section class="tile" style="display:flex;flex-wrap:wrap;align-items:center;gap:12px;border-color:#1E4A5F">
        <span class="dot run"></span><div><b>${t('Running now')}</b><div class="small muted">${running.plan_name || ''}${runStep(running) ? ' · ' + runStep(running) : ''}</div></div>
        <a class="pri sm" style="margin-left:auto" href="#/site/run">${t('Open live view')}</a></section>` : ''}
      <div class="grid" id="sitecards"></div>
      <div class="grid2">
        <section class="tile" aria-labelledby="actH"><h2 class="h" id="actH">${t('Recent activity, all sites')}</h2>
          ${activity.length ? activity.map((s) => h`<div class="row"><span class="small muted" style="width:150px">${V2.fmt.when(s.last_run.started)}</span>
            <b>${s.name}</b><span>${s.last_run.plan_name || ''}</span>
            <span class="pill ${s.goals_total && s.goals_met === s.goals_total ? 'ok' : s.last_run.status === 'failed' ? 'bad' : ''}" style="margin-left:auto">${s.goals_total ? V2.plural(s.goals_total, '{1} of {0} goal met', '{1} of {0} goals met', s.goals_met) : s.last_run.status || ''}</span></div>`)
            : h`<p class="muted">${t('Nothing has run yet. Open a site and run a test plan; the results show here.')}</p>`}
          <p class="small muted" style="margin-bottom:0"><a href="#/recycle">${t('Removed test areas and closed sites are listed in the recycle bin, with the delete log.')}</a></p></section>
        <section class="tile"><h2 class="h">${t('New to performance testing?')}</h2>
          <p>${t('A site is one customer cluster. Each site holds test plans, and each plan holds goals from the customer’s sizer. Get the site ready, run the plan, then present the results.')}</p>
          <div style="display:flex;flex-wrap:wrap;gap:8px"><a class="btn" href="#/new-site">${t('Start a new site')}</a><a class="btn" href="#/templates">${t('See the plan templates')}</a></div>
          <p class="small muted" style="margin-bottom:0">${t('Sites are kept in {0}.', data.sites_dir || '')}</p></section>
      </div>`);
    draw('');
    V2.$('#sq', main).oninput = (e) => draw(e.target.value);
    V2.onLeave(() => { main.onclick = null; });
    main.onclick = async (e) => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.hasAttribute('data-import')) return importZip(() => V2.reload());
      if (b.dataset.open) return busy(b, t('Opening…'), () => openSite(b.dataset.open)).catch(() => {});
      if (b.dataset.export) { const s = list.find((x) => x.path === b.dataset.export); return exportDialog(s, cur && s.path === cur.path); }
      if (b.hasAttribute('data-close')) {
        const sess = await V2.get('/api/sessions', { quiet: true }).catch(() => []);
        const ok = await V2.ask({ title: t('Close {0}?', cur.name), ok: t('Close site'),
          body: (sess.length ? t('{0} open consoles will be disconnected.', sess.length) + ' ' : '') + t('Nothing is deleted. You can open the site again from this list.') });
        if (!ok) return;
        await busy(b, t('Closing…'), () => V2.post('/api/sites/close')).catch(() => null);
        V2.reload();
      }
    };
  } });

  /* ================= /new-site ================= */
  V2.route('/new-site', { nav: 'new-site', title: 'New site', render: async (main) => {
    const data = await V2.get('/api/sites');
    const others = [...(data.current ? [data.current] : []), ...(data.sites || []).filter((s) => !data.current || s.path !== data.current.path)];
    const tpls = data.templates || [];
    const opt = (val, title, desc, checked) => h`<label class="card" style="flex-direction:row;gap:10px;cursor:pointer;padding:12px">
      <input type="radio" name="from" value="${val}"${checked ? V2.raw(' checked') : ''}><span><b>${title}</b><span class="small muted" style="display:block">${desc}</span></span></label>`;
    V2.set(main, h`${V2.header({ crumb: h`<a href="#/">${t('All sites')}</a> / ${t('New site')}`, title: t('New site'),
      lead: t('One site = one customer cluster. You can change all of this later.') })}
      <div class="grid2" style="align-items:start">
      <form class="tile" id="nsf" style="display:flex;flex-direction:column;gap:18px" novalidate>
        <section><h2 class="h">${t('1 · About the site')}</h2>
          <div class="form">
            <label class="fld">${t('Site name')}<input class="in" name="name" required maxlength="64" autocomplete="off" placeholder="${t('e.g. Bank POC Jakarta')}">
              <span class="hint">${t('2 to 64 characters: letters, digits, space, dot, dash or underscore.')}</span></label>
            <label class="fld" style="grid-column:1/-1">${t('Description (optional)')}<input class="in" name="description" maxlength="200" placeholder="${t('Customer, location, tester, what the POC is for')}"></label>
          </div></section>
        <section><h2 class="h">${t('2 · Start from')}</h2>
          <div style="display:flex;flex-direction:column;gap:8px" role="radiogroup" aria-label="${t('Start from')}">
            ${opt('', t('Standard setup'), t('Safe defaults from the example configuration. Fill in the cluster, test area and machines next.'), true)}
            ${tpls.map((x) => opt(x.id, t('Template: {0}', x.label), x.description || t('A ready-made configuration from the templates folder.')))}
            ${others.length ? opt('copy', t('Copy another site'), t('Reuse the cluster, machines and settings of a site you already have. Its test area records and results are not copied.')) : ''}
            ${others.length ? h`<label class="fld" id="copyrow" hidden style="margin-left:28px">${t('Site to copy')}<select class="in" name="copy">${others.map((s) => h`<option value="${s.path}">${s.name}${data.current && s.path === data.current.path ? ' ' + t('(open now)') : ''}</option>`)}</select></label>` : ''}
          </div></section>
        <div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center"><button class="pri" type="submit">${t('Create site and get it ready')}</button>
          <a class="btn" href="#/">${t('Cancel')}</a><span id="nsmsg" class="small" role="status"></span></div>
      </form>
      <div style="display:flex;flex-direction:column;gap:14px">
        <section class="tile"><h2 class="h">${t('Already have a site?')}</h2>
          <div class="row"><div style="flex:1 1 200px"><b>${t('Import a site .zip')}</b><div class="small muted">${t('Open a site a colleague exported. It never overwrites a site you have.')}</div></div><button class="btn" id="imp">${t('Import site')}</button></div>
          <form class="row" id="openf"><label class="fld" style="flex:1 1 260px">${t('Open a site folder on this laptop')}<input class="in mono" name="path" placeholder="/path/to/site-folder" autocomplete="off">
            <span class="hint">${t('The folder that holds config.yaml. It opens as it is, nothing is copied.')}</span></label><button class="btn" type="submit">${t('Open folder')}</button></form>
        </section>
        <section class="tile"><h2 class="h">${t('What a site keeps')}</h2>
          <ul style="margin:0;padding-left:18px;line-height:1.8"><li>${t('Cluster address and login')}</li><li>${t('The test area made on the cluster')}</li>
            <li>${t('Test machines and their software')}</li><li>${t('Test plans and every result')}</li><li>${t('Reports and logs')}</li></ul>
          <p class="small muted" style="margin-bottom:0">${t('Everything sits in one folder on this laptop ({0}). Export it as a .zip so a colleague can open the site and repeat the same tests.', data.sites_dir || '')}</p></section>
      </div></div>`);
    const f = V2.$('#nsf', main), msg = V2.$('#nsmsg', main);
    f.querySelectorAll('input[name=from]').forEach((r) => { r.onchange = () => { const c = V2.$('#copyrow', main); if (c) c.hidden = f.elements.from.value !== 'copy'; }; });
    f.onsubmit = async (e) => {
      e.preventDefault();
      const name = f.elements.name.value.trim();
      if (!/^[A-Za-z0-9 ._-]{2,64}$/.test(name)) { V2.set(msg, h`<span style="color:var(--red)">${t('Give the site a name of 2 to 64 characters: letters, digits, space, dot, dash or underscore.')}</span>`); f.elements.name.focus(); return; }
      const from = f.elements.from.value;
      const template = from === 'copy' ? f.elements.copy.value : from || null;
      const btn = f.querySelector('button[type=submit]');
      try {
        await busy(btn, t('Creating…'), () => V2.post('/api/sites', { name, description: f.elements.description.value.trim(), template }));
        V2.toast(t('Site {0} created and opened.', name), 'ok');
        V2.go('/site');
      } catch (err) { V2.set(msg, h`<span style="color:var(--red)">${err.message}</span>`); }
    };
    V2.$('#imp', main).onclick = () => importZip();
    V2.$('#openf', main).onsubmit = async (e) => {
      e.preventDefault();
      const p = e.target.elements.path.value.trim();
      if (!p) { e.target.elements.path.focus(); return; }
      await busy(e.target.querySelector('button'), t('Opening…'), () => openSite(p)).catch(() => {});
    };
  } });

  /* ================= /templates Plan templates ================= */
  // Shown only when no site is open (the starter list comes from the open site's /api/v2/plans; keep in step with app/plans.py STARTERS).
  const STARTERS_FALLBACK = [
    { key: 'throughput', name: 'Throughput baseline', note: 'Big-file read and write speed over NFSv3', goals: [{ protocol: 'nfs3', area: 'write_tp', minutes: 10 }, { protocol: 'nfs3', area: 'read_tp', minutes: 10 }] },
    { key: 'iops', name: 'Small random I/O (IOPS)', note: '4 KiB random reads and writes over NFSv3', goals: [{ protocol: 'nfs3', area: 'write_iops', minutes: 8 }, { protocol: 'nfs3', area: 'read_iops', minutes: 8 }] },
    { key: 'full', name: 'Full acceptance test', note: 'Throughput and IOPS over NFSv3, then S3 throughput', goals: [{ protocol: 'nfs3', area: 'write_tp', minutes: 10 }, { protocol: 'nfs3', area: 'read_tp', minutes: 10 }, { protocol: 'nfs3', area: 'write_iops', minutes: 8 }, { protocol: 'nfs3', area: 'read_iops', minutes: 8 }, { protocol: 's3', area: 'write_tp', minutes: 10 }, { protocol: 's3', area: 'read_tp', minutes: 10 }] },
    { key: 'protocols', name: 'NFSv3 against NFSv4', note: 'The same read and write goals over both NFS versions', goals: [{ protocol: 'nfs3', area: 'write_tp', minutes: 8 }, { protocol: 'nfs3', area: 'read_tp', minutes: 8 }, { protocol: 'nfs4', area: 'write_tp', minutes: 8 }, { protocol: 'nfs4', area: 'read_tp', minutes: 8 }] },
  ];
  const WHAT_TESTS = {
    read_tp: 'How fast big files are read (GB/s): AI training, analytics, backup restore.',
    write_tp: 'How fast big files are written (GB/s): ingest, checkpoints, backup.',
    read_iops: 'How many small random reads per second: databases, VMs, metadata-heavy work.',
    write_iops: 'How many small random writes per second: databases and logs.',
  };

  async function useStarter(st, pdata, btn) {
    const exp = (pdata && pdata.expected) || {};
    const res = await dialog(h`<h2>${t('Use {0} in {1}', t(st.name), V2.site.name)}</h2>
      <p class="lead">${t('Each goal needs a target from the customer’s sizer. You can change everything on the plan afterwards.')}</p>
      <form id="usef" style="display:flex;flex-direction:column;gap:12px;margin-top:12px">
        <label class="fld">${t('Plan name')}<input class="in" name="name" value="${t(st.name)}" maxlength="80" required></label>
        ${st.goals.map((g, i) => {
          const u = V2.unit(g.area), pre = g.area === 'read_tp' ? exp.read_gbps : g.area === 'write_tp' ? exp.write_gbps : g.area === 'read_iops' ? exp.read_iops : exp.write_iops;
          return h`<label class="fld">${V2.protoLabel(g.protocol)} · ${t(V2.areaLabel(g.area))} · ${V2.fmt.mins(g.minutes)}
            <span style="display:flex;gap:8px;align-items:center"><input class="in" name="g${i}" type="number" min="0.001" step="any" inputmode="decimal" value="${pre == null ? '' : pre}" required style="flex:1"> <span>${u}</span></span>
            <span class="hint">${pre != null ? t('Filled in from the site’s expected figures.') : t('Target {0} from the sizer.', u)}</span></label>`;
        })}
        <div class="small" id="usemsg" role="alert"></div>
        <div style="display:flex;gap:10px;justify-content:flex-end"><button type="button" class="btn" data-a="no">${t('Cancel')}</button><button class="pri" type="submit">${t('Create plan')}</button></div>
      </form>`, (d, close) => {
      const f = d.querySelector('#usef');
      d.querySelector('[data-a=no]').onclick = () => close(false);
      f.onsubmit = async (e) => {
        e.preventDefault();
        const goals = st.goals.map((g, i) => Object.assign({}, g, { target: f.elements['g' + i].value === '' ? null : +f.elements['g' + i].value }));
        if (goals.some((g) => !(g.target > 0))) { V2.set(d.querySelector('#usemsg'), t('Enter a target above 0 for every goal.')); return; }
        const plan = { name: f.elements.name.value.trim(), tool: 'elbencho', steps: { env_check: true, vperfcheck: false }, goals,
          settings: { clients: (pdata && pdata.clients) || [] } };
        try {
          d.dataset.busy = '1';
          const r = await V2.post('/api/v2/plans', { plan }, { quiet: true });
          close(r.plan);
        } catch (err) { delete d.dataset.busy; V2.set(d.querySelector('#usemsg'), err.message); }
      };
    });
    if (res && res.id) { V2.toast(t('Plan {0} created.', res.name), 'ok'); V2.go('/site/plan/' + encodeURIComponent(res.id)); }
    if (btn) btn.focus();
  }

  V2.route('/templates', { nav: 'templates', title: 'Plan templates', render: async (main) => {
    let pdata = null;
    if (V2.site) { try { pdata = await V2.get('/api/v2/plans', { quiet: true }); } catch (e) { pdata = null; } }
    const sitesData = await V2.get('/api/sites', { quiet: true }).catch(() => ({ templates: [] }));
    const starters = (pdata && Array.isArray(pdata.starters) ? pdata.starters : pdata && pdata.starters ? Object.values(pdata.starters) : null) || STARTERS_FALLBACK;
    V2.set(main, h`${V2.header({ title: t('Plan templates'), lead: t('Standard test plans that every site can start from, so each POC is tested the same way. Pick one, enter the targets from the sizer, and run it.') })}
      ${V2.site ? '' : h`<div class="why">${t('Open a site first to use a template: a plan belongs to one site.')} <a href="#/">${t('All sites')}</a></div>`}
      <div class="grid">${starters.map((st, i) => h`<article class="card">
        <h2>${t(st.name)}</h2><div class="small muted">${t(st.note || '')}</div>
        <ol style="margin:0;padding-left:20px;display:flex;flex-direction:column;gap:6px">${st.goals.map((g) => h`<li><b>${V2.protoLabel(g.protocol)} · ${t(V2.areaLabel(g.area))}</b>
          <span class="small muted"> · ${V2.fmt.mins(g.minutes)}</span><div class="small">${t(WHAT_TESTS[g.area] || '')}</div></li>`)}</ol>
        <div class="small muted">${t('About {0} of testing, plus checks before the run.', V2.fmt.mins(st.goals.reduce((a, g) => a + (g.minutes || 0), 0)))}</div>
        <div style="margin-top:auto">${V2.site ? h`<button class="btn sm" data-use="${i}">${t('Use in this site')}</button>`
          : h`<button class="btn sm" data-noopen>${t('Use in this site')}</button>`}</div></article>`)}</div>
      <section class="tile"><h2 class="h">${t('Site templates')}</h2>
        <p class="small muted">${t('Ready-made site configurations from the templates folder. Choose one under “Start from” when you make a new site.')}</p>
        ${(sitesData.templates || []).length ? sitesData.templates.map((x) => h`<div class="row"><b style="flex:0 0 220px">${x.label}</b><span class="small" style="flex:1 1 300px">${x.description}</span></div>`)
          : h`<p class="muted">${t('No site templates in the templates folder.')}</p>`}
        <a class="btn sm" href="#/new-site">${t('+ New site')}</a></section>`);
    V2.onLeave(() => { main.onclick = null; });
    main.onclick = (e) => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.use) useStarter(starters[+b.dataset.use], pdata, b);
      if (b.hasAttribute('data-noopen')) V2.toast(t('Open a site first: plan templates are added to the open site.'));
    };
  } });

  /* ================= /recycle Recycle bin ================= */
  const DL = {
    site_recycled: (e) => t('Site folder moved to the {0}', e.bin || 'Trash'),
    site_recycle_failed: (e) => t('Move to Trash failed, nothing was deleted: {0}', e.msg || ''),
    delete_site_started: (e) => (e.tenants && e.tenants.length ? t('Clean up started for test area {0}', e.tenants.join(', ')) : t('Clean up started (no test area)')) + (e.force && e.force.length ? ' ' + t('(force)') : ''),
    delete_object: (e) => t('{0}: {1} {2}', e.result === 'failed' ? t('Failed') : e.result === 'skipped' ? t('Skipped') : e.result === 'deferred' ? t('Left until after the test area') : t('Removed'), e.kind || '', e.name || '') + (e.msg ? ' · ' + e.msg : ''),
    force_delete_tenant_requested: (e) => t('Force remove of test area {0} confirmed by typing “{1}”', e.tenant, e.typed),
    force_delete_tenant: (e) => (e.result === 'failed' ? t('Force remove failed for test area {0}', e.name) : t('Test area {0} force removed, with its files', e.name)) + (e.msg ? ' · ' + e.msg : ''),
    tenant_not_on_vms: (e) => t('Test area {0} was not on the cluster: nothing to remove there', e.tenant),
    delete_site_stopped: (e) => t('Stopped: {0}', e.msg || ''),
    delete_site_done: (e) => (e.kept_local ? t('Cluster items removed. The site is kept with its results.') : t('Site deleted')),
    delete_site_local_only: (e) => t('Site folder moved away locally') + (e.tenants_left_on_vms && e.tenants_left_on_vms.length ? ' · ' + t('left on the cluster: {0}', e.tenants_left_on_vms.join(', ')) : ''),
  };
  const dlTone = (e) => (/force_delete_tenant$/.test(e.action) ? 'warn' : e.result === 'failed' || e.action === 'delete_site_stopped' || e.action === 'site_recycle_failed' ? 'bad'
    : /done|recycled|local_only/.test(e.action) ? 'ok' : '');
  V2.deleteLogText = (e) => (DL[e.action] || (() => e.action))(e);
  V2.deleteLogTone = dlTone;

  async function moveToTrash(s, bin, isCur, btn) {
    const typed = await V2.ask({ title: t('Move {0} to the {1}?', s.name, bin), danger: true, ok: t('Move to {0}', bin),
      body: t('The site folder, with its settings, logs, results, reports and saved passwords, goes to this laptop’s {0}. You can bring it back from there until it is emptied. Nothing on the cluster changes.', bin)
        + (isCur ? ' ' + t('This site is open: it is closed first, with its consoles.') : ''),
      input: t('Type the site name “{0}” to confirm', s.name) });
    if (typed === false) return;
    if (typed.trim() !== s.name) { V2.toast(t('The name did not match, so nothing was moved.'), 'bad'); return; }
    const r = await busy(btn, t('Moving…'), () => V2.post('/api/sites/recycle', { path: s.path, site_name: typed.trim() })).catch(() => null);
    if (!r) return;
    V2.toast(t('{0} was moved to the {1}.', s.name, r.bin), 'ok');
    V2.reload();
  }

  V2.route('/recycle', { nav: 'recycle', title: 'Recycle bin', render: async (main) => {
    const [data, log] = await Promise.all([V2.get('/api/sites'), V2.get('/api/sites/delete-log', { quiet: true }).catch(() => ({ entries: [], path: '' }))]);
    const cur = data.current;
    const all = (data.sites || []).slice();
    if (cur && !all.some((s) => s.path === cur.path)) all.unshift(cur);
    const binned = all.filter(isDeleted);
    const bin = data.bin || 'Trash';
    V2.set(main, h`${V2.header({ title: t('Recycle bin'), lead: t('Sites whose test area was removed from the cluster. Their results and reports are kept until you move them to the {0}.', bin) })}
      <section class="tile" aria-labelledby="rbH"><h2 class="h" id="rbH">${t('Closed sites')} · ${binned.length}</h2>
        ${binned.length ? binned.map((s) => h`<div class="row">
          <div style="flex:1 1 260px"><b>${s.name}</b><div class="small muted">${t('Test area removed {0}', V2.fmt.when(s.vms_deleted_at))} · ${plural(s.results || 0, '{0} saved run', '{0} saved runs')} · ${s.vms || ''}</div></div>
          <button class="btn sm" data-open="${s.path}">${t('Open results')}</button>
          <button class="btn sm" data-left="${s.path}">${t('Check cluster for leftovers')}</button>
          <button class="danger sm" data-trash="${s.path}">${t('Move to {0}…', bin)}</button></div>`)
          : h`<div class="empty">${t('Nothing here. When you clean up a site, its test area is removed from the cluster and the site moves here, with its results kept.')}
            <div style="margin-top:10px"><a class="btn" href="#/">${t('All sites')}</a></div></div>`}
        <p class="small muted" style="margin-bottom:0">${t('Move to {0} sends the site folder to this laptop’s {0}, so it can still be brought back from there. Check cluster for leftovers looks for anything an earlier clean up left behind, such as the test area’s login provider, and removes it after you review it.', bin)}</p></section>
      <section class="tile" aria-labelledby="dlH"><h2 class="h" id="dlH">${t('Delete log')}</h2>
        <p class="small muted">${t('Every site clean up and deletion, newest first. Kept in {0}, outside the site folders.', log.path || '')}</p>
        ${(log.entries || []).length ? h`<div style="max-height:480px;overflow:auto"><table><thead><tr><th>${t('Time')}</th><th>${t('Site')}</th><th>${t('What happened')}</th></tr></thead><tbody>
          ${log.entries.map((e) => h`<tr><td class="small mono" style="white-space:nowrap">${V2.fmt.when(e.time)}</td><td>${e.site || ''}<div class="small muted mono">${e.vms || ''}</div></td>
            <td><span class="dot ${dlTone(e)}"></span> ${V2.deleteLogText(e)}</td></tr>`)}</tbody></table></div>`
          : h`<p class="muted">${t('No sites cleaned up or deleted yet.')}</p>`}</section>`);
    V2.onLeave(() => { main.onclick = null; });
    main.onclick = async (e) => {
      const b = e.target.closest('button'); if (!b) return;
      const s = all.find((x) => x.path === (b.dataset.open || b.dataset.left || b.dataset.trash));
      if (!s) return;
      if (b.dataset.open) return busy(b, t('Opening…'), () => openSite(s.path, '/site/results')).catch(() => {});
      if (b.dataset.trash) return moveToTrash(s, bin, cur && cur.path === s.path, b);
      if (b.dataset.left) {
        if (!V2.teardown) { V2.toast(t('This part is not loaded yet. Reload the page.'), 'bad'); return; }
        const changed = await V2.teardown.dialog(s, { leftovers: true });
        if (changed) V2.reload();
      }
    };
  } });

  /* ================= /site overview ================= */
  V2.route('/site', { nav: 'overview', site: true, title: 'Overview', render: async (main) => {
    const site = V2.site;
    const [cfg, prov, sess, pd, wb] = await Promise.all([
      V2.get('/api/config', { quiet: true }).catch(() => null),
      V2.get('/api/provision/state', { quiet: true }).catch(() => null),
      V2.get('/api/sessions', { quiet: true }).catch(() => []),
      V2.get('/api/v2/plans', { quiet: true }).catch(() => ({ plans: [] })),
      V2.get('/api/workbench?since=0', { quiet: true }).catch(() => null)]);
    const plans = pd.plans || [];
    const running = pd.running && pd.running.status === 'running' ? pd.running : null;
    const tenant = (site.active_tenants || [])[0];
    const clients = (cfg && cfg.clients) || [];
    const connected = sess.filter((s) => s.status === 'connected').length;
    const provRes = (prov && prov.results) || {};
    const provFailed = Object.values(provRes).filter((r) => r.status === 'failed');
    const mount = (cfg && cfg.mount) || {};

    // the newest plan run's environment check tells how the network and mounts looked
    const allRuns = plans.flatMap((p) => p.runs || []).sort((a, b) => String(b.started || '').localeCompare(String(a.started || '')));
    const envRun = allRuns.find((r) => (r.steps || []).some((x) => x.key === 'env_check' && x.status !== 'pending'));
    const envStep = envRun ? envRun.steps.find((x) => x.key === 'env_check') : null;
    // Get ready: four checks, from what the app knows now
    const checks = [
      { n: 1, label: t('Cluster connection'), href: '#/site/cluster', ok: !!(cfg && cfg.vms && cfg.vms.url), bad: !(cfg && cfg.vms && cfg.vms.url),
        value: cfg && cfg.vms && cfg.vms.url ? t('Address set') : t('Not set up'), sub: (cfg && cfg.vms && cfg.vms.url) || t('Enter the cluster address and login') },
      { n: 2, label: t('Test area'), href: '#/site/test-area', ok: !!tenant && !provFailed.length, warn: !!tenant && provFailed.length, bad: !tenant,
        value: tenant ? tenant.name : t('Not made yet'), sub: tenant ? [tenant.vip_range ? t('Addresses {0}', tenant.vip_range) : '', provFailed.length ? plural(provFailed.length, '{0} setup step needs a look', '{0} setup steps need a look') : ''].filter(Boolean).join(' · ') || t('Ready')
          : t('Make the test area: its own space, addresses and logins on the cluster') },
      { n: 3, label: t('Machines'), href: '#/site/machines', ok: clients.length && connected >= clients.length, warn: clients.length && connected < clients.length, bad: !clients.length,
        value: clients.length ? t('{0} of {1} connected', connected, clients.length) : t('None added'), sub: clients.length ? clients.map((c) => c.name).join(', ') : t('Add the machines that run the tests') },
      { n: 4, label: t('Network and mounts'), href: '#/site/network', ok: envStep && envStep.status === 'ok', bad: envStep && envStep.status === 'failed',
        value: envStep ? (envStep.status === 'ok' ? t('Checked, all good') : envStep.status === 'failed' ? t('Check failed') : t('Checked, worth a look')) : t('Not checked yet'),
        sub: [mount.mount_point ? t('Mount at {0}', mount.mount_point) : '', envStep && envStep.detail ? (V2.adv ? envStep.detail : V2.plainError(envStep.detail)) : t('Checked at the start of each plan run')].filter(Boolean).join(' · ') },
    ];
    const done = checks.filter((c) => c.ok).length;
    const dotOf = (c) => (c.ok ? 'ok' : c.bad ? 'bad' : 'warn');

    // plans with last run and goals met
    const lastOf = (p) => (p.runs || []).slice().sort((a, b) => String(b.started || '').localeCompare(String(a.started || '')))[0];
    const planRow = (p) => {
      const lr = lastOf(p), res = (lr && lr.results) || [];
      const met = res.filter((r) => r.reached).length;
      const isRun = running && running.plan_id === p.id;
      const st = isRun ? [t('Running'), 'run'] : !lr ? [t('Not run'), ''] : lr.status === 'failed' ? [t('Failed'), 'bad'] : res.length && met === res.length ? [t('All met'), 'ok'] : res.length ? [t('{0} below', res.length - met), 'warn'] : [lr.status || '', ''];
      return h`<div class="row"><a href="#/site/plan/${encodeURIComponent(p.id)}" style="flex:1 1 200px;color:var(--text);font-weight:600;text-decoration:none">${p.name}</a>
        <span class="pill ${st[1]}">${st[0]}</span><span class="small" style="width:170px">${lr ? (res.length ? V2.plural(res.length, '{1} of {0} goal met', '{1} of {0} goals met', met) + ' · ' : '') + V2.fmt.when(lr.started) : plural((p.goals || []).length, '{0} goal waiting', '{0} goals waiting')}</span></div>`;
    };
    const goalsAll = plans.reduce((a, p) => { const lr = lastOf(p); const r = (lr && lr.results) || []; a.met += r.filter((x) => x.reached).length; a.total += r.length; return a; }, { met: 0, total: 0 });

    // suggested next step
    const firstNotReady = checks.slice(0, 3).find((c) => !c.ok);
    const notRun = plans.find((p) => !lastOf(p));
    const below = plans.find((p) => { const lr = lastOf(p); return lr && (lr.results || []).some((r) => !r.reached); });
    let next;
    if (running) next = [t('A plan is running. Watch it live; you can stop it there.'), '#/site/run', t('Open live view')];
    else if (firstNotReady) next = [t('Finish getting ready: {0} is not done yet.', firstNotReady.label), firstNotReady.href, t('Open {0}', firstNotReady.label)];
    else if (!plans.length) next = [t('Make a test plan: pick a template and enter the goals from the sizer.'), '#/site/plans/new', t('+ New plan')];
    else if (notRun) next = [t('{0} has not run yet. Run it to get the first results.', notRun.name), '#/site/plan/' + encodeURIComponent(notRun.id), t('Open plan')];
    else if (below) next = [t('{0} has goals below target. Look at the suggested settings, then run it again.', below.name), '#/site/plan/' + encodeURIComponent(below.id) + '/suggest', t('See suggestions')];
    else next = [t('Every plan has met its goals. Make the report for the customer.'), '#/site/report', t('Make the report')];

    V2.set(main, h`${V2.header({ crumb: h`<a href="#/">${t('All sites')}</a> / ${site.name}`, title: site.name,
      lead: h`${site.description || site.vms || ''} <span class="pill ${done === 4 ? 'ok' : 'warn'}" style="margin-left:6px">${t('Get ready: {0} of {1} done', done, 4)}</span>`,
      actions: h`<button class="btn" id="edit">${t('Edit details')}</button><button class="btn" id="exp">${t('Export site')}</button><a class="btn" href="#/site/present">${t('Present results')}</a>` })}
      ${wb && wb.leftover ? h`<section class="tile" role="alert" style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;border-color:#5B4410">
        <span class="dot warn"></span><div style="flex:1 1 300px"><b>${t('The last test left changes on the machines.')}</b>
          <div class="small">${[...new Set((wb.ledger || []).map((x) => x.client))].join(', ')}: ${t('test mounts, data, services or read-ahead were not put back. A new test can start only after this.')}</div></div>
        <button class="btn sm" id="restore">${t('Put machines back')}</button></section>` : ''}
      ${running ? h`<section class="tile" style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;border-color:#1E4A5F"><span class="dot run"></span>
        <div><b>${t('Running: {0}', running.plan_name || '')}</b><div class="small muted">${runStep(running)}</div></div>
        <a class="btn sm" href="#/site/run" style="margin-left:auto">${t('Open live view')}</a></section>` : ''}
      <section aria-labelledby="grH"><h2 class="h" id="grH">${t('Get ready · {0} of {1} done', done, 4)}</h2>
        <div class="grid">${checks.map((c) => h`<a class="card" href="${c.href}"><span class="small muted" style="display:flex;align-items:center;gap:8px"><span class="dot ${dotOf(c)}"></span>${c.n} · ${c.label}</span>
          <span style="font-size:18px;font-weight:600">${c.value}</span><span class="small muted">${c.sub}</span></a>`)}</div>
        ${envStep ? '' : h`<p class="small muted">${t('The network check runs at the start of each plan (environment check), so it shows once a plan has run.')}</p>`}</section>
      <div style="display:flex;flex-wrap:wrap;gap:18px;align-items:flex-start">
        <section class="tile" style="flex:999 1 520px;min-width:0" aria-labelledby="plH">
          <div style="display:flex;align-items:center;gap:10px;margin-bottom:6px"><h2 class="h" id="plH" style="margin:0">${t('Test plans')}${goalsAll.total ? ' · ' + V2.plural(goalsAll.total, '{1} of {0} goal met', '{1} of {0} goals met', goalsAll.met) : ''}</h2>
            <a class="btn sm" href="#/site/plans" style="margin-left:auto">${t('All plans')}</a><a class="btn sm" href="#/site/plans/new">${t('+ New plan')}</a></div>
          ${plans.length ? plans.map(planRow) : h`<div class="empty">${t('No test plans yet. Start from a template: it already has the standard goals.')}
            <div style="margin-top:10px;display:flex;gap:8px;justify-content:center"><a class="btn" href="#/site/plans/new">${t('+ New plan')}</a><a class="btn" href="#/templates">${t('Plan templates')}</a></div></div>`}
        </section>
        <aside class="tile" style="flex:1 1 300px;display:flex;flex-direction:column;gap:10px"><h2 class="h">${t('Suggested next step')}</h2>
          <p style="margin:0">${next[0]}</p><div><a class="pri" href="${next[1]}">${next[2]}</a></div>
          <p class="small muted" style="margin:0">${t('{0} saved runs on this site', site.results || 0)} · <a href="#/site/results">${t('Results')}</a> · <a href="#/site/report">${t('Reports')}</a></p></aside>
      </div>`);

    V2.$('#exp', main).onclick = () => exportDialog(site, true);
    V2.$('#edit', main).onclick = async () => {
      const r = await dialog(h`<h2>${t('Edit site details')}</h2><form id="mf" style="display:flex;flex-direction:column;gap:12px;margin-top:12px">
        <label class="fld">${t('Site name')}<input class="in" name="name" value="${site.name}" maxlength="64" required></label>
        <label class="fld">${t('Description')}<input class="in" name="description" value="${site.description || ''}" maxlength="200"></label>
        <div class="small" id="mfmsg" role="alert"></div>
        <div style="display:flex;gap:10px;justify-content:flex-end"><button type="button" class="btn" data-a="no">${t('Cancel')}</button><button class="pri" type="submit">${t('Save')}</button></div></form>`, (d, close) => {
        const f = d.querySelector('#mf');
        d.querySelector('[data-a=no]').onclick = () => close(false);
        f.onsubmit = async (e) => {
          e.preventDefault();
          try { await V2.put('/api/sites/meta', { name: f.elements.name.value.trim(), description: f.elements.description.value.trim() }, { quiet: true }); close(true); }
          catch (err) { V2.set(d.querySelector('#mfmsg'), err.message); }
        };
      });
      if (r) { V2.toast(t('Saved.'), 'ok'); V2.reload(); }
    };
    const rb = V2.$('#restore', main);
    if (rb) rb.onclick = async () => {
      const ok = await V2.ask({ title: t('Put the machines back?'), ok: t('Put machines back'),
        body: t('Stops leftover test services, deletes the test data the last test wrote, sets read-ahead back and unmounts the test mounts on those machines. Results are kept.') });
      if (!ok) return;
      await busy(rb, t('Putting back…'), () => V2.post('/api/workbench/restore')).catch(() => null);
      V2.toast(t('Putting the machines back. This takes a minute.'));
      setTimeout(() => V2.reload(), 3000);
    };
  } });
})();
