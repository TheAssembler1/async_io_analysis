# per config steady decomposition: step = t_step_end - t_step_start; compute (max rank), alone, issue, wait, bg cpu
import csv,sys,statistics as st,collections
steps=collections.defaultdict(list)
for f in sys.argv[2:]:
    for r in csv.DictReader(open(f)): steps[r['config']].append(r)
meta={r['Config ID']:r for r in csv.DictReader(open(sys.argv[1]))}
def g(r,k):
    try: return float(r[k])
    except: return float('nan')
def dec(c):
    R=steps[c]; n=max(int(r['step']) for r in R); R=[r for r in R if 1<=int(r['step'])<n]  # steps index 0-based? handled below
    return R
out={}
for c,R in steps.items():
    S=sorted(int(r['step']) for r in R); lo,hi=S[0],S[-1]
    R=[r for r in R if lo<int(r['step'])<hi]
    if not R: continue
    m=lambda k: st.mean(g(r,k) for r in R)
    out[c]=dict(step=st.mean(g(r,'t_step_end')-g(r,'t_step_start') for r in R),comp=m('rank_max_compute_s'),alone=m('compute_alone_s'),issue=m('io_issue_s'),wait=m('io_wait_s'),bg=m('bg_cpu_s_compute'),mpi=m('halo_mpi_s'))
w=csv.writer(sys.stdout)
w.writerow(['config','workload','nodes','ppn','mib','ratio','dm','mode','placement','baseline','step_s','compute_s','alone_s','inflation_s','issue_s','wait_s','bg_cpu_s','halo_mpi_s'])
for c,o in sorted(out.items()):
    m=meta.get(c)
    if not m: continue
    w.writerow([c,m['Workload'],m['Compute nodes'],m['Ranks per node'],m['Data per rank per timestep (MiB)'],m['Compute:I/O ratio'],m['Data manager'],m['Mode'],m['Placement'],m['Paired sync baseline ID']]+[f"{o[k]:.3f}" for k in ['step','comp','alone']]+[f"{o['comp']-o['alone']:.3f}"]+[f"{o[k]:.3f}" for k in ['issue','wait','bg','mpi']])
