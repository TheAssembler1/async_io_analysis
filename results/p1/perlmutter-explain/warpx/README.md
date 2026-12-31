# Why is WarpX async slower than sync on Perlmutter GPU nodes?

**Question.** WarpX on Perlmutter (4 ranks/node, 1 per A100, 2032 MiB/rank per output, 10 outputs,
10 PIC steps between outputs). The async runs are slower than sync in the steady output steps (2-9).
HDF5 (vol-async v1.9 + Argobots, `ENABLE_WRITE_MEMCPY=ON`) runs at 0.66 to 0.52 of sync speed, and
ADIOS2 (BP5 `AsyncWrite=Guided`) at 0.97 to 0.84. Final drains: HDF5 11 to 36 s, ADIOS2 about 2.4 s.
Placement in every async run is "Shared core". No reserved or SMT WarpX runs exist.

**Short answer.** The cause is something else, not (a) or (b) as stated. Each rank is pinned to
**one hardware thread**, and both the main thread and the async writer thread run on it. Both
threads want that CPU almost all the time, so the kernel time-slices them. The "background" write
is therefore serialized with the compute phase instead of overlapping it. On top of that, WarpX's
compute between outputs is 5 to 17 times shorter than the write, so even perfect overlap could
gain at most 6 to 26 %. Any async overhead turns that into a loss.

Files: `warpx_steady.csv` (per-step split from the exported steps CSVs, made by `warpx_steady.py`)
and `warpx_threads.csv` (per-thread scheduler data from the Perlmutter sampler files, made by
`warpx_threads.py`, which reads `$PSCRATCH/aio_p1/s10/results/<cfg>.node*.{threads.csv,samples.csv.gz,gpu.csv}`).

## Evidence

Steady output step (mean of steps 2-9), in s per output interval, from
`results/p1/perlmutter-10step/runs/<cfg>.steps.csv` (32 nodes: `perlmutter-32node/runs`):

| DM | nodes | sync: compute / write / step | async: compute / issue / wait / step | speedup | best possible speedup* |
|---|---|---|---|---|---|
| HDF5 | 1 | 0.67 / 7.57 / 8.33 (T3-0035) | 1.59 / 0.77 / 10.06 / 12.55 (T3-0036) | 0.66 | 1.09 |
| HDF5 | 2 | 0.74 / 15.95 / 16.80 | 3.66 / 0.82 / 20.96 / 25.65 | 0.65 | 1.05 |
| HDF5 | 8 | 0.96 / 15.56 / 16.63 | 4.12 / 0.99 / 24.54 / 29.85 | 0.56 | 1.06 |
| HDF5 | 16 | 1.03 / 16.22 / 17.35 | 4.16 / 1.02 / 26.96 / 32.34 | 0.54 | 1.06 |
| HDF5 | 32 | 1.07 / 17.83 / 19.00 | 3.91 / 1.08 / 31.25 / 36.45 | 0.52 | 1.06 |
| ADIOS2 | 1 | 0.67 / 3.15 / 4.17 (T3-0033) | 1.90 / 0.68 / 1.34 / 4.29 (T3-0034) | 0.97 | 1.19 |
| ADIOS2 | 8 | 0.96 / 3.28 / 4.60 | 3.23 / 0.69 / 0.67 / 5.01 | 0.92 | 1.26 |
| ADIOS2 | 16 | 1.02 / 3.56 / 4.94 | 4.07 / 0.77 / 0.10 / 5.37 | 0.92 | 1.26 |
| ADIOS2 | 32 | 1.05 / 3.26 / 4.66 | 4.07 / 0.79 / 0.05 / 5.28 | 0.88 | 1.29 |

\*Best possible speedup = sync step / (sync step − sync compute), which assumes all compute is
hidden behind the write. "datamove" (device filter + D2H) is 0.09 to 0.43 s and is included in
step but not shown.

Scheduler and GPU data per rank, averaged over ranks and nodes (`warpx_threads.csv`):

| | HDF5 1n sync / async | HDF5 16n sync / async | ADIOS2 1n sync / async | ADIOS2 16n sync / async |
|---|---|---|---|---|
| CPUs the rank may use (main and async thread) | 1 (`bind.csv`: mask = main_cpu = async_cpu) | 1 | 1 | 1 |
| main thread runnable, share of wall | 0.98 / 0.68 | 0.98 / 0.67 | 0.96 / 0.87 | 0.96 / 0.92 |
| main thread CPU-s | 83.8 / 45.7 | 174.2 / 117.7 | 41.5 / 20.8 | 49.5 / 35.8 |
| writer thread(s) CPU-s | – / 80.8 (1 ES) | – / 216.9 | – / 22.1 (10 threads) | – / 21.2 |
| (main + writer CPU) / wall | 0.95 / **0.97** | 0.97 / **0.99** | 0.94 / **0.93** | 0.94 / **0.93** |
| main thread run-queue delay, s | 2.2 / **39.7** | 2.5 / **111.6** | 1.2 / 8.7 | 1.2 / 20.6 |
| writer CPU per output, s (sync: write wall time) | 7.57 / 8.1 | 16.2 / 21.7 | 3.15 / 2.2 (+0.68 issue on main) | 3.56 / 2.1 |
| background write wall time per output, s | – / 10.9 | – / 30.7 | – / 3.7 (thread lifetime) | – / 4.7 |
| writer's share of the CPU during its write | – / 0.67 | – / 0.66 | – / 0.59 | – / 0.46 |
| involuntary context switches, main (1n) | 31 k / **1.37 M** | | 16 k / 6.6 k | |
| GPU busy, SM-s per GPU (`gpu.csv`, about 1 s sampling) | 5.1 / 5.0 | 4.9 / 4.5 | 5.6 / 6.1 | 5.4 / 5.7 |

## Findings

1. **MEASURED: the async thread shares a single hardware thread with the main thread.** In
   `runs/T3-0036.bind.csv` and `env.json` `binding`, every rank has `mask = main_cpu = async_cpu`
   (CPUs 0, 16, 32 and 48), `AIO_RANK_CORES=1` and `ABT_SET_AFFINITY={0},{0}`. In the async runs,
   main CPU plus writer CPU adds up to 93 to 99 % of wall time. The core is saturated, so the run
   takes about as long as the sum of the two threads' CPU demands. 60 of the node's 64 cores are idle.
2. **MEASURED: the main thread wants the CPU almost all the time, even though WarpX computes on
   the GPU.** In sync runs it is runnable 96 to 98 % of wall time, including the write phases. It
   also takes 31 to 35 % of the CPU during HDF5 async write episodes, and most of an episode is
   spent in `H5ESwait`. INFERRED: this comes from CUDA/AMReX stream-sync spinning, MPI progress
   polling, and polling or yielding in the vol-async/Argobots wait. The 1.37 M involuntary context
   switches (44× sync) point to two runnable threads ping-ponging on one CPU. The exact spin site
   is not measured.
3. **MEASURED: what looks like "compute inflation" happens on the CPU, not the GPU.** Compute per
   interval goes from 0.67 s to 1.6–1.9 s at 1 node and from 1.0 s to 4.1 s at 16 nodes. Total GPU
   SM-busy time stays the same (5.1 vs 5.0 s for HDF5, 5.6 vs 6.1 s for ADIOS2). Main-thread
   run-queue delay goes from about 2 s to 40–112 s. INFERRED: the GPU sits idle while the
   kernel-launching thread waits for its CPU. Inflation grows with node count because every PIC
   step ends in collectives, so the slowest of 4N time-sliced ranks sets the pace. GPU-to-host
   staging is ruled out as a main cause (MEASURED): datamove is 0.09 → 0.13–0.21 s for HDF5 and
   0.35 → 0.37–0.43 s for ADIOS2. Pinned memory was not measured, but it cannot account for seconds.
4. **MEASURED: the HDF5 background write is slower than the sync write, and the reason is CPU
   share, not storage.** It needs about as much CPU as the sync write (8.1 vs 7.6 CPU-s per output
   at 1 node), mostly kernel time (stime 55 s in both runs). But it gets only about 67 % of the CPU,
   so it takes 10.9 s of wall time instead of 7.6 s. At 2 to 32 nodes the writer's CPU demand grows
   to 16–22 s per output against a sync write of 16–18 s. INFERRED: the writes are collective
   (`romio_cb_write=enable`), so when any rank's writer is descheduled, every other rank spins
   longer. That would explain why the HDF5 result worsens with scale (0.66 → 0.52) and why the
   final drain grows (11 → 36 s). The drain is simply the last output's write, slowed down the
   same way.
5. **MEASURED: there is a per-output issue cost.** HDF5 issue takes 0.77–1.08 s and ADIOS2 issue
   0.68–0.79 s, all on the main thread. INFERRED: this is the copy of the 2 GiB buffer:
   `ENABLE_WRITE_MEMCPY=ON` (`bench/deps/build_deps.sh`) for HDF5, the BP5 "buffer" flush target
   for ADIOS2. A 2 GiB copy at about 2.6 GiB/s on one core matches. On its own this would cost
   about 9 % (HDF5) and 15 % (ADIOS2) of the sync step.
6. **MEASURED: the workload has almost nothing to hide the write behind.** Compute between outputs
   is 0.67–1.07 s, against a sync write of 3.2–3.6 s (ADIOS2) or 7.6–17.8 s (HDF5). Even with a free
   core, the best async can do here is 1.06–1.29×. ADIOS2 shows the same core-sharing effect as
   HDF5: its writer threads live 3.7–4.7 s against a 3.2–3.6 s sync write. They only come close
   to break-even because their write is short.
7. Wait-before-write semantics are as designed (MEASURED from the steps CSVs and the
   `common_tinyprofiler.py` definitions). The HDF5 wait sits in `Init::CloseSeries` at the next
   output, and the ADIOS2 wait in `BeginStep`. Neither wait comes earlier than needed.

## Conclusion

Of the three hypotheses:

- (a) Background CPU on the shared core: **yes**, and it is the dominant factor. Specifically, a
  single hardware thread shared with a main thread that never yields it. GPU staging and pinned
  memory: **no** (MEASURED, small).
- (b) The I/O itself slowing: **yes for HDF5, but only as a consequence of (a)**. The writer gets
  about 2/3 of a core and, INFERRED, collective writes amplify that across nodes. There is no
  evidence of a slower storage path.
- (c) Other: the 2 GiB issue copy (about 0.7–1 s per output, INFERRED as the cause) and a
  compute:I/O ratio of roughly 1:5 to 1:17, which caps any gain at 6–29 % (MEASURED).

Still open (unknown): where exactly the main thread spins (CUDA sync, MPI, or the vol-async wait
loop), and whether the multi-node growth of HDF5 writer CPU really comes from collective-I/O
stragglers.

## One test to settle it (submitted under the explain brief; see wtest/ when done)

Run WarpX HDF5 async at 1 node with `AIO_PLACEMENT=reserved` (the Argobots ES gets its own idle
core, `AIO_GROUP_CORES` ≥ 2) and with `AIO_PLACEMENT=shared`, plus a sync baseline, all with the
sampler on. Add ADIOS2 async reserved in the same job. If reserved removes the compute inflation
(about 1.6 → 0.7 s) and brings the background write to about 7.6 s, the cause is confirmed. The
step should then be about max(0.7, 7.6) + 0.8 issue ≈ 8.4 s, roughly break-even with sync. A
2-node reserved HDF5 run in the same job would test the collective-straggler part. Cost: each
1-node run takes 1.5–2.5 min (`job_wall_s` 68–151 s). Four 1-node runs plus one 2-node run fit
in one 2-node job of about 20 min, about 0.7 GPU-node-hours.
