# Repeats, Dec 25: placement run 2 and heatmap HDF5 run 3 (8 nodes, 10 steps)

The jobs reuse the same config IDs, settings and calibration as the originals, written to a separate results folder (`$PSCRATCH/aio_p1/rep3`). The originals in `../` and `../rep2-heatmap/` are unchanged. Charged to m2621. Every run ended rc 0.

| job | configs |
|---|---|
| 63852956 `p2-dgemm` | T1-0002…0006, plus their sync baselines T1-0008-N8, T1-0009-N8, T1-0010-N8, T1-0012-N8 |
| 63852957 `p2-stream` | T1-0026…0031, plus T1-0033-N8, 0034-N8, 0035-N8, 0037-N8 |
| 63852960 `p2-halo` | T1-0051…0056, plus T1-0058-N8, 0059-N8, 0060-N8, 0062-N8 |
| 63852962 `h3-hdf5` | T1-0014/15, T1-0020/21, T1-0039/40, T1-0064/65 |

**Files**
- `p1_perlmutter_10step_rep3.{csv,steps.csv,summary.csv}` and `runs/`: the export of this run alone. It was made with `nowhy/export_results.py` and `bench/common/summary_table.py`, as for the main table.
- `rep3_runs.csv` (`runs_table.py`): one row per repeated method. It gives every run's steady speedup with its config IDs, the mean over all runs, the min–max range, and the steps.csv folder of each run.
  - The runs are s10 (`../runs`), rep2 (`../rep2-heatmap/runs`) and rep3 (`runs/`).
  - `[stall]` marks a run where the sync or async steady sd is more than 10% of its steady mean.
- `rep3_repeats.csv`: `bench/common/repeat_table.py` over the three summary tables (mean, min and max of every value).
- `stall_steps.csv`: per-step times of every rep3 run.

## Result (steady-step speedup; mean of all runs, with range)

| method (8 nodes) | runs | mean | range |
|---|---|---|---|
| DGEMM 2:1 HDF5 shared | s10 0.924, rep2 0.925, rep3 0.989 [stall] | 0.946 | 0.924–0.989 |
| DGEMM 2:1 HDF5 reserved | 1.445, 1.523 [stall] | 1.484 | 1.445–1.523 |
| DGEMM 2:1 ADIOS2 reserved / SMT | 1.163, 1.175 / 1.145, 1.140 | 1.169 / 1.143 | |
| DGEMM 2:1 PDC shared / SMT | 0.833, 0.842 / 0.958, 0.956 | 0.837 / 0.957 | |
| STREAM 2:1 HDF5 shared | 1.009, 0.990, 1.044 [stall] | 1.014 | 0.990–1.044 |
| STREAM 2:1 HDF5 reserved / SMT | 1.302, 1.356 [stall] / 1.254, 1.327 [stall] | 1.329 / 1.290 | |
| STREAM 2:1 ADIOS2 reserved / SMT | 1.155, 1.148 / 1.154, 1.151 | 1.151 / 1.152 | |
| STREAM 2:1 PDC shared / SMT | 1.026, 1.013 / 0.987, 0.984 | 1.019 / 0.986 | |
| Halo 2:1 HDF5 shared | 0.844 [stall], 0.829, 0.883 [stall] | 0.852 | 0.829–0.883 |
| Halo 2:1 HDF5 reserved / SMT | 1.257 [stall], 1.289 [stall] / 1.214 [stall], 1.238 [stall] | 1.273 / 1.226 | |
| Halo 2:1 ADIOS2 reserved / SMT | 1.164, 1.164 / 1.129, 1.139 | 1.164 / 1.134 | |
| Halo 2:1 PDC shared / SMT | 0.816, 0.825 / 0.988, 1.006 | 0.821 / 0.997 | |
| DGEMM 0.1:1 HDF5 shared (heatmap) | 0.790, 0.821, 0.773 (all [stall]) | 0.795 | 0.773–0.821 |
| DGEMM 0.5:1 HDF5 shared (heatmap) | 0.848, 0.856, 0.976 (all [stall]) | 0.893 | 0.848–0.976 |
| STREAM 0.5:1 HDF5 shared (heatmap) | 0.944, 0.895, 0.897 (all [stall]) | 0.912 | 0.895–0.944 |
| Halo 0.5:1 HDF5 shared (heatmap) | 0.796 [stall], 0.792 [stall], 0.778 | 0.789 | 0.778–0.796 |

The ratio labels follow the matrix's `planned_ratio`.

## Findings

**ADIOS2 and PDC repeat to within 1–2% (MEASURED).** The largest spread is PDC Halo SMT at 0.988–1.006, which sits across 1.0.

**The HDF5 spread comes from one long sync write at the 7th step (MEASURED).**
- The rep3 HDF5 sync baselines (T1-0008-N8, T1-0033-N8, T1-0058-N8, T1-0014) each have one write at step 7 that takes 12–13 s longer than the others. For example, T1-0008-N8: 20.3–21.9 s steps, then 33.5 s at step 7.
- The writes after it are about 1.5 s slower.
- In s10 the same baselines had no such step (sync steady sd 1.0 s, against 4.6 s here). The async runs are the same in all three runs: DGEMM 2:1 shared 22.79 / 22.74 / 22.62 s.
- So the higher rep3 speedups for HDF5 (shared 0.989 vs 0.924; reserved 1.523 vs 1.445) come from a slower sync baseline, not a faster async run.
- INFERRED: this is the page-cache / NUMA fill at the 6th–7th write (`../../perlmutter-explain/hdf5-step7/`), which happens in some runs and not others.

**Suggestion for the figures:** use the means with the range, and say that the HDF5 sync baseline sometimes contains the 7th-write stall. In the runs without a stall mark, the HDF5 2:1 shared speedups are 0.924 and 0.925 (DGEMM, s10 and rep2), 1.009 and 0.990 (STREAM, s10 and rep2), and 0.829 (Halo, rep2 only).
