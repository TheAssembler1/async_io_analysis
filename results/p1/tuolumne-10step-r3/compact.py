#!/usr/bin/env python3
"""Compact view of p1_tuolumne_10step_r3.summary.csv, one row per async method grouped by figure:
steady steps 2-9 (mean, sd), step 1 and step 10 apart. python3 compact.py > p1_tuolumne_10step_r3.compact.csv"""
import csv, os, sys
d = os.path.dirname(os.path.abspath(__file__))
R = list(csv.DictReader(open(os.path.join(d, "p1_tuolumne_10step_r3.summary.csv"))))
def fig(r):
    w, n, p, m = r["workload"], int(r["nodes"]), int(r["ranks_per_node"]), r["mib_per_rank"]
    default = r["placement"] == ("Reserved core" if r["data_manager"] == "PDC" else "Shared core")
    if m in ("64", "1024") and n == 8 and "VPIC" in w: return "sensitivity"
    if "GPU kernel" in w: return "gpu_dlio" if n != 8 else "heatmap_8n"
    if r["planned_ratio"] == "app": return "apps"
    if "VPIC" in w and n == 8 and r["planned_ratio"] == "2:1" and not default: return "placement"
    if "VPIC" in w and n == 8: return "heatmap_8n"
    if "VPIC" in w and n == 16 and p != 32: return "strong_16n"
    if "VPIC" in w and n == 16: return "weak+strong_16n"
    if "VPIC" in w: return "weak"
    return "reads"
f = lambda x: float(x) if x else float("nan")
w = csv.writer(sys.stdout, lineterminator="\n")
w.writerow(["figure", "workload", "nodes", "ranks_per_node", "mib_per_rank", "ratio", "data_manager", "placement", "phase",
            "sync_steady_s", "sync_steady_sd_s", "async_steady_s", "async_steady_sd_s", "speedup_steady",
            "sync_step1_s", "async_step1_s", "speedup_step1", "sync_last_s", "async_last_s", "async_final_drain_s",
            "speedup_total", "close_server_async_s"])
O = sorted(R, key=lambda r: (fig(r), r["workload"], int(r["nodes"]), int(r["ranks_per_node"]), float(r["mib_per_rank"]), r["planned_ratio"], r["data_manager"], r["placement"], r["phase"]))
for r in O:
    if r["placement"] == "Server node":   # Noah, Dec 22: too different a setup to compare
        continue
    s1, a1 = f(r["sync_first_step_s"]), f(r["async_first_step_s"])
    w.writerow([fig(r), r["workload"], r["nodes"], r["ranks_per_node"], r["mib_per_rank"], r["planned_ratio"], r["data_manager"],
                r["placement"], r["phase"], r["sync_steady_mean_s"], r["sync_steady_sd_s"], r["async_steady_mean_s"],
                r["async_steady_sd_s"], r["speedup_steady"], r["sync_first_step_s"], r["async_first_step_s"],
                "%.3f" % (s1 / a1) if a1 else "", r["sync_last_step_s"], r["async_last_step_s"], r["async_final_drain_s"],
                r["speedup_total"], r["close_server_async_s"]])
