"""Per config: background-thread CPU during compute phases, split by where it ran
(rank's main CPU / its SMT sibling (+-64) / other), plus main-thread wait_s (runnable, waiting for CPU) during compute.
Usage: thrplace.py <sampler dir> <runs dir> cfg..."""
import csv, gzip, glob, sys, collections, bisect
SD, RD = sys.argv[1], sys.argv[2]
def blocks(lines, key):
    hdr=None
    for l in lines:
        l=l.rstrip("\n")
        if l.startswith(key): hdr=l.split(","); continue
        if hdr and l: yield dict(zip(hdr, next(csv.reader([l]))))
for c in sys.argv[3:]:
    win=collections.defaultdict(list)  # (host,pid)->[(t0,t1)]
    for r in blocks(open(f"{RD}/{c}.ranks.csv"),"step,"):
        if int(r["step"])==0: continue  # skip step 1 (0-based)
        win[(r["host"],r["pid"])].append((float(r["t_compute_start"]),float(r["t_compute_end"])))
    tot=collections.Counter(); affs=collections.Counter(); nper=0
    for tf in glob.glob(f"{SD}/{c}.node*.threads.csv"):
        th={}
        for r in blocks(open(tf),"host,"): th[r["tid"]]=r
        host=next(iter(th.values()))["host"] if th else ""
        for r in th.values():
            if r["tid"]!=r["pid"] and r["proc_comm"]=="aio_bench": affs[(r["affinity"]==r["main_cpu"], r["aff_changes"])]+=1
        sf=tf.replace(".threads.csv",".samples.csv.gz")
        for s in blocks(gzip.open(sf,"rt"),"t,"):
            if s["tid"] in ("0","") or not s["run_s"]: continue
            t=th.get(s["tid"]); 
            if not t or t["proc_comm"]!="aio_bench": continue
            W=win.get((host,s["pid"]))
            if not W: continue
            t1=float(s["t"]); t0=t1-float(s["dt"])
            ov=sum(max(0,min(t1,b)-max(t0,a)) for a,b in W)
            if ov<=0 or float(s["dt"])==0: continue
            f=ov/float(s["dt"]); run=float(s["run_s"])*f
            main=int(t["main_cpu"]); cpu=int(s["cpu"]) if s["cpu"] else -1
            if s["tid"]==s["pid"]: tot["main_wait"]+=float(s["wait_s"] or 0)*f; tot["main_run"]+=run; continue
            k="on_main_cpu" if cpu==main else ("smt_sibling" if abs(cpu-main)==64 else "other_cpu")
            tot[k]+=run
    nr=len(win)
    print(c, "ranks",nr, {k:round(v/nr/9,3) for k,v in tot.items()}, "per rank per step; bg thread affinity==main_cpu/aff_changes:",dict(affs))
