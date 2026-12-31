# Gap fills for the paper (Perlmutter)

## Memory bandwidth of the kernels alone (`membw/`, job 63707148, 8 nodes x 32 ranks, debug, ~0.5 node-h)

**Setup**
- Each kernel runs alone with no I/O, from `bench/synthetic/waitloop` with `--configs base --active-s 0`, 3 steps of
  20 s. Each rank runs under `perf stat` (`pw.sh`). Binding is the main runs' (shared placement, 4 cores per rank).
- Perlmutter does not let users read the DRAM counters. `perf_event_paranoid` is 2, so the `amd_df` (data fabric)
  events are "not supported" (`probe/events.txt`). I used core events of each rank's own process instead:
  - `l2_pf_miss_l2_l3`: L2 hardware prefetches that miss L3, i.e. go to DRAM;
  - `ls_any_fills_from_sys.mem_io_local`: L1 fills from local DRAM;
  - and their sum as the DRAM read estimate.

**Check against STREAM**
- Triad reads b and c and write-allocates a: 3 x 32 MiB per unit, 1724 units per 19.45 s step. That gives
  **286 GB/s of reads per node**, plus 95 GB/s of writes.
- The counter sum gives 347 GB/s (1.21x) and `l2_pf_miss_l2_l3` alone gives 233 GB/s (0.82x). So the counters
  bracket the true read traffic. Scaling the sum by 286/347 = 0.82 calibrates it to STREAM.

| kernel | DRAM reads, counter sum (GB/s per node) | calibrated to STREAM | total with writes (estimate) | % of peak (409.6 GB/s: 2 x 8 ch DDR4-3200) | IPC |
|---|---|---|---|---|---|
| STREAM triad | 347 | 286 (known) | 381 (known) | 93% | 0.81 |
| Halo (miniGhost 3D7PT, 100³ x 5 vars) | 190 | 157 | ~235 (reads x 1.5, one write per two reads incl. write-allocate) | ~57% (reads alone: 38%) | 1.85 |
| DGEMM (mt-dgemm N = 256) | 0.0 | 0 | ~0 | ~0% | 3.47 |

What this means:
- DGEMM's three 256 x 256 matrices (1.5 MiB per rank, 2 ranks per 32 MiB L3) stay in L3, so it does not touch DRAM.
- Halo uses about half the node's bandwidth.
- STREAM saturates the node's bandwidth.

`mbw_summary.csv` has the numbers. `n8/` holds the logs, bind.csv and the raw `perf stat` output of ranks 0
and 255 (the counts are scaled for multiplexing, 71% coverage).

## GPU busy % (`gpu_busy/`, from the existing 10-step runs; no new job)

**Method**
- In every GPU run the sampler records `nvidia-smi dmon` once a second (`sm` = percent of the interval in which a
  kernel ran) for all 4 GPUs per node.
- `gpu_busy.py` averages it over the whole run, over the compute windows and over the I/O windows of every step.
  The windows are each rank's `t_compute_start/end` and `t_step_end` from `ranks.csv`.
- At 0.5:1 and 0.1:1 the compute windows (0.5–1.6 s) are as short as the 1 s sampling interval. The compute and I/O
  split there is smeared, so only the run average is reliable.

| config | DM, mode | ratio | nodes | run | compute | I/O | steady step (s) |
|---|---|---|---|---|---|---|---|
| T2-0179 | HDF5 sync | 2:1 | 1 | 63% | 95% | 8% | 7.36 |
| T2-0180 | HDF5 async (shared) | 2:1 | 1 | 66% | 96% | 7% | 7.82 |
| T2-0181 | PDC sync | 2:1 | 1 | 74% | 92% | 24% | 5.89 |
| T2-0182 | PDC async (reserved) | 2:1 | 1 | 90% | 99% | – | 5.54 |
| T1-0088 | HDF5 sync | 2:1 | 8 | 64% | 93% | 3% | 9.40 |
| T1-0089 | HDF5 async | 2:1 | 8 | 70% | 96% | 4% | 9.50 |
| T1-0090 | PDC sync | 2:1 | 8 | 80% | 94% | 35% | 7.37 |
| T1-0091 | PDC async | 2:1 | 8 | 94% | 96% | 81% | 7.04 |
| T1-0092/93/94/95 | HDF5 sync / async, PDC sync / async | 0.5:1 | 8 | 30 / 30 / 47 / 70% | | | 3.77 / 4.46 / 2.00 / 1.67 |
| T1-0096/97/98/99 | same | 0.1:1 | 8 | 9 / 7 / 17 / 22% | | | 2.70 / 3.73 / 0.90 / 1.08 |

The GPU kernel keeps the GPU 92–99% busy while it runs. Over the whole run, the GPU is busy for the share of
the step that the I/O does not take:
- PDC async hides the reads and raises GPU busy from 80% (sync) to 94% at 2:1 on 8 nodes.
- HDF5 async barely changes it (64% → 70%), since its steps are no shorter.

## How each background thread waits (from the installed sources in `$PSCRATCH/aio-deps/cpu/src`)

| layer | thread | how it waits | d when idle | d inside I/O |
|---|---|---|---|---|
| HDF5 async VOL 1.x (`vol-async/src/h5_async_vol.c`) | 1 Argobots execution stream per rank | `ABT_sched_create_basic(ABT_SCHED_BASIC_WAIT, ...)` with an `ABT_POOL_FIFO_WAIT` pool. When the pool is empty, the ES blocks in `pthread_cond_timedwait`, waking every 0.1 s (`argobots-1.2/src/sched/basic_wait.c`, `pool/fifo_wait.c`). | ≈ 0 (block) | The ES runs the `H5Dwrite` itself. That includes the Cray MPI-IO collective, whose waits spin in `sched_yield` (`../mpi-trace/`): d ≈ 1 while a collective write waits. |
| HDF5 async VOL, application side | main thread | `H5ESwait` / `async_waitall` polls the pool size with `usleep(sleeptime)`. Before letting a task take the HDF5 global lock, the app thread also checks every `ASYNC_ATTEMPT_CHECK_INTERVAL` with `usleep(600..4000 µs)`, which adapts. | – | short polls with long sleeps |
| ADIOS2 2.12.1 BP5, `AsyncWrite=Guided`, `AggregationType=TwoLevelShm` (our setting) | 1 `std::async` thread per rank (`BP5Writer_TwoLevelShm_Async.cpp`) | Non-aggregators copy blocks into a shared-memory buffer. `MPIShmChain::LockProducerBuffer/LockConsumerBuffer` poll with `sleep_for(10 µs)`. Writers take turns through a token chain (`RecvToken` = blocking MPI receive, a Cray spin with `sched_yield`). The main thread waits at the next step in `m_WriteFuture.get()` (futex). | 0 (the thread exists only during a write) | short 10 µs sleeps plus spinning in the MPI token receive |
| ADIOS2, `AggregationType=EveryoneWrites` (not used) | same | when the app is in a compute block, it sleeps 10 ms between write batches (`BP5Writer_EveryoneWrites_Async.cpp`) | – | – |
| PDC client (`pdc_client_connect.c` + our patch) | progress thread per transfer | `HG_Trigger`, then `HG_Progress(ctx, timeout_ms)`, then `usleep(sleep_us)`, in a loop until the transfer flag is set. Main runs: 0 ms / 1000 µs. Upstream: 100 ms / 1000 µs. With the cxi provider, `HG_Progress` busy-polls for its whole timeout, so the upstream loop is a spin (see `../../perlmutter-waitmodel/`: the progress thread takes 13.5 s of a 13.5 s compute). | 0 / 1000: d ≈ 0.01 (0.14 s CPU per 13.5 s) | the same loop |
| PDC server (our patch, `PDC_SERVER_PROGRESS_*`) | server process | the same structure. Shared and SMT placements use 0 ms / 1000 µs; reserved uses the upstream 200 ms busy loop. | | |

So on a shared core the HDF5 async thread costs nothing while it is idle, since it blocks. While it runs a
collective write it spins inside MPI (`sched_yield`). This explains why the HDF5 background thread took about
half of a shared core in the 10-step runs.

## Per-thread CPU of the data managers (`threads/`, from the existing 10-step runs; no new job)

**Source and method**
- `bench/common/why.py` over the sampler's per-thread schedstat rows (100 ms) for the 8-node DGEMM + VPIC-IO 2:1
  runs (256 MiB per rank), with each rank's compute / I/O windows.
- Thread classes:
  - `async` = the busiest non-main thread of a rank: the Argobots ES, or the BP5 async thread;
  - `helper` = other client threads (BP5 shm/aggregation workers, the PDC client progress thread, MPI/OFI);
  - `pdc_server` = server processes, per client rank.
- The numbers below are CPU seconds per rank per step (sum over the 10 steps / 10). Raw I/O O = the sync step minus
  compute (steady).

| config | DM, placement | raw compute | raw I/O O | async step (steady) | background CPU per step | of which on the rank's compute core |
|---|---|---|---|---|---|---|
| T1-0009-N8 | HDF5, shared | 14.13 | 6.93 | 22.79 | 6.69 (ES) | 6.69 |
| T1-0001 | HDF5, SMT | 14.13 | 6.93 | 17.10 | 10.95 (ES) | 0 |
| T1-0002 | HDF5, reserved | 14.13 | 6.93 | 14.57 | 7.41 (ES) | 0 |
| T1-0011-N8 | ADIOS2, shared | 13.85 | 3.05 | 16.88 | 0.65 (BP5 threads) | 0.65 |
| T1-0003 | ADIOS2, SMT | 13.85 | 3.05 | 14.76 | 0.60 | 0.30 |
| T1-0004 | ADIOS2, reserved | 13.85 | 3.05 | 14.54 | 0.44 | 0.31 |
| T1-0005 | PDC, shared | 13.86 | 1.05 | 17.89 | 0.11 client progress + 0.39 servers | 0.50 |
| T1-0006 | PDC, SMT | 13.86 | 1.05 | 15.56 | 0.10 + 0.50 | – |
| T1-0013-N8 | PDC, reserved (server loop upstream) | 13.86 | 1.05 | 14.90 | 0.06 + 1.86 | – |

For the model:
- **HDF5:** the async ES uses about as much CPU as the whole I/O takes (6.7 s for O = 6.9 s on a shared core). So
  O_a/O ≈ 1: it runs the collective write and spins in MPI's `sched_yield` loop while it waits. On a shared core
  it takes about a third of the core over the compute phase, all of it from the compute CPU.
- **ADIOS2 (BP5 TwoLevelShm):** its threads use 0.4–0.65 s per step, O_a/O ≈ 0.15–0.2. Most of the copy cost is
  on the main thread at `EndStep` (main CPU in the I/O phase).
- **PDC client progress thread at 0 ms / 1000 µs:** about 0.1 s per step, i.e. d ≈ 0.01. The servers cost
  0.4–0.5 s per rank per step when their loop also sleeps (shared, SMT), and 1.9 s with the upstream busy loop
  (reserved placement, on idle cores).
- `*.why_node.csv` has the node-level counters per phase.
