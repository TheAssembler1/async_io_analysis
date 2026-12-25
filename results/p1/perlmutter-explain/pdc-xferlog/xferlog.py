#!/usr/bin/env python3
"""PDC write hand-off log (AIO_PDC_XFER_LOG) test: per config, steady-step means of step time, compute,
issue and wait (from <cfg>.steps.csv), and for logged configs when each step's transfer to the PDC servers
completed (from <cfg>.xfer.csv, one row per rank per step).

  xferlog.py <results dir> [--out xferlog.csv] [--per-step xferlog_steps.csv]

Steady steps = steps 1..N-2 (0-based), as in the paper tables. Hand-off times are relative to started_t
(start_all returned on that rank): span = done_t - started_t. 'max' is over ranks (the last rank to finish),
'mean' is the mean over ranks. done_vs_compute_end = last rank's done_t minus the end of the NEXT step's compute
phase (t_compute_end of step s+1): negative = finished inside the next compute phase.
"""
import csv, glob, os, statistics as st, sys


def rows(p):
    with open(p) as f:
        return list(csv.DictReader(f))


def main():
    a = sys.argv[1:]
    d = a[0]
    out = a[a.index('--out') + 1] if '--out' in a else 'xferlog.csv'
    per = a[a.index('--per-step') + 1] if '--per-step' in a else 'xferlog_steps.csv'
    res, pst = [], []
    for sp in sorted(glob.glob(os.path.join(d, '*.steps.csv'))):
        cfg = os.path.basename(sp)[:-len('.steps.csv')]
        S = rows(sp)
        n = len(S)
        steady = [r for r in S if 1 <= int(r['step']) <= n - 2]
        f = lambda k: st.mean(float(r[k]) for r in steady)
        step_t = st.mean(float(r['t_step_end']) - float(r['t_step_start']) for r in steady)
        mode = 'async' if 'async' in cfg else 'sync'
        rec = dict(config=cfg, mode=mode, logging=int(os.path.exists(os.path.join(d, cfg + '.xfer.csv'))),
                   steps=n, step_s=round(step_t, 3), compute_s=round(f('rank_max_compute_s'), 3),
                   halo_mpi_s=round(f('halo_mpi_s'), 3), io_issue_s=round(f('io_issue_s'), 3),
                   io_wait_s=round(f('io_wait_s'), 3), total_s=round(float(S[-1]['t_step_end']) - float(S[0]['t_step_start']), 2))
        xp = os.path.join(d, cfg + '.xfer.csv')
        if os.path.exists(xp):
            X = rows(xp)
            by = {}
            for r in X:
                by.setdefault(int(r['step']), []).append(r)
            sp_max, sp_mean, vs = [], [], []
            for s in sorted(by):
                R = by[s]
                spans = [float(r['done_t']) - float(r['started_t']) for r in R]
                start_span = [float(r['started_t']) - float(r['issue_t']) for r in R]
                last_done = max(float(r['done_t']) for r in R)
                nxt = float(S[s + 1]['t_compute_end']) if s + 1 < n else float('nan')
                pst.append(dict(config=cfg, step=s, ranks=len(R), start_all_mean_s=round(st.mean(start_span), 4),
                                handoff_mean_s=round(st.mean(spans), 4), handoff_min_s=round(min(spans), 4),
                                handoff_max_s=round(max(spans), 4),
                                done_vs_next_compute_end_s=round(last_done - nxt, 3)))
                if 1 <= s <= n - 2:
                    sp_max.append(max(spans)); sp_mean.append(st.mean(spans)); vs.append(last_done - nxt)
            rec.update(handoff_mean_s=round(st.mean(sp_mean), 3), handoff_max_s=round(st.mean(sp_max), 3),
                       handoff_max_range=f'{min(sp_max):.3f}-{max(sp_max):.3f}',
                       done_vs_next_compute_end_s=round(st.mean(v for v in vs if v == v), 3) if any(v == v for v in vs) else '')
        res.append(rec)
    keys = []
    for r in res:
        keys += [k for k in r if k not in keys]
    for path, data, k in ((out, res, keys), (per, pst, list(pst[0]) if pst else [])):
        with open(path, 'w', newline='') as fo:
            w = csv.DictWriter(fo, fieldnames=k)
            w.writeheader(); w.writerows(data)
    for r in res:
        print(r)


if __name__ == '__main__':
    main()
