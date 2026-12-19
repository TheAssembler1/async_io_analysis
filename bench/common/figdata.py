#!/usr/bin/env python3
"""Tidy per-config table for the figures, from a results directory (stdlib only).

  python3 bench/common/figdata.py --runs <dir with <id>.steps.csv> [--index smoke.csv] -o figdata.csv

Every workload writes <id>.steps.csv with the common DESIGN.md columns (rank_max_compute_s,
compute_alone_s, io_issue_s, io_wait_s, datamove_s[, datamove_alone_s]) even when its summary
CSV has its own schema (aio_bench, gpu_dlio, DLIO, SW4/WarpX/Nyx). This script averages those
per config over steps, skipping the first step (warm-up) when there are 3 or more, and adds
the time-breakdown segments used by the figures:

  base_compute_s        compute per step measured alone (no I/O) in the same run
  compute_inflation_s   compute per step with I/O minus base_compute_s
  io_visible_s          I/O time per step on the critical path (issue + wait)
  base_io_s             I/O per step of the SYNC twin (same machine, nodes, workload, DM; same
                        placement if run, else the default one): the full cost of the I/O
                        when nothing overlaps it
  io_hidden_s           async only: max(0, base_io_s - io_visible_s), I/O taken off the path
  io_inflation_s        async only: max(0, io_visible_s - base_io_s), async costing more than sync
  datamove_s / datamove_alone_s / datamove_inflation_s   GPU host<->device copies
  ref_compute_alone_s   base_compute_s of the HDF5 sync run of the same machine/nodes/workload
                        (compute per step is common across DMs; use it when a run's own
                        "alone" baseline is itself contaminated: baseline_contaminated = 1 for
                        PDC shared/smt runs whose servers busy-poll on the ranks' cores, i.e.
                        without PDC_SERVER_PROGRESS_SLEEP_US in the run's env.json)
  base_source           "alone" (measured in this run) or "sync_twin" (apps: compute of the sync
                        run of the same machine/nodes/app/DM, which has no output overlap)
  compute_slowdown      (base_compute_s + compute_inflation_s) / base_compute_s
  compute_slowdown_vs_ref  same, against ref_compute_alone_s
  step_s                compute + io_visible + datamove per step

Identity columns (machine, nodes, workload, dm, mode, placement, result, error) come from the
index CSV (smoke.csv) when given, else from the config ID S-<workload>-<...>-<dm>-<mode>-<placement>-N<n>.
"""
import argparse
import json
import csv
import glob
import os
import statistics as st

STEP_COLS = ["rank_max_compute_s", "compute_alone_s", "io_issue_s", "io_wait_s", "datamove_s", "datamove_alone_s"]
EXTRA_COLS = ["main_cpu_s_compute", "bg_cpu_s_compute", "ivcsw_compute", "ipc_compute",
              "llc_miss_per_kinst_compute", "kernel_bw_node_gbs", "halo_mpi_s", "halo_stencil_s",
              "dm_queued_ops", "io_memcpy_bytes"]


def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def mean_cols(path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) >= 3:
        rows = rows[1:]
    out = {"n_steps": len(rows)}
    for c in STEP_COLS + EXTRA_COLS:
        v = [x for x in (fnum(r.get(c)) for r in rows) if x is not None]
        out[c] = st.mean(v) if v else None
        if c in ("rank_max_compute_s", "io_issue_s", "io_wait_s") and len(v) > 1:
            out[c + "_sd"] = st.stdev(v)
    return out


def pdc_server_idle_sleep(env_json):
    """True if the run's PDC servers sleep when idle (PDC_SERVER_PROGRESS_SLEEP_US > 0 in its env)."""
    try:
        with open(env_json) as f:
            e = json.load(f)
    except (OSError, ValueError):
        return False
    e = e.get("env", e) if isinstance(e, dict) else {}
    try:
        return int(str(e.get("PDC_SERVER_PROGRESS_SLEEP_US") or 0)) > 0
    except ValueError:
        return False


def ident_from_id(cid):
    parts = cid.split("-")
    d = {"config": cid}
    if parts and parts[-1].startswith("N") and parts[-1][1:].isdigit():
        d["nodes"] = parts[-1][1:]
        parts = parts[:-1]
    for i, p in enumerate(parts):
        if p in ("hdf5", "adios2", "pdc") and i + 2 < len(parts) + 1:
            d["dm"] = p
            d["mode"] = parts[i + 1] if i + 1 < len(parts) else ""
            d["placement"] = parts[i + 2] if i + 2 < len(parts) else ""
            d["workload"] = "-".join(parts[1:i])
            break
    return d


# Run-matrix labels -> the run's AIO_* values (same mapping as matrix.py config_env)
_PLACEMENT = {"Shared core": "shared", "SMT sibling": "smt", "Reserved core": "reserved", "Server node": "server-node"}
_PDC_PLACEMENT = {"Co-located, shared core": "shared", "Co-located, SMT sibling": "smt",
                  "Co-located, reserved core": "reserved", "Dedicated server nodes": "server-node"}


def from_matrix_row(r):
    """Index entry from a collect.py row (run-matrix columns): the identity columns figdata keys on, plus
    the matrix fields the figures group by. Timing columns come from the steps file, not from here."""
    dm = str(r.get("Data manager", "")).strip().lower()
    pl = _PDC_PLACEMENT.get(r.get("PDC server placement", ""), "reserved") if dm == "pdc" \
        else _PLACEMENT.get(r.get("Placement", ""), "shared")
    return {"config": r["Config ID"], "machine": str(r.get("Machine", "")).strip().lower(),
            "nodes": r.get("Compute nodes", ""), "workload": r.get("Workload", ""), "dm": dm,
            "mode": str(r.get("Mode", "")).strip().lower(), "placement": pl,
            "tier": r.get("Tier", ""), "ppn": r.get("Ranks per node", ""),
            "direction": r.get("I/O direction", ""), "ratio": r.get("Compute:I/O ratio", ""),
            "regime": r.get("Compute:I/O regime", ""), "scaling": r.get("Scaling", ""),
            "node_type": r.get("Node type", ""), "baseline_id": r.get("Paired sync baseline ID", ""),
            "job_rc": r.get("job_rc", "")}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", required=True)
    ap.add_argument("--index", help="smoke.csv: machine,nodes,workload,dm,mode,placement,config,result,seconds,error")
    ap.add_argument("--machine", default="")
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()

    index = {}
    if a.index:
        with open(a.index, newline="") as f:
            for r in csv.DictReader(f):
                if r.get("Config ID"):  # collect.py output: run-matrix columns per config (P1 runs)
                    r = from_matrix_row(r)
                if r.get("config"):
                    index[r["config"]] = r
    rows = []
    for p in sorted(glob.glob(os.path.join(a.runs, "*.steps.csv"))):
        cid = os.path.basename(p)[:-len(".steps.csv")]
        if cid.endswith("-noprof") or "-calib" in cid:
            continue
        d = dict(ident_from_id(cid))
        d.update({k: v for k, v in index.get(cid, {}).items() if v not in (None, "")})
        d.setdefault("machine", a.machine)
        d.update(mean_cols(p))
        d["pdc_server_idle_sleep"] = pdc_server_idle_sleep(os.path.join(a.runs, cid + ".env.json"))
        rows.append(d)
    if a.index:  # configs that failed (no steps file): identity only, no timings
        seen = {r["config"] for r in rows}
        for cid, r in index.items():
            if cid not in seen:
                d = dict(r)
                for c in STEP_COLS + EXTRA_COLS:
                    d[c] = fnum(d.get(c))
                rows.append(d)

    def key(r, mode=None):
        return (r.get("machine"), r.get("nodes"), r.get("workload"), r.get("dm"), r.get("placement"),
                mode or r.get("mode"))

    by = {key(r): r for r in rows}
    ref = {}
    for r in rows:
        if r.get("dm") == "hdf5" and r.get("mode") == "sync" and r.get("compute_alone_s") is not None:
            ref.setdefault((r.get("machine"), r.get("nodes"), r.get("workload")), r["compute_alone_s"])
    def sync_twin(r):
        """Sync run of the same machine/nodes/workload/DM: same placement if it exists, else any."""
        t = by.get(key(r, "sync"))
        if t is None:
            cands = [x for x in rows if x.get("mode") == "sync" and (x.get("machine"), x.get("nodes"), x.get("workload"),
                     x.get("dm")) == (r.get("machine"), r.get("nodes"), r.get("workload"), r.get("dm"))]
            t = cands[0] if cands else None
        return t

    for r in rows:
        r["base_source"] = "alone" if r.get("compute_alone_s") is not None else ""
        if r.get("compute_alone_s") is None and r.get("rank_max_compute_s") is not None:
            # apps (SW4/WarpX/Nyx) measure compute alone only in the sync run: use the sync twin's
            t = sync_twin(r)
            if t is not None and t.get("compute_alone_s") is not None:
                r["compute_alone_s"] = t["compute_alone_s"]
                r["base_source"] = "sync_twin"
    for r in rows:
        c, ca = r.get("rank_max_compute_s"), r.get("compute_alone_s")
        io = None if r.get("io_issue_s") is None and r.get("io_wait_s") is None else \
            (r.get("io_issue_s") or 0) + (r.get("io_wait_s") or 0)
        r["base_compute_s"] = ca
        r["compute_inflation_s"] = None if c is None or ca is None else c - ca
        r["compute_slowdown"] = None if not ca or c is None else c / ca
        rc = ref.get((r.get("machine"), r.get("nodes"), r.get("workload")))
        r["ref_compute_alone_s"] = rc
        r["compute_slowdown_vs_ref"] = None if not rc or c is None else c / rc
        r["io_visible_s"] = io
        twin = sync_twin(r)
        bio = None
        if twin is not None:
            bio = (twin.get("io_issue_s") or 0) + (twin.get("io_wait_s") or 0) \
                if twin.get("io_issue_s") is not None or twin.get("io_wait_s") is not None else None
        r["base_io_s"] = bio
        if r.get("mode") == "async" and bio is not None and io is not None:
            r["io_hidden_s"] = max(0.0, bio - io)
            r["io_inflation_s"] = max(0.0, io - bio)
        dm, dma = r.get("datamove_s"), r.get("datamove_alone_s")
        r["datamove_inflation_s"] = None if dm is None or dma is None else dm - dma
        r["step_s"] = None if c is None else c + (io or 0) + (dm or 0)
        # PDC servers on the ranks' cores slow the "alone" compute too, unless their loop sleeps when
        # idle (defaults.sh since Dec 18; before that they spun a whole core each)
        r["baseline_contaminated"] = int(r.get("dm") == "pdc" and r.get("placement") in ("shared", "smt")
                                         and not r.get("pdc_server_idle_sleep"))

    cols = ["machine", "nodes", "workload", "dm", "mode", "placement", "config", "result", "error", "n_steps",
            "base_compute_s", "compute_inflation_s", "compute_slowdown", "ref_compute_alone_s",
            "compute_slowdown_vs_ref", "baseline_contaminated", "base_source", "io_visible_s", "base_io_s", "io_hidden_s",
            "io_inflation_s", "datamove_s", "datamove_alone_s", "datamove_inflation_s", "step_s",
            "rank_max_compute_s", "rank_max_compute_s_sd", "compute_alone_s", "io_issue_s", "io_issue_s_sd",
            "io_wait_s", "io_wait_s_sd"] + EXTRA_COLS
    with open(a.output, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=lambda r: (str(r.get("machine")), str(r.get("workload")), str(r.get("dm")),
                                             str(r.get("placement")), str(r.get("mode")), str(r.get("nodes")))):
            w.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in r.items() if k in cols})
    print(f"{len(rows)} configs -> {a.output}")


if __name__ == "__main__":
    main()
