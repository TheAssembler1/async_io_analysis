# Workload characterization: tuolumne, 1 node(s), 32 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| spin | core only (control) | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy |
| dgemm | CPU | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy, 13.3 FLOP/cycle, 49 GFLOP/s per core |
| stream | memory bandwidth | pass | 283.3 of 287.3 GB/s peak (99%), 3.4x slower with all cores busy |
| halo | point-to-point MPI | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 232.4 GB/s sent per node, 0% of it off-node, 43% of peak memory bandwidth, 100% CPU busy |
| allreduce | collective MPI | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 100% CPU busy |
| BD-CATS-IO layout read, hdf5 | storage | pass | 100% of time in reads, 1.13 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| BD-CATS-IO layout read, pdc | storage | pass | 99% of time in reads, 2.33 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, hdf5 | storage | pass | 100% of time in reads, 1.00 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, adios2 | storage | pass | 100% of time in reads, 1.86 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, pdc | storage | pass | 99% of time in reads, 2.47 GB/s, 0% of the data cached on the nodes beforehand, contents checked |

## Size sweep

| Kernel | Size | Memory per rank (MiB) | Verdict | Evidence |
|---|---|---|---|---|
| dgemm | AIO_GEMM_N=64 | 0.1 | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy, 12.0 FLOP/cycle, 44 GFLOP/s per core |
| dgemm | AIO_GEMM_N=256 | 1.5 | pass | 0.0% of peak memory bandwidth, 1.02x slower with all cores busy, 14.1 FLOP/cycle, 51 GFLOP/s per core |
| dgemm | AIO_GEMM_N=512 | 6.0 | pass | 8.5% of peak memory bandwidth, 1.07x slower with all cores busy, 13.5 FLOP/cycle, 49 GFLOP/s per core |
| stream | AIO_STREAM_MB=1 | 3.0 | FAIL | 3283.8 of 286.9 GB/s peak (1145%), 1.2x slower with all cores busy |
| stream | AIO_STREAM_MB=8 | 24.0 | pass | 330.1 of 287.4 GB/s peak (115%), 7.9x slower with all cores busy |
| stream | AIO_STREAM_MB=128 | 384.0 | pass | 288.2 of 286.9 GB/s peak (100%), 2.5x slower with all cores busy |
| halo | AIO_HALO_KB=8 | 0.1 | pass, but not shown: network (one node: messages go through shared memory) | 98% of time in MPI, 67.9 GB/s sent per node, 0% of it off-node, 0% of peak memory bandwidth, 100% CPU busy |
| halo | AIO_HALO_KB=64 | 0.8 | pass, but not shown: network (one node: messages go through shared memory) | 98% of time in MPI, 403.4 GB/s sent per node, 0% of it off-node, 0% of peak memory bandwidth, 100% CPU busy |
| halo | AIO_HALO_KB=2048 | 24.0 | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 101.0 GB/s sent per node, 0% of it off-node, 55% of peak memory bandwidth, 100% CPU busy |
| allreduce | AIO_RED_BYTES=1024 | 0.0 | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 100% CPU busy |
| allreduce | AIO_RED_BYTES=1048576 | 2.0 | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 100% CPU busy |
