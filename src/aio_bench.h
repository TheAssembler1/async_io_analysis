/* aio_bench: compute/I-O epoch benchmark for evaluating asynchronous I/O
 * with public compute kernels paired with public I/O patterns.
 * Shared declarations. */
#ifndef AIO_BENCH_H
#define AIO_BENCH_H

#include <math.h>
#include <mpi.h>
#include <stddef.h>
#include <stdint.h>

double now(void);
/* MPI_Info with ROMIO hints from AIO_ROMIO_HINTS="key=val,key=val" (or MPI_INFO_NULL). */
MPI_Info romio_hints(void);

/* ------------------------------------------------------- I/O patterns -- */
/* A step of every pattern is a set of 1-D variables; each rank owns one
 * contiguous block of n elements of every variable (global extent
 * n * nranks, offset n * rank), as in h5bench VPIC-IO / BD-CATS-IO. */
typedef enum { V_FLOAT, V_INT, V_DOUBLE } vtype_t;

typedef struct io_var {
    const char *name;
    vtype_t type;
} io_var;

typedef enum {
    P_VPIC,    /* VPIC-IO write: 8 particle fields (h5bench)              */
    P_BDCATS,  /* BD-CATS-IO read: all 8 VPIC fields, prefetch step i+1   */
    P_RESTART, /* restart read: one checkpoint array, read during step i  */
    P_MIXED,   /* VPIC-IO + BD-CATS-IO: read step i while i+1 is written  */
} pattern_t;

#define IO_MAXVARS 8

/* Data-manager internals observable at the API, per step and rank.  The
 * harness sets every field to NaN at the start of a step (NaN = not
 * applicable / not measured, written as an empty CSV field); backends add
 * with io_stat_add.  See bench/synthetic/README.md "Root-cause columns". */
typedef struct io_stats {
    double pending_at_issue; /* hdf5: H5ESget_count of the event set before issuing */
    double queued_ops;       /* hdf5: H5ESget_count after issuing; pdc: transfer requests started */
    double a2_begin_s;       /* adios2: seconds in BeginStep (blocks on the previous async write) */
    double a2_puts_s;        /* adios2: seconds in Put (+ PerformPuts in async mode: copy into the BP5 buffer) */
    double a2_end_s;         /* adios2: seconds in EndStep */
    double memcpy_bytes;     /* bytes the DM copies in this process (estimate, see backends) */
} io_stats;
#define IO_STATS_N (sizeof(io_stats) / sizeof(double))
static inline void io_stat_add(double *x, double v) { *x = isnan(*x) ? v : *x + v; }

typedef struct io_ctx {
    MPI_Comm comm;
    int rank, nranks;
    int async;         /* 0 = blocking, 1 = asynchronous */
    int durable;       /* 1 = a write step completes only when its data is on the device */
    const char *dir;   /* directory holding the file / container */
    const char *fname; /* file stem: "vpic" or "restart" */
    int nvars;
    const io_var *vars;
    size_t n;          /* elements per rank per variable */
    void *priv;        /* backend state */
    io_stats st;       /* this step's DM internals (reset by the harness) */
} io_ctx;

enum { IO_WRITE = 1, IO_READ = 2, IO_RDWR = 3 };



size_t vtype_size(vtype_t t);
size_t step_bytes(const io_ctx *c); /* bytes per rank per step */

typedef struct io_backend {
    const char *name;
    /* Open (IO_WRITE: create), (IO_READ: existing), (IO_RDWR: create, then
     * write and read back).  Return nonzero if unavailable. */
    int  (*open)(io_ctx *c, int how);
    /* Start writing step `step` from bufs[v] (n elements each).  Blocking
     * backends return when the data is written; asynchronous ones may
     * return at once, and bufs must stay untouched until write_wait. */
    void (*write_issue)(io_ctx *c, int step, void *const *bufs);
    void (*write_wait)(io_ctx *c);
    /* Start reading step `step` into bufs[v]; data is valid after read_wait. */
    void (*read_issue)(io_ctx *c, int step, void *const *bufs);
    void (*read_wait)(io_ctx *c);
    void (*close)(io_ctx *c);
    /* Optional hints bracketing the compute phase (ADIOS2 "Guided" mode). */
    void (*compute_begin)(io_ctx *c);
    void (*compute_end)(io_ctx *c);
} io_backend;

extern const io_backend io_hdf5, io_adios2, io_pdc;

/* -------------------------------------------------------------- kernels -- */
typedef enum {
    K_NONE,      /* no compute: I/O only */
    K_SLEEP,     /* nanosleep: yields core, no resources */
    K_SPIN,      /* integer ALU loop: one core, no memory traffic */
    K_DGEMM,     /* mt-dgemm (LANL/NERSC APEX): cblas_dgemm, unit = one multiply */
    K_STREAM,    /* McCalpin STREAM triad: unit = one triad sweep */
    K_HALO,      /* miniGhost BSPMA 3D7PT: unit = one miniGhost time step */
    K_GPU_SPIN,  /* GPU kernel, host spin-waits */
    K_GPU_BLOCK, /* GPU kernel, host blocks in the driver */
    K_GPU_DGEMM, /* cuBLAS/hipBLAS DGEMM on the GPU, unit = one N x N multiply; host blocks */
    K_EP,        /* NPB EP-style: LCG + Marsaglia polar Gaussian pairs, unit = 2^16 pairs */
    K_NKERNELS
} kernel_t;

extern const char *kernel_names[K_NKERNELS];

/* Problem-size knobs (command line). */
typedef struct kernel_params {
    int dgemm_n;      /* mt-dgemm matrix order N (default 256, mt-dgemm default) */
    long stream_n;    /* STREAM_ARRAY_SIZE per rank (default 4M doubles = 32 MiB/array) */
    int mg_n;         /* miniGhost local NX=NY=NZ (default 100, miniGhost default) */
    int mg_vars;      /* miniGhost NVARS (default 5, miniGhost default) */
} kernel_params;
extern kernel_params kparams;

int    kernel_parse(const char *s);
void   kernel_setup(kernel_t k, MPI_Comm comm, size_t io_bytes);
/* Run `units` of work of kernel k.  For K_SLEEP, units is microseconds. */
void   kernel_run(kernel_t k, double units);
/* Make the latest results available in host buffer `out` (GPU: D2H copy). */
void   kernel_output(kernel_t k, void *out, size_t bytes);
void   kernel_teardown(kernel_t k);

/* Vendored public kernels (src/kernels/, see SOURCES.md). */
void mtdgemm_setup(int n);
void mtdgemm_run(long repeats);
void stream_setup(long n);
void stream_triad_run(long ntimes);
void minighost_setup(MPI_Comm comm, int n, int nvars);
void minighost_run(long tsteps);
/* Cumulative seconds spent in MPI (halo posting + Waitany + Allreduce) and in
 * minighost_run in total (stencil/pack/unpack/sum = run - mpi). */
void minighost_times(double *mpi_s, double *run_s, double *allred_s);
double stream_bytes_per_sweep(void);
void ep_setup(int rank);
void ep_run(long batches);
/* Memory bytes one work unit moves by the kernel's own accounting (STREAM:
 * 24 B/element); 0 if not modelled. */
double kernel_bytes_per_unit(kernel_t k);

/* GPU entry points (gpu_kernels.cu / gpu_*.c, or gpu_stub.c without a GPU). */
int  gpu_available(void);
void gpu_setup(int blocking_sync, size_t bytes);
void gpu_run(double units);
void gpu_output(void *out, size_t bytes);
void gpu_teardown(void);
/* GPU DGEMM (gpu_kernels.cu: cublasDgemm / hipblasDgemm).  Order N from AIO_GPU_DGEMM_N
 * (default 4096); output = D2H copy of the first `bytes` of a device buffer that starts
 * with C.  gpu_dgemm_setup returns 0 on success. */
int  gpu_dgemm_setup(size_t bytes);
void gpu_dgemm_run(double units);
void gpu_dgemm_output(void *out, size_t bytes);
void gpu_dgemm_teardown(void);

#endif
