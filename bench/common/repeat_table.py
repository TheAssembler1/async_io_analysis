#!/usr/bin/env python3
"""Spread over repeated runs: one row per async method, from several summary tables (summary_table.py).

  python3 bench/common/repeat_table.py run1.summary.csv rep1.summary.csv rep2.summary.csv -o repeats.csv

A method is the same workload, nodes, ranks per node, data per rank, ratio, data manager, placement and phase.
For each value: mean, min and max over the runs that have it, and n, the number of runs.
"""
import argparse
import csv
import statistics as st
import sys

KEY = ["workload", "nodes", "ranks_per_node", "mib_per_rank", "planned_ratio", "data_manager", "placement",
       "phase"]
VALS = ["sync_steady_mean_s", "async_first_step_s", "async_steady_mean_s", "async_last_step_s", "speedup_steady",
        "sync_total_s", "async_total_s", "speedup_total", "close_server_async_s"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tables", nargs="+")
    ap.add_argument("-o", default="-")
    a = ap.parse_args()
    runs = []
    for t in a.tables:
        with open(t, newline="") as f:
            runs.append({tuple(r[k] for k in KEY): r for r in csv.DictReader(f)})
    keys = [k for k in runs[0] if sum(k in r for r in runs) > 1]
    out = []
    for k in keys:
        row = list(k) + [sum(k in r for r in runs)]
        for v in VALS:
            x = [float(r[k][v]) for r in runs if k in r and r[k][v] != ""]
            row += ["%.3f" % st.mean(x), "%.3f" % min(x), "%.3f" % max(x)] if x else ["", "", ""]
        out.append(row)
    f = sys.stdout if a.o == "-" else open(a.o, "w", newline="")
    w = csv.writer(f, lineterminator="\n")
    w.writerow(KEY + ["n"] + ["%s_%s" % (v, s) for v in VALS for s in ("mean", "min", "max")])
    w.writerows(out)


if __name__ == "__main__":
    main()
