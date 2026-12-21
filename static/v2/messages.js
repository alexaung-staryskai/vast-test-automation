/* VAST Test Bench 2 - messages from the app in the user's language (2.1.18).
   The app writes its run log, Why lines and check details in English. V2.tmsg() splits a message at " · " and
   translates each known part with the patterns below; a part no pattern knows stays in English (names, commands,
   figures). Each template is an English key of i18n/<lang>.json. A group listed in `sub` is translated again
   (it is itself a message part). Patterns are tried in order: put the specific ones first. */
(function () {
  const V2 = window.V2;
  const N = '([\\d.,]+)';                  // a number as the app prints it
  const U = '(GB/s|IOPS)';
  const P = '(NFSv3|NFSv4\\.1|S3)';
  const AREA = '(Read throughput|Write throughput|Read IOPS|Write IOPS|read throughput|write throughput|read IOPS|write IOPS)';
  const re = (s) => new RegExp('^' + s + '$');
  /* [pattern, template, groups to translate again, groups that are labels (translated as keys)] */
  const M = [
    // ---- round reasons (Why lines)
    [re('(.+): first figure (\\S+) ' + U + ' - the baseline to beat'), '{0}: first figure {1} {2} - the baseline to beat', [0]],
    [re('(.+): (\\S+) ' + U + ', ([+-][\\d.]+) % - kept \\(at least 3 % better\\)'), '{0}: {1} {2}, {3} % - kept (at least 3 % better)', [0]],
    [re('(.+): (\\S+) ' + U + ', ([\\d.]+) % slower - dropped'), '{0}: {1} {2}, {3} % slower - dropped', [0]],
    [re('(.+): (\\S+) ' + U + ', ([\\d.]+) % better but under the 3 % bar - dropped \\(not worth the extra load\\)'), '{0}: {1} {2}, {3} % better but under the 3 % bar - dropped (not worth the extra load)', [0]],
    [re('(.+): (\\S+) ' + U + ', ([\\d.]+) % better but under the 3 % bar - dropped'), '{0}: {1} {2}, {3} % better but under the 3 % bar - dropped', [0]],
    [re('(.+): (\\S+) ' + U + ', no better than the best - dropped \\(not worth the extra load\\)'), '{0}: {1} {2}, no better than the best - dropped (not worth the extra load)', [0]],
    [re('(.+): (\\S+) ' + U + ', no better than the best - dropped'), '{0}: {1} {2}, no better than the best - dropped', [0]],
    [re('(.+): (\\S+) ' + U + ', ([+-][\\d.]+) % against the kept round - counts toward the steady figure \\(the median of the rounds at the kept settings\\)'), '{0}: {1} {2}, {3} % against the kept round - counts toward the steady figure (the median of the rounds at the kept settings)', [0]],
    [re('(.+): (\\S+) ' + U + ', ([+-][\\d.]+) % against the kept round - far from it; if the other rounds at these settings agree with each other, this one is left out of the steady figure as an outlier'), '{0}: {1} {2}, {3} % against the kept round - far from it; if the other rounds at these settings agree with each other, this one is left out of the steady figure as an outlier', [0]],
    [re('(.+): (\\S+) ' + U + ', ([+-][\\d.]+) % against direct I/O - shown apart; the goal\'s figure stays direct I/O, because buffered reads can come from the client\'s memory'), '{0}: {1} {2}, {3} % against direct I/O - shown apart; the goal\'s figure stays direct I/O, because buffered reads can come from the client\'s memory', [0]],
    [re('(.+): (\\S+) ' + U + ', ([+-][\\d.]+) % against the best before - kept, because every later round uses the new mount'), '{0}: {1} {2}, {3} % against the best before - kept, because every later round uses the new mount', [0]],
    [re('(.+): no result - dropped'), '{0}: no result - dropped', [0]],
    // ---- what a round changed
    [re('threads (\\d+) → (\\d+)'), 'threads {0} → {1}'],
    [re('queue depth (\\d+) → (\\d+)'), 'queue depth {0} → {1}'],
    [re('block size (\\S+) → (\\S+)'), 'block size {0} → {1}'],
    [re('nconnect (\\d+) → (\\d+) \\(remount\\)'), 'nconnect {0} → {1} (remount)'],
    [re('baseline \\(threads (\\d+), queue depth (\\d+), block size (\\S+)\\)'), 'baseline (threads {0}, queue depth {1}, block size {2})'],
    [re('baseline: the dataset write \\(threads (\\d+), queue depth (\\d+), block size (\\S+)\\)'), 'baseline: the dataset write (threads {0}, queue depth {1}, block size {2})'],
    [re('kept settings again \\(confirmation (\\d+) of (\\d+)\\)'), 'kept settings again (confirmation {0} of {1})'],
    [re('kept settings again \\(extra check (\\d+) of (\\d+)\\)'), 'kept settings again (extra check {0} of {1})'],
    [re('kept settings again \\(steady state\\)'), 'kept settings again (steady state)'],
    [re('manual elbencho settings: the plan\'s settings are measured as they are \\(no tuning of threads, queue depth or block size\\)'), 'manual elbencho settings: the plan\'s settings are measured as they are (no tuning of threads, queue depth or block size)'],
    [re('the rounds at the kept settings varied ([\\d.]+) % \\(more than ([\\d.]+) %\\) - one more round at the same settings to check \\(extra (\\d+) of (\\d+)\\)'), 'the rounds at the kept settings varied {0} % (more than {1} %) - one more round at the same settings to check (extra {2} of {3})'],
    [re('round (\\d+) \\((.+)\\) is ([\\d.]+) % below the other rounds at the same settings - left out of the steady figure as an outlier\\. Something else changed during that round \\(other work on the cluster, the network, the clients\\)'), 'round {0} ({1}) is {2} % below the other rounds at the same settings - left out of the steady figure as an outlier. Something else changed during that round (other work on the cluster, the network, the clients)'],
    [re('round (\\d+) \\((.+)\\) is ([\\d.]+) % above the other rounds at the same settings - left out of the steady figure as an outlier\\. Something else changed during that round \\(other work on the cluster, the network, the clients\\)'), 'round {0} ({1}) is {2} % above the other rounds at the same settings - left out of the steady figure as an outlier. Something else changed during that round (other work on the cluster, the network, the clients)'],
    [re('Why'), 'Why'],
    // ---- rounds
    [re('Round (\\d+): (.+)'), 'Round {0}: {1}'],
    [re('Round (\\d+) failed: (.+)'), 'Round {0} failed: {1}'],
    [re('Round (\\d+)'), 'Round {0}'],
    [re(P + ' dataset \\(write\\)'), '{0} dataset (write)'],
    [re(P + ' dataset \\(write\\): (.+)'), '{0} dataset (write): {1}'],
    [re('(with|without) spread_reads,spread_writes \\((\\d+) of (\\d+)\\): (.+)'), '{0} spread_reads,spread_writes ({1} of {2}): {3}', [], [0]],
    [re(P + ' ' + AREA), '{0} {1}', [], [1]],
    [re('CPU (\\d+) %'), 'CPU {0} %'],
    [re('latency average (.+), p99 (.+)'), 'latency average {0}, p99 {1}'],
    // ---- what limited a round
    [re("clients' network \\(([\\d.]+) of ([\\d.]+) GB/s per client\\)"), "clients' network ({0} of {1} GB/s per client)"],
    [re('client CPU \\((\\d+) %\\)'), 'client CPU ({0} %)'],
    [re('QoS limit'), 'QoS limit'],
    [re('nothing saturated yet \\(client CPU, network, QoS, cluster\\) - more parallelism may help'), 'nothing saturated yet (client CPU, network, QoS, cluster) - more parallelism may help'],
    [re("nothing saturated yet - already (\\d+) % of the expected ([\\d.]+) GB/s \\(the Performance report's expected figure is too low\\)"), "nothing saturated yet - already {0} % of the expected {1} GB/s (the Performance report's expected figure is too low)"],
    [re('probably the cluster: at (\\d+) % of its expected ([\\d.]+) GB/s \\(an estimate from the Performance report settings, not measured\\)'), 'probably the cluster: at {0} % of its expected {1} GB/s (an estimate from the Performance report settings, not measured)'],
    [re('cluster \\(at (\\d+) % of its expected ([\\d.]+) GB/s\\)'), 'cluster (at {0} % of its expected {1} GB/s)'],
    [re("(\\S+)'s data port (\\S+) \\(([\\d.]+) of ([\\d.]+) GB/s, measured\\) - (.+) carried almost nothing"), "{0}'s data port {1} ({2} of {3} GB/s, measured) - {4} carried almost nothing"],
    [re("(\\S+)'s data port (\\S+) \\(([\\d.]+) of ([\\d.]+) GB/s, measured\\)"), "{0}'s data port {1} ({2} of {3} GB/s, measured)"],
    // ---- goal summary
    [re(P + ' ' + AREA + ': steady (\\S+ (?:GB/s|IOPS)) \\(median of (\\d+) round\\(s\\) at threads (\\d+), queue depth (\\d+), block size (\\S+)(, varied [\\d.]+ %|, not confirmed)(, \\d+ outlier\\(s\\) left out)?\\)'),
      '{0} {1}: steady {2} (median of {3} round(s) at threads {4}, queue depth {5}, block size {6}{7}{8})', [7, 8], [1]],
    [re(', varied ([\\d.]+) %'), ', varied {0} %'],
    [re(', not confirmed'), ', not confirmed'],
    [re(', (\\d+) outlier\\(s\\) left out'), ', {0} outlier(s) left out'],
    [re('best single round (.+)'), 'best single round {0}'],
    [re('limit: (.+)'), 'limit: {0}', [0]],
    [re('target reached'), 'target reached'],
    [re('target reached, but not consistent \\(the rounds varied more than ([\\d.]+) %\\)'), 'target reached, but not consistent (the rounds varied more than {0} %)'],
    [re(P + ' ' + AREA + ': tuning until about (\\S+), target (.+)'), '{0} {1}: tuning until about {2}, target {3}', [], [1]],
    [re(P + ' ' + AREA + ': tuning until about (\\S+) plus cool-downs'), '{0} {1}: tuning until about {2} plus cool-downs', [], [1]],
    [re(P + ' ' + AREA + ': tuning until about (\\S+)'), '{0} {1}: tuning until about {2}', [], [1]],
    // ---- protocol steps
    [re(P + ': preparing'), '{0}: preparing'],
    [re(P + ': cleaning up'), '{0}: cleaning up'],
    [re(P + ': tuning finished'), '{0}: tuning finished'],
    [re(P + ': mounted at (\\S+) on (\\d+) client\\(s\\), read-ahead (\\d+) KB'), '{0}: mounted at {1} on {2} client(s), read-ahead {3} KB'],
    [re(P + ': writing the dataset - (\\d+) files of (\\d+) GiB \\((.+)\\)'), '{0}: writing the dataset - {1} files of {2} GiB ({3})'],
    [re(P + ': writing the dataset - (\\d+) objects of (\\d+) GiB \\((.+)\\)'), '{0}: writing the dataset - {1} objects of {2} GiB ({3})'],
    [re(P + ': remounted with nconnect=(\\d+) on (\\d+) client\\(s\\)'), '{0}: remounted with nconnect={1} on {2} client(s)'],
    [re(P + ': comparing with and without spread_reads,spread_writes - the kept settings of (\\d+) goal\\(s\\) again, (\\d+) rounds each, (with|without) them \\(remount\\)'), '{0}: comparing with and without spread_reads,spread_writes - the kept settings of {1} goal(s) again, {2} rounds each, {3} them (remount)', [], [3]],
    [re(P + ': remounted (with|without) spread_reads,spread_writes on (\\d+) client\\(s\\)'), '{0}: remounted {1} spread_reads,spread_writes on {2} client(s)', [], [1]],
    [re(P + ' ' + AREA + ': with spread_reads,spread_writes (.+)'), '{0} {1}: with spread_reads,spread_writes {2}', [], [1]],
    [re('without (\\S+ (?:GB/s|IOPS)) \\(([+-]?[\\d.]+) % with them\\)'), 'without {0} ({1} % with them)'],
    [re(P + ': (with|without) spread_reads,spread_writes is faster \\(\\+([\\d.]+) % on average\\) - the plan\'s next run mounts that way'), '{0}: {1} spread_reads,spread_writes is faster (+{2} % on average) - the plan\'s next run mounts that way', [], [1]],
    [re(P + ': (with|without) spread_reads,spread_writes is faster \\(\\+([\\d.]+) % on average\\) - keeping (with|without) them; remounting as before'), '{0}: {1} spread_reads,spread_writes is faster (+{2} % on average) - keeping {3} them; remounting as before', [], [1, 3]],
    [re(P + ': no clear difference \\(under 3 % on average either way\\) - keeping (with|without) spread_reads,spread_writes; remounting as before'), '{0}: no clear difference (under 3 % on average either way) - keeping {1} spread_reads,spread_writes; remounting as before', [], [1]],
    [re(P + ': spread_reads/spread_writes comparison skipped - these options need the VAST NFS driver on every client'), '{0}: spread_reads/spread_writes comparison skipped - these options need the VAST NFS driver on every client'],
    // ---- waits
    [re('Cool-down (\\d+) s \\((.+)\\)'), 'Cool-down {0} s ({1})', [], [1]],
    [re('Waiting for the cluster to settle before reads: ([\\d.,]+) TB were written since the last wait, so at least (\\d+) s, then until VMS shows the cluster near idle \\(under ([\\d.]+) GB/s and ([\\d,]+) IOPS for (\\d+) s\\); at most (\\d+) s'),
      'Waiting for the cluster to settle before reads: {0} TB were written since the last wait, so at least {1} s, then until VMS shows the cluster near idle (under {2} GB/s and {3} IOPS for {4} s); at most {5} s'],
    [re('Cluster settled: waited (\\d+) s before reads; last ([\\d.]+) GB/s and ([\\d,]+) IOPS on the cluster \\(VMS\\)'), 'Cluster settled: waited {0} s before reads; last {1} GB/s and {2} IOPS on the cluster (VMS)'],
    [re('Waited the longest (\\d+) s before reads; the cluster still showed ([\\d.]+) GB/s and ([\\d,]+) IOPS on the cluster \\(VMS\\), so other work on it may lower the reads'), 'Waited the longest {0} s before reads; the cluster still showed {1} GB/s and {2} IOPS on the cluster (VMS), so other work on it may lower the reads'],
    [re("The cluster's live figures could not be read \\((\\S+): (\\d+) tries\\) - waiting the plan's write-to-read cool-down instead"), "The cluster's live figures could not be read ({0}: {1} tries) - waiting the plan's write-to-read cool-down instead"],
    [re("The cluster's live figures are not available here, so the wait before reads is the plan's write-to-read cool-down \\((\\d+) s\\)"), "The cluster's live figures are not available here, so the wait before reads is the plan's write-to-read cool-down ({0} s)"],
    [re('Cluster live figures are back \\(they could not be read (\\d+) time\\(s\\) before\\)'), 'Cluster live figures are back (they could not be read {0} time(s) before)'],
    [re('Cluster live figures not available: (\\S+) - the laptop could not open a connection to the VMS in time - a network problem between this laptop and the VMS \\(VPN, firewall, a busy management network\\), not the cluster\'s load\\. Trying again every 10 s; the log says when they are back'),
      'Cluster live figures not available: {0} - the laptop could not open a connection to the VMS in time - a network problem between this laptop and the VMS (VPN, firewall, a busy management network), not the cluster\'s load. Trying again every 10 s; the log says when they are back'],
    [re('Cluster live figures not available: (\\S+) - (.+)\\. Trying again every 10 s; the log says when they are back'), 'Cluster live figures not available: {0} - {1}. Trying again every 10 s; the log says when they are back'],
    // ---- services, mounts, the end
    [re('Starting elbencho --service on port (\\d+) on (\\d+) client\\(s\\)'), 'Starting elbencho --service on port {0} on {1} client(s)'],
    [re('Services running; (\\S+) coordinates'), 'Services running; {0} coordinates'],
    [re('mount: (.+)'), 'mount: {0}'],
    [re('mount again: (.+)'), 'mount again: {0}'],
    [re('localports=(\\S+) \\(saved on Data ports\\)'), 'localports={0} (saved on Data ports)'],
    [re('(\\S+): localports=(\\S+) \\(saved on Data ports\\)'), '{0}: localports={1} (saved on Data ports)'],
    [re('(\\S+): fewer than two data ports found - mounting without localports'), '{0}: fewer than two data ports found - mounting without localports'],
    [re("(\\S+): data port (.+) carried almost nothing in round (\\d+) \\((.+)\\) - this machine sends and receives through (\\S+) only, so it tops out at one port's speed\\. Check that localports lists every data port \\(Network and mounts › Data ports\\), that ARP is set there, and that each port is up with an address on the data network"),
      "{0}: data port {1} carried almost nothing in round {2} ({3}) - this machine sends and receives through {4} only, so it tops out at one port's speed. Check that localports lists every data port (Network and mounts › Data ports), that ARP is set there, and that each port is up with an address on the data network"],
    [re('Checking the environment'), 'Checking the environment'],
    [re('Check passed'), 'Check passed'],
    [re('Check: (\\d+) problem\\(s\\) to fix'), 'Check: {0} problem(s) to fix'],
    [re('Check stopped'), 'Check stopped'],
    [re('Suggestion'), 'Suggestion'],
    [re('Estimate'), 'Estimate'],
    [re(P + ': the mount settings already fit this environment'), '{0}: the mount settings already fit this environment'],
    [re('Restoring: (\\d+) change\\(s\\) to undo'), 'Restoring: {0} change(s) to undo'],
    [re('Restored'), 'Restored'],
    [re('(\\d+) change\\(s\\) could not be undone'), '{0} change(s) could not be undone'],
    [re('Finished - the clients are restored'), 'Finished - the clients are restored'],
    [re('Stopped - the clients are restored'), 'Stopped - the clients are restored'],
    [re('Stop requested: stopping and restoring the clients'), 'Stop requested: stopping and restoring the clients'],
    [re('Moving on to the next protocol after this round'), 'Moving on to the next protocol after this round'],
    [re('Moving on to the next target area after this round'), 'Moving on to the next target area after this round'],
    [re('Proposal: (.+) - waiting for your answer'), 'Proposal: {0} - waiting for your answer'],
    [re('Remount approved'), 'Remount approved'],
    [re('Remount skipped'), 'Remount skipped'],
    [re('Failed: (.+)'), 'Failed: {0}'],
    [re("elbencho on these machines does not list --blockvarpct, so the writes run without it \\(elbencho's own default applies\\); a newer elbencho adds it"), "elbencho on these machines does not list --blockvarpct, so the writes run without it (elbencho's own default applies); a newer elbencho adds it"],
    [re('elbencho on these machines does not list --latpercent9s, so the rounds run without latency figures; a newer elbencho adds it'), 'elbencho on these machines does not list --latpercent9s, so the rounds run without latency figures; a newer elbencho adds it'],
  ];
  /* words that stand inside a template: translated as keys of their own */
  const LABELS = { with: 'with', without: 'without', 'between write and read': 'between write and read', 'between areas': 'between areas',
    'between rounds': 'between rounds', 'between protocols': 'between protocols' };
  const label = (s) => (s in LABELS ? V2.t(LABELS[s]) : /^[A-Z]?[a-z]+ (throughput|IOPS)$/.test(s) ? V2.t(s.charAt(0).toUpperCase() + s.slice(1)) : s);
  function part(x) {
    for (const [r, tpl, sub, lab] of M) {
      const m = r.exec(x);
      if (!m) continue;
      const g = m.slice(1).map((v, i) => (v == null ? '' : sub && sub.includes(i) ? part(v) : lab && lab.includes(i) ? label(v) : v));
      return V2.t(tpl, ...g);
    }
    /* a check row: "<item>: <detail>" with the check screen's own words */
    const c = /^([A-Za-z][^:]{0,40}): (.+)$/.exec(x);
    if (c && V2.chkItem) {
      const it = V2.chkItem(c[1]), d = V2.chkDetail(c[2]);
      if (it !== c[1] || d !== c[2]) return it + ': ' + d;
    }
    return x;
  }
  V2.tmsg = (s) => (s == null || V2.lang === 'en' ? s : String(s).split(' · ').map(part).join(' · '));
  V2.MSG_TEMPLATES = M.map((x) => x[1]).concat(Object.values(LABELS));
}());
