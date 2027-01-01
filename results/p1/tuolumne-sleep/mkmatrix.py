# matrix rows for the sleep runs and the GPU kernel + DLIO reruns: mkmatrix.py <10-step csv> <out> <job scripts...>
import csv,re,shlex,sys
src,out,*jobs=sys.argv[1:]
R=list(csv.DictReader(open(src))); cols=list(R[0])[:list(R[0]).index('job_rc')]; M={r['Config ID']:r for r in R}
o={}
for j in jobs:
    for l in open(j):
        if not l.startswith('( export'): continue
        e=dict(t.split('=',1) for t in shlex.split(l.split(';')[0][9:]) if '=' in t)
        c=e['AIO_CONFIG_ID']; wl=e['AIO_WORKLOAD']
        if 'test' in c: continue
        base=re.sub(r'^(SL-S\d+a-|SLN16r?-|SL-|GF\d-)','',c); base=re.sub(r'-F\d+$','',base)
        pl={'shared':'Shared core','reserved':'Reserved core','smt':'SMT sibling'}[e['AIO_PLACEMENT']]
        for k in (base,'N16-'+base,base+'-N8'):
            m=M.get(k)
            if m and m['Data manager'].lower()==e['AIO_DM'] and m['Mode'].lower()==e['AIO_MODE'] and m['I/O direction']==e['AIO_DIRECTION_LABEL'] and (e['AIO_MODE']=='sync' or m['Placement']==pl): break
        else: print('no match',c,base); continue
        r={x:M[k][x] for x in cols}; n,p=int(e['AIO_NODES']),int(e['AIO_PPN'])
        bl=e.get('AIO_BASELINE_ID','')
        if c=='SLN16r-T1-0089': bl='SLN16-T1-0107'
        r.update({'Config ID':c,'Workload':wl,'Compute nodes':n,'Ranks per node':p,'Total ranks':n*p,'Data per rank per timestep (MiB)':e['AIO_MIB_PER_RANK'],'Compute:I/O ratio':e['AIO_RATIO'],'Compute:I/O regime':e['AIO_REGIME'],'Scaling':e['AIO_SCALING'],'Timesteps per run':e['AIO_STEPS'],'Paired sync baseline ID':bl})
        if wl.startswith('Sleep'): r['Class']='No compute (sleep), I/O-intensive'
        if e['AIO_DM']=='hdf5' and e['AIO_DIRECTION']=='write': r['Stripe count (fixed)']=min(2*n,28)
        o[c]=r
w=csv.DictWriter(open(out,'w',newline=''),cols); w.writeheader(); w.writerows(o.values()); print(len(o),out)
ids=set(o); print('missing baselines',[c for c,r in o.items() if r['Mode']=='Async' and r['Paired sync baseline ID'] not in ids])
