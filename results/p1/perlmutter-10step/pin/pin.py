#!/usr/bin/env python3
"""Pageable vs pinned D2H (AIO_GPU_PINNED=1). usage: pin.py RESULTS_DIR
Per run, steady steps 2-9 (index 1..8): mean D2H (datamove_s, max over ranks per step), step time, main/bg CPU
in compute; t_total; main-thread run-queue wait per step from the sampler (mean over ranks)."""
import csv, glob, gzip, os, sys, statistics as st, collections as C
d = sys.argv[1]
def rd(p):
    with (gzip.open(p, 'rt') if p.endswith('.gz') else open(p)) as f: return list(csv.DictReader(f))
rows = []
for s in sorted(glob.glob(f'{d}/PIN-r*-N1.csv')):
    base = s[:-4]; cid = os.path.basename(base); _, r, mem, cfg = cid.split('-', 3); cfg = cfg[:-3]
    S = rd(s)[-1]; P = rd(base + '.steps.csv'); n = len(P); st8 = [p for p in P if 1 <= int(p['step']) <= n - 2]
    f = lambda k: st.mean(float(p[k]) for p in st8)
    t0 = min(float(p['t_step_start']) for p in st8); t1 = max(float(p['t_step_end']) for p in st8)
    rq = C.defaultdict(float); cpu = C.defaultdict(float)
    for th in glob.glob(base + '.node*.threads.csv'):
        T = rd(th); mains = {r_['pid'] for r_ in T if r_['role'] == 'client' and r_['pid'] == r_['tid']}
        for x in rd(th.replace('.threads.csv', '.samples.csv.gz')):
            if x['pid'] in mains and x['tid'] == x['pid'] and t0 <= float(x['t']) <= t1 and x['wait_s']:
                rq[x['pid']] += float(x['wait_s'])
    rows.append(dict(cid=cid, r=r, mem=mem, cfg=cfg, d2h=f('datamove_s'), step=st.mean(float(p['t_step_end']) - float(p['t_step_start']) for p in st8),
                     mcpu=f('main_cpu_s_compute'), bcpu=f('bg_cpu_s_compute'), comp=f('rank_max_compute_s'), total=float(S['t_total']),
                     rq=(st.mean(rq.values()) / len(st8)) if rq else float('nan')))
print('| run | D2H s | step s | compute s | main CPU s (compute) | bg CPU s (compute) | main run-queue wait s/step | t_total s |')
print('|---|---|---|---|---|---|---|---|')
for x in rows: print(f"| {x['cid']} | {x['d2h']:.4f} | {x['step']:.3f} | {x['comp']:.3f} | {x['mcpu']:.3f} | {x['bcpu']:.3f} | {x['rq']:.3f} | {x['total']:.2f} |")
g = C.defaultdict(list)
for x in rows: g[(x['mem'], x['cfg'])].append(x)
fm = lambda v: f"{st.mean(v):.4f} ({min(v):.4f}-{max(v):.4f}) [{', '.join(f'{a:.4f}' for a in v)}]"
print('\n| memory | config | D2H s mean (min-max) [each] | D2H vs sync | run-queue wait s/step | speedup vs sync (t_total) [each] |')
print('|---|---|---|---|---|---|')
for (mem, cfg), xs in sorted(g.items()):
    sy = {x['r']: x for x in g[(mem, 'h5s')]}
    d = [x['d2h'] for x in xs]; sp = [sy[x['r']]['total'] / x['total'] for x in xs]
    print(f"| {'pinned' if mem == 'pn' else 'pageable'} | {cfg} | {fm(d)} | {st.mean(d) / st.mean(y['d2h'] for y in sy.values()):.2f} | "
          f"{st.mean(x['rq'] for x in xs):.3f} | {st.mean(sp):.3f} [{', '.join(f'{a:.3f}' for a in sp)}] |")
