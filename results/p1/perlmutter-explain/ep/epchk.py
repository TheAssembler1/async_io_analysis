#!/usr/bin/env python3
"""EP check: per config, steps 2..N (all but the first), compute (rank max), inflation vs the same-DM sync run,
background-thread CPU during compute on the slowest rank (ranks.csv), and counters during compute
(IPC, LLC misses per kinst, LLC-miss bandwidth per node = misses x 64 B / compute s x ranks per node)."""
import csv, sys, statistics as st, collections, glob
R = sys.argv[1]; cfgs = sys.argv[2:]
def rows(f):
    hdr = None
    for line in open(f):
        line = line.rstrip("\n")
        if line.startswith(("step,",)): hdr = line.split(","); continue
        if hdr: yield dict(zip(hdr, next(csv.reader([line]))))
res = {}
for c in cfgs:
    try: S = list(rows(f"{R}/{c}.steps.csv"))
    except FileNotFoundError: continue
    summ = list(csv.DictReader(open(f"{R}/{c}.csv")))[-1]
    ppn = int(summ["nranks"]) // int(summ.get("nnodes") or 1)
    sel = S[1:]
    rk = collections.defaultdict(dict)
    for r in rows(f"{R}/{c}.ranks.csv"): rk[int(r["step"])][r["rank"]] = r
    slow = [float(rk[int(s["step"])].get(s["slowest_rank"], {}).get("bg_cpu_s_compute") or 0) for s in sel]
    allr = [r for s in sel for r in rk[int(s["step"])].values()]
    f = lambda k: [float(r[k]) for r in allr if r.get(k) not in (None, "")]
    ins, miss, comp = f("instructions_compute"), f("llc_misses_compute"), f("compute_s") if allr and "compute_s" in allr[0] else []
    ipc = st.mean(f("ipc_compute")) if f("ipc_compute") else float("nan")
    mpk = st.mean(f("llc_miss_per_kinst_compute")) if f("llc_miss_per_kinst_compute") else float("nan")
    cs = st.mean(float(s["rank_max_compute_s"]) for s in sel)
    bw = (sum(miss) * 64 / len(allr)) / cs * ppn / 1e9 if miss else float("nan")
    res[c] = dict(dm=summ["io"], mode=summ["mode"], kernel=summ["kernel"], comp=cs, alone=float(summ["t_alone"]), bg=st.mean(slow), ipc=ipc, mpk=mpk, bw=bw,
                  ipc_alone=summ.get("ipc_alone"), mpk_alone=summ.get("llc_miss_per_kinst_alone"))
print("| cfg | kernel | DM | mode | compute s | alone s | inflation s (vs sync) | bg CPU slowest rank s | IPC | LLC miss/kinst | LLC-miss BW GB/s/node | IPC alone | LLC/kinst alone |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
for c, r in res.items():
    b = next((x for x, y in res.items() if y["dm"] == r["dm"] and y["kernel"] == r["kernel"] and y["mode"] == "sync"), None)
    infl = r["comp"] - res[b]["comp"] if r["mode"] == "async" and b else float("nan")
    print(f"| {c} | {r['kernel']} | {r['dm']} | {r['mode']} | {r['comp']:.3f} | {r['alone']:.3f} | {infl:.3f} | {r['bg']:.3f} | {r['ipc']:.2f} | {r['mpk']:.3f} | {r['bw']:.2f} | {r['ipc_alone']} | {r['mpk_alone']} |")
