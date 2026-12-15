# Workload characterization: perlmutter, 1 node(s), 32 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| spin | core only (control) | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy |
| dgemm | CPU | pass | 0.0% of peak memory bandwidth, 1.02x slower with all cores busy, 12.9 FLOP/cycle, 40 GFLOP/s per core |
| stream | memory bandwidth | pass | 311.1 of 340.5 GB/s peak (91%), 4.3x slower with all cores busy |
| halo | point-to-point MPI | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 235.1 GB/s sent per node, 0% of it off-node, 0% of peak memory bandwidth, 100% CPU busy |
| allreduce | collective MPI | pass, but not shown: network (one node: messages go through shared memory) | 99% of time in MPI, 100% CPU busy |
| BD-CATS-IO layout read, hdf5 | storage | FAIL | did not run, see reads.log |
| BD-CATS-IO layout read, pdc | storage | pass | 100% of time in reads, 2.00 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, hdf5 | storage | pass | 100% of time in reads, 1.46 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, adios2 | storage | pass | 100% of time in reads, 3.15 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, pdc | storage | pass | 100% of time in reads, 2.08 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
