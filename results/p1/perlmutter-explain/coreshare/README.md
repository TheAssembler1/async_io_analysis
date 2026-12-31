# Core-sharing test (8 nodes, m1248)

Coordinator brief, Dec 25 (Noah chose this test in place of the 16-node strong-sweep repeat). DGEMM and Halo +
VPIC-IO writes, 2:1, HDF5 and ADIOS2, 10 steps, each async run with a same-job sync baseline using the same binding.
Results: `$PSCRATCH/aio_p1/m1248/coreshare`. Generator `gen_cs.py` (paths written as `$PSCRATCH`); per-run analysis
`cs.py`; binding check `bindcheck.py`. Layouts:

- **A, launcher default**: 32 ranks/node, `srun -c 8 --cpu-bind=cores` (AIO_LAUNCH_BIND=launcher), none of our
  pinning. Same configs and s10 8-node calibration as T1-0008..0011-N8 and T1-0058..0061-N8. 3 repeats.
- **B-shared**: 128 ranks/node, 64 MiB/rank, background threads on the rank's own core (aio_bind shared).
  **B-reserved**: 64 ranks/node, 128 MiB/rank, background thread on the rank's second core, same total work. 2 repeats.
- **X, few cores given up** (DGEMM): 120 ranks/node, 68 MiB/rank, background threads on 8 spare cores (one per NUMA
  domain; a copy of the checkout with placement `spare` (`patch_bind.py`) and `spare_affinity.c`). 2 repeats.

## Binding checks (1 node, 3 steps)

- cs-check 63894997: in A each rank gets 4 cores (e.g. 0-3,128-131). For HDF5 async, Argobots' default affinity pins
  the main thread to the first CPU of the mask and the vol-async thread to the second, i.e. another physical core of
  the rank's group. ADIOS2's threads float over the rank's 4 cores. B-shared and B-reserved bind as designed.
- cs-check2/3 (63895199, 63898771) found two problems, fixed in the copy only (B and X run from it): srun gave the
  120-task step only 120 cores (X now uses `--whole` without `-c`), and the sampler permanently skipped a task it first
  saw before slurmstepd switched it to our uid (at 120-128 ranks/node about 23 ranks were never sampled).
  cs-check4 (63905115): 128/128 and 120/120 ranks sampled; X main threads on 120 distinct cores, background threads
  only on cores 15, 31, ..., 127.

## A results (jobs csA-r1..r3 = 63894999, 63895001, 63895003; 33 min each; 13.1 node-h; all 24 runs rc 0)

Steady steps 2-9; mean of 3 repeats (each repeat's value in brackets). `csA_runs.csv`: every run, with first and last
step, compute inflation against the same repeat's sync, background CPU during compute on the slowest rank
(`ranks.csv`), and the share of background run time on the main thread's core (sampler).

| workload | DM | mode | step s, mean (r1 / r2 / r3) | compute s | exposed I/O s | inflation s | bg CPU slowest rank s | speedup vs own sync | original step s (aio_bind shared), runs |
|---|---|---|---|---|---|---|---|---|---|
| DGEMM | HDF5 | sync | 22.86 (23.15 / 22.70 / 22.73) | 13.90 | 9.33 |  | 0.00 |  | 21.49 (21.07 / 22.36 / 21.04) |
| DGEMM | HDF5 | async | 14.51 (14.50 / 14.33 / 14.69) | 14.17 | 1.19 | 0.27 (0.17-0.42) | 8.50 | 1.576 | 22.72 (22.79 / 22.62 / 22.74) |
| DGEMM | ADIOS2 | sync | 17.05 (16.93 / 17.22 / 17.00) | 13.94 | 3.53 |  | 0.00 |  | 16.89 (16.90 / 16.88 / 16.90) |
| DGEMM | ADIOS2 | async | 14.54 (14.58 / 14.47 / 14.58) | 14.10 | 1.00 | 0.16 (0.03-0.29) | 1.90 | 1.172 | 16.86 (16.89 / 16.83) |
| Halo | HDF5 | sync | 22.73 (22.66 / 22.75 / 22.77) | 13.93 | 8.80 |  | 0.00 |  | 21.77 (21.93 / 22.47 / 20.92) |
| Halo | HDF5 | async | 17.13 (17.15 / 17.10 / 17.14) | 16.62 | 0.92 | 2.70 (2.62-2.76) | 9.65 | 1.327 | 25.56 (25.98 / 25.46 / 25.23) |
| Halo | ADIOS2 | sync | 17.08 (17.10 / 17.07 / 17.07) | 13.96 | 3.14 |  | 0.00 |  | 16.98 (16.99 / 17.11 / 16.84) |
| Halo | ADIOS2 | async | 15.59 (15.57 / 15.56 / 15.63) | 15.14 | 0.45 | 1.17 (1.16-1.19) | 1.70 | 1.096 | 18.16 (18.15 / 18.17) |

- MEASURED: with the launcher's binding, HDF5 async is much faster than in the paper's runs (step 14.51 vs 22.72 s
  DGEMM, 17.13 vs 25.56 s Halo), because the vol-async thread lands on an idle core of the rank's 4-core group
  (Argobots' default affinity), not on the rank's hardware thread. The thread still uses 8.5-9.7 s of CPU per step;
  on its own core that no longer delays the compute (DGEMM inflation 0.27 s).
- MEASURED: ADIOS2 async also improves (14.54 vs 16.86 s DGEMM, 15.59 vs 18.16 s Halo).
- MEASURED: Halo still inflates with HDF5 async by 2.70 s (2.62-2.76) and with ADIOS2 by 1.17 s, though the
  background threads are off the main thread's core. Not explained yet (candidates: memory bandwidth, or the
  Allreduce waiting for ranks whose group's core is busy).
- Caveat: A ran from the unmodified checkout, i.e. with the old sampler: 148-256 of 256 ranks sampled per run, so
  `bg_on_main_core` covers only those ranks. The background CPU per rank comes from `ranks.csv` (every rank).

## A: async step against both sync baselines

Steady steps 2-9, mean of 3 repeats. Original sync = the paper's aio_bind runs (s10, rep3, s10hm2): steady mean, and
"pre-slowdown" = steps 2-6, before the step-7 page-cache cliff (HDF5 only; ADIOS2 has no cliff, both are the same).

| workload | DM | A async step s | A sync s | speedup | orig sync steady s | speedup | orig sync pre-slowdown s (runs) | speedup |
|---|---|---|---|---|---|---|---|---|
| DGEMM | HDF5 | 14.51 | 22.86 | 1.576 | 21.49 | 1.481 | 20.34 (20.34 / 20.34 / 20.34) | 1.402 |
| DGEMM | ADIOS2 | 14.54 | 17.05 | 1.172 | 16.89 | 1.162 | 16.90 (16.91 / 16.89 / 16.90) | 1.162 |
| Halo | HDF5 | 17.13 | 22.73 | 1.327 | 21.77 | 1.271 | 20.28 (20.25 / 20.40 / 20.20) | 1.184 |
| Halo | ADIOS2 | 15.59 | 17.08 | 1.096 | 16.98 | 1.089 | 16.99 (16.99 / 17.12 / 16.85) | 1.090 |

The fairest single number for HDF5 is against the original pre-slowdown sync (1.40 DGEMM, 1.18 Halo): A's own sync
is slowed by the binding (next section), which inflates A's own speedup.

## Why A's sync HDF5 writes are slower (existing data only, no new runs)

Sync write time per step (io_issue + io_wait, s), steps 1-10:

| run | when (UTC) | steps 1-10 |
|---|---|---|
| CSA-dg-h5-sync-r1 | 12-25 22:17 | 9.41 9.92 9.42 9.39 9.96 9.49 9.85 9.43 9.43 10.49 |
| CSA-dg-h5-sync-r2 | 12-25 23:02 | 9.13 9.18 9.18 9.18 9.14 9.17 9.16 9.14 9.21 9.22 |
| CSA-dg-h5-sync-r3 | 12-25 23:52 | 9.19 9.25 9.25 9.15 9.15 9.17 9.26 9.27 9.23 9.55 |
| CSA-ha-h5-sync-r1..r3 | 22:26-23:43 | 8.66-8.90, flat |
| s10 T1-0008-N8 | 12-21 21:09 | 7.76 6.95 6.85 6.77 6.76 6.69 8.64 8.75 8.83 8.94 |
| rep3 T1-0008-N8 | 12-25 03:05 | 7.75 6.78 6.86 6.83 6.80 6.78 20.13 8.24 8.34 8.35 |
| rep3 T1-0058-N8 | 12-25 09:07 | 6.68 6.67 6.59 6.54 6.53 6.52 19.25 8.48 8.68 8.68 |
| rep3 T1-0014/0020/0039/0064 (8 nodes, HDF5 sync) | 12-25 12:35-12:50 | steps 1-6 6.4-6.9, steps 8-10 8.5-9.1 |

(b) A is slow from step 1 and flat; it does not rise like the originals. Page cache (sampler meminfo, mean of 8 nodes,
`Cached` at the end of each step): in both layouts it starts at 1 GiB and grows 8 GiB per step; in the originals it
stops at about 50 GiB at step 6-7 (where the cliff and the slower steps 8-10 begin), in A it keeps growing to 81 GiB at
step 10 with no cliff. Dirty + Writeback stay at 0 (the writes are synchronous to Lustre). The sampler has no per-NUMA
meminfo or numastat.

(a) Rank and aggregator placement (threads.csv affinities; aggregators = the 2 ranks per node with the most written
bytes, local ranks 0 and 1 on every node, matching cb_nodes=16 with Cray's default placement):
- Originals (aio_bind shared): local rank r pinned to CPU 4r, so both aggregators sit on NUMA node 0 (CPUs 0 and 4),
  each on one CPU.
- A (`srun -c 8 --cpu-bind=cores`, default block:cyclic distribution): ranks go round-robin over the 8 NUMA domains
  (rank 0 -> 0-3,128-131, rank 1 -> 16-19,144-147, rank 2 -> 32-35, ..., rank 8 -> 4-7). The two aggregators sit on
  NUMA nodes 0 and 1, and each floats over its 4 cores / 8 hardware threads (seen on 3-8 different CPUs during the
  write phases, against 1 in the originals). So the hypothesis "packed more tightly on NUMA 0" is the opposite of what
  happened: A spreads them.
- This explains (b): if page-cache pages are allocated on the writer's NUMA node, the originals fill one 64 GiB domain
  (about 50 GiB usable) by step 6-7 and must reclaim from then on; A has two domains and 10 steps fit. INFERRED (no
  per-NUMA memory data).
- It does not explain the slower step 1. MEASURED: the aggregators are on-CPU for the whole write phase in both
  layouts (run time 8.7 s of 8.9 s in A, 6.4 of 6.55 s in the originals, runqueue wait under 0.2 s), almost all in
  kernel time, and their kernel time for the same bytes is 41% higher in A (15.7 vs 11.1, sampler units, DGEMM and
  Halo alike). The extra time is CPU time in the write path itself, not waiting. Candidates, not tested: cross-NUMA
  copies or lost cache locality as the aggregator thread migrates between cores, or Lustre client threads tied to
  other CPU partitions.
- ADIOS2 sync is not affected (A 17.05 / 17.08 s vs original 16.89 / 16.98 s), so the effect is specific to the MPI-IO
  collective write path.

(c) Job order and Lustre load: no 8-node aio_bind HDF5 sync ran in A's window (12-25 22:00-00:00 UTC), so load cannot be
ruled out directly. Against it: the three A repeats ran in three separate allocations over 1.6 h and agree within
9.13-9.96 s (DGEMM) and 8.66-8.90 s (Halo); same-day aio_bind runs gave 6.4-6.9 s (8 nodes, 12:35-12:50) and 6.3-7.0 s
(1 node, wm2, 11:20-15:11); the 2-node HDF5 sync T2-0127 gave the same 9.7-9.9 s at 14:54 (ppn4-a) and 17:21 (ppn4-b),
so no drift during the day; and ADIOS2 sync in the same A jobs was normal. xferlog is PDC and not comparable. A test
that would settle the binding question: rerun A's HDF5 sync with `--distribution=block:block`, or aio_bind with the
two aggregators on different NUMA nodes (not run; would need approval).

## B and X results: same total work, against the 128-rank sync

Jobs: csB-r1 63898772 (80 min, 10.7 node-h), csB-r2 63898773 (81 min, 10.8 node-h), csX 63898774 (56 min, 7.4
node-h); all 40 runs rc 0, all ranks sampled (1024, 512, 960 per run). `csBX_runs.csv` has every run (cs.py output,
first and last step included); `tab_cs.py` makes the table. Core-sharing total so far: A 13.1 + B 21.5 + X 7.4 +
checks 0.8 = 42.8 node-h.

Same total work in every row: B-sh 128 ranks/node x 64 MiB, B-rs 64 x 128 MiB with DGEMM units x2 per rank, X 120 x
68 MiB with DGEMM units x128/120. Reference = B-sh sync. Steady steps 2-9, each repeat's value, mean, range. The B and
X HDF5 sync runs slow down from step 7 (write 8.6 -> 11 s in B-sh, 7.8 -> 10 s in B-rs), so HDF5 also gets steps 2-6.

**Halo B-rs r1 is left out: it did half the work.** miniGhost's grid is fixed at 100^3 per rank (`AIO_MG_N`), so
keeping Halo's units while halving the ranks halved the work. r2 used units x2 (calib/brs-ha.units.csv; the r1 file
is kept as brs-ha.units.csv.r1-halfwork). Halo B-rs therefore has 1 repeat. X was DGEMM only.

| workload | DM | layout | async step s, mean (runs; range) | vs B-sh sync | HDF5 steps 2-6 s | vs B-sh sync 2-6 | inflation s | bg CPU slowest s | exposed I/O s |
|---|---|---|---|---|---|---|---|---|---|
| DGEMM | HDF5 | B-sh sync (reference) | 24.09 (23.97 / 24.21; 23.97-24.21) | 1.000 | 23.19 (23.14 / 23.24; 23.14-23.24) | | | | 9.53 |
| DGEMM | HDF5 | B-sh async | 29.27 (30.44 / 28.10; 28.10-30.44) | 0.823 | 27.41 (27.40 / 27.43; 27.40-27.43) | 0.846 | 9.73 | 7.57 | 8.33 |
| DGEMM | HDF5 | B-rs async | 25.85 (25.76 / 25.94; 25.76-25.94) | 0.932 | 26.36 (26.23 / 26.50; 26.23-26.50) | 0.880 | 1.18 | 10.23 | 3.62 |
| DGEMM | HDF5 | X async | 67.75 (67.17 / 68.34; 67.17-68.34) | 0.356 | 66.42 (66.22 / 66.61; 66.22-66.61) | 0.349 | 0.35 | 3.96 | 55.82 |
| DGEMM | ADIOS2 | B-sh sync (reference) | 19.02 (19.00 / 19.03; 19.00-19.03) | 1.000 |  | | | | 4.48 |
| DGEMM | ADIOS2 | B-sh async | 18.14 (18.14 / 18.14; 18.14-18.14) | 1.048 |  |  | 1.52 | 0.81 | 3.60 |
| DGEMM | ADIOS2 | B-rs async | 24.01 (24.19 / 23.83; 23.83-24.19) | 0.792 |  |  | 0.06 | 0.19 | 1.61 |
| DGEMM | ADIOS2 | X async | 15.71 (15.72 / 15.70; 15.70-15.72) | 1.210 |  |  | 0.14 | 3.67 | 0.74 |
| Halo | HDF5 | B-sh sync (reference) | 23.14 (22.85 / 23.43; 22.85-23.43) | 1.000 | 22.11 (21.86 / 22.35; 21.86-22.35) | | | | 7.74 |
| Halo | HDF5 | B-sh async | 27.72 (27.34 / 28.09; 27.34-28.09) | 0.835 | 26.07 (25.71 / 26.43; 25.71-26.43) | 0.848 | 8.47 | 7.00 | 7.20 |
| Halo | HDF5 | B-rs async | 15.42 (15.42; 15.42-15.42) | 1.500 | 14.81 (14.81; 14.81-14.81) | 1.492 | 3.35 | 10.17 | 1.54 |
| Halo | ADIOS2 | B-sh sync (reference) | 17.69 (17.69 / 17.69; 17.69-17.69) | 1.000 |  | | | | 2.90 |
| Halo | ADIOS2 | B-sh async | 17.74 (17.37 / 18.11; 17.37-18.11) | 0.997 |  |  | 2.71 | 0.42 | 0.25 |
| Halo | ADIOS2 | B-rs async | 12.10 (12.10; 12.10-12.10) | 1.462 |  |  | 0.64 | 0.68 | 0.22 |

Layout A (32 ranks/node, launcher binding) writes the same data but is NOT the same compute work: its DGEMM is
calibrated at 32 ranks/node (18152 units x 256 ranks, against 14462 x 1024 in B-sh). A is therefore compared only with
its own sync and the original runs (sections above), not in this table.

- MEASURED, DGEMM HDF5: no async layout beats the 128-rank sync. B-sh async loses (0.82x: the vol-async thread on
  the rank's core inflates compute by 9.7 s). B-rs async removes most of the inflation (1.18 s) but loses the compute
  of half the cores (compute 24.5 vs 16.4 s): 0.93x. X async is a failure: 15 vol-async threads share each spare
  core, the background writes never keep up (exposed I/O 1 s in step 1, then 37-119 s per step), 0.36x.
- MEASURED, DGEMM ADIOS2: X async is the best layout, 1.21x the 128-rank sync (15.71 s; compute inflation 0.14 s,
  exposed I/O 0.74 s, background threads need only 3.7 s of CPU per step on the slowest rank). B-sh async 1.05x,
  B-rs async 0.79x.
- MEASURED, Halo (B-rs 1 repeat): B-rs async beats the 128-rank sync: HDF5 1.50x (15.42 vs 23.14 s), ADIOS2 1.46x.
  Not because of the reserved core alone: Halo at 64 ranks/node does the same work faster than at 128 (compute 11.25
  vs 15.2-15.6 s; B-rs sync 18.61 and 14.46 s also beat B-sh sync), so 128 ranks/node is the wrong layout for Halo
  on this machine. B-sh async: HDF5 0.84x, ADIOS2 1.00x.
- So giving up cores pays when the background work is small (ADIOS2: 8 spare cores carry 120 ranks' threads) or the
  kernel does not scale to all cores (Halo); it does not pay for HDF5 + DGEMM, whose vol-async thread needs about
  10 s of CPU per rank per step.
