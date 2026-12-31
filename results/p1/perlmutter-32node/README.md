# P1 Perlmutter, 32-node weak-scaling point (10 steps)

Noah, 2026-12-23: "get more jobs going at larger scales". The 16-node weak-scaling configs with the node count
doubled (same per-rank data, same settings); config IDs end in `-N32`. `$PSCRATCH/aio_p1/s32` (gen.py, matrix_s32
= the 16-node matrix rows with 32 nodes). I/O calibration for 32 nodes ran inside each job (none existed).

- GPU (m2621_g): g-apps-n32 (job 63744046, 59 min, 18 configs) and g-llama-n32 (63744048, 22 min, 2 configs). All
  20 rc 0.
- CPU: w-halo-n32 (63745962, Halo + VPIC-IO, 6 configs, binary with `halo_allreduce_s`, commit f23670b2), done
  Dec 24, 45 min, all 6 rc 0. The 32-node restart write/read jobs (63744042/44) were cancelled to save CPU hours.

Steady-step speedup (async vs sync), 32 nodes vs 16 nodes (`../perlmutter-10step/`):

| workload | DM | 16 nodes | 32 nodes |
|---|---|---|---|
| EQSIM (SW4) | HDF5 | 0.882 | 0.869 |
| EQSIM (SW4) | PDC | 1.028 | 1.022 |
| EQSIM restart read | HDF5 | 0.956 | 0.951 |
| EQSIM restart read | PDC | 1.229 | 1.192 |
| GPU kernel + DLIO | HDF5 | | 1.042 |
| GPU kernel + DLIO | PDC | | 1.130 |
| Llama 3 8B checkpoint write | HDF5 | 1.042 | 1.018 |
| Llama 3 8B checkpoint read | HDF5 | 0.982 | 0.982 |
| Nyx | HDF5 | 0.674 | 0.617 |
| WarpX | ADIOS2 | 0.921 | 0.884 |
| WarpX | HDF5 | 0.537 | 0.521 |

## Halo + VPIC-IO weak scaling, 1-32 nodes (32 ranks per node, 256 MiB per rank, 2:1)

| DM | 1 | 2 | 4 | 8 | 16 | 32 |
|---|---|---|---|---|---|---|
| HDF5 | 0.935 | 0.868 | 0.859 | 0.844 | 0.826 | **0.853** |
| ADIOS2 | 0.950 | 0.945 | 0.929 | 0.936 | 0.947 | **0.946** |
| PDC | 1.003 | 1.005 | 1.006 | 1.008 | 1.006 | **1.005** |

32 nodes, steady steps 2-9, max over ranks (s; MEASURED):

| run | compute | of which halo MPI | of which Allreduce | I/O issue + wait | step |
|---|---|---|---|---|---|
| HDF5 sync (T1-0058-N32) | 23.5 | 6.6 | 6.3 | 9.7 | 32.9 |
| HDF5 async (T1-0059-N32) | 37.6 | 20.6 | 19.9 | 4.4 | 38.6 |
| PDC sync (T1-0062-N32) | 24.9 | 8.0 | 7.7 | 1.0 | 25.8 |
| PDC async (T1-0063-N32) | 24.8 | 7.9 | 7.5 | 1.5 | 25.6 |

- MEASURED: the speedups at 32 nodes continue the 16-node values (HDF5 0.85, ADIOS2 0.95, PDC 1.005).
- MEASURED: HDF5 async's compute grows by 14 s, of which 13.6 s is in the Allreduce. Face exchange is unchanged
  (0.7 vs 0.4 s). INFERRED: as at 16 nodes (`../perlmutter-10step/allred-check/`), shared-core writer threads delay
  some ranks, and every rank waits for the slowest at the Allreduce; with 1024 ranks, that wait is long.
- MEASURED: the HDF5 sync write shows the 7th-write jump (9.0 → 10.1-10.5 s from step 7;
  `../perlmutter-explain/hdf5-step7/`).
- The Allreduce is already 6-8 s per step in sync at 32 nodes (the global sum over 1024 ranks after each halo step),
  so the compute includes a large synchronisation share at this scale.

Files: `p1_perlmutter_32node.{csv,steps.csv,summary.csv}`, `runs/`.
