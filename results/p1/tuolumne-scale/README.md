# Weak scaling on Tuolumne, 1 to 64 nodes

Halo and DGEMM with VPIC-IO at 2:1: 32 ranks per node, 256 MiB per rank per step, 10 steps. Two runs per point
(a, b; IDs `S<nodes><run>-<base ID>`), run on Dec 23 (1 to 32 nodes) and Dec 27 to 28 2026 (64 nodes), 110 configs, 0 failures. Built from `code-scale`
(the 10-step code plus the separate Allreduce timer). 128 nodes has not been run.
- DGEMM at 1, 2, 4, 32 and 64 nodes: HDF5, ADIOS2 and PDC, plus HDF5 with a reserved core.
- Halo at 32 and 64 nodes: the same. Halo at 1, 2 and 4 nodes: HDF5 sync and HDF5 with a reserved core only, because the
  other points are in `../tuolumne-10step` and its repeats. The 8- and 16-node points are there too.

Files: `weak_scaling.csv` (one row per point: both runs, mean, min and max of the steady-step speedup),
`p1_tuolumne_scale.summary.csv`, `.csv`, `.steps.csv`, `runs/` (same columns as `../tuolumne-10step`).
`mkmatrix.py` and `scaletab.py` made the tables.

## Steady-step speedup (sync / async), steps 2 to 9

16 nodes: run 1 of `../tuolumne-10step`. 32 and 64 nodes: runs a and b.

| Workload | Method | 16 nodes | 32 nodes (a, b) | 64 nodes (a, b) |
|---|---|---|---|---|
| Halo | HDF5, shared core | 0.80 | 0.71, 0.70 | 0.73, 0.75 |
| Halo | HDF5, reserved core | 1.11 | 1.00, 1.09 | 1.14, 1.12 |
| Halo | ADIOS2, shared core | 0.95 | 0.94, 0.92 | 0.97, 0.97 |
| Halo | PDC, reserved core | 1.00 | 1.01, 1.00 | 1.00, 1.01 |
| DGEMM | HDF5, shared core | 0.84 | 0.73, 0.73 | 0.76, 0.76 |
| DGEMM | HDF5, reserved core | 1.40 | 1.30, 1.31 | 1.23, 1.23 |
| DGEMM | ADIOS2, shared core | 1.01 | 1.00, 1.01 | 1.01, 1.00 |
| DGEMM | PDC, reserved core | 1.00 | 0.99, 1.00 | 0.99, 1.21* |

\* The 1.21 is not an async gain. One sync step in run b stalled for 105 s in the I/O issue (160 s against 56 s for the others).
Without that step the ratio is 0.98.

**Measured, 64 nodes.**
- HDF5's sync write time doubles from 32 to 64 nodes (12.1-13.2 to 25.2-26.3 s), as the data doubles. The calibration write
  runs at 20 to 21 GB/s at 64 nodes, against 23 to 24 at 32 and 11 to 13 at 16. ADIOS2's sync write takes 3.7 to 3.9 s at 32
  nodes and 4.0 to 5.4 s at 64.
- Compute is set to twice the HDF5 write, so it also doubles (23-25 to 52-59 s). The two scales have the same planned ratio but
  different step lengths, and ADIOS2 and PDC have less I/O per unit of compute at 64 nodes.
- Compute growth / background CPU, HDF5 on a shared core: Halo 1.77 and 1.78 at 64 nodes, 1.80 and 1.81 at 32. DGEMM 1.02 at both.
  The amplification in Halo does not grow from 32 to 64 nodes.
- With a reserved core, DGEMM compute changes by 0.11 s or less. Halo compute grows by 9.1 and 10.4 s.
- Only 28 nodes write HDF5 data at 32 and at 64 nodes (`../tuolumne-write-span`).

**Inferred.** HDF5's write speed follows the number of nodes that write: 16 at 16 nodes and 28 at 32 and 64 nodes, about 0.7 to 0.8 GB/s
each. ADIOS2 writes the same amount of data to the same file system much faster at 64 nodes, so the OSTs themselves are probably not the limit.
This was not tested with a different stripe layout.

**Measured, up to 32 nodes.**
- HDF5 async on a shared core slows down further from 16 to 32 nodes for both kernels. Background-thread CPU per
  steady step rises from 6.7 to 9.5 s for Halo and from 8.8 to 13.8-15.5 s for DGEMM.
- DGEMM compute grows by that CPU time (14.1 and 15.8 s against 13.8 and 15.5 s). Halo compute grows by 1.8 times it
  (17.1 and 17.2 s against 9.4 and 9.5 s).
- For Halo HDF5 on a shared core at 32 nodes, MPI time rises from 9.1-9.5 s (sync) to 26.1-26.3 s (async). The grid-sum
  Allreduce holds 16 to 17 s of that rise.
- With a reserved core, DGEMM compute does not grow (0.05 s or less). Halo compute still grows by 6.4 to 7.4 s.

**Limits.**
- `/p/lustre5` has 28 OSTs. HDF5 asks for 2 stripes per node, so its stripe count stops growing at 14 nodes: the 16- and
  32-node runs both use 28 stripes, and so do the 64-node runs (the MPI-IO log shows `striping_factor = 28` at 32 and 64 nodes), while the aggregators
  keep growing (64 at 32 nodes, 128 at 64). `Stripe count (fixed)` in the tables gives the capped value.
- The compute amount is calibrated per node count to twice the HDF5 sync write, so raw compute differs between scales.
- Halo sync HDF5, run 64b: compute alone is 59.3 s against 52.0 to 52.9 s in the other 64-node Halo launches.
- DGEMM runs 2b and 4b: the sync HDF5 run used a calibration 0.03% different from its async runs, because
  runs a and b calibrated at the same time. The effect is below the run-to-run spread.
