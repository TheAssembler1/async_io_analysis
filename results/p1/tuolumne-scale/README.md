# Weak scaling on Tuolumne, 1 to 32 nodes

Halo and DGEMM with VPIC-IO at 2:1: 32 ranks per node, 256 MiB per rank per step, 10 steps. Two runs per point
(a, b; IDs `S<nodes><run>-<base ID>`), run on Dec 23 2026, 82 configs, 0 failures. Built from `code-scale`
(the 10-step code plus the separate Allreduce timer). 64 and 128 nodes will be added here.
- DGEMM at 1, 2, 4 and 32 nodes: HDF5, ADIOS2 and PDC, plus HDF5 with a reserved core.
- Halo at 32 nodes: the same. Halo at 1, 2 and 4 nodes: HDF5 sync and HDF5 with a reserved core only, because the
  other points are in `../tuolumne-10step` and its repeats. The 8- and 16-node points are there too.

Files: `weak_scaling.csv` (one row per point: both runs, mean, min and max of the steady-step speedup),
`p1_tuolumne_scale.summary.csv`, `.csv`, `.steps.csv`, `runs/` (same columns as `../tuolumne-10step`).
`mkmatrix.py` and `scaletab.py` made the tables.

## Steady-step speedup (sync / async), steps 2 to 9

16 nodes: run 1 of `../tuolumne-10step`. 32 nodes: runs a and b.

| Workload | Method | 16 nodes | 32 nodes (a, b) |
|---|---|---|---|
| Halo | HDF5, shared core | 0.80 | 0.71, 0.70 |
| Halo | HDF5, reserved core | 1.11 | 1.00, 1.09 |
| Halo | ADIOS2, shared core | 0.95 | 0.94, 0.92 |
| Halo | PDC, reserved core | 1.00 | 1.01, 1.00 |
| DGEMM | HDF5, shared core | 0.84 | 0.73, 0.73 |
| DGEMM | HDF5, reserved core | 1.40 | 1.30, 1.31 |
| DGEMM | ADIOS2, shared core | 1.01 | 1.00, 1.01 |
| DGEMM | PDC, reserved core | 1.00 | 0.99, 1.00 |

**Measured.**
- HDF5 async on a shared core slows down further from 16 to 32 nodes for both kernels. Background-thread CPU per
  steady step rises from 6.7 to 9.5 s for Halo and from 8.8 to 13.8-15.5 s for DGEMM.
- DGEMM compute grows by that CPU time (14.1 and 15.8 s against 13.8 and 15.5 s). Halo compute grows by 1.8 times it
  (17.1 and 17.2 s against 9.4 and 9.5 s).
- For Halo HDF5 on a shared core at 32 nodes, MPI time rises from 9.1-9.5 s (sync) to 26.1-26.3 s (async). The grid-sum
  Allreduce holds 16 to 17 s of that rise.
- With a reserved core, DGEMM compute does not grow (0.05 s or less). Halo compute still grows by 6.4 to 7.4 s.

**Limits.**
- `/p/lustre5` has 28 OSTs. HDF5 asks for 2 stripes per node, so its stripe count stops growing at 14 nodes: the 16- and
  32-node runs both use 28 stripes (the MPI-IO log shows `striping_factor = 28` at 32 nodes), while the aggregators
  keep growing (64 at 32 nodes). `Stripe count (fixed)` in the tables gives the capped value.
- The compute amount is calibrated per node count to twice the HDF5 sync write, so raw compute differs between scales.
- DGEMM runs 2b and 4b: the sync HDF5 run used a calibration 0.03% different from its async runs, because
  runs a and b calibrated at the same time. The effect is below the run-to-run spread.
