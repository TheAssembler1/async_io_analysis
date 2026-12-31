"""Per-step timing records in the bench/DESIGN.md steps.csv schema.

Step k is the interval that ends with the k-th emulated compute call: it contains the
checkpoint issued after step k-1 (if any), the batch load for step k, and compute k.
Readers and checkpoint classes add to the open record via add(); the patched
framework.compute closes it.
"""
import os
import time

FIELDS = ["step", "rank_max_compute_s", "compute_alone_s", "io_issue_s", "io_wait_s", "datamove_s", "bytes"]

_rows = []
_cur = {"io_issue_s": 0.0, "io_wait_s": 0.0, "datamove_s": 0.0, "bytes": 0}
_t_load = None
_read_issue_since_load = 0.0


def add(io_issue_s=0.0, io_wait_s=0.0, nbytes=0, datamove_s=0.0):
    _cur["io_issue_s"] += io_issue_s
    _cur["io_wait_s"] += io_wait_s
    _cur["bytes"] += int(nbytes)
    _cur["datamove_s"] += datamove_s


def add_read_issue(io_issue_s, nbytes=0):
    """Reader-side async submission time (also part of the loader stall)."""
    global _read_issue_since_load
    _read_issue_since_load += io_issue_s
    add(io_issue_s=io_issue_s, nbytes=nbytes)


def load_started():
    global _t_load, _read_issue_since_load
    _t_load = time.perf_counter()
    _read_issue_since_load = 0.0


def load_finished():
    """Data-loader stall seen by the training loop, minus what the reader already booked
    as issue time, is read wait (for sync reads the whole stall is wait)."""
    global _t_load
    if _t_load is not None:
        stall = time.perf_counter() - _t_load
        _cur["io_wait_s"] += max(0.0, stall - _read_issue_since_load)
        _t_load = None


def compute_done(compute_s, compute_alone_s):
    _rows.append(dict(step=len(_rows) + 1, rank_max_compute_s=compute_s, compute_alone_s=compute_alone_s, **_cur))
    for k in _cur:
        _cur[k] = 0 if k == "bytes" else 0.0


def flush_tail():
    """I/O after the last compute (final checkpoint wait) goes into the last step."""
    if _rows and any(_cur.values()):
        for k, v in _cur.items():
            _rows[-1][k] += v
        for k in _cur:
            _cur[k] = 0 if k == "bytes" else 0.0


def write(comm, path_steps, path_summary, summary_extra):
    """Reduce across ranks (max of times, sum of bytes) and write the two CSVs on rank 0."""
    flush_tail()
    rows = comm.gather(_rows, root=0)
    if comm.rank != 0:
        return
    nsteps = min(len(r) for r in rows) if rows else 0
    out = []
    for i in range(nsteps):
        rec = {"step": i + 1}
        for f in FIELDS[1:]:
            vals = [r[i][f] for r in rows]
            rec[f] = sum(vals) if f == "bytes" else max(vals)
        out.append(rec)
    os.makedirs(os.path.dirname(path_steps) or ".", exist_ok=True)
    with open(path_steps, "w") as fh:
        fh.write(",".join(FIELDS) + "\n")
        for r in out:
            fh.write(",".join(f"{r[f]:.6f}" if isinstance(r[f], float) else str(r[f]) for f in FIELDS) + "\n")
    tot = {f: sum(r[f] for r in out) for f in FIELDS[1:]}
    summ = dict(summary_extra)
    summ.update(steps=nsteps, compute_s=tot["rank_max_compute_s"], compute_alone_s=tot["compute_alone_s"],
                io_issue_s=tot["io_issue_s"], io_wait_s=tot["io_wait_s"], datamove_s=tot["datamove_s"],
                bytes=tot["bytes"])
    keys = list(summ)
    with open(path_summary, "w") as fh:
        fh.write(",".join(keys) + "\n" + ",".join(str(summ[k]) for k in keys) + "\n")
