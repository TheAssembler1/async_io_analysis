# Tuolumne: why the unexplained results look the way they do

Everything below is taken from the existing 10-step runs: run 1 (`../tuolumne-10step`), and runs 2 and 3
(`../tuolumne-10step-r2`, `-r3`) where those exist. Steady steps 2 to 9 only.
Files:
- `decomp_r{1,2,3}.csv`: one row per config, made by `decomp.py`. Columns: step, slowest-rank compute,
  compute alone (no I/O, measured in the same launch before I/O opens), inflation = compute - alone,
  issue, wait, background-thread CPU (process CPU minus main-thread CPU), and halo MPI time.
- `reads_16n.csv`: the 16-node read workloads.
- `strong16_inflation.csv`: the 16-node strong-scaling configs.

Each item is labelled **measured** (read off the tables), **inferred** (an explanation consistent with the
measurements but not tested directly) or **unknown**. The small reruns listed at the end are queued.
Original runs are kept; new values will be reported next to them.

## 1. Async reads at 16 nodes: DGEMM / STREAM + BD-CATS-IO, 12 to 27% (HDF5) and 40 to 56% (PDC)

**Measured.**
- At 2:1 the sync step is compute + read, and the read is about half the compute. So sync step / raw
  compute is about 1.5 for HDF5, which is the best any overlap can do (`bound_sync_over_raw_compute`).
- **HDF5, async on a shared core.** The read is fully hidden: exposed I/O is 0.00 s in every row.
  But compute grows by the background thread's CPU time. For DGEMM, inflation equals the background
  CPU within 0.1 s at every rank count (for example 7.74 vs 7.62 s at 1 rank per node, and 3.72 vs
  3.65 s at 32). The speedup is what is left after that: 1.09 to 1.17.
- **PDC, async on a reserved core.** There is no inflation (0.0 to 0.45 s) and the background CPU
  is 0.1 to 0.4 s. What remains is 1.2 to 3.4 s of read wait that is not hidden.
- **Why PDC is above 1.5.** PDC's sync read is slower than HDF5's in the same conditions: 7.5 s
  against 5.6 s at 32 ranks per node, and 11.3 against 5.9 s at 64. So its upper bound is higher,
  1.67 to 2.15. The 1.40 to 1.83 speedups use 72 to 85% of that headroom. PDC's async step is also
  shorter in absolute terms than HDF5's async step (13.4 against 15.0 s for DGEMM at 32 ranks per node).
- **STREAM HDF5 at 32 and 64 ranks per node (1.27 and 1.38).** Inflation there is less than the
  background CPU (2.05 vs 3.73 s and 0.88 vs 3.91 s). Item 2 explains why.

**Inferred.**
- The read speedups are what hiding a read worth one third of the step should give. HDF5 gives back
  part of the gain because its background thread takes CPU from the compute on a shared core. PDC's
  larger numbers come partly from its slower sync baseline, not only from better overlap.

**Unknown.**
- STREAM's compute alone is about 21% lower in the PDC configs at 32 and 64 ranks per node
  (9.1 against 11.5 s) but equal at 16 or fewer, and DGEMM is equal everywhere. It doesn't change
  the speedups, because each one is against its own sync run with the same placement.

**Repeat queued.** DGEMM and STREAM at 32 ranks per node, HDF5 and PDC, sync and async, 16 nodes,
one repeat (8 configs). These were single runs.

## 2. Compute-inflation outliers in 16-node strong scaling

**Measured.**
- **Halo, 4 ranks per node, ADIOS2.** Measured against the sync run's compute (async 43.6 against
  sync 32.8 s, background CPU 2.48 s), the excess is 10.8 s, or 4.4 times the background CPU (4.1 and
  4.3 in runs 2 and 3). Measured against the async run's own compute-alone (39.2 s), it is 4.4 s, or
  1.77 times, the same 1.7 to 1.8 that Halo shows at every other rank count and in every run.
- The gap is in the compute-alone time itself, before any I/O opens. The async ADIOS2 launch's
  compute-alone is longer than the sync ADIOS2 launch's at 1, 2, 4 and 8 ranks per node in all three
  runs, 12 of 12 cases, by 1 to 6.4 s. All of the extra is halo MPI time while alone (10.7 against 4.4 s
  at 4 ranks per node). The background CPU while alone is zero, and the launch line, binding, rank
  placement and environment are identical apart from the mode.
- At 1 to 8 ranks per node, Halo's compute-alone also varies by up to 8 s between configs of one job
  (HDF5 sync at 1 rank per node: 45.8, 48.3 and 48.1 s, against about 40 s for its neighbors). Again,
  all of it is MPI time.
- The low ADIOS2 speedup there (0.83 to 0.85 in the three runs) is that baseline gap plus the 1.77
  amplification.
- **STREAM, ADIOS2 strong scaling.** Measured against own compute-alone, inflation / background CPU is
  0.93 to 1.03 at 1 to 8 ranks per node, 0.79 at 16 and 0.15 at 64. HDF5 is 0.95 to 1.02, then 0.41 at 64.
  - Node memory bandwidth in the alone runs grows linearly up to 16 ranks per node (39, 77, 153, 300,
    580 GB/s) and then levels off (700 at 32, 840 at 64).
  - The 8-ranks-per-node point that sits far above the line (3.0 times) is again a compute-alone gap:
    40.4 in the async launch against 35.3 s in the sync launch.
- **DGEMM, ADIOS2 at 64 ranks per node.** The ratio is 0.44 (1.32 s inflation, 3.00 s background CPU).
  DGEMM HDF5 is 1.03 there.

**Inferred.**
- Inflation should be measured against each launch's own compute-alone, not against the sync run's
  compute. Doing that puts the Halo points back on 1.7 to 1.8 and the low-rank STREAM points on 1.0.
- STREAM below the line at 32 and 64 ranks per node: once the node's memory bandwidth is saturated, a
  rank that loses CPU time to the background thread doesn't lower the node's throughput, because the
  other ranks take up the bandwidth. So the step grows less than the CPU taken. This fits the
  bandwidth levelling off at exactly the rank counts where the ratio drops, but it isn't tested directly.

**Unknown.**
- Why the ADIOS2-async launch's compute-alone is consistently slower at low rank counts, when nothing
  ADIOS2-specific has run yet.
- Why DGEMM ADIOS2 at 64 ranks per node is at 0.44.

**Test queued.** Halo 4 ranks per node, ADIOS2, 16 nodes, in the order async, sync, sync, async. If
the async launches stay slower while alone in both positions, it is something the mode does at start.
If the slowdown follows position in the job, it is an order effect.

## 3. GPU kernel + DLIO at 8 nodes: the three runs disagree

**Measured.** This workload writes a checkpoint every second step, and the steps without one also
read input. Split by step type (seconds; kernel time is steady at 0.43 to 0.46, 1.97 to 2.11 and
8.6 to 9.2 s):

| Config | Run | Sync, checkpoint step | Sync, other step | Async, checkpoint step | Async, other step | Speedup |
|---|---|---|---|---|---|---|
| HDF5 0.1:1 | 1 | 8.93 | 1.85 | 11.92 | 0.53 | 0.87 |
| | 2 | **14.37** | **6.44** | 13.53 | 0.55 | 1.48 |
| | 3 | 9.03 | 1.67 | 12.05 | 0.52 | 0.85 |
| PDC 0.5:1 | 1 | 7.63 | **5.33** | 4.44 | 3.60 | 1.65 |
| | 2 | 6.91 | 3.75 | **6.40** | 4.05 | 1.03 |
| | 3 | 6.52 | 3.76 | 3.54 | 3.74 | 1.44 |

In each case, one side's I/O time moved by 40 to 250% in one run while the kernel time didn't change.
- HDF5 0.1:1: the sync run in run 2. Its steps without a checkpoint went from 1.7 to 6.4 s.
- PDC 0.5:1: the async run in run 2, where the drain wait was 2.50 s against 0.83 to 1.25. Also the
  sync run in run 1.

**Inferred.**
- The steps last 0.5 to 14 s and are mostly I/O, so each single launch is exposed to whatever the
  shared Lustre file system is doing at that moment.
- The sync and async launches run minutes apart, so the ratio picks up those swings. At 2:1 the
  three runs agree within 6%.

**Rerun queued.** Sync and async are interleaved three times each (S A A S S A) in one job, for
HDF5 and PDC at 0.1:1 and 0.5:1. That gives a pairwise speedup for each of the three pairs.

## 4. Other rows that move between runs

| Row | Run 1 | Run 2 | Run 3 | What moves |
|---|---|---|---|---|
| Halo 16 nodes, HDF5 0.1:1, shared core | 1.13 | 1.02 | 0.78 | Sync write time: 15.6, 14.0, 10.6 s. Async step is steady at 14.8 to 15.0 s. |
| Halo 16 nodes, PDC strong scaling, 1 rank per node | 1.14 | 1.33 | 1.35 | Sync compute-alone (Halo MPI time): 40.7, 44.9, 47.4 s. Async is 45.8 to 49.7 s. |
| STREAM 8 nodes, HDF5 2:1, reserved core and SMT sibling | 1.17 / 1.45 | 1.39 / 1.43 | 1.43 / 1.16 | Sync is steady at 28.8 to 30.1 s. In the two slow async runs the write wait rose to 17.2 and 12.3 s (against 6.7 to 13.4). |

**Measured.** In each case one side moves and the other is steady. The cause is either the file
system's speed during the run or Halo's MPI time at low rank counts, not the async method.

**Rerun queued.** Halo 16 nodes, HDF5 0.1:1, interleaved S A A S.

## Reruns (finished Dec 23, 40 configs, 0 failures)
| Job | Nodes | Configs | Purpose |
|---|---|---|---|
| gpu_hdf5 | 8 | 12 | GPU + DLIO HDF5 0.1:1 and 0.5:1, S A A S S A |
| gpu_pdc | 8 | 12 | the same with PDC |
| halo4_adios2 | 16 | 4 | Halo 4 ranks per node ADIOS2, order A S S A |
| reads_dgemm, reads_stream | 16 | 8 | one repeat of the 32-ranks-per-node read pairs |
| halo01_n16 | 16 | 4 | Halo 16 nodes HDF5 0.1:1, S A A S |

### Results, old and new

Steady-step speedup. The originals are kept; tables of the reruns are in `reruns/` (IDs `<base ID>-X<n>`).
The reruns use `code-scale`, which adds the separate Allreduce timer to the 10-step code.

| Point | Runs 1, 2, 3 | Rerun pairs |
|---|---|---|
| GPU + DLIO, 8 nodes, HDF5 0.1:1 | 0.87, 1.48, 0.85 | 0.87, 0.91, 0.88 |
| GPU + DLIO, 8 nodes, HDF5 0.5:1 | 1.01, 0.96, 0.95 | 0.97, 0.96, 0.94 |
| GPU + DLIO, 8 nodes, PDC 0.1:1 | 1.42, 1.49, 1.49 | 1.41, 1.44, 1.44 |
| GPU + DLIO, 8 nodes, PDC 0.5:1 | 1.65, 1.03, 1.44 | 1.41, 1.47, 1.74 |
| Halo, 16 nodes, HDF5 0.1:1 | 1.13, 1.02, 0.78 | 0.82, 0.82 |
| Halo, 16 nodes, 4 ranks per node, ADIOS2 2:1 | 0.83, 0.84, 0.84 | 1.03, 1.00 |
| DGEMM + BD-CATS-IO, 16 nodes, HDF5 | 1.12 | 1.13 |
| DGEMM + BD-CATS-IO, 16 nodes, PDC | 1.40 | 1.35 |
| STREAM + BD-CATS-IO, 16 nodes, HDF5 | 1.27 | 1.33 |
| STREAM + BD-CATS-IO, 16 nodes, PDC | 1.56 | 1.47 |

- **GPU + DLIO, measured.** Five of the six HDF5 0.1:1 pairs give 0.85 to 0.91, so the 1.48 in run 2 comes from its slow
  sync run. PDC at 0.5:1 still varies: the third rerun pair has a slow sync run (6.27 s against 5.12 and 5.26 s), while the
  async step is 3.58 to 3.63 s in all three.
- **Halo HDF5 0.1:1, measured.** Both pairs give a slowdown, near run 3.
- **Halo 4 ranks per node, ADIOS2, measured.** The slowdown did not repeat. In the order async, sync, sync, async, the
  compute-alone times are 36.7, 36.0, 36.6 and 35.3 s. The original runs had about 32 to 33 s for sync and 38 to 39 s for
  async. The gap follows neither the async mode nor the position in this job.
  **Unknown:** why the three original jobs all showed it. The rerun differs from them in job order, allocation and the
  added timer, and this test does not separate those.
- **Async reads, measured.** All four speedups repeat within 0.09.
