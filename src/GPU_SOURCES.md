# Third-party GPU code in src/gpu_*

## BabelStream (triad, dot, init kernels)
- Upstream: https://github.com/UoB-HPC/BabelStream
- Commit: `e01b4a41c98c09c5dfba486efe09cf2e8cd138b8` (main, 2026-11-23, "fix ocl dot work-group size");
  the kernels are unchanged since the grid-stride / `size_t` rewrite after tag v5.0 (`f6ae48de`).
- File: `src/cuda/CUDAStream.cu` -> `src/gpu_kernels.cu` section 2 (`triad_kernel`, `dot_kernel`,
  `init_kernel`, `ceil_div`, `TBSIZE 1024`; dot uses BabelStream's `dot_num_blocks = 4 x SMs/CUs`).
- Local changes: the scalar is a kernel argument (BabelStream: `startScalar` constant, 0.4 here too);
  launches are enqueued on our stream without a device sync; host code (timing, copies) is ours.
  HIP uses the same source through the `gpu*` macro layer (BabelStream's `src/hip/HIPStream.cpp`
  has the same kernels with `hipLaunchKernelGGL`/`<<<>>>`).
- Publication labelling (license item 3b): results from this code must be labelled e.g.
  "based on a variant of the BabelStream benchmark code"; they are not BabelStream results.
- License (BabelStream `LICENSE`, header part; line breaks reflowed, Run Rules omitted -- see upstream):

```
Copyright 2015-16: Tom Deakin, Simon McIntosh-Smith, University of Bristol HPC
Based on John D. McCalpin's original STREAM benchmark for CPUs
License:
 1. You are free to use this program and/or to redistribute this program.
 2. You are free to modify this program for your own use, including commercial use,
    subject to the publication restrictions in item 3.
 3. You are free to publish results obtained from running this program, or from works
    that you derive from this program, with the following limitations:
    3a. In order to be referred to as "BabelStream benchmark results", published results
        must be in conformance to the BabelStream Run Rules incorporated herein by reference.
        The copyright holders retain the right to determine conformity with the Run Rules.
    3b. Results based on modified source code or on runs not in accordance with the
        BabelStream Run Rules must be clearly labelled whenever they are published. Examples
        of proper labelling include: "tuned BabelStream benchmark results", "based on a
        variant of the BabelStream benchmark code". Other comparable, clear and reasonable
        labelling is acceptable.
    3c. Submission of results to the BabelStream benchmark web site is encouraged, but not required.
 4. Use of this program or creation of derived works based on this program constitutes
    acceptance of these licensing restrictions.
 5. Absolutely no warranty is expressed or implied.
```

## Workload shapes (bench/gpu/gpu_dlio.c presets; data only, no code)
- mlcommons/storage tag `v2.0` (`7e71ca16`), `configs/dlio/workload/{unet3d,resnet50,cosmoflow}_a100.yaml`
  and `unet3d_h100.yaml` (Apache-2.0): record_length_bytes, batch_size, computation_time, model_size.

## Build matrix
| target | compiler | source |
|---|---|---|
| Perlmutter A100 | `nvcc -arch=sm_80` | `src/gpu_kernels.cu` |
| Tuolumne MI300A | `hipcc --offload-arch=gfx942` (or `amdclang++ -x hip`) | `src/gpu_kernels.hip` (includes the .cu) |
| no GPU | `mpicc` | `src/gpu_stub.c` (same loops on the CPU, memcpy copies) |
