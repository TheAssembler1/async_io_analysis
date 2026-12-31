#!/usr/bin/env python3
"""EP (8 nodes x 32 ppn, VPIC-IO writes) vs DGEMM twins: whole-run speedup (sum of 10 steps) sync/async per repeat,
mean and min-max over the two EP repeats (EP1-, EP2-), DGEMM twin (one run, ../runs/T1-*).
Usage: python3 epsum.py > summary.md"""
import csv, statistics as st
def total(d, c):
    S = list(csv.DictReader(open(f"{d}/{c}.steps.csv")))
    return sum(float(s["t_step_end"]) - float(s["t_step_start"]) for s in S)
P = []
for st_, r in ((8, "2:1"), (14, "0.5:1"), (20, "0.1:1")):
    for k, n in enumerate(("HDF5 shared", "ADIOS2 shared", "PDC reserved")):
        P.append((f"{r} {n}", f"{st_+2*k+1:04d}", f"{st_+2*k:04d}"))
P += [("2:1 HDF5 reserved", "0002", "0008"), ("2:1 ADIOS2 reserved", "0004", "0010"), ("2:1 PDC shared", "0005", "0012")]
print("| point | EP r1 | EP r2 | EP mean | EP min-max | DGEMM twin | EP sync run s (r1, r2) | EP async run s (r1, r2) |")
print("|---|---|---|---|---|---|---|---|")
for lab, a, b in P:
    sp = [total("runs", f"EP{i}-T1-{b}-N8") / total("runs", f"EP{i}-T1-{a}-N8") for i in (1, 2)]
    tw = total("../runs", f"T1-{b}") / total("../runs", f"T1-{a}")
    print(f"| {lab} | {sp[0]:.2f} | {sp[1]:.2f} | {st.mean(sp):.2f} | {min(sp):.2f}-{max(sp):.2f} | {tw:.2f} | "
          f"{total('runs', f'EP1-T1-{b}-N8'):.1f}, {total('runs', f'EP2-T1-{b}-N8'):.1f} | {total('runs', f'EP1-T1-{a}-N8'):.1f}, {total('runs', f'EP2-T1-{a}-N8'):.1f} |")
