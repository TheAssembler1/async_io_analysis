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
