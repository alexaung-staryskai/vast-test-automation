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
    let out = (V2.lang !== 'en' && dict[s]) || s;
    args.forEach((a, i) => { out = out.split('{' + i + '}').join(a); });
    return out;
  };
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
  V2.fmt = {
    gbs: (v) => v == null ? '–' : (+v).toFixed(+v >= 100 ? 0 : 1) + ' GB/s',
    iops: (v) => v == null ? '–' : (+v >= 1e6 ? (v / 1e6).toFixed(2) + 'M' : +v >= 1e3 ? Math.round(v / 1e3) + 'k' : Math.round(v)) + ' IOPS',
    num: (v, d) => v == null ? '–' : (+v).toLocaleString(undefined, { maximumFractionDigits: d == null ? 1 : d }),
    when: (ts) => { if (!ts) return '–'; const d = new Date(typeof ts === 'number' && ts < 1e12 ? ts * 1000 : ts); return isNaN(d) ? String(ts) : d.toLocaleString(); },
    mins: (m) => m == null ? '–' : m >= 60 ? V2.t('{0} h {1} min', Math.floor(m / 60), Math.round(m % 60)) : V2.t('{0} min', Math.round(m)),
  };
  V2.areaLabel = (a) => ({ read_tp: 'Read throughput', write_tp: 'Write throughput', read_iops: 'Read IOPS', write_iops: 'Write IOPS' })[a] || a;
  V2.protoLabel = (p) => ({ nfs3: 'NFSv3', nfs4: 'NFSv4.1', s3: 'S3' })[p] || p;
  V2.unit = (a) => /iops/.test(a) ? 'IOPS' : 'GB/s';
  V2.value = (a, v) => /iops/.test(a) ? V2.fmt.iops(v) : V2.fmt.gbs(v);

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
      const err = new Error(msg); err.status = r.status; err.data = data;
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
        <button class="btn" value="no">${V2.t('Cancel')}</button><button class="${o.danger ? 'danger' : 'pri'}" value="yes">${o.ok || V2.t('OK')}</button></div>`);
      document.body.appendChild(d);
      const done = (v) => { d.close(); d.remove(); resolve(v); };
      d.addEventListener('cancel', () => done(false));
      d.querySelector('[value=no]').onclick = () => done(false);
      d.querySelector('[value=yes]').onclick = () => done(o.input ? (V2.$('#askin', d).value || '') : true);
      d.showModal();
      if (o.input) V2.$('#askin', d).focus();
    });
  };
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
      if (extra === 'adv') tail = `<span class="tail">${V2.esc(t('advanced'))}</span>`;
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
    let [route, params] = match(path);
    await V2.refreshSite();
    if (route && route.site && !V2.site) { V2.toast(V2.t('Open a site first.')); route = null; location.hash = '#/'; return; }
    if (!route) [route, params] = match('/');
    current = route;
    const nav = V2.$('nav.side'); nav.innerHTML = navHtml(route); wireNav();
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

  window.addEventListener('hashchange', render);
  window.addEventListener('DOMContentLoaded', async () => { applyAdv(); await loadLang(V2.lang); render(); });
})();
