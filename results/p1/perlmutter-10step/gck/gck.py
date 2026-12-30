#!/usr/bin/env python3
"""GPU checkpoint copy test (bench/gpu/gpu_ckpt): per-run and per-config summaries.
usage: gck.py RESULTS_DIR PREFIX [PREFIX...]   (e.g. GCK-r GCK-TOK GCK-CHK)
Per run, per checkpoint (window = D2H start .. the blocking wait at the end of K steps):
  window_s   max over ranks of t_waited - min over ranks of (t_issue - d2h)
  copies are tagged by phase: io  = copy started while the checkpoint's write was in flight
                                     (HDF5 async: background-thread writes seen by the sampler;
                                      PDC async: issue .. waiter-thread transfer done;
                                      sync: never, the write is done before the steps start)
                              srv = PDC: after transfer done, while servers still write (sampler)
                              win = in the window but neither of the above
                              tail = the steps after the wait (no I/O)
"""
import csv, glob, gzip, os, sys, statistics as st, collections as C
d = sys.argv[1]; prefixes = sys.argv[2:]

def rd(p):
    with (gzip.open(p, 'rt') if p.endswith('.gz') else open(p)) as f:
        return list(csv.DictReader(f))

def io_intervals(base, role_want, exclude_main):
    """[t0,t1] of sample intervals where threads of role_want wrote (wchar>0); per host list."""
    iv = []
    for th in glob.glob(base + '.node*.threads.csv'):
        host = th.split('.node')[-1].split('.threads')[0]
        T = rd(th)
        tids = {(r['pid'], r['tid']) for r in T if r['role'] == role_want and not (exclude_main and r['pid'] == r['tid'])}
        sp = th.replace('.threads.csv', '.samples.csv.gz')
        if not os.path.exists(sp): continue
        for r in rd(sp):
            if (r['pid'], r['tid']) in tids and r['wchar'] not in ('', '0'):
                t = float(r['t']); iv.append((t - float(r['dt']), t, host, float(r['wchar'])))
    return iv

def mean(x): return st.mean(x) if x else float('nan')

rows = []
for pre in prefixes:
    for s in sorted(glob.glob(f'{d}/{pre}*.csv')):
        if s.endswith(('.ckpt.csv', '.copies.csv', '.bind.csv', '.params.csv')) or '.node' in s: continue
        base = s[:-4]; cid = os.path.basename(base)
        S = rd(s)
        if not S: continue
        S = S[-1]; io, mode = S['io'], S['mode']
        K = rd(base + '.ckpt.csv'); P = rd(base + '.copies.csv' + ('' if os.path.exists(base + '.copies.csv') else '.gz'))
        nck = max(int(k['idx']) for k in K)
        hdf_iv = io_intervals(base, 'client', True) if (io == 'hdf5' and mode == 'async') else []
        srv_iv = io_intervals(base, 'server', False) if io == 'pdc' else []
        per = C.defaultdict(list); steps = C.defaultdict(list); cpu = C.defaultdict(list); wins = []
        starts = [min(float(k['t_issue']) - float(k['d2h_s']) for k in K if int(k['idx']) == i) for i in range(1, nck + 1)] + [float('inf')]
        for i in range(1, nck + 1):
            ks = [k for k in K if int(k['idx']) == i]
            t0 = min(float(k['t_issue']) - float(k['d2h_s']) for k in ks)
            t1 = max(float(k['t_waited']) for k in ks)
            wins.append(t1 - t0)
            issued = max(float(k['t_issued']) for k in ks); tdone = max(float(k['t_transfer_done']) for k in ks)
            if io == 'hdf5' and mode == 'async':
                w = [b for a, b, h, x in hdf_iv if t0 <= a <= t1 + 1]
                io_end = max(w) if w else issued
                ckpt_io = (issued, io_end)
            elif io == 'pdc' and mode == 'async':
                ckpt_io = (issued, tdone)
            else:
                ckpt_io = None
            sw = [b for a, b, h, x in srv_iv if t0 - 0.2 <= a < starts[i]]
            srv_end = max(sw) if sw else None
            for p in P:
                if int(p['window']) != i - 1: continue
                tc = float(p['t_copy_start'])
                if p['in_window'] == '0': ph = 'tail'
                elif ckpt_io and ckpt_io[0] <= tc <= ckpt_io[1]: ph = 'io'
                elif srv_end and tc <= srv_end: ph = 'srv'
                else: ph = 'win'
                if ph == 'tail' and srv_end and tc <= srv_end: ph = 'tail-srv'
                per[ph].append(float(p['slowdown']))
                steps[ph].append(float(p['t_step_end']) - tc)
                h = float(p['h2d_s']); cpu[ph].append(float(p['copy_cpu_s']) / h if h > 0 else 0)
        r = dict(cid=cid, io=io, mode=mode, batch=S['batch_mib'], K=int(S['window']), tstep=float(S['t_step_noio_s']),
                 tckpt=float(S['t_ckpt_alone_s']), copy_alone=float(S['copy_alone_s']),
                 issue=float(S['max_issue_s']), wait=float(S['max_wait_s']), win=mean(wins), wins=wins)
        for ph in ('io', 'srv', 'win', 'tail', 'tail-srv'):
            r['n_' + ph] = len(per[ph]); r['sl_' + ph] = mean(per[ph]); r['p95_' + ph] = (sorted(per[ph])[int(.95 * len(per[ph]))] if per[ph] else float('nan'))
            r['step_' + ph] = mean(steps[ph]); r['cpu_' + ph] = mean(cpu[ph])
        rows.append(r)

f = lambda x, n=3: 'n/a' if x != x else f'{x:.{n}f}'
print('| run | K | ckpt alone s | issue s | wait s | window s (per ckpt) | copy slowdown io / win / tail (n io) | p95 io | step s io / tail | copy CPU share io / tail |')
print('|---|---|---|---|---|---|---|---|---|---|')
for r in rows:
    print(f"| {r['cid']} | {r['K']} | {f(r['tckpt'],2)} | {f(r['issue'],2)} | {f(r['wait'],2)} | {f(r['win'],2)} ({', '.join(f(w,2) for w in r['wins'])}) | "
          f"{f(r['sl_io'])} / {f(r['sl_win'])} / {f(r['sl_tail'])} ({r['n_io']}) | {f(r['p95_io'])} | {f(r['step_io'],4)} / {f(r['step_tail'],4)} | {f(r['cpu_io'],3)} / {f(r['cpu_tail'],3)} |"
          + (f" srv: n {r['n_srv']} sl {f(r['sl_srv'])}; tail-srv n {r['n_tail-srv']} sl {f(r['sl_tail-srv'])}" if r['io'] == 'pdc' else ''))

# per config: sync window vs async window (mean of runs, min-max, every value)
def cfg(c): return c.split('-', 2)[2].rsplit('-N', 1)[0] if c.startswith('GCK-r') else c.rsplit('-N', 1)[0].split('-', 2)[-1]
g = C.defaultdict(list)
for r in rows: g[(r['cid'].split('-')[1] if not r['cid'].startswith('GCK-r') else 'main', r['io'], cfg(r['cid']))].append(r)
print('\n| set | config | runs | window s mean (min-max) [each] | speedup vs sync | copy slowdown io mean [each] |')
print('|---|---|---|---|---|---|')
for (sset, io, c), rs in sorted(g.items()):
    ws = [r['win'] for r in rs]
    sy = [r['win'] for (s2, io2, c2), rr in g.items() if s2 == sset and io2 == io and c2 in ('h5s', 'pdcs') for r in rr]
    sp = mean(sy) / mean(ws) if sy else float('nan')
    print(f"| {sset} | {c} | {len(rs)} | {f(mean(ws),2)} ({f(min(ws),2)}-{f(max(ws),2)}) [{', '.join(f(w,2) for w in ws)}] | {f(sp,2)} | "
          f"{f(mean([r['sl_io'] for r in rs]))} [{', '.join(f(r['sl_io']) for r in rs)}] |")
