#!/usr/bin/env python3
"""Turn WarpX / Nyx stdout (AMReX TinyProfiler reports + per-step timing lines) into the
bench/DESIGN.md per-step CSV and summary row.

Per-step CSV (one row per *output* step k = 1..K; each covers the N compute steps that end
with output k):
    step,rank_max_compute_s,compute_alone_s,io_issue_s,io_wait_s,datamove_s,bytes

Definitions (all seconds, max over ranks unless noted):
  WarpX (stdout of one run with warpx.tiny_profiler_flush_interval = the diag interval):
    wall_k     = sum of "STEP n ends ... This step = X s" over the N steps of interval k (rank 0;
                 every step ends in collectives, so this is ~ the slowest rank)
    io_k       = delta incl-max  Diagnostics::FilterComputePackFlush()
    write_k    = delta incl-max  FlushFormatOpenPMD::WriteToFile()
    d2h_k      = delta incl-max  WarpXOpenPMDPlot::WriteOpenPMDFields::D2H[_Span|_sync]()
    wait_k     = HDF5:   delta incl-max WarpXOpenPMDPlot::Init::CloseSeries()  (aio patch: the
                         previous Series' async-VOL event set is waited for here)
                 ADIOS2: "BeginStep, wait on async write was = X" (BP5 engine param verbose=1,
                         rank 0 after a barrier) printed inside interval k
                 + for k = K the end-of-run drain: incl-max WarpX::Finalize() (aio patch)
    rank_max_compute_s = wall_k - io_k
    datamove_s = (io_k - write_k) [filter/coarsen/pack on the device] + d2h_k
    io_issue_s = write_k - d2h_k - (wait_k without the final drain)
  Nyx (stdout with AMREX_HDF5_AIO_TIMING=1, amrex patch):
    compute    = sum of "[STEP n] Coarse TimeStep time: X" over the interval (max over ranks)
    plot_k     = "Write plotfile time = X" (Amr::writePlotFile, max over ranks)
    AIO_HDF5_PLOTFILE ... wait_s d2h_s pack_s total_s (max over ranks, amrex patch)
    io_wait_s  = wait_s  (+ AIO_HDF5_FINAL_WAIT max over ranks for k = K)
    datamove_s = (plot_k - total_s) [derive + copy into the plot MultiFab, dirs] + d2h_s + pack_s
    io_issue_s = total_s - wait_s - d2h_s - pack_s
    The plotfile Amr writes at step 0 (initialisation) is reported in the summary only.
  Deltas of cumulative per-region max-over-ranks are an approximation of the per-interval
  max over ranks (TinyProfiler only reports min/avg/max of the cumulative times).

compute_alone_s: from --alone <steps.csv of the same config run with output disabled>
(run.sh AIO_APP_ALONE=1); in sync mode without --alone it is set to rank_max_compute_s
(nothing overlaps the computation); otherwise left empty.

Usage:
  common_tinyprofiler.py warpx --log stdout.txt --meta meta.json --config ID --outdir DIR
                               [--alone ID.alone.steps.csv] [--mode sync|async] [--dm hdf5|adios2]
  common_tinyprofiler.py nyx   (same arguments)
  common_tinyprofiler.py tiny  --log stdout.txt [--report -1]   # dump one report as CSV
"""
import argparse
import csv
import json
import os
import re
import sys

STEP_FIELDS = ["step", "rank_max_compute_s", "compute_alone_s", "io_issue_s", "io_wait_s",
               "datamove_s", "bytes"]
SUMMARY_FIELDS = ["config_id", "app", "machine", "dm", "mode", "nodes", "ppn", "ranks",
                  "outputs", "steps_per_output", "mib_per_rank", "bytes_per_output",
                  "compute_s", "compute_alone_s", "io_issue_s", "io_wait_s", "datamove_s",
                  "final_wait_s", "init_io_s", "total_s", "eff_write_gibs", "status"]

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


# ----------------------------------------------------------------------------- TinyProfiler
def parse_tinyprofiler(lines):
    """Return a list of reports in output order. Each report:
    {'start': line index, 'total': (min, avg, max), 'excl': {name: {...}}, 'incl': {name: {...}}}
    Only the main tables are read; 'BEGIN REGION ... END REGION' sub-reports are skipped."""
    reports = []
    cur = None
    mode = None          # None | 'excl' | 'incl'
    in_region = False
    hline_seen = 0
    tot_re = re.compile(r"TinyProfiler total time across processes \[min\.\.\.avg\.\.\.max\]:\s*"
                        rf"({_NUM})\s*\.\.\.\s*({_NUM})\s*\.\.\.\s*({_NUM})")
    row_re = re.compile(rf"^(?P<name>\S.*?)\s+(?P<n>{_NUM})\s+(?P<mn>{_NUM})\s+(?P<av>{_NUM})"
                        rf"\s+(?P<mx>{_NUM})\s+(?P<pct>{_NUM})%\s*$")
    for i, line in enumerate(lines):
        m = tot_re.search(line)
        if m:
            cur = {"start": i, "total": tuple(float(x) for x in m.groups()),
                   "excl": {}, "incl": {}}
            reports.append(cur)
            mode, in_region, hline_seen = None, False, 0
            continue
        if cur is None:
            continue
        s = line.rstrip("\n")
        if s.startswith("BEGIN REGION "):
            in_region = True
            continue
        if s.startswith("END REGION "):
            in_region = False
            continue
        if in_region:
            continue
        if s.startswith("Name") and "Excl. Min" in s:
            mode, hline_seen = "excl", 1
            continue
        if s.startswith("Name") and "Incl. Min" in s:
            mode, hline_seen = "incl", 1
            continue
        if s.startswith("Name") and ("Nalloc" in s or "MaxMem" in s):
            mode = None
            continue
        if mode is None:
            continue
        if set(s.strip()) == {"-"}:
            hline_seen += 1
            if hline_seen >= 3:          # header hline, header, hline, rows..., closing hline
                mode = None
            continue
        m = row_re.match(s)
        if m:
            name = m.group("name").strip()
            if name.endswith("[sync]"):
                name = name[: -len("[sync]")]
            rec = cur[mode].setdefault(name, {"ncalls": 0.0, "min": 0.0, "avg": 0.0, "max": 0.0})
            # a [sync] and a plain timer of the same name: add them up
            rec["ncalls"] += float(m.group("n"))
            rec["min"] += float(m.group("mn"))
            rec["avg"] += float(m.group("av"))
            rec["max"] += float(m.group("mx"))
    return reports


def region(report, name, kind="incl", stat="max"):
    if report is None:
        return 0.0
    rec = report[kind].get(name)
    return rec[stat] if rec else 0.0


# ----------------------------------------------------------------------------- helpers
def read_lines(path):
    with open(path, errors="replace") as f:
        return f.readlines()


def load_meta(path):
    if not path:
        return {}
    with open(path) as f:
        return json.load(f)


def load_alone(path):
    if not path or not os.path.exists(path):
        return {}
    with open(path) as f:
        return {int(r["step"]): float(r["rank_max_compute_s"]) for r in csv.DictReader(f)}


def clamp(x):
    return x if x > 0 else 0.0


def fmt(x):
    if x is None or x == "":
        return ""
    if isinstance(x, float):
        return f"{x:.6f}"
    return str(x)


def write_outputs(rows, summary, outdir, config, suffix=""):
    os.makedirs(outdir, exist_ok=True)
    spath = os.path.join(outdir, f"{config}{suffix}.steps.csv")
    with open(spath, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(STEP_FIELDS)
        for r in rows:
            w.writerow([fmt(r.get(k)) for k in STEP_FIELDS])
    path = os.path.join(outdir, f"{config}{suffix}.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(SUMMARY_FIELDS)
        w.writerow([fmt(summary.get(k)) for k in SUMMARY_FIELDS])
    return spath, path


def finish(rows, meta, args, app, final_wait, init_io, total, status):
    alone = load_alone(args.alone)
    mode = args.mode or meta.get("mode", "")
    for r in rows:
        if r["step"] in alone:
            r["compute_alone_s"] = alone[r["step"]]
        elif mode == "sync" or args.noio:
            r["compute_alone_s"] = r["rank_max_compute_s"]
        else:
            r["compute_alone_s"] = ""
    bpo = int(meta.get("bytes_per_output", 0))
    for r in rows:
        r["bytes"] = 0 if args.noio else bpo
    s = {k: "" for k in SUMMARY_FIELDS}
    s.update({"config_id": args.config, "app": app, "machine": meta.get("machine", ""),
              "dm": args.dm or meta.get("dm", ""), "mode": mode,
              "nodes": meta.get("nodes", ""), "ppn": meta.get("ppn", ""),
              "ranks": meta.get("ranks", ""), "outputs": len(rows),
              "steps_per_output": meta.get("steps_per_output", ""),
              "mib_per_rank": meta.get("mib_per_rank_actual", meta.get("mib_per_rank", "")),
              "bytes_per_output": 0 if args.noio else bpo,
              "final_wait_s": final_wait, "init_io_s": init_io, "total_s": total,
              "status": status})
    for k in ("rank_max_compute_s", "io_issue_s", "io_wait_s", "datamove_s"):
        s[{"rank_max_compute_s": "compute_s"}.get(k, k)] = sum(float(r[k]) for r in rows)
    ca = [r["compute_alone_s"] for r in rows if r["compute_alone_s"] != ""]
    s["compute_alone_s"] = sum(ca) if len(ca) == len(rows) and rows else ""
    io_time = s["io_issue_s"] + s["io_wait_s"] + s["datamove_s"]
    if bpo and io_time > 0 and not args.noio:
        s["eff_write_gibs"] = bpo * len(rows) / io_time / 2**30
    suffix = ".alone" if args.noio else ""
    return write_outputs(rows, s, args.outdir, args.config, suffix)


# ----------------------------------------------------------------------------- WarpX
WX_IO = "Diagnostics::FilterComputePackFlush()"
WX_WRITE = "FlushFormatOpenPMD::WriteToFile()"
WX_D2H = ("WarpXOpenPMDPlot::WriteOpenPMDFields::D2H()",
          "WarpXOpenPMDPlot::WriteOpenPMDFields::D2H_Span()",
          "WarpXOpenPMDPlot::WriteOpenPMDFields::D2H_sync()")
WX_CLOSE = "WarpXOpenPMDPlot::Init::CloseSeries()"
WX_FINAL = "WarpX::Finalize()"


def warpx(args):
    lines = read_lines(args.log)
    meta = load_meta(args.meta)
    N = int(meta.get("steps_per_output", 0)) or None
    K = int(meta.get("outputs", 0)) or None
    dm = args.dm or meta.get("dm", "")
    step_end = re.compile(rf"^STEP (\d+) ends\.")
    this_step = re.compile(rf"This step = ({_NUM}) s")
    step_start = re.compile(r"^STEP (\d+) starts")
    flush_at = re.compile(r"^Tiny profiler flush at step (\d+)")
    bp5_wait = re.compile(rf"BeginStep, wait on async write was = ({_NUM})")
    total_re = re.compile(rf"^Total Time\s*:\s*({_NUM})")

    reports = parse_tinyprofiler(lines)
    rep_by_start = {r["start"]: r for r in reports}
    walls, waits_adios, flush_reports = {}, {}, {}
    cur_step, last_end, pending_flush, total = 0, None, None, ""
    for i, line in enumerate(lines):
        m = step_start.match(line)
        if m:
            cur_step = int(m.group(1))
            continue
        m = step_end.match(line)
        if m:
            last_end = int(m.group(1))
            continue
        m = this_step.search(line)
        if m and last_end is not None:
            walls[last_end] = float(m.group(1))
            last_end = None
            continue
        m = bp5_wait.search(line)
        if m:
            waits_adios[cur_step] = waits_adios.get(cur_step, 0.0) + float(m.group(1))
            continue
        m = flush_at.match(line)
        if m:
            pending_flush = int(m.group(1))
            continue
        if i in rep_by_start and pending_flush is not None:
            flush_reports[pending_flush] = rep_by_start[i]
            pending_flush = None
        m = total_re.match(line)
        if m:
            total = float(m.group(1))
    final_report = reports[-1] if reports else None
    nsteps = max(walls) if walls else 0
    if not N:
        N = nsteps // K if K else nsteps
    if not K:
        K = nsteps // N if N else 0
    status = "ok"
    if nsteps < N * K:
        status = f"incomplete:{nsteps}/{N * K}_steps"
    have_flush = all((k * N) in flush_reports for k in range(1, K + 1))
    if not have_flush and not args.noio:
        status += ";no_per_step_tinyprofiler(totals_spread_evenly)"

    rows, prev = [], None
    for k in range(1, K + 1):
        lo, hi = (k - 1) * N + 1, k * N
        wall = sum(walls.get(s, 0.0) for s in range(lo, hi + 1))
        if have_flush:
            cur = flush_reports[hi]
            d = lambda name, c=cur, p=prev: clamp(region(c, name) - region(p, name))
            prev = cur
        else:
            d = lambda name: region(final_report, name) / K if K else 0.0
        io = d(WX_IO)
        write = d(WX_WRITE)
        d2h = sum(d(n) for n in WX_D2H)
        if dm == "adios2":
            wait = sum(v for s, v in waits_adios.items() if lo <= s <= hi)
        else:
            wait = d(WX_CLOSE)
        rows.append({"step": k, "rank_max_compute_s": clamp(wall - io),
                     "io_issue_s": clamp(write - d2h - wait),
                     "io_wait_s": wait, "datamove_s": clamp(io - write) + d2h})
    final_wait = region(final_report, WX_FINAL) if final_report else 0.0
    if rows:
        rows[-1]["io_wait_s"] += final_wait
    return finish(rows, meta, args, "warpx", final_wait, "", total, status)


# ----------------------------------------------------------------------------- Nyx
def nyx(args):
    lines = read_lines(args.log)
    meta = load_meta(args.meta)
    N = int(meta.get("steps_per_output", 0)) or None
    K = int(meta.get("outputs", 0)) or None
    coarse = re.compile(rf"^\[STEP (\d+)\] Coarse TimeStep time:\s*({_NUM})")
    plot_name = re.compile(r"^PLOTFILE: file = (\S+)")
    plot_time = re.compile(rf"^Write plotfile time = ({_NUM})")
    aio = re.compile(rf"AIO_HDF5_PLOTFILE file=(\S+) step=(\d+) wait_s=({_NUM}) d2h_s=({_NUM})"
                     rf" pack_s=({_NUM}) total_s=({_NUM})")
    final = re.compile(rf"AIO_HDF5_FINAL_WAIT rank=(\d+) wait_s=({_NUM})")
    run_time = re.compile(rf"^Run time = ({_NUM})")
    steps, plots, aios, finals, total = {}, {}, {}, [], ""
    cur_plot_step, last_coarse = None, 0
    for line in lines:
        m = coarse.match(line)
        if m:
            last_coarse = int(m.group(1))
            steps[last_coarse] = float(m.group(2))
            continue
        m = plot_name.match(line)
        if m:
            d = re.search(r"(\d+)$", m.group(1))
            cur_plot_step = int(d.group(1)) if d else last_coarse
            continue
        m = plot_time.match(line)
        if m and cur_plot_step is not None:
            plots[cur_plot_step] = float(m.group(1))
            continue
        m = aio.search(line)
        if m:
            aios[int(m.group(2))] = tuple(float(m.group(i)) for i in range(3, 7))
            continue
        m = final.search(line)
        if m:
            finals.append(float(m.group(2)))
            continue
        m = run_time.match(line)
        if m:
            total = float(m.group(1))
    nsteps = max(steps) if steps else 0
    if not N:
        N = nsteps // K if K else nsteps
    if not K:
        K = nsteps // N if N else 0
    status = "ok" if nsteps >= N * K else f"incomplete:{nsteps}/{N * K}_steps"
    if not args.noio and not aios:
        status += ";no_AIO_HDF5_PLOTFILE_lines"
    rows = []
    for k in range(1, K + 1):
        lo, hi = (k - 1) * N + 1, k * N
        comp = sum(steps.get(s, 0.0) for s in range(lo, hi + 1))
        plot = plots.get(hi, 0.0)
        wait, d2h, pack, h5tot = aios.get(hi, (0.0, 0.0, 0.0, plot))
        rows.append({"step": k, "rank_max_compute_s": comp,
                     "io_issue_s": clamp(h5tot - wait - d2h - pack),
                     "io_wait_s": wait,
                     "datamove_s": clamp(plot - h5tot) + d2h + pack})
    final_wait = max(finals) if finals else 0.0
    if rows:
        rows[-1]["io_wait_s"] += final_wait
    init_io = plots.get(0, "")
    return finish(rows, meta, args, "nyx", final_wait, init_io, total, status)


# ----------------------------------------------------------------------------- CLI
def tiny(args):
    reports = parse_tinyprofiler(read_lines(args.log))
    if not reports:
        sys.exit("no TinyProfiler report found")
    rep = reports[args.report]
    w = csv.writer(sys.stdout)
    w.writerow(["region", "ncalls", "incl_min", "incl_avg", "incl_max",
                "excl_min", "excl_avg", "excl_max"])
    for name in sorted(set(rep["incl"]) | set(rep["excl"])):
        i = rep["incl"].get(name, {})
        e = rep["excl"].get(name, {})
        w.writerow([name, i.get("ncalls", e.get("ncalls", "")),
                    i.get("min", ""), i.get("avg", ""), i.get("max", ""),
                    e.get("min", ""), e.get("avg", ""), e.get("max", "")])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True   # not a keyword in Python 3.6
    for name in ("warpx", "nyx"):
        p = sub.add_parser(name)
        p.add_argument("--log", required=True)
        p.add_argument("--meta", required=True, help="meta.json written by gen_inputs.py")
        p.add_argument("--config", required=True)
        p.add_argument("--outdir", required=True)
        p.add_argument("--alone", help="steps.csv of the output-disabled run (compute alone)")
        p.add_argument("--mode", choices=["sync", "async"])
        p.add_argument("--dm", choices=["hdf5", "adios2"])
        p.add_argument("--noio", action="store_true",
                       help="this log is the output-disabled (compute alone) run")
    p = sub.add_parser("tiny")
    p.add_argument("--log", required=True)
    p.add_argument("--report", type=int, default=-1)
    args = ap.parse_args(argv)
    if args.cmd == "tiny":
        return tiny(args)
    out = warpx(args) if args.cmd == "warpx" else nyx(args)
    print("wrote", *out)


if __name__ == "__main__":
    main()
