/* gpu_api.h: BabelStream GPU workload + timed host<->device copies.
 *
 * Implemented by gpu_kernels.cu (CUDA, sm_80), gpu_kernels.hip (HIP, gfx942;
 * same source through a macro layer) and gpu_stub.c (CPU fallback: the same
 * kernels as OpenMP-free C loops, copies as memcpy, for smoke tests).
 *
 * Model of one rank (one GPU / one APU):
 *   device arrays  in  (n_in floats)   : the current input batch (H2D target)
 *                  c   (n_in floats)   : constant operand (BabelStream c)
 *                  out (n_out floats)  : triad output; checkpoint source (D2H)
 *   kernel unit    = one BabelStream triad   out[i] = in[i] + scalar*c[i]
 *                    followed by one BabelStream dot  sum(out[i]*in[i]),
 *                    i < n_in (the two kernels the study uses).
 *
 * Every timed call returns seconds measured with device events
 * (cudaEvent/hipEvent; host clock in the stub) on the copy/compute stream,
 * so copies, kernel time and I/O are reported as separate segments.
 *
 * Memory modes (gpu_bs_setup mem_mode):
 *   GPU_MEM_EXPLICIT (default, comparable on both machines): batch/ckpt host
 *     buffers from gpu_host_alloc are pinned host memory; gpu_h2d/gpu_d2h are
 *     cudaMemcpyAsync/hipMemcpyAsync into/out of device arrays.
 *   GPU_MEM_UNIFIED: gpu_host_alloc returns managed memory
 *     (cudaMallocManaged/hipMallocManaged; on MI300A with HSA_XNACK=1 this is
 *     the same physical HBM the CPU uses).  gpu_h2d makes the kernel read the
 *     host buffer in place (no copy); it issues a prefetch to the device,
 *     which on MI300A is a no-op and on A100 is a page migration, and returns
 *     its event time.  gpu_d2h still copies (the checkpoint needs a snapshot
 *     of `out` that the next kernel will not overwrite).
 */
#ifndef GPU_API_H
#define GPU_API_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { GPU_MEM_EXPLICIT = 0, GPU_MEM_UNIFIED = 1 };

/* "cuda", "hip" or "cpu" (stub). */
const char *gpu_runtime_name(void);
/* Number of visible devices (0 for the stub). */
int gpu_device_count(void);

/* Select device local_rank % ndev, set the host wait policy (blocking_sync:
 * 1 = host blocks in the driver, 0 = spin), allocate in/c/out
 * (in_bytes, in_bytes, max(in_bytes, out_bytes)) and initialise them.
 * Returns 0 on success. */
int  gpu_bs_setup(int local_rank, size_t in_bytes, size_t out_bytes, int mem_mode, int blocking_sync);
void gpu_bs_teardown(void);

/* Host buffers for batches / checkpoints, matched to the memory mode
 * (pinned or managed).  Page-aligned. */
void *gpu_host_alloc(size_t bytes);
int gpu_host_register(void *p, size_t bytes); /* page-lock an existing buffer; 0 = ok */
void gpu_host_unregister(void *p);
void  gpu_host_free(void *p);

/* Host -> device: make bytes of `buf` the kernel input.  Returns seconds. */
double gpu_h2d(const void *buf, size_t bytes);
/* Device -> host: copy the first bytes of `out` into `buf`.  Returns seconds. */
double gpu_d2h(void *buf, size_t bytes);
/* Run `units` BabelStream (triad + dot) iterations over the current input;
 * returns device-measured seconds (host waits for completion). */
double gpu_bs_run(double units);
/* Result of the last dot (for validation). */
double gpu_bs_last_dot(void);

#ifdef __cplusplus
}
#endif
#endif
