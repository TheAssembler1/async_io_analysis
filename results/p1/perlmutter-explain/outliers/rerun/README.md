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
| 63796113 (8 nodes) | T1-0045 / 0046, T1-0070 / 0071, T1-0008-N8, T1-0001 | queued |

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
