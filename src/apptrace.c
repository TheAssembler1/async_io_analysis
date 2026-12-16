/* Pin and time an application without changing how it runs: load it with
 * LD_PRELOAD.  It is built as libapptrace.so from this file and pin.c.
 *
 *   - After MPI_Init it applies AIO_CPUMAP (see pin.c), and it aborts if
 *     AIO_EXPECT_RANKS is set and wrong.
 *   - The application marks its phases with MPI_Pcontrol, which does nothing
 *     when this library is not loaded:
 *         MPI_Pcontrol(1)  a time step begins
 *         MPI_Pcontrol(2)  an I/O call begins   MPI_Pcontrol(3)  it returned
 *         MPI_Pcontrol(4)  the last time step is over, the final wait begins
 *         MPI_Pcontrol(5)  the final wait is over
 *   - H5ESwait is timed, to tell waiting for earlier I/O from issuing new I/O,
 *     and so are MPI-IO reads and writes, with the thread they ran on.
 *
 * At MPI_Finalize rank 0 writes AIO_STEPS_CSV, one line per step, the slowest
 * rank of each column, and AIO_PIN_REPORT.  Times are in seconds. */
#define _GNU_SOURCE
#include "aio_bench.h"
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

enum { WALL, IO, WAIT, BG, FG, NCOL };  /* BG, FG: MPI-IO time in background threads / in the main thread */
typedef struct { double v[NCOL], bytes; } step_t;
static step_t *st, tail;        /* tail: after the last step */
static int nst, cap, in_steps, finished;
static double t_step, t_io, t_tail;
static int on;

static int is_main(void) { return (int)syscall(SYS_gettid) == getpid(); }

static void after_init(void)
{
    int n, r;
    const char *e = getenv("AIO_EXPECT_RANKS");
    MPI_Comm_size(MPI_COMM_WORLD, &n);
    MPI_Comm_rank(MPI_COMM_WORLD, &r);
    if (e && atoi(e) != n) {
        fprintf(stderr, "[apptrace] %d ranks in MPI_COMM_WORLD, expected %s\n", n, e);
        MPI_Abort(MPI_COMM_WORLD, 8);
    }
    pin_init(MPI_COMM_WORLD);
    cap = 1 << 16;
    st = calloc(cap + 1, sizeof *st); /* fixed size: background threads write into it */
    on = st != NULL;
}

int MPI_Init(int *c, char ***v) { int rc = PMPI_Init(c, v); after_init(); return rc; }
int MPI_Init_thread(int *c, char ***v, int want, int *got) { int rc = PMPI_Init_thread(c, v, want, got); after_init(); return rc; }

static step_t *cur(void) { return in_steps && nst > 0 && nst <= cap ? &st[nst - 1] : &tail; }

int MPI_Pcontrol(const int what, ...)
{
    if (!on) return MPI_SUCCESS;
    double t = PMPI_Wtime();
    switch (what) {
    case 1:
        if (in_steps) cur()->v[WALL] = t - t_step;
        if (nst == cap) { fprintf(stderr, "[apptrace] more than %d steps\n", cap); MPI_Abort(MPI_COMM_WORLD, 9); }
        nst++; in_steps = 1; t_step = t;
        break;
    case 2: t_io = t; break;
    case 3:
        cur()->v[IO] += t - t_io;
        pin_snapshot(); /* the I/O library's threads exist by now; the last call wins */
        break;
    case 4:
        if (in_steps) cur()->v[WALL] = t - t_step;
        in_steps = 0; t_tail = t;
        break;
    case 5: tail.v[WALL] = tail.v[IO] = t - t_tail; finished = 1; break;
    }
    return MPI_SUCCESS;
}

/* hid_t is int64_t, herr_t int, hbool_t bool: the HDF5 1.14 ABI */
int H5ESwait(int64_t es, uint64_t timeout, size_t *n, _Bool *failed)
{
    static int (*real)(int64_t, uint64_t, size_t *, _Bool *);
    if (!real) real = (int (*)(int64_t, uint64_t, size_t *, _Bool *))dlsym(RTLD_NEXT, "H5ESwait");
    double t = PMPI_Wtime();
    int rc = real(es, timeout, n, failed);
    if (on) cur()->v[WAIT] += PMPI_Wtime() - t;
    if (rc < 0 || (failed && *failed)) { fprintf(stderr, "[apptrace] an asynchronous HDF5 operation failed\n"); MPI_Abort(MPI_COMM_WORLD, 10); }
    return rc;
}

static void mpiio(double t, int count, MPI_Datatype dt)
{
    int sz;
    if (!on) return;
    PMPI_Type_size(dt, &sz);
    step_t *s = cur();
    s->v[is_main() ? FG : BG] += PMPI_Wtime() - t;
    s->bytes += (double)sz * count;
}

#define WRAP(name, args, call, n, dt) \
    int MPI_File_##name args { double t = PMPI_Wtime(); int rc = PMPI_File_##name call; mpiio(t, n, dt); return rc; }
WRAP(write_at, (MPI_File f, MPI_Offset o, const void *b, int n, MPI_Datatype d, MPI_Status *s), (f, o, b, n, d, s), n, d)
WRAP(write_at_all, (MPI_File f, MPI_Offset o, const void *b, int n, MPI_Datatype d, MPI_Status *s), (f, o, b, n, d, s), n, d)
WRAP(read_at, (MPI_File f, MPI_Offset o, void *b, int n, MPI_Datatype d, MPI_Status *s), (f, o, b, n, d, s), n, d)
WRAP(read_at_all, (MPI_File f, MPI_Offset o, void *b, int n, MPI_Datatype d, MPI_Status *s), (f, o, b, n, d, s), n, d)

int MPI_Finalize(void)
{
    const char *csv = getenv("AIO_STEPS_CSV"), *pins = getenv("AIO_PIN_REPORT");
    int r, lo, hi;
    if (on && finished) {
        on = 0;
        PMPI_Comm_rank(MPI_COMM_WORLD, &r);
        PMPI_Allreduce(&nst, &lo, 1, MPI_INT, MPI_MIN, MPI_COMM_WORLD);
        PMPI_Allreduce(&nst, &hi, 1, MPI_INT, MPI_MAX, MPI_COMM_WORLD);
        if (lo != hi) { fprintf(stderr, "[apptrace] ranks disagree on the number of steps\n"); MPI_Abort(MPI_COMM_WORLD, 11); }
        st[nst] = tail;
        double *mx = calloc((size_t)(nst + 1) * NCOL, sizeof *mx), *a = malloc((size_t)(nst + 1) * NCOL * sizeof *a);
        double *by = calloc(nst + 1, sizeof *by), *b = malloc((size_t)(nst + 1) * sizeof *b);
        for (int i = 0; i <= nst; i++) { memcpy(a + i * NCOL, st[i].v, sizeof st[i].v); b[i] = st[i].bytes; }
        PMPI_Reduce(a, mx, (nst + 1) * NCOL, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
        PMPI_Reduce(b, by, nst + 1, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
        FILE *f = r == 0 && csv ? fopen(csv, "w") : NULL;
        if (f) {
            fprintf(f, "step,wall,io,es_wait,mpiio_background,mpiio_main,bytes\n");
            for (int i = 0; i <= nst; i++)
                fprintf(f, "%s%.0d,%.6f,%.6f,%.6f,%.6f,%.6f,%.0f\n", i == nst ? "end" : "", i == nst ? 0 : i + 1, mx[i * NCOL + WALL], mx[i * NCOL + IO],
                        mx[i * NCOL + WAIT], mx[i * NCOL + BG], mx[i * NCOL + FG], by[i]);
            fclose(f);
        }
        if (pins) pin_report(pins, MPI_COMM_WORLD);
    }
    return PMPI_Finalize();
}
