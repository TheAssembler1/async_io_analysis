#!/usr/bin/env python3
"""Sleep (or GPU DGEMM) vs its sync baseline, and the DGEMM twin vs its baseline.
Per run: step 1, steady mean (steps 2..N-1, 1-based), last step, run time = sum of steps; speedup = sync / async.
Usage: sumslp.py pairs.csv  (cols: cfg,base,dir,twin,twinbase,twindir,label)"""
import csv, sys, statistics as st
def load(d, c):
    try: S = list(csv.DictReader(open(f"{d}/{c}.steps.csv")))
    except FileNotFoundError: return None
    dur = [float(s["t_step_end"]) - float(s["t_step_start"]) for s in S]
    comp = [float(s["rank_max_compute_s"]) for s in S]
    io = [float(s["io_issue_s"]) + float(s["io_wait_s"]) for s in S]
    n = len(S)
    return dict(first=dur[0], steady=st.mean(dur[1:n-1]), last=dur[-1], run=sum(dur), comp=st.mean(comp[1:n-1]),
                io=st.mean(io[1:n-1]), alone=float(S[0]["compute_alone_s"] or 0))
print("| label | cfg | sync run s | async run s | speedup run | steady sync s | steady async s | speedup steady | step1 async | last async | compute alone s | sync exposed I/O s (steady) | DGEMM twin speedup run / steady |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
for p in csv.DictReader(open(sys.argv[1])):
    a, b = load(p["dir"], p["cfg"]), load(p["dir"], p["base"])
    if not a or not b: print(f"| {p['label']} | {p['cfg']} | missing |"); continue
    tw = ""
    if p.get("twin"):
        ta, tb = load(p["twindir"], p["twin"]), load(p["twindir"], p["twinbase"])
        tw = f"{tb['run']/ta['run']:.2f} / {tb['steady']/ta['steady']:.2f}" if ta and tb else "missing"
    print(f"| {p['label']} | {p['cfg']} | {b['run']:.1f} | {a['run']:.1f} | {b['run']/a['run']:.2f} | {b['steady']:.2f} | {a['steady']:.2f} | {b['steady']/a['steady']:.2f} | {a['first']:.2f} | {a['last']:.2f} | {b['alone']:.2f} | {b['io']:.2f} | {tw} |")
