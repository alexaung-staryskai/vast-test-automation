/* 2.1.18: the app's own messages (run log, Why lines) in the user's language. Feeds typical run-log lines through
   V2.tmsg with a dictionary that marks every translated template, and fails on any part a pattern should know but
   doesn't. Also checks that every template is a key of every language file.
   Usage: node tests/ui_messages.js */
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');
const keys = new Set(JSON.parse(fs.readFileSync(path.join(root, 'static/v2/i18n/keys.json'), 'utf8')));
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (!ok && detail ? ' | ' + detail : '')); };
const used = new Set();
const V2 = { lang: 'xx', t: (s, ...a) => { used.add(s); let o = '<' + s + '>'; a.forEach((x, i) => { o = o.split('{' + i + '}').join(x); }); return o; } };
global.window = { V2 };
eval(fs.readFileSync(path.join(root, 'static/v2/core.js'), 'utf8').replace(/^[\s\S]*?V2\.areaLabel/m, 'V2.areaLabel').replace(/\}\)\(\);?\s*$/, '').split('V2.unit =')[0]);
eval(fs.readFileSync(path.join(root, 'static/v2/messages.js'), 'utf8'));
const LOG = `Checking the environment
client-01 · Console: demo@192.0.2.11
client-01 · sudo: works
client-01 · Data NIC: ens1f0 → 10.20.0.10 at 200 Gb/s
VMS · Quota: no hard limit
Suggestion · NFSv3: the mount settings already fit this environment
Check passed
Starting elbencho --service on port 1619 on 2 client(s)
Services running; client-01 coordinates
NFSv3: preparing
client-01: localports=ens1f0~ens1f1 (saved on Data ports)
client-01 · mount: mount -o proto=rdma,port=20049,vers=3 10.20.0.10:/demo-view /mnt/vast-bench-nfs3
NFSv3: mounted at /mnt/vast-bench-nfs3 on 2 client(s), read-ahead 16384 KB
NFSv3: writing the dataset - 16 files of 233 GiB (4.0 TB)
Round 1 · NFSv3 dataset (write): elbencho --hostsfile "$HOME/.vast-test-bench/workbench.hosts" -w -t 32 -b 1m /mnt/x/f{1..16}
Round 1: 32.969 GB/s · CPU 3 % · nothing saturated yet - already 194 % of the expected 17 GB/s (the Performance report's expected figure is too low)
NFSv3 Write throughput: tuning until about 22:06, target 33 GB/s
Why · baseline: the dataset write (threads 32, queue depth 1, block size 1m): first figure 32.969 GB/s - the baseline to beat
Round 2 · NFSv3 write throughput · t=64 qd=1 b=1m: elbencho --hostsfile "$HOME/.vast-test-bench/workbench.hosts" -w -t 64 /mnt/x/f{1..16}
Round 2: 45.137 GB/s · latency average 1.48 ms, p99 3.81 ms · client-01: ens1f0 22.6 GB/s, ens1f1 0.0 GB/s · CPU 4 % · client-01's data port ens1f0 (22.6 of 25 GB/s, measured) - ens1f1 carried almost nothing
Why · threads 32 → 64: 45.137 GB/s, +36.9 % - kept (at least 3 % better)
Why · threads 64 → 128: 44.255 GB/s, 2.0 % slower - dropped
Why · block size 1m → 4m: 45.74 GB/s, 1.3 % better but under the 3 % bar - dropped
Why · queue depth 1 → 2: 44.223 GB/s, no better than the best - dropped (not worth the extra load)
Why · kept settings again (confirmation 1 of 2): 29.893 GB/s, -33.8 % against the kept round - far from it; if the other rounds at these settings agree with each other, this one is left out of the steady figure as an outlier
Why · kept settings again (confirmation 2 of 2): 47.128 GB/s, +4.4 % against the kept round - counts toward the steady figure (the median of the rounds at the kept settings)
Why · the rounds at the kept settings varied 36.6 % (more than 10 %) - one more round at the same settings to check (extra 1 of 2)
Why · round 8 (29.893 GB/s) is 35.4 % below the other rounds at the same settings - left out of the steady figure as an outlier. Something else changed during that round (other work on the cluster, the network, the clients)
NFSv3 Write throughput: steady 46.282 GB/s (median of 3 round(s) at threads 64, queue depth 1, block size 1m, varied 4.2 %, 1 outlier(s) left out) · best single round 47.128 GB/s · limit: client-01's data port ens1f0 (22.6 of 25 GB/s, measured) · target reached
Waiting for the cluster to settle before reads: 24.6 TB were written since the last wait, so at least 600 s, then until VMS shows the cluster near idle (under 0.5 GB/s and 2,000 IOPS for 20 s); at most 600 s
Cluster settled: waited 612 s before reads; last 0.12 GB/s and 310 IOPS on the cluster (VMS)
Round 11: 38.282 GB/s · CPU 2 % · probably the cluster: at 109 % of its expected 35 GB/s (an estimate from the Performance report settings, not measured)
NFSv3 Read throughput: steady 37.307 GB/s (median of 3 round(s) at threads 128, queue depth 1, block size 1m, varied 7.9 %) · best single round 38.282 GB/s · limit: probably the cluster: at 107 % of its expected 35 GB/s (an estimate from the Performance report settings, not measured)
NFSv3: comparing with and without spread_reads,spread_writes - the kept settings of 2 goal(s) again, 3 rounds each, without them (remount)
client-01 · mount again: mount -o proto=rdma,port=20049,vers=3 10.20.0.10:/demo-view /mnt/vast-bench-nfs3
NFSv3: remounted without spread_reads,spread_writes on 2 client(s)
Round 20 · NFSv3 write throughput · without spread_reads,spread_writes (1 of 3): elbencho --hostsfile x -w -t 64 /mnt/x/f{1..16}
NFSv3 Write throughput: with spread_reads,spread_writes 45.709 GB/s · without 42.895 GB/s (+6.6 % with them)
Cool-down 30 s (between write and read)
NFSv3: with spread_reads,spread_writes is faster (+6.9 % on average) - keeping with them; remounting as before
Cluster live figures not available: ConnectTimeout - the laptop could not open a connection to the VMS in time - a network problem between this laptop and the VMS (VPN, firewall, a busy management network), not the cluster's load. Trying again every 10 s; the log says when they are back
Cluster live figures are back (they could not be read 3 time(s) before)
client-01: data port ens1f1 carried almost nothing in round 2 (ens1f0 22.6 GB/s, ens1f1 0.0 GB/s) - this machine sends and receives through ens1f0 only, so it tops out at one port's speed. Check that localports lists every data port (Network and mounts › Data ports), that ARP is set there, and that each port is up with an address on the data network
NFSv3: tuning finished
NFSv3: cleaning up
Restoring: 7 change(s) to undo
Restored
Finished - the clients are restored`;
/* a part that stays English must be a name, a command or a figure, not a sentence */
const english = /\b(the|and|of|with|round|rounds|settings|cluster|figure|dropped|kept|steady|machine|waiting|mounted|preparing|finished)\b/i;
let bad = 0;
for (const line of LOG.split('\n')) {
  const out = V2.tmsg(line);
  const left = out.split(' · ').filter((p) => !/^</.test(p.trim()) && english.test(p.replace(/elbencho .*|mount -o .*|\$HOME\S*/g, '')));
  if (left.length) { bad++; console.log('  untranslated part: ' + left.join(' | ') + '\n    in: ' + line.slice(0, 160)); }
}
check('every part of the typical run log has a pattern', !bad, bad + ' line(s)');
const tpl = window.V2.MSG_TEMPLATES || V2.MSG_TEMPLATES;
const missing = tpl.filter((s) => !keys.has(s));
check('every message template is in keys.json', !missing.length, missing.slice(0, 5).join(' / '));
for (const L of ['id', 'ja', 'ko', 'th', 'vi', 'zh-CN', 'zh-TW']) {
  const d = JSON.parse(fs.readFileSync(path.join(root, `static/v2/i18n/${L}.json`), 'utf8'));
  const m = [...keys].filter((k) => !(k in d));
  check(`${L}: every key is translated`, !m.length, m.length + ' missing, e.g. ' + m.slice(0, 3).join(' / '));
  const ph = tpl.filter((k) => d[k] && (k.match(/\{\d\}/g) || []).sort().join() !== (d[k].match(/\{\d\}/g) || []).sort().join());
  check(`${L}: message templates keep their {0} {1} …`, !ph.length, ph.slice(0, 3).join(' / '));
}
console.log(fails ? `${fails} message check(s) failed` : 'all message checks ok');
process.exit(fails ? 1 : 0);
