# EP (NPB embarrassingly parallel) at 8 nodes x 32 ppn: second compute-bound kernel

The advisor asked for a second compute-bound workload to confirm the DGEMM result. EP (`src/kernels/npb_ep.c`, written
from the NPB spec; 1-node check in `../../perlmutter-explain/ep/`) uses almost no memory bandwidth (IPC 0.72,
0.08 LLC misses per kinst, 0.3 GB/s per node vs DGEMM 7.3 per kinst and 162 GB/s).

Runs: `runs/EP{1,2}-T1-*-N8` = two repeats (jobs ep-n8-r1 64165045, ep-n8-r2 64165047; all rc 0) of the 8-node
DGEMM heatmap points T1-0008..0025 (2:1, 0.5:1, 0.1:1; HDF5/ADIOS2 shared core, PDC reserved) plus the placement
flips T1-0002/0004/0005, with EP + VPIC-IO writes, 256 MiB per rank, 10 steps, units from EP's own calibration.
DGEMM twins: `../runs/T1-*` (one run each).

Files: `summary.md` (`python3 epsum.py`: whole-run speedups per repeat, mean, min-max, DGEMM twin);
`inflation.md` (`python3 infl3.py runs <async>:<sync> ...`, three inflation definitions vs background CPU);
`thread_placement.txt` (`thrplace.py <sampler dir> runs <cfg>...`; the per-thread sampler files
`<cfg>.node<host>.samples.csv.gz/threads.csv` stay on Perlmutter, 64 files per repeat, not exported);
`aggr.py` (per-rank inflation split by ranks with heavy background work).

## Speedup (whole run, sync/async; mean of 2 repeats, min-max, DGEMM twin)

| point | EP mean (min-max) | DGEMM |
|---|---|---|
| 2:1 HDF5 shared | 0.95 (0.91-0.99) | 0.86 |
| 2:1 ADIOS2 shared | 1.06 (1.06-1.07) | 0.99 |
| 2:1 PDC reserved | 1.06 (1.03-1.09) | 1.00 |
| 0.5:1 HDF5 shared | 0.86 (0.85-0.86) | 0.82 |
| 0.5:1 ADIOS2 shared | 1.05 (1.04-1.05) | 1.01 |
| 0.5:1 PDC reserved | 1.20 (1.19-1.22) | 1.21 |
| 0.1:1 HDF5 shared | 0.74 (0.73-0.76) | 0.74 |
| 0.1:1 ADIOS2 shared | 0.94 (0.92-0.96) | 0.82 |
| 0.1:1 PDC reserved | 1.03 (0.99-1.08) | 1.02 |
| 2:1 HDF5 reserved | 1.40 (1.38-1.42) | 1.49 |
| 2:1 ADIOS2 reserved | 1.11 (1.09-1.12) | 1.22 |
| 2:1 PDC shared | 0.95 (0.94-0.96) | 0.92 |

MEASURED: EP reproduces the DGEMM pattern: async HDF5 on the shared core loses at every ratio (0.74-0.95), and moving
its I/O thread to the reserved virtual core turns that into a gain (1.40). EP is within 0.09 of DGEMM except ADIOS2
at 0.1:1 (+0.12) and the reserved-core flips (EP 0.09-0.11 lower).

## Inflation vs background CPU (`inflation.md`)

Three definitions per async run, steps 2-10, against O_a = max over ranks of background-thread CPU during compute:
(a) paper: async rank-max compute minus the same launch's compute-alone (rank max); (b) async rank max minus sync
rank max; (c) slowest async rank minus the same rank's sync compute.

MEASURED: on the shared core (HDF5, ADIOS2) (a) is within 0.35 s of O_a at every ratio in both repeats
(e.g. ADIOS2 2:1: 2.48 / 2.72 vs O_a 2.57 / 2.56; HDF5 2:1: 8.22 / 8.10 vs 8.45 / 7.77). (b) is low for ADIOS2 2:1 in
both repeats (0.89, 1.22) and for HDF5 2:1 in r2 (6.46): in those sync runs one rank computes ~1.5-1.9 s longer
than the median (r1 ADIOS2 sync: median 15.91 s, max 17.84 s), which raises the sync rank max. The same slow rank
appears in some compute-alone measurements too (t_alone 17.7 s in some launches vs 16.1-16.3 s in others at 2:1), so
(a) also carries about +-1.5 s of noise at 2:1 where background CPU is small (PDC reserved 2:1: +0.03 in r1, -1.48
in r2). (c) is noisy in the same way (PDC reserved 2:1: 1.69 / 0.20 with O_a 0.08). With the I/O thread on the
reserved core, (a) is about zero or negative although O_a is 2.7-7.1 s.

Thread placement (`thread_placement.txt`, HDF5 2:1 and ADIOS2 2:1/0.5:1/0.1:1, both repeats): every background
thread of every rank has affinity equal to its rank's main CPU and never changed it; all its CPU time during compute
ran on that CPU (none on the SMT sibling or elsewhere). The main thread's run-queue wait during compute equals the
background threads' CPU on that CPU (HDF5 2:1: 8.23 vs 8.28 s per rank per step in r1, 7.05 vs 7.08 in r2).
INFERRED: the slowdown is the background I/O thread time-sharing the rank's single CPU; EP's low memory traffic rules
out memory bandwidth as the main cause for DGEMM's loss on the shared core as well.
