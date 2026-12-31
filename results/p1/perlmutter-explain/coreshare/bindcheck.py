# Per config: per rank, where the main thread and the other (background) threads ran, from the sampler.
import csv,gzip,glob,sys,collections,os
R=sys.argv[1]
def rows(f,op):
    hdr=None
    for line in op(f,'rt'):
        line=line.rstrip('\n')
        if line.startswith(('t,','host,')): hdr=line.split(','); continue
        if hdr: yield dict(zip(hdr,next(csv.reader([line]))))
for cfg in sys.argv[2:]:
    thr={};
    for f in glob.glob(f"{R}/{cfg}.node*.threads.csv"):
        for r in rows(f,open): thr[(r['pid'],r['tid'])]=r
    cpu=collections.defaultdict(collections.Counter); run=collections.Counter()
    for f in glob.glob(f"{R}/{cfg}.node*.samples.csv.gz"):
        for r in rows(f,gzip.open):
            if r['tid']=='0': continue
            k=(r['pid'],r['tid']); rs=float(r['run_s'] or 0)
            if r['cpu']!='': cpu[k][int(r['cpu'])]+=rs
            run[k]+=rs
    procs=collections.defaultdict(list)
    for k,t in thr.items():
        if t.get('proc_comm','').startswith('aio_bench') or t.get('comm','')=='aio_bench' or 'aio_bench' in t.get('proc_comm',''):
            procs[k[0]].append(k)
    print(f"== {cfg}: {len(procs)} aio_bench processes")
    same=other=0; bgcpu=0; rep=0
    for pid,ks in sorted(procs.items(),key=lambda x:int(x[0]))[:200]:
        main=(pid,pid)
        mc=set(c for c,v in cpu[main].items() if v>0.05*max(run[main],1e-9))
        aff=thr.get(main,{}).get('affinity','')
        bgs=[k for k in ks if k!=main and run[k]>0.2]
        for k in bgs:
            bc=set(c for c,v in cpu[k].items() if v>0.05*run[k])
            core=lambda c:c%128
            if {core(c) for c in bc} & {core(c) for c in mc}: same+=1
            else: other+=1
            bgcpu+=run[k]
        if rep<4:
            print(f" pid {pid} affinity {aff} main cpus {sorted(mc)} run {run[main]:.1f}s; bg threads >0.2s: "+"; ".join(f"{thr[k].get('comm','')} cpus {sorted(c for c,v in cpu[k].items() if v>0.05*run[k])} run {run[k]:.1f}s aff {thr[k].get('affinity','')}" for k in bgs))
            rep+=1
    print(f" busy bg threads on a core the main thread used: {same}; elsewhere: {other}; bg run total {bgcpu:.1f}s")
