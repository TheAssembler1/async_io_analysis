# Outlier reruns (explain item 5)

These rerun the points ranked in `../README.md`. Each uses the same config ID, settings and binary as the original
s10 run, writing into a separate results folder on Perlmutter (`explain/outliers/`). The originals in
`../../../perlmutter-10step/` are unchanged. `compare.py` lists the original and rerun summary values side by side
(`compare.csv`). Exported with `nowhy/export_results.py` and summarised with `bench/common/summary_table.py`, as for
the main table.

| job | configs | status |
|---|---|---|
| 63796114 (GPU, 1 node) | T3-0081 / T3-0082, Llama 3 8B, HDF5 | done, Dec 24 |
| 63796112 (16 nodes) | T2-0025 / 0026, T2-0129 / 0130 | done, Dec 24 |
| 63796113 (8 nodes) | T1-0045 / 0046, T1-0070 / 0071, T1-0008-N8, T1-0001 | done, Dec 24 |

## Llama 3 8B, 1 node (row 5)

| phase | sync steady s (orig → rerun) | async steady s (orig → rerun) | async sd | speedup steady (orig → rerun) |
|---|---|---|---|---|
| write | 64.7 → 65.0 | 72.9 → 63.0 | 19.2 → 14.4 | 0.887 → 1.032 |
| read | 75.9 → 83.0 | 95.7 → 98.9 | 6.2 → 6.3 | 0.793 → 0.839 |

MEASURED: the sync write is the same in both runs (64.7 s vs 65.0 s). The async write varies a great deal within each
run (sd 14-19 s on a 63-73 s step), so the 1-node write speedup cannot be pinned down from 8 steady steps: 0.89 in
one run, 1.03 in the other. Both runs keep the read below 1.0 (0.79 and 0.84). INFERRED: at 1 node the async write
of a 13 GiB-per-rank checkpoint is noisy. The figure should show both values, or their mean (0.96) with the range,
rather than either one alone.

## HDF5 DGEMM, 16 nodes, 16 ranks per node (row 1 probe: T2-0025 / T2-0026)

| | orig | rerun |
|---|---|---|
| sync steady s (sd) | 31.15 (1.77) | 30.92 |
| async steady s (sd) | 33.07 (1.77) | 32.92 (1.44) |
| speedup steady | 0.942 | 0.939 |

Sync I/O per step (s), original: 10.6 10.2 10.1 10.6 10.3 10.3 **27.2** 11.4 11.2 11.0; rerun: 10.9 10.3 10.2 10.5 10.3
10.3 **25.4** 11.3 11.3 19.2.

- **MEASURED: the 7th-write stall repeats almost exactly** (+16.9 s originally, +15.1 s in the rerun), and the writes
  after it are about 1 s slower, as in the original. So it is not a one-off; at this config it is systematic. The
  rerun also has a slow last write (19.2 s, step 10, outside the steady window).
- MEASURED: the speedup reproduces (0.942 vs 0.939). The point is not an outlier in the sense of noise: the sync
  baseline reliably contains one long write at the 7th step. Without that step the speedup would be about 0.87
  (`../README.md`).
- INFERRED: this is the page-cache effect of `../../hdf5-step7/`. The writer NUMA node fills around the 6th-7th write,
  and at 16 nodes the first reclaim produces a long collective stall rather than the steady +1 s seen on one node. The
  1-node test did not reproduce the long stall itself, so its size remains unexplained.
- Suggestion for the figure: keep the value (it is reproducible), and caveat that the sync steady mean includes the
  NUMA-fill transition at the 7th write, or report the steady mean with and without that step.

## Halo ADIOS2, 16 nodes, 4 ranks per node (row 4: T2-0129 / T2-0130)

| | orig | rerun |
|---|---|---|
| sync steady s | 23.41 | 23.14 |
| async steady s (sd) | 26.86 (**3.32**) | 25.71 (0.13) |
| speedup steady | 0.871 | **0.900** |

- MEASURED: the original async run's one-step MPI stall does not recur (sd 3.32 → 0.13), and the rerun's speedup
  (0.900) is close to the value expected without that step (0.911). The original was a one-off stall. Both values
  should be reported; the mean of the two runs is 0.886.

## Heatmap, 8 nodes, HDF5 at 0.1:1 (row 2: a third run)

| point | run 1 (orig) | run 2 (rep2-heatmap) | run 3 (this rerun) | mean (min-max) |
|---|---|---|---|---|
| STREAM (T1-0045 / 0046) | 0.815 | 0.943 | 0.940 | **0.899** (0.815-0.943) |
| Halo (T1-0070 / 0071) | 0.794 | 0.896 | 0.779 | **0.823** (0.779-0.896) |

Step times (s), sync / async, run 3: STREAM sync 7.3 7.4 8.3 9.3 9.4 11.7 16.1 14.9 9.2 9.3; Halo sync 7.3 7.3 7.2 7.2
7.1 7.2 8.7 9.4 9.3 9.5; Halo async 2.4 8.3 9.5 11.2 10.4 9.0 8.8 11.9 12.3 24.4.

- MEASURED: at 0.1:1, a step is almost all I/O (compute about 0.7 s against 7-10 s of write), so the speedup follows
  run-to-run differences in the HDF5 writes. The sync runs show the NUMA-fill transition (`../../hdf5-step7/`) in
  different forms: a single 10-16 s write at step 7 (run 2 STREAM, runs 1-2 Halo), a gradual rise over steps 3-8
  (run 3 STREAM), or a plain +2 s from step 7 on (run 3 Halo). The async step times vary by 2-4 s from step to step.
- Three runs span 0.13 (STREAM) and 0.12 (Halo). The paper reports repeated points as the mean of all runs (0.899
  and 0.823) with the min-max range as the spread; the range is a fair error bar for HDF5 at 0.1:1.

## Placement, 8 nodes, DGEMM HDF5 on the SMT sibling (row 3: T1-0008-N8 / T1-0001)

| | orig | rerun |
|---|---|---|
| sync steady s | 21.07 | 21.01 |
| async steady s (sd) | 17.10 (**3.34**) | 16.00 (0.73) |
| speedup steady | 1.232 | **1.313** |

- MEASURED: the original async run's +9.5 s step 8 does not recur (step 8: 25.3 s → 17.5 s), and the rerun's
  speedup (1.313) matches the value expected without that step (1.311). The sync baseline reproduces (21.07 vs
  21.01 s). The original step-8 stall was a one-off (or a rarer form of the 7th-write effect, which shows up one step
  later in async runs). Both values should be reported; their mean is 1.27.

## Summary of all reruns

| row | point | original | rerun(s) | verdict |
|---|---|---|---|---|
| 1 | HDF5 DGEMM 16 n, ppn 16 | 0.942 | 0.939 | reproducible; the 7th-write stall repeats (caveat) |
| 2 | Heatmap STREAM HDF5 0.1:1 | 0.815 | 0.943, 0.940 | mean 0.899 (0.815-0.943) |
| 2 | Heatmap Halo HDF5 0.1:1 | 0.794 | 0.896, 0.779 | mean 0.823 (0.779-0.896) |
| 3 | DGEMM HDF5 SMT sibling, 8 n | 1.232 | 1.313 | one-off stall in run 1; mean 1.27 |
| 4 | Halo ADIOS2 16 n, ppn 4 | 0.871 | 0.900 | one-off stall in run 1; mean 0.886 |
| 5 | Llama HDF5 write, 1 node | 0.887 | 1.032 | noisy async write; mean 0.96 |
