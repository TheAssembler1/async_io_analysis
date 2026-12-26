# PDC servers on reserved cores: sleeping vs busy server loop (8 nodes, m1248)

Coordinator brief, approved by Noah ("Yes go ahead", Dec 25). PDC writes, reserved placement (each of the 4 servers
per node on its own core), 32 ranks/node, 10 steps, s10 8-node calibration. Server progress loop:
**busy** = the upstream loop (default for reserved), **sleep** = `AIO_PDC_SERVER_PROGRESS="0 1000"` (0 ms timeout, 1 ms
sleep). Points: DGEMM and Halo at 0.1:1 and 0.5:1, and a DGEMM 2:1 control; sync and async; 2 repeats.

Job pdc-sleep 63895725: 1 h 52 min x 8 nodes = 14.9 node-h; all 40 runs rc 0. Raw files:
`$PSCRATCH/aio_p1/m1248/pdcsleep/results` (SL-<config>-<busy|sleep>-r<1|2>). `gen_sl.py` made the job, `sl.py`
gives per-run metrics (`sl_runs.csv`), `agg_sl.py` the table.

Metrics: step = mean of steady steps 2-9; exposed I/O = mean io_issue + io_wait over steps 2-9; server close = "total
close time" in the PDC server log (close_server is the final flush); server write throughput = 85.9 GB/node (10 x 8 GiB)
over the span of server writes (sampler wchar, 100 ms buckets > 1 MB); server CPU = pdc_server run time / sampled wall
time, per node (4 servers).

| ratio | kernel | mode | server loop | step s | exposed I/O s | server close s | server write GB/s per node | server CPU cores per node |
|---|---|---|---|---|---|---|---|---|
| 0.1:1 | DGEMM | async | busy | 1.52 (1.53 / 1.52; 1.52-1.53) | 1.47 (1.47 / 1.47; 1.47-1.47) | 36.75 (28.33 / 45.18; 28.33-45.18) | 2.83 (3.12 / 2.55; 2.55-3.12) | 3.71 (3.95 / 3.46; 3.46-3.95) |
| 0.1:1 | DGEMM | async | sleep | 1.54 (1.55 / 1.53; 1.53-1.55) | 1.49 (1.50 / 1.48; 1.48-1.50) | 28.52 (28.54 / 28.49; 28.49-28.54) | 3.11 (3.10 / 3.11; 3.10-3.11) | 2.39 (2.30 / 2.48; 2.30-2.48) |
| 0.1:1 | DGEMM | sync | busy | 1.57 (1.57 / 1.57; 1.57-1.57) | 0.98 (0.98 / 0.99; 0.98-0.99) | 28.37 (28.40 / 28.34; 28.34-28.40) | 3.12 (3.13 / 3.12; 3.12-3.13) | 3.94 (3.93 / 3.94; 3.93-3.94) |
| 0.1:1 | DGEMM | sync | sleep | 1.57 (1.57 / 1.58; 1.57-1.58) | 0.99 (0.99 / 1.00; 0.99-1.00) | 28.51 (28.40 / 28.62; 28.40-28.62) | 3.12 (3.11 / 3.12; 3.11-3.12) | 2.22 (2.22 / 2.22; 2.22-2.22) |
| 0.1:1 | Halo | async | busy | 1.54 (1.54 / 1.55; 1.54-1.55) | 1.48 (1.47 / 1.48; 1.47-1.48) | 34.01 (28.24 / 39.77; 28.24-39.77) | 2.79 (3.10 / 2.47; 2.47-3.10) | 3.73 (3.94 / 3.53; 3.53-3.94) |
| 0.1:1 | Halo | async | sleep | 1.55 (1.54 / 1.56; 1.54-1.56) | 1.49 (1.48 / 1.50; 1.48-1.50) | 45.04 (28.49 / 61.59; 28.49-61.59) | 3.10 (3.10 / 2.90*; 3.10-3.10) | 2.27 (2.27 / 0.83*; 2.27-2.27) |
| 0.1:1 | Halo | sync | busy | 1.56 (1.56 / 1.56; 1.56-1.56) | 0.96 (0.97 / 0.96; 0.96-0.97) | 50.42 (28.61 / 72.23; 28.61-72.23) | 2.37 (3.12 / 1.61; 1.61-3.12) | 3.35 (3.95 / 2.74; 2.74-3.95) |
| 0.1:1 | Halo | sync | sleep | 1.57 (1.57 / 1.57; 1.57-1.57) | 0.98 (0.98 / 0.98; 0.98-0.98) | 28.62 (28.61 / 28.63; 28.61-28.63) | 3.11 (3.11 / 3.11; 3.11-3.11) | 2.31 (2.25 / 2.37; 2.25-2.37) |
| 0.5:1 | DGEMM | async | busy | 7.08 (5.03 / 9.13; 5.03-9.13) | 6.63 (2.42 / 10.85; 2.42-10.85) | 6.88 (2.99 / 10.76; 2.99-10.76) | 1.30 (1.64 / 0.96; 0.96-1.64) | 3.66 (3.97 / 3.35; 3.35-3.97) |
| 0.5:1 | DGEMM | async | sleep | 7.34 (5.00 / 9.68; 5.00-9.68) | 7.26 (2.47 / 12.06; 2.47-12.06) | 6.04 (2.77 / 9.32; 2.77-9.32) | 1.30 (1.66 / 0.94; 0.94-1.66) | 1.35 (1.60 / 1.10; 1.10-1.60) |
| 0.5:1 | DGEMM | sync | busy | 7.07 (6.82 / 7.31; 6.82-7.31) | 4.69 (3.98 / 5.40; 3.98-5.40) | 3.02 (2.89 / 3.15; 2.89-3.15) | 1.31 (1.34 / 1.27; 1.27-1.34) | 3.95 (3.97 / 3.92; 3.92-3.97) |
| 0.5:1 | DGEMM | sync | sleep | 7.05 (6.71 / 7.40; 6.71-7.40) | 5.64 (4.30 / 6.98; 4.30-6.98) | 3.08 (3.11 / 3.04; 3.04-3.11) | 1.33 (1.37 / 1.29; 1.29-1.37) | 1.50 (1.48 / 1.53; 1.48-1.53) |
| 0.5:1 | Halo | async | busy | 6.53 (5.47 / 7.59; 5.47-7.59) | 4.35 (2.41 / 6.30; 2.41-6.30) | 3.77 (2.96 / 4.58; 2.96-4.58) | 1.34 (1.54 / 1.15; 1.15-1.54) | 3.74 (3.97 / 3.51; 3.51-3.97) |
| 0.5:1 | Halo | async | sleep | 7.46 (5.39 / 9.53; 5.39-9.53) | 6.58 (2.36 / 10.80; 2.36-10.80) | 6.52 (2.63 / 10.42; 2.63-10.42) | 1.24 (1.56 / 0.92; 0.92-1.56) | 1.46 (1.74 / 1.18; 1.18-1.74) |
| 0.5:1 | Halo | sync | busy | 6.98 (6.86 / 7.09; 6.86-7.09) | 4.17 (3.97 / 4.37; 3.97-4.37) | 3.11 (3.14 / 3.08; 3.08-3.14) | 1.32 (1.34 / 1.30; 1.30-1.34) | 3.96 (3.97 / 3.94; 3.94-3.97) |
| 0.5:1 | Halo | sync | sleep | 6.94 (6.77 / 7.11; 6.77-7.11) | 4.55 (4.03 / 5.06; 4.03-5.06) | 3.02 (3.02 / 3.02; 3.02-3.02) | 1.33 (1.36 / 1.30; 1.30-1.36) | 1.48 (1.42 / 1.55; 1.42-1.55) |
| 2:1 | DGEMM | async | busy | 14.89 (14.75 / 15.04; 14.75-15.04) | 2.07 (1.80 / 2.34; 1.80-2.34) | 4.70 (2.68 / 6.71; 2.68-6.71) | 0.62 (0.64 / 0.61; 0.61-0.64) | 3.96 (3.99 / 3.94; 3.94-3.99) |
| 2:1 | DGEMM | async | sleep | 15.00 (14.97 / 15.02; 14.97-15.02) | 2.17 (2.14 / 2.19; 2.14-2.19) | 2.63 (2.58 / 2.68; 2.58-2.68) | 0.63 (0.63 / 0.63; 0.63-0.63) | 0.67 (0.64 / 0.69; 0.64-0.69) |
| 2:1 | DGEMM | sync | busy | 15.51 (15.01 / 16.02; 15.01-16.02) | 2.52 (1.65 / 3.39; 1.65-3.39) | 6.22 (3.03 / 9.40; 3.03-9.40) | 0.61 (0.62 / 0.59; 0.59-0.62) | 3.96 (3.99 / 3.93; 3.93-3.99) |
| 2:1 | DGEMM | sync | sleep | 15.46 (14.83 / 16.09; 14.83-16.09) | 2.66 (1.36 / 3.96; 1.36-3.96) | 5.23 (2.23 / 8.22; 2.23-8.22) | 0.60 (0.63 / 0.57; 0.57-0.63) | 0.69 (0.70 / 0.69; 0.69-0.70) |

Each cell: mean (r1 / r2; min-max). `*` = SL-T1-0075-sleep-r2: the sampler saw only 45.6 of 85.9 GB for the servers
(this job ran from the unmodified checkout, i.e. the old sampler, which can miss processes); the server log shows all
flushes completed. Its throughput and CPU are shown but left out of the mean.

- MEASURED: the sleeping loop cuts server CPU from 3.7-4.0 cores per node (4 servers spinning) to 2.2-2.4 at 0.1:1,
  1.35-1.50 at 0.5:1 and 0.67-0.69 at 2:1.
- MEASURED: no change in step time, exposed I/O, close time or server write throughput beyond the run-to-run range at
  any point. At 0.1:1 the servers buffer all 86 GB per node and write it at close (about 28.4 s at 3.1 GB/s per node,
  both loops). At 0.5:1 writes run through the whole run (1.3 GB/s per node, both loops); at 2:1 they are paced by
  the clients (0.6 GB/s per node, the run's own production rate, not a capacity limit).
- Outliers, not caused by the loop: close times of 39.8, 45.2 and 72.2 s (busy) and 61.6 s (sleep) at 0.1:1, and the
  slower r2 at 0.5:1 (exposed I/O 6-12 s in both loops, against 2.4-4.3 s in r1). The r2 runs ran later in the same job;
  both loops slowed alike, so this looks like file-system variability.
- So on reserved cores the sleeping loop gives back about 1.5-3.3 cores per node at no measured cost. With 2 repeats
  and r2's variability, a difference below about 0.5 s per step at 0.5:1 could not be seen.
