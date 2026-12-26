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
