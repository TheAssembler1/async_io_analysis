# GPU kernel + DLIO: integration notes for the lead / other owners

Owned here: `src/gpu_kernels.cu`, `src/gpu_kernels.hip`, `src/gpu_stub.c`, `src/gpu_api.h`,
`src/GPU_SOURCES.md`, `bench/gpu/*`. The aio_bench GPU surrogate API in `aio_bench.h`
(`gpu_available/gpu_setup/gpu_run/gpu_output/gpu_teardown`, FMA kernel) is unchanged and still
provided by the same files, so `make GPU=cuda|hip|none` in src/ keeps working (verified: `make GPU=none`).

## Requested changes (not applied by me)
1. `src/Makefile`: `gpu_api.h` is now included by `gpu_stub.c` and `gpu_kernels.cu`; add it as a
   prerequisite so edits rebuild them:
   ```make
   gpu_stub.o: gpu_stub.c aio_bench.h gpu_api.h
   gpu_kernels.o: gpu_kernels.cu gpu_api.h
   gpu_kernels_hip.o: gpu_kernels.hip gpu_kernels.cu gpu_api.h
   ```
   and on Perlmutter build with `CUDA_ARCH=80` (`-arch=native` fails on login nodes without a GPU).
   `nvcc` needs `-std=c++17` only for CUDA < 11 defaults; CUDA 12 default is fine.
2. `src/aio_bench.h`: no change needed. (Optional: if the harness wants a BabelStream GPU kernel,
   add `K_GPU_STREAM` to `kernel_t` and call `gpu_bs_setup(local_rank, bytes, bytes,
   GPU_MEM_EXPLICIT, 0)` / `gpu_bs_run(units)` / `gpu_d2h(out, bytes)` from kernels.c via
   `#include "gpu_api.h"`.)
3. `bench/deps/versions.sh`: add the pins (single source of truth rule):
   ```sh
   BABELSTREAM_REPO=https://github.com/UoB-HPC/BabelStream.git
   BABELSTREAM_COMMIT=e01b4a41c98c09c5dfba486efe09cf2e8cd138b8   # vendored in src/gpu_kernels.cu
   MLPERF_STORAGE_TAG=v2.0   # 7e71ca16; unet3d/resnet50/cosmoflow shapes in bench/gpu/gpu_dlio.c
   ```
4. `bench/common/launch.sh`: nothing required. GPU binding already works: `ppn(4) <=
   AIO_GPUS_PER_NODE(4)` adds `--gpus-per-task=1` (srun/flux) and aio_bind.sh sets
   `CUDA_VISIBLE_DEVICES` / `ROCR_VISIBLE_DEVICES`; the driver also picks `local_rank % ndev`.
   Note `defaults.sh` sets `AIO_PPN=32` for HPC machines; `bench/gpu/run.sh` exports
   `AIO_PPN=4` (and `AIO_NODE_TYPE=gpu` on Perlmutter, `AIO_MIB_PER_RANK=1024`) before
   sourcing it. matrix.py should not override AIO_PPN for this workload (or set 4).
5. `bench/machines/local.sh`: `AIO_PREFIX` defaults to `$HOME/deps-local`; in this container
   HOME=/root but the stack is in /home/user/deps-local, so pass `AIO_PREFIX=/home/user/deps-local`.
6. collect/plots: per-step CSV columns are DESIGN.md's
   `step,rank_max_compute_s,compute_alone_s,io_issue_s,io_wait_s,datamove_s,bytes` followed by
   `datamove_alone_s,h2d_s,d2h_s,kernel_s,sync_s,step_s,ckpt`. Figure segments:
   base compute = compute_alone_s; compute inflation = rank_max_compute_s - compute_alone_s;
   data movement = datamove_alone_s; data movement inflation = datamove_s - datamove_alone_s;
   I/O = io_issue_s + io_wait_s (base I/O from the sync HDF5 run, as elsewhere). Per-step values
   are max over ranks of each column separately; `bytes` is summed over ranks.

## Build / run
```sh
AIO_MACHINE=perlmutter bench/gpu/build.sh   # nvcc sm_80 + cc (cudatoolkit, craype-accel-nvidia80)
AIO_MACHINE=tuolumne   bench/gpu/build.sh   # hipcc gfx942 + cc (rocm)
AIO_MACHINE=local AIO_PREFIX=/home/user/deps-local bench/gpu/build.sh   # CPU fallback (gpu_stub.c)
AIO_MACHINE=perlmutter AIO_DM=hdf5 AIO_MODE=async AIO_NODES=8 AIO_CONFIG_ID=G-0001 bench/gpu/run.sh
```
Binary: `bench/gpu/build/$AIO_MACHINE/gpu_dlio` (PDC linked if `$AIO_PREFIX/include/pdc.h` exists).

## Design
Per rank (1 GPU/APU), step s: [async: wait batch s, issue read of s+1 into the other pinned
buffer | sync: read batch s] -> `gpu_h2d` (event-timed) -> BabelStream triad+dot x units
(host wall = compute, events = kernel_s) -> every K steps: wait previous checkpoint, `gpu_d2h`
(event-timed), issue checkpoint write -> MPI_Barrier (gradient-allreduce stand-in, `sync_s`).
Units are calibrated (all ranks concurrently, no I/O, 5 s GPU warm-up) to tcomp; run.sh sizes
tcomp = AIO_RATIO x sync-HDF5 I/O time per step (same two-pass scheme as bench/synthetic) and
passes `--units` to every other DM/mode. Standalone compute, H2D and D2H are measured after
calibration -> compute_alone_s, datamove_alone_s.

Dataset (default `--workload unet3d`, MLPerf Storage v2.0 unet3d_a100: 146,600,628 B samples,
batch 7 = 979 MiB/rank/step, i.e. the plan's ~1 GiB/rank; Tuolumne `unet3d_mi300a` = same shape
with unet3d_h100's 0.323 s, matching bench/ml's MI300A assumption): DLIO's HDF5 layout, one file
per sample `img_<i>_of_<n>.h5` with `records_0` uint8 [1][bytes]; reads per sample via
H5Fopen_async/H5Dopen_async/H5Dread_async/H5Dclose_async/H5Fclose_async (as bench/ml's
HDF5AsyncReader). `--layout shared` = one file, one hyperslab read per batch (MPI-IO VFD,
independent). PDC: one float object, PDC_READ region transfer per batch. Checkpoint = AIO_MIB_PER_RANK
per rank (default 1024 MiB; DLIO's unet3d model_size is 476 MiB), HDF5 collective write of a new
dataset in one shared file (+H5Fflush when durable) / one PDC object per checkpoint.
Generation is untimed, uses the native VOL, and rank r writes the batches read by rank r+ppn
(next node), so 2+ node runs never read their own page cache; HDF5 datasets are staged like
bench/synthetic (AIO_GPU_STAGE / AIO_STAGE_ONLY). Every read sample is checked (header float).

Memory modes (`AIO_GPU_MEM`): `explicit` (default, both machines): pinned host buffers +
cudaMemcpyAsync/hipMemcpyAsync. `unified`: host buffers from cudaMallocManaged/hipMallocManaged
(`AIO_GPU_UM_ALLOC=system` -> malloc; needs HSA_XNACK=1 on MI300A, exported by run.sh) and the
kernel reads the batch in place; `gpu_h2d` is then only a prefetch (migration on A100, ~free on
MI300A) and its time is what datamove reports. D2H stays a copy in both modes (the checkpoint
must be a snapshot the next kernel cannot overwrite).

## Known issues
- vol-async v1.9: the dataset *generation* sequence (collective H5Fcreate/H5Dcreate with early
  allocation + 64 MiB collective H5Dwrite) hung intermittently under the async VOL (4/6 runs,
  2 ranks, Open MPI 4, CPU-only container). Generation now always uses the native VOL (8/8 OK).
  Timed checkpoint writes are the same collective pattern as src/io_hdf5.c and did not hang in
  ~12 runs, but watch for it at scale.
- vol-async is built with ENABLE_WRITE_MEMCPY=ON, so async checkpoint issue includes a copy of
  the 1 GiB buffer (shows up in io_issue_s).
- PDC: data generated in the same job is probably still in the servers' cache; reads may not
  touch storage.
