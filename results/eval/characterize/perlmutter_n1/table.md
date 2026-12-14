# Workload characterization: perlmutter, 1 node(s), 32 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| spin | core only (control) | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy |
| dgemm | CPU | pass | 0.0% of peak memory bandwidth, 1.02x slower with all cores busy, 12.8 FLOP/cycle, 39 GFLOP/s per core |
| stream | memory bandwidth | pass | 312.2 of 343.9 GB/s peak (91%), 4.1x slower with all cores busy |
| halo | point-to-point MPI | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 231.6 GB/s sent per node, 0% of it off-node, 0% of peak memory bandwidth, 100% CPU busy |
| allreduce | collective MPI | pass, but not shown: network (one node: messages go through shared memory) | 99% of time in MPI, 100% CPU busy |
| BD-CATS-IO layout read, hdf5 | storage | pass | 100% of time in reads, 1.06 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| BD-CATS-IO layout read, pdc | storage | FAIL | did not run, see reads.log |
| halo restart read, hdf5 | storage | pass | 100% of time in reads, 1.49 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, adios2 | storage | pass | 100% of time in reads, 3.15 GB/s, 0% of the data cached on the nodes beforehand, contents checked |
| halo restart read, pdc | storage | FAIL | did not run, see reads.log |

## Size sweep

| Kernel | Size | Memory per rank (MiB) | Verdict | Evidence |
|---|---|---|---|---|
| dgemm | AIO_GEMM_N=64 | 0.1 | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy, 11.7 FLOP/cycle, 36 GFLOP/s per core |
| dgemm | AIO_GEMM_N=256 | 1.5 | pass | 0.0% of peak memory bandwidth, 1.00x slower with all cores busy, 13.8 FLOP/cycle, 42 GFLOP/s per core |
| dgemm | AIO_GEMM_N=512 | 6.0 | pass | 1.4% of peak memory bandwidth, 1.00x slower with all cores busy, 13.8 FLOP/cycle, 43 GFLOP/s per core |
| stream | AIO_STREAM_MB=1 | 3.0 | FAIL | 1498.8 of 344.2 GB/s peak (435%), 1.0x slower with all cores busy |
| stream | AIO_STREAM_MB=8 | 24.0 | FAIL | 418.4 of 343.8 GB/s peak (122%), 3.8x slower with all cores busy |
| stream | AIO_STREAM_MB=128 | 384.0 | pass | 310.1 of 343.6 GB/s peak (90%), 3.5x slower with all cores busy |
| halo | AIO_HALO_KB=8 | 0.1 | pass, but not shown: network (one node: messages go through shared memory) | 98% of time in MPI, 46.8 GB/s sent per node, 0% of it off-node, 0% of peak memory bandwidth, 100% CPU busy |
| halo | AIO_HALO_KB=64 | 0.8 | pass, but not shown: network (one node: messages go through shared memory) | 99% of time in MPI, 175.7 GB/s sent per node, 0% of it off-node, 0% of peak memory bandwidth, 100% CPU busy |
| halo | AIO_HALO_KB=2048 | 24.0 | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 114.9 GB/s sent per node, 0% of it off-node, 0% of peak memory bandwidth, 100% CPU busy |
| allreduce | AIO_RED_BYTES=1024 | 0.0 | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 100% CPU busy |
| allreduce | AIO_RED_BYTES=1048576 | 2.0 | pass, but not shown: network (one node: messages go through shared memory) | 100% of time in MPI, 100% CPU busy |
