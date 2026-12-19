#!/usr/bin/env python3
"""Merge per-config result CSVs with the run matrix.

  bench/common/collect.py [--outdir $AIO_OUTDIR] [--xlsx eval_run_matrix.xlsx] [-o results.csv] [--steps] [--why]

Reads $AIO_OUTDIR/<config>.csv (one summary row per config, DESIGN.md contract; the config ID is
taken from a config/config_id column if present, else from the file name) and writes one table:
matrix columns (Config ID, Workload, Data manager, Mode, ...) + every result column, prefixed
"r_" when a name clashes. Also adds the job status (rc, wall seconds) from *.status files.
With --steps, also concatenates <config>.steps.csv into <output>.steps.csv with a config column.
With --why, joins the per-node sampler files (bench/common/sampler.py) with the step phase
timestamps and writes <output>.why_threads.csv and <output>.why_node.csv (see why.py and
DESIGN.md "Root-cause data"), and prints a short per-config summary.
Stdlib + openpyxl only (no pandas needed on login nodes).
"""
import argparse
import csv
import glob
import os
import re
import sys

MATRIX_COLS = ["Config ID", "Tier", "Run priority (P1 must / P2 should / P3 nice)", "Workload", "Class",
               "Data manager", "Mode", "I/O direction", "Placement", "Is sync baseline",
               "Paired sync baseline ID", "Machine", "Node type", "Compute nodes", "Extra PDC server nodes",
               "Ranks per node", "Total ranks", "Data per rank per timestep (MiB)", "Timesteps per run",
               "Compute:I/O ratio", "Compute:I/O regime", "Scaling", "PDC server placement",
               "Stripe count (fixed)"]


def load_matrix(xlsx):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        from matrix import matrix_rows
        header, rows = matrix_rows(xlsx)
    except (ImportError, SystemExit) as e:
        print(f"matrix not loaded ({e}): matrix columns not joined", file=sys.stderr)
        return {}
    return {r[0]: dict(zip(header, r)) for r in rows if r and r[0]}


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


SPLIT = {"-W": ("VPIC-IO", "write", "vpic"), "-R": ("BD-CATS-IO", "read", None)}


def split_base(cid):
    """'VPIC-IO + BD-CATS-IO' configs give two results (Noah, Dec 19): <id>-W (VPIC-IO writes alone)
    and <id>-R (BD-CATS-IO, a new app, reads that output). Returns (base id, suffix) or (cid, "")."""
    for suf in SPLIT:
        if cid.endswith(suf):
            return cid[:-len(suf)], suf
    return cid, ""


def pdc_shutdown(outdir, cid, call_tag=None):
    """PDC shutdown times from the logs: the writer's last "final flush to storage" and which launch
    it came from (run; staging = the launch that wrote a read config's input), and close_server's
    own "total close time" (after the last launch)."""
    def last(path, rx):
        try:
            with open(path, errors="replace") as f:
                # a rerun's log can start with the previous run's srun.err, up to tail's notice
                m = re.findall(rx, f.read().split("srun.err: file truncated")[-1])
        except OSError:
            return ""
        return m[-1] if m else ""
    row = {}
    # srun.err: the live copy of it into <id>.log can miss the last lines
    for sub, src in (("%s.log", ""), ("%s.srun.err", ""), ("%s.sw4/write/sw4.log", "run"), ("%s.sw4/prep/sw4.log", "staging"),
                     ("%s.stage.log", "staging")):  # stage.log: the separate staging job (export_results.py links it)
        t = last(os.path.join(outdir, sub % cid), r"aio: pdc final flush to storage ([0-9.]+) s")
        if t:
            row = {"pdc_final_flush_s": t, "pdc_final_flush_from": src}
            break
    # close_server is PDC's final flush (Noah, Dec 19): the servers write (and fsync) their cache
    # before they answer it. One close_server rank per server, so take the slowest rank of each call.
    # Calls are separated by "aio: close_server call [tag]" (launch.sh); a read config's staging
    # call (tag "staging") wrote its input, the last call ends the run.
    try:
        with open(os.path.join(outdir, cid + ".pdc_server.log"), errors="replace") as f:
            log = f.read()
    except OSError:
        log = ""
    calls = []
    for part in re.split(r"^aio: close_server call", log, flags=re.M):
        ts = [float(x) for x in re.findall(r"total close time = ([0-9.]+)", part)]
        if ts:
            calls.append((part.split("\n", 1)[0].strip(), max(ts)))
    if call_tag:  # the close_server call that ended that launch (e.g. "vpic" for <id>-W)
        calls = [c for c in calls if c[0] == call_tag]
    if calls:
        row["pdc_close_server_s"] = "%.3f" % calls[-1][1]
        st = [t for tag, t in calls if tag == "staging"]
        if st:
            row["pdc_close_server_staging_s"] = "%.3f" % st[-1]
    return row


def overhead(outdir, out):
    """Profiling overhead: per config, mean per-step compute / I/O / step time with profiling on
    (<id>.steps.csv) vs off (<id>-noprof.steps.csv), skipping step 0 (warm-up). A difference is
    flagged when it exceeds 2 standard errors of the profiling-off steps (step-to-step spread)."""
    import statistics as st
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from figdata import visible_io

    def series(path):
        rows = read_csv(path)
        io = [x or 0.0 for x in visible_io(rows)[1:]]
        rows = rows[1:]
        def col(*names):
            for n in names:
                v = [float(r[n]) for r in rows if r.get(n) not in (None, "")]
                if v:
                    return v
            return []
        comp = col("rank_max_compute_s")
        return {"compute_s": comp, "io_s": io, "step_s": [a + b for a, b in zip(comp, io)]}

    rows = []
    for off in sorted(glob.glob(os.path.join(outdir, "*-noprof.steps.csv"))):
        cid = os.path.basename(off)[:-len("-noprof.steps.csv")]
        on = os.path.join(outdir, cid + ".steps.csv")
        if not os.path.exists(on):
            continue
        s_on, s_off = series(on), series(off)
        for k in ("compute_s", "io_s", "step_s"):
            x, y = s_on[k], s_off[k]
            if len(x) < 2 or len(y) < 2:
                continue
            mx, my = st.mean(x), st.mean(y)
            se = st.stdev(y) / len(y) ** 0.5
            rows.append({"config": cid, "metric": k, "mean_profiled": f"{mx:.6g}", "mean_unprofiled": f"{my:.6g}",
                         "diff_pct": f"{100 * (mx - my) / my:.2f}" if my else "",
                         "unprofiled_cv_pct": f"{100 * st.stdev(y) / my:.2f}" if my else "",
                         "significant": int(abs(mx - my) > 2 * se)})
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["config", "metric", "mean_profiled", "mean_unprofiled", "diff_pct",
                                          "unprofiled_cv_pct", "significant"])
        w.writeheader()
        w.writerows(rows)
    sig = sum(int(r["significant"]) for r in rows)
    print(f"overhead: {len(rows)} comparisons, {sig} beyond 2 s.e. of the unprofiled per-step spread -> {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--outdir", default=os.environ.get("AIO_OUTDIR", "."))
    ap.add_argument("--xlsx", default="/mnt/project-files/eval-plan/eval_run_matrix.xlsx")
    ap.add_argument("-o", "--output", default="results.csv")
    ap.add_argument("--steps", action="store_true")
    ap.add_argument("--why", action="store_true", help="root-cause tables from the sampler files")
    ap.add_argument("--why-per-step", action="store_true", help="with --why: one row per step too")
    ap.add_argument("--overhead", action="store_true",
                    help="compare <id> with <id>-noprof (matrix.py --profiling both) -> <o>.overhead.csv")
    ap.add_argument("--quiet", action="store_true", help="with --why: no per-config summary")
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
                   if "." not in os.path.basename(p)[:-4]  # <id>.csv only (not .steps/.ranks/.node*/.bind)
                   and os.path.abspath(p) != os.path.abspath(a.output))
    for p in files:
        stem = os.path.basename(p)[:-4]
        for r in read_csv(p):
            cid = r.get("config") or r.get("config_id") or r.get("Config ID") or stem
            base, suf = split_base(cid)
            if suf and base not in matrix and cid in matrix:
                base, suf = cid, ""
            row = {c: (matrix.get(base) or {}).get(c, "") for c in MATRIX_COLS}
            row["Config ID"] = cid
            if suf:
                wl, d, _ = SPLIT[suf]
                row["Workload"], row["I/O direction"] = wl, d
                if row.get("Paired sync baseline ID"):
                    row["Paired sync baseline ID"] += suf
            row["job_rc"] = status.get(base, {}).get("rc", "")
            row["job_wall_s"] = status.get(base, {}).get("wall_s", "")
            row["source_file"] = os.path.basename(p)
            for k, v in r.items():
                if k is None:
                    continue
                key = k if k not in row else f"r_{k}"
                row[key] = v
                if key not in res_cols:
                    res_cols.append(key)
            if "pdc" in str(row.get("Data manager") or r.get("dm") or cid).lower() or \
                    os.path.exists(os.path.join(a.outdir, base + ".pdc_server.log")):
                for k, v in pdc_shutdown(a.outdir, base, SPLIT[suf][2] if suf else None).items():
                    if k == "pdc_final_flush_from" and not v:
                        v = "staging" if str(row.get("I/O direction")).lower().startswith("read") else "run"
                    row[k] = v
                    if k not in res_cols:
                        res_cols.append(k)
            out_rows.append(row)
    cols = MATRIX_COLS + ["job_rc", "job_wall_s", "source_file"] + [c for c in res_cols if c not in MATRIX_COLS]
    with open(a.output, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(out_rows)
    missing = sorted(set(status) - {split_base(r["Config ID"])[0] for r in out_rows} - {r["Config ID"] for r in out_rows})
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

    if a.overhead:
        overhead(a.outdir, os.path.splitext(a.output)[0] + ".overhead.csv")

    if a.why:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import why
        why.run(a.outdir, os.path.splitext(a.output)[0], per_step=a.why_per_step, quiet=a.quiet)


if __name__ == "__main__":
    main()
