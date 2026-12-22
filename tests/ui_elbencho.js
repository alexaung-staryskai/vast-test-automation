/* 2.1.13: the "elbencho settings" card under Goals in the plan editor. Makes a plan, checks auto mode greys the
   fields, switches to manual, checks the live total (files × size, threads per machine × machines) and the final
   command, ticks the NFSv3 spread_reads/spread_writes comparison, saves, reloads and checks it all stayed, then
   deletes the plan. Needs jsdom and the app running against the mocks (./run.sh dev/mock-site).
   Usage: JSDOM_PATH=/path/to/jsdom node tests/ui_elbencho.js [base-url] */
const { JSDOM, VirtualConsole } = require(process.env.JSDOM_PATH || 'jsdom');
const base = process.argv[2] || 'http://127.0.0.1:8090';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const api = async (p, o) => (await fetch(new URL(p, base), o)).json();
const send = (m, p, b) => api(p, { method: m, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
const errors = [];

async function open(hash) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdom: ' + (e.message || e)));
  const html = await (await fetch(base + '/')).text();
  const dom = new JSDOM(html, { url: base + '/' + hash, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem('vtb.lang', 'en');
      w.fetch = (u, i) => fetch(new URL(u, base), i);
      w.HTMLDialogElement && (w.HTMLDialogElement.prototype.showModal = function () { this.open = true; });
      w.WebSocket = class { constructor() { setTimeout(() => this.onclose && this.onclose({}), 10); } send() {} close() {} };
      w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.scrollTo = () => {};
    } });
  await new Promise((r) => dom.window.addEventListener('load', r));
  return dom;
}

(async () => {
  const clients = ((await api('/api/v2/plans')).clients || []).slice(0, 2);
  const made = await send('POST', '/api/v2/plans', { plan: { name: 'ui-elbencho-test', tool: 'elbencho', steps: { env_check: false },
    goals: [{ protocol: 'nfs3', area: 'write_tp', target: 5, minutes: 3 }, { protocol: 'nfs3', area: 'read_tp', target: 10, minutes: 3 }],
    settings: { clients } } });
  const id = made.plan && made.plan.id;
  check('a test plan was made', !!id, JSON.stringify(made).slice(0, 300));
  try {
    let dom = await open('#/site/plan/' + id);
    let w = dom.window, doc = w.document;
    const $ = (s) => doc.querySelector(s);
    const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
    const waitFor = async (fn, ms = 10000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { try { v = fn(); } catch (e) { v = null; } if (v) return v; await sleep(150); } return null; };
    let card = await waitFor(() => $('#elbCard'));
    const ver = (await api('/api/version')).running;
    check('the version is at the top of the left navigation (2.1.14)', /^Version \d+\.\d+\.\d+/.test(text($('nav.side #navver')))
      && text($('nav.side #navver')).includes(ver) && $('nav.side').firstElementChild.id === 'navver', text($('#navver')));
    check('the plan editor has an elbencho settings card', !!card && /elbencho settings/.test(text(card)));
    const sections = [...doc.querySelectorAll('main section.tile h2')].map((x) => text(x));
    check('the card comes right after Goals', sections.indexOf('elbencho settings') === sections.indexOf('Goals') + 1, sections.join(' / '));
    check('auto mode is the default and greys the fields', $('input[name=elbmode][value=auto]').checked
      && $('[data-f="settings.elbencho.threads"]').disabled && $('[data-f="settings.elbencho.direct"]').disabled);
    check('auto mode says the app picks the settings per goal', /picks threads, queue depth and block size for each goal/.test(text(card)));
    const man = $('input[name=elbmode][value=manual]');
    man.checked = true; man.dispatchEvent(new w.Event('change', { bubbles: true })); await sleep(400);
    card = $('#elbCard');
    const th = $('[data-f="settings.elbencho.threads"]');
    check('manual mode enables the fields with the starting values', !th.disabled && th.value === '256'
      && $('[data-f="settings.elbencho.iodepth"]').value === '4' && $('[data-f="settings.elbencho.size_g"]').value === '40'
      && $('[data-f="settings.elbencho.block"]').value === '1m' && $('[data-f="settings.elbencho.files"]').value === '100'
      && $('[data-f="settings.elbencho.blockvarpct"]').value === '100' && $('[data-f="settings.elbencho.direct"]').checked);
    check('each field explains itself', /256 on 2 machines is 512 threads/.test(text(card)) && /O_DIRECT/.test(text(card)) && /compression and deduplication/.test(text(card)));
    const live = text($('#elbLive'));
    check('the total data line shows files × size', /100 files × 40 GiB = 3\.91 TiB/.test(live), live);
    check('the total threads line counts threads per machine', /256 per machine × 2 machines = 512 threads/.test(live), live);
    const cmds = () => [...doc.querySelectorAll('#elbCmd .cmd')].map((c) => c.dataset.cmd).join(' | ');
    let cmd = cmds();
    check('the command card shows the final write and read commands', /-w -t 256 -b 1m -s 40g --iodepth 4 --direct --blockvarpct 100/.test(cmd)
      && /-r -t 256 -b 1m -s 40g --iodepth 4 --direct/.test(cmd) && /benchmark-test-files\/nfs3\/file\{1\.\.100\}/.test(cmd), cmd.slice(0, 500));
    const rand = $('[data-f="settings.elbencho.rand"]');
    rand.checked = true; rand.dispatchEvent(new w.Event('change', { bubbles: true }));
    const files = $('[data-f="settings.elbencho.files"]');
    files.value = '50'; files.dispatchEvent(new w.Event('input', { bubbles: true })); await sleep(300);
    check('changing a field updates the total and the command at once', /50 files × 40 GiB = 1\.95 TiB/.test(text($('#elbLive')))
      && /--rand/.test(cmds()) && /file\{1\.\.50\}/.test(cmds()), text($('#elbLive')));
    const ab = $('[data-f="settings.nfs3.spread_ab"]');
    check('the NFSv3 spread_reads/spread_writes comparison is offered, off at first', !!ab && !ab.checked);
    ab.checked = true; ab.dispatchEvent(new w.Event('change', { bubbles: true })); await sleep(400);
    check('ticking the comparison says what it adds', /runs each goal's best settings 3 more times/.test(text($('#elbCard'))));
    doc.querySelector('button[data-act="save"]').click();
    await waitFor(() => $('#dirty') && $('#dirty').hidden, 8000);
    const saved = (await api('/api/v2/plans')).plans.find((p) => p.id === id);
    const e = saved && saved.settings.elbencho;
    check('saved: manual mode and the values', e && e.mode === 'manual' && e.files === 50 && e.rand === true && e.threads === 256, JSON.stringify(e));
    check('saved: the comparison is on', saved && saved.settings.nfs3.spread_ab === true, JSON.stringify(saved && saved.settings.nfs3));
    dom.window.close();
    dom = await open('#/site/plan/' + id); w = dom.window; doc = w.document;
    const $2 = (s) => doc.querySelector(s);
    await waitFor(() => $2('#elbCard'));
    check('after a reload the card is still in manual mode with the saved values', $2('input[name=elbmode][value=manual]').checked
      && $2('[data-f="settings.elbencho.files"]').value === '50' && $2('[data-f="settings.elbencho.rand"]').checked
      && $2('[data-f="settings.nfs3.spread_ab"]').checked);
    const bad = $2('[data-f="settings.elbencho.block"]');
    bad.value = '1x'; bad.dispatchEvent(new w.Event('input', { bubbles: true })); await sleep(200);
    doc.querySelector('button[data-act="save"]').click(); await sleep(1500);
    const again = (await api('/api/v2/plans')).plans.find((p) => p.id === id);
    check('a bad block size is refused and not saved', again.settings.elbencho.block === '1m');
    dom.window.close();
  } finally {
    if (id) await send('DELETE', '/api/v2/plans/' + encodeURIComponent(id));
  }
  const real = errors.filter((e) => !/Could not load|Not implemented/.test(e));
  check('no script errors', !real.length, real.slice(0, 3).join(' | '));
  console.log(fails ? `${fails} check(s) failed` : 'all elbencho settings checks ok');
  process.exit(fails ? 1 : 0);
})();
