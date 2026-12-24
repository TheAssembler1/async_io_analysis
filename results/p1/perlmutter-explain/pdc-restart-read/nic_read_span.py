#!/usr/bin/env python3
"""How long does the PDC restart read actually move data, sync vs async?
Proxy: the node's NIC receive counter (cxi_hni_sts_rx_ok_octets, sampler node.csv.gz, ~100 ms samples).
On Perlmutter the servers' Lustre reads and the PDC server->client bulk transfers both cross the
Slingshot NIC, so a read shows up as a burst of rx bytes. Halo restart runs have no other large
traffic during the read except the halo exchange (~0.07 GiB/100 ms at 16 nodes), hence TH=0.15.

  python3 nic_read_span.py <dir with sampler + steps files> > nic_read_span.csv

Synthetic (Halo) configs: per step, the end of the last >TH sample counted from the step start
(t_step_start in <cfg>.steps.csv, same clock). EQSIM: no per-restart timestamps are kept, so each
restart's read is found as a contiguous rx burst (>= 8 GiB) and its length reported."""
import csv, glob, gzip, os, statistics as S, sys
F = lambda x: float(x) if x not in ('', None) else 0.0
d = sys.argv[1]
HALO = [('T5-0093', 'T5-0094', 1), ('T5-0099', 'T5-0100', 2), ('T5-0105', 'T5-0106', 4), ('T5-0111', 'T5-0112', 8),
        ('T5-0111-N16', 'T5-0112-N16', 16)]
EQ = [('T5-0139', 'T5-0140', 1), ('T5-0143', 'T5-0144', 2), ('T5-0147', 'T5-0148', 4), ('T5-0151', 'T5-0152', 8),
      ('T5-0151-N16', 'T5-0152-N16', 16), ('T5-0151-N32', 'T5-0152-N32', 32)]

def node_rows(cfg):
    fn = sorted(glob.glob(os.path.join(d, cfg + '.node*.node.csv.gz')))
    if not fn: return None
    return [(F(r['t']), F(r['dt']), F(r['cxi_hni_sts_rx_ok_octets']) / 2**30) for r in csv.DictReader(gzip.open(fn[0], 'rt'))]

w = csv.writer(sys.stdout)
w.writerow(['workload', 'nodes', 'mode', 'config', 'n', 'nic_read_span_median_s', 'nic_read_span_min_s', 'nic_read_span_max_s',
            'rx_gib_per_read', 'note'])
for s_id, a_id, n in HALO:
    for mode, cfg in (('sync', s_id), ('async', a_id)):
        rows = node_rows(cfg)
        sf = os.path.join(d, cfg + '.steps.csv')
        if rows is None or not os.path.exists(sf): continue
        spans, gib = [], []
        for s in csv.DictReader(open(sf)):
            a, b = float(s['t_step_start']), float(s['t_step_end'])
            act = [(t, rx) for t, dt, rx in rows if a < t <= b + 0.1]
            hot = [t for t, rx in act if rx > 0.15]
            if hot: spans.append(hot[-1] - a)
            gib.append(sum(rx for t, rx in act))
        w.writerow(['Halo + restart read', n, mode, cfg, len(spans), round(S.median(spans), 2), round(min(spans), 2),
                    round(max(spans), 2), round(S.mean(gib), 2), 'end of last rx>0.15 GiB/100ms sample after step start (one node; median over reads)'])
for s_id, a_id, n in EQ:
    for mode, cfg in (('sync', s_id), ('async', a_id)):
        rows = node_rows(cfg)
        if rows is None: continue
        bursts, cur, quiet = [], None, 0
        for t, dt, rx in rows:
            if rx > 0.05:
                if cur is None: cur = [t - dt, t, 0.0]
                cur[1] = t; cur[2] += rx; quiet = 0
            elif cur is not None:
                quiet += 1; cur[2] += rx
                if quiet > 3: bursts.append(cur); cur, quiet = None, 0
        if cur: bursts.append(cur)
        # the restart reads: the 10 equal bursts of >= 8 GiB (the prep write and staging close come first)
        rd = [b for b in bursts if b[2] >= 8][-10:]
        L = [b[1] - b[0] for b in rd]
        if not L: continue
        w.writerow(['EQSIM restart read', n, mode, cfg, len(L), round(S.median(L), 2), round(min(L), 2), round(max(L), 2),
                    round(S.mean(b[2] for b in rd), 2), 'length of contiguous rx burst per restart (one node; median over reads)'])
