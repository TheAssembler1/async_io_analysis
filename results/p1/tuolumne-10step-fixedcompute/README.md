# Fixed compute, varying I/O size, on Tuolumne

DGEMM, STREAM and Halo with VPIC-IO on 8 nodes, 32 ranks per node, 10 steps. The compute amount is fixed at the value
used for 2:1 at 256 MiB, and the data per rank per step is 32, 64, 96, 128, 192 or 384 MiB. HDF5 and ADIOS2, sync and
async on a shared core, one run each: 72 configs, 0 failures (Dec 23 2026). IDs are `<10-step ID>-F<MiB>`.
Files as in `../tuolumne-10step`. The 256 MiB points are in `../tuolumne-10step` and its repeats. The `Compute:I/O ratio`
column shows the setting the compute came from (2:1), not the ratio of each run; use `measured_ratio` in the summary.

Steady-step speedup (sync / async); 256 MiB is run 1 of the 10-step set:

| Workload | Method | 32 | 64 | 96 | 128 | 192 | 256 | 384 MiB |
|---|---|---|---|---|---|---|---|---|
| DGEMM | HDF5 | 0.92 | 0.92 | 0.92 | 0.94 | 0.93 | 0.95 | 0.93 |
| STREAM | HDF5 | 0.93 | 0.83 | 0.85 | 0.87 | 0.97 | 0.96 | 1.19 |
| Halo | HDF5 | 0.95 | 0.96 | 0.92 | 0.90 | 0.89 | 0.88 | 0.81 |
| DGEMM | ADIOS2 | 1.00 | 1.00 | 1.00 | 1.00 | 1.02 | 1.01 | 1.05 |
| STREAM | ADIOS2 | 1.01 | 1.01 | 1.02 | 1.03 | 1.06 | 1.08 | 1.13 |
| Halo | ADIOS2 | 0.99 | 0.99 | 0.98 | 0.97 | 0.98 | 0.94 | 0.90 |

**Measured.**
- Compute stayed fixed for DGEMM: compute alone is 20.37 to 20.41 s at every size. It varies by launch for STREAM
  (18.9 to 20.3 s) and Halo (21.2 to 23.7 s), so their speedups at small sizes carry that noise.
- Reducing the I/O size shortens the async step for all three kernels, for example DGEMM HDF5 from 37.3 s at 384 MiB to
  23.5 s at 32 MiB. The sync step shortens too, and HDF5 async stays slower than sync at every size except STREAM at
  384 MiB.
- Halo loses more as the I/O grows, with both HDF5 and ADIOS2.

One run per point, so differences of a few percent between neighbouring sizes are not resolved.
