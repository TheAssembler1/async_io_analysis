/* CPU fallback for builds without CUDA/HIP.
 *  - aio_bench surrogate (aio_bench.h): no-op stubs; gpu_available() == 0.
 *  - BabelStream workload (gpu_api.h): the same triad + dot loops on the host
 *    and memcpy "copies", timed with the host clock, so the GPU+DLIO driver
 *    can be smoke-tested on machines without a GPU (gpu_runtime_name()=="cpu"). */
#include "aio_bench.h"
#include "gpu_api.h"
#include <stdlib.h>
#include <string.h>
#include <time.h>

int  gpu_available(void) { return 0; }
void gpu_setup(int blocking_sync, size_t bytes) { (void)blocking_sync; (void)bytes; }
void gpu_run(double units) { (void)units; }
void gpu_output(void *out, size_t bytes) { (void)out; (void)bytes; }
void gpu_teardown(void) {}
int  gpu_dgemm_setup(size_t bytes) { (void)bytes; return -1; }
void gpu_dgemm_run(double units) { (void)units; }
void gpu_dgemm_output(void *out, size_t bytes) { (void)out; (void)bytes; }
void gpu_dgemm_teardown(void) {}

static struct {
    int mode;
    size_t n_in, n_out;
    float *d_in, *d_c, *d_out, *in_cur;
    double last_dot;
} bs;

static double clk(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

const char *gpu_runtime_name(void) { return "cpu"; }
int gpu_device_count(void) { return 0; }

int gpu_bs_setup(int local_rank, size_t in_bytes, size_t out_bytes, int mem_mode, int blocking_sync)
{
    (void)local_rank; (void)blocking_sync;
    bs.mode = mem_mode;
    bs.n_in = in_bytes / sizeof(float);
    bs.n_out = (out_bytes > in_bytes ? out_bytes : in_bytes) / sizeof(float);
    bs.d_in = malloc(bs.n_in * sizeof(float));
    bs.d_c = malloc(bs.n_in * sizeof(float));
    bs.d_out = calloc(bs.n_out, sizeof(float));
    if (!bs.d_in || !bs.d_c || !bs.d_out) return -1;
    for (size_t i = 0; i < bs.n_in; i++) { bs.d_in[i] = 0.2f; bs.d_c[i] = 0.5f; bs.d_out[i] = 0.1f; }
    bs.in_cur = bs.d_in;
    return 0;
}

void gpu_bs_teardown(void)
{
    free(bs.d_in); free(bs.d_c); free(bs.d_out);
    memset(&bs, 0, sizeof bs);
}

void *gpu_host_alloc(size_t bytes)
{
    void *p = NULL;
    return posix_memalign(&p, 4096, bytes) ? NULL : p;
}

void gpu_host_free(void *p) { free(p); }
int gpu_host_register(void *p, size_t bytes) { (void)p; (void)bytes; return -1; }
void gpu_host_unregister(void *p) { (void)p; }

double gpu_h2d(const void *buf, size_t bytes)
{
    double t = clk();
    if (bytes > bs.n_in * sizeof(float)) bytes = bs.n_in * sizeof(float);
    if (bs.mode == GPU_MEM_UNIFIED) bs.in_cur = (float *)buf;
    else { memcpy(bs.d_in, buf, bytes); bs.in_cur = bs.d_in; }
    return clk() - t;
}

double gpu_d2h(void *buf, size_t bytes)
{
    double t = clk();
    if (bytes > bs.n_out * sizeof(float)) bytes = bs.n_out * sizeof(float);
    memcpy(buf, bs.d_out, bytes);
    return clk() - t;
}

double gpu_bs_run(double units)
{
    long n = (long)(units + 0.5);
    double t = clk();
    const float s = 0.4f;
    for (long k = 0; k < n; k++) {
        double dot = 0;
        for (size_t i = 0; i < bs.n_in; i++) bs.d_out[i] = bs.in_cur[i] + s * bs.d_c[i];
        for (size_t i = 0; i < bs.n_in; i++) dot += (double)bs.d_out[i] * bs.in_cur[i];
        bs.last_dot = dot;
    }
    return clk() - t;
}

double gpu_bs_last_dot(void) { return bs.last_dot; }
