# P1 Perlmutter, 32-node weak-scaling point (10 steps)

Noah, 2026-12-23: "get more jobs going at larger scales". The 16-node weak-scaling configs with the node count
doubled (same per-rank data, same settings); config IDs end in `-N32`. `$PSCRATCH/aio_p1/s32` (gen.py, matrix_s32
= the 16-node matrix rows with 32 nodes). I/O calibration for 32 nodes ran inside each job (none existed).

- GPU (m2621_g): g-apps-n32 (job 63744046, 59 min, 18 configs) and g-llama-n32 (63744048, 22 min, 2 configs). All
  20 rc 0.
- CPU: w-halo-n32 (63745962, Halo + VPIC-IO, 6 configs, binary with `halo_allreduce_s`, commit f23670b2) is queued
  after the last 16-node read job. The 32-node restart write/read jobs (63744042/44) were cancelled to save CPU hours.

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

Files: `p1_perlmutter_32node.{csv,steps.csv,summary.csv}`, `runs/`.
