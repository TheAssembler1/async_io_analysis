#!/usr/bin/env python3
"""Merge per-config result CSVs with the run matrix.

  bench/common/collect.py [--outdir $AIO_OUTDIR] [--xlsx eval_run_matrix.xlsx] [-o results.csv] [--steps]

Reads $AIO_OUTDIR/<config>.csv (one summary row per config, DESIGN.md contract; the config ID is
taken from a config/config_id column if present, else from the file name) and writes one table:
matrix columns (Config ID, Workload, Data manager, Mode, ...) + every result column, prefixed
"r_" when a name clashes. Also adds the job status (rc, wall seconds) from *.status files.
With --steps, also concatenates <config>.steps.csv into <output>.steps.csv with a config column.
Stdlib + openpyxl only (no pandas needed on login nodes).
"""
import argparse
import csv
import glob
import os
import sys

MATRIX_COLS = ["Config ID", "Tier", "Run priority (P1 must / P2 should / P3 nice)", "Workload", "Class",
               "Data manager", "Mode", "I/O direction", "Placement", "Is sync baseline",
               "Paired sync baseline ID", "Machine", "Node type", "Compute nodes", "Extra PDC server nodes",
               "Ranks per node", "Total ranks", "Data per rank per timestep (MiB)", "Timesteps per run",
               "Compute:I/O ratio", "Compute:I/O regime", "Scaling", "PDC server placement",
               "Stripe count (fixed)"]


def load_matrix(xlsx):
    try:
        import openpyxl
    except ImportError:
        print("openpyxl missing: matrix columns not joined", file=sys.stderr)
        return {}
    ws = openpyxl.load_workbook(xlsx, data_only=True, read_only=True)["Run Matrix"]
    rows = ws.iter_rows(min_row=2, values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    return {r[0]: dict(zip(header, r)) for r in rows if r and r[0]}


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--outdir", default=os.environ.get("AIO_OUTDIR", "."))
    ap.add_argument("--xlsx", default="/mnt/project-files/eval-plan/eval_run_matrix.xlsx")
    ap.add_argument("-o", "--output", default="results.csv")
    ap.add_argument("--steps", action="store_true")
    a = ap.parse_args()

    matrix = load_matrix(a.xlsx) if os.path.exists(a.xlsx) else {}
    status = {}
    for p in glob.glob(os.path.join(a.outdir, "*.status")):
        for line in open(p):
            parts = line.strip().split(",")
            if len(parts) == 4:
                status[parts[0]] = {"rc": parts[1], "wall_s": int(parts[3]) - int(parts[2])}

    out_rows, res_cols = [], []
    files = sorted(p for p in glob.glob(os.path.join(a.outdir, "*.csv"))
                   if not p.endswith(".steps.csv") and os.path.abspath(p) != os.path.abspath(a.output))
    for p in files:
        stem = os.path.basename(p)[:-4]
        for r in read_csv(p):
            cid = r.get("config") or r.get("config_id") or r.get("Config ID") or stem
            row = {c: (matrix.get(cid) or {}).get(c, "") for c in MATRIX_COLS}
            row["Config ID"] = cid
            row["job_rc"] = status.get(cid, {}).get("rc", "")
            row["job_wall_s"] = status.get(cid, {}).get("wall_s", "")
            row["source_file"] = os.path.basename(p)
            for k, v in r.items():
                if k is None:
                    continue
                key = k if k not in row else f"r_{k}"
                row[key] = v
                if key not in res_cols:
                    res_cols.append(key)
            out_rows.append(row)
    cols = MATRIX_COLS + ["job_rc", "job_wall_s", "source_file"] + [c for c in res_cols if c not in MATRIX_COLS]
    with open(a.output, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(out_rows)
    missing = sorted(set(status) - {r["Config ID"] for r in out_rows})
    print(f"{len(out_rows)} rows from {len(files)} files -> {a.output}"
          + (f"; {len(missing)} configs ran but wrote no CSV: {' '.join(missing[:10])}" if missing else ""))

    if a.steps:
        steps_out = os.path.splitext(a.output)[0] + ".steps.csv"
        n, cols = 0, ["config"]
        all_rows = []
        for p in sorted(glob.glob(os.path.join(a.outdir, "*.steps.csv"))):
            cid = os.path.basename(p)[:-len(".steps.csv")]
            for r in read_csv(p):
                r = {"config": cid, **r}
                cols += [k for k in r if k not in cols]
                all_rows.append(r)
                n += 1
        with open(steps_out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(all_rows)
        print(f"{n} step rows -> {steps_out}")


if __name__ == "__main__":
    main()
