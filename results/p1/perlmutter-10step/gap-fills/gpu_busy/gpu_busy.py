#!/usr/bin/env python3
"""GPU busy % per config from the sampler's <config>.node<host>.gpu.csv (nvidia-smi dmon: sm = SM busy %)
and the per-rank step times in <config>.ranks.csv.
usage: gpu_busy.py <results dir>... -c ID ... -o out.csv"""
import argparse, csv, glob, os, statistics as st
ap = argparse.ArgumentParser(); ap.add_argument("dirs", nargs="+"); ap.add_argument("-c", nargs="+", required=True); ap.add_argument("-o", default="-")
a = ap.parse_args()
def find(cid, pat):
    for d in a.dirs:
        g = sorted(glob.glob(os.path.join(d, cid + pat)))
        if g: return g
    return []
out = []
for cid in a.c:
    rk = find(cid, ".ranks.csv")
    if not rk: print(cid, "no ranks.csv"); continue
    R = list(csv.DictReader(open(rk[0])))
    steps = sorted({int(r["step"]) for r in R})
    win = {}
    for s in steps:
        q = [r for r in R if int(r["step"]) == s]
        win[s] = (min(float(r["t_compute_start"]) for r in q), max(float(r["t_compute_end"]) for r in q),
                  max(float(r["t_step_end"]) for r in q))
    t0, t1 = win[steps[0]][0], win[steps[-1]][2]
    comp, io, allv = [], [], []
    for g in find(cid, ".node*.gpu.csv"):
        for r in csv.DictReader(open(g)):
            try: t = float(r["t"]); v = float(r["sm"])
            except (ValueError, TypeError): continue
            if not (t0 <= t <= t1): continue
            allv.append(v)
            for s, (cs, ce, se) in win.items():
                if cs <= t <= ce: comp.append(v); break
                if ce < t <= se: io.append(v); break
    steady = [s for s in steps[1:-1]]
    tc = st.mean(win[s][1] - win[s][0] for s in steady) if steady else float("nan")
    ts = st.mean(win[s][2] - win[s][0] for s in steady) if steady else float("nan")
    o = dict(config=cid, gpu_files=len(find(cid, ".node*.gpu.csv")), samples=len(allv),
             sm_busy_pct_run=st.mean(allv) if allv else "", sm_busy_pct_compute=st.mean(comp) if comp else "",
             sm_busy_pct_io=st.mean(io) if io else "", steady_compute_s=tc, steady_step_s=ts)
    out.append(o); print(o)
w = csv.DictWriter(open(a.o, "w", newline="") if a.o != "-" else __import__("sys").stdout, fieldnames=list(out[0]))
w.writeheader()
for o in out: w.writerow({k: ("%.2f" % v) if isinstance(v, float) else v for k, v in o.items()})
