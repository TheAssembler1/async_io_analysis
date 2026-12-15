# Workload characterization: tuolumne, 16 node(s), 32 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| spin | core only (control) | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy |
| dgemm | CPU | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy, 13.3 FLOP/cycle, 48 GFLOP/s per core |
| stream | memory bandwidth | pass | 284.9 of 286.2 GB/s peak (100%), 3.2x slower with all cores busy |
| halo | point-to-point MPI | pass | 100% of time in MPI, 107.4 GB/s sent per node, 42% of it off-node, 46.9 GB/s leaving the node's NICs, 100% CPU busy |
| allreduce | collective MPI | pass | 100% of time in MPI, 0.0 GB/s leaving the node's NICs, 100% CPU busy |
| BD-CATS-IO layout read, hdf5 | storage | pass | 100% of time in reads, 12.82 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| BD-CATS-IO layout read, pdc | storage | pass | 100% of time in reads, 18.82 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, hdf5 | storage | pass | 100% of time in reads, 9.53 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, adios2 | storage | pass | 100% of time in reads, 28.68 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, pdc | storage | pass | 100% of time in reads, 42.11 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
