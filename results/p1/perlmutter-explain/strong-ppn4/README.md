# Halo + VPIC-IO strong scaling, 16 nodes: the step-1 speedup at 4 ranks per node

Noah, 2026-12-25: "rank 4 looks noisey here" (step-1 speedup panel). HDF5's step-1 speedup is 0.88 at 4 ranks per
node against 1.32 at 2 and 1.36 at 8; ADIOS2's is 1.53 against 1.14 and 1.15.

## Existing data (MEASURED; `../../perlmutter-10step/runs`, `../../perlmutter/runs` = 3-step runs,
`../outliers/rerun/runs`)

Step 1 (index 0), seconds; compute = slowest rank's compute interval; halo MPI = its MPI part:

| ppn | DM | run | sync step 1 (compute, halo MPI) | async step 1 (compute, halo MPI) | step-1 speedup |
|---|---|---|---|---|---|
| 2 | HDF5 | 10-step | 33.1 (21.4, 1.6) | 26.9 (21.4, 1.6) | 1.23 |
| 4 | HDF5 | 3-step | 29.4 (19.6) | 21.0 (19.7) | 1.40 |
| 4 | HDF5 | **10-step** | 29.6 (19.8, 1.8) | **35.4 (30.7, 12.7)** | **0.83** |
| 8 | HDF5 | 10-step | 28.6 (18.7, 2.1) | 22.9 (18.7, 2.1) | 1.25 |
| 2 | ADIOS2 | 10-step | 28.1 (21.4) | 24.6 (21.4) | 1.14 |
| 4 | ADIOS2 | 3-step | 23.2 (19.6) | 21.3 (19.7) | 1.09 |
| 4 | ADIOS2 | **10-step** | **32.6 (28.9, 10.9)** | 21.3 (19.7, 1.8) | **1.53** |
| 4 | ADIOS2 | rerun Dec 24 | 23.2 (19.6, 1.7) | 21.3 (19.7, 1.7) | 1.09 |
| 8 | ADIOS2 | 10-step | 22.5 (18.7) | 19.6 (18.7) | 1.15 |

(The step-1 values here are compute + issue + wait + datamove of step index 0; the figure's values come from the
summary table's first-step column and differ by less than 0.1 s.)

- **MEASURED: both 4-ppn points in the figure carry a one-off 9-11 s halo-MPI stall in step 1, in different runs.**
  In HDF5 it hit the async run (T2-0128: halo MPI 12.7 s against 1.8 s), and in ADIOS2 the sync run (T2-0129: 10.9 s
  against 1.7 s). Stencil time is normal in both (18.7 s), so the kernel itself is not slower. In step 1 no write has
  happened yet (VPIC pattern: compute, then write), so the stall cannot come from the data manager.
- MEASURED: the other runs of the same configs do not have it. The 3-step runs give 1.40 (HDF5) and 1.09 (ADIOS2),
  and the Dec 24 ADIOS2 rerun repeats 1.09 exactly.
- INFERRED: a network or MPI stall during the job, like the one-off stall in T2-0130's steady steps
  (`../outliers/README.md`, row 4). It hit every rank (the Allreduce makes every rank wait).
- Runs behind each point before the new reruns: HDF5 4 ppn: one 10-step run (plus one 3-step run); ADIOS2 4 ppn:
  two 10-step runs (plus one 3-step run); neighbours at 2 and 8 ppn: one 10-step run each (plus one 3-step run).

## Reruns (queued)

Same config IDs and settings, own folders (`$PSCRATCH/aio_p1/rep3/ppn4-a`, `ppn4-b`), chained after the placement
and heatmap repeats: 63853227 (HDF5 T2-0127/0128 + ADIOS2 T2-0129/0130) and 63853252 (HDF5 again). That gives HDF5
4 ppn three 10-step runs and ADIOS2 4 ppn three. About 10.6 node-h expected.
