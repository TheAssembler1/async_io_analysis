#!/usr/bin/env python3
"""Per-point table for the PDC reserved-core sleeping-server check. Usage: agg_sl.py sl_runs.csv > table.md
Server write throughput = 85.9 GB/node (10 steps x 8 GiB) / span of server writes (sampler, 100 ms buckets > 1 MB);
runs where the sampler saw less than 99% of the bytes are marked * (old sampler missed server threads) and left
out of the throughput mean."""
import csv, sys, statistics as st, collections
P = {"T1-0024": ("DGEMM", "0.1:1"), "T1-0025": ("DGEMM", "0.1:1"), "T1-0074": ("Halo", "0.1:1"), "T1-0075": ("Halo", "0.1:1"),
     "T1-0018": ("DGEMM", "0.5:1"), "T1-0019": ("DGEMM", "0.5:1"), "T1-0068": ("Halo", "0.5:1"), "T1-0069": ("Halo", "0.5:1"),
     "T1-0012-N8": ("DGEMM", "2:1"), "T1-0013-N8": ("DGEMM", "2:1")}
g = collections.defaultdict(list)
for r in csv.DictReader(open(sys.argv[1])):
    base = r["config"][3:].rsplit("-", 2)[0]
    k, ratio = P[base]; g[(ratio, k, r["mode"], r["prog"])].append(r)
def f(rows, col, ok=lambda r: True):
    v = [float(r[col]) for r in rows if ok(r)]
    tag = lambda r: ("%.2f" % float(r[col])) + ("" if ok(r) else "*")
    return "%.2f (%s; %.2f-%.2f)" % (st.mean(v), " / ".join(tag(r) for r in rows), min(v), max(v)) if v else "-"
full = lambda r: float(r["srv_gb_node"]) >= 0.99 * 85.9
for r in [x for v in g.values() for x in v]:
    r["tput"] = "%.3f" % (85.9 / float(r["srv_write_span_s"]))
print("| ratio | kernel | mode | server loop | step s | exposed I/O s | server close s | server write GB/s per node | server CPU cores per node |")
print("|---|---|---|---|---|---|---|---|---|")
order = {"0.1:1": 0, "0.5:1": 1, "2:1": 2}
for key in sorted(g, key=lambda k: (order[k[0]], k[1], k[2], k[3])):
    rows = sorted(g[key], key=lambda r: r["rep"])
    print("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (key + (f(rows, "step_s"), f(rows, "exposed_io_s"), f(rows, "close_s"),
          f(rows, "tput", full), f(rows, "srv_cpu_cores_node", full))))
