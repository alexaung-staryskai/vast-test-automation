/* VAST Test Bench v2 core: router, API helper, side navigation, language, Advanced mode, toasts.
   Screens live in screens/*.js and register with V2.route(). All visible text goes through V2.t() so it can be
   translated: the English text is the key, i18n/<lang>.json maps it to the language. */
(function () {
  'use strict';
  const LANGS = [['en', 'English'], ['zh-CN', '简体中文'], ['zh-TW', '繁體中文'], ['id', 'Bahasa Indonesia'],
    ['th', 'ไทย'], ['vi', 'Tiếng Việt'], ['ko', '한국어'], ['ja', '日本語']];
  const routes = [];
  let dict = {}, timers = [], cleanups = [], current = null;
  const V2 = window.V2 = { LANGS, site: null, sites: null, plansCount: null };

  /* ---------- text ---------- */
  V2.lang = localStorage.getItem('vtb.lang') || 'en';
  V2.t = function (s, ...args) {
    if (window.__tMiss && V2.lang !== 'en' && typeof s === 'string' && !(s in dict)) window.__tMiss.add(s);
    let out = (V2.lang !== 'en' && dict[s]) || s;
    args.forEach((a, i) => { out = out.split('{' + i + '}').join(a); });
    return out;
  };
  /* Counts: V2.plural(n, '{0} goal', '{0} goals', ...more) picks the form for n (both forms are keys of V2.t), {0} is n,
     {1}... are the extra values. Most of the 8 languages use one form; the language files can give both keys the same text. */
  V2.plural = (n, one, many, ...more) => V2.t(+n === 1 ? one : many, n, ...more);
  const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  V2.esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC[c]);
  /* html`...${x}...` escapes every value; wrap trusted markup with V2.raw(). Arrays are joined. */
  function Raw(s) { this.s = s; }
  V2.raw = (s) => new Raw(s);
  const val = (v) => v instanceof Raw ? v.s : Array.isArray(v) ? v.map(val).join('') : V2.esc(v);
  V2.html = (strings, ...vals) => new Raw(strings.reduce((a, s, i) => a + s + (i < vals.length ? val(vals[i]) : ''), ''));
  V2.set = (el, content) => { el.innerHTML = content instanceof Raw ? content.s : V2.esc(content); return el; };
  V2.$ = (sel, root) => (root || document).querySelector(sel);
  V2.$$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  async function loadLang(code) {
    V2.lang = LANGS.some((l) => l[0] === code) ? code : 'en';
    localStorage.setItem('vtb.lang', V2.lang);
    document.documentElement.lang = V2.lang;
    dict = {};
    if (V2.lang !== 'en') {
      try { const r = await fetch('/static/v2/i18n/' + V2.lang + '.json', { cache: 'no-cache' }); if (r.ok) dict = await r.json(); } catch (e) { /* English */ }
    }
  }

  /* ---------- formatting ---------- */
  /* dates and numbers follow the language picked in the side menu, not the browser's */
  V2.locale = () => { try { return Intl.DateTimeFormat.supportedLocalesOf([V2.lang]).length ? V2.lang : undefined; } catch (e) { return undefined; } };
  /* seconds, ms or an ISO time ("+0000" offsets too) -> Date, or null */
  V2.date = (ts) => {
    if (ts == null || ts === '') return null;
    const d = typeof ts === 'number' ? new Date(ts < 1e12 ? ts * 1000 : ts) : new Date(String(ts).replace(/([+-]\d\d)(\d\d)$/, '$1:$2'));
    return isNaN(d) ? null : d;
  };
  V2.fmt = {
    gbs: (v) => v == null ? '–' : (+v).toFixed(+v >= 100 ? 0 : 1) + ' GB/s',
    iops: (v) => v == null ? '–' : (+v >= 1e6 ? (v / 1e6).toFixed(2) + 'M' : +v >= 1e3 ? Math.round(v / 1e3) + 'k' : Math.round(v)) + ' IOPS',
    num: (v, d) => v == null ? '–' : (+v).toLocaleString(V2.locale(), { maximumFractionDigits: d == null ? 1 : d }),
    when: (ts) => { if (!ts) return '–'; const d = V2.date(ts); return d ? d.toLocaleString(V2.locale()) : String(ts); },
    day: (ts) => { const d = V2.date(ts); return d ? d.toLocaleDateString(V2.locale(), { day: 'numeric', month: 'short' }) : '–'; },
    mins: (m) => m == null ? '–' : m >= 60 ? V2.t('{0} h {1} min', Math.floor(m / 60), Math.round(m % 60)) : V2.t('{0} min', Math.round(m)),
    /* latency, given in microseconds (elbencho's unit): 850 µs, 1.48 ms, 1.20 s */
    lat: (us) => us == null ? '–' : +us < 1000 ? Math.round(us) + ' µs' : +us < 1e6 ? (us / 1000).toFixed(2) + ' ms' : (us / 1e6).toFixed(2) + ' s',
  };
  /* "average 1.48 ms · p99 3.81 ms" from {avg, p99, ...}, or '' */
  V2.latText = (l) => (l && l.avg != null ? V2.t('average {0} · p99 {1}', V2.fmt.lat(l.avg), V2.fmt.lat(l.p99)) : '');
  /* A goal's name built here, so it follows the language (the plan stores an English name). */
  const GOAL_NAMES = { read_tp: '{0} read throughput', write_tp: '{0} write throughput', read_iops: '{0} read IOPS', write_iops: '{0} write IOPS' };
  V2.goalName = (g) => (g && GOAL_NAMES[g.area] && g.protocol ? V2.t(GOAL_NAMES[g.area], V2.protoLabel(g.protocol)) : (g && g.name) || '');
  /* Round settings in words ("64 threads, queue depth 4, 1 MiB blocks") instead of "t=64 qd=4 b=1m". */
  V2.roundLabel = (label) => {
    const m = /t=(\d+)/.exec(label || ''), q = /qd=(\d+)/.exec(label || ''), b = /\bb=([\w.]+)/.exec(label || '');
    if (!m && !q && !b) return label || '';
    const out = [];
    if (m) out.push(V2.plural(+m[1], '{0} thread', '{0} threads'));
    if (q) out.push(V2.t('queue depth {0}', q[1]));
    if (b) out.push(V2.t('{0} blocks', b[1].replace(/^(\d+)([kmg])$/i, (_, n, u) => n + ' ' + ({ k: 'KiB', m: 'MiB', g: 'GiB' })[u.toLowerCase()])));
    return out.join(' · ');
  };
  V2.areaLabel = (a) => ({ read_tp: 'Read throughput', write_tp: 'Write throughput', read_iops: 'Read IOPS', write_iops: 'Write IOPS' })[a] || a;
  V2.protoLabel = (p) => ({ nfs3: 'NFSv3', nfs4: 'NFSv4.1', s3: 'S3' })[p] || p;
  /* Environment check rows come from the app in English. Fixed item names and the most common short
     details are translated here; longer advice keeps its English wording. */
  const CHK_ITEMS = ['Console', 'sudo', 'CPU', 'Memory', 'Data NIC', 'Connection', 'Cluster', 'VIP pool', 'View', 'S3 keys',
    'S3 bucket', 'Quota', 'QoS', "Clients' network", 'Cluster front-end network', 'Read dataset', 'S3 upload part size', 'Duplicates', 'Check',
    'elbencho versions'];
  V2.chkItem = (it) => {
    if (!it) return it;
    if (CHK_ITEMS.includes(it)) return V2.t(it);
    let m;
    if ((m = /^Port (\d+)$/.exec(it))) return V2.t('Port {0}', m[1]);
    if ((m = /^VIP (.+)$/.exec(it))) return V2.t('Address {0}', m[1]);
    if ((m = /^(.+) path$/.exec(it))) return V2.t('{0} mount point', m[1]);
    if ((m = /^(.+) mount$/.exec(it))) return V2.t('{0} mount', m[1]);
    if ((m = /^(.+) on the view$/.exec(it))) return V2.t('{0} on the view', m[1]);
    if ((m = /^(.+): expected$/.exec(it))) return V2.t('{0}: expected', V2.t(m[1]));
    if ((m = /^(.+) target$/.exec(it))) return V2.t('Goal for {0}', V2.t(m[1]));
    return it;
  };
  const CHK_DETAILS = ['works', 'free', 'no hard limit', 'no QoS policy on the view', 'not connected - connect it on Get ready › Machines',
    'not installed - Get ready › Machines › Missing packages › Install'];
  V2.chkDetail = (d) => {
    if (!d) return d;
    if (CHK_DETAILS.includes(d)) return V2.t(d);
    let m;
    if ((m = /^(\S+) reachable$/.exec(d))) return V2.t('{0} reachable', m[1]);
    if ((m = /^(\S+) not reachable$/.exec(d))) return V2.t('{0} not reachable', m[1]);
    if ((m = /^(\S+) \(empty folder\)$/.exec(d))) return V2.t('{0} (empty folder)', m[1]);
    if ((m = /^(\S+) \(will be created\)$/.exec(d))) return V2.t('{0} (will be created)', m[1]);
    return d;
  };
  V2.unit = (a) => /iops/.test(a) ? 'IOPS' : 'GB/s';
  V2.value = (a, v) => /iops/.test(a) ? V2.fmt.iops(v) : V2.fmt.gbs(v);

  /* ---------- error text ---------- */
  /* Raw API or system errors ("GET /views/10/ failed (404)") are not for newcomers: with Advanced mode off they are
     replaced by a plain sentence with the next step; the raw text stays for Advanced mode. */
  const RAW_ERR = /\b(GET|POST|PUT|PATCH|DELETE) \/|failed \(\d{3}\)|\bHTTP\s?\d{3}\b|Traceback|Errno|Exception\b|status code \d{3}|ECONNREFUSED|Max retries|HTTPSConnectionPool|object has no attribute/;
  V2.isRawError = (m) => RAW_ERR.test(String(m || ''));
  V2.plainError = function (m) {
    const s = String(m || '');
    if (!V2.isRawError(s)) return s;
    if (/\/views\/[^ ]*\s+failed \(404\)/.test(s)) return V2.t('The test area is missing on the cluster. Set it up again in Test area.');
    if (/\/(vippools|tenants|qospolicies|users|groups)\/[^ ]*\s+failed \(404\)/.test(s)) return V2.t('Part of the test area is missing on the cluster. Set it up again in Test area.');
    if (/\((401|403)\)|\b(401|403)\b/.test(s)) return V2.t('The cluster refused the login. Check the user name and password in Cluster connection.');
    if (/timed? ?out|ECONNREFUSED|Max retries|HTTPSConnectionPool|Connection (refused|reset)|Name or service not known/i.test(s)) return V2.t('The cluster did not answer. Check its address and the network in Cluster connection, then try again.');
    return V2.t('The cluster or a machine gave an unexpected answer. Try again; if it happens again, look in Logs or turn on Advanced mode to see the details.');
  };
  /* Error text as markup: the plain sentence, and the raw text in a details block shown only in Advanced mode. */
  V2.errorHtml = function (m) {
    const s = String(m || '');
    if (!V2.isRawError(s)) return V2.html`${s}`;
    return V2.html`${V2.plainError(s)}<details class="adv-only small"><summary>${V2.t('Technical details')}</summary><span class="mono">${s}</span></details>`;
  };

  /* ---------- API ---------- */
  V2.api = async function (method, path, body, opts) {
    const init = { method, headers: {} };
    if (body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(body); }
    const r = await fetch(path, init);
    const text = await r.text();
    let data = null; try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!r.ok) {
      let msg = data && data.detail !== undefined ? data.detail : data || r.statusText;
      if (typeof msg !== 'string') msg = Array.isArray(msg) ? msg.map((m) => m.msg || JSON.stringify(m)).join('; ') : JSON.stringify(msg);
      const raw = msg;
      if (!V2.adv && V2.isRawError(msg)) msg = V2.plainError(msg);
      const err = new Error(msg); err.status = r.status; err.data = data; err.raw = raw;
      if (!(opts && opts.quiet)) V2.toast(msg, 'bad');
      throw err;
    }
    return data;
  };
  V2.get = (p, o) => V2.api('GET', p, undefined, o);
  V2.post = (p, b, o) => V2.api('POST', p, b === undefined ? {} : b, o);
  V2.put = (p, b, o) => V2.api('PUT', p, b, o);
  V2.del = (p, b, o) => V2.api('DELETE', p, b, o);

  /* ---------- feedback ---------- */
  V2.toast = function (msg, kind) {
    const box = document.getElementById('toasts');
    const el = document.createElement('div');
    el.className = 'toast ' + (kind || ''); el.setAttribute('role', kind === 'bad' ? 'alert' : 'status');
    el.textContent = msg; box.appendChild(el);
    setTimeout(() => el.remove(), kind === 'bad' ? 9000 : 4500);
  };
  /* V2.ask({title, body, ok, danger, input}) → Promise<boolean | string> */
  V2.ask = function (o) {
    return new Promise((resolve) => {
      const d = document.createElement('dialog');
      V2.set(d, V2.html`<h2>${o.title}</h2>${o.body ? V2.html`<p class="lead">${o.body}</p>` : ''}
        ${o.input ? V2.html`<label class="fld" style="margin:12px 0">${o.input}<input class="in" id="askin" autocomplete="off"></label>` : ''}
        <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:16px">
        <button class="btn" value="no">${o.cancel || V2.t('Cancel')}</button><button class="${o.danger ? 'danger' : 'pri'}" value="yes">${o.ok || V2.t('OK')}</button></div>`);
      document.body.appendChild(d);
      const done = (v) => { d.close(); d.remove(); resolve(v); };
      d.addEventListener('cancel', () => done(false));
      d.querySelector('[value=no]').onclick = () => done(false);
      d.querySelector('[value=yes]').onclick = () => done(o.input ? (V2.$('#askin', d).value || '') : true);
      d.showModal();
      if (o.input) V2.$('#askin', d).focus();
    });
  };
  /* V2.dialog(title, body) → the open <dialog>; d.done() closes and removes it. Esc closes it too. */
  V2.dialog = function (title, body, o) {
    const d = document.createElement('dialog');
    if (o && o.wide) d.style.maxWidth = 'min(860px, 96vw)';
    V2.set(d, V2.html`<div style="display:flex;align-items:center;gap:10px"><h2 style="flex:1">${title}</h2>
      <button class="btn sm" type="button" data-close aria-label="${V2.t('Close')}">${V2.t('Close')}</button></div>${body}`);
    document.body.appendChild(d);
    d.done = () => { if (d.open) d.close(); d.remove(); if (o && o.onclose) o.onclose(); };
    d.addEventListener('cancel', (e) => { e.preventDefault(); d.done(); });
    d.querySelector('[data-close]').onclick = () => d.done();
    d.showModal();
    return d;
  };
  /* ---------- help ---------- */
  V2.MANUAL_URL = 'https://github.com/alexaung-staryskai/vast-test-automation/blob/version-2/docs/v2/manual.md';
  const GLOSSARY = [
    ['Goal', 'One thing to measure, for example NFSv3 read throughput, with a target (at least this much) and the minutes it may take.'],
    ['Round', 'One short test with one set of settings (threads, queue depth, block size). The tuner runs rounds one after another and keeps the settings that do best.'],
    ['Steady figure', 'The middle (median) of the rounds that used the best settings. It goes in the report because it is fairer than the single best round. It needs at least 2 such rounds; with 1 round the figure is not confirmed yet.'],
    ['Spread', 'How much the rounds with the best settings differed, from the lowest to the highest, in percent. Up to 5% means the figure is repeatable.'],
    ['Machine', 'A test client: a Linux machine that mounts the cluster and runs the test tool.'],
    ['Coordinator', 'The first machine ticked in a plan. It sends the commands to the other machines and adds up their results.'],
    ['Connections per mount (nconnect)', 'How many TCP connections each machine opens for one NFS mount. More connections can carry more data.'],
    ['QoS', 'A speed limit the cluster can set on the test area. When the result is close to this limit, the limit and not the cluster held it back.'],
    ['Address pool (VIP pool)', 'The range of virtual IP addresses the cluster answers on for the test area. The machines mount the cluster through these addresses.'],
  ];
  V2.glossary = function () {
    const d = document.createElement('dialog');
    d.setAttribute('aria-labelledby', 'glossH');
    V2.set(d, V2.html`<h2 id="glossH">${V2.t('Words used in the app')}</h2>
      <dl class="gloss">${GLOSSARY.map(([w, x]) => V2.html`<dt>${V2.t(w)}</dt><dd>${V2.t(x)}</dd>`)}</dl>
      <p class="small"><a href="${V2.MANUAL_URL}" target="_blank" rel="noopener noreferrer">${V2.t('Open the manual')}</a></p>
      <div style="display:flex;justify-content:flex-end;margin-top:12px"><button class="btn" value="close">${V2.t('Close')}</button></div>`);
    document.body.appendChild(d);
    const done = () => { d.close(); d.remove(); };
    d.addEventListener('cancel', done);
    d.querySelector('[value=close]').onclick = done;
    d.showModal();
    d.querySelector('[value=close]').focus();
  };
  /* a small button that opens the glossary; any element with data-glossary does */
  V2.glossaryButton = () => V2.html`<button type="button" class="btn sm" data-glossary>${V2.t('What do these words mean?')}</button>`;
  document.addEventListener('click', (e) => { const g = e.target.closest && e.target.closest('[data-glossary]'); if (g) { e.preventDefault(); V2.glossary(); } });

  /* Repeating work that stops when the screen changes, or when fn returns false. */
  V2.every = function (ms, fn) { let stop = false; const tick = async () => { if (stop) return; try { if (await fn() === false) stop = true; } catch (e) { /* keep going */ } if (!stop) timers.push(setTimeout(tick, ms)); }; tick(); cleanups.push(() => { stop = true; }); };
  V2.onLeave = (fn) => cleanups.push(fn);

  /* ---------- Advanced mode ---------- */
  V2.adv = localStorage.getItem('vtb.adv') === '1';
  function applyAdv() { document.body.classList.toggle('adv', V2.adv); }

  /* ---------- routes ---------- */
  /* V2.route('/site/plan/:id', {nav:'plans', site:true, render: async (main, params) => {...}}) */
  V2.route = function (pattern, def) {
    const keys = []; const re = new RegExp('^' + pattern.replace(/:(\w+)/g, (_, k) => { keys.push(k); return '([^/]+)'; }) + '$');
    routes.push(Object.assign({ pattern, re, keys }, def));
  };
  V2.go = (path) => { if (location.hash === '#' + path) render(); else location.hash = '#' + path; };
  V2.reload = () => render();
  function match(path) {
    for (const r of routes) { const m = path.match(r.re); if (m) { const p = {}; r.keys.forEach((k, i) => { p[k] = decodeURIComponent(m[i + 1]); }); return [r, p]; } }
    return [null, {}];
  }

  V2.refreshSite = async function () {
    try { const s = await V2.get('/api/sites', { quiet: true }); V2.sites = s; V2.site = s.current || null; } catch (e) { V2.site = null; }
    try { V2.version = await V2.get('/api/version', { quiet: true }); } catch (e) { /* the nav shows no version */ }
    try { const p = V2.site ? await V2.get('/api/v2/plans', { quiet: true }) : null; V2.plansCount = p ? p.plans.length : null; V2.planRunning = p ? p.running : null; } catch (e) { V2.plansCount = null; }
    return V2.site;
  };

  const SITE_NAV = [['Overview', '/site', 'overview'], ['#Get ready'], ['Cluster connection', '/site/cluster', 'cluster'], ['Test area', '/site/test-area', 'test-area'],
    ['Machines', '/site/machines', 'machines'], ['Network and mounts', '/site/network', 'network'], ['#Test'], ['Test plans', '/site/plans', 'plans'],
    ['Results', '/site/results', 'results'], ['Reports', '/site/report', 'report'], ['#Look after'], ['Logs', '/site/logs', 'logs'],
    ['Consoles', '/site/consoles', 'consoles', 'adv'], ['Site settings', '/site/settings/access', 'settings'], ['Clean up', '/site/cleanup', 'cleanup']];
  const APP_NAV = [['All sites', '/', 'home'], ['New site', '/new-site', 'new-site'], ['Plan templates', '/templates', 'templates'],
    ['Recycle bin', '/recycle', 'recycle'], ['App settings', '/settings', 'app-settings']];

  function navHtml(route) {
    const t = V2.t, siteMode = route && route.site && V2.site;
    const items = siteMode ? SITE_NAV : APP_NAV;
    const out = [];
    const ver = V2.version || {};
    if (ver.running) out.push(`<div class="navver" id="navver" title="${V2.esc(t('The version of the app that is running'))}">${V2.esc(t('Version {0}', ver.running))}${ver.on_disk && ver.on_disk !== ver.running ? `<span class="pill warn">${V2.esc(t('{0} is downloaded: restart the app to use it', ver.on_disk))}</span>` : ''}</div>`);
    if (siteMode) {
      out.push(V2.html`<a class="nv" href="#/" style="color:var(--muted);font-size:13px">‹ ${t('All sites')}</a>
        <button class="sitebtn" id="sitebtn" title="${t('Switch to another site')}"><b>${V2.site.name} ▾</b><span>${V2.site.description || V2.site.vms || ''}</span></button>`.s);
    } else {
      out.push(`<div class="brand"><svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><rect x="1" y="1" width="24" height="24" rx="7" fill="#FB923C"/><path d="M7 17l4-8 4 6 4-4" fill="none" stroke="#1A0E04" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg><span>VAST Test Bench</span></div>`);
    }
    for (const it of items) {
      if (it[0][0] === '#') { out.push(`<div class="ng">${V2.esc(t(it[0].slice(1)))}</div>`); continue; }
      const [label, href, key, extra] = it;
      let tail = '';
      if (key === 'plans' && V2.plansCount != null) tail = `<span class="tail">${V2.plansCount}</span>`;
      if (extra === 'adv') tail = `<span class="tail badge">${V2.esc(t('advanced'))}</span>`;
      const cur = route && route.nav === key ? ' aria-current="page"' : '';
      out.push(`<a class="nv${extra === 'adv' ? ' adv-only' : ''}" href="#${href}"${cur}>${V2.esc(t(label))}${tail}</a>`);
    }
    if (!siteMode && V2.site) {
      out.push(`<div class="ng">${V2.esc(t('Open site'))}</div>`);
      out.push(V2.html`<a class="nv" href="#/site"><span class="dot ok"></span>${V2.site.name}</a>`.s);
    }
    out.push(`<div class="sidefoot">
      <button class="switch" role="switch" id="advsw" aria-checked="${V2.adv}"><span style="flex:1">${V2.esc(t('Advanced mode'))}<small>${V2.esc(t('consoles, commands, raw settings'))}</small></span><span class="knob"></span></button>
      ${siteMode ? `<a class="nv" href="#/settings" style="padding:6px 0">${V2.esc(t('App settings'))}</a>` : ''}
      <a class="nv" href="${V2.MANUAL_URL}" target="_blank" rel="noopener noreferrer" style="padding:6px 0">${V2.esc(t('Help'))}<span class="tail">${V2.esc(t('manual'))}</span></a>
      <button class="nv" data-glossary style="padding:6px 0">${V2.esc(t('Glossary'))}</button>
      <a class="nv adv-only" href="/classic" style="padding:6px 0">${V2.esc(t('Classic screens'))}</a>
      <label class="fld">${V2.esc(t('Language'))}<select class="in" id="langsel" aria-label="${V2.esc(t('Language'))}">${LANGS.map(([c, n]) => `<option value="${c}"${c === V2.lang ? ' selected' : ''}>${n}</option>`).join('')}</select></label>
    </div>`);
    return out.join('');
  }

  function wireNav() {
    const sw = V2.$('#advsw');
    sw.onclick = () => { V2.adv = !V2.adv; localStorage.setItem('vtb.adv', V2.adv ? '1' : '0'); sw.setAttribute('aria-checked', V2.adv); applyAdv(); V2.toast(V2.adv ? V2.t('Advanced mode is on: consoles, commands and raw settings are shown.') : V2.t('Advanced mode is off.')); };
    V2.$('#langsel').onchange = async (e) => { await loadLang(e.target.value); render(); };
    const sb = V2.$('#sitebtn'); if (sb) sb.onclick = () => V2.go('/');
  }

  async function render() {
    timers.forEach(clearTimeout); timers = []; cleanups.forEach((f) => { try { f(); } catch (e) { /* ignore */ } }); cleanups = [];
    const path = (location.hash || '#/').slice(1) || '/';
    if (path === 'main') { history.replaceState(null, '', lastPath ? '#' + lastPath : '#/'); focusMain(); return; }
    lastPath = path;
    let [route, params] = match(path);
    await V2.refreshSite();
    V2.pollActivity();
    if (route && route.site && !V2.site) { V2.toast(V2.t('Open a site first.')); route = null; location.hash = '#/'; return; }
    if (!route) [route, params] = match('/');
    current = route;
    const nav = V2.$('nav.side'); nav.innerHTML = navHtml(route); wireNav(); drawActivity();
    nav.setAttribute('aria-label', V2.t('Main'));
    const skip = V2.$('a.skip'); if (skip) skip.textContent = V2.t('Skip to content');
    const main = V2.$('main');
    main.innerHTML = ''; main.scrollTop = 0; window.scrollTo(0, 0);
    document.title = (route && route.title ? V2.t(route.title) + ' · ' : '') + 'VAST Test Bench';
    if (!route) { V2.set(main, V2.html`<div class="empty">${V2.t('This screen is not built yet.')} <a href="/classic">${V2.t('Use the classic screens')}</a></div>`); return; }
    try { await route.render(main, params); } catch (e) {
      console.error(e);
      V2.set(main, V2.html`<div class="tile"><h2>${V2.t('Something went wrong on this screen')}</h2><p class="lead">${e.message || e}</p><p><a href="/classic">${V2.t('Use the classic screens')}</a></p></div>`);
    }
    main.focus({ preventScroll: true });
  }
  /* Page header used by every screen. */
  V2.header = function (o) {
    return V2.html`<div class="head"><div>${o.crumb ? V2.html`<div class="crumb">${o.crumb}</div>` : ''}<h1>${o.title}</h1>${o.lead ? V2.html`<div class="lead">${o.lead}</div>` : ''}</div>
      ${o.actions ? V2.html`<div class="acts">${o.actions}</div>` : ''}</div>`;
  };
  V2.crumb = (...parts) => V2.html`<a href="#/site">${V2.site ? V2.site.name : ''}</a>${parts.map((p) => V2.html` / ${p}`)}`;

  /* What is running on this site (a plan, a check, vperfcheck, a command), shown at the top of the menu on every
     screen with a link back to it. Tests run on the server, so they go on when the page is reloaded or left. */
  V2.activity = [];
  function drawActivity() {
    const nav = V2.$('nav.side'); if (!nav) return;
    let box = V2.$('#activity', nav);
    if (!box) { box = document.createElement('div'); box.id = 'activity'; box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite'); const first = nav.querySelector('.nv, .ng'); nav.insertBefore(box, first ? first.nextSibling : nav.firstChild); }
    const items = V2.site ? V2.activity : [];
    const cur = (location.hash || '').split('?')[0];
    box.hidden = !items.length;
    V2.set(box, V2.html`${items.slice(0, 3).map((x) => V2.html`<a class="act-now" href="${x.href}" ${cur === x.href ? V2.raw('aria-current="true"') : ''}><span class="dot run"></span><span><b>${V2.t(x.what)}</b><span>${x.kind === 'plan' ? x.label : V2.t(x.label)}</span></span></a>`)}`);
  }
  V2.pollActivity = async function () {
    if (!V2.site) { V2.activity = []; drawActivity(); return; }
    try { const a = await V2.get('/api/activity', { quiet: true }); V2.activity = (a && a.items) || []; } catch (e) { /* keep the last answer */ }
    drawActivity();
  };
  setInterval(() => { if (!document.hidden) V2.pollActivity(); }, 4000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) V2.pollActivity(); });

  let lastPath = null;
  /* "Skip to content" moves the keyboard focus to the screen without changing the route */
  function focusMain() { const m = V2.$('main'); if (m) m.focus(); }
  document.addEventListener('click', (e) => { const a = e.target.closest && e.target.closest('a.skip'); if (a) { e.preventDefault(); focusMain(); } });
  window.addEventListener('hashchange', render);
  window.addEventListener('DOMContentLoaded', async () => { applyAdv(); await loadLang(V2.lang); render(); });
})();
