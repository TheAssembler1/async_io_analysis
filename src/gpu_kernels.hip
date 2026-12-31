// HIP build of the GPU kernels (Tuolumne MI300A: hipcc --offload-arch=gfx942 -c gpu_kernels.hip).
// The source is shared with CUDA; gpu_kernels.cu selects the HIP runtime when compiled as HIP.
#include "gpu_kernels.cu"
