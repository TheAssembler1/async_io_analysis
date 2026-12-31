#!/usr/bin/env python3
"""SW4 per-step CSV(s) (written by the AioStepLog patch) -> bench/DESIGN.md result files.

  summarize.py --config ID --outdir DIR --meta meta.json --steps a.csv [b.csv ...]
               [--alone alone.steps.csv] [--mode sync|async] [--dm hdf5|pdc]
               [--kind write|restart] [--wall SECONDS] [--status ok]

write  : one input CSV (rows = output steps 1..K) is copied to DIR/ID.steps.csv.
restart: one CSV per restart repetition (each has one step-0 row = the restart read);
         they become rows 1..R of DIR/ID.steps.csv.
compute_alone_s: from --alone (same deck without output, rows matched by step); in sync
mode without --alone it is rank_max_compute_s (nothing overlaps); otherwise empty.
Summary columns follow bench/apps/common_tinyprofiler.py (SUMMARY_FIELDS).
"""
import argparse
import csv
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common_tinyprofiler import STEP_FIELDS, SUMMARY_FIELDS  # noqa: E402


def rows_of(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--meta", required=True)
    ap.add_argument("--steps", nargs="+", required=True)
    ap.add_argument("--alone", default="")
    ap.add_argument("--mode", default="sync")
    ap.add_argument("--dm", default="hdf5")
    ap.add_argument("--kind", choices=["write", "restart"], default="write")
    ap.add_argument("--wall", type=float, default=None)
    ap.add_argument("--status", default="ok")
    a = ap.parse_args()
    meta = json.load(open(a.meta))

    rows = []
    if a.kind == "restart":
        for i, p in enumerate(a.steps, 1):
            if not os.path.exists(p):
                continue
            r0 = [r for r in rows_of(p) if r["step"] == "0"]
            if r0:
                r = dict(r0[0])
                r["step"] = str(i)
                rows.append(r)
    elif os.path.exists(a.steps[0]):
        rows = rows_of(a.steps[0])

    alone = {}
    if a.alone and os.path.exists(a.alone):
        alone = {r["step"]: r["rank_max_compute_s"] for r in rows_of(a.alone)}
    for r in rows:
        if r["step"] in alone:
            r["compute_alone_s"] = alone[r["step"]]
        elif a.mode == "sync" and not r.get("compute_alone_s"):
            r["compute_alone_s"] = r["rank_max_compute_s"]

    os.makedirs(a.outdir, exist_ok=True)
    with open(os.path.join(a.outdir, f"{a.config}.steps.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=STEP_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    def tot(col):
        v = [fnum(r.get(col)) for r in rows]
        v = [x for x in v if x is not None]
        return round(sum(v), 6) if v else ""

    io = (tot("io_issue_s") or 0) + (tot("io_wait_s") or 0)
    nbytes = sum(fnum(r["bytes"]) or 0 for r in rows)
    summ = dict(
        config_id=a.config, app="sw4" if a.kind == "write" else "sw4-restart",
        machine=os.environ.get("AIO_MACHINE", ""), dm=a.dm, mode=a.mode,
        nodes=meta["nodes"], ppn=meta["ppn"], ranks=meta["ranks"], outputs=len(rows),
        steps_per_output=meta["steps_per_output"], mib_per_rank=meta["mib_per_rank"],
        bytes_per_output=meta["bytes_per_output"], compute_s=tot("rank_max_compute_s"),
        compute_alone_s=tot("compute_alone_s"), io_issue_s=tot("io_issue_s"),
        io_wait_s=tot("io_wait_s"), datamove_s=tot("datamove_s"),
        final_wait_s=(rows[-1]["io_wait_s"] if rows and a.kind == "write" else ""),
        init_io_s="", total_s=(round(a.wall, 3) if a.wall is not None else ""),
        eff_write_gibs=(round(nbytes / io / 2**30, 3) if io > 0 else ""),
        status=a.status if rows else "no-steps")
    with open(os.path.join(a.outdir, f"{a.config}.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS)
        w.writeheader()
        w.writerow(summ)
    print(json.dumps(summ))


if __name__ == "__main__":
    main()
