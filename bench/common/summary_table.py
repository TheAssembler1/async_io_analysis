#!/usr/bin/env python3
"""One row per method from an exported results directory (see export_results.py).

  python3 bench/common/summary_table.py results/p1/perlmutter/p1_perlmutter.csv -o summary.csv

Seconds. Raw compute, raw I/O and the sync step are the sync run's means over its steps.
Runs are 3 steps long (Llama: 6) and async steps differ in kind, so each is listed:
  writes  step 1 has no earlier write in the background; step 3 includes the final drain
          (async_final_drain_s), a write that no compute overlaps
  reads   step 1 includes a read that no compute overlaps; step 3 issues no next read
Only step 2 has both the overlapped I/O and its background load.
speedup_step2 = sync step 2 / async step 2: one sample each; blank for the DLIO workloads, where not
every step writes. speedup_total = sync total / async total over all steps, including the I/O that
nothing overlaps. ideal_pct_step2 = max(raw compute, raw I/O) / async step 2.
close_server (PDC) is per run and in none of the other times.
"""
import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from figdata import step_walls, visible_io  # noqa: E402

KEYS = ["Workload", "Compute nodes", "Ranks per node", "Data per rank per timestep (MiB)",
        "Compute:I/O ratio", "Data manager"]
OUT = ["workload", "nodes", "ranks_per_node", "mib_per_rank", "planned_ratio", "data_manager", "placement",
       "raw_compute_s", "raw_io_s", "measured_ratio", "sync_step_s", "sync_step2_s",
       "async_compute_step2_s", "async_io_wait_step2_s", "async_step1_s", "async_step2_s", "async_step3_s",
       "async_final_drain_s", "sync_total_s", "async_total_s", "speedup_step2", "speedup_total",
       "ideal_pct_step2", "close_server_sync_s", "close_server_async_s", "sync_id", "async_id"]


def num(x):
    return float(x) if x not in (None, "") else 0.0


def steps(path):
    with open(path, newline="") as f:
        r = list(csv.DictReader(f))
    comp = [num(x.get("rank_max_compute_s")) for x in r]
    io = [x or 0 for x in visible_io(r)]
    dm = [num(x.get("datamove_s")) for x in r]
    walls = step_walls(r)
    if None in walls:   # SW4, WarpX, Nyx, DLIO: no timestamps
        walls = [c + i + d for c, i, d in zip(comp, io, dm)]
    raw = num(r[0].get("compute_alone_s")) or sum(comp) / len(comp)
    return {"raw": raw, "comp": comp, "io": io, "walls": walls}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("table")
    ap.add_argument("-o", default="-")
    a = ap.parse_args()
    runs = os.path.join(os.path.dirname(os.path.abspath(a.table)), "runs")
    with open(a.table, newline="") as f:
        rows = {r["Config ID"]: r for r in csv.DictReader(f)}
    data = {c: steps(os.path.join(runs, c + ".steps.csv")) for c in rows
            if os.path.exists(os.path.join(runs, c + ".steps.csv"))}
    out = []
    for c, r in rows.items():
        b = r["Paired sync baseline ID"]
        if r["Mode"] == "Sync" or c not in data or b not in data:
            continue
        s, d = data[b], data[c]
        if len(d["walls"]) < 3:
            sys.exit("%s has only %d steps" % (c, len(d["walls"])))
        step = sum(s["walls"]) / len(s["walls"])
        # wall time minus raw compute: ranks waiting for others count as I/O here, as in the step time
        rio = max(step - s["raw"], 0)
        v = [r[k] for k in KEYS] + [r["Placement"]]
        t = [s["raw"], rio, s["raw"] / rio if rio else 0, step, s["walls"][1], d["comp"][1], d["io"][1]] + d["walls"][:3] + [
             num(r.get("t_final") or r.get("final_wait_s")), sum(s["walls"]), sum(d["walls"]),
             s["walls"][1] / d["walls"][1], sum(s["walls"]) / sum(d["walls"]), 100 * max(s["raw"], rio) / d["walls"][1],
             num(rows[b].get("pdc_close_server_s")), num(r.get("pdc_close_server_s"))]
        t = ["%.3f" % x for x in t]
        if "DLIO" in r["Workload"]:
            for k in ("speedup_step2", "ideal_pct_step2"):
                t[OUT.index(k) - len(v)] = ""
        out.append(v + t + [b, c])
    out.sort(key=lambda x: (x[0], int(x[1]), int(x[2]), float(x[3] or 0), x[4], x[5], x[6]))
    f = sys.stdout if a.o == "-" else open(a.o, "w", newline="")
    w = csv.writer(f, lineterminator="\n")
    w.writerow(OUT)
    w.writerows(out)


if __name__ == "__main__":
    main()
