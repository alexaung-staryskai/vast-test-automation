/* VAST Test Bench v2: shared widgets used by several screens.
   - V2.progressHtml(pr, now): progress of a running check (bar, step x of y, elapsed time, each machine's state)
   - V2.cmdCard(cmd, o): a command on its own card, one option per line, with Copy and "Show as one line"
   - V2.copyText(text, btn): copies text and says so */
(function () {
  const V2 = window.V2; const t = V2.t; const h = V2.html; const raw = V2.raw;

  /* ---------- copy ---------- */
  V2.copyText = async function (text, btn) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement('textarea'); ta.value = text; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select(); const ok = document.execCommand && document.execCommand('copy'); ta.remove();
        if (!ok) throw new Error('copy');
      }
      if (btn) { const o = btn.textContent; btn.textContent = t('Copied'); setTimeout(() => { if (btn.isConnected) btn.textContent = o; }, 1200); }
      else V2.toast(t('Copied.'), 'ok');
      return true;
    } catch (e) { V2.toast(t('Could not copy: select the text and copy it yourself.'), 'bad'); return false; }
  };

  /* ---------- progress of a running check ---------- */
  const mmss = (s) => { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
  V2.mmss = mmss;
  const M_STATE = {
    waiting: ['', 'waiting'], running: ['run', 'running'], ok: ['ok', 'done'], warn: ['warn', 'done, with warnings'],
    fail: ['bad', 'failed'], skipped: ['', 'skipped'],
  };
  /* pr = {started, finished, done, total, step, machines: {name: waiting|running|ok|warn|fail|skipped}}; now = the server's clock */
  V2.progressHtml = function (pr, now, o) {
    if (!pr || !pr.started) return '';
    o = o || {};
    const total = Math.max(1, +pr.total || 1), done = Math.min(total, Math.max(0, +pr.done || 0));
    const pct = Math.round(done / total * 100);
    const live = !pr.finished;
    const skew = (now || Date.now() / 1000) - Date.now() / 1000;          // server clock minus this browser's clock
    const el = live ? ((now || Date.now() / 1000) - pr.started) : (pr.finished - pr.started);
    const names = Object.keys(pr.machines || {});
    const label = o.label || t('Check progress');
    return h`<div class="prog${live ? ' live' : ''}">
      <div class="prog-top"><span class="small"><b>${live ? t('Step {0} of {1}', Math.min(done + 1, total), total) : t('Finished')}</b>
        <span class="prog-step" aria-live="polite">${live && pr.step ? ' · ' + pr.step : ''}</span></span>
        <span class="small muted mono" ${live ? raw(`data-since="${+pr.started}" data-skew="${skew.toFixed(3)}"`) : ''}>${live ? t('{0} elapsed', mmss(el)) : t('took {0}', mmss(el))}</span></div>
      <div class="bar prog-bar" role="progressbar" aria-label="${label}" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${done}" aria-valuetext="${t('{0} of {1} steps done', done, total)}"><i style="width:${pct}%"></i></div>
      ${names.length ? h`<div class="prog-m">${names.map((n) => { const st = M_STATE[pr.machines[n]] || M_STATE.waiting;
        return h`<span class="prog-chip ${pr.machines[n] || 'waiting'}">${pr.machines[n] === 'running' ? raw('<i class="spin" aria-hidden="true"></i>') : h`<span class="dot ${st[0]}"></span>`}<b>${n}</b> <span class="muted">${t(st[1])}</span></span>`; })}</div>` : ''}
    </div>`;
  };
  /* one clock for every "elapsed" figure on the screen */
  setInterval(() => {
    document.querySelectorAll('[data-since]').forEach((e) => {
      const since = +e.dataset.since, skew = +e.dataset.skew || 0;
      e.textContent = t('{0} elapsed', mmss(Date.now() / 1000 + skew - since));
    });
  }, 1000);

  /* ---------- commands on a card ---------- */
  /* Splits a shell command into words; quotes, $(…) and {…} stay inside their word. */
  V2.cmdWords = function (cmd) {
    const s = String(cmd || ''); const out = []; let cur = '', q = null, depth = 0, i = 0;
    const push = () => { if (cur) out.push(cur); cur = ''; };
    while (i < s.length) {
      const c = s[i];
      if (q) { cur += c; if (c === '\\' && q === '"' && i + 1 < s.length) { cur += s[++i]; } else if (c === q) q = null; i++; continue; }
      if (c === '"' || c === "'") { q = c; cur += c; i++; continue; }
      if (c === '$' && (s[i + 1] === '(' || s[i + 1] === '{')) { depth++; cur += c + s[i + 1]; i += 2; continue; }
      if (depth && (c === '(' || c === '{')) { depth++; cur += c; i++; continue; }
      if (depth && (c === ')' || c === '}')) { depth--; cur += c; i++; continue; }
      if (depth) { cur += c; i++; continue; }
      if (c === '\\' && s[i + 1] === '\n') { i += 2; continue; }               // an existing line break
      if (/\s/.test(c)) { push(); i++; continue; }
      if ((c === '&' && s[i + 1] === '&') || (c === '|' && s[i + 1] === '|')) { push(); out.push(c + c); i += 2; continue; }
      if (c === ';' || c === '|') { push(); out.push(c); i++; continue; }
      cur += c; i++;
    }
    push();
    return out;
  };
  const OPS = new Set(['&&', '||', ';', '|']);
  /* options that take no value, so the word after them is not theirs */
  const NOVAL = new Set(['-r', '-w', '-d', '-D', '-F', '-R', '-J', '-p', '-v', '-u', '--read', '--write', '--mkdirs', '--direct', '--nolive', '--delfiles',
    '--deldirs', '--rand', '--lat', '--dryrun', '--norandalign', '--live1', '--nodelerr', '--sync', '--dropcache', '--cpu', '--allelapsed',
    '--infloop', '--rotatehosts', '--reverse', '--json', '--group_reporting', '--time_based', '--version', '--help', '--no-verify-ssl', '--recursive']);
  const isOpt = (w) => /^--?[A-Za-z]/.test(w);
  /* The command as lines: the program and its first words, then one option (with its value) per line. */
  V2.cmdLines = function (cmd) {
    const words = V2.cmdWords(cmd); const segs = [[]];
    words.forEach((w) => { if (OPS.has(w)) segs.push([w]); else segs[segs.length - 1].push(w); });
    const lines = [];
    segs.filter((sg) => sg.length).forEach((sg) => {
      // a short part (up to 4 options, like "mkdir -p /mnt/x" or a mount) stays on one line
      if (sg.filter(isOpt).length <= 4) { lines.push(sg.join(' ')); return; }
      let cur = []; let seenOpt = false;
      const flush = () => { if (cur.length) lines.push(cur.join(' ')); cur = []; };
      for (let i = 0; i < sg.length; i++) {
        const w = sg[i];
        if (isOpt(w)) {
          if (cur.length && (seenOpt || cur.some((x) => !OPS.has(x)))) flush();
          cur.push(w); seenOpt = true;
          const nx = sg[i + 1];
          if (!w.includes('=') && !NOVAL.has(w) && nx != null && !isOpt(nx)) { cur.push(nx); i++; }
          flush(); continue;
        }
        cur.push(w);   // the program and its first words, or the words after the options
      }
      flush();
    });
    return lines;
  };
  const toolOf = (cmd) => { const w = V2.cmdWords(cmd).filter((x) => !OPS.has(x));
    const names = ['elbencho', 'fio', 'iperf3', 'mount', 'vperfcheck', 'tracepath', 'aws'];
    for (const x of w) { const b = x.replace(/^['"]|['"]$/g, '').split('/').pop(); if (names.includes(b) || /^vperfcheck/.test(b)) return /^vperfcheck/.test(b) ? 'vperfcheck' : b; }
    return ''; };
  /* the main settings in plain words */
  V2.cmdKeys = function (cmd) {
    const tool = toolOf(cmd); const w = V2.cmdWords(cmd); const out = [];
    const val = (names) => { for (let i = 0; i < w.length; i++) { const a = w[i];
      for (const n of names) { if (a === n && w[i + 1] && !isOpt(w[i + 1])) return w[i + 1]; if (a.startsWith(n + '=')) return a.slice(n.length + 1); } } return null; };
    const has = (names) => w.some((a) => names.includes(a));
    const unq = (v) => String(v).replace(/^['"]|['"]$/g, '');
    if (tool === 'elbencho') {
      if (has(['-w', '--write'])) out.push(t('writes')); if (has(['-r', '--read'])) out.push(t('reads'));
      let v; if ((v = val(['-t', '--threads']))) out.push(t('{0} threads per machine', unq(v)));
      if ((v = val(['-b', '--block']))) out.push(t('block size {0}', unq(v)));
      if ((v = val(['-s', '--size']))) out.push(t('file size {0}', unq(v)));
      if ((v = val(['--iodepth']))) out.push(t('queue depth {0}', unq(v)));
      if (has(['--direct'])) out.push(t('direct I/O, no client cache'));
      if ((v = val(['--timelimit']))) out.push(t('stops after {0} s', unq(v)));
    } else if (tool === 'fio') {
      let v; if ((v = val(['--rw']))) out.push(t('pattern {0}', unq(v)));
      if ((v = val(['--numjobs']))) out.push(unq(v) === '$(nproc)' ? t('one job per CPU core') : t('{0} jobs', unq(v)));
      if ((v = val(['--bs']))) out.push(t('block size {0}', unq(v)));
      if ((v = val(['--size'])) && !/\$/.test(v)) out.push(t('file size {0}', unq(v)));
      if ((v = val(['--iodepth']))) out.push(t('queue depth {0}', unq(v)));
      if (val(['--direct']) === '1') out.push(t('direct I/O, no client cache'));
      if ((v = val(['--runtime']))) out.push(t('runs {0} s', unq(v)));
    } else if (tool === 'iperf3') {
      let v; if ((v = val(['-P', '--parallel']))) out.push(t('{0} parallel streams', unq(v)));
      if ((v = val(['-t', '--time']))) out.push(t('{0} seconds', unq(v)));
      if (has(['-R', '--reverse'])) out.push(t('reverse direction'));
    } else if (tool === 'mount') {
      const o = unq(val(['-o']) || '');
      o.split(',').forEach((p) => { const [k, x] = p.split('=');
        if (k === 'vers') out.push(t('NFS version {0}', x)); else if (k === 'nconnect') out.push(t('{0} connections per mount', x));
        else if (k === 'proto') out.push(x === 'rdma' ? t('RDMA transport') : t('TCP transport')); else if (k === 'port') out.push(t('port {0}', x)); });
    }
    return out;
  };
  const lineHtml = (line) => V2.cmdWords(line).map((w) => OPS.has(w) ? h`<span class="cmd-op">${w}</span>` : isOpt(w) ? h`<span class="cmd-opt">${w}</span>` : h`${w}`)
    .reduce((a, x, i) => h`${a}${i ? ' ' : ''}${x}`, '');
  const bodyHtml = (cmd, one) => {
    if (one) return lineHtml(cmd);
    const ls = V2.cmdLines(cmd);
    return h`${ls.map((l, i) => h`${i ? raw('\n  ') : ''}${lineHtml(l)}${i < ls.length - 1 ? raw(' <span class="cmd-cont">\\</span>') : ''}`)}`;
  };
  /* o = {title, keys:false, id} */
  /* 2.1.14: every command card follows one choice, kept through a refresh: one line, or one option per line */
  const ALL_KEY = 'vtb.v2.cmdOneLine';
  V2.cmdAllOne = () => localStorage.getItem(ALL_KEY) === '1';
  /* 2.1.16: the marks of a round: baseline, and spread_reads / spread_writes on its mount */
  V2.roundMarks = (r) => {
    const out = [];
    if (r && r.kind === 'baseline') out.push(h`<span class="pill base" title="${t('The goal\'s first measurement: the starting settings every later round is compared with.')}">${t('baseline')}</span>`);
    const sp = r && r.spread;
    if (sp && (sp.reads || sp.writes)) {
      const txt = sp.reads && sp.writes ? 'spread_reads + spread_writes' : sp.reads ? 'spread_reads' : 'spread_writes';
      out.push(h`<span class="pill spread" title="${t('The mount had these options during this round.')}">${txt}</span>`);
    }
    if (r && r.outlier) out.push(h`<span class="pill bad" title="${t('Far from the other rounds at the same settings, so it is left out of the steady figure.')}">${t('outlier')}</span>`);
    if (r && r.kind === 'spread_ab') out.push(h`<span class="pill" title="${t('A round of the comparison with and without spread_reads and spread_writes.')}">${t('comparison')}</span>`);
    return out.length ? h`<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:3px">${out}</div>` : '';
  };
  /* 2.1.17: each data port's traffic in a round, per machine; a port that carried almost nothing in red */
  V2.portLine = (r) => {
    const pts = r && r.ports; if (!pts) return '';
    const rows = Object.entries(pts).filter(([, x]) => x && Object.keys(x).length);
    if (!rows.length) return '';
    return h`<div class="small mono" style="margin-top:3px">${rows.map(([m, x]) => { const top = Math.max(...Object.values(x));
      return h`<div>${m}: ${Object.entries(x).map(([d, v]) => h`<span style="${top >= 1 && v < 0.1 * top ? 'color:var(--red)' : ''}">${d} ${v} GB/s</span>`).reduce((a, b) => h`${a} · ${b}`)}</div>`; })}</div>`;
  };
  V2.roundLegend = () => h`<div class="small muted" style="display:flex;gap:14px;flex-wrap:wrap;margin-top:8px">
    <span><span class="pill base">${t('baseline')}</span> ${t('the goal\'s first measurement, highlighted')}</span>
    <span><span class="pill spread">spread_reads + spread_writes</span> ${t('the mount had these options in that round')}</span>
    <span><span class="pill">${t('comparison')}</span> ${t('a round of the with / without spread_reads and spread_writes comparison')}</span>
    <span><span class="pill bad">${t('outlier')}</span> ${t('left out of the steady figure')}</span>
    <span>${t('Under Limited by: each data port\'s traffic in that round, measured on the machine (red: almost nothing)')}</span></div>`;
  V2.cmdAllButtons = function () {
    return h`<span class="cmd-all" role="group" aria-label="${t('All commands')}"><button type="button" class="btn sm" data-cmd-all="one" aria-pressed="${V2.cmdAllOne()}">${t('Show all as one line')}</button>
      <button type="button" class="btn sm" data-cmd-all="multi" aria-pressed="${!V2.cmdAllOne()}">${t('Show all as multiline')}</button></span>`;
  };
  V2.cmdCard = function (cmd, o) {
    o = o || {};
    if (!cmd) return '';
    const lines = V2.cmdLines(cmd); const long = lines.length > 1 && !V2.cmdAllOne();
    const keys = o.keys === false ? [] : V2.cmdKeys(cmd);
    const tool = toolOf(cmd);
    return h`<div class="cmd"${o.id ? raw(` id="${V2.esc(o.id)}"`) : ''} data-cmd="${cmd}">
      <div class="cmd-bar"><span class="cmd-tool">${o.title || tool || t('Command')}</span><span style="flex:1"></span>
        ${lines.length > 1 ? h`<button type="button" class="btn sm" data-cmd-one aria-pressed="${!long}">${long ? t('Show as one line') : t('Show one option per line')}</button>` : ''}
        <button type="button" class="btn sm" data-cmd-copy aria-label="${t('Copy the command')}">${t('Copy')}</button></div>
      <pre class="cmd-body" tabindex="0">${bodyHtml(cmd, !long)}</pre>
      ${keys.length ? h`<div class="cmd-keys" aria-label="${t('What the main settings mean')}">${keys.map((k) => h`<span>${k}</span>`)}</div>` : ''}
    </div>`;
  };
  document.addEventListener('click', (e) => {
    const all = e.target.closest && e.target.closest('[data-cmd-all]');
    if (all) {
      const one = all.dataset.cmdAll === 'one';
      localStorage.setItem(ALL_KEY, one ? '1' : '0');
      document.querySelectorAll('[data-cmd-all]').forEach((x) => x.setAttribute('aria-pressed', String((x.dataset.cmdAll === 'one') === one)));
      document.querySelectorAll('.cmd').forEach((card) => {
        const b = card.querySelector('[data-cmd-one]'); if (!b) return;
        b.setAttribute('aria-pressed', String(one)); b.textContent = one ? t('Show one option per line') : t('Show as one line');
        V2.set(card.querySelector('.cmd-body'), bodyHtml(card.dataset.cmd || '', one));
      });
      return;
    }
    const c = e.target.closest && e.target.closest('[data-cmd-copy]');
    if (c) { const card = c.closest('.cmd'); if (card) V2.copyText(card.dataset.cmd || '', c); return; }
    const b = e.target.closest && e.target.closest('[data-cmd-one]');
    if (b) { const card = b.closest('.cmd'); if (!card) return;
      const one = b.getAttribute('aria-pressed') !== 'true';
      b.setAttribute('aria-pressed', String(one)); b.textContent = one ? t('Show one option per line') : t('Show as one line');
      V2.set(card.querySelector('.cmd-body'), bodyHtml(card.dataset.cmd || '', one)); }
  });
})();
