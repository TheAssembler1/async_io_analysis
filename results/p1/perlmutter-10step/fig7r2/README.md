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
