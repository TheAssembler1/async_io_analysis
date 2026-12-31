# Per-thread CPU share, Tuolumne 8 nodes, 10 steps

Source: collect.py --why over the 10-step runs of three 8-node jobs
(T1-0100 DGEMM + VPIC-IO, T1-0125 STREAM + VPIC-IO, T1-0150 Halo + VPIC-IO),
24 configs each: every data manager, sync and async, all placements, ratios 2:1, 0.5:1 and 0.1:1.

Files
- `<job>.why_threads.csv`: CPU time per thread class (main, async, helper, short_lived) per phase, summed over steps.
- `<job>.why_node.csv`: node counters per phase (CPU busy, memory, NIC, VM writeback).
- `busy_share.csv`: cpu_s_per_rank / phase_wall_s for every config, phase and class.

Busy share of the background threads per rank, async configs (min / mean / max over configs):

| Data manager | Thread class | Compute phase | I/O phase |
|---|---|---|---|
| HDF5 (async VOL) | async (Argobots) | 0.18 / 0.39 / 0.65 | 0.56 / 1.19 / 3.63 |
| ADIOS2 | async | 0.001 / 0.003 / 0.006 | 0.000 / 0.009 / 0.038 |
| ADIOS2 | helper threads | 0.017 / 0.045 / 0.10 | 0.035 / 0.075 / 0.11 |
| PDC client | helper threads | 0.002 / 0.008 / 0.024 | 0.004 / 0.006 / 0.010 |

Notes
- The HDF5 async thread stays busy for 18 to 65 percent of the compute phase, which is the
  wait loop of the async VOL; ADIOS2 and PDC client threads are almost idle.
- I/O-phase shares above 1 come from short I/O phases (a few seconds) measured with a sampler
  window that is longer than the phase; use the compute-phase values for the waiting analysis.
- The PDC servers are separate processes and are not in these per-rank tables; only node-level
  CPU (job_cpus_busy_s in why_node) covers them.
