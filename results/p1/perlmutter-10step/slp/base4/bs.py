#!/usr/bin/env python3
"""CPU base runs (4 nodes x 32 ppn): every system with compute sized from base system B's sync I/O.
Per base, kernel, ratio, system: whole-run speedup sync/async (sum of 10 steps), steady (steps 2-9), compute alone;
PDC also with close_server added to both runs (collect.pdc_shutdown). Usage: bs.py <results dir> [bases]"""
import csv, statistics as st, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../../../bench/common"))
sys.path.insert(0, os.path.expandvars("$PSCRATCH/aio_p1/build-slp/bench/common"))
from collect import pdc_shutdown
D = sys.argv[1]; bases = sys.argv[2:] or ["hdf5", "adios2", "pdc"]
B = {"hdf5": "H", "adios2": "A", "pdc": "P"}; K = {"DG": "DGEMM", "ST": "STREAM", "HA": "Halo", "SL": "Sleep"}
def L(c):
    try: S = list(csv.DictReader(open(f"{D}/{c}.steps.csv")))
    except FileNotFoundError: return None
    d = [float(s["t_step_end"]) - float(s["t_step_start"]) for s in S]
    return sum(d), st.mean(d[1:-1]), float(list(csv.DictReader(open(f"{D}/{c}.csv")))[-1]["t_alone"] or 0)
for b in bases:
    f = f"{D}/BS-IO-{b}-N4.csv"
    if os.path.exists(f): print(f"base {b}: I/O-only sync t_io_step {float(list(csv.DictReader(open(f)))[-1]['t_io_step']):.3f} s")
    print(f"| base | kernel | ratio | system | compute alone s | sync run s | async run s | speedup run | speedup steady | PDC close s sync/async | PDC speedup run+close |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in ("2", "0.5", "0.1"):
        for k in K:
            for dm in ("hdf5", "adios2", "pdc"):
                s, a = f"BS{B[b]}-{k}-r{r}-{dm}-s-N4", f"BS{B[b]}-{k}-r{r}-{dm}-a-N4"
                x, y = L(s), L(a)
                if not x or not y: print(f"| {b} | {K[k]} | {r}:1 | {dm} | missing |"); continue
                ex = "| |"
                if dm == "pdc":
                    cs = float(pdc_shutdown(D, s).get("pdc_close_server_s") or "nan"); ca = float(pdc_shutdown(D, a).get("pdc_close_server_s") or "nan")
                    ex = f"| {cs:.2f}/{ca:.2f} | {(x[0]+cs)/(y[0]+ca):.2f} |"
                print(f"| {b} | {K[k]} | {r}:1 | {dm} | {x[2]:.2f} | {x[0]:.1f} | {y[0]:.1f} | {x[0]/y[0]:.2f} | {x[1]/y[1]:.2f} {ex}")
