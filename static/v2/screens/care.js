/* VAST Test Bench v2 · "Look after" screens: Logs (/site/logs), Consoles (/site/consoles, Advanced mode) and
   Clean up (/site/cleanup). Also V2.teardown: the step-by-step removal of a site's test area from the cluster, used by
   Clean up and by the Recycle bin's "Check cluster for leftovers" (sites.js). */
(function () {
  'use strict';
  const t = V2.t, h = V2.html, raw = V2.raw;

  /* ---------- shared helpers (this file only) ---------- */
  const plural = V2.plural;
  const size = (b) => (b == null ? '–' : b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB' : b >= 1e3 ? Math.round(b / 1e3) + ' KB' : b + ' B');
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function busy(btn, label, fn) {
    const old = btn.innerHTML; btn.disabled = true; btn.textContent = label;
    try { return await fn(); } finally { if (btn.isConnected) { btn.disabled = false; btn.innerHTML = old; } }
  }
  function download(url, name) {
    const a = document.createElement('a'); a.href = url; a.download = name || ''; document.body.appendChild(a); a.click(); a.remove();
  }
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
    });
  }
  async function streamNdjson(url, body, onEvent) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) {
      const d = (await r.json().catch(() => ({}))).detail;
      throw new Error(typeof d === 'string' ? d : 'HTTP ' + r.status);
    }
    const rd = r.body.getReader(), dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await rd.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf('\n')) >= 0) { const ln = buf.slice(0, i).trim(); buf = buf.slice(i + 1); if (ln) await onEvent(JSON.parse(ln)); }
    }
    if (buf.trim()) await onEvent(JSON.parse(buf));
  }
  const logTime = (l) => (l.time ? new Date(l.time) : new Date(l.mtime * 1000));

  /* ================= /site/logs ================= */
  const KINDS = [['runs', 'Test runs'], ['setup', 'Setup'], ['machines', 'Machines'], ['consoles', 'Consoles'], ['reports', 'Reports'], ['deletions', 'Site deletions'], ['other', 'Other commands']];
  const MACHINE_GROUPS = /^(packages|precheck|client_info|ping|mount|unmount|readahead|drop_caches|vperfcheck_install|trust)/;
  function kindOf(l) {
    if (l.type === 'report') return 'reports';
    if (l.type === 'console') return 'consoles';
    if (l.type === 'provisioning') return 'setup';
    if (l.performance || /^(workbench|plan|fio|vperfcheck|elbencho)/.test(l.type)) return 'runs';
    if (MACHINE_GROUPS.test(l.type)) return 'machines';
    return 'other';
  }
  const statusTone = (s) => (s === 'done' || s === 'passed' || s === 'ok' ? 'ok' : s === 'failed' || s === 'error' ? 'bad' : s === 'running' ? 'run' : '');

  V2.route('/site/logs', { nav: 'logs', site: true, title: 'Logs', render: async (main) => {
    const site = V2.site;
    let data = { logs: [], archives: [], dir: '' }, dlog = { entries: [] };
    const f = { kind: '', status: '', period: 'all', q: '' };
    async function load() {
      [data, dlog] = await Promise.all([V2.get('/api/logs'), V2.get('/api/sites/delete-log', { quiet: true }).catch(() => ({ entries: [] }))]);
    }
    await load();

    V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Look after')), title: t('Logs'),
      lead: t('Everything the app did on this site. Pick a log on the left to read its commands and output on the right.'),
      actions: h`<button class="btn" id="savezip">${t('Save a copy (zip)')}</button><button class="btn" id="arch">${t('Archive logs…')}</button><button class="danger" id="purge">${t('Delete logs…')}</button>` })}
      <section class="tile" aria-label="${t('Filters')}"><div class="tabs">
        <label class="fld">${t('Kind')}<select class="in" id="fk"><option value="">${t('All kinds')}</option>${KINDS.map(([k, l]) => h`<option value="${k}">${t(l)}</option>`)}</select></label>
        <label class="fld">${t('Status')}<select class="in" id="fs"><option value="">${t('Any status')}</option><option value="bad">${t('Problems only')}</option><option value="ok">${t('Done')}</option></select></label>
        <label class="fld">${t('When')}<select class="in" id="fp"><option value="all">${t('All')}</option><option value="7">${t('Last 7 days')}</option><option value="1">${t('Today')}</option></select></label>
        <label class="fld" style="flex:1 1 220px">${t('Search')}<input class="in" id="fq" type="search" placeholder="${t('Machine, test or file name')}"></label>
        <button class="btn sm" id="refresh" style="align-self:flex-end">${t('Refresh')}</button></div>
        <p class="small muted" id="loginfo" style="margin-bottom:0"></p></section>
      <section class="tile logs2" id="logpanes" aria-label="${t('Logs')}">
        <div class="lg-list" id="loglist" role="listbox" tabindex="0" aria-label="${t('Log list: use the up and down arrow keys to move')}"></div>
        <div class="lg-read" id="logread"></div></section>
      <section class="tile" id="cmdlog" aria-labelledby="clH"><h2 class="h" id="clH">${t('Every command on the machines')}</h2>
        <p class="small muted">${t('Each command the app or a person ran on a machine: when, on which machine, who or what started it, the exit code, how long it took and its output. Lines typed at a password prompt are not shown.')}</p>
        <div class="tabs"><label class="fld">${t('Machine')}<select class="in" id="clm"><option value="">${t('All machines')}</option></select></label>
          <label class="fld" style="flex:1 1 220px">${t('Search')}<input class="in" id="clq" type="search" placeholder="${t('Command or who started it')}"></label>
          <label class="fld"><span><input type="checkbox" id="clbad"> ${t('Failed only')}</span></label>
          <button class="btn sm" id="clref" style="align-self:flex-end">${t('Refresh')}</button></div>
        <div id="clrows" style="margin-top:10px"></div></section>
      <section class="tile" aria-labelledby="arH"><h2 class="h" id="arH">${t('Archives')}</h2><div id="archives"></div>
        <p class="small muted" style="margin-bottom:0">${t('Archive logs zips the logs into the archive folder and takes them out of this list. Delete logs keeps test results unless you tick them.')} ${t('Logs that a test plan run uses are always kept, so Results can show every phase.')}</p></section>`);

    const rows = () => {
      const now = Date.now();
      const items = data.logs.map((l) => ({ src: 'log', l, kind: kindOf(l), time: logTime(l), status: l.status || '', text: l.label, who: (l.clients || []).filter(Boolean).join(', '), id: l.id }));
      (dlog.entries || []).filter((e) => e.site === site.name).forEach((e, i) => items.push({ src: 'del', e, kind: 'deletions', time: new Date(e.time), id: 'del' + i,
        status: V2.deleteLogTone ? (V2.deleteLogTone(e) === 'bad' ? 'failed' : V2.deleteLogTone(e) === 'ok' ? 'done' : '') : '', text: V2.deleteLogText ? V2.deleteLogText(e) : e.action, who: e.vms || '' }));
      items.sort((a, b) => b.time - a.time);
      const q = f.q.trim().toLowerCase();
      return items.filter((r) => (!f.kind || r.kind === f.kind)
        && (!f.status || statusTone(r.status) === f.status)
        && (f.period === 'all' || (f.period === '1' ? r.time.toDateString() === new Date().toDateString() : now - r.time < 7 * 864e5))
        && (!q || [r.text, r.who, r.id].join(' ').toLowerCase().includes(q)));
    };
    const kindLabel = (k) => t((KINDS.find((x) => x[0] === k) || ['', k])[1]);
    const failed = (r) => statusTone(r.status) === 'bad';
    const optId = (id) => 'lg-' + String(id).replace(/[^\w-]/g, '_');
    let list = [], sel = null;
    const rd = { id: null, file: null, text: '', secs: [], q: '', hit: -1, wrap: true, token: 0 };
    function draw() {
      list = rows();
      const total = data.logs.reduce((a, l) => a + l.size, 0);
      V2.set(V2.$('#loginfo', main), h`${plural(data.logs.length, '{0} log', '{0} logs')} · ${size(total)} · ${t('kept in')} <span class="mono">${data.dir}</span>${list.length !== data.logs.length ? ' · ' + t('showing {0}', list.length) : ''}`);
      if (!list.some((r) => r.id === sel)) sel = list.length ? list[0].id : null;     // the newest is picked first
      const lb = V2.$('#loglist', main);
      V2.set(lb, list.length ? h`${list.slice(0, 300).map((r) => h`<div class="lg-item${failed(r) ? ' bad' : ''}" role="option" id="${optId(r.id)}" data-row="${r.id}" aria-selected="${r.id === sel}">
          <div class="lg-l1"><span class="small mono">${isNaN(r.time) ? '–' : r.time.toLocaleString(V2.locale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</span>
            <span class="small muted">${kindLabel(r.kind)}</span><span style="flex:1"></span>${r.status ? h`<span class="pill ${statusTone(r.status)}">${t(r.status)}</span>` : ''}</div>
          <div class="lg-l2">${failed(r) ? h`<span class="dot bad" aria-label="${t('failed')}"></span> ` : ''}${r.text}</div>
          ${r.who ? h`<div class="small muted lg-l3">${r.who}</div>` : ''}</div>`)}
          ${list.length > 300 ? h`<p class="small muted" style="padding:8px">${t('Showing the newest 300. Use the filters to find older lines.')}</p>` : ''}`
        : h`<div class="empty">${data.logs.length ? t('No log lines match these filters.') : t('No logs yet. Runs, setup steps and console commands write their logs here.')}</div>`);
      if (sel) lb.setAttribute('aria-activedescendant', optId(sel)); else lb.removeAttribute('aria-activedescendant');
      if (sel !== rd.id) openRead(sel, null); else if (!sel) V2.set(V2.$('#logread', main), '');
      V2.set(V2.$('#archives', main), data.archives.length ? h`<table><thead><tr><th>${t('File')}</th><th>${t('Made')}</th><th>${t('Size')}</th><th></th></tr></thead><tbody>
        ${data.archives.map((a) => h`<tr><td class="mono">${a.name}</td><td>${V2.fmt.when(a.mtime)}</td><td>${size(a.size)}</td>
          <td><a class="btn sm" href="/api/logs/archives/${encodeURIComponent(a.name)}" download>${t('Download')}</a></td></tr>`)}</tbody></table>`
        : h`<p class="muted">${t('No archives yet.')}</p>`);
    }
    function pick(id, o) {
      if (!id) return;
      sel = id;
      V2.$$('#loglist [role=option]', main).forEach((e) => e.setAttribute('aria-selected', String(e.dataset.row === id)));
      const lb = V2.$('#loglist', main); lb.setAttribute('aria-activedescendant', optId(id));
      const el = V2.$('#' + optId(id), main); if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
      if (o && o.read) V2.$('#logpanes', main).classList.add('reading');
      openRead(id, null);
    }
    /* a .txt log split into its parts: the summary, then one part per machine ("CLIENT name (host)  status=…") */
    function splitTxt(text) {
      const lines = text.split('\n'); const secs = [{ name: t('Summary'), status: '', lines: [] }];
      for (let i = 0; i < lines.length; i++) {
        const m = /^CLIENT (\S+) \(([^)]*)\)\s+status=(\S+)/.exec(lines[i]);
        if (m) {
          const prev = secs[secs.length - 1]; if (prev.lines.length && /^=+$/.test(prev.lines[prev.lines.length - 1])) prev.lines.pop();
          secs.push({ name: m[1], host: m[2], status: m[3], lines: [] });
          if (/^=+$/.test(lines[i + 1] || '')) i++;
          continue;
        }
        secs[secs.length - 1].lines.push(lines[i]);
      }
      secs.forEach((s) => { while (s.lines.length && !s.lines[s.lines.length - 1].trim()) s.lines.pop(); });
      return secs.filter((s, i) => i > 0 || s.lines.some((x) => x.trim()));
    }
    /* the first command that did not end well: the "[n] $ …" line above an "exit=" that is not 0 */
    function errLines(lines) {
      const out = new Set();
      lines.forEach((l, i) => { const m = /^\s*exit=(-?\d+)/.exec(l); if (m && +m[1] !== 0) { out.add(i); for (let k = i - 1; k >= 0 && k >= i - 3; k--) if (/^\[\d+\] \$ /.test(lines[k])) { out.add(k); break; } } });
      return out;
    }
    function lineHtml(line, q) {
      if (!q) return V2.esc(line);
      const lo = line.toLowerCase(), ql = q.toLowerCase(); let out = '', i = 0, j;
      while ((j = lo.indexOf(ql, i)) >= 0) { out += V2.esc(line.slice(i, j)) + '<mark class="lg-hit">' + V2.esc(line.slice(j, j + q.length)) + '</mark>'; i = j + q.length; }
      return out + V2.esc(line.slice(i));
    }
    function body() {
      const q = rd.q.trim();
      if (!rd.secs.length) return '';
      return h`${rd.secs.length > 1 ? h`<div class="lg-jump small"><span class="muted">${t('Go to')}</span>${rd.secs.map((s, i) => h`<button type="button" class="btn sm" data-jump="${i}">${s.status ? h`<span class="dot ${statusTone(s.status) === 'bad' || s.status === 'fail' ? 'bad' : s.status === 'ok' ? 'ok' : ''}"></span>` : ''}${s.name}</button>`)}</div>` : ''}
        ${rd.secs.map((s, i) => { const bad = errLines(s.lines);
          const pre = s.lines.map((l, k) => bad.has(k) ? '<mark class="lg-err"' + (k === Math.min(...bad) ? ' data-err="1"' : '') + '>' + lineHtml(l, q) + '</mark>' : lineHtml(l, q)).join('\n');
          return h`<section class="lg-sec" id="lgsec${i}">${rd.secs.length > 1 ? h`<h3 class="lg-sh"><b>${s.name}</b>${s.host ? h` <span class="muted small mono">${s.host}</span>` : ''}${s.status ? h` <span class="pill ${s.status === 'ok' ? 'ok' : s.status === 'fail' || s.status === 'failed' ? 'bad' : 'warn'}">${t(s.status)}</span>` : ''}${bad.size ? h` <span class="pill bad">${t('a command failed')}</span>` : ''}</h3>` : ''}
            <pre class="lg-pre">${raw(pre)}</pre></section>`; })}`;
    }
    function drawBody(scrollErr) {
      const b = V2.$('#lgbody', main); if (!b) return;
      V2.set(b, body());
      const hits = V2.$$('mark.lg-hit', b);
      const cnt = V2.$('#lgcount', main);
      if (cnt) cnt.textContent = rd.q.trim() ? V2.plural(hits.length, '{0} match', '{0} matches') : '';
      if (rd.hit >= hits.length) rd.hit = hits.length ? 0 : -1;
      if (rd.hit >= 0 && hits[rd.hit]) { hits[rd.hit].classList.add('cur'); hits[rd.hit].scrollIntoView && hits[rd.hit].scrollIntoView({ block: 'center' }); }
      else if (scrollErr) { const e = V2.$('[data-err]', b); if (e && e.scrollIntoView) e.scrollIntoView({ block: 'center' }); }
    }
    async function openRead(id, name) {
      const box = V2.$('#logread', main); if (!box) return;
      const r = list.find((x) => x.id === id);
      rd.id = id; rd.hit = -1; const token = ++rd.token;
      if (!r) { V2.set(box, h`<div class="empty">${t('Pick a log on the left.')}</div>`); return; }
      const back = h`<button type="button" class="btn sm lg-back" data-back>${t('Back to the list')}</button>`;
      const head = h`<div class="lg-head">${back}<div style="flex:1;min-width:200px"><b>${r.text}</b><div class="small muted">${isNaN(r.time) ? '' : r.time.toLocaleString(V2.locale())} · ${kindLabel(r.kind)}${r.who ? ' · ' + r.who : ''}</div></div>${r.status ? h`<span class="pill ${statusTone(r.status)}">${t(r.status)}</span>` : ''}</div>`;
      if (r.src !== 'log') {
        rd.text = r.text; rd.secs = [{ name: '', status: '', lines: [r.text, r.who ? t('Cluster: {0}', r.who) : ''].filter(Boolean) }];
        V2.set(box, h`${head}<div id="lgbody"></div>`); drawBody(); return;
      }
      const l = r.l;
      const pref = ['txt', 'md', 'json', 'csv', 'pptx', 'docx'];
      const files = l.files.slice().sort((a, b) => pref.indexOf(a.name.split('.').pop()) - pref.indexOf(b.name.split('.').pop()));
      const file = files.find((x) => x.name === name) || files[0];
      rd.file = file ? file.name : null;
      if (!file) { V2.set(box, h`${head}<p class="muted">${t('This log has no file to show.')}</p>`); return; }
      const ext = file.name.split('.').pop();
      V2.set(box, h`${head}
        <div class="lg-tools">${files.length > 1 ? h`<span class="tabs" role="group" aria-label="${t('File')}">${files.map((x) => h`<button type="button" class="btn sm" data-file="${x.name}" aria-pressed="${x.name === file.name}">${x.name.split('.').pop()}</button>`)}</span>` : ''}
          <a class="btn sm" href="/api/results/${encodeURIComponent(file.name)}" download>${t('Download')}</a>
          <button type="button" class="btn sm" id="lgcopy">${t('Copy text')}</button>
          <button type="button" class="btn sm" id="lgwrap" aria-pressed="${rd.wrap}">${t('Wrap long lines')}</button>
          <span class="small muted">${size(file.size)}</span></div>
        ${ext === 'pptx' || ext === 'docx' ? '' : h`<div class="lg-find"><input class="in" id="lgq" type="search" aria-label="${t('Find in this log')}" placeholder="${t('Find in this log')}" value="${rd.q}">
          <button type="button" class="btn sm" id="lgprev" aria-label="${t('Previous match')}">↑</button><button type="button" class="btn sm" id="lgnext" aria-label="${t('Next match')}">↓</button><span class="small muted" id="lgcount" aria-live="polite"></span></div>`}
        <div id="lgbody" class="${rd.wrap ? '' : 'nowrap'}">${ext === 'pptx' || ext === 'docx' ? h`<p class="muted">${t('This is a report file: download it to open it.')}</p>` : h`<pre class="lg-pre">${t('Loading…')}</pre>`}</div>`);
      if (ext === 'pptx' || ext === 'docx') { rd.secs = []; return; }
      let text;
      try { text = await (await fetch('/api/results/' + encodeURIComponent(file.name))).text(); } catch (e) { text = t('Could not read the file: {0}', e.message); }
      if (token !== rd.token) return;                          // another log was picked meanwhile
      if (ext === 'json') { try { text = JSON.stringify(JSON.parse(text), null, 2); } catch (e) { /* show as it is */ } }
      if (text.length > 400000) text = text.slice(0, 400000) + '\n… ' + t('cut here: download the file to read the rest');
      rd.text = text;
      rd.secs = ext === 'txt' ? splitTxt(text) : [{ name: '', status: '', lines: text.split('\n') }];
      drawBody(failed(r));
    }
    draw();
    /* every command on the machines (2.1.14), newest first, grouped by who started it */
    const cl = { m: '', q: '', bad: false, rows: [], clients: [] };
    const stageText = (sg) => [sg.protocol, sg.goal, sg.round ? t('round {0}', sg.round) : ''].filter(Boolean).join(' · ');
    async function loadCmds() {
      const r = await V2.get('/api/v2/commands?limit=2000' + (cl.m ? '&client=' + encodeURIComponent(cl.m) : '') + (cl.q ? '&q=' + encodeURIComponent(cl.q) : ''), { quiet: true }).catch(() => ({ entries: [], clients: [] }));
      cl.rows = r.entries || []; cl.clients = r.clients || [];
    }
    function drawCmds() {
      const sel = V2.$('#clm', main);
      if (sel && sel.options.length - 1 !== cl.clients.length) V2.set(sel, h`<option value="">${t('All machines')}</option>${cl.clients.map((c) => h`<option value="${c}" ${c === cl.m ? V2.raw('selected') : ''}>${c}</option>`)}`);
      const rows = cl.rows.filter((r) => !cl.bad || (r.exit != null && r.exit !== 0) || r.error).slice().reverse().slice(0, 500);
      V2.set(V2.$('#clrows', main), rows.length ? h`<table class="cl-tab"><thead><tr><th>${t('When')}</th><th>${t('Machine')}</th><th>${t('Started by')}</th><th>${t('Command')}</th><th>${t('Exit')}</th><th>${t('Time')}</th></tr></thead><tbody>
        ${rows.map((r) => h`<tr class="${(r.exit != null && r.exit !== 0) || r.error ? 'bad' : ''}"><td class="small mono">${new Date(r.t * 1000).toLocaleString(V2.locale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })}</td>
          <td>${r.client}</td><td class="small">${r.source}${r.stage && stageText(r.stage) ? h`<div class="muted">${stageText(r.stage)}</div>` : ''}</td>
          <td><details><summary class="mono small" style="cursor:pointer;white-space:pre-wrap;word-break:break-all">${r.command}</summary>
            <pre class="lg-pre" style="max-height:260px">${r.error ? r.error + '\n' : ''}${r.output || t('(no output)')}</pre></details></td>
          <td>${r.exit == null ? '–' : h`<span class="pill ${r.exit === 0 ? 'ok' : 'bad'}">${r.exit}</span>`}</td><td class="small">${r.secs == null ? '–' : r.secs + ' s'}</td></tr>`)}</tbody></table>
        ${cl.rows.length > 500 ? h`<p class="small muted">${t('Showing the newest 500. Pick a machine or search to find older ones.')}</p>` : ''}`
        : h`<div class="empty">${t('No commands logged yet.')}</div>`);
    }
    await loadCmds(); drawCmds();
    let clTimer = null;
    V2.$('#clm', main).onchange = async (e) => { cl.m = e.target.value; await loadCmds(); drawCmds(); };
    V2.$('#clq', main).oninput = (e) => { cl.q = e.target.value; clearTimeout(clTimer); clTimer = setTimeout(async () => { await loadCmds(); drawCmds(); }, 300); };
    V2.$('#clbad', main).onchange = (e) => { cl.bad = e.target.checked; drawCmds(); };
    V2.$('#clref', main).onclick = (e) => busy(e.target, t('Refreshing…'), async () => { await loadCmds(); drawCmds(); });
    V2.$('#fk', main).onchange = (e) => { f.kind = e.target.value; draw(); };
    V2.$('#fs', main).onchange = (e) => { f.status = e.target.value; draw(); };
    V2.$('#fp', main).onchange = (e) => { f.period = e.target.value; draw(); };
    V2.$('#fq', main).oninput = (e) => { f.q = e.target.value; draw(); };
    V2.$('#refresh', main).onclick = (e) => busy(e.target, t('Refreshing…'), async () => { await load(); rd.id = null; draw(); });
    const lb = V2.$('#loglist', main);
    lb.onclick = (e) => { const o = e.target.closest('[role=option]'); if (o) { pick(o.dataset.row, { read: true }); } };
    lb.onkeydown = (e) => {
      const ids = list.slice(0, 300).map((r) => r.id); if (!ids.length) return;
      let i = ids.indexOf(sel);
      if (e.key === 'ArrowDown') i = Math.min(ids.length - 1, i + 1);
      else if (e.key === 'ArrowUp') i = Math.max(0, i - 1);
      else if (e.key === 'Home') i = 0;
      else if (e.key === 'End') i = ids.length - 1;
      else if (e.key === 'Enter') { V2.$('#logpanes', main).classList.add('reading'); const q = V2.$('#lgq', main); if (q) q.focus(); e.preventDefault(); return; }
      else return;
      e.preventDefault(); pick(ids[i]);
    };
    const reader = V2.$('#logread', main);
    reader.onclick = async (e) => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.back != null) { V2.$('#logpanes', main).classList.remove('reading'); lb.focus(); return; }
      if (b.dataset.file) { openRead(rd.id, b.dataset.file); return; }
      if (b.dataset.jump != null) { const s = V2.$('#lgsec' + b.dataset.jump, main); if (s && s.scrollIntoView) s.scrollIntoView({ block: 'start' }); return; }
      if (b.id === 'lgcopy') { V2.copyText(rd.text, b); return; }
      if (b.id === 'lgwrap') { rd.wrap = !rd.wrap; b.setAttribute('aria-pressed', String(rd.wrap)); V2.$('#lgbody', main).classList.toggle('nowrap', !rd.wrap); return; }
      if (b.id === 'lgnext' || b.id === 'lgprev') {
        const hits = V2.$$('#lgbody mark.lg-hit', main); if (!hits.length) return;
        if (hits[rd.hit]) hits[rd.hit].classList.remove('cur');
        rd.hit = b.id === 'lgnext' ? (rd.hit + 1) % hits.length : (rd.hit - 1 + hits.length) % hits.length;
        hits[rd.hit].classList.add('cur'); if (hits[rd.hit].scrollIntoView) hits[rd.hit].scrollIntoView({ block: 'center' });
        const cnt = V2.$('#lgcount', main); if (cnt) cnt.textContent = t('{0} of {1}', rd.hit + 1, hits.length);
      }
    };
    let qTimer = null;
    reader.addEventListener('input', (e) => { if (e.target.id !== 'lgq') return; rd.q = e.target.value; clearTimeout(qTimer); qTimer = setTimeout(() => { rd.hit = rd.q.trim() ? 0 : -1; drawBody(); }, 200); });
    reader.addEventListener('keydown', (e) => { if (e.target.id === 'lgq' && e.key === 'Enter') { e.preventDefault(); const n = V2.$('#lgnext', main); if (n) n.click(); } });
    V2.$('#savezip', main).onclick = () => { download('/api/sites/export?include_results=true'); V2.toast(t('Saving the site with its logs and results as a .zip.'), 'ok'); };

    async function scopeDialog(kind) {
      await load(); draw();
      const keptIds = new Set(data.plan_kept || []);
      const perf = data.logs.filter((l) => l.performance && !keptIds.has(l.id)).length, other = data.logs.filter((l) => !l.performance && !keptIds.has(l.id)).length;
      if (!data.logs.length) { V2.toast(t('There are no logs to {0}.', kind === 'purge' ? t('delete') : t('archive'))); return null; }
      const purge = kind === 'purge';
      return dialog(h`<h2>${purge ? t('Delete logs for good?') : t('Archive logs?')}</h2>
        <p class="lead">${purge ? t('Deletes this site’s logs from the results folder. This can’t be undone. Archives already made are not touched. Use Archive logs instead to keep a zip.')
          : t('Zips this site’s logs into the archive folder and takes them out of this list. The zip stays downloadable under Archives.')}</p>
        <p>${V2.plural(other, '{0} log from setup, machines and consoles.', '{0} logs from setup, machines and consoles.')}</p>
        <p class="small muted">${(data.plan_kept || []).length ? V2.plural(data.plan_kept.length, 'Kept either way: {0} log that a test plan run uses (its rounds or runs), so Results can still show every phase. They go when the plan run drops out (a plan keeps its last 20 runs).', 'Kept either way: {0} logs that test plan runs use (their rounds and runs), so Results can still show every phase. They go when the plan run drops out (a plan keeps its last 20 runs).')
          : t('Logs that a test plan run uses (its rounds and runs) are always kept, so Results can still show every phase.')}</p>
        <label class="why" style="display:block"><input type="checkbox" id="incl"> ${t('Also include the {0} test results (performance runs and reports)', perf)}
          <span class="small muted" style="display:block">${t('Results feed the charts and reports. Leave this off to keep them.')}</span></label>
        ${purge ? h`<label class="fld" id="typ" hidden style="margin-top:10px">${t('Type the site name “{0}” to delete test results too', site.name)}<input class="in" id="typin" autocomplete="off"></label>` : ''}
        <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:14px"><button class="btn" data-a="no">${t('Cancel')}</button>
          <button class="${purge ? 'danger' : 'pri'}" data-a="go">${purge ? t('Delete logs') : t('Archive logs')}</button></div>`, (d, close) => {
        const incl = d.querySelector('#incl'), go = d.querySelector('[data-a=go]'), typ = d.querySelector('#typ'), typin = d.querySelector('#typin');
        const check = () => {
          if (typ) typ.hidden = !incl.checked;
          const n = incl.checked ? other + perf : other;
          go.disabled = !n || (purge && incl.checked && typin.value.trim() !== site.name);
        };
        incl.onchange = check; if (typin) typin.oninput = check; check();
        d.querySelector('[data-a=no]').onclick = () => close(null);
        go.onclick = () => close({ include_performance: incl.checked });
      });
    }
    V2.$('#arch', main).onclick = async (e) => {
      const c = await scopeDialog('archive'); if (!c) return;
      const r = await busy(e.target, t('Archiving…'), () => V2.post('/api/logs/archive', c)).catch(() => null);
      if (r) V2.toast((r.archive ? V2.plural(r.runs, 'Archived {0} log to {1}.', 'Archived {0} logs to {1}.', r.archive) : t('Nothing to archive.')) + (r.kept ? ' ' + V2.plural(r.kept, 'Kept {0} log that a test plan run uses.', 'Kept {0} logs that test plan runs use.') : ''), 'ok');
      await load(); draw();
    };
    V2.$('#purge', main).onclick = async (e) => {
      const c = await scopeDialog('purge'); if (!c) return;
      const ok = await V2.ask({ title: t('Last check: delete the logs?'), danger: true, ok: t('Delete logs'),
        body: c.include_performance ? t('Logs and test results of {0} are deleted for good.', site.name) : t('Logs of {0} are deleted for good. Test results are kept.', site.name) });
      if (!ok) return;
      const r = await busy(e.target, t('Deleting…'), () => V2.post('/api/logs/purge', c)).catch(() => null);
      if (r) V2.toast(V2.plural(r.runs, 'Deleted {0} log ({1}).', 'Deleted {0} logs ({1}).', V2.plural(r.files, '{0} file', '{0} files')) + (r.kept ? ' ' + V2.plural(r.kept, 'Kept {0} log that a test plan run uses.', 'Kept {0} logs that test plan runs use.') : ''), 'ok');
      await load(); draw();
    };
  } });

  /* ================= /site/consoles (Advanced mode) ================= */
  const MENUS = ['Client Cmds', 'Connection', 'File System', 'Performance Test', 'Vast', 'Utilities'];
  const DEFAULT_MENU = { precheck: 'Client Cmds', client_info: 'Client Cmds', ping_vip: 'Connection',
    mount: 'File System', mount_status: 'File System', readahead: 'File System', unmount: 'File System',
    elbencho_write: 'Performance Test', elbencho_read: 'Performance Test', elbencho: 'Performance Test',
    elbencho_s3_write: 'Performance Test', elbencho_s3_read: 'Performance Test',
    elbencho_nfs4_delete: 'Utilities', elbencho_delete: 'Utilities', drop_caches: 'Utilities' };
  const termTheme = () => ({ background: '#000000', foreground: '#E6EAF0', cursor: '#FB923C', selectionBackground: '#264F78' });

  /* The plain text of a console, wrapped lines joined back together (same as the classic screens). */
  function consoleText(term) {
    const b = term.buffer.active, lines = [];
    for (let i = 0; i < b.length; i++) {
      const line = b.getLine(i); if (!line) continue;
      const s = line.translateToString(true);
      if (line.isWrapped && lines.length) lines[lines.length - 1] += s; else lines.push(s);
    }
    while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    return lines.join('\n');
  }

  V2.route('/site/consoles', { nav: 'consoles', site: true, title: 'Consoles', render: async (main) => {
    if (!V2.adv) {
      V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Advanced mode')), title: t('Consoles') })}
        <section class="tile" style="max-width:720px"><h2>${t('Consoles are part of Advanced mode')}</h2>
          <p>${t('Consoles are live SSH windows on each test machine, where you can type your own commands. A test plan does everything for you, so you only need them to look into a problem or to try something by hand.')}</p>
          <p class="small muted">${t('Advanced mode also shows raw settings. You can turn it off again at the bottom of the side menu.')}</p>
          <button class="pri" id="advon">${t('Turn on Advanced mode')}</button></section>`);
      V2.$('#advon', main).onclick = () => { const sw = V2.$('#advsw'); if (sw) sw.click(); V2.reload(); };
      return;
    }
    const [cfg, cc] = await Promise.all([V2.get('/api/config'), V2.get('/api/custom-commands', { quiet: true }).catch(() => ({ commands: [], mtime: null }))]);
    const clients = cfg.clients || [];
    const groups = cfg.groups || [];
    const consoles = new Map();     // sid -> console object
    let alive = true;
    V2.onLeave(() => {
      alive = false;
      consoles.forEach((c) => { c.closing = true; try { if (c.ws) c.ws.close(); } catch (e) { /* ignore */ } try { c.ro && c.ro.disconnect(); c.term.dispose(); } catch (e) { /* ignore */ } });
      consoles.clear();
      document.removeEventListener('keydown', escPop);
    });

    // menus of preset commands, grouped like the classic screens
    const menus = new Map(MENUS.map((m) => [m, []]));
    groups.forEach((g) => {
      const m = g.menu || DEFAULT_MENU[g.id] || (g.section === 'packages' ? 'Client Cmds' : 'Customs');
      if (!menus.has(m)) menus.set(m, []);
      menus.get(m).push(g);
    });
    const customs = menus.get('Customs') || []; menus.delete('Customs'); menus.set('Customs', customs);
    const menuItem = (g) => g.type === 'elbencho_s3'
      ? h`<button type="button" class="btn sm" role="menuitem" disabled title="${t('S3 runs need the size check first: run S3 goals from a test plan.')}">${g.label} · ${t('from a test plan')}</button>`
      : h`<button type="button" class="${g.confirm ? 'danger' : 'btn'} sm" role="menuitem" data-group="${g.id}">${g.label}${g.confirm ? '…' : ''}</button>`;
    const menuHtml = [...menus].map(([m, gs], i) => h`<details class="cmenu" style="position:relative">
      <summary class="btn sm" style="list-style:none" aria-haspopup="menu">${t(m)} ▾</summary>
      <div role="menu" id="cm${i}" class="tile" style="position:absolute;z-index:20;top:40px;left:0;min-width:260px;display:flex;flex-direction:column;gap:6px;padding:10px;box-shadow:0 10px 30px rgba(0,0,0,.5)">
        ${gs.map(menuItem)}
        ${m === 'Client Cmds' ? h`<a class="small" href="#/site/machines">${t('Check and install software: Machines')}</a>` : ''}
        ${m === 'Vast' ? h`<a class="small" href="#/site/plans">${t('vperfcheck: run the VAST health check plan (Test plans)')}</a>` : ''}
        ${m === 'Customs' ? h`${gs.length ? '' : h`<span class="small muted">${t('No custom commands yet.')}</span>`}
          <div style="display:flex;flex-wrap:wrap;gap:6px;border-top:1px solid var(--line2);padding-top:8px">
          <button type="button" class="btn sm" data-cc="export">${t('Export…')}</button><button type="button" class="btn sm" data-cc="import">${t('Import…')}</button>
          <a class="btn sm" href="#/site/settings/tools">${t('Edit my commands')}</a></div>` : ''}
        ${!gs.length && m !== 'Customs' && m !== 'Client Cmds' && m !== 'Vast' ? h`<span class="small muted">${t('Nothing in this menu.')}</span>` : ''}
      </div></details>`);

    const mp = (cfg.mount && cfg.mount.mount_point) || '/mnt/vast';
    V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Advanced mode')), title: t('Consoles'),
      lead: t('Live SSH consoles on every machine. Type your own commands, or pick one from the menus to run it on the ticked machines.'),
      actions: h`<button class="pri" id="openall">${t('Open all consoles')}</button><button class="btn" id="another">${t('+ Another console')}</button>
        <button class="btn" id="saveall">${t('Save console text')}</button><button class="btn" id="discall">${t('Disconnect all')}</button><button class="danger" id="closeall">${t('Close all')}</button>` })}
      <section class="tile" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center" aria-label="${t('Command menus')}">${menuHtml}
        <span class="small muted" style="margin-left:auto">${t('Menu commands run on the ticked machines.')}</span></section>
      <div id="runs" aria-live="polite" style="display:flex;flex-direction:column;gap:6px"></div>
      <div style="display:flex;flex-wrap:wrap;gap:18px;align-items:flex-start">
        <aside class="tile" style="flex:1 1 220px;max-width:280px" aria-labelledby="mH"><h2 class="h" id="mH">${t('Machines')}</h2><div id="mlist"></div>
          <p class="small muted" style="margin-bottom:0">${t('Consoles stay open on the app when you leave this page, and come back when you return.')}</p></aside>
        <div style="flex:999 1 520px;min-width:0;display:flex;flex-direction:column;gap:14px">
          <div id="clist" style="display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(460px,1fr))"></div>
          <section class="tile" aria-labelledby="clH"><h2 class="h" id="clH">${t('Command line')}</h2>
            <form id="cmdf" style="display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end">
              <label class="fld" style="flex:1 1 360px">${t('Command')}<input class="in mono" id="cmdin" autocomplete="off" spellcheck="false" placeholder="uname -a"></label>
              <button class="pri" type="submit" id="sendbtn">${t('Send to ticked machines')}</button></form>
            <p class="small muted" style="margin-bottom:0">${t('Typed into every ticked console that is connected, then Enter. Check the command first: it runs as you typed it.')}</p></section>
          <section class="tile" aria-labelledby="cbH"><h2 class="h" id="cbH">${t('Command builder')}</h2>
            <form id="cbf" class="form">
              <label class="fld">${t('Tool')}<select class="in" name="tool"><option value="fio">fio</option><option value="elbencho">elbencho</option></select></label>
              <label class="fld">${t('Test')}<select class="in" name="test"><option value="read">${t('Sequential read')}</option><option value="write">${t('Sequential write')}</option>
                <option value="randread">${t('Random 4 KiB read')}</option><option value="randwrite">${t('Random 4 KiB write')}</option><option value="mix">${t('Mixed 70/30 (fio only)')}</option></select></label>
              <label class="fld">${t('Block size')}<input class="in" name="bs" value="1m"></label>
              <label class="fld">${t('Jobs (threads)')}<input class="in" name="jobs" value="16" inputmode="numeric"></label>
              <label class="fld">${t('Queue depth')}<input class="in" name="qd" value="16" inputmode="numeric"></label>
              <label class="fld">${t('Size per job')}<input class="in" name="size" value="16g"></label>
              <label class="fld">${t('Run time (s)')}<input class="in" name="rt" value="120" inputmode="numeric"></label>
              <label class="fld">${t('Folder')}<input class="in mono" name="dir" value="${mp}/bench/$(hostname)"><span class="hint">${t('A folder on the VAST mount, one per machine.')}</span></label>
            </form>
            <pre id="cbout" style="margin-top:12px"></pre>
            <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:10px"><button class="btn" id="cbput">${t('Put in command line')}</button><button class="btn" id="cbsave">${t('Save to my commands…')}</button></div>
            <p class="small muted" style="margin-bottom:0">${t('Starting values are common defaults (direct I/O, 1 MiB blocks for throughput, 4 KiB for IOPS). The plan’s Suggest screen tunes them for this site.')}</p></section>
        </div></div>`);

    const clist = V2.$('#clist', main), mlist = V2.$('#mlist', main), runsBox = V2.$('#runs', main);
    const selectedIds = () => [...consoles.values()].filter((c) => c.sel() && c.status === 'connected').map((c) => c.id);

    function drawMachines() {
      const by = (name) => [...consoles.values()].filter((c) => (c.info.origin || c.info.name) === name);
      V2.set(mlist, clients.length ? h`${clients.map((cl) => {
        const cs = by(cl.name), on = cs.some((c) => c.status === 'connected');
        return h`<div class="row"><span class="dot ${on ? 'ok' : cs.length ? 'warn' : ''}"></span><span style="flex:1">${cl.name}<span class="small muted" style="display:block">${cl.username}@${cl.host}</span></span>
          ${cs.length ? h`<span class="small muted">${cs.length > 1 ? V2.plural(cs.length, '{0} console', '{0} consoles') : t(cs[0].status)}</span>` : h`<button class="btn sm" data-openc="${cl.name}">${t('Open')}</button>`}</div>`;
      })}` : h`<p class="muted">${t('No machines yet.')} <a href="#/site/machines">${t('Add machines')}</a></p>`);
      if (!consoles.size && !clist.querySelector('section')) V2.set(clist, h`<div class="empty" style="grid-column:1/-1">${t('No consoles open.')} ${clients.length ? h`<button class="pri sm" data-openall>${t('Open all consoles')}</button>` : ''}</div>`);
      const n = selectedIds().length;
      V2.$('#sendbtn', main).textContent = n ? t('Send to {0} ticked machines', n) : t('Send to ticked machines');
    }

    /* One server-side SSH session shown here: same wiring as the classic screens (static/app.js mountConsole). */
    function mountConsole(info, req) {
      const empty = clist.querySelector('.empty'); if (empty) empty.remove();
      const el = document.createElement('section');
      el.className = 'tile'; el.style.padding = '12px'; el.setAttribute('aria-label', t('Console {0}', info.name));
      V2.set(el, h`<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:8px">
          <label class="small"><input type="checkbox" class="sel"${info.selected === false ? '' : V2.raw(' checked')}> ${t('ticked')}</label>
          <b>${info.name}</b><span class="small muted mono">${info.username}@${info.host}</span>
          <span class="pill st">${t('connecting')}</span><span class="pill warn wait" hidden>${t('waiting for your answer')}</span>
          <span style="margin-left:auto;display:flex;flex-wrap:wrap;gap:6px">
            <button class="btn sm disconnect">${t('Disconnect')}</button><button class="btn sm retry" hidden>${t('Reconnect')}</button>
            <button class="btn sm clear">${t('Clear')}</button><button class="btn sm export">${t('Save text')}</button>
            <button class="btn sm zoom" aria-pressed="false">${t('Pop out')}</button><button class="btn sm close">${t('Close')}</button></span></div>
        <form class="answer" hidden style="display:flex;gap:8px;margin-bottom:8px"><label class="fld" style="flex:1;flex-direction:row;align-items:center;gap:8px"><span class="small waittxt"></span>
          <input class="in" name="a" autocomplete="off" aria-label="${t('Answer')}" style="flex:1"></label><button class="btn sm" type="submit">${t('Send answer')}</button></form>
        <div class="term"></div>`);
      clist.appendChild(el);
      const term = new window.Terminal({ fontSize: 13, fontFamily: 'ui-monospace, Menlo, monospace', theme: termTheme(), scrollback: 20000, cursorBlink: true });
      const fitAddon = new window.FitAddon.FitAddon();
      term.loadAddon(fitAddon);
      term.open(el.querySelector('.term'));
      try { fitAddon.fit(); } catch (e) { /* not visible yet */ }
      const c = {
        id: info.id, info, req: req || (info.origin ? { client: info.origin } : null), el, term,
        ws: null, status: 'connecting', waiting: null, lastSize: '', closing: false, retries: 0, gone: false,
        fit: () => {
          try {
            fitAddon.fit();
            const sz = term.cols + 'x' + term.rows;
            if (sz !== c.lastSize && c.ws && c.ws.readyState === 1) { c.lastSize = sz; c.ws.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows })); }
          } catch (e) { /* ignore */ }
        },
        sel: () => el.querySelector('.sel').checked,
      };
      const setStatus = (st) => {
        c.status = st;
        const p = el.querySelector('.st'); p.className = 'pill st ' + (st === 'connected' ? 'ok' : st === 'connecting' ? 'run' : 'bad'); p.textContent = t(st);
        const live = st === 'connected' || st === 'connecting';
        el.querySelector('.retry').hidden = live; el.querySelector('.disconnect').hidden = !live;
        if (alive) drawMachines();
      };
      const setWaiting = (prompt) => {
        c.waiting = prompt;
        el.querySelector('.wait').hidden = !prompt;
        const af = el.querySelector('.answer'); af.hidden = !prompt; el.querySelector('.waittxt').textContent = prompt || '';
        if (prompt) { term.focus(); el.scrollIntoView({ block: 'nearest' }); }
      };
      // one term.write per ~frame instead of one per WebSocket message
      let pending = '', flushQueued = false;
      const queueWrite = (d) => {
        pending += d; if (flushQueued) return; flushQueued = true;
        setTimeout(() => { flushQueued = false; const x = pending; pending = ''; if (!c.closing) term.write(x); }, 16);
      };
      const removeUi = () => {
        c.closing = true;
        try { if (c.ws) c.ws.close(); } catch (e) { /* ignore */ }
        try { c.ro.disconnect(); } catch (e) { /* ignore */ }
        term.dispose(); el.remove(); consoles.delete(c.id);
        if (alive) drawMachines();
      };
      // the WebSocket only shows the session; if it drops (laptop sleep, app busy) attach again
      const attach = () => {
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        const ws = new WebSocket(proto + '://' + location.host + '/ws/terminal/' + c.id + '?cols=' + term.cols + '&rows=' + term.rows);
        c.ws = ws; c.lastSize = term.cols + 'x' + term.rows;
        ws.onopen = () => { c.retries = 0; c.fit(); };
        ws.onmessage = (m) => {
          if (c.ws !== ws) return;
          const msg = JSON.parse(m.data);
          if (msg.type === 'output') queueWrite(msg.data);
          else if (msg.type === 'replay') { pending = ''; term.reset(); term.write(msg.data); }
          else if (msg.type === 'waiting') setWaiting(msg.prompt);
          else if (msg.type === 'status') setStatus(msg.status === 'closed' ? 'disconnected' : msg.status);
          else if (msg.type === 'removed') removeUi();
          else if (msg.type === 'gone') c.gone = true;
        };
        ws.onclose = () => {
          if (c.ws !== ws || c.closing || !alive) return;
          setWaiting(null);
          if (c.gone) {
            setStatus('closed');
            term.write('\r\n\x1b[2m── ' + t('this SSH session no longer exists (app restarted?) · Reconnect opens a new one') + ' ──\x1b[0m\r\n');
            return;
          }
          setStatus('offline');
          if (c.retries++ < 30) setTimeout(() => { if (!c.closing && alive && c.ws === ws) attach(); }, Math.min(1000 * c.retries, 5000));
        };
      };
      c.attach = attach;
      term.onData((d) => { if (c.ws && c.ws.readyState === 1) c.ws.send(JSON.stringify({ type: 'input', data: d })); });
      c.send = (text) => { if (c.ws && c.ws.readyState === 1) { c.ws.send(JSON.stringify({ type: 'input', data: text })); return true; } return false; };
      let fitQueued = false;
      if (window.ResizeObserver) {
        c.ro = new ResizeObserver(() => { if (fitQueued) return; fitQueued = true; requestAnimationFrame(() => { fitQueued = false; c.fit(); }); });
        c.ro.observe(el.querySelector('.term'));
      }
      el.querySelector('.sel').onchange = (e) => { V2.put('/api/sessions/' + c.id, { selected: e.target.checked }, { quiet: true }).catch(() => {}); drawMachines(); };
      el.querySelector('.disconnect').onclick = (e) => busy(e.target, t('Disconnecting…'), () => V2.post('/api/sessions/' + c.id + '/disconnect')).catch(() => {});
      el.querySelector('.close').onclick = async () => {
        if (c.status === 'connected' && !(await V2.ask({ title: t('Close the console on {0}?', c.info.name), ok: t('Close console'), body: t('The SSH connection ends and its text is gone. Save the text first if you need it.') }))) return;
        V2.del('/api/sessions/' + c.id, undefined, { quiet: true }).catch(() => {}); removeUi();
      };
      el.querySelector('.clear').onclick = () => term.clear();
      el.querySelector('.retry').onclick = (e) => busy(e.target, t('Connecting…'), async () => {
        if (!c.gone) {
          try { await V2.post('/api/sessions/' + c.id + '/reconnect', {}, { quiet: true }); if (!c.ws || c.ws.readyState !== 1) attach(); return; }
          catch (err) { if (!/Unknown session/.test(err.message)) { V2.toast(err.message, 'bad'); return; } }
        }
        if (!c.req) { V2.toast(t('This console was opened for a host that is not saved. Open it again from Machines.'), 'bad'); return; }
        const next = await V2.post('/api/sessions', c.req);
        consoles.delete(c.id); c.id = next.id; c.info = next; c.gone = false; consoles.set(c.id, c);
        attach();
      }).catch(() => {});
      el.querySelector('.export').onclick = (e) => busy(e.target, t('Saving…'), () => exportConsole(c)).catch(() => {});
      el.querySelector('.zoom').onclick = () => popOut(c);
      el.querySelector('.answer').onsubmit = (e) => { e.preventDefault(); const v = e.target.elements.a.value; if (c.send(v + '\r')) { e.target.elements.a.value = ''; setWaiting(null); term.focus(); } };
      consoles.set(c.id, c);
      setStatus(info.status === 'new' ? 'connecting' : info.status === 'closed' ? 'disconnected' : info.status);
      if (info.waiting) setWaiting(info.waiting);
      attach();
      return c;
    }
    let popped = null;
    function popOut(c) {
      const el = c.el, on = popped !== c;
      if (popped && popped !== c) popOut(popped);
      Object.assign(el.style, on ? { position: 'fixed', inset: '20px', zIndex: '40', display: 'flex', flexDirection: 'column', boxShadow: '0 20px 60px rgba(0,0,0,.7)' }
        : { position: '', inset: '', zIndex: '', display: '', flexDirection: '', boxShadow: '' });
      el.querySelector('.term').style.height = on ? 'auto' : '';
      el.querySelector('.term').style.flex = on ? '1' : '';
      const z = el.querySelector('.zoom'); z.setAttribute('aria-pressed', String(on)); z.textContent = on ? t('Back to grid') : t('Pop out');
      popped = on ? c : null;
      setTimeout(() => { c.fit(); c.term.focus(); }, 30);
    }
    function escPop(e) { if (e.key === 'Escape' && popped) popOut(popped); }
    document.addEventListener('keydown', escPop);

    async function exportConsole(c) {
      const r = await V2.post('/api/consoles/export', { name: c.info.name, host: c.info.host, username: c.info.username, text: consoleText(c.term) });
      download('/api/results/' + encodeURIComponent(r.file), r.file);
      V2.toast(t('Saved {0} in the site’s results folder (passwords hidden).', r.file), 'ok');
    }
    async function open(client) {
      const info = await V2.post('/api/sessions', { client });
      return mountConsole(info, { client });
    }

    /* menu commands: start a run on the ticked consoles and show how it goes */
    function trackRun(runId, label) {
      const line = document.createElement('div'); line.className = 'tile'; line.style.padding = '10px 14px';
      runsBox.prepend(line);
      [...runsBox.children].slice(4).forEach((x) => { if (!x.dataset.running) x.remove(); });
      line.dataset.running = '1';
      const poll = async () => {
        if (!alive) return;
        const run = await V2.get('/api/runs/' + encodeURIComponent(runId), { quiet: true }).catch(() => null);
        if (!run) { setTimeout(poll, 2000); return; }
        if (run.status === 'running') {
          const w = Object.entries(run.waiting || {});
          V2.set(line, h`<span class="pill run">${t('running')}</span> ${label} <span class="small muted">· ${runId}</span>
            ${w.length ? h`<div class="small" style="color:var(--amber)">${t('Waiting for your answer on {0}: answer in that console.', w.map(([c]) => c).join(', '))}</div>` : ''}`);
          setTimeout(poll, 1500); return;
        }
        delete line.dataset.running;
        V2.set(line, h`<span class="pill ${run.status === 'done' ? 'ok' : 'bad'}">${t(run.status)}</span> ${label} · ${plural((run.clients || []).length, 'on {0} machine', 'on {0} machines')}
          ${(run.files || []).map((f) => h` · <a href="/api/results/${encodeURIComponent(f)}" target="_blank" rel="noopener">${f}</a>`)} · <a href="#/site/logs">${t('all logs')}</a>`);
      };
      V2.set(line, h`<span class="pill run">${t('starting')}</span> ${label}`);
      setTimeout(poll, 1200);
    }
    async function runGroup(g) {
      const ids = selectedIds();
      if (!ids.length) { V2.toast(t('Tick at least one connected console first.'), 'bad'); return; }
      if (g.confirm && !(await V2.ask({ title: t('{0}?', g.label), danger: true, ok: g.label, body: g.confirm + ' ' + V2.plural(ids.length, 'Runs on {0} ticked console.', 'Runs on {0} ticked consoles.') }))) return;
      const r = await V2.post('/api/runs', { group: g.id, session_ids: ids }).catch(() => null);
      if (r) trackRun(r.run_id, g.label);
    }

    /* custom commands: export to a file, import from one (added to this site's commands after you check the names) */
    const ccPayload = (list) => list.map((c) => (c.editable === false ? { id: c.id, keep: true }
      : { id: c.id, label: c.label, mode: c.mode === 'script' ? 'script' : 'lines', text: c.text || '', sudo: !!c.sudo, confirm: c.confirm || '', results: !!c.results }));
    async function ccExport() {
      if (!cc.commands.some((c) => c.editable !== false)) { V2.toast(t('There are no custom commands to export yet.')); return; }
      const r = await V2.post('/api/custom-commands/export', { commands: ccPayload(cc.commands) });
      const url = URL.createObjectURL(new Blob([r.text], { type: 'text/yaml' }));
      download(url, r.filename); setTimeout(() => URL.revokeObjectURL(url), 1000);
      V2.toast(V2.plural(r.count, 'Exported {0} command to {1}.', 'Exported {0} commands to {1}.', r.filename), 'ok');
    }
    function ccImport() {
      const inp = document.createElement('input'); inp.type = 'file'; inp.accept = '.yaml,.yml,.json,text/yaml';
      inp.onchange = async () => {
        const f = inp.files && inp.files[0]; if (!f) return;
        const r = await V2.post('/api/custom-commands/import', { text: await f.text() }).catch(() => null);
        if (!r) return;
        if (!r.commands.length) { V2.toast(t('No commands could be imported: {0}', r.skipped.join('; ')), 'bad'); return; }
        const taken = new Set(cc.commands.map((c) => String(c.label).toLowerCase()));
        const items = r.commands.map((c) => { let l = c.label, k = 2; while (taken.has(l.toLowerCase())) l = c.label + ' (' + k++ + ')'; taken.add(l.toLowerCase()); return Object.assign({}, c, { label: l }); });
        const ok = await V2.ask({ title: V2.plural(items.length, 'Add {0} command to this site?', 'Add {0} commands to this site?'), ok: t('Add commands'),
          body: t('From {0}: {1}.', f.name, items.map((c) => c.label).join(', ')) + (r.skipped.length ? ' ' + t('Not imported: {0}.', r.skipped.join('; ')) : '') + ' ' + t('They show under Customs. Check what each one runs before you use it.') });
        if (!ok) return;
        const res = await V2.put('/api/custom-commands', { commands: ccPayload(cc.commands.concat(items)), base_mtime: cc.mtime }).catch(() => null);
        if (res) { V2.toast(V2.plural(items.length, 'Added {0} command.', 'Added {0} commands.'), 'ok'); V2.reload(); }
      };
      inp.click();
    }

    /* command builder */
    const cbf = V2.$('#cbf', main), cbout = V2.$('#cbout', main);
    const BS = { read: '1m', write: '1m', randread: '4k', randwrite: '4k', mix: '4k' };
    cbf.elements.test.onchange = () => { cbf.elements.bs.value = BS[cbf.elements.test.value]; build(); };
    function build() {
      const v = Object.fromEntries(new FormData(cbf).entries());
      const dir = v.dir.trim() || mp + '/bench/$(hostname)';
      let cmd;
      if (v.tool === 'fio') {
        const rw = v.test === 'mix' ? 'randrw --rwmixread=70' : v.test;
        cmd = 'mkdir -p ' + dir + ' && fio --name=vtb --directory=' + dir + ' --rw=' + rw + ' --bs=' + v.bs + ' --direct=1 --ioengine=libaio --iodepth=' + (parseInt(v.qd, 10) || 16)
          + ' --numjobs=' + (parseInt(v.jobs, 10) || 16) + ' --size=' + v.size + ' --runtime=' + (parseInt(v.rt, 10) || 120) + ' --time_based --group_reporting';
      } else {
        if (v.test === 'mix') { cbout.textContent = t('elbencho has no mixed test here: pick fio for Mixed 70/30.'); return ''; }
        const rd = v.test === 'read' || v.test === 'randread';
        cmd = 'mkdir -p ' + dir + ' && elbencho ' + (rd ? '-r' : '-d -w') + ' -t ' + (parseInt(v.jobs, 10) || 16) + ' --iodepth ' + (parseInt(v.qd, 10) || 16) + ' -b ' + v.bs + ' -s ' + v.size
          + ' -n 1 -N 1 --direct' + (/^rand/.test(v.test) ? ' --rand' : '') + ' --timelimit ' + (parseInt(v.rt, 10) || 120) + ' ' + dir;
      }
      cbout.textContent = cmd;
      return cmd;
    }
    cbf.oninput = build; build();
    V2.$('#cbput', main).onclick = () => { const c = build(); if (c) { V2.$('#cmdin', main).value = c; V2.$('#cmdin', main).focus(); } };
    V2.$('#cbsave', main).onclick = async () => {
      const c = build(); if (!c) return;
      const name = await V2.ask({ title: t('Save to my commands'), ok: t('Save'), body: t('It shows under Customs and runs on the ticked machines. It is saved in this site’s settings.'), input: t('Name for the command') });
      if (!name || !name.trim()) return;
      const res = await V2.put('/api/custom-commands', { commands: ccPayload(cc.commands.concat([{ id: null, label: name.trim(), mode: 'lines', text: c, sudo: false, confirm: '', results: false }])), base_mtime: cc.mtime }).catch(() => null);
      if (res) { V2.toast(t('Saved {0}.', name.trim()), 'ok'); V2.reload(); }
    };

    /* wiring */
    const onToggle = (e) => {
      if (e.target.matches && e.target.matches('details.cmenu') && e.target.open) main.querySelectorAll('details.cmenu[open]').forEach((d) => { if (d !== e.target) d.open = false; });
    };
    const onClickOut = (e) => { if (!e.target.closest('details.cmenu')) main.querySelectorAll('details.cmenu[open]').forEach((d) => { d.open = false; }); };
    main.addEventListener('toggle', onToggle, true);
    document.addEventListener('click', onClickOut);
    V2.onLeave(() => { main.removeEventListener('toggle', onToggle, true); main.removeEventListener('click', onClick); document.removeEventListener('click', onClickOut); });
    async function onClick(e) {
      const b = e.target.closest('button,[data-openall]'); if (!b) return;
      if (b.dataset.group) { b.closest('details').open = false; const g = groups.find((x) => x.id === b.dataset.group); if (g) runGroup(g); return; }
      if (b.dataset.cc) { b.closest('details').open = false; if (b.dataset.cc === 'export') ccExport().catch(() => {}); else ccImport(); return; }
      if (b.dataset.openc) { await busy(b, t('Opening…'), () => open(b.dataset.openc)).catch(() => {}); return; }
      if (b.hasAttribute('data-openall')) V2.$('#openall', main).click();
    }
    main.addEventListener('click', onClick);
    V2.$('#openall', main).onclick = (e) => busy(e.target, t('Opening…'), async () => {
      const have = new Set([...consoles.values()].map((c) => c.info.origin || c.info.name));
      const todo = clients.filter((c) => !have.has(c.name));
      if (!todo.length) { V2.toast(t('Every machine already has a console.')); return; }
      for (const cl of todo) await open(cl.name).catch(() => {});
    });
    V2.$('#another', main).onclick = async () => {
      if (!clients.length) { V2.toast(t('Add a machine first.'), 'bad'); return; }
      const name = await dialog(h`<h2>${t('Another console')}</h2><p class="lead">${t('Opens one more SSH console on the machine you pick, for example to watch while a test runs.')}</p>
        <label class="fld" style="margin:12px 0">${t('Machine')}<select class="in" id="pick">${clients.map((c) => h`<option value="${c.name}">${c.name} · ${c.host}</option>`)}</select></label>
        <div style="display:flex;gap:10px;justify-content:flex-end"><button class="btn" data-a="no">${t('Cancel')}</button><button class="pri" data-a="go">${t('Open console')}</button></div>`, (d, close) => {
        d.querySelector('[data-a=no]').onclick = () => close(false);
        d.querySelector('[data-a=go]').onclick = () => close(d.querySelector('#pick').value);
      });
      if (name) open(name).catch(() => {});
    };
    V2.$('#saveall', main).onclick = (e) => busy(e.target, t('Saving…'), async () => {
      if (!consoles.size) { V2.toast(t('No consoles open.')); return; }
      for (const c of consoles.values()) await exportConsole(c).catch(() => {});
    });
    V2.$('#discall', main).onclick = (e) => busy(e.target, t('Disconnecting…'), async () => {
      const live = [...consoles.values()].filter((c) => c.status === 'connected' || c.status === 'connecting');
      if (!live.length) { V2.toast(t('No console is connected.')); return; }
      await Promise.allSettled(live.map((c) => V2.post('/api/sessions/' + c.id + '/disconnect', {}, { quiet: true })));
      V2.toast(V2.plural(live.length, 'Disconnected {0} console. Its text stays here.', 'Disconnected {0} consoles. Their text stays here.'), 'ok');
    });
    V2.$('#closeall', main).onclick = async () => {
      if (!consoles.size) { V2.toast(t('No consoles open.')); return; }
      const ok = await V2.ask({ title: V2.plural(consoles.size, 'Close the {0} console?', 'Close all {0} consoles?'), danger: true, ok: t('Close all'), body: t('Every SSH connection ends and the console text is gone. Use Save console text first if you need it.') });
      if (!ok) return;
      for (const c of [...consoles.values()]) { V2.del('/api/sessions/' + c.id, undefined, { quiet: true }).catch(() => {}); c.closing = true; try { c.ws && c.ws.close(); c.ro && c.ro.disconnect(); } catch (err) { /* ignore */ } c.term.dispose(); c.el.remove(); }
      consoles.clear(); drawMachines();
    };
    V2.$('#cmdf', main).onsubmit = (e) => {
      e.preventDefault();
      const v = V2.$('#cmdin', main).value;
      if (!v.trim()) return;
      const targets = [...consoles.values()].filter((c) => c.sel() && c.status === 'connected');
      if (!targets.length) { V2.toast(t('Tick at least one connected console first.'), 'bad'); return; }
      const sent = targets.filter((c) => c.send(v + '\r')).length;
      V2.toast(V2.plural(sent, 'Sent to {0} console.', 'Sent to {0} consoles.'), 'ok');
    };

    // show the consoles the app still has, and resume runs still in progress
    const list = await V2.get('/api/sessions', { quiet: true }).catch(() => []);
    list.forEach((info) => { if (!consoles.has(info.id)) mountConsole(info); });
    drawMachines();
    const running = await V2.get('/api/runs', { quiet: true }).catch(() => []);
    running.forEach((r) => trackRun(r.run_id, r.label));
  } });

  /* ================= Test area removal (teardown), used by Clean up and the Recycle bin ================= */
  const KIND_LABEL = { view: 'Test folder and bucket (view)', view_policy: 'Access rules (view policy)', s3_user: 'S3 login (S3 user)', qos: 'Speed limit (QoS policy)',
    quota: 'Space limit (quota)', vippool: 'Test addresses (VIP pool)', tenant_admin: 'Test area admin login', admin_role: 'Admin role', tenant: 'Test area (tenant)', local_provider: 'Login provider (local provider)' };
  const kindLabel = (k, fallback) => t(KIND_LABEL[k] || fallback || k);

  /* teardown.panel(box, site, {leftovers, onDone}) draws the steps inside box. */
  function panel(box, site, opts) {
    opts = opts || {};
    const leftovers = !!opts.leftovers;
    const recorded = (leftovers ? site.deleted_tenants || [] : (site.active_tenants || []).map((x) => x.name)).filter(Boolean);
    const st = { siteName: '', tenants: recorded.length ? recorded.map(() => '') : [''], scan: null, running: false, changed: false };
    const payload = () => ({ path: site.path, site_name: st.siteName.trim(), tenants: st.tenants.map((x) => x.trim()).filter(Boolean) });

    function step1() {
      V2.set(box, h`<p>${leftovers ? t('This site’s test area was already removed from {0}. The app looks for anything left behind, such as the login provider, and removes it after you review it.', site.vms || t('the cluster'))
          : t('This removes the test area and everything in it from {0}, in reverse order of how it was made. Only things this app made are listed. Cluster items can’t be brought back.', site.vms || t('the cluster'))}</p>
        <p class="small muted">${t('Results, reports and settings stay in the app. The site moves to the recycle bin afterwards.')}</p>
        <div class="form" style="margin:10px 0">
          <label class="fld">${t('Type the site name: {0}', site.name)}<input class="in" data-f="site" autocomplete="off" spellcheck="false" value="${st.siteName}"></label>
          ${st.tenants.map((v, i) => h`<label class="fld">${recorded.length ? t('Type the test area name: {0}', recorded[i]) : t('Test area name on the cluster (leave empty if the site never made one)')}
            <input class="in mono" data-f="tenant" data-i="${i}" autocomplete="off" spellcheck="false" value="${v}"></label>`)}
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap"><button class="pri" data-a="scan" disabled>${t('Look on the cluster')}</button>
          <span class="small muted">${t('Looking changes nothing.')}</span></div>`);
      const valid = () => {
        const siteOk = st.siteName.trim() === site.name;
        const tOk = st.tenants.every((v, i) => (recorded.length ? v.trim() === recorded[i] : true));
        box.querySelector('[data-a=scan]').disabled = !(siteOk && tOk);
      };
      box.oninput = (e) => {
        const el = e.target;
        if (el.dataset.f === 'site') st.siteName = el.value;
        if (el.dataset.f === 'tenant') st.tenants[+el.dataset.i] = el.value;
        valid();
      };
      box.onclick = (e) => { if (e.target.closest('[data-a=scan]')) step2(); };
      valid();
    }

    async function step2() {
      box.oninput = null;
      const names = payload().tenants;
      if (!names.length) { st.scan = { tenants: [], vms: site.vms }; return review(); }
      V2.set(box, h`<p role="status"><span class="dot run"></span> ${t('Looking at {0} on {1}…', names.join(', '), site.vms || '')}</p>`);
      try { st.scan = await V2.post('/api/sites/teardown/scan', payload(), { quiet: true }); review(); }
      catch (err) {
        V2.set(box, h`<div class="why" style="border-left-color:var(--red)"><b>${t('Could not look at the cluster.')}</b> ${err.message}</div>
          <p class="small muted">${t('Nothing was removed. Check the cluster connection, then try again.')}</p>
          <div style="display:flex;gap:10px"><button class="btn" data-a="back">${t('Back')}</button><button class="pri" data-a="retry">${t('Try again')}</button></div>`);
        box.onclick = (e) => { const a = e.target.closest('[data-a]'); if (!a) return; if (a.dataset.a === 'back') step1(); else step2(); };
      }
    }

    function groupsHtml(ts, live) {
      return ts.map((x) => {
        const left = (x.groups || []).filter((g) => g.items.length);
        if (!x.found && !left.length) return h`<div class="row"><b>${t('Test area {0}', x.name)}</b><span class="pill">${t('not on the cluster')}</span>
          <span class="small muted">${t('Nothing to remove there.')}</span></div>`;
        return h`<div style="margin:8px 0"><div class="row" style="border-top:0"><b>${t('Test area {0}', x.name)}</b>${x.found ? h`<span class="small muted">id ${x.id}</span>` : h`<span class="pill">${t('already removed')}</span>`}
          ${x.found && !x.recorded ? h`<span class="pill warn">${t('not made by this site')}</span>` : ''}</div>
          ${x.groups.map((g) => h`<div class="row" data-row="${x.name}|${g.kind}"><span class="dot ${g.items.length ? '' : 'ok'}" data-dot></span>
            <span style="flex:1 1 220px"><b>${kindLabel(g.kind, g.label)}</b><span class="small muted" style="display:block">${g.items.length ? g.items.map((it) => it.name + (it.detail ? ' (' + it.detail + ')' : '')).join(', ') : t('none')}</span></span>
            <span class="small" data-state>${g.items.length ? (live ? t('waiting') : plural(g.items.length, '{0} item', '{0} items')) : t('nothing to remove')}</span></div>`)}
          ${(x.notes || []).map((n) => h`<div class="small muted">${n}</div>`)}</div>`;
      });
    }

    function review() {
      const ts = st.scan.tenants;
      st.total = ts.reduce((a, x) => a + x.groups.reduce((b, g) => b + g.items.length, 0), 0);
      const foreign = ts.filter((x) => x.found && !x.recorded);
      const mismatch = ts.filter((x) => x.found && x.recorded && x.recorded_id_matches === false);
      V2.set(box, h`<h3 style="margin:0 0 6px">${t('What will be removed')}</h3>
        <p>${st.total ? V2.plural(st.total, '{0} item will be removed from {1}.', '{0} items will be removed from {1}, top to bottom.', st.scan.vms || '') : t('Nothing to remove on the cluster.')}</p>
        ${foreign.length ? h`<label class="why" style="display:block;border-left-color:var(--amber)"><input type="checkbox" data-f="foreign"> ${t('Test area {0} is not in this site’s records. I am sure it is the right one and want it removed.', foreign.map((x) => x.name).join(', '))}</label>` : ''}
        ${mismatch.length ? h`<div class="why" style="border-left-color:var(--amber)">${t('Test area {0} has a different id on the cluster than this site recorded: it may have been made again by someone else.', mismatch.map((x) => x.name).join(', '))}</div>` : ''}
        <div>${groupsHtml(ts, false)}</div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px"><button class="btn" data-a="back">${t('Back')}</button><button class="btn" data-a="again">${t('Look again')}</button>
          ${leftovers && !st.total ? h`<button class="pri" data-a="close">${t('Nothing left: close')}</button>`
            : h`<button class="danger" data-a="go">${st.total ? plural(st.total, 'Remove {0} item', 'Remove {0} items') : t('Mark the test area as removed')}</button>`}</div>`);
      const go = box.querySelector('[data-a=go]'), cb = box.querySelector('[data-f=foreign]');
      if (cb && go) { go.disabled = true; cb.onchange = () => { go.disabled = !cb.checked; }; }
      box.onclick = async (e) => {
        const a = e.target.closest('[data-a]'); if (!a) return;
        if (a.dataset.a === 'back') step1();
        if (a.dataset.a === 'again') step2();
        if (a.dataset.a === 'close' && opts.onDone) opts.onDone(st.changed);
        if (a.dataset.a === 'go' && !a.disabled) {
          const ok = await V2.ask({ title: t('Remove from the cluster now?'), danger: true, ok: st.total ? plural(st.total, 'Remove {0} item', 'Remove {0} items') : t('Mark as removed'),
            body: t('This can’t be undone. If one item fails, it stops there and you can look again and carry on.') });
          if (ok) step3(null);
        }
      };
    }

    async function step3(force) {
      st.running = true; st.changed = true; box.onclick = null;
      if (opts.onBusy) opts.onBusy(true);
      if (!force) {
        V2.set(box, h`<div class="bar" style="margin:6px 0"><i data-bar style="width:0%"></i></div><p class="small" data-now role="status">${t('Starting…')}</p>
          <div>${groupsHtml(st.scan.tenants, true)}</div>
          <div class="row" data-row="local"><span class="dot" data-dot></span><span style="flex:1"><b>${t('Mark the site: test area removed')}</b><span class="small muted" style="display:block">${t('Results, reports and settings are kept.')}</span></span><span class="small" data-state>${t('waiting')}</span></div>
          <div data-end></div>`);
      } else {
        V2.set(box.querySelector('[data-end]'), '');
      }
      const bar = box.querySelector('[data-bar]'), now = box.querySelector('[data-now]');
      let doneN = 0; const totalN = (st.total || 0) + 1;
      const prog = () => { bar.style.width = Math.round(100 * doneN / totalN) + '%'; };
      const row = (tn, k) => box.querySelector('[data-row="' + CSS.escape(tn + '|' + k) + '"]');
      const setRow = (el, tone, txt) => { if (!el) return; el.querySelector('[data-dot]').className = 'dot ' + tone; if (txt != null) el.querySelector('[data-state]').textContent = txt; };
      let stop = null, canForce = null, ok = false;
      const onEvent = async (ev) => {
        if (ev.t === 'kind') {
          const el = row(ev.tenant, ev.kind);
          if (!ev.count) setRow(el, 'ok', t('nothing to remove'));
          else { setRow(el, 'run', t('removing…')); now.textContent = t('Removing {0} in {1}…', kindLabel(ev.kind), ev.tenant); }
          if (ev.new && ev.new.length) V2.toast(t('New items found since the review were not removed: {0}', ev.new.join(', ')), 'bad');
        } else if (ev.t === 'item') {
          if (ev.s === 'deleting') now.textContent = t('Removing {0}…', ev.name);
          else if (ev.s !== 'failed') { doneN++; prog(); }
        } else if (ev.t === 'kind_done') {
          setRow(row(ev.tenant, ev.kind), 'ok', ev.kind === 'tenant' && force && force[ev.tenant] ? t('force removed') : t('removed'));
        } else if (ev.t === 'tenant_gone') {
          now.textContent = t('Test area {0} is not on the cluster: nothing to remove there.', ev.name);
        } else if (ev.t === 'stop') {
          stop = ev.msg; canForce = ev.can_force ? ev.tenant_name || ev.tenant : null;
          if (ev.kind) setRow(row(ev.tenant, ev.kind), 'bad', t('failed'));
        } else if (ev.t === 'local') {
          const el = box.querySelector('[data-row=local]');
          if (ev.s === 'updating') setRow(el, 'run', t('updating…')); else { setRow(el, 'ok', t('done')); doneN++; prog(); }
        } else if (ev.t === 'done') ok = true;
      };
      const plan = Object.fromEntries(st.scan.tenants.filter((x) => x.found || (x.groups || []).some((g) => g.items.length))
        .map((x) => [x.name, Object.fromEntries(x.groups.map((g) => [g.kind, g.items.map((i) => i.id)]))]));
      try { await streamNdjson('/api/sites/teardown/run', Object.assign(payload(), { force: force || {}, plan }), onEvent); }
      catch (err) { stop = stop || t('Lost contact with the app: {0}. Some items may already be removed: look again to see what is left.', err.message); }
      st.running = false;
      if (opts.onBusy) opts.onBusy(false);
      const end = box.querySelector('[data-end]');
      if (ok) {
        bar.style.width = '100%'; bar.style.background = 'var(--green)';
        now.textContent = t('Done.');
        V2.set(end, h`<div class="why" style="border-left-color:var(--green);margin-top:10px"><b>${leftovers ? t('Leftovers removed from the cluster.') : t('The test area was removed from the cluster.')}</b>
          ${t('The site is kept with its results and is now in the recycle bin. Every step is in the delete log.')}</div>
          <div style="display:flex;gap:10px;margin-top:10px"><a class="btn" href="#/recycle">${t('Recycle bin and delete log')}</a>${opts.onDone ? h`<button class="pri" data-a="fin">${t('Close')}</button>` : ''}</div>`);
        end.onclick = (e) => { if (e.target.closest('[data-a=fin]')) opts.onDone(true); };
        return;
      }
      stop = stop || t('The removal ended without finishing. Look again to see what is left.');
      now.textContent = t('Stopped.');
      bar.style.background = 'var(--red)';
      V2.set(end, h`<div class="why" style="border-left-color:var(--red);margin-top:10px">${stop}<div class="small">${t('Nothing after this step was removed. Fix the problem on the cluster, then look again and carry on.')}</div></div>
        <div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:10px">${canForce ? h`<button class="danger" data-a="force">${t('Force remove test area…')}</button>` : ''}
          <button class="pri" data-a="retry">${t('Look again and carry on')}</button></div>
        <div data-force></div>`);
      end.onclick = (e) => {
        const a = e.target.closest('[data-a]'); if (!a) return;
        if (a.dataset.a === 'retry') step2();
        if (a.dataset.a === 'force') forcePanel(end, canForce);
      };
    }

    // The cluster refused to remove the test area, usually because files are left in its folder. Force remove deletes
    // those files too, so the user types "force delete <name>" first (the backend checks the same phrase).
    function forcePanel(end, tname) {
      const phrase = 'force delete ' + tname;
      const fb = end.querySelector('[data-force]');
      V2.set(fb, h`<div class="tile" style="border-color:#7F1D1D;margin-top:10px"><b>${t('Force remove test area {0}', tname)}</b>
        <p class="small">${t('The cluster removes the test area even if files are left in its folder. Those files are deleted for good. Everything else in the test area is already gone. This is written to the delete log.')}</p>
        <label class="fld">${t('Type “{0}” to confirm', phrase)}<input class="in mono" data-f="force" autocomplete="off" spellcheck="false"></label>
        <div style="display:flex;gap:10px;margin-top:10px"><button class="btn" data-fa="cancel">${t('Cancel')}</button><button class="danger" data-fa="go" disabled>${t('Force remove')}</button></div></div>`);
      const inp = fb.querySelector('input'), go = fb.querySelector('[data-fa=go]');
      inp.oninput = () => { go.disabled = inp.value.trim() !== phrase; };
      fb.onclick = (e) => {
        e.stopPropagation();
        const a = e.target.closest('[data-fa]'); if (!a) return;
        if (a.dataset.fa === 'cancel') V2.set(fb, '');
        if (a.dataset.fa === 'go' && inp.value.trim() === phrase) step3({ [tname]: inp.value.trim() });
      };
      inp.focus();
    }
    step1();
    return st;
  }

  /* teardown.dialog(site, opts) → Promise<changed> */
  function teardownDialog(site, opts) {
    opts = opts || {};
    return dialog(h`<div style="display:flex;align-items:center;gap:10px"><h2 style="flex:1">${opts.leftovers ? t('Check the cluster for leftovers of {0}', site.name) : t('Remove the test area of {0}', site.name)}</h2>
        <button class="btn sm" data-x>${t('Close')}</button></div><div data-body style="margin-top:10px;max-height:70vh;overflow:auto"></div>`, (d, close) => {
      d.style.maxWidth = '760px';
      let st = null;
      d.querySelector('[data-x]').onclick = () => { if (st && st.running) { V2.toast(t('Wait until it finishes.')); return; } close(!!(st && st.changed)); };
      st = panel(d.querySelector('[data-body]'), site, Object.assign({}, opts, {
        onBusy: (b) => { if (b) d.dataset.busy = '1'; else delete d.dataset.busy; },
        onDone: (changed) => close(changed) }));
    });
  }
  V2.teardown = { panel, dialog: teardownDialog };

  /* ================= /site/cleanup ================= */
  V2.route('/site/cleanup', { nav: 'cleanup', site: true, title: 'Clean up', render: async (main) => {
    const site = V2.site;
    const [prov, logs, dlog, wb, pd] = await Promise.all([
      V2.get('/api/provision/state', { quiet: true }).catch(() => null),
      V2.get('/api/logs', { quiet: true }).catch(() => ({ logs: [] })),
      V2.get('/api/sites/delete-log', { quiet: true }).catch(() => ({ entries: [] })),
      V2.get('/api/workbench?since=0', { quiet: true }).catch(() => null),
      V2.get('/api/v2/plans', { quiet: true }).catch(() => ({ plans: [] }))]);
    const report = (logs.logs || []).find((l) => l.type === 'report');
    const running = pd.running && pd.running.status === 'running';
    const perf = (logs.logs || []).filter((l) => l.performance);
    const created = (prov && prov.created) || [];
    const past = (dlog.entries || []).filter((e) => e.site === site.name && /done|recycled|local_only/.test(e.action)).slice(0, 6);
    const tenants = site.active_tenants || [];
    const steps = prov ? Object.values(prov.results || {}).filter((r) => created.includes(r.id)) : [];

    V2.set(main, h`${V2.header({ crumb: V2.crumb(t('Look after')), title: t('Clean up'),
      lead: t('When the tests are done, leave the customer’s cluster and machines as you found them.') })}
      <section class="tile" aria-labelledby="bfH"><h2 class="h" id="bfH">${t('Before you clean up')}</h2>
        <div class="row"><span class="dot ${report ? 'ok' : 'warn'}"></span><span style="flex:1">${report ? t('Report made: {0}', V2.fmt.when(report.time || report.mtime)) : t('No report made yet. Make it first: the report needs the results, not the cluster.')}</span>
          ${report ? '' : h`<a class="btn sm" href="#/site/report">${t('Make the report')}</a>`}</div>
        <div class="row"><span class="dot ${running ? 'bad' : 'ok'}"></span><span style="flex:1">${running ? t('A plan is still running. Stop it before you clean up.') : t('No plan is running.')}</span>
          ${running ? h`<a class="btn sm" href="#/site/run">${t('Open live view')}</a>` : ''}</div>
        <div class="row"><span class="dot"></span><span style="flex:1">${t('Save the site as a .zip, with its results, before you remove anything.')}</span>
          <a class="btn sm" href="/api/sites/export?include_results=true" download>${t('Save now')}</a></div></section>

      <section class="tile" aria-labelledby="mbH"><h2 class="h" id="mbH">${t('Test machines')}</h2>
        ${wb && wb.leftover ? h`<p>${t('The last test left mounts, data, services or read-ahead changes on: {0}.', [...new Set((wb.ledger || []).map((x) => x.client))].join(', '))}</p>
          <button class="btn" id="restore">${t('Put machines back')}</button>`
          : h`<p class="muted">${t('Nothing to put back: each test plan puts the machines back when it ends. Installed software (elbencho, fio, VAST NFS driver) is usually kept.')}</p>`}
        <p class="small muted" style="margin-bottom:0">${t('To unmount by hand, use File System > Unmount in')} <a href="#/site/consoles">${t('Consoles')}</a> ${t('(Advanced mode).')}</p></section>

      <section class="tile" aria-labelledby="taH"><h2 class="h" id="taH">${t('Test area on the cluster')}</h2>
        ${tenants.length ? h`<p>${t('This site made test area {0} on {1}. Removing it takes away its test folder, bucket, logins, addresses and limits.', tenants.map((x) => x.name).join(', '), site.vms || '')}</p>`
          : h`<p class="muted">${t('This site has no test area on record. If it made one under another name, type that name below.')}</p>`}
        <div id="td"></div></section>

      <section class="tile adv-only" aria-labelledby="pcH"><h2 class="h" id="pcH">${t('Undo this session’s setup steps')} <span class="pill">${t('advanced')}</span></h2>
        <p class="small">${t('Removes only what the setup steps made in this app session ({0}), in reverse order. Things that were reused are left in place. Use the removal above for a full clean up.', created.join(', ') || t('nothing yet'))}</p>
        <button class="danger" id="provclean"${created.length ? '' : V2.raw(' disabled')}>${t('Undo setup steps…')}</button><div id="provout"></div></section>

      <section class="tile" aria-labelledby="rsH"><h2 class="h" id="rsH">${t('Test results in the app')}</h2>
        <p>${t('{0} test results are saved on this laptop for this site. They are kept after the cluster is cleaned up, so you can still make reports.', perf.length)}</p>
        <button class="danger" id="delres"${(logs.logs || []).length ? '' : V2.raw(' disabled')}>${t('Delete results and logs…')}</button></section>

      <section class="tile" aria-labelledby="hsH"><h2 class="h" id="hsH">${t('What was removed before')}</h2>
        ${past.length ? past.map((e) => h`<div class="row"><span class="small mono" style="width:160px">${V2.fmt.when(e.time)}</span><span>${V2.deleteLogText ? V2.deleteLogText(e) : e.action}</span></div>`)
          : h`<p class="muted">${t('Nothing removed from this site yet.')}</p>`}
        <p class="small muted" style="margin-bottom:0"><a href="#/recycle">${t('Recycle bin and full delete log')}</a> · <a href="#/site/logs">${t('Logs')}</a></p></section>`);

    let leaving = false;
    V2.onLeave(() => { leaving = true; });
    panel(V2.$('#td', main), site, { onDone: () => { if (!leaving) V2.reload(); } });

    const rb = V2.$('#restore', main);
    if (rb) rb.onclick = async () => {
      const ok = await V2.ask({ title: t('Put the machines back?'), ok: t('Put machines back'),
        body: t('Stops leftover test services, deletes the test data the last test wrote, sets read-ahead back and unmounts the test mounts. Results are kept.') });
      if (!ok) return;
      await busy(rb, t('Putting back…'), () => V2.post('/api/workbench/restore')).catch(() => null);
      V2.toast(t('Putting the machines back. This takes a minute.'));
    };
    V2.$('#provclean', main).onclick = async (e) => {
      const typed = await V2.ask({ title: t('Undo the setup steps on the cluster?'), danger: true, ok: t('Undo setup steps'),
        body: t('Deletes on the cluster what the setup steps made: {0}. This can’t be undone.', created.join(', ')), input: t('Type the site name “{0}” to confirm', site.name) });
      if (typed === false) return;
      if (typed.trim() !== site.name) { V2.toast(t('The name did not match, so nothing was removed.'), 'bad'); return; }
      const r = await busy(e.target, t('Removing…'), () => V2.post('/api/provision/cleanup')).catch(() => null);
      if (!r) return;
      V2.set(V2.$('#provout', main), r.results.length ? h`${r.results.map((x) => h`<div class="row"><span class="pill ${x.status === 'passed' ? 'ok' : x.status === 'failed' ? 'bad' : ''}">${t(x.status)}</span>
        ${x.name}<span class="small muted">${x.error || ''}${x.status_code ? ' HTTP ' + x.status_code : ''}</span></div>`)}` : h`<p class="muted">${t('Nothing to undo.')}</p>`);
    };
    V2.$('#delres', main).onclick = async (e) => {
      const typed = await V2.ask({ title: t('Delete all results and logs of {0}?', site.name), danger: true, ok: t('Delete for good'),
        body: V2.plural(perf.length, 'Deletes every log and test result of this site from this laptop ({0} result). Charts and reports can’t be made from them again. Archives are kept. This can’t be undone.', 'Deletes every log and test result of this site from this laptop ({0} results). Charts and reports can’t be made from them again. Archives are kept. This can’t be undone.'),
        input: t('Type the site name “{0}” to confirm', site.name) });
      if (typed === false) return;
      if (typed.trim() !== site.name) { V2.toast(t('The name did not match, so nothing was deleted.'), 'bad'); return; }
      const r = await busy(e.target, t('Deleting…'), () => V2.post('/api/logs/purge', { include_performance: true, keep_plan_files: false })).catch(() => null);
      if (r) { V2.toast(V2.plural(r.runs, 'Deleted {0} log and its results ({1}).', 'Deleted {0} logs and results ({1}).', V2.plural(r.files, '{0} file', '{0} files')), 'ok'); V2.reload(); }
    };
  } });
})();
