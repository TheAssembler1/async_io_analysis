#!/usr/bin/env python3
"""Weak-scaling SW4 input deck (LOH.1-like layered box) for the EQSIM rows.

Problem: SCEC LOH.1 material (1 km layer vs=2000 over a vs=3464 half-space,
examples/scec/LOH.1-h50.in in the SW4 repo), one Gaussian moment-tensor source at
the centre, supergrid absorbing layers, ONE Cartesian grid (no topography / mesh
refinement, so every rank does the same work). h and the depth are fixed; the
horizontal extent grows with the rank count so that every rank owns the same
column of side x side x nz points (SW4 decomposes only in x and y).

Output per output step and rank:
  checkpoint (HDF5 `checkpoint ... hdf5=1` or PDC `pdc=async|sync`):
    (2 + 2*nmech) fields x 3 components x npts(window) x 8 B; no attenuation -> 48 B/point.
    The point count is chosen so this is ~= --mib-per-rank minus --image-mib.
  optional image stream (--image-mib > 0): `ssioutput` (ESSI HDF5 velocity volume, float32)
    over the whole horizontal domain down to a depth sized to --image-mib per rank,
    sampled every dumpInterval steps, flushed once per output step (bufferInterval).
    NOTE: SW4's ssioutput waits for its async writes inside each flush (ESSI3D.C
    write_progress -> H5ESwait), so this stream is effectively synchronous; default 0.

Cadence: steps_per_output (cycleInterval) is app-defined (fixed default, CONFIRM after the
calibration run) or 'auto' = ceil(ratio * io / compute) from the sync-HDF5 baseline summary
CSV (bench/apps/common_inputs.steps_per_output), so compute per step is identical across DMs.

Variants:
  write   : outputs x steps_per_output time steps, checkpoint every steps_per_output.
  alone   : same deck without any output (compute_alone_s baseline).
  prep    : writes ONE checkpoint at cycle steps_per_output (restart-read rows' input).
  restart : restarts from --restart-file in --restart-path and runs --restart-steps steps,
            no output (cycleInterval larger than the run: SW4 only sets the HDF5 flag
            through set_checkpoint_file, so a cycleInterval is required).

Writes <out>/sw4.in and <out>/meta.json.
"""
import argparse
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common_inputs import parse_ratio, steps_per_output, write_meta  # noqa: E402

GHOST = 2           # SW4 4th-order scheme: 2 ghost points
MIB = 1024 * 1024


def decompose(nranks):
    """(px, py), px >= py, as square as possible. With nx/px == ny/py SW4's
    proc_decompose_2d (parallelStuff.C) picks exactly this split (cost |nx/p1 - ny/p2| = 0)."""
    best = (nranks, 1)
    for py in range(1, int(nranks ** 0.5 + 1e-9) + 1):
        if nranks % py == 0:
            best = (nranks // py, py)
    return best


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--datadir", required=True, help="fileio path= (checkpoints go here)")
    ap.add_argument("--nodes", type=int, required=True)
    ap.add_argument("--ppn", type=int, required=True)
    ap.add_argument("--variant", choices=["write", "alone", "prep", "restart"], default="write")
    ap.add_argument("--dm", choices=["hdf5", "pdc"], default="hdf5")
    ap.add_argument("--mode", choices=["sync", "async"], default="sync")
    ap.add_argument("--mib-per-rank", type=float, default=1024.0)
    ap.add_argument("--image-mib", type=float, default=0.0)
    ap.add_argument("--outputs", type=int, default=15)
    ap.add_argument("--steps-per-output", default="200")  # CONFIRM after the sync calibration run
    ap.add_argument("--ratio", default="2:1", help="compute:I/O target for 'auto'")
    ap.add_argument("--calib", default="", help="sync-HDF5 baseline summary CSV for 'auto'")
    ap.add_argument("--h", type=float, default=50.0, help="grid spacing [m] (LOH.1-h50)")
    ap.add_argument("--min-depth", type=float, default=17000.0,
                    help="lower bound for the depth [m] (LOH.1: 17 km)")
    ap.add_argument("--gp", type=int, default=30, help="supergrid layer thickness [points]")
    ap.add_argument("--side", type=int, default=0,
                    help="points per rank in x and y (0: derive from size and depth)")
    ap.add_argument("--restart-file", default="")
    ap.add_argument("--restart-path", default="")
    ap.add_argument("--restart-cycle", type=int, default=0, help="cycle stored in the restart file")
    ap.add_argument("--restart-steps", type=int, default=10, help="time steps after the restart")
    a = ap.parse_args()

    nranks = a.nodes * a.ppn
    px, py = decompose(nranks)
    nfields = 2                                   # Um, U (no attenuation: nmech = 0)
    bpp = nfields * 3 * 8                         # checkpoint bytes per grid point
    ck_bytes = (a.mib_per_rank - a.image_mib) * MIB
    pts = ck_bytes / bpp                          # window points per rank
    # depth: as close to LOH.1's 17 km as fits with a square column >= 128 points per side
    if a.side:
        side = a.side
    else:
        nz_w = max(int(a.min_depth / a.h) + 1 + 2 * GHOST, 1)
        side = max(64, int(math.sqrt(pts / nz_w)))
    nz_w = int(pts // (side * side))              # window points in z incl. 2+2 ghosts
    nz = nz_w - 2 * GHOST
    # global points incl. ghosts must split evenly: nx + 2*GHOST = px * side
    nx = px * side - 2 * GHOST
    ny = py * side - 2 * GHOST
    X, Y, Z = (nx - 1) * a.h, (ny - 1) * a.h, (nz - 1) * a.h
    ck_rank = side * side * nz_w * bpp            # interior ranks; boundary ranks ~equal

    spo, spo_src = steps_per_output(a.steps_per_output, parse_ratio(a.ratio), a.calib, 200)
    if a.variant == "prep":
        outputs, steps = 1, spo
    elif a.variant == "restart":
        outputs = 0
        steps = a.restart_cycle + a.restart_steps
    else:
        outputs, steps = a.outputs, a.outputs * spo

    L = []
    L.append(f"# generated by bench/apps/sw4/gen_input.py variant={a.variant} dm={a.dm} mode={a.mode}")
    L.append(f"# {nranks} ranks = {px} x {py}, {side} x {side} x {nz_w} window points/rank, "
             f"checkpoint {ck_rank / MIB:.1f} MiB/rank/output")
    L.append(f"fileio path={a.datadir} verbose=0 printcycle={max(1, min(spo, 100))}")
    L.append(f"grid h={a.h:g} x={X:g} y={Y:g} z={Z:g}")
    L.append(f"time steps={steps}")
    L.append(f"supergrid gp={a.gp}")
    # LOH.1 (SCEC): layer over half-space, Gaussian source at the centre, 2 km deep
    L.append("block vp=6000 vs=3464 rho=2700")
    L.append("block vp=4000 vs=2000 rho=2600 z2=1000")
    L.append(f"source x={X / 2:g} y={Y / 2:g} z=2000 mxy=1e18 t0=0.36 freq=16.6667 type=Gaussian")

    ckflag = "hdf5=1" if a.dm == "hdf5" else f"pdc={a.mode}"
    if a.variant in ("write", "prep"):
        L.append(f"checkpoint cycleInterval={spo} file=ck {ckflag}")
    elif a.variant == "restart":
        if not a.restart_file:
            sys.exit("--restart-file required for --variant restart")
        rp = f" restartpath={a.restart_path}" if a.restart_path else ""
        # cycleInterval > run length: nothing is written, but the HDF5/PDC flag is set
        L.append(f"checkpoint cycleInterval={10 * steps + 1000000} file=ck {ckflag} "
                 f"restartfile={a.restart_file}{rp}")

    img_rank = 0
    if a.image_mib > 0 and a.variant == "write":
        # buffer b samples taken every d steps, flushed every d*b = spo steps
        b = next((k for k in (8, 5, 4, 2, 1) if spo % k == 0), 1)
        d = spo // b
        layers = max(1, int(a.image_mib * MIB / (b * side * side * 3 * 4)))
        depth = (layers - 1) * a.h
        img_rank = b * side * side * layers * 12
        L.append(f"ssioutput file=img xmin=0 xmax={X:g} ymin=0 ymax={Y:g} depth={depth:g} "
                 f"precision=4 dumpInterval={d} bufferInterval={b}")

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "sw4.in"), "w") as f:
        f.write("\n".join(L) + "\n")
    meta = dict(app="sw4", variant=a.variant, dm=a.dm, mode=a.mode, nodes=a.nodes, ppn=a.ppn,
                ranks=nranks, px=px, py=py, side=side, nz_window=nz_w, h=a.h,
                domain_m=[X, Y, Z], grid_points=[nx, ny, nz],
                outputs=outputs, steps_per_output=spo, steps_per_output_source=spo_src,
                time_steps=steps, mib_per_rank=a.mib_per_rank,
                ckpt_bytes_per_rank=ck_rank, image_bytes_per_rank=img_rank,
                bytes_per_output=(ck_rank + img_rank) * nranks)
    write_meta(os.path.join(a.out, "meta.json"), meta)
    print(f"sw4.in: {nranks} ranks ({px}x{py}), domain {X / 1e3:.2f} x {Y / 1e3:.2f} x "
          f"{Z / 1e3:.2f} km, {nx * ny * nz / 1e6:.1f} M points, ckpt {ck_rank / MIB:.0f} MiB/rank, "
          f"{outputs} outputs every {spo} steps ({spo_src})")


if __name__ == "__main__":
    main()
