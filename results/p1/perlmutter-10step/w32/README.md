# w32: DGEMM and STREAM + VPIC-IO at 32 nodes, 10 steps

## w32-dgemm (63893035)

Export of `$PSCRATCH/aio_p1/m1248/w32` (account m1248; 43.5 min x 32 nodes = 23.2 node-h; all 6 runs rc 0).
Configs T1-0008..0013 at 32 nodes: 32 ranks/node, 256 MiB/rank, 2:1, aio_bind shared, HDF5 2 / ADIOS2 4 aggregators
per node, PDC 4 servers per node (co-located, close_server is the final flush). Same settings as the 8- and 16-node
points. 1 run per config at 32 nodes. No other m1248 job overlapped it (f7-n1 started 42 s after it ended).

Step time (s) and speedup = sync / async. Steady = mean of steps 2-9. 8 nodes: mean of the runs in s10, rep3 and
s10hm2 (each run in brackets); 16 nodes: s10 (1 run); 32 nodes: this job (1 run).

| DM | nodes | sync steady | async steady | speedup steady | sync step 1 | async step 1 | speedup step 1 |
|---|---|---|---|---|---|---|---|
| HDF5 | 8 | 21.49 (22.36 / 21.07 / 21.04) | 22.72 (22.62 / 22.79 / 22.74) | 0.946 | 20.98 (21.28 / 21.30 / 20.35) | 15.93 (15.90 / 15.99 / 15.89) | 1.317 |
| HDF5 | 16 | 22.88 | 26.08 | 0.877 | 22.15 | 17.24 | 1.285 |
| HDF5 | 32 | 30.31 | 36.72 | 0.825 | 29.45 | 41.52 | 0.709 |
| ADIOS2 | 8 | 16.89 (16.88 / 16.90 / 16.90) | 16.86 (16.89 / 16.83) | 1.002 | 16.87 (16.87 / 16.93 / 16.82) | 14.11 (14.14 / 14.07) | 1.196 |
| ADIOS2 | 16 | 18.04 | 18.18 | 0.992 | 17.97 | 15.23 | 1.180 |
| ADIOS2 | 32 | 24.00 | 23.90 | 1.004 | 24.22 | 21.47 | 1.128 |
| PDC | 8 | 14.94 (14.95 / 14.90 / 14.98) | 14.88 (14.92 / 14.84) | 1.004 | 14.78 (14.71 / 14.75 / 14.89) | 14.63 (14.65 / 14.61) | 1.010 |
| PDC | 16 | 16.14 | 16.09 | 1.003 | 15.90 | 15.95 | 0.997 |
| PDC | 32 | 22.24 | 22.31 | 0.997 | 21.85 | 22.34 | 0.978 |

(ADIOS2 and PDC async at 8 nodes have 2 runs: rep3 has no T1-0011-N8 / T1-0013-N8.)

Per-step at 32 nodes (s):
- HDF5 sync: steps 29.5 30.1 29.7 29.7 29.8 29.6 30.9 31.3 31.5 31.3; write 9.1-9.7 s, rising to 10.5-11.1 s from step
  7 (the page-cache slowdown seen at 8 nodes, smaller here). Steps 2-6 mean 29.77.
- HDF5 async: steps 41.5 38.1 38.7 34.2 37.3 36.4 36.2 36.5 36.4 53.2. Step 1: exposed I/O 23.0 s (the first write is
  waited for while it is issued); steps 2-3: compute inflated from 21 to 32.4-32.7 s plus 10-11 s exposed I/O; from step
  4 on: exposed I/O 2.4-2.8 s. Compute in steps 2-9 is 32.4-35.6 s (mean 33.95, against 21.01 in sync), so the
  vol-async thread on the rank's core inflates compute by 12.9 s per step (61%), more than at 8 nodes; the write per
  step takes longer at 32 nodes. Last step 53.2 s includes the final wait.
- ADIOS2: async saves about 2.8 s in step 1 (no wait for the previous step), nothing in steady steps.
- PDC: writes are flat (exposed I/O 1.9-2.7 s sync, 2.9-3.4 s async); async gives no gain at any scale.

## w32-stream (63893037)

43 min x 32 nodes = 22.5 node-h; all 6 runs rc 0. Configs T1-0033..0038 at 32 nodes, same settings as above. No other
m1248 job overlapped it (f7-n4 had ended 38 min before; f7-n8 was still queued). 8 nodes: s10, rep3, s10hm2 runs;
16 nodes: s10 (1 run); 32 nodes: this job (1 run).

| DM | nodes | sync steady | async steady | speedup steady | sync step 1 | async step 1 | speedup step 1 |
|---|---|---|---|---|---|---|---|
| HDF5 | 8 | 21.48 (22.06 / 21.48 / 20.89) | 21.17 (21.13 / 21.29 / 21.10) | 1.014 | 20.69 (20.86 / 20.99 / 20.21) | 15.67 (15.64 / 15.70 / 15.67) | 1.320 |
| HDF5 | 16 | 23.03 | 24.39 | 0.944 | 22.32 | 17.27 | 1.292 |
| HDF5 | 32 | 32.46 | 34.84 | 0.932 | 31.63 | 25.78 | 1.227 |
| ADIOS2 | 8 | 16.77 (16.72 / 16.86 / 16.74) | 14.52 (14.50 / 14.53) | 1.156 | 16.74 (16.76 / 16.74 / 16.72) | 13.92 (13.91 / 13.92) | 1.203 |
| ADIOS2 | 16 | 18.13 | 16.01 | 1.132 | 18.24 | 15.37 | 1.187 |
| ADIOS2 | 32 | 26.39 | 24.10 | 1.095 | 26.39 | 23.53 | 1.122 |
| PDC | 8 | 15.22 (15.18 / 15.26 / 15.21) | 15.16 (15.19 / 15.13) | 1.004 | 14.54 (14.53 / 14.54 / 14.54) | 14.51 (14.52 / 14.49) | 1.002 |
| PDC | 16 | 16.62 | 16.60 | 1.001 | 15.94 | 15.91 | 1.002 |
| PDC | 32 | 24.71 | 24.70 | 1.000 | 24.06 | 24.01 | 1.002 |

(ADIOS2 and PDC async at 8 nodes: 2 runs; rep3 has no T1-0036-N8 / T1-0038-N8.)

- STREAM keeps the pattern of the 8- and 16-node points: ADIOS2 async helps in every step and the gain shrinks with
  scale (steady 1.156 -> 1.132 -> 1.095); HDF5 async helps only in step 1 (1.32 -> 1.29 -> 1.23) and loses in steady
  steps from 16 nodes on; PDC shows no gain.
- Unlike DGEMM, HDF5 async at 32 nodes does not collapse in step 1 (25.78 s vs 31.63 s sync).

## PDC close_server at 32 nodes (`pdc_close.csv`)
close_server (PDC's final flush) for the 32-node PDC runs, from each run's `<config>.pdc_server.log` with
`bench/common/collect.py`'s rule (slowest rank of the last close_server call). Whole-run speedup with close =
(sync total + sync close) / (async total + async close); total = sum of the 10 step times.

| kernel | sync total + close s | async total + close s | speedup run | speedup run + close |
|---|---|---|---|---|
| DGEMM (T1-0012/0013-N32) | 222.0 + 2.625 | 223.1 + 2.477 | 0.995 | 0.996 |
| STREAM (T1-0037/0038-N32) | 246.4 + 3.217 | 246.4 + 2.736 | 1.000 | 1.002 |
