#!/usr/bin/env python3
"""Old (perlmutter-10step) vs rerun summary rows for the outlier reruns. Run from this folder:
python3 compare.py > compare.csv"""
import csv, sys
K = ["workload", "nodes", "ranks_per_node", "mib_per_rank", "planned_ratio", "data_manager", "placement", "phase"]
V = ["sync_steady_mean_s", "sync_steady_sd_s", "async_steady_mean_s", "async_steady_sd_s", "speedup_steady", "speedup_total"]
old = {tuple(r[k] for k in K): r for r in csv.DictReader(open("../../../perlmutter-10step/p1_perlmutter_10step.summary.csv"))}
w = csv.writer(sys.stdout, lineterminator="\n")
w.writerow(K + [f"{v}_{t}" for v in V for t in ("orig", "rerun")])
for r in csv.DictReader(open("p1_perlmutter_outlier_rerun.summary.csv")):
    o = old.get(tuple(r[k] for k in K), {})
    w.writerow([r[k] for k in K] + [x for v in V for x in (o.get(v, ""), r[v])])
