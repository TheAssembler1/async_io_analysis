#!/usr/bin/env python3
"""Per-step decomposition of the restart-read configs (sync vs async), Perlmutter 10-step + 32-node.
Steady steps = all but the first and the last (the last carries the final drain + close).
Reads only results/p1/perlmutter-{10step,32node}/; writes decomposition.csv next to this script."""
import csv, os, statistics as st
here = os.path.dirname(os.path.abspath(__file__))
p1 = os.path.normpath(os.path.join(here, '..', '..'))
srcs = [('perlmutter-10step', 'p1_perlmutter_10step.csv'), ('perlmutter-32node', 'p1_perlmutter_32node.csv')]
rows = {}
for d, f in srcs:
    for r in csv.DictReader(open(os.path.join(p1, d, f))):
        if 'restart' in r['Workload']:
            rows[r['Config ID']] = (d, r)

def g(r, *ks):
    for k in ks:
        if k in r and r[k] not in ('', None):
            return float(r[k])
    return float('nan')

def steps(d, cid):
    fn = os.path.join(p1, d, 'runs', cid + '.steps.csv')
    L = list(csv.DictReader(open(fn)))
    L = L[1:-1] if len(L) > 2 else L
    out = {}
    for k in ('rank_max_compute_s', 'io_issue_s', 'io_wait_s', 'datamove_s', 'main_cpu_s_io', 'bg_cpu_s_io',
              'bg_cpu_s_compute', 'halo_mpi_s', 'halo_stencil_s'):
        v = [float(x[k]) for x in L if k in x and x[k] not in ('', 'nan')]
        out[k] = st.mean(v) if v else float('nan')
    out['first_issue'] = float(list(csv.DictReader(open(fn)))[0]['io_issue_s'])
    if L and 't_step_start' in L[0]:  # synthetic: wall-clock phases from the step timestamps
        f = lambda a, b: st.mean(float(x[b]) - float(x[a]) for x in L)
        out['wall'] = f('t_step_start', 't_step_end')
        out['pre'] = f('t_step_start', 't_compute_start')    # sync: the read; async: issue (first rank)
        out['window'] = f('t_compute_start', 't_compute_end')  # first compute start -> last compute end
        out['post'] = f('t_compute_end', 't_step_end')       # async: wait + barrier
    return out

out = []
for cid, (d, r) in sorted(rows.items()):
    if r['Is sync baseline'] != 'No':
        continue
    sid = r['Paired sync baseline ID']
    if sid not in rows:
        continue
    sd, sr = rows[sid]
    a, s = steps(d, cid), steps(sd, sid)
    s_io = s['io_issue_s'] + s['io_wait_s']
    a_io = a['io_issue_s'] + a['io_wait_s']
    s_step = s['rank_max_compute_s'] + s_io + (s['datamove_s'] if 'EQSIM' in r['Workload'] else 0)
    a_step = a['rank_max_compute_s'] + a_io + (a['datamove_s'] if 'EQSIM' in r['Workload'] else 0)
    syn = 'wall' in s
    if syn:
        s_step, a_step = s['wall'], a['wall']
    out.append(dict(workload=r['Workload'], dm=r['Data manager'], nodes=r['Compute nodes'], ppn=r['Ranks per node'],
                    sync_id=sid, async_id=cid, source=d,
                    sync_compute_s=round(s['rank_max_compute_s'], 3), sync_read_s=round(s_io, 3),
                    async_compute_s=round(a['rank_max_compute_s'], 3), async_issue_s=round(a['io_issue_s'], 3),
                    async_wait_s=round(a['io_wait_s'], 3),
                    read_hidden_s=round(s_io - a_io, 3),
                    compute_inflation_s=round(a['rank_max_compute_s'] - s['rank_max_compute_s'], 3),
                    net_saving_s=round(s_step - a_step, 3), steady_speedup=round(s_step / a_step, 3),
                    sync_main_cpu_io_s=round(s['main_cpu_s_io'], 3), async_main_cpu_io_s=round(a['main_cpu_s_io'], 3),
                    async_bg_cpu_compute_s=round(a['bg_cpu_s_compute'], 3),
                    sync_wall_s=round(s.get('wall', s_step), 3), async_wall_s=round(a.get('wall', a_step), 3),
                    sync_pre_compute_s=round(s.get('pre', float('nan')), 3), async_pre_compute_s=round(a.get('pre', float('nan')), 3),
                    sync_compute_window_s=round(s.get('window', float('nan')), 3), async_compute_window_s=round(a.get('window', float('nan')), 3),
                    async_post_compute_s=round(a.get('post', float('nan')), 3),
                    sync_halo_mpi_s=round(s['halo_mpi_s'], 3), async_halo_mpi_s=round(a['halo_mpi_s'], 3)))
fn = os.path.join(here, 'decomposition.csv')
with open(fn, 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(out[0]))
    w.writeheader(); w.writerows(out)
for o in out:
    print(','.join(str(o[k]) for k in o))
