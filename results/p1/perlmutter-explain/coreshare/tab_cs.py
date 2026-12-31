#!/usr/bin/env python3
"""Same-total-work table: every layout's async step vs the 128-rank sync (B-sh sync).
Usage: tab_cs.py cs_runs.csv results_dir > table.md
cs_runs.csv = cs.py output for all CSA/CSBsh/CSBrs/CSX runs. Steady = steps 2-9; for HDF5 also steps 2-6
(before the step-7 mid-run slowdown seen in the 32-rank runs). Halo B-rs r1 is left out (half the work)."""
import csv, sys, statistics as st, collections
runs = list(csv.DictReader(open(sys.argv[1]))); R = sys.argv[2]
def pre(cfg):
    s = list(csv.DictReader(open(f"{R}/{cfg}.steps.csv")))
    t = [float(x["t_step_end"]) - float(x["t_step_start"]) for x in s]
    return st.mean(t[1:6])
g = collections.defaultdict(dict)
for r in runs:
    c = (r.get("Config") or r.get("config")); lay, k, dm, mode, rep = c.split("-")
    if lay == "CSBrs" and k == "ha" and rep == "r1": continue   # half the work
    g[(k, dm, lay, mode)][rep] = (float(r["step_s"]), pre(c), r)
def fmt(v):
    m = st.mean(v); return "%.2f (%s; %.2f-%.2f)" % (m, " / ".join("%.2f" % x for x in v), min(v), max(v))
print("| workload | DM | layout | async step s, mean (runs; range) | vs B-sh sync | HDF5 steps 2-6 s | vs B-sh sync 2-6 | inflation s | bg CPU slowest s | exposed I/O s |")
print("|---|---|---|---|---|---|---|---|---|---|")
for k in ("dg", "ha"):
    for dm in ("h5", "ad"):
        ref = g.get((k, dm, "CSBsh", "sync"))
        if not ref: continue
        rs = st.mean(v[0] for v in ref.values()); rp = st.mean(v[1] for v in ref.values())
        print(f"| {k} | {dm} | B-sh sync (reference) | {fmt([v[0] for v in ref.values()])} | 1.000 | " + (fmt([v[1] for v in ref.values()]) if dm == "h5" else "") + " | | | | " + "%.2f |" % st.mean(float(v[2]['exposed_io_s']) for v in ref.values()))
        for lay in ("CSA", "CSBsh", "CSBrs", "CSX"):
            d = g.get((k, dm, lay, "async"))
            if not d: continue
            s = [v[0] for v in d.values()]; p = [v[1] for v in d.values()]
            f = lambda n: "%.2f" % st.mean(float(v[2][n]) for v in d.values() if v[2][n] not in ("", "nan"))
            print(f"| {k} | {dm} | {lay} async | {fmt(s)} | {rs/st.mean(s):.3f} | " + (f"{fmt(p)} | {rp/st.mean(p):.3f}" if dm == "h5" else " | ") + f" | {f('infl_s')} | {f('bg_cpu_slow_s')} | {f('exposed_io_s')} |")
