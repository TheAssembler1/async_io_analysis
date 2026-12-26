# Two checks for the paper review (Tuolumne, Dec 26 2026)

## 1. ADIOS2: inflation against background CPU time, rank by rank (existing runs)

DGEMM + VPIC-IO, ADIOS2 async, shared core, 16 nodes, 2:1. Means over steps 2 to 9, from the per-rank CSVs.
`adios2_rank_inflation.csv` has every rank. A rank's own baseline is its step-1 compute, which runs before any write.

| | 64 ranks/node (T2-0240) | 8 ranks/node (T2-0228) |
|---|---|---|
| Table ratio: (max compute - max compute alone) / max background CPU | 0.44 | 0.84 |
| Slowest rank: own baseline, compute, background CPU | r320: 21.92, 24.42, 2.47 s | r112: 31.79, 34.28, 2.41 s |
| Slowest rank: inflation / background CPU | 2.49 / 2.47 = 1.01 | 2.49 / 2.41 = 1.03 |
| Rank with the most background CPU: own baseline, compute, background CPU | r608: 21.07, 24.16, 3.00 s | r20: 31.15, 34.15, 2.93 s |
| The same rank: inflation / background CPU | 3.08 / 3.00 = 1.03 | 3.00 / 2.93 = 1.02 |
| The 64 ranks with over 1 s of background CPU: ratio, min to max | 1.01 to 1.04 | 0.99 to 1.05 |

**Measured.** On the ranks that do the writing, compute grows by their own background CPU time at both rank counts. The table ratios are
low because their three maxima come from different ranks. At 64 ranks per node, compute alone (23.10 s) comes from a slow rank on one
node: rank 323 on tuolumne1362 takes 23.09 s in step 1, against a median of 21.09 s over all ranks. That rank is not the one the write
slows most. In the sync run the slowest rank takes 21.15 s.

**Not explained.** At 64 ranks per node the other 960 ranks grow by 0.53 s on average with 0.26 s of background CPU, about twice as
much. At 8 ranks per node the other ranks are at 0.62 against 0.60 s. Why some ranks on tuolumne1362 were slow before any I/O is unknown.

## 2. Flux's default binding at 32 ranks per node (one 1-node test, job f3tFKS4mHHBV)

`bindtest.flux` is the job and `bindtest.out` its output. Tuolumne leaves 84 of 96 cores to jobs. LC's mpibind is on by default.

| Command | Cores per rank |
|---|---|
| `flux run -N1 -n32 --exclusive` (what LLNL recommends) | 2 or 3: 20 ranks get 3 cores, 12 get 2 |
| the same with `--cores-per-task=2` | the same |
| `flux run -N1 -n32`, not exclusive | 1 to 2: 16 ranks get one hardware thread each, on 7 cores; 11 get one core, 5 get two |
| `flux run -N1 -n32 --cores-per-task=2`, not exclusive | 1 to 3 |

One hardware thread per core is used in each case except the third.

**Where HDF5's background thread lands (measured, DGEMM + VPIC-IO, 256 MiB, 2:1, 5 steps, exclusive).** On all 32 ranks the main
thread stays on the first core of the rank's set and the background thread on the second, a different core. DGEMM compute is
16.98 s async against 16.97 s alone, although the background thread uses up to 9.1 s of CPU per step. On a shared core the same case
takes 24.2 s (`../tuolumne-scale`, 1 node).

So with the recommended launch, the shared core is not what a user gets by default on Tuolumne. A user would get it by pinning each
rank to one core, or could get it from a launch without `--exclusive`, where many ranks have a single core or hardware thread. The
background thread was not tested in that second case. This is one run on one node, with HDF5 only.
