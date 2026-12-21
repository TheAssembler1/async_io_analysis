#!/usr/bin/env python3
"""One row per method from an exported results directory (see export_results.py).

  python3 bench/common/summary_table.py results/p1/<dir>/<name>.csv -o summary.csv

Seconds. A run has N steps, and three kinds are kept apart:
  first step   writes: no earlier write in the background; reads: includes a read that no compute overlaps
  steady       steps 2 to N-1, each with overlapped I/O and its background load: mean, sample standard
               deviation, min and max over those steps (deviation blank when there is only one)
  last step    writes: includes the final drain (async_final_drain_s), a write that no compute overlaps;
               reads: issues no next read
No steady value includes the first or the last step. Raw compute is the kernel alone; the sync values and raw I/O
(sync step minus raw compute) are steady means too. speedup_steady = sync mean / async mean of the steady steps;
speedup_total = sync total / async total over all steps. ideal_pct_steady = max(raw compute, raw I/O) / async
steady mean. The GPU kernel + DLIO workload writes a checkpoint every second step, so its deviation covers steps
with and without one; its steady ratios are blank in 3-step runs. Llama writes N checkpoints and then reads N:
one row per phase. close_server (PDC) is per run and in none of the other times.
"""
import argparse
import csv
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from figdata import step_walls, visible_io  # noqa: E402

KEYS = ["Workload", "Compute nodes", "Ranks per node", "Data per rank per timestep (MiB)",
        "Compute:I/O ratio", "Data manager"]
OUT = ["workload", "nodes", "ranks_per_node", "mib_per_rank", "planned_ratio", "data_manager", "placement", "phase",
       "steps", "steady_steps", "raw_compute_s", "raw_io_s", "measured_ratio",
       "sync_first_step_s", "sync_steady_mean_s", "sync_steady_sd_s", "sync_steady_min_s", "sync_steady_max_s",
       "sync_last_step_s", "async_compute_steady_s", "async_io_wait_steady_s",
       "async_first_step_s", "async_steady_mean_s", "async_steady_sd_s", "async_steady_min_s", "async_steady_max_s",
       "async_last_step_s", "async_final_drain_s", "sync_total_s", "async_total_s", "speedup_steady", "speedup_total",
       "ideal_pct_steady", "close_server_sync_s", "close_server_async_s", "sync_id", "async_id"]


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


def stats(w):
    """first, steady mean, sd, min, max, last"""
    m = w[1:-1]
    return [w[0], st.mean(m), st.stdev(m) if len(m) > 1 else None, min(m), max(m), w[-1]]


def phases(workload, n):
    if "Llama" in workload:
        return [("write", slice(0, n // 2)), ("read", slice(n // 2, n))]
    return [("", slice(0, n))]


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
        n = len(d["walls"])
        if n != len(s["walls"]):
            sys.exit("%s has %d steps, its sync run %s has %d" % (c, n, b, len(s["walls"])))
        for phase, sl in phases(r["Workload"], n):
            sw, dw = s["walls"][sl], d["walls"][sl]
            k = len(dw)
            if k < 3:
                sys.exit("%s has only %d steps" % (c, k))
            S, D = stats(sw), stats(dw)
            # wall time minus raw compute: ranks waiting for others count as I/O here, as in the step time
            rio = max(S[1] - s["raw"], 0)
            v = [r[x] for x in KEYS] + [r["Placement"], phase, k, k - 2]
            t = [s["raw"], rio, s["raw"] / rio if rio else 0] + S + [st.mean(d["comp"][sl][1:-1]),
                 st.mean(d["io"][sl][1:-1])] + D + [num(r.get("t_final") or r.get("final_wait_s")), sum(sw), sum(dw),
                 S[1] / D[1], sum(sw) / sum(dw), 100 * max(s["raw"], rio) / D[1],
                 num(rows[b].get("pdc_close_server_s")), num(r.get("pdc_close_server_s"))]
            t = ["" if x is None else "%.3f" % x for x in t]
            if "DLIO" in r["Workload"] and k == 3:
                for x in ("speedup_steady", "ideal_pct_steady"):
                    t[OUT.index(x) - len(v)] = ""
            out.append(v + t + [b, c])
    out.sort(key=lambda x: (x[0], int(x[1]), int(x[2]), float(x[3] or 0), x[4], x[5], x[6], x[7] == "read"))
    f = sys.stdout if a.o == "-" else open(a.o, "w", newline="")
    w = csv.writer(f, lineterminator="\n")
    w.writerow(OUT)
    w.writerows(out)


if __name__ == "__main__":
    main()
