# Wait-model test (Perlmutter CPU): does compute slowdown follow how a background thread waits?

Written **before any run** (prediction first; results are added below it after the runs).

## Question

Paper sec. 3.6, Eq. 2: `T = C + I - O + s_a * O_a`, with `O_a = A + d*W` and
`d = t_poll / (t_poll + t_sleep)`: the background (I/O) thread steals compute time while it is
active (A) and during the part `d` of its wait time W that it spends polling. The test: is the
compute slowdown `s_a * (A + d*W)` with one `s_a` per placement, i.e. is `s_a` constant in `d`?

## Synthetic part (`bench/synthetic/waitloop/waitloop.c`)

- 1 node per (kernel, placement), 32 MPI ranks, `srun -c 8 --cpu-bind=none` +
  `bench/common/aio_bind.sh` (the same binding as the main runs; the program also records the
  CPU each thread actually ran on in `*.bind.csv`).
- Main thread per rank: DGEMM (mt-dgemm, N=256) or STREAM triad (4M doubles), fixed work per
  unit, calibrated (all ranks, alone) to C = 4 s per step.
- One background thread per rank on `AIO_ASYNC_CPU`:
  shared core = the main CPU itself, SMT = its hyperthread sibling, reserved = another core.
  Per step it does
  - A: a fixed number of 8 MiB memcpy passes (calibrated alone to ~0.5 s), then
  - W = 2.5 s wall clock of waiting:
    - `poll:P:d`: busy-poll an atomic flag for d·P, then `clock_nanosleep` (1-d)·P. P = 100 µs
      and 1 ms, d = 0, 0.25, 0.5, 0.75, and 1 (pure spin, the same for both P).
    - `block`: one `pthread_cond_timedwait` until the deadline.
    - `none`: A only (W = 0).
- Each config runs the thread alone for 3 steps, then compute + thread for 10 steps. A
  compute-alone baseline runs at the start, middle and end of the job. Steady steps are 2..9.
  There are 3 repeats.
- Recorded per step (mean over ranks):
  - compute time;
  - the thread's active wall and CPU time, and its wait CPU time (`CLOCK_THREAD_CPUTIME_ID`);
  - measured poll and sleep time, giving the measured `d`. Timer slack makes short sleeps
    overshoot (50 µs default slack), so the analysis uses the measured `d`.
  - `d_cpu` = wait CPU / W.
- Slowdown = steady compute (combined) - steady compute (alone).

## PDC part (real system)

DGEMM + VPIC-IO, PDC async, 1 node, 32 ranks, shared core (client progress thread and servers on
the ranks' cores, as in the main runs), 10 steps. It sweeps the client progress loop with
`AIO_PDC_CLIENT_PROGRESS="<timeout ms> <sleep us>"` (our patch, `bench/deps/pdc-client-progress-timeout.patch`):

| setting | what the loop does |
|---|---|
| `0 0` | pure spin |
| `0 10`, `0 100`, `0 1000` | poll, then sleep 10, 100 or 1000 µs (`0 1000` is the default in all main runs) |
| `100 0`, `100 1000` | `HG_Progress` with a 100 ms timeout (upstream: `100 1000`) |

The server loop stays at the main-run setting. Thread CPU time comes from the sampler's
`threads.csv`. Compute slowdown is `t_comp` (in the loop) minus `t_alone`.

## Prediction (written before the runs)

**Model (H0):** slowdown = `s_a * (A + d*W)`, with `s_a` constant in `d` for a given placement and
kernel. So the slowdown is linear in the measured `d`, and slope / intercept = W / A (= 5 here).

**Alternative (H1), expected on the shared core.** The wait part is not linear in `d`:

- CFS shares the CPU fairly. A thread that polls for short bursts and then sleeps gets its
  burst nearly at once, because it wakes with low vruntime. So for `d` up to about 0.5 it takes
  nearly the full `d*W` from compute.
- A thread that spins all the time gets only its fair half of the CPU. So at `d` = 1 the loss
  is about 0.5·W, not W.
- Expected shared-core slowdown ≈ `A_cpu + min(d, ~0.5) * W`. That means `s_a` ≈ 1 for small d,
  falling towards ~0.6 at d = 1 (with A = 0.5 s, W = 2.5 s: (0.5 + 1.25) / 3 ≈ 0.58).
- The measured `d_cpu` (the thread's CPU time) should track this better than the requested or
  measured `d`.
- The 100 µs period also pays wakeup and scheduler cost per loop. So at the same `d` it should
  cost more than 1 ms.

**SMT sibling:** a partial `s_a`, smaller than shared.

- DGEMM (FP-bound) loses some issue bandwidth to a spinning sibling; we expect `s_a` ≈ 0.1–0.4.
- STREAM (memory-bound) should barely notice a spinning sibling.
- The memcpy active part costs STREAM memory bandwidth in every placement.

**Reserved core:** the wait costs ~0 whatever `d` is (`s_a`·d·W ≈ 0).

- What remains is the active part's memory traffic: for STREAM, a d-independent slowdown.

**PDC:** compute slowdown should rise with thread CPU time.

- Order: spin (`0 0`) > `0 10` > `0 100` > `0 1000`.
- The spin case should cost about half the overlapped time (shared core), not all of it.

## Results

(added after the runs)
