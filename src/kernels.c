/* Compute kernels.  Each performs a fixed amount of work per unit, so that
 * interference shows up as a longer compute phase (a time-based busy-wait
 * or sleep cannot be slowed down).  The paper's kernels are public codes
 * vendored in kernels/ (see kernels/SOURCES.md):
 *   dgemm  - mt-dgemm (APEX/Crossroads), unit = one N x N cblas_dgemm
 *   stream - McCalpin STREAM Triad, unit = one sweep over STREAM_ARRAY_SIZE
 *   halo   - miniGhost BSPMA 3D7PT, unit = one miniGhost time step
 *   ep     - NPB EP-style (written from the NPB spec), unit = one batch of 2^16 Gaussian pairs
 *   gpu-dgemm - cublasDgemm (CUDA) / hipblasDgemm (HIP), unit = one N x N multiply
 * sleep / spin / none are controls; gpu-* come from gpu_*.{cu,c}. */
#define _GNU_SOURCE
#include "aio_bench.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

const char *kernel_names[K_NKERNELS] = {
    "none", "sleep", "spin", "dgemm", "stream", "halo", "gpu-spin", "gpu-block", "gpu-dgemm", "ep"};

kernel_params kparams = {256, 4L << 20, 100, 5};

int kernel_parse(const char *s)
{
    if (!strcmp(s, "minighost")) return K_HALO;
    for (int k = 0; k < K_NKERNELS; k++)
        if (!strcmp(s, kernel_names[k])) return k;
    return -1;
}

static volatile uint64_t spin_sink;

static void run_spin(double units)
{
    uint64_t x = 88172645463325252ULL, n = (uint64_t)(units * 1e6);
    for (uint64_t i = 0; i < n; i++) { /* xorshift: register-only ALU work */
        x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    }
    spin_sink = x;
}

void kernel_setup(kernel_t k, MPI_Comm comm, size_t io_bytes)
{
    switch (k) {
    case K_DGEMM:  mtdgemm_setup(kparams.dgemm_n); break;
    case K_STREAM: stream_setup(kparams.stream_n); break;
    case K_HALO:   minighost_setup(comm, kparams.mg_n, kparams.mg_vars); break;
    case K_EP: { int r; MPI_Comm_rank(comm, &r); ep_setup(r); break; }
    case K_GPU_SPIN:
    case K_GPU_BLOCK:
        if (!gpu_available()) {
            fprintf(stderr, "aio_bench: built without GPU support or no GPU found\n");
            MPI_Abort(MPI_COMM_WORLD, 2);
        }
        gpu_setup(k == K_GPU_BLOCK, io_bytes);
        break;
    case K_GPU_DGEMM:
        if (!gpu_available() || gpu_dgemm_setup(io_bytes)) {
            fprintf(stderr, "aio_bench: gpu-dgemm needs a GPU build (make GPU=cuda|hip) and a GPU\n");
            MPI_Abort(MPI_COMM_WORLD, 2);
        }
        break;
    default:
        break;
    }
}

void kernel_run(kernel_t k, double units)
{
    long n = (long)(units + 0.5);
    switch (k) {
    case K_SLEEP: {
        struct timespec ts = {(time_t)(units / 1e6), (long)(((uint64_t)units % 1000000) * 1000)};
        while (nanosleep(&ts, &ts)) ;
        break;
    }
    case K_SPIN:   run_spin(units); break;
    case K_DGEMM:  mtdgemm_run(n); break;
    case K_STREAM: stream_triad_run(n); break;
    case K_HALO:   minighost_run(n); break;
    case K_EP:     ep_run(n); break;
    case K_GPU_SPIN:
    case K_GPU_BLOCK: gpu_run(units); break;
    case K_GPU_DGEMM: gpu_dgemm_run(units); break;
    default: break;
    }
}

void kernel_output(kernel_t k, void *out, size_t bytes)
{
    if (k == K_GPU_SPIN || k == K_GPU_BLOCK) gpu_output(out, bytes);
    else if (k == K_GPU_DGEMM) gpu_dgemm_output(out, bytes);
    else if (out && bytes) ((volatile char *)out)[0] ^= 1; /* host data is already in place */
}

double kernel_bytes_per_unit(kernel_t k)
{
    return k == K_STREAM ? stream_bytes_per_sweep() : 0;
}

void kernel_teardown(kernel_t k)
{
    if (k == K_GPU_SPIN || k == K_GPU_BLOCK) gpu_teardown();
    else if (k == K_GPU_DGEMM) gpu_dgemm_teardown();
}
