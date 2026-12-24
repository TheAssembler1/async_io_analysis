# Outlier reruns (explain item 5)

These rerun the points ranked in `../README.md`. Each uses the same config ID, settings and binary as the original
s10 run, writing into a separate results folder on Perlmutter (`explain/outliers/`). The originals in
`../../../perlmutter-10step/` are unchanged. `compare.py` lists the original and rerun summary values side by side
(`compare.csv`). Exported with `nowhy/export_results.py` and summarised with `bench/common/summary_table.py`, as for
the main table.

| job | configs | status |
|---|---|---|
| 63796114 (GPU, 1 node) | T3-0081 / T3-0082, Llama 3 8B, HDF5 | done, Dec 24 |
| 63796112 (16 nodes) | T2-0025 / 0026, T2-0129 / 0130 | queued |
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
