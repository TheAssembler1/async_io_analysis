#!/usr/bin/env python3
"""Units file for the sleep kernel (no-contention baseline).

Rule (Perlmutter and Tuolumne alike): the sleep lasts as long as DGEMM's standalone compute time per step
(t_alone) at the same nodes, ranks per node, MiB per rank and ratio. aio_bench's sleep unit is 1 us, so
units = t_alone x 1e6. The sleep is never calibrated: pass the file with AIO_UNITS_FILE.

  sleep_units.py <dgemm units.csv> <out.csv>
  e.g. sleep_units.py $AIO_OUTDIR/calib/perlmutter-dgemm-vpic-N8xP32-256m-r2to1.units.csv \\
                      $AIO_OUTDIR/calib/perlmutter-sleep-vpic-N8xP32-256m-r2to1.units.csv

Where no DGEMM run exists at that scale (Perlmutter: 1, 2 and 4 nodes), use DGEMM's target instead,
ratio x the sync HDF5 I/O time per step from the scale's I/O calibration (<key>.io.csv, kernel none):

  sleep_units.py --from-io <io.csv> <ratio> <out.csv>      (DGEMM t_alone was within 0.01% of it at 8 nodes)

The output keeps the DGEMM row (so nodes/ranks/ratio/tcomp_target stay visible) with kernel=sleep,
units = t_alone x 1e6 and the DGEMM units kept in dgemm_units."""
import csv, sys
if sys.argv[1] == "--from-io":
    src, ratio, dst = sys.argv[2], float(sys.argv[3].split(":")[0]), sys.argv[4]
    r = dict(list(csv.DictReader(open(src)))[-1])
    t = ratio * float(r["t_io_step"])
    r.update(kernel="sleep", ratio="%g" % ratio, tcomp_target="%.4f" % t, units="%.0f" % (t * 1e6),
             t_alone="%.4f" % t, sizing="ratio x sync HDF5 t_io_step (no DGEMM run at this scale)")
    r["workload"] = r.get("workload", "").split(" + ")[-1] and "Sleep + " + r["workload"].split(" + ")[-1]
    w = csv.DictWriter(open(dst, "w", newline=""), fieldnames=list(r))
    w.writeheader(); w.writerow(r)
    print(f"{dst}: sleep {t:.4f} s per step = {r['units']} us ({ratio:g} x sync I/O {float(r['t_io_step']):.4f} s)")
    sys.exit(0)
src, dst = sys.argv[1], sys.argv[2]
rows = list(csv.DictReader(open(src)))
if not rows:
    sys.exit(f"{src}: empty")
r = dict(rows[-1])
if r.get("kernel") != "dgemm":
    sys.exit(f"{src}: last row is kernel {r.get('kernel')!r}, expected dgemm")
t = float(r["t_alone"])
if not t > 0:
    sys.exit(f"{src}: t_alone {r['t_alone']!r} is not positive")
r["dgemm_units"] = r["units"]
r["units"] = "%.0f" % (t * 1e6)
r["kernel"] = "sleep"
r["workload"] = r.get("workload", "").replace("DGEMM", "Sleep")
w = csv.DictWriter(open(dst, "w", newline=""), fieldnames=list(r))
w.writeheader(); w.writerow(r)
print(f"{dst}: sleep {t:.4f} s per step = {r['units']} us (DGEMM t_alone; DGEMM units {r['dgemm_units']})")
