# Workload characterization: perlmutter, 16 node(s), 32 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| spin | core only (control) | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy |
| dgemm | CPU | pass | 0.0% of peak memory bandwidth, 1.01x slower with all cores busy, 12.8 FLOP/cycle, 40 GFLOP/s per core |
| stream | memory bandwidth | pass | 310.2 of 336.9 GB/s peak (92%), 4.0x slower with all cores busy |
| halo | point-to-point MPI | pass | 100% of time in MPI, 33.6 GB/s sent per node, 42% of it off-node, 14.7 GB/s leaving the node's NICs, 100% CPU busy |
| allreduce | collective MPI | pass | 100% of time in MPI, 0.0 GB/s leaving the node's NICs, 100% CPU busy |
| BD-CATS-IO layout read, hdf5 | storage | pass | 100% of time in reads, 11.50 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| BD-CATS-IO layout read, pdc | storage | pass | 100% of time in reads, 32.91 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, hdf5 | storage | pass | 100% of time in reads, 15.26 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, adios2 | storage | pass | 100% of time in reads, 49.83 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, pdc | storage | pass | 100% of time in reads, 33.36 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
