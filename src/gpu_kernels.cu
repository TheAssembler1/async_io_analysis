// GPU compute surrogate: an FMA-bound kernel that keeps the device busy while
// the host either spin-waits (CUDA's default for few contexts per core) or
// blocks in the driver (cudaDeviceScheduleBlockingSync).  The output field
// lives on the device and is copied to the host before every I/O phase.
// AIO_GPU_XFER_MB=n also copies n MiB to the device and back around every unit
// (default 0: no transfers inside the compute phase).
// Compiled with nvcc, or with hipcc -x hip on AMD GPUs.
#ifdef __HIP__
#include <hip/hip_runtime.h>
#define cudaError_t hipError_t
#define cudaSuccess hipSuccess
#define cudaGetErrorString hipGetErrorString
#define cudaStream_t hipStream_t
#define cudaGetDeviceCount hipGetDeviceCount
#define cudaSetDeviceFlags hipSetDeviceFlags
#define cudaDeviceScheduleBlockingSync hipDeviceScheduleBlockingSync
#define cudaDeviceScheduleSpin hipDeviceScheduleSpin
#define cudaSetDevice hipSetDevice
#define cudaMalloc hipMalloc
#define cudaMallocHost hipMallocHost
#define cudaFree hipFree
#define cudaFreeHost hipFreeHost
#define cudaMemset hipMemset
#define cudaMemcpyAsync hipMemcpyAsync
#define cudaMemcpyHostToDevice hipMemcpyHostToDevice
#define cudaMemcpyDeviceToHost hipMemcpyDeviceToHost
#define cudaStreamCreate hipStreamCreate
#define cudaStreamDestroy hipStreamDestroy
#define cudaStreamSynchronize hipStreamSynchronize
#else
#include <cuda_runtime.h>
#endif
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { \
    fprintf(stderr, "CUDA %s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e)); abort(); } } while (0)

static float *d_field;
static size_t d_n;
static cudaStream_t stream;
static char *h_xfer, *d_xfer;
static size_t n_xfer;
static double st_kernel, st_h2d, st_d2h;
static int timing;

static double wall(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

__global__ void fma_kernel(float *x, size_t n, int iters)
{
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n;
         i += (size_t)gridDim.x * blockDim.x) {
        float a = x[i], b = 1.0001f, c = 0.9999f;
        for (int k = 0; k < iters; k++) { a = fmaf(a, b, c); b = fmaf(b, c, a) * 1e-3f; }
        x[i] = a + b;
    }
}

extern "C" int gpu_available(void)
{
    int n = 0;
    return cudaGetDeviceCount(&n) == cudaSuccess && n > 0;
}

extern "C" void gpu_setup(int blocking_sync, size_t bytes)
{
    // Every rank on a node gets its own GPU when the launcher shows them all.
    const char *local = getenv("SLURM_LOCALID");
    if (!local) local = getenv("FLUX_TASK_LOCAL_ID");
    int n = 1;
    CK(cudaGetDeviceCount(&n));
    CK(cudaSetDevice(local ? atoi(local) % n : 0));
    CK(cudaSetDeviceFlags(blocking_sync ? cudaDeviceScheduleBlockingSync : cudaDeviceScheduleSpin));
    d_n = bytes / sizeof(float);
    CK(cudaMalloc(&d_field, d_n * sizeof(float)));
    CK(cudaMemset(d_field, 0, d_n * sizeof(float)));
    CK(cudaStreamCreate(&stream));
    const char *e = getenv("AIO_GPU_XFER_MB");
    n_xfer = e ? (size_t)atol(e) << 20 : 0;
    if (n_xfer) {
        CK(cudaMallocHost((void **)&h_xfer, n_xfer));
        CK(cudaMalloc(&d_xfer, n_xfer));
    }
}

// One unit = one launch over a 1M-element slice with 4096 FMA pairs per element.
extern "C" void gpu_run(double units)
{
    long n = (long)(units + 0.5);
    size_t slice = d_n < (1u << 20) ? d_n : (1u << 20);
    double t0 = wall(), copies = 0;
    for (long i = 0; i < n; i++) {
        if (n_xfer) {
            if (timing) { CK(cudaStreamSynchronize(stream)); copies -= wall(); }
            CK(cudaMemcpyAsync(d_xfer, h_xfer, n_xfer, cudaMemcpyHostToDevice, stream));
            CK(cudaMemcpyAsync(h_xfer, d_xfer, n_xfer, cudaMemcpyDeviceToHost, stream));
            if (timing) { CK(cudaStreamSynchronize(stream)); copies += wall(); }
            st_h2d += n_xfer; st_d2h += n_xfer;
        }
        fma_kernel<<<1024, 256, 0, stream>>>(d_field + (i * slice) % (d_n - slice + 1), slice, 4096);
    }
    CK(cudaStreamSynchronize(stream));
    st_kernel += wall() - t0 - copies;
}

extern "C" void gpu_stats(double out[3])
{
    if (out) { out[0] = st_kernel; out[1] = st_h2d; out[2] = st_d2h; }
    else { st_kernel = st_h2d = st_d2h = 0; timing = 1; }
}

extern "C" void gpu_output(void *out, size_t bytes)
{
    CK(cudaMemcpyAsync(out, d_field, bytes, cudaMemcpyDeviceToHost, stream));
    CK(cudaStreamSynchronize(stream));
    st_d2h += bytes;
}

extern "C" void gpu_teardown(void)
{
    if (n_xfer) { cudaFreeHost(h_xfer); cudaFree(d_xfer); }
    cudaFree(d_field);
    cudaStreamDestroy(stream);
}
