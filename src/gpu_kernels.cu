// GPU kernels for aio_bench and the GPU+DLIO driver (bench/gpu/gpu_dlio.c).
// One source for CUDA (nvcc -arch=sm_80) and HIP (hipcc --offload-arch=gfx942,
// via gpu_kernels.hip which includes this file); the gpu* macros below are the
// only runtime-API differences we need.
//
// 1. aio_bench surrogate (aio_bench.h: gpu_available/gpu_setup/gpu_run/...):
//    an FMA-bound kernel that keeps the device busy while the host either
//    spin-waits or blocks in the driver.  Unchanged behaviour.
// 2. BabelStream workload (gpu_api.h): triad + dot kernels vendored from
//    UoB-HPC/BabelStream (see GPU_SOURCES.md for commit and license), plus
//    event-timed host<->device copies.
#if defined(__HIP__) || defined(__HIPCC__) || defined(AIO_GPU_HIP)
#include <hip/hip_runtime.h>
#include <hipblas/hipblas.h>
#define GPU_RT "hip"
#define blasHandle_t hipblasHandle_t
#define blasStatus_t hipblasStatus_t
#define BLAS_OK HIPBLAS_STATUS_SUCCESS
#define blasCreate hipblasCreate
#define blasDestroy hipblasDestroy
#define blasSetStream hipblasSetStream
#define blasDgemm hipblasDgemm
#define BLAS_OP_N HIPBLAS_OP_N
#define gpuError_t hipError_t
#define gpuSuccess hipSuccess
#define gpuGetErrorString hipGetErrorString
#define gpuGetLastError hipGetLastError
#define gpuGetDeviceCount hipGetDeviceCount
#define gpuSetDevice hipSetDevice
#define gpuGetDevice hipGetDevice
#define gpuSetDeviceFlags hipSetDeviceFlags
#define gpuDeviceScheduleBlockingSync hipDeviceScheduleBlockingSync
#define gpuDeviceScheduleSpin hipDeviceScheduleSpin
#define gpuMalloc hipMalloc
#define gpuMallocManaged(p, n) hipMallocManaged((p), (n), hipMemAttachGlobal)
#define gpuMallocHost(p, n) hipHostMalloc((p), (n), hipHostMallocDefault)
#define gpuHostRegister(p, n) hipHostRegister((p), (n), hipHostRegisterDefault)
#define gpuHostUnregister hipHostUnregister
#define gpuFree hipFree
#define gpuFreeHost hipHostFree
#define gpuMemset hipMemset
#define gpuMemcpyAsync hipMemcpyAsync
#define gpuMemcpyHostToDevice hipMemcpyHostToDevice
#define gpuMemcpyDeviceToHost hipMemcpyDeviceToHost
#define gpuMemcpyDefault hipMemcpyDefault
#define gpuStream_t hipStream_t
#define gpuStreamCreate hipStreamCreate
#define gpuStreamDestroy hipStreamDestroy
#define gpuStreamSynchronize hipStreamSynchronize
#define gpuEvent_t hipEvent_t
#define gpuEventCreateWithFlags hipEventCreateWithFlags
#define gpuEventDefault hipEventDefault
#define gpuEventBlockingSync hipEventBlockingSync
#define gpuEventRecord hipEventRecord
#define gpuEventSynchronize hipEventSynchronize
#define gpuEventElapsedTime hipEventElapsedTime
#define gpuEventDestroy hipEventDestroy
#define gpuDeviceProp hipDeviceProp_t
#define gpuGetDeviceProperties hipGetDeviceProperties
#define gpuDeviceSynchronize hipDeviceSynchronize
#define gpuPrefetch(p, n, dev, s) hipMemPrefetchAsync((p), (n), (dev), (s))
#else
#include <cuda_runtime.h>
#include <cublas_v2.h>
#define GPU_RT "cuda"
#define blasHandle_t cublasHandle_t
#define blasStatus_t cublasStatus_t
#define BLAS_OK CUBLAS_STATUS_SUCCESS
#define blasCreate cublasCreate
#define blasDestroy cublasDestroy
#define blasSetStream cublasSetStream
#define blasDgemm cublasDgemm
#define BLAS_OP_N CUBLAS_OP_N
#define gpuError_t cudaError_t
#define gpuSuccess cudaSuccess
#define gpuGetErrorString cudaGetErrorString
#define gpuGetLastError cudaGetLastError
#define gpuGetDeviceCount cudaGetDeviceCount
#define gpuSetDevice cudaSetDevice
#define gpuGetDevice cudaGetDevice
#define gpuSetDeviceFlags cudaSetDeviceFlags
#define gpuDeviceScheduleBlockingSync cudaDeviceScheduleBlockingSync
#define gpuDeviceScheduleSpin cudaDeviceScheduleSpin
#define gpuMalloc cudaMalloc
#define gpuMallocManaged(p, n) cudaMallocManaged((p), (n), cudaMemAttachGlobal)
#define gpuMallocHost(p, n) cudaMallocHost((p), (n))
#define gpuHostRegister(p, n) cudaHostRegister((p), (n), cudaHostRegisterDefault)
#define gpuHostUnregister cudaHostUnregister
#define gpuFree cudaFree
#define gpuFreeHost cudaFreeHost
#define gpuMemset cudaMemset
#define gpuMemcpyAsync cudaMemcpyAsync
#define gpuMemcpyHostToDevice cudaMemcpyHostToDevice
#define gpuMemcpyDeviceToHost cudaMemcpyDeviceToHost
#define gpuMemcpyDefault cudaMemcpyDefault
#define gpuStream_t cudaStream_t
#define gpuStreamCreate cudaStreamCreate
#define gpuStreamDestroy cudaStreamDestroy
#define gpuStreamSynchronize cudaStreamSynchronize
#define gpuEvent_t cudaEvent_t
#define gpuEventCreateWithFlags cudaEventCreateWithFlags
#define gpuEventDefault cudaEventDefault
#define gpuEventBlockingSync cudaEventBlockingSync
#define gpuEventRecord cudaEventRecord
#define gpuEventSynchronize cudaEventSynchronize
#define gpuEventElapsedTime cudaEventElapsedTime
#define gpuEventDestroy cudaEventDestroy
#define gpuDeviceProp cudaDeviceProp
#define gpuGetDeviceProperties cudaGetDeviceProperties
#define gpuDeviceSynchronize cudaDeviceSynchronize
#if CUDART_VERSION >= 13000
static inline cudaError_t gpuPrefetch(const void *p, size_t n, int dev, cudaStream_t s)
{
    cudaMemLocation loc = {};
    loc.type = cudaMemLocationTypeDevice;
    loc.id = dev;
    return cudaMemPrefetchAsync(p, n, loc, 0, s);
}
#else
#define gpuPrefetch(p, n, dev, s) cudaMemPrefetchAsync((p), (n), (dev), (s))
#endif
#endif

#include "gpu_api.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CK(x) do { gpuError_t e_ = (x); if (e_ != gpuSuccess) { \
    fprintf(stderr, "%s %s:%d %s\n", GPU_RT, __FILE__, __LINE__, gpuGetErrorString(e_)); abort(); } } while (0)

/* ===================================================================== */
/* 1. aio_bench FMA surrogate (declared in aio_bench.h)                   */
/* ===================================================================== */
static float *d_field;
static size_t d_n;
static gpuStream_t stream;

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
    return gpuGetDeviceCount(&n) == gpuSuccess && n > 0;
}

extern "C" void gpu_setup(int blocking_sync, size_t bytes)
{
    CK(gpuSetDeviceFlags(blocking_sync ? gpuDeviceScheduleBlockingSync : gpuDeviceScheduleSpin));
    CK(gpuSetDevice(0));
    d_n = bytes / sizeof(float);
    CK(gpuMalloc((void **)&d_field, d_n * sizeof(float)));
    CK(gpuMemset(d_field, 0, d_n * sizeof(float)));
    CK(gpuStreamCreate(&stream));
}

// One unit = one launch over a 1M-element slice with 4096 FMA pairs per element.
extern "C" void gpu_run(double units)
{
    long n = (long)(units + 0.5);
    size_t slice = d_n < (1u << 20) ? d_n : (1u << 20);
    for (long i = 0; i < n; i++)
        fma_kernel<<<1024, 256, 0, stream>>>(d_field + (i * slice) % (d_n - slice + 1), slice, 4096);
    CK(gpuStreamSynchronize(stream));
}

extern "C" void gpu_output(void *out, size_t bytes)
{
    CK(gpuMemcpyAsync(out, d_field, bytes, gpuMemcpyDeviceToHost, stream));
    CK(gpuStreamSynchronize(stream));
}

extern "C" void gpu_teardown(void)
{
    (void)gpuFree(d_field);
    (void)gpuStreamDestroy(stream);
}

/* ===================================================================== */
/* 1b. GPU DGEMM (aio_bench --kernel gpu-dgemm, declared in aio_bench.h)  */
/* ===================================================================== */
/* The GPU counterpart of the CPU dgemm kernel (mt-dgemm's C = alpha*A*B + beta*C),
 * through the vendor BLAS: cublasDgemm on CUDA, hipblasDgemm on HIP.  One unit = one
 * N x N multiply (N = AIO_GPU_DGEMM_N, default 4096: ~1.4e11 flop, a few ms on an A100).
 * The host blocks in the driver while the device computes (like gpu-block).  C lies at
 * the start of a device buffer of max(N*N*8, bytes); each I/O step copies its first
 * `bytes` to the host (D2H), as the gpu-* kernels do, so the I/O writes GPU results. */
static struct {
    blasHandle_t h;
    gpuStream_t s;
    double *A, *B, *C;
    size_t n, cbytes;
} gd;

#define CKB(x) do { blasStatus_t e_ = (x); if (e_ != BLAS_OK) { \
    fprintf(stderr, "%s blas %s:%d status %d\n", GPU_RT, __FILE__, __LINE__, (int)e_); abort(); } } while (0)

__global__ void dgemm_init(double *x, size_t n, double v)
{
    for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n;
         i += (size_t)gridDim.x * blockDim.x)
        x[i] = v * (double)(1 + i % 7);
}

extern "C" int gpu_dgemm_setup(size_t bytes)
{
    const char *e = getenv("AIO_GPU_DGEMM_N");
    gd.n = e && atol(e) > 0 ? (size_t)atol(e) : 4096;
    size_t nn = gd.n * gd.n;
    gd.cbytes = nn * sizeof(double) > bytes ? nn * sizeof(double) : bytes;
    CK(gpuSetDeviceFlags(gpuDeviceScheduleBlockingSync));
    CK(gpuSetDevice(0));
    CK(gpuStreamCreate(&gd.s));
    CK(gpuMalloc((void **)&gd.A, nn * sizeof(double)));
    CK(gpuMalloc((void **)&gd.B, nn * sizeof(double)));
    CK(gpuMalloc((void **)&gd.C, gd.cbytes));
    CK(gpuMemset(gd.C, 0, gd.cbytes));
    dgemm_init<<<1024, 256, 0, gd.s>>>(gd.A, nn, 1e-3);
    dgemm_init<<<1024, 256, 0, gd.s>>>(gd.B, nn, 2e-3);
    CK(gpuGetLastError());
    CKB(blasCreate(&gd.h));
    CKB(blasSetStream(gd.h, gd.s));
    CK(gpuStreamSynchronize(gd.s));
    return 0;
}

extern "C" void gpu_dgemm_run(double units)
{
    long n = (long)(units + 0.5);
    const double alpha = 1.0, beta = 0.5;  /* beta != 0 keeps C bounded and data-dependent */
    int N = (int)gd.n;
    for (long i = 0; i < n; i++)
        CKB(blasDgemm(gd.h, BLAS_OP_N, BLAS_OP_N, N, N, N, &alpha, gd.A, N, gd.B, N, &beta, gd.C, N));
    CK(gpuStreamSynchronize(gd.s));
}

extern "C" void gpu_dgemm_output(void *out, size_t bytes)
{
    if (bytes > gd.cbytes) bytes = gd.cbytes;
    CK(gpuMemcpyAsync(out, gd.C, bytes, gpuMemcpyDeviceToHost, gd.s));
    CK(gpuStreamSynchronize(gd.s));
}

extern "C" void gpu_dgemm_teardown(void)
{
    (void)blasDestroy(gd.h);
    (void)gpuFree(gd.A);
    (void)gpuFree(gd.B);
    (void)gpuFree(gd.C);
    (void)gpuStreamDestroy(gd.s);
    memset(&gd, 0, sizeof gd);
}

/* ===================================================================== */
/* 2. BabelStream workload (gpu_api.h)                                    */
/* ===================================================================== */
/* Begin code adapted from UoB-HPC/BabelStream src/cuda/CUDAStream.cu
 * (commit e01b4a41c98c09c5dfba486efe09cf2e8cd138b8; Copyright 2015-16 Tom
 * Deakin, Simon McIntosh-Smith, University of Bristol HPC; BabelStream
 * license, see GPU_SOURCES.md).  Changes: kernels take the scalar as an
 * argument; launch wrappers enqueue on our stream without synchronising. */
#define TBSIZE 1024

__host__ __device__ constexpr size_t ceil_div(size_t a, size_t b) { return (a + b - 1) / b; }

template <typename T>
__global__ void triad_kernel(T *a, const T *b, const T *c, T scalar, size_t array_size)
{
    for (size_t i = (size_t)threadIdx.x + (size_t)blockDim.x * blockIdx.x; i < array_size;
         i += (size_t)gridDim.x * blockDim.x) {
        a[i] = b[i] + scalar * c[i];
    }
}

template <typename T>
__global__ void dot_kernel(const T *a, const T *b, T *sum, size_t array_size)
{
    __shared__ T tb_sum[TBSIZE];

    const size_t local_i = threadIdx.x;
    size_t i = blockDim.x * blockIdx.x + local_i;

    tb_sum[local_i] = {};
    for (; i < array_size; i += blockDim.x * gridDim.x)
        tb_sum[local_i] += a[i] * b[i];

    for (size_t offset = blockDim.x / 2; offset > 0; offset /= 2) {
        __syncthreads();
        if (local_i < offset) {
            tb_sum[local_i] += tb_sum[local_i + offset];
        }
    }

    if (local_i == 0)
        sum[blockIdx.x] = tb_sum[local_i];
}

template <typename T>
__global__ void init_kernel(T *a, T *b, T *c, T initA, T initB, T initC, size_t array_size)
{
    for (size_t i = (size_t)threadIdx.x + (size_t)blockDim.x * blockIdx.x; i < array_size;
         i += (size_t)gridDim.x * blockDim.x) {
        a[i] = initA;
        b[i] = initB;
        c[i] = initC;
    }
}
/* End code adapted from BabelStream.  BabelStream defaults: startA 0.1,
 * startB 0.2, startC 0.0, startScalar 0.4. */

static struct {
    int dev, mode, blocking;
    size_t n_in, n_out;            /* elements (float) */
    float *d_in, *d_c, *d_out;     /* device arrays (explicit: d_in owned) */
    float *in_cur;                 /* what the kernel reads (d_in or a managed host buffer) */
    float *d_sum, *h_sum;
    int dot_blocks;
    double last_dot;
    gpuStream_t s;
    gpuEvent_t e0, e1;
} bs;

extern "C" const char *gpu_runtime_name(void) { return GPU_RT; }

extern "C" int gpu_device_count(void)
{
    int n = 0;
    return gpuGetDeviceCount(&n) == gpuSuccess ? n : 0;
}

static double elapsed(void)
{
    float ms = 0;
    CK(gpuEventRecord(bs.e1, bs.s));
    CK(gpuEventSynchronize(bs.e1));
    CK(gpuEventElapsedTime(&ms, bs.e0, bs.e1));
    return 1e-3 * ms;
}

extern "C" int gpu_bs_setup(int local_rank, size_t in_bytes, size_t out_bytes, int mem_mode, int blocking_sync)
{
    int ndev = gpu_device_count();
    if (ndev < 1) return -1;
    bs.dev = local_rank % ndev;
    bs.mode = mem_mode;
    bs.blocking = blocking_sync;
    CK(gpuSetDevice(bs.dev));
    CK(gpuSetDeviceFlags(blocking_sync ? gpuDeviceScheduleBlockingSync : gpuDeviceScheduleSpin));
    bs.n_in = in_bytes / sizeof(float);
    bs.n_out = (out_bytes > in_bytes ? out_bytes : in_bytes) / sizeof(float);
    CK(gpuMalloc((void **)&bs.d_in, bs.n_in * sizeof(float)));
    CK(gpuMalloc((void **)&bs.d_c, bs.n_in * sizeof(float)));
    CK(gpuMalloc((void **)&bs.d_out, bs.n_out * sizeof(float)));
    CK(gpuStreamCreate(&bs.s));
    unsigned ef = blocking_sync ? gpuEventBlockingSync : gpuEventDefault;
    CK(gpuEventCreateWithFlags(&bs.e0, ef));
    CK(gpuEventCreateWithFlags(&bs.e1, ef));
    gpuDeviceProp p;
    CK(gpuGetDeviceProperties(&p, bs.dev));
    bs.dot_blocks = p.multiProcessorCount * 4; /* BabelStream's dot_num_blocks */
    CK(gpuMalloc((void **)&bs.d_sum, bs.dot_blocks * sizeof(float)));
    CK(gpuMallocHost((void **)&bs.h_sum, bs.dot_blocks * sizeof(float)));
    init_kernel<float><<<ceil_div(bs.n_in, TBSIZE), TBSIZE, 0, bs.s>>>(bs.d_out, bs.d_in, bs.d_c, 0.1f, 0.2f, 0.0f, bs.n_in);
    CK(gpuGetLastError());
    if (bs.n_out > bs.n_in) CK(gpuMemset(bs.d_out + bs.n_in, 0, (bs.n_out - bs.n_in) * sizeof(float)));
    /* c is constant in this workload; BabelStream's startC 0.0 would make the
     * triad a copy, so give it a non-zero value. */
    init_kernel<float><<<ceil_div(bs.n_in, TBSIZE), TBSIZE, 0, bs.s>>>(bs.d_c, bs.d_c, bs.d_c, 0.5f, 0.5f, 0.5f, bs.n_in);
    CK(gpuGetLastError());
    CK(gpuStreamSynchronize(bs.s));
    bs.in_cur = bs.d_in;
    return 0;
}

extern "C" void gpu_bs_teardown(void)
{
    (void)gpuFree(bs.d_in);
    (void)gpuFree(bs.d_c);
    (void)gpuFree(bs.d_out);
    (void)gpuFree(bs.d_sum);
    (void)gpuFreeHost(bs.h_sum);
    (void)gpuEventDestroy(bs.e0);
    (void)gpuEventDestroy(bs.e1);
    (void)gpuStreamDestroy(bs.s);
    memset(&bs, 0, sizeof bs);
}

/* Page-lock an existing host buffer (AIO_GPU_PINNED=1 in aio_bench): copies to and from it then DMA
 * directly instead of going through the driver's pageable staging copy on the CPU. */
extern "C" int gpu_host_register(void *p, size_t bytes)
{
    return gpuHostRegister(p, bytes) == gpuSuccess ? 0 : -1;
}

extern "C" void gpu_host_unregister(void *p) { (void)gpuHostUnregister(p); }

extern "C" void *gpu_host_alloc(size_t bytes)
{
    void *p = NULL;
    if (bs.mode == GPU_MEM_UNIFIED) {
        /* AIO_GPU_UM_ALLOC=system: plain malloc'ed memory used directly by
         * the GPU (MI300A with HSA_XNACK=1, or HMM-enabled NVIDIA drivers). */
        const char *a = getenv("AIO_GPU_UM_ALLOC");
        if (a && !strcmp(a, "system")) {
            if (posix_memalign(&p, 4096, bytes)) p = NULL;
            return p;
        }
        CK(gpuMallocManaged(&p, bytes));
    } else {
        CK(gpuMallocHost(&p, bytes));
    }
    return p;
}

extern "C" void gpu_host_free(void *p)
{
    if (!p) return;
    const char *a = getenv("AIO_GPU_UM_ALLOC");
    if (bs.mode == GPU_MEM_UNIFIED && a && !strcmp(a, "system")) free(p);
    else if (bs.mode == GPU_MEM_UNIFIED) (void)gpuFree(p);
    else (void)gpuFreeHost(p);
}

extern "C" double gpu_h2d(const void *buf, size_t bytes)
{
    if (bytes > bs.n_in * sizeof(float)) bytes = bs.n_in * sizeof(float);
    CK(gpuEventRecord(bs.e0, bs.s));
    if (bs.mode == GPU_MEM_UNIFIED) {
        /* Zero copy: the kernel reads the host buffer.  The prefetch is a
         * migration on discrete GPUs and (nearly) free on an APU. */
        bs.in_cur = (float *)buf;
        if (!getenv("AIO_GPU_NO_PREFETCH")) {
            gpuError_t e = gpuPrefetch(buf, bytes, bs.dev, bs.s);
            if (e != gpuSuccess) (void)gpuGetLastError(); /* system memory: not prefetchable */
        }
    } else {
        CK(gpuMemcpyAsync(bs.d_in, buf, bytes, gpuMemcpyHostToDevice, bs.s));
        bs.in_cur = bs.d_in;
    }
    return elapsed();
}

extern "C" double gpu_d2h(void *buf, size_t bytes)
{
    if (bytes > bs.n_out * sizeof(float)) bytes = bs.n_out * sizeof(float);
    CK(gpuEventRecord(bs.e0, bs.s));
    CK(gpuMemcpyAsync(buf, bs.d_out, bytes, bs.mode == GPU_MEM_UNIFIED ? gpuMemcpyDefault : gpuMemcpyDeviceToHost, bs.s));
    return elapsed();
}

/* One unit = triad(out = in + 0.4*c) + dot(out, in) over n_in elements. */
extern "C" double gpu_bs_run(double units)
{
    long n = (long)(units + 0.5);
    size_t blocks = ceil_div(bs.n_in, TBSIZE);
    CK(gpuEventRecord(bs.e0, bs.s));
    for (long i = 0; i < n; i++) {
        triad_kernel<float><<<blocks, TBSIZE, 0, bs.s>>>(bs.d_out, bs.in_cur, bs.d_c, 0.4f, bs.n_in);
        dot_kernel<float><<<bs.dot_blocks, TBSIZE, 0, bs.s>>>(bs.d_out, bs.in_cur, bs.d_sum, bs.n_in);
    }
    CK(gpuGetLastError());
    if (n > 0) CK(gpuMemcpyAsync(bs.h_sum, bs.d_sum, bs.dot_blocks * sizeof(float), gpuMemcpyDeviceToHost, bs.s));
    double t = elapsed();
    if (n > 0) {
        double s = 0;
        for (int i = 0; i < bs.dot_blocks; i++) s += bs.h_sum[i];
        bs.last_dot = s;
    }
    return t;
}

extern "C" double gpu_bs_last_dot(void) { return bs.last_dot; }
