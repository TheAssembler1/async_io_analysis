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

## Follow-up job: predictions written before it ran (2026-12-22, after the first sweep, job 63667134)

The coordinator and a pilot asked for more cases. Three competing forms for the wait loss
`L = (slowdown - slowdown with A only) / W`, the part of W that compute loses. Here `d` is measured
with the waiter alone; `t_p` and `t_z` are the poll and sleep time per loop.

- **P1** (= H0, Eq. 2): `L = s_a * d`, one `s_a` per placement and kernel.
- **P2** (= H1): `L = min(d, 0.5)` (CFS fair share on a shared core).
- **P3** (the paper's current form): `L = s_a * d'`, with `d' = t_p / (t_p + (1 - s_a) * t_z)`.

Each is fitted and reported per placement and poll length. The waiter's CPU share during the
overlap (`w_cpu / W`) is reported next to them.

What the first sweep (below) says for the follow-up:

- On a shared core I expect P2 (and the CPU share) to win for short polls.
- For long polls (2 and 10 ms, longer than the CFS wakeup granularity) I expect the loss to fall
  towards `d / (1 + d)`: the pilot found this, since a long poll is preempted and shares the core.
- On SMT I expect P1 and P3 to fit with `s_a` ≈ 0.2 for DGEMM and ≈ 0 for STREAM.
- Spin with `sched_yield` should cost less than pure spin on a shared core, near 0. A yield
  gives the CPU to the compute thread whenever it is runnable.
- STREAM control with no waiter: the compute itself sleeps 4 ms after every N units. This
  measures the cost of interruption alone (cache and TLB refill, wakeup), with the sleep time
  taken out. I expect it to be small: under 2% of compute.

Follow-up cases:

- Poll lengths `t_p` = 20 µs, 200 µs, 2 ms and 10 ms, with d = 0.3, 0.4, 0.5, 0.6 and 0.7.
- Spin with `sched_yield`, plus pure spin again.
- Compute-sleep controls: `csleep:N:4`.
- Kernels DGEMM and STREAM; placements shared and SMT (reserved costs ~0 in the first sweep).
- 6 steps (steady 2..5), 3 repeats, the 2nd in reverse order.
- The job logs `uname -r`, `/proc/sys/kernel/sched_*`, the readable parts of
  `/sys/kernel/debug/sched`, and the timer slack (`PR_GET_TIMERSLACK`).

## Results

(added after the runs)
