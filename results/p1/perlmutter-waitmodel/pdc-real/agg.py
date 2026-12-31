#!/usr/bin/env python3
"""Repeats of the polling sweep: per setting (config ID without its r<k>- prefix), the mean of all runs, every run's
value and the min-max range, for the main columns of wm2.py's output.

  agg.py <wm2 csv> [--out agg.csv]
"""
import collections, csv, statistics as st, sys

COLS = ['infl_clean_s', 'infl_s', 'pred_infl_s', 'share_bg', 'step_s', 'done_s', 'tput_gbs', 'tput_write_gbs',
        'handoff_rank_max_s', 'tput_handoff_rank_gbs', 'cpu_bg_s', 'cpu_srv_s', 'io_wait_s']


def main():
    a = sys.argv[1:]
    rows = list(csv.DictReader(open(a[0])))
    out = a[a.index('--out') + 1] if '--out' in a else None
    g = collections.OrderedDict()
    for r in sorted(rows, key=lambda r: r['config']):
        key = r['config'].split('-', 1)[1] if r['config'][:1] == 'r' and r['config'][1:2].isdigit() else r['config']
        g.setdefault(key, []).append(r)
    res = []
    for key, R in sorted(g.items()):
        rec = {'setting': key, 'n': len(R), 'runs': ' '.join(r['config'].split('-', 1)[0] for r in R)}
        for c in COLS:
            v = [float(r[c]) for r in R if r.get(c, '') not in ('', None)]
            if not v:
                continue
            rec[f'{c}_mean'] = round(st.mean(v), 3)
            rec[f'{c}_runs'] = ' '.join(f'{x:g}' for x in v)
            rec[f'{c}_range'] = f'{min(v):g}-{max(v):g}'
        res.append(rec)
    keys = []
    for r in res:
        keys += [k for k in r if k not in keys]
    w = csv.DictWriter(open(out, 'w', newline='') if out else sys.stdout, fieldnames=keys)
    w.writeheader()
    w.writerows(res)


if __name__ == '__main__':
    main()
