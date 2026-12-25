# matrix rows for the scale / fixed-compute / rerun configs, from the 10-step table and the job scripts
import csv,glob,re,shlex,sys
src,out,*jobs=sys.argv[1:]
R=list(csv.DictReader(open(src))); cols=list(R[0])[:list(R[0]).index('job_rc')]
M={r['Config ID']:r for r in R}
o={}
for j in jobs:
    for l in open(j):
        if not l.startswith('( export'): continue
        e=dict(t.split('=',1) for t in shlex.split(l.split(';')[0][9:]) if '=' in t)
        c=e['AIO_CONFIG_ID']; base=re.sub(r'^S\d+[ab]-|-(X\d|F\d+)$','',c)
        n16='N16-'+base; k=None
        pl={'shared':'Shared core','reserved':'Reserved core','smt':'SMT sibling'}[e['AIO_PLACEMENT']]
        for cand in (n16,base,base+'-N8'):
            m=M.get(cand)
            if m and m['Data manager'].lower()==e['AIO_DM'] and m['Mode'].lower()==e['AIO_MODE'] and m['Workload']==e['AIO_WORKLOAD'] and (e['AIO_MODE']=='sync' or m['Placement']==pl): k=cand;break
        if not k: print('no match',c,base,e['AIO_DM'],e['AIO_MODE'],pl); continue
        r={x:M[k][x] for x in cols}; n,p=int(e['AIO_NODES']),int(e['AIO_PPN'])
        r.update({'Config ID':c,'Compute nodes':n,'Ranks per node':p,'Total ranks':n*p,'Data per rank per timestep (MiB)':e['AIO_MIB_PER_RANK'],'Compute:I/O ratio':e['AIO_RATIO'],'Scaling':e['AIO_SCALING'],'Timesteps per run':e['AIO_STEPS'],'Paired sync baseline ID':e.get('AIO_BASELINE_ID','')})
        if 'Stripe count (fixed)' in r and e['AIO_DM']=='hdf5' and e['AIO_DIRECTION']=='write': r['Stripe count (fixed)']=min(2*n,28)
        o[c]=r
w=csv.DictWriter(open(out,'w',newline=''),cols); w.writeheader(); w.writerows(o.values()); print(len(o),out)
