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

- **P4** (coordinator, added 2026-12-22 ~20:30Z while job 63706683 was still PENDING, i.e. before it started and
  before any of its results existed): spin with `sched_yield` on a shared core costs about **half the core**
  (L ≈ 0.5·W), not ~0. The reasoning: Cray MPICH yields on every turn (see `../perlmutter-10step/mpi-trace/`), yet the
  HDF5 background thread still got 49.9% of a shared core in the 10-step samples. Under CFS, `sched_yield` does
  little when only two threads share a CPU. This competes with my expectation above (near 0). If the result is near
  0, the 49.9% needs another explanation.

Follow-up cases:

- Poll lengths `t_p` = 20 µs, 200 µs, 2 ms and 10 ms, with d = 0.3, 0.4, 0.5, 0.6 and 0.7.
- Spin with `sched_yield`, plus pure spin again.
- Compute-sleep controls: `csleep:N:4`.
- Kernels DGEMM and STREAM; placements shared and SMT (reserved costs ~0 in the first sweep).
- 6 steps (steady 2..5), 3 repeats, the 2nd in reverse order.
- The job logs `uname -r`, `/proc/sys/kernel/sched_*`, the readable parts of
  `/sys/kernel/debug/sched`, and the timer slack (`PR_GET_TIMERSLACK`).

## Results: first sweep (job 63667134, 6 nodes x 46 min = 4.6 node-h) and the PDC sweep (63666969/71, 0.9 node-h)

**Files**
- `waitmodel_sweep1.csv`: one row per (placement, kernel, wait config), as the mean over 3 repeats. Columns:
  - requested d and d measured with the waiter alone;
  - the waiter's CPU share during the overlap, and poll and sleep time per loop;
  - active and wait CPU time, compute alone, compute with the waiter, and the slowdown with its sd over repeats;
  - the wait loss L, the predictions, and the implied s_a.
- `waitmodel_sweep1.fits.csv` and `.fits_by_poll.csv`: fitted s_a and RMSE of each model, per placement and kernel,
  and per poll period.
- `waitmodel_sweep1.png/.pdf`: loss / W against the measured d, with the lines of P1 and P2. Dotted lines are the
  waiter's CPU share during the overlap.
- `waitmodel_pdc.csv`: the PDC sweep.
- Raw data: `sweep/` (waitloop output plus bind.csv; every rank's threads ran on the intended CPUs) and `pdc/`.
- Scripts: `analyze.py` and `pdc_table.py`.

**Is s_a constant in d? Only off the main core.**

| placement | DGEMM | STREAM |
|---|---|---|
| reserved core | wait costs nothing: L ≤ 0.001 for every d (s_a = 0) | the same: s_a = 0 |
| SMT sibling | linear in d, **s_a = 0.21** (P1 RMSE 0.013, P3 0.011) | wait costs nothing (s_a = 0) |
| shared core | **not linear**: L = the waiter's CPU share (RMSE 0.017), i.e. ≈ min(d, 0.5) (P2 RMSE 0.036); P1 RMSE 0.12 | no model fits (RMSE 0.12–0.2); L is below the CPU share and not monotonic in d |

**Shared core, DGEMM.**
- The compute loses whatever CPU time the waiter actually gets: for d up to about 0.5 that is all of d·W, so s_a ≈ 1.
- A spinning waiter (d = 1) or a d = 0.71 poll gets only half the core under CFS, so L stays at 0.47–0.50.
- So with W in the model, s_a falls from about 1 to 0.5 as d goes from 0.5 to 1. The waiter's measured CPU share
  during the overlap predicts the loss to within 0.02·W.
- Loops of 100 µs cost more than 1 ms loops at the same d. With d = 0 (sleep only) they still cost 0.06·W, against
  0.008·W for 1 ms. The cost comes from the wakeups (about 16k per 2.5 s), and the CPU share shows it too (0.035).
- The block wait costs nothing (L = 0.000).

**Shared core, STREAM.**
- The loss is much smaller than the CPU the waiter takes: at d = 0.47 it is 0.32–0.35·W, and spinning or d = 0.71 at 1 ms
  costs only 0.08–0.12·W.
- 32 STREAM ranks saturate the node's memory bandwidth. A rank that keeps only half of its core still gets about
  the same bandwidth, so steady sharing costs little. Duty-cycled sharing at d ≈ 0.5 costs more.
- So for a memory-bound kernel the loss is not a function of d alone.

**The active part A** (a memcpy of about 0.47 s CPU) also depends on the placement. As compute slowdown:

| placement | DGEMM | STREAM |
|---|---|---|
| shared | 0.44 s | 0.68 s |
| SMT | 0.28 s | 1.24 s |
| reserved | 0.06 s | 0.22 s |

- A memcpy on the sibling hyperthread hurts STREAM more than one on its own core.
- On a reserved core it still costs STREAM memory bandwidth.

**PDC (real waits; shared core: client progress thread and servers on the ranks' cores, 2:1).**
`waitmodel_pdc.csv`; loss = compute with I/O in flight minus compute alone, per step. Thread CPU is the progress
thread's CPU time during compute, per rank and step.

| client loop (timeout ms, sleep µs) | DGEMM loss | progress-thread CPU | STREAM loss | progress-thread CPU |
|---|---|---|---|---|
| sync PDC (servers only) | 2.37 s | 0 | 0.26 s | 0 |
| 0, 0 (spin) | 13.57 s (2.0x) | 13.50 s | 5.03 s | 11.67 s |
| 0, 10 | 5.47 s | 2.30 s | 1.74 s | 2.49 s |
| 0, 100 | 3.61 s | 0.92 s | 0.94 s | 1.15 s |
| 0, 1000 (the setting of all main runs) | 2.46 s | 0.14 s | 0.30 s | 0.19 s |
| 100, 0 | 13.59 s | 13.51 s | 5.56 s | 11.98 s |
| 100, 1000 (upstream PDC) | 13.61 s | 13.50 s | 3.87 s | 10.94 s |

- The progress thread runs for the whole compute phase, not just while a transfer is in flight. With a 100 ms
  `HG_Progress` timeout it spins all the time (Mercury busy-polls the cxi provider). So the upstream loop doubles
  DGEMM's compute on a shared core.
- For DGEMM, the loss beyond sync PDC tracks the thread's CPU time: +11.2 s for 13.5 s, +3.1 s for 2.3 s,
  +1.2 s for 0.9 s, +0.1 s for 0.14 s. The short sleeps cost more than their CPU time (many wakeups: 250k involuntary
  context switches per rank at 10 µs).
- STREAM again loses much less than the thread's CPU time (5 s for 11.7 s).
- The 0 ms / 1000 µs loop of the main runs costs at most about 0.1 s over sync PDC.

**Cost so far:** sweep 4.6, PDC 0.9, smoke test 0.06 node-h, about 5.6 node-h in all. The follow-up job is
63706683 (4 nodes, about 3 node-h).

## Results: follow-up job (63706683, 4 nodes x 58 min = 3.9 node-h; started 22:05Z, P4 was committed at 20:27Z)

**Files and setup**
- Data: `waitmodel_follow.csv`, `.fits.csv`, `.fits_by_poll.csv`, `.png/.pdf`; raw output in `follow/`.
- Node environment (`follow/kernel_sched.txt`): kernel 6.4.0 (Cray Shasta, CFS, not EEVDF), `sched_latency_ns`
  24 ms, `sched_min_granularity_ns` 3 ms, `sched_wakeup_granularity_ns` 4 ms. Timer slack is 50 µs, so the 20 µs
  polls ran at a measured d of 0.17–0.24 instead of the requested 0.3–0.7. `/sys/kernel/debug/sched` is not
  readable.

**Which prediction fits** (RMSE of L = loss / W per poll length; full table in `.fits_by_poll.csv`):

| placement, kernel | t_p 20 µs | 200 µs | 2 ms | 10 ms | verdict |
|---|---|---|---|---|---|
| shared, DGEMM | P3 0.040 / CPU 0.043 / P2 0.094 | P2 0.019 / CPU 0.017 | P2 0.006 | P2 0.006 | **P2 (min(d, 0.5)) or the CPU share**. Short 20 µs polls cost more than d: wakeups add about 0.05–0.1·W. |
| SMT, DGEMM | P1 0.024 / P3 0.020 | P1 0.004 / P3 0.001 | P1 0.003 | P1 0.005 | **P1 = P3**, s_a = 0.21 (P3 fit 0.20), the same for every poll length |
| shared, STREAM | P2 0.007 | none (0.12–0.26) | none | none | short polls: L ≈ d. Polls of 2 ms or more cost only 0–0.12·W, below every model |
| SMT, STREAM | 0 | 0 | 0 | 0 | the wait costs nothing (s_a = 0) |

**P4 holds.**
- Spin with `sched_yield` on a shared core costs **L = 0.506·W for DGEMM**, the same as a pure spin (0.508). For
  STREAM it costs 0.085, against 0.126 for a pure spin.
- With only two threads on the CPU, CFS keeps sharing it 50/50: the waiter's CPU share during the overlap is 0.499.
  My expectation (near 0) was wrong.
- This matches the HDF5 async thread taking about half a shared core while it waits inside MPI.
- On SMT, yield costs DGEMM 0.16·W, against 0.20 for a pure spin.

**The pilot's d/(1+d) for 10 ms polls does not appear here.** On a shared core 10 ms polls cost L = d up to d = 0.5:
0.305 at d = 0.30 and 0.405 at d = 0.40, which is P2. They cap at 0.5 above that, like every other poll length.

**Compute-sleep controls** (no waiter; compute minus the time slept):
- DGEMM: sleeping 4 ms after every 5 units (3.8 ms) costs +0.28 s per 4 s step, and after every 20 units +0.09 s.
  That is about 0.2–0.3 ms per interruption, 7% and 2%.
- STREAM: compute gets *faster*, by 0.99 s and 0.32 s per step. When ranks sleep at different times, the others get
  more memory bandwidth.
- So for a bandwidth-bound kernel, being interrupted costs nothing, and it partly explains why waiters cost STREAM
  less than their CPU time.

**Overall answer: s_a is constant in d only when the waiter does not share the compute's hardware thread.**

| placement, kernel | behaviour |
|---|---|
| SMT, DGEMM | s_a = 0.21 |
| SMT, STREAM | s_a = 0 |
| reserved core | s_a = 0 |
| shared core, DGEMM (compute-bound) | the loss is the waiter's actual CPU share, ≈ min(d, 0.5), plus a wakeup cost for polls of 100 µs or less. s_a falls from about 1 at d ≤ 0.5 to 0.5 at d = 1. |
| shared core, STREAM (bandwidth-bound) | the loss is below the CPU share and depends on the poll length, not only on d |

