# Real-system polling sweep, HDF5: change how the vol-async thread waits, and see what compute and I/O do

The predictions section was written and committed **before the sweep job ran**. Results are added below it afterwards.

## Question

Does a real waiting thread follow the wait-model formula as its sleep-to-poll ratio changes? And what does polling less often cost the I/O itself?

Formula, from `../README.md` for a shared core with a compute-bound kernel:
- The compute loses the CPU time the waiting thread actually gets, and it gets at most about half the core under CFS.
- So the loss is about the waiter's CPU share, about min(d, 0.5)·W.
- On SMT the loss is s_a·d·W. On a reserved core it is 0.

## How the wait is changed

- In async HDF5, the vol-async background thread runs the collective H5Dwrite itself, inside Cray MPICH. Its wait loop calls `sched_yield` on every turn (`../../perlmutter-10step/mpi-trace/`), so it never sleeps.
- Cray MPICH 9.1.0 has knobs that change how often it polls before it yields: `MPICH_POLLS_BEFORE_YIELD`, `MPICH_THREAD_YIELD_FREQ` and `MPICH_ENABLE_HEAVY_YIELD` (from `strings libmpi_gnu.so`). None of them turns the yield into a timed sleep. A yield gives up nothing when only the compute thread is runnable (`../README.md`, P4). So none of them can set the sleep length.
- Instead, an LD_PRELOAD shim, `bench/common/yield_sleep.c`, turns every k-th `sched_yield` of a non-main thread into `nanosleep(t)`.
  - Main threads are never touched.
  - In the smoke test, the sync runs had 0 yields on non-main threads, and their main threads had 3.3 M yields per step that passed through. So the shim only changes the vol-async thread.
  - It counts yields and sleeps, and the actual time slept, per process (`<cfg>.ys.csv`).
- The real share d is taken from the thread's CPU time during compute (sampler, 100 ms buckets), not from the requested sleep. Timer slack (50 µs) makes short sleeps longer: the smoke test asked for 100 µs and got 158 µs on average.

## Setup (job `wm2-hdf5`, 1 node, m2621)

- DGEMM + VPIC-IO, 32 ranks, 256 MiB per rank (8 GiB per step), 2:1, 6 steps (steady steps 1–4).
- Shared core, so the vol-async thread is on the rank's core.
- Calibration is that of the earlier wait-model sweep (compute alone 13.43 s; HDF5 sync I/O 7.1 s).
- The binary is `build-xferlog`, through the `ys_exe.sh` wrapper.
- Settings:

| label | shim |
|---|---|
| `spin` | shim loaded, no sleeps: Cray MPICH's own yield loop |
| `y10us`, `y100us`, `y1ms`, `y10ms` | every yield becomes a 10 µs, 100 µs, 1 ms or 10 ms sleep |
| `y100us-k10`, `y1ms-k10` | every 10th yield becomes a 100 µs or 1 ms sleep, giving about the same d as `y10us` and `y100us` but with 10× longer sleeps |
| `sync` | HDF5 sync (baseline; shim counting only) |

- Every setting runs twice:
  - `-dgemm`: beside DGEMM.
  - `-sleep`: beside a sleep of the same length (`AIO_KERNEL_FORCE=sleep`). This is the I/O with no compute on the cores, with the same timeline.
  - The `-sleep` run measures throughput lost to slower polling alone. The difference from `-dgemm` is throughput lost to sharing the core.
- Analysis: `../pdc-real/wm2.py <results> H-`. Throughput = 8 GiB / (issue → 99% of the step's bytes through write() on the background threads).

## Predictions (written before the sweep ran; smoke test 63856875 only)

**P-H1, compute inflation follows the measured CPU.**
- For every `-dgemm` setting, the measured inflation of the rank-max compute should be within 15% (or 0.3 s) of `pred_infl_s`. That is the CPU the waiting thread got on the slowest rank's core during compute.
- The exception is sleeps of 100 µs or less per yield. There, wakeups add more (`../README.md`: 0.05–0.1·W for 20–100 µs polls), so measured > predicted.
- The smoke test (`y100us`, 3 steps, 1 steady step) gave 5.08 s measured vs 4.94 s predicted.

**P-H2, spin vs sleeps.**
- `spin`: the vol-async thread takes about half its core (share ≈ 0.5) for as long as the collective write lasts, so the inflation is about half the background write time.
- Longer sleeps lower the thread's CPU and the inflation monotonically: spin > y10us > y100us > y1ms > y10ms. With 10 ms sleeps the share should be under 0.05.

**P-H3, throughput falls as polls get rarer.**
- `-sleep` runs: throughput falls monotonically with the sleep length.
- With 1 ms and 10 ms sleeps the collective write needs many MPI rounds (collective-buffering exchanges and barriers), each waiting out a sleep. So it should take well over the sync 7.1 s.
  - With 10 ms sleeps it may not finish inside the 13.4 s compute phase. Then io_wait > 0 and the step gets longer.
- The smoke test already showed this: with 100 µs sleeps the write finished 11.7 s after issue, vs 6.7 s in sync.

**P-H4, same d, longer sleep.**
- `y100us-k10` vs `y10us`, and `y1ms-k10` vs `y100us`: about the same CPU share and inflation, within 20%.
- But lower throughput for the longer sleep, because completion is noticed later.

**P-H5, sharing vs polling.**
- `spin`: the `-dgemm` throughput is lower than the `-sleep` throughput, because the thread gets half a core instead of a whole one.
- Long sleeps: the two converge, because sleep latency limits the write, not CPU.

## Pilot (job 63857306, 6 steps, 1 run per setting; not the final result)

`pilot_hdf5.csv` (`wm2.py`). All 16 runs rc 0. These are first numbers only: one run per setting, 4 steady steps. The full sweep has 3 shuffled repeats of 10 steps each (jobs `wm2f-hdf5-r1..3`).

| setting | predicted inflation | measured | vol-async CPU per rank (share) | completion after issue, DGEMM / sleep | write throughput GB/s, DGEMM / sleep | step s |
|---|---|---|---|---|---|---|
| sync | 0 | −0.15 | 0 | 6.4 / 6.5 s | 1.34 / 1.33 | 19.95 |
| spin | 6.59 | 6.66 | 6.54 s (0.33) | 13.0 / 6.1 s | 0.68 / 1.50 | 20.43 |
| y10us | 5.39 | 5.62 | 2.16 s (0.11) | 11.4 / 6.4 s | 0.78 / 1.49 | 19.11 |
| y100us | 5.56 | 5.88 | 1.33 s (0.07) | 11.8 / 6.7 s | 0.76 / 1.43 | 19.40 |
| y1ms | 5.28 | 5.32 | 0.52 s (0.03) | 13.9 / 9.4 s | 0.64 / 0.98 | 20.18 |
| y10ms | 2.07 | 2.03 | 0.15 s (0.01) | 31.4 / 32.0 s | 0.30 / 0.27 | 32.80 |
| y100us-k10 | 5.57 | 5.76 | 2.62 s (0.14) | 11.3 / 6.2 s | 0.79 / 1.47 | 19.64 |
| y1ms-k10 | 5.35 | 5.62 | 0.78 s (0.04) | 11.8 / 6.8 s | 0.77 / 1.40 | 19.65 |

First reading (one run each):

- **P-H1 holds in every setting.** The measured inflation is within 6% of the CPU taken on the slowest rank's core, including the 10 and 100 µs sleeps.
- **P-H2 holds only in part.** The predicted inflation is set by the slowest rank. That is a writer (aggregator), whose vol-async thread does the pwrite itself, so its CPU does not fall much with sleeps: inflation stays at 5.3–5.9 s from y10us to y1ms. It drops only with 10 ms sleeps (2.0 s). The mean rank's share does fall, monotonically: from 0.33 at spin to 0.01 at 10 ms.
- **P-H3 holds.** With no compute beside it (`-sleep`), throughput falls with the sleep length: 1.50, 1.49, 1.43, 0.98, 0.27 GB/s. With 10 ms sleeps the write takes 32 s, longer than the 13.4 s compute phase, so the step grows to 32.8 s.
- **P-H5 holds for spin.** Beside DGEMM the spinning thread gets only part of a core, and throughput halves (0.68 vs 1.50 GB/s). At 10 ms the two are the same (0.30 / 0.27).
- **P-H4.** For the same d with 10× longer sleeps, the inflation is similar (5.76 vs 5.62 s, and 5.62 vs 5.88 s). The `-sleep` throughput is similar too (1.47 vs 1.49, and 1.40 vs 1.43), not lower as predicted. Repeats needed.
- **Surprise:** beside DGEMM, short sleeps write *faster* than spin: 0.76–0.79 vs 0.68 GB/s, with a slightly shorter step. INFERRED: a sleeping waiter gives the core back, and when it wakes it preempts the compute promptly. A spinning waiter has to share the core 50/50.

## Results (full sweep: 3 shuffled repeats × 10 steps, steady steps 2-9; `../full/`)

Jobs `wm2f-hdf5-r1..3` (63875357, 63875364, 63875368), all 48 runs rc 0. Values are the MEAN of the 3 runs, with the
min-max range in brackets (`../full/final_agg.csv`; every run in `../full/final_all.csv`). Inflation is the rank-max
compute minus compute alone (s per step); throughput is the background write (GB/s, issue to done).

| loop | inflation, measured (range) | predicted | share of core, bg thread | write throughput beside DGEMM, GB/s | write throughput beside sleep, GB/s | step beside sleep, s |
|---|---|---|---|---|---|---|
| sync | -0.01 (-0.025-0.005) | 0.00 | 0.000 | 1.15 | 1.22 (1.198-1.246) | 20.5 |
| spin | 6.49 (6.39-6.6) | 6.52 | 0.324 | 0.65 | 1.29 (1.287-1.297) | 13.7 |
| y10us | 5.38 (5.273-5.452) | 5.34 | 0.114 | 0.73 | 1.23 (1.205-1.248) | 14.1 |
| y100us | 5.37 (5.26-5.444) | 5.46 | 0.068 | 0.70 | 1.16 (1.118-1.214) | 14.7 |
| y100us-k10 | 5.71 (5.536-5.816) | 5.49 | 0.144 | 0.74 | 1.24 (1.206-1.262) | 14.2 |
| y1ms | 5.21 (4.623-5.939) | 5.07 | 0.027 | 0.61 | 0.91 (0.892-0.927) | 14.3 |
| y1ms-k10 | 5.71 (5.612-5.767) | 5.48 | 0.043 | 0.70 | 1.15 (1.144-1.159) | 14.5 |
| y10ms | 2.00 (1.976-2.026) | 2.10 | 0.010 | 0.26 | 0.27 (0.269-0.274) | 32.7 |

- **P-H1 HELD.** In all 21 DGEMM runs, the measured inflation is within max(0.3 s, 15%) of the CPU taken on the slowest
  rank's core. The predicted exception did not appear: with 10 µs and 100 µs sleeps, measured − predicted is +0.04 and
  −0.09 s, so no extra wakeup cost shows in HDF5.
- **P-H2 HELD IN PART.** Spin gives the largest inflation (6.49 s) and 10 ms sleeps the smallest (2.00 s, share 0.010,
  under 0.05 as predicted). In between it is flat, not monotonic: y10us 5.38, y100us 5.37, y1ms 5.21 s, with ranges
  that overlap. INFERRED (pilot section): the slowest rank is an aggregator whose vol-async thread does the pwrite
  itself, and that CPU does not shrink with the sleep. The mean share does fall monotonically (0.324, 0.114, 0.068,
  0.027, 0.010). Spin took 0.32 of the core, not the predicted 0.5.
- **P-H3 HELD.** Beside a sleep, throughput falls with the sleep length: spin 1.29, y10us 1.23, y100us 1.16, y1ms
  0.91, y10ms 0.27 GB/s (sync 1.22). With 10 ms sleeps the write (31.5 s) outlasts the 13.4 s compute, so the step
  grows to 32.7 s.
- **P-H4 FAILED for throughput, HELD for inflation.** Same duty cycle, 10× longer sleep: inflation within 6% (5.71 vs
  5.38 s; 5.71 vs 5.37 s). But throughput is the same, not lower: 1.24 vs 1.23 and 1.15 vs 1.16 GB/s. So the fraction
  of yields that sleep sets throughput, not the length of one sleep: `y1ms-k10` reaches 1.15 GB/s, `y1ms` only 0.91.
- **P-H5 HELD.** Spin beside DGEMM writes at about half the speed it gets beside a sleep (0.65 vs 1.29 GB/s). At 10 ms
  the two converge (0.26 vs 0.27 GB/s).
