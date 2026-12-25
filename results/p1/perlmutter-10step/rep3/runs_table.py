#!/usr/bin/env python3
"""Every run of each method repeated in rep3 (placement run 2, heatmap HDF5 run 3): one row per method with each
run's steady speedup, the mean of all runs and the min-max spread, plus config IDs and steps.csv folders.
Stall mark: a run whose sync or async steady sd is > 10% of its steady mean (one long step in the window).
Run from this folder: python3 runs_table.py > rep3_runs.csv"""
import csv, statistics as st, sys
K = ["workload", "nodes", "ranks_per_node", "mib_per_rank", "planned_ratio", "data_manager", "placement", "phase"]
T = [("s10", "../p1_perlmutter_10step.summary.csv", "results/p1/perlmutter-10step/runs"),
     ("rep2", "../rep2-heatmap/p1_perlmutter_10step_rep2_heatmap.summary.csv", "results/p1/perlmutter-10step/rep2-heatmap/runs"),
     ("rep3", "p1_perlmutter_10step_rep3.summary.csv", "results/p1/perlmutter-10step/rep3/runs")]
tabs = [(n, {tuple(r[k] for k in K): r for r in csv.DictReader(open(p))}, d) for n, p, d in T]
w = csv.writer(sys.stdout, lineterminator="\n")
w.writerow(K + ["n", "speedup_steady_mean", "speedup_steady_min", "speedup_steady_max", "runs (run:speedup[stall]:sync_id/async_id)", "steps_csv_folders"])
for key in tabs[2][1]:
    runs, dirs = [], []
    for n, t, d in tabs:
        r = t.get(key)
        if not r or not r["speedup_steady"]:
            continue
        s = float(r["speedup_steady"])
        stall = any(r[f"{m}_steady_sd_s"] and float(r[f"{m}_steady_sd_s"]) > 0.1 * float(r[f"{m}_steady_mean_s"])
                    for m in ("sync", "async"))
        runs.append((n, s, stall, r["sync_id"], r["async_id"]))
        dirs.append(f"{n}:{d}")
    if len(runs) < 2:
        continue
    v = [x[1] for x in runs]
    w.writerow(list(key) + [len(v), f"{st.mean(v):.3f}", f"{min(v):.3f}", f"{max(v):.3f}",
                            " ".join(f"{n}:{s:.3f}{'[stall]' if sl else ''}:{a}/{b}" for n, s, sl, a, b in runs),
                            " ".join(dirs)])
