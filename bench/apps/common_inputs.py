"""Shared helpers for the WarpX / Nyx weak-scaling input generators (bench/apps/*/gen_inputs.py)."""
import csv
import json
import math
import os


def factor3(n):
    """Most cubic factorisation n = px*py*pz with px <= py <= pz."""
    best = None
    for px in range(1, int(round(n ** (1 / 3))) + 2):
        if n % px:
            continue
        m = n // px
        for py in range(px, int(m ** 0.5 + 1e-9) + 1):
            if m % py:
                continue
            pz = m // py
            if pz < py:
                continue
            score = pz / px
            if best is None or score < best[0]:
                best = (score, (px, py, pz))
    return best[1] if best else (1, 1, n)


def block_for_bytes(nbytes, ncomp, bytes_per_val=8, mult=8, side=None):
    """Per-rank box (nx, ny, nz), all multiples of `mult`, holding ~nbytes of ncomp-component
    cell data. nx = ny = side (default: largest multiple of `mult` <= cube root)."""
    cells = nbytes / (ncomp * bytes_per_val)
    if side is None:
        side = max(mult, int(cells ** (1 / 3)) // mult * mult)
    nz = max(mult, int(round(cells / (side * side) / mult)) * mult)
    return side, side, nz


def parse_ratio(r):
    """'2:1' -> 2.0 (compute seconds per I/O second); 'app' -> None (app-defined interval)."""
    if not r:
        return 1.0
    if str(r).strip().lower() == "app":
        return None
    if ":" in str(r):
        a, b = str(r).split(":", 1)
        return float(a) / float(b)
    return float(r)


def steps_per_output(arg, ratio, calib, default):
    """Number of compute steps between outputs.
    arg: int-like or 'auto'. With 'auto' and a calibration summary CSV (the sync-HDF5 baseline
    of the same app/machine/nodes, written by common_tinyprofiler.py), choose
    N = ceil(ratio * io_per_output / compute_per_step); otherwise `default`."""
    if arg not in (None, "", "auto"):
        return max(1, int(arg)), "fixed"
    if ratio is None:  # the app's own output interval
        return default, "app default"
    if calib and os.path.exists(calib):
        with open(calib) as f:
            row = next(csv.DictReader(f))
        k = float(row["outputs"])
        n = float(row["steps_per_output"])
        comp_step = float(row["compute_s"]) / (k * n)
        io_out = (float(row["io_issue_s"]) + float(row["io_wait_s"]) +
                  float(row["datamove_s"])) / k
        if comp_step > 0:
            return max(1, math.ceil(ratio * io_out / comp_step)), f"calibrated:{calib}"
    return default, "default"


def write_meta(path, meta):
    with open(path, "w") as f:
        json.dump(meta, f, indent=1, sort_keys=True)
