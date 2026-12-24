#!/usr/bin/env python3
"""16-node BD-CATS reads vs ranks per node: per point, sync read, compute, async exposed wait, async compute growth,
ceiling = sync step / max(compute, read), speedup and ideal%. From the main summary table.
Run from this folder: python3 pdc_reads_ppn.py > pdc_reads_ppn.csv"""
import csv, sys
R = [r for r in csv.DictReader(open("../../perlmutter-10step/p1_perlmutter_10step.summary.csv"))
     if "BD-CATS" in r["workload"] and r["nodes"] == "16" and r["workload"].split()[0] in ("DGEMM", "STREAM")]
R.sort(key=lambda r: (r["workload"], r["data_manager"], int(r["ranks_per_node"])))
w = csv.writer(sys.stdout, lineterminator="\n")
w.writerow(["workload", "dm", "ppn", "mib_per_rank", "compute_s", "sync_read_s", "read_to_compute", "sync_step_s",
            "async_compute_s", "async_compute_growth_s", "async_exposed_wait_s", "async_step_s", "ceiling",
            "speedup_steady", "ideal_pct", "sync_id", "async_id"])
for r in R:
    f = lambda k: float(r[k])
    c, io, s = f("raw_compute_s"), f("raw_io_s"), f("sync_steady_mean_s")
    w.writerow([r["workload"].split()[0], r["data_manager"], r["ranks_per_node"], r["mib_per_rank"], c, io,
                "%.3f" % (io / c), s, f("async_compute_steady_s"), "%.3f" % (f("async_compute_steady_s") - c),
                f("async_io_wait_steady_s"), f("async_steady_mean_s"), "%.3f" % (s / max(c, io)),
                r["speedup_steady"], r["ideal_pct_steady"], r["sync_id"], r["async_id"]])
