# fig7r2: second 10-step run of Fig 7 (Halo + VPIC-IO weak scaling), Perlmutter, m1248

Export of `$PSCRATCH/aio_p1/m1248/fig7r2`, so far the 1-, 2-, 4- and 8-node jobs: f7-n1 63893038 (25.9 min),
f7-n2 63893039 (25.7 min x 2 nodes), f7-n4 63893041 (25.3 min x 4 nodes), f7-n8 63893043 (26.4 min x 8 nodes);
6.1 node-h; all 24 runs rc 0. The 8-node configs are T1-0058..0063-N8 (run 1 = s10; rep3 and s10hm2 hold further runs). Same configs,
settings and calibration as run 1 (`$PSCRATCH/aio_p1/s10`, T2-0073..0090, T1-0058..0063-N8): 32 ranks/node, 256 MiB/rank, 2:1, aio_bind
shared. f7-n16-a/b (weak 16 nodes + strong ppn sweep) are still queued; this README will be extended.

Step time (s), run 1 / run 2. Steady = mean of steps 2-9. Speedup = sync / async.

| nodes | DM | sync steady r1 / r2 | async steady r1 / r2 | speedup steady r1 / r2 | sync step 1 r1 / r2 | async step 1 r1 / r2 | speedup step 1 r1 / r2 |
|---|---|---|---|---|---|---|---|
| 1 | HDF5 | 20.62 / 20.21 | 22.05 / 21.91 | 0.935 / 0.922 | 20.44 / 20.31 | 13.87 / 15.28 | 1.474 / 1.329 |
| 1 | ADIOS2 | 16.63 / 16.84 | 17.51 / 17.49 | 0.950 / 0.963 | 16.72 / 16.91 | 13.88 / 13.88 | 1.205 / 1.218 |
| 1 | PDC | 15.33 / 15.35 | 15.29 / 15.29 | 1.003 / 1.004 | 14.56 / 14.58 | 14.52 / 14.51 | 1.003 / 1.005 |
| 2 | HDF5 | 20.63 / 20.97 | 23.78 / 23.79 | 0.868 / 0.881 | 20.18 / 20.27 | 13.67 / 15.15 | 1.476 / 1.338 |
| 2 | ADIOS2 | 16.59 / 16.60 | 17.56 / 17.59 | 0.945 / 0.944 | 16.70 / 16.69 | 13.76 / 13.76 | 1.214 / 1.213 |
| 2 | PDC | 15.32 / 15.32 | 15.25 / 15.26 | 1.005 / 1.004 | 14.37 / 14.37 | 14.34 / 14.34 | 1.002 / 1.002 |
| 4 | HDF5 | 20.37 / 21.34 | 23.72 / 23.78 | 0.859 / 0.897 | 19.69 / 19.54 | 14.92 / 14.80 | 1.320 / 1.320 |
| 4 | ADIOS2 | 16.34 / 16.22 | 17.60 / 17.41 | 0.928 / 0.932 | 16.49 / 16.72 | 13.56 / 13.41 | 1.216 / 1.247 |
| 4 | PDC | 15.19 / 15.06 | 15.11 / 14.96 | 1.005 / 1.007 | 14.20 / 14.04 | 14.11 / 13.99 | 1.006 / 1.004 |
| 8 | HDF5 | 21.93 / 21.33 | 25.98 / 25.10 | 0.844 / 0.850 | 20.38 / 20.31 | 15.51 / 15.53 | 1.314 / 1.308 |
| 8 | ADIOS2 | 16.99 / 16.89 | 18.15 / 18.20 | 0.936 / 0.928 | 17.28 / 17.45 | 14.03 / 14.13 | 1.232 / 1.235 |
| 8 | PDC | 15.75 / 15.83 | 15.64 / 15.70 | 1.007 / 1.008 | 14.66 / 14.72 | 14.59 / 14.66 | 1.005 / 1.004 |

- Run 2 repeats run 1 closely: steady speedups agree within 0.04 at every point (largest: HDF5 at 4 nodes, 0.859 vs
  0.897, from a slower run-2 sync, 21.34 vs 20.37 s). ADIOS2 and PDC agree within 0.01.
- One difference: HDF5 async step 1 is slower in run 2 at 1 and 2 nodes (15.28 / 15.15 vs 13.87 / 13.67 s), so the
  step-1 speedup is 1.33-1.34 instead of 1.47-1.48. At 4 nodes both runs give 1.320.
- 8 nodes: run 2 agrees with run 1 within 0.01 in every speedup.

## 16 nodes: f7-n16-a (63893044)

2 h 27 min x 16 nodes = 39.2 node-h; all 20 runs rc 0. Run files in `runs-n16/` (the 16-node T1 configs have the same
names as the 8-node ones without the -N8 suffix, so they are kept apart). Weak point T1-0058..0063 at 16 nodes and the
strong ppn sweep T2-0115..0126, T2-0131/0132 (1, 2, 4 ppn; 4-ppn HDF5/ADIOS2 T2-0127..0130 are not in run 2 here: they
are the ppn4-a/b reruns, `../rep3-ppn4-a`). Run 1 = s10. The rest of the sweep (f7-n16-b) follows below.

| point | DM (sync/async) | sync steady r1 / r2 | async steady r1 / r2 | speedup steady r1 / r2 | sync step 1 r1 / r2 | async step 1 r1 / r2 | speedup step 1 r1 / r2 |
|---|---|---|---|---|---|---|---|
| 16 nodes, 32 ppn (weak) | HDF5 (T1-0058/0059) | 22.84 / 22.82 | 27.64 / 27.80 | 0.826 / 0.821 | 22.23 / 22.18 | 16.89 / 16.79 | 1.316 / 1.321 |
| 16 nodes, 32 ppn (weak) | ADIOS2 (T1-0060/0061) | 18.47 / 18.20 | 19.52 / 19.43 | 0.946 / 0.937 | 18.18 / 18.77 | 15.26 / 15.19 | 1.191 / 1.236 |
| 16 nodes, 32 ppn (weak) | PDC (T1-0062/0063) | 17.07 / 16.99 | 16.97 / 16.91 | 1.006 / 1.005 | 15.93 / 15.84 | 15.87 / 15.83 | 1.004 / 1.001 |
| 16 nodes, 1 ppn, 8192 MiB | HDF5 (T2-0115/0116) | 47.59 / 45.53 | 52.50 / 53.17 | 0.906 / 0.856 | 44.21 / 44.29 | 32.92 / 32.88 | 1.343 / 1.347 |
| 16 nodes, 1 ppn, 8192 MiB | ADIOS2 (T2-0117/0118) | 43.29 / 43.28 | 52.30 / 51.98 | 0.828 / 0.833 | 42.26 / 42.31 | 35.77 / 35.82 | 1.181 / 1.181 |
| 16 nodes, 1 ppn, 8192 MiB | PDC (T2-0119/0120) | 61.21 / 63.92 | 53.22 / 52.84 | 1.150 / 1.210 | 43.11 / 42.49 | 42.17 / 41.69 | 1.022 / 1.019 |
| 16 nodes, 2 ppn, 4096 MiB | HDF5 (T2-0121/0122) | 31.93 / 31.81 | 36.58 / 37.13 | 0.873 / 0.857 | 33.07 / 33.12 | 24.98 / 25.95 | 1.324 / 1.276 |
| 16 nodes, 2 ppn, 4096 MiB | ADIOS2 (T2-0123/0124) | 27.93 / 28.08 | 32.67 / 32.64 | 0.855 / 0.860 | 28.08 / 28.09 | 24.60 / 24.60 | 1.141 / 1.142 |
| 16 nodes, 2 ppn, 4096 MiB | PDC (T2-0125/0126) | 29.69 / 29.67 | 28.03 / 27.98 | 1.059 / 1.060 | 26.85 / 26.98 | 25.56 / 25.70 | 1.050 / 1.050 |
| 16 nodes, 4 ppn, 2048 MiB | PDC (T2-0131/0132) | 23.73 / 23.63 | 23.20 / 23.22 | 1.023 / 1.018 | 22.31 / 22.24 | 22.00 / 21.87 | 1.014 / 1.017 |

- Run 2 agrees with run 1 within 0.02 at every 16-node point except two: PDC at 1 ppn (steady 1.150 vs 1.210, from the
  sync step: 61.21 vs 63.92 s) and HDF5 at 1 ppn (0.906 vs 0.856, from the sync step: 47.59 vs 45.53 s). Both rest
  on the sync run's variance; the async steps agree within 0.7 s.
- HDF5 async step 1 at 2 ppn is 1 s slower in run 2 (25.95 vs 24.98 s): step-1 speedup 1.276 vs 1.324.

## PDC server close time (both runs)

`pdc_close_server_s` was not missing from run 2, only not exported: the run-file export above copies the summary csv,
steps, bind and env files, and the close time lives in each run's `<config>.pdc_server.log` ("total close time = ...",
one line per close_server rank). `pdc_close.csv` has it for every fig7r2 PDC run, taken with the same rule as
`bench/common/collect.py` (`pdc_shutdown`: slowest rank of the last close_server call), next to run 1's value from
`../p1_perlmutter_10step.csv` and the mean of the two. close_server is PDC's final flush.

- 32 ppn, 1-16 nodes: 2.6-3.2 s in both runs (mean 2.74-3.04 s), no trend with node count.
- 16 nodes, strong sweep: 1 ppn 22.5 s (sync) / 21.6 s (async) mean; 2 ppn 12.0 / 10.3 s; 4 ppn 3.15 / 3.18 s.
  Run 2 is 0.8-2.4 s shorter at 1-2 ppn (e.g. T2-0125 13.24 -> 10.80 s).
- 16 nodes, 8 / 16 / 64 ppn (f7-n16-b): 3.15-3.21 s at 8 and 16 ppn, 2.08-2.37 s at 64 ppn (means).

## 16 nodes: f7-n16-b (63893045)

1 h 40 min x 16 nodes = 26.6 node-h; all 18 runs rc 0. Strong ppn sweep T2-0133..0150 (8, 16, 64 ppn); run files in
`runs-n16/`. Run 1 = s10. This completes Fig 7 run 2.

| point | DM (sync/async) | sync steady r1 / r2 | async steady r1 / r2 | speedup steady r1 / r2 | sync step 1 r1 / r2 | async step 1 r1 / r2 | speedup step 1 r1 / r2 |
|---|---|---|---|---|---|---|---|
| 16 nodes, 8 ppn, 1024 MiB | HDF5 (T2-0133/0134) | 28.37 / 28.35 | 32.68 / 33.27 | 0.868 / 0.852 | 28.58 / 28.49 | 21.02 / 21.06 | 1.360 / 1.353 |
| 16 nodes, 8 ppn, 1024 MiB | ADIOS2 (T2-0135/0136) | 22.35 / 22.42 | 24.91 / 24.98 | 0.897 / 0.898 | 22.48 / 22.52 | 19.57 / 19.62 | 1.149 / 1.148 |
| 16 nodes, 8 ppn, 1024 MiB | PDC (T2-0137/0138) | 21.78 / 21.69 | 22.14 / 22.17 | 0.984 / 0.978 | 20.38 / 20.42 | 20.27 / 20.23 | 1.005 / 1.009 |
| 16 nodes, 16 ppn, 512 MiB | HDF5 (T2-0139/0140) | 30.42 / 31.63 | 34.62 / 34.55 | 0.879 / 0.915 | 29.06 / 29.54 | 22.10 / 22.12 | 1.315 / 1.335 |
| 16 nodes, 16 ppn, 512 MiB | ADIOS2 (T2-0141/0142) | 23.25 / 23.31 | 25.29 / 25.22 | 0.919 / 0.924 | 23.38 / 23.59 | 20.29 / 20.41 | 1.152 / 1.156 |
| 16 nodes, 16 ppn, 512 MiB | PDC (T2-0143/0144) | 22.72 / 22.85 | 22.21 / 22.24 | 1.023 / 1.027 | 21.88 / 22.04 | 21.55 / 21.74 | 1.015 / 1.014 |
| 16 nodes, 64 ppn, 128 MiB | HDF5 (T2-0145/0146) | 23.71 / 23.07 | 28.61 / 28.44 | 0.829 / 0.811 | 22.21 / 22.31 | 16.87 / 16.92 | 1.317 / 1.319 |
| 16 nodes, 64 ppn, 128 MiB | ADIOS2 (T2-0147/0148) | 18.26 / 18.09 | 18.91 / 19.05 | 0.966 / 0.950 | 19.01 / 18.10 | 15.30 / 15.29 | 1.242 / 1.184 |
| 16 nodes, 64 ppn, 128 MiB | PDC (T2-0149/0150) | 17.33 / 17.30 | 17.31 / 17.28 | 1.001 / 1.001 | 16.02 / 15.95 | 15.92 / 15.96 | 1.006 / 0.999 |

- Run 2 agrees with run 1 within 0.02 except HDF5 at 16 ppn (0.879 vs 0.915, from the sync step: 30.42 vs 31.63 s) and
  ADIOS2 step 1 at 64 ppn (1.242 vs 1.184, from run 1's slower sync step 1: 19.01 vs 18.10 s).
