# Halo + VPIC-IO, HDF5 shared core: does exchange time follow delays on neighboring ranks?

Short answer: no. The growth in "halo_mpi_s" with async HDF5 on a shared core is almost all in the
grid-sum MPI_Allreduce that miniGhost runs after every variable's stencil, not in the face exchange
with the six neighbors. A delay on any rank holds up every rank at the next Allreduce, so the cost is
global, and no neighbor-specific signal shows up.

## 1. Existing per-rank logs, 8 nodes (256 ranks, PE grid 8x8x4), 10 steps, two runs
Source: <config>.ranks.csv of T1-0157-N8/T1-0158-N8 (2:1), T1-0163/0164 (0.5:1), T1-0169/0170 (0.1:1),
from results/p1/tuolumne-10step and -r2. Steady steps 2 to 9 only. Tables: summary.csv, nb2.csv,
halo_ranks_neighbors.csv.gz (step x rank with the max neighbor load).

| 2:1, shared core | stencil s | halo_mpi_s | bg thread CPU s |
|---|---|---|---|
| sync, run 1 / 2 | 18.10 / 18.11 | 3.20 / 3.77 | 0 |
| async, run 1 / 2 | 18.33 / 18.16 | 14.03 / 14.36 | 6.07 / 5.65 |

- Stencil time grows about 1 percent; all of the growth is in halo_mpi_s.
- Per step, mean halo_mpi_s tracks mean background CPU (r = 0.97 to 1.00).
- Per rank, after removing the rank's own background CPU, the leftover exchange time correlates with
  the mean background CPU of its six neighbors at r = 0.001 to 0.009, the same as with randomly chosen
  ranks (0.002 to 0.009) or with the other ranks on its node.
- In sync runs stencil + halo_mpi_s is the same on every rank (r = -1.00), which is the signature of a
  global collective inside the timed region.

## 2. Diagnostic run with the face exchange timed alone, 2 nodes (64 ranks, 4x4x4)
Configs T2-0285 (sync) and T2-0286 (async), HDF5, shared core, 2:1, 10 steps, run on the debug queue
(job of 14 minutes on 2 nodes, about 0.5 node-hours) with code-diag = the main code plus the timer in
split-n2/minighost_split_timer.patch. Files: split-n2/T2-028[56].ranks.csv (split timer) and
*.r1.ranks.csv (the same configs from the main run, unsplit). Steady steps only.

| 2 nodes, 2:1 | face exchange s | Allreduce s | stencil s | bg CPU s | compute s |
|---|---|---|---|---|---|
| sync | 0.32 | 2.4 | 16.1 | 0 | 18.9 |
| async | 0.56 | 13.5 | 16.3 | 7.07 | 30.3 |

(Allreduce = halo_stencil_s of the split run minus the stencil time of the unsplit main runs.)
- Of the 11.4 s growth, 0.24 s is in the face exchange and about 11.1 s in the Allreduce.
- Growth / background CPU = 1.6, the same factor as at 8 nodes.
- Face exchange per rank and step vs the max background CPU of its neighbors: r = 0.11, the same as for
  random ranks (0.11); vs its own: 0.02.

Reading: on a shared core the async VOL thread runs whenever the main thread waits in MPI; each of the
many Allreduces per step then waits for the last rank to get its core back, so every rank pays for the
worst rank in each round, which is why the cost is 1.3 to 2 times the background CPU.
