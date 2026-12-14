/* Compute surrogates.  Each kernel performs a fixed amount of work per unit,
 * so that interference shows up as a longer compute phase (a time-based
 * busy-wait or sleep cannot be slowed down). */
#define _GNU_SOURCE
#include "aio_bench.h"
#include <cblas.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

const char *kernel_names[K_NKERNELS] = {
    "none", "sleep", "spin", "dgemm", "stream", "halo", "heat", "gpu-spin", "gpu-block", "net",
    "allreduce"};

int kernel_parse(const char *s)
{
    for (int k = 0; k < K_NKERNELS; k++)
        if (!strcmp(s, kernel_names[k])) return k;
    return -1;
}

/* Problem sizes, so that each kernel can be dialed in per machine without a
 * rebuild.  Defaults are the sizes of the earlier runs. */
static long tune(const char *var, long def)
{
    const char *e = getenv(var);
    return e && atol(e) > 0 ? atol(e) : def;
}

/* ---- spin ---- */
static volatile uint64_t spin_sink;

static void run_spin(double units)
{
    uint64_t x = 88172645463325252ULL, n = (uint64_t)(units * 1e6);
    for (uint64_t i = 0; i < n; i++) { /* xorshift: register-only ALU work */
        x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    }
    spin_sink = x;
}

/* ---- dgemm: three N x N matrices, AIO_GEMM_N (128: 384 KiB, stays in a
 * core's caches; 256, used until Nov 2026, spills where the L3 share is under ~4 MiB) ---- */
static long gemm_n;
static double *ga, *gb, *gc;

static void run_dgemm(double units)
{
    long n = (long)(units + 0.5);
    for (long i = 0; i < n; i++)
        cblas_dgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans, gemm_n, gemm_n, gemm_n,
                    1.0, ga, gemm_n, gb, gemm_n, 0.5, gc, gemm_n);
}

/* ---- STREAM triad: 3 arrays of AIO_STREAM_MB each (32), far beyond the LLC share ---- */
static long stream_n;
static double *sa, *sb, *sc;

static void run_stream(double units)
{
    long n = (long)(units + 0.5);
    const double s = 3.0;
    double *restrict a = sa, *restrict b = sb, *restrict c = sc;
    for (long r = 0; r < n; r++) {
        for (long i = 0; i < stream_n; i++) a[i] = b[i] + s * c[i];
        __asm__ volatile("" ::: "memory");
    }
}

/* ---- 3-D Cartesian neighbours shared by halo and heat ---- */
static MPI_Comm cart;
static int nbr[6]; /* -x +x -y +y -z +z */

static void setup_cart(MPI_Comm comm)
{
    int n, dims[3] = {0, 0, 0}, periods[3] = {1, 1, 1};
    MPI_Comm_size(comm, &n);
    MPI_Dims_create(n, 3, dims);
    MPI_Cart_create(comm, 3, dims, periods, 0, &cart);
    for (int d = 0; d < 3; d++) MPI_Cart_shift(cart, d, 1, &nbr[2 * d], &nbr[2 * d + 1]);
}

/* ---- halo: 6 faces of AIO_HALO_KB each (512: 256x256 doubles) + 8-byte allreduce ---- */
static long halo_face;
static double *hsend, *hrecv;

static void exchange(double *send, double *recv, int count)
{
    MPI_Request rq[12];
    for (int f = 0; f < 6; f++) {
        MPI_Irecv(recv + (size_t)f * count, count, MPI_DOUBLE, nbr[f], f ^ 1, cart, &rq[f]);
        MPI_Isend(send + (size_t)f * count, count, MPI_DOUBLE, nbr[f], f, cart, &rq[6 + f]);
    }
    MPI_Waitall(12, rq, MPI_STATUSES_IGNORE);
}

static void run_halo(double units)
{
    long n = (long)(units + 0.5);
    for (long i = 0; i < n; i++) {
        exchange(hsend, hrecv, halo_face);
        double v = hrecv[i % halo_face], s;
        MPI_Allreduce(&v, &s, 1, MPI_DOUBLE, MPI_SUM, cart);
        hsend[0] = s * 1e-9;
    }
}

/* ---- heat: 7-point Jacobi on a 128^3 block with ghost cells ---- */
#define HN 128
#define HS (HN + 2)
#define IDX(i, j, k) (((size_t)(i) * HS + (j)) * HS + (k))
static double *u0, *u1, *fsend, *frecv;

static void heat_halo(double *u)
{
    const int F = HN * HN;
    for (int a = 0; a < HN; a++)
        for (int b = 0; b < HN; b++) {
            int o = a * HN + b;
            fsend[0 * F + o] = u[IDX(1, a + 1, b + 1)];
            fsend[1 * F + o] = u[IDX(HN, a + 1, b + 1)];
            fsend[2 * F + o] = u[IDX(a + 1, 1, b + 1)];
            fsend[3 * F + o] = u[IDX(a + 1, HN, b + 1)];
            fsend[4 * F + o] = u[IDX(a + 1, b + 1, 1)];
            fsend[5 * F + o] = u[IDX(a + 1, b + 1, HN)];
        }
    exchange(fsend, frecv, F);
    for (int a = 0; a < HN; a++)
        for (int b = 0; b < HN; b++) {
            int o = a * HN + b;
            u[IDX(0, a + 1, b + 1)]      = frecv[0 * F + o];
            u[IDX(HN + 1, a + 1, b + 1)] = frecv[1 * F + o];
            u[IDX(a + 1, 0, b + 1)]      = frecv[2 * F + o];
            u[IDX(a + 1, HN + 1, b + 1)] = frecv[3 * F + o];
            u[IDX(a + 1, b + 1, 0)]      = frecv[4 * F + o];
            u[IDX(a + 1, b + 1, HN + 1)] = frecv[5 * F + o];
        }
}

static void run_heat(double units)
{
    long n = (long)(units + 0.5);
    const double c = 1.0 / 7.0;
    for (long it = 0; it < n; it++) {
        heat_halo(u0);
        for (int i = 1; i <= HN; i++)
            for (int j = 1; j <= HN; j++)
                for (int k = 1; k <= HN; k++)
                    u1[IDX(i, j, k)] = c * (u0[IDX(i, j, k)] + u0[IDX(i - 1, j, k)] +
                                            u0[IDX(i + 1, j, k)] + u0[IDX(i, j - 1, k)] +
                                            u0[IDX(i, j + 1, k)] + u0[IDX(i, j, k - 1)] +
                                            u0[IDX(i, j, k + 1)]);
        double *t = u0; u0 = u1; u1 = t;
    }
}

/* ---- net: every rank sends 8 MiB to the same local rank on the next node
 * and receives from the previous one, so with more than one node all of it
 * crosses the interconnect and every NIC sends and receives at once.  On a
 * single node the partner is half the ranks away (shared memory). */
#define NET_N (1L << 20)
static double *nsend, *nrecv;
static int net_to, net_from;
static MPI_Comm net_comm;

static void setup_net(MPI_Comm comm)
{
    MPI_Comm node;
    int rank, n, per_node, shift;
    MPI_Comm_dup(comm, &net_comm);
    MPI_Comm_rank(comm, &rank);
    MPI_Comm_size(comm, &n);
    MPI_Comm_split_type(comm, MPI_COMM_TYPE_SHARED, 0, MPI_INFO_NULL, &node);
    MPI_Comm_size(node, &per_node);
    MPI_Comm_free(&node);
    shift = per_node < n ? per_node : n / 2;
    net_to = (rank + shift) % n;
    net_from = (rank - shift + n) % n;
}

static void run_net(double units)
{
    long n = (long)(units + 0.5);
    for (long i = 0; i < n; i++)
        MPI_Sendrecv(nsend, NET_N, MPI_DOUBLE, net_to, 7, nrecv, NET_N, MPI_DOUBLE, net_from, 7,
                     net_comm, MPI_STATUS_IGNORE);
}

/* ---- allreduce: sums of AIO_RED_BYTES (8) back to back; every rank waits for the slowest ---- */
static MPI_Comm red_comm;
static long red_n;
static double *red_in, *red_out;

static void run_allreduce(double units)
{
    long n = (long)(units + 0.5) * 100; /* 100 per unit: a single one is microseconds */
    for (long i = 0; i < n; i++) {
        MPI_Allreduce(red_in, red_out, red_n, MPI_DOUBLE, MPI_SUM, red_comm);
        red_in[0] = red_out[0] * 1e-9;
    }
}

static double *xalloc(size_t n)
{
    double *p = NULL;
    if (posix_memalign((void **)&p, 64, n * sizeof(double))) MPI_Abort(MPI_COMM_WORLD, 1);
    for (size_t i = 0; i < n; i++) p[i] = 1.0 + (double)(i % 97) * 1e-3;
    return p;
}

void kernel_setup(kernel_t k, MPI_Comm comm, size_t io_bytes)
{
    switch (k) {
    case K_DGEMM:
        gemm_n = tune("AIO_GEMM_N", 128);
        ga = xalloc(gemm_n * gemm_n); gb = xalloc(gemm_n * gemm_n); gc = xalloc(gemm_n * gemm_n);
        break;
    case K_STREAM:
        stream_n = tune("AIO_STREAM_MB", 32) << 17;
        sa = xalloc(stream_n); sb = xalloc(stream_n); sc = xalloc(stream_n);
        break;
    case K_HALO:
        setup_cart(comm);
        halo_face = tune("AIO_HALO_KB", 512) * 128;
        hsend = xalloc(6 * halo_face); hrecv = xalloc(6 * halo_face);
        break;
    case K_HEAT:
        setup_cart(comm);
        u0 = xalloc((size_t)HS * HS * HS); u1 = xalloc((size_t)HS * HS * HS);
        fsend = xalloc(6 * HN * HN); frecv = xalloc(6 * HN * HN);
        break;
    case K_NET:
        setup_net(comm);
        nsend = xalloc(NET_N); nrecv = xalloc(NET_N);
        break;
    case K_ALLREDUCE:
        MPI_Comm_dup(comm, &red_comm);
        red_n = (tune("AIO_RED_BYTES", 8) + 7) / 8;
        red_in = xalloc(red_n); red_out = xalloc(red_n);
        break;
    case K_GPU_SPIN:
    case K_GPU_BLOCK:
        if (!gpu_available()) {
            fprintf(stderr, "aio_bench: built without CUDA or no GPU found\n");
            MPI_Abort(MPI_COMM_WORLD, 2);
        }
        gpu_setup(k == K_GPU_BLOCK, io_bytes);
        break;
    default:
        break;
    }
}

void kernel_run(kernel_t k, double units)
{
    switch (k) {
    case K_SLEEP: {
        struct timespec ts = {(time_t)(units / 1e6), (long)(((uint64_t)units % 1000000) * 1000)};
        while (nanosleep(&ts, &ts)) ;
        break;
    }
    case K_SPIN:   run_spin(units); break;
    case K_DGEMM:  run_dgemm(units); break;
    case K_STREAM: run_stream(units); break;
    case K_HALO:   run_halo(units); break;
    case K_HEAT:   run_heat(units); break;
    case K_NET:    run_net(units); break;
    case K_ALLREDUCE: run_allreduce(units); break;
    case K_GPU_SPIN:
    case K_GPU_BLOCK: gpu_run(units); break;
    default: break;
    }
}

void kernel_output(kernel_t k, void *out, size_t bytes)
{
    if (k == K_GPU_SPIN || k == K_GPU_BLOCK) gpu_output(out, bytes);
    else ((volatile char *)out)[0] ^= 1; /* host data is already in place */
}

void kernel_teardown(kernel_t k)
{
    if (k == K_GPU_SPIN || k == K_GPU_BLOCK) gpu_teardown();
}

/* Work in one unit, counted from the source: what the profile checks against. */
kernel_cost kernel_unit_cost(kernel_t k)
{
    kernel_cost c = {0, 0, 0};
    switch (k) {
    case K_DGEMM:  c.flops = 2.0 * gemm_n * gemm_n * gemm_n; c.footprint = 24.0 * gemm_n * gemm_n; break;
    case K_STREAM: c.flops = 2.0 * stream_n; c.footprint = 24.0 * stream_n;
                   c.mem_bytes = 32.0 * stream_n; break; /* 2 loads + store with write-allocate */
    case K_HALO:   c.footprint = 96.0 * halo_face; break;
    case K_HEAT:   c.flops = 7.0 * HN * HN * HN; c.footprint = 16.0 * HS * HS * HS;
                   c.mem_bytes = 24.0 * HN * HN * HN; break;
    case K_NET:    c.footprint = 16.0 * NET_N; break;
    case K_ALLREDUCE: c.footprint = 16.0 * red_n; break;
    default: break;
    }
    return c;
}
