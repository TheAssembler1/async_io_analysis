# slp: sleep baseline and GPU DGEMM (cuBLAS) at 8 nodes (Perlmutter, Dec 29)

Export of `$PSCRATCH/aio_p1/slp` (code: commits 01142ae2, 62326a37, e384cbde; build `$PSCRATCH/aio_p1/build-slp`).
Jobs, all configs rc 0, 1 run per point, 10 steps:
- slp-hm-n8 64153832 (m1248, 45 min): sleep twins of the 8-node heatmap, SLP-T1-0008-N8..0025-N8 = T1-0008-N8..T1-0025.
- slp-stage-n8 64154351 -> slp-pl-n8 64154354 (m1248, 34 min): placement twins SLP-T1-0001..0006-N8 (baselines
  SLP-T1-0008/0010/0012-N8 from slp-hm-n8) and read twins SLP-T5-0021..0024-N8.
- gd-stage-n8 64154358 -> gd-n8 64154361 (m1248_g, gpu&hbm40g, 40 min): GPU DGEMM + VPIC-IO GD-T1-0001..0018-N8
  (2:1, 0.5:1, 0.1:1 x HDF5/ADIOS2 shared, PDC reserved; sync then async) and GPU DGEMM + BD-CATS-IO GD-T5-0001..0004-N8
  (2:1, HDF5 and PDC). 4 ranks per node (one per A100), 1024 MiB per rank, cublasDgemm N = 4096, D2H copy of the
  output before every write; calibrated like every other kernel (calib/perlmutter-gpu-dgemm-*).

## Sleep sizing rule (calib/perlmutter-sleep-*.units.csv, made by bench/common/sleep_units.py, never calibrated)
- 8, 16 and 32 nodes: sleep per step = DGEMM standalone compute time t_alone at the same nodes, ranks per node, MiB
  per rank and ratio (from the DGEMM calibration files of s10 / w32).
- 1, 2 and 4 nodes (no DGEMM run exists): sleep = ratio x the sync HDF5 I/O time per step at that scale (the I/O
  calibration, kernel none), which is DGEMM's target compute time; at 8 nodes DGEMM t_alone was within 0.01% of its
  target (13.8198 vs 13.8212 s at 2:1). Files made this way carry a `sizing` column saying so.
- Sleep is a nanosleep: the rank's core is idle during "compute", so the async background work has the core to itself.
  It is the no-contention reference for every kernel at that point.

## Results (`python3 sumslp.py pairs.csv > summary.md`; speedup = sync / async of the same system and placement)
Run = sum of all 10 step times; steady = mean of steps 2-9; step 1 and the last step are separate columns. The DGEMM
twin column is the matching DGEMM run pair from `../runs` (s10, 1 run).

| label | cfg | sync run s | async run s | speedup run | steady sync s | steady async s | speedup steady | step1 async | last async | compute alone s | sync exposed I/O s (steady) | DGEMM twin speedup run / steady |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sleep 2:1 HDF5 shared | SLP-T1-0009-N8 | 223.4 | 157.3 | 1.42 | 22.49 | 14.49 | 1.55 | 15.92 | 25.47 | 13.82 | 8.69 | 0.91 / 0.92 |
| sleep 2:1 ADIOS2 shared | SLP-T1-0011-N8 | 169.5 | 145.1 | 1.17 | 16.94 | 14.22 | 1.19 | 14.10 | 17.25 | 13.82 | 3.12 | 1.00 / 1.00 |
| sleep 2:1 PDC reserved | SLP-T1-0013-N8 | 147.3 | 146.9 | 1.00 | 14.72 | 14.69 | 1.00 | 14.68 | 14.75 | 13.82 | 0.95 | 1.00 / 1.00 |
| sleep 0.5:1 HDF5 shared | SLP-T1-0015-N8 | 108.4 | 93.8 | 1.16 | 10.77 | 8.32 | 1.29 | 5.42 | 21.85 | 3.32 | 7.45 | 0.82 / 0.85 |
| sleep 0.5:1 ADIOS2 shared | SLP-T1-0017-N8 | 64.6 | 40.1 | 1.61 | 6.46 | 3.72 | 1.74 | 3.59 | 6.75 | 3.32 | 3.14 | 1.01 / 1.01 |
| sleep 0.5:1 PDC reserved | SLP-T1-0019-N8 | 65.9 | 54.0 | 1.22 | 6.85 | 5.01 | 1.37 | 4.18 | 9.74 | 3.32 | 4.00 | 1.21 / 1.36 |
| sleep 0.1:1 HDF5 shared | SLP-T1-0021-N8 | 80.3 | 100.0 | 0.80 | 7.95 | 9.28 | 0.86 | 2.73 | 22.99 | 0.66 | 7.30 | 0.74 / 0.79 |
| sleep 0.1:1 ADIOS2 shared | SLP-T1-0023-N8 | 38.6 | 34.2 | 1.13 | 3.86 | 3.35 | 1.15 | 0.93 | 6.42 | 0.66 | 3.21 | 0.82 / 0.96 |
| sleep 0.1:1 PDC reserved | SLP-T1-0025-N8 | 15.7 | 15.3 | 1.03 | 1.56 | 1.52 | 1.03 | 1.51 | 1.58 | 0.66 | 0.97 | 1.02 / 1.02 |
| sleep 2:1 HDF5 smt | SLP-T1-0001-N8 | 223.4 | 156.8 | 1.42 | 22.49 | 14.89 | 1.51 | 14.00 | 23.68 | 13.82 | 8.69 | 1.20 / 1.23 |
| sleep 2:1 HDF5 reserved | SLP-T1-0002-N8 | 223.4 | 151.1 | 1.48 | 22.49 | 14.27 | 1.58 | 13.98 | 22.98 | 13.82 | 8.69 | 1.38 / 1.45 |
| sleep 2:1 ADIOS2 smt | SLP-T1-0003-N8 | 169.5 | 144.7 | 1.17 | 16.94 | 14.18 | 1.19 | 14.08 | 17.11 | 13.82 | 3.12 | 1.13 / 1.15 |
| sleep 2:1 ADIOS2 reserved | SLP-T1-0004-N8 | 169.5 | 145.0 | 1.17 | 16.94 | 14.19 | 1.19 | 14.07 | 17.35 | 13.82 | 3.12 | 1.14 / 1.16 |
| sleep 2:1 PDC shared | SLP-T1-0005-N8 | 147.3 | 148.0 | 0.99 | 14.72 | 14.79 | 1.00 | 14.77 | 14.93 | 13.82 | 0.95 | 0.85 / 0.83 |
| sleep 2:1 PDC smt | SLP-T1-0006-N8 | 147.3 | 147.2 | 1.00 | 14.72 | 14.71 | 1.00 | 14.71 | 14.80 | 13.82 | 0.95 | 0.96 / 0.96 |
| sleep read 2:1 HDF5 | SLP-T5-0022-N8 | 96.9 | 69.3 | 1.40 | 9.69 | 6.48 | 1.49 | 10.89 | 6.55 | 6.48 | 3.21 | 1.01 / 1.03 |
| sleep read 2:1 PDC | SLP-T5-0024-N8 | 96.9 | 75.7 | 1.28 | 9.69 | 7.33 | 1.32 | 10.49 | 6.56 | 6.48 | 3.35 | 1.26 / 1.29 |
| GPU DGEMM 2:1 HDF5 shared | GD-T1-0002-N8 | 120.9 | 92.9 | 1.30 | 12.09 | 8.81 | 1.37 | 8.67 | 13.78 | 8.05 | 4.54 |  |
| GPU DGEMM 2:1 ADIOS2 shared | GD-T1-0004-N8 | 98.2 | 90.4 | 1.09 | 9.81 | 8.91 | 1.10 | 8.85 | 10.24 | 8.07 | 2.25 |  |
| GPU DGEMM 2:1 PDC reserved | GD-T1-0006-N8 | 92.2 | 91.0 | 1.01 | 9.22 | 9.08 | 1.02 | 9.10 | 9.23 | 8.08 | 1.95 |  |
| GPU DGEMM 0.5:1 HDF5 shared | GD-T1-0008-N8 | 60.6 | 54.6 | 1.11 | 6.06 | 5.14 | 1.18 | 3.47 | 9.97 | 2.03 | 4.16 |  |
| GPU DGEMM 0.5:1 ADIOS2 shared | GD-T1-0010-N8 | 36.9 | 29.4 | 1.25 | 3.69 | 2.81 | 1.31 | 2.77 | 4.20 | 2.02 | 1.79 |  |
| GPU DGEMM 0.5:1 PDC reserved | GD-T1-0012-N8 | 31.7 | 30.6 | 1.04 | 3.17 | 3.05 | 1.04 | 3.03 | 3.19 | 2.02 | 1.46 |  |
| GPU DGEMM 0.1:1 HDF5 shared | GD-T1-0014-N8 | 44.9 | 54.5 | 0.83 | 4.50 | 5.27 | 0.85 | 1.80 | 10.48 | 0.40 | 4.11 |  |
| GPU DGEMM 0.1:1 ADIOS2 shared | GD-T1-0016-N8 | 21.5 | 22.7 | 0.95 | 2.15 | 2.24 | 0.96 | 1.17 | 3.54 | 0.41 | 1.76 |  |
| GPU DGEMM 0.1:1 PDC reserved | GD-T1-0018-N8 | 15.3 | 14.6 | 1.05 | 1.53 | 1.44 | 1.06 | 1.42 | 1.61 | 0.41 | 1.31 |  |
| GPU DGEMM read 2:1 HDF5 | GD-T5-0002-N8 | 50.4 | 36.8 | 1.37 | 5.07 | 3.47 | 1.46 | 5.59 | 3.53 | 3.26 | 1.82 |  |
| GPU DGEMM read 2:1 PDC | GD-T5-0004-N8 | 53.6 | 40.3 | 1.33 | 5.37 | 3.89 | 1.38 | 5.71 | 3.48 | 3.24 | 2.37 |  |

- MEASURED: on the shared core, HDF5 async gains with sleep (2:1 1.42x run, 1.55x steady) where DGEMM loses (0.91x):
  with no compute on the core the same async I/O wins, so the DGEMM loss is the CPU sharing.
- MEASURED: the reserved core gives DGEMM most of the no-contention gain: HDF5 reserved 1.38x (DGEMM) vs 1.48x (sleep);
  for sleep the placement hardly matters (HDF5 1.42-1.48x, ADIOS2 1.17x, PDC 0.99-1.00x).
- MEASURED: PDC at 0.5:1 gains the same with sleep as with DGEMM (1.22x / 1.37x steady vs 1.21x / 1.36x), so that gain
  does not come from the compute kernel; it comes from the slow sync PDC run at this ratio (sync steady exposed I/O
  4.0 s vs 0.95 s at 2:1 and 0.97 s at 0.1:1).
- MEASURED: HDF5 async at 0.1:1 loses even with sleep (0.80x run, 0.86x steady; last step 23.0 s): when compute is a
  tenth of the I/O there is little to hide the write behind (INFERRED: each write waits for the previous one, and
  the last is drained at the end); the loss is not contention. GPU DGEMM shows the same (HDF5 0.1:1 0.83x).
- MEASURED: reads: sleep HDF5 1.40x vs DGEMM 1.01x, PDC 1.28x vs 1.26x.
- MEASURED: GPU DGEMM writes at 2:1: HDF5 1.30x, ADIOS2 1.09x, PDC 1.01x; reads at 2:1 HDF5 1.37x, PDC 1.33x. GPU
  compute per step is the same sync and async (within 1% at every ratio): the host only waits on the GPU.
  t_alone is a constant 0.08-0.10 s above t_comp at every ratio (so 22% at 0.1:1); INFERRED: the standalone timing
  includes the 1 GiB D2H copy of the output (~0.09 s), which the in-run compute time does not.
- Caveat: 1 run per point; the DGEMM twins are from s10 (Dec 21-22), not the same allocation.

## Weak scaling, 2:1, 1-32 nodes (slp-wk-n1 64164680, n2 64164681, n4 64164682, n16 64164683, n32 64164684; m1248; all rc 0)
SLP-WK-0001..0006-N{1,2,4,16}: HDF5 sync/async and ADIOS2 sync/async on the shared core, PDC sync/async on a reserved
core, 32 ranks per node, 256 MiB per rank, 10 steps, 1 run. Sleep at 1, 2, 4 nodes = 2 x sync I/O (no DGEMM run there);
at 16 and 32 nodes = DGEMM t_alone. The 8-node point is SLP-T1-0008..0013-N8 above.
`python3 sumslp.py pairs_weak.csv > summary_weak.md`. The twin column is the Halo weak-scaling run (Fig 7, s10, 1 run) at 1-4 nodes and DGEMM T1-0008..0013-N32 (../w32) at 32 nodes;
DGEMM exists only at 8, 16, 32 nodes: at 16 nodes its steady speedups are HDF5 0.877, ADIOS2 0.992, PDC 1.003
(../w32/README.md).

| label | cfg | sync run s | async run s | speedup run | steady sync s | steady async s | speedup steady | step1 async | last async | compute alone s | sync exposed I/O s (steady) | Halo (Fig 7, N1-4) or DGEMM (N32) twin speedup run / steady |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sleep weak N1 2:1 HDF5 shared | SLP-WK-0002-N1 | 209.1 | 150.0 | 1.39 | 20.84 | 13.95 | 1.49 | 15.59 | 22.80 | 13.66 | 7.19 | 0.93 / 0.94 |
| sleep weak N1 2:1 ADIOS2 shared | SLP-WK-0004-N1 | 167.9 | 143.2 | 1.17 | 16.79 | 14.04 | 1.20 | 13.91 | 16.98 | 13.66 | 3.14 | 0.95 / 0.95 |
| sleep weak N1 2:1 PDC reserved | SLP-WK-0006-N1 | 145.5 | 145.1 | 1.00 | 14.55 | 14.51 | 1.00 | 14.49 | 14.58 | 13.66 | 0.93 | 1.00 / 1.00 |
| sleep weak N2 2:1 HDF5 shared | SLP-WK-0002-N2 | 209.2 | 149.9 | 1.40 | 20.83 | 14.11 | 1.48 | 14.13 | 22.87 | 13.59 | 7.24 | 0.85 / 0.87 |
| sleep weak N2 2:1 ADIOS2 shared | SLP-WK-0004-N2 | 167.0 | 142.6 | 1.17 | 16.70 | 13.97 | 1.19 | 13.85 | 16.99 | 13.59 | 3.11 | 0.95 / 0.94 |
| sleep weak N2 2:1 PDC reserved | SLP-WK-0006-N2 | 144.9 | 144.6 | 1.00 | 14.49 | 14.46 | 1.00 | 14.45 | 14.51 | 13.59 | 0.95 | 1.00 / 1.00 |
| sleep weak N4 2:1 HDF5 shared | SLP-WK-0002-N4 | 204.7 | 151.2 | 1.35 | 20.33 | 13.97 | 1.46 | 15.33 | 24.12 | 13.26 | 7.07 | 0.85 / 0.86 |
| sleep weak N4 2:1 ADIOS2 shared | SLP-WK-0004-N4 | 164.0 | 139.4 | 1.18 | 16.39 | 13.66 | 1.20 | 13.54 | 16.61 | 13.27 | 3.13 | 0.93 / 0.93 |
| sleep weak N4 2:1 PDC reserved | SLP-WK-0006-N4 | 141.7 | 141.4 | 1.00 | 14.17 | 14.13 | 1.00 | 14.12 | 14.19 | 13.26 | 0.96 | 1.01 / 1.01 |
| sleep weak N16 2:1 HDF5 shared | SLP-WK-0002-N16 | 247.6 | 183.8 | 1.35 | 25.04 | 17.01 | 1.47 | 17.32 | 30.40 | 15.02 | 10.05 |  |
| sleep weak N16 2:1 ADIOS2 shared | SLP-WK-0004-N16 | 182.0 | 157.4 | 1.16 | 18.15 | 15.42 | 1.18 | 15.30 | 18.72 | 15.02 | 3.14 |  |
| sleep weak N16 2:1 PDC reserved | SLP-WK-0006-N16 | 159.3 | 159.2 | 1.00 | 15.93 | 15.92 | 1.00 | 15.89 | 15.94 | 15.02 | 0.97 |  |
| sleep weak N32 2:1 HDF5 shared | SLP-WK-0002-N32 | 313.4 | 251.0 | 1.25 | 31.47 | 23.49 | 1.34 | 23.50 | 39.63 | 20.90 | 10.59 | 0.78 / 0.83 |
| sleep weak N32 2:1 ADIOS2 shared | SLP-WK-0004-N32 | 241.0 | 216.1 | 1.12 | 24.06 | 21.31 | 1.13 | 21.20 | 24.38 | 20.90 | 3.16 | 1.00 / 1.00 |
| sleep weak N32 2:1 PDC reserved | SLP-WK-0006-N32 | 218.2 | 218.3 | 1.00 | 21.81 | 21.82 | 1.00 | 21.78 | 21.93 | 20.91 | 0.97 | 1.00 / 1.00 |

- MEASURED: with sleep the speedup hardly changes from 1 to 16 nodes: HDF5 1.35-1.40 run (1.46-1.49 steady), ADIOS2 1.16-1.18,
  PDC 1.00, against Halo 0.85-0.93 (HDF5) and DGEMM 0.88 steady (HDF5, 16 nodes). At 32 nodes sleep still gains (HDF5 1.25,
  steady 1.34; ADIOS2 1.12; PDC 1.00) where DGEMM loses or breaks even (HDF5 0.78, steady 0.83; ADIOS2 1.00; PDC 1.00).
- MEASURED (SLP-WK-0001/0002-N32, steps.csv; step numbers 1-based, steps.csv `step` is 0-based): the smaller HDF5 sleep gain
  at 32 nodes is not the longer sync write. Compute is 20.90 s and the sync write 8.8-9.0 s in steps 2-6, so the
  no-interference ideal there is (20.9 + 8.8) / 20.9 = 1.42. Async steps 2 and 3 spend 11.1 s issuing and waiting
  (issue 4.8 + wait 6.2 s; step 27.2 s), against 1.0-1.5 s in steps 4-6 (step 21.8-22.3 s). Over steps 2-6 the speedup
  is 1.23 (sync 29.76 s, async 24.18 s), over steps 4-6 alone 1.35 (29.80 vs 22.15 s). The steady 1.34 over steps 2-9 is
  lifted by one slow sync step, step 7 (41.0 s: issue 20.1 s against 8.8-10.3 s in the others). The cause of the two
  slow async steps (and of the slow sync step) is unknown; 1 run.
- INFERRED: since sleep gains at every node count, the compute kernels' losses at every scale come from the core
  sharing, not from the scale.

## PDC with close_server included (`pdc_close.csv`, `python3 pdc_close.py > pdc_close.csv`)
close_server is PDC's final flush (the servers write their cache to storage before they answer it), so it belongs to
the run. `pdc_close_raw.csv` has pdc_close_server_s for every PDC run here, taken on Perlmutter from each run's
`<config>.pdc_server.log` with `bench/common/collect.py`'s rule (slowest rank of the last close_server call; reads: the
run's own call, the staging call is in the third column). Whole-run speedup with close = (sync total + sync close) /
(async total + async close); the twin's close comes from `../p1_perlmutter_10step.csv` and, for the 32-node DGEMM twins, ../w32/pdc_close.csv. Every PDC log had the value.

| point | sync total + close s | async total + close s | speedup run | speedup run + close | twin run / run + close |
|---|---|---|---|---|---|
| sleep 2:1 PDC reserved | 147.26 + 2.748 | 146.94 + 2.907 | 1.002 | 1.001 | T1-0013-N8 0.999 / 0.997 |
| sleep 0.5:1 PDC reserved | 65.87 + 2.931 | 53.99 + 3.187 | 1.220 | 1.203 | T1-0019 1.215 / 1.203 |
| sleep 0.1:1 PDC reserved | 15.65 + 28.716 | 15.26 + 28.628 | 1.026 | 1.011 | T1-0025 1.019 / 1.010 |
| sleep 2:1 PDC shared | 147.26 + 2.748 | 148.02 + 6.007 | 0.995 | 0.974 | T1-0005 0.846 / 0.840 |
| sleep 2:1 PDC smt | 147.26 + 2.748 | 147.21 + 4.356 | 1.000 | 0.990 | T1-0006 0.960 / 0.949 |
| sleep read 2:1 PDC | 96.92 + 0.370 | 75.65 + 0.359 | 1.281 | 1.280 | T5-0024-N8 1.256 / 1.255 |
| GPU DGEMM 2:1 PDC reserved | 92.22 + 0.911 | 91.00 + 0.536 | 1.013 | 1.018 |  |
| GPU DGEMM 0.5:1 PDC reserved | 31.69 + 13.026 | 30.61 + 12.839 | 1.035 | 1.029 |  |
| GPU DGEMM 0.1:1 PDC reserved | 15.34 + 12.944 | 14.56 + 13.181 | 1.054 | 1.020 |  |
| GPU DGEMM read 2:1 PDC | 53.55 + 0.356 | 40.32 + 0.364 | 1.328 | 1.325 |  |
| sleep weak N1 2:1 PDC reserved | 145.54 + 3.051 | 145.13 + 2.954 | 1.003 | 1.003 | T2-0078 1.002 / 1.002 |
| sleep weak N2 2:1 PDC reserved | 144.93 + 3.142 | 144.61 + 3.097 | 1.002 | 1.002 | T2-0084 1.004 / 1.004 |
| sleep weak N4 2:1 PDC reserved | 141.72 + 3.083 | 141.36 + 3.041 | 1.003 | 1.003 | T2-0090 1.005 / 1.005 |
| sleep weak N16 2:1 PDC reserved | 159.33 + 3.034 | 159.19 + 3.191 | 1.001 | 1.000 |  |
| sleep weak N32 2:1 PDC reserved | 218.17 + 2.801 | 218.25 + 3.002 | 1.000 | 0.999 | T1-0013-N32 0.995 / 0.996 |

- MEASURED: adding close_server changes PDC's whole-run speedups by at most 0.03 (e.g. 0.5:1 reserved 1.220 -> 1.203,
  2:1 shared 0.995 -> 0.974), because sync and async pay about the same close: 2.7-3.2 s at 2:1 and 0.5:1, 28.6-28.7 s
  at 0.1:1 (CPU) and 12.8-13.2 s at 0.5:1 and 0.1:1 (GPU), where the servers never sat idle long enough to flush during
  the run.
- MEASURED: why PDC async gains little at 2:1 even with sleep: the async write's issue (main thread) takes as long as the
  whole sync write (steps 2-9: async issue 0.85 s + wait 0.62 s vs sync 0.90 s + 0.05 s), so there is almost nothing
  left to overlap; the storage write itself is done by the servers in the background in both modes. At 0.5:1 async
  issue is 0.99 s against a 3.53 s sync write (the sync write meets the servers' idle flush), hence 1.22x.

## Strong scaling at 16 nodes: sleep vs DGEMM (2:1)

Runs: `runs/SLP-ST-P{1,2,4,8,16,32,64}-000{1..6}-N16` (jobs slp-st-n16-a/b, all rc 0). Pairs: `pairs_strong.csv`;
table: `summary_strong.md` (`python3 sumslp.py pairs_strong.csv`); PDC with close: rows "sleep strong" in `pdc_close.csv`.
Sleep units = DGEMM t_alone at the same point (N16xP{p}, 2:1). Per ppn: 0001/0002 HDF5 sync/async (shared),
0003/0004 ADIOS2 (shared), 0005/0006 PDC (reserved). DGEMM twins: `../runs/T2-0001..0036` (ppn 1, 2, 4, 8, 16, 64).
There is no 16-node DGEMM twin at ppn 32. One run per point.

| ppn | HDF5 sleep (DGEMM) | ADIOS2 sleep (DGEMM) | PDC sleep (DGEMM) | PDC sleep with close |
|---|---|---|---|---|
| 1 | 1.25 (0.92) | 1.17 (0.94) | 1.19 (1.18) | 1.19 |
| 2 | 1.24 (0.91) | 1.12 (0.95) | 1.04 (1.04) | 1.04 |
| 4 | 1.25 (0.92) | 1.08 (0.97) | 1.01 (1.02) | 1.01 |
| 8 | 1.35 (0.90) | 1.12 (0.97) | 1.00 (0.96) | 1.01 |
| 16 | 1.32 (0.91) | 1.12 (1.00) | 1.00 (0.99) | 1.00 |
| 32 | 1.27 (-) | 1.19 (-) | 1.00 (-) | 1.00 |
| 64 | 1.09 (0.88) | 1.15 (1.00) | 1.00 (0.99) | 1.00 |

Whole-run speedup (sum of 10 steps), sync/async. MEASURED: with sleep, HDF5 async gains 1.09-1.35 at every ppn, where
DGEMM loses (0.88-0.92); ADIOS2 gains 1.08-1.19 where DGEMM is 0.94-1.00. PDC is the same with either kernel: it gains
only at ppn 1 (1.19), where its sync exposed I/O is 42.7 s per step; from ppn 4 up its sync I/O is 1-3 s per step
and the speedup is 1.00-1.01. The close changes PDC speedups by at most 0.004 here (close 2.0-21.7 s per run).
INFERRED: the gap between sleep and DGEMM for HDF5 and ADIOS2 is the cost of contention between compute and the
background I/O, as at 8 nodes. HDF5 at ppn 64 gains less (1.09): its async step 1 is 17.4 s vs 15.2 s compute, and
the last step is 29.3 s, so the first/last steps take a larger share; cause of the smaller steady gain (1.12) unknown.

## Reads at 16 nodes (strong scaling): sleep vs DGEMM (2:1, BD-CATS-IO)

Runs: `runs/SLP-RD-P{1,2,4,8,16,32,64}-000{1..4}-N16` (each ppn: separate staging job, then the read job; all rc 0).
Per ppn: 0001/0002 HDF5 sync/async (shared), 0003/0004 PDC (reserved). Pairs: `pairs_reads16.csv`; table:
`summary_reads16.md`; PDC with close: rows "sleep reads" in `pdc_close.csv` (close = the read run's own close_server,
not the staging one). DGEMM twins: `../runs/T5-0001..0028`. One run per point.

| ppn | HDF5 sleep (DGEMM) | PDC sleep (DGEMM) | PDC sleep with close |
|---|---|---|---|
| 1 | 1.45 (1.01) | 1.79 (1.61) | 1.79 |
| 2 | 1.37 (1.04) | 1.58 (1.33) | 1.58 |
| 4 | 1.41 (1.03) | 1.20 (1.16) | 1.20 |
| 8 | 1.41 (1.01) | 1.25 (1.14) | 1.25 |
| 16 | 1.19* (1.00) | 1.26 (1.19) | 1.26 |
| 32 | 1.40 (1.00) | 1.29 (1.25) | 1.29 |
| 64 | 1.39 (1.00) | 1.32 (1.21) | 1.32 |

Whole-run speedup (sum of 10 steps). MEASURED: with sleep, HDF5 async reads gain 1.37-1.45 (steady steps 1.44-1.56)
where DGEMM gains 1.00-1.04; in steps 2-10 the async step equals the compute time alone (the prefetched read is fully
hidden), so step 1 (the first read, not prefetched) is the only exposed read. PDC gains with either kernel, and more
with sleep (1.20-1.79 vs 1.14-1.61). The close changes PDC speedups by at most 0.007 (read-run close 0.36-1.98 s).
*HDF5 ppn 16: async step 1 took 25.3 s (vs 10.8-17.3 s at the other ppn from 4 up), a one-off stall; its steady
speedup is 1.50 like its neighbours. INFERRED: as for writes, the sleep-DGEMM gap is contention between compute and
the background reads.
