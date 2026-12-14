#!/usr/bin/env python3
"""Split every P1 run's time into base compute, compute inflation, base I/O and I/O inflation.

    breakdown.py [results/eval/p1]      writes breakdown.csv there and prints it

Per step, with C the compute time alone, I the sync run's I/O time per step
and D its drain at the end (n steps):
  base compute       C, the same work run alone, from the sync run.  Not the async run's own
                     t_alone: PDC's servers already poll then, which is interference
  compute inflation  the slowest rank's compute time, less C
  base I/O           what an async run must still wait for without interference:
                     ((n - 1) max(0, I - C) + I + D) / n; for a sync run, I + D / n
  I/O inflation      exposed I/O, less base I/O.  Negative when the background
                     I/O does better than that model, so it is not clipped.
The four add up to the wall time of the run divided by n.
"""
import csv
import glob
import os
import sys


def rows(path):
    with open(path) as f:
        return list(csv.DictReader(f))


def split(summary, steps, sync, sync_steps):
    n = len(steps)
    c = float(sync["t_alone"])
    comp = sum(float(s["compute_max"]) for s in steps) / n
    wall = (sum(float(s["wall"]) for s in steps) + float(summary["t_final"])) / n
    i = sum(float(s["io"]) for s in sync_steps) / len(sync_steps)
    d = float(sync["t_final"])
    if summary["mode"] == "sync":
        base_io = i + d / n
    else:
        base_io = ((n - 1) * max(0.0, i - c) + i + d) / n
    return {"steps": n, "wall": wall, "base_compute": c, "compute_inflation": comp - c, "base_io": base_io,
            "io_inflation": wall - comp - base_io}


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../results/eval/p1")
    out = []
    for d in sorted(glob.glob(root + "/*/*_n*/steps")):
        machine, case = d.split(os.sep)[-3:-1]
        workload, nodes = case.rsplit("_n", 1)
        for f in sorted(glob.glob(d + "/*.summary.csv")):
            dm, mode, place = (os.path.basename(f)[:-len(".summary.csv")].split(".") + [""])[:3]
            base = "%s/%s.sync.none" % (d, dm)
            if f.endswith(".stage.summary.csv") or mode == "alone" or not os.path.exists(base + ".summary.csv"):
                continue
            s = rows(f)[-1]
            r = split(s, rows(f[:-len(".summary.csv")] + ".csv"), rows(base + ".summary.csv")[-1], rows(base + ".csv"))
            r.update(machine=machine, workload=workload, nodes=nodes, dm=dm, mode=mode, placement=place)
            out.append(r)
    walls = {(r["machine"], r["workload"], r["nodes"], r["dm"]): r["wall"] for r in out if r["mode"] == "sync"}
    cols = ["machine", "workload", "nodes", "dm", "mode", "placement", "steps", "wall", "base_compute", "compute_inflation", "base_io", "io_inflation", "speedup"]
    if not out:
        sys.exit("no results below %s" % root)
    with open(root + "/breakdown.csv", "w") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in out:
            r["speedup"] = walls[r["machine"], r["workload"], r["nodes"], r["dm"]] / r["wall"]
            line = ["%.4f" % r[c] if isinstance(r[c], float) else r[c] for c in cols]
            w.writerow(line)
            print(" ".join("%-10s" % str(x)[:17] for x in line))


if __name__ == "__main__":
    main()
