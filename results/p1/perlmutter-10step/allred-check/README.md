# Check of the halo_allreduce_s column (commit f23670b2), 1 Perlmutter node

Not part of the result tables. Test runs of the 1-node Halo + VPIC-IO HDF5 configs (32 ranks, 256 MiB per
rank, 2:1, 10 steps, run 1 calibration), debug QOS, about 0.3 node-h in all.

- `run1/` (job 63744633, node nid005603): T2-0073 (sync) and T2-0074 (async, shared core) with the new binary.
- `same-node/` (job 63745105, node nid007083): T2-0073 with the old binary (`-old`) and then the new one
  (`-new`) in the same job.

halo_mpi_s keeps its meaning (face exchange + Allreduce):

| run | compute s | halo_mpi_s | halo_allreduce_s | halo_stencil_s |
|---|---|---|---|---|
| same node, old binary | 13.675 | 1.515 | - | 12.708 |
| same node, new binary | 13.680 | 1.494 | 1.247 | 12.756 |
| run1 T2-0073 (new) | 13.697 | 1.616 | 1.329 | 12.676 |
| 10-step main run T2-0073 (old, other node) | 13.621 | 1.462 | - | 12.675 |
| run1 T2-0074 async (new) | 20.917 | 9.537 | 9.237 | 12.987 |
| 10-step main run T2-0074 (old, other node) | 21.108 | 9.804 | - | 12.917 |

The run1 vs main-run gap in halo_mpi_s (1.62 vs 1.46 s) is between nodes: the two binaries agree on one node.
With async HDF5 on a shared core, 9.24 of the 9.54 s in MPI per step is the grid-sum Allreduce; the face exchange
stays at about 0.3 s, the same as sync.
