/* aio_metrics: root-cause measurements shared by aio_bench (src/) and
 * gpu_dlio (bench/gpu/).  No dependency on aio_bench.h.
 *
 * Counters of the calling (main) thread, read only at phase boundaries:
 *   perf_event_open (no PAPI): cycles, instructions, cache-misses (LLC),
 *     task-clock, context-switches, cpu-migrations, one event group, one
 *     read() per snapshot.  Unavailable events (no PMU, perf_event_paranoid,
 *     seccomp) read as NaN and are written as empty CSV fields.
 *   CLOCK_THREAD_CPUTIME_ID / CLOCK_PROCESS_CPUTIME_ID: main-thread CPU and
 *     CPU of all other threads of the process (async VOL Argobots thread,
 *     ADIOS2 writer thread, MPI/Mercury progress threads, ...).
 *   getrusage(RUSAGE_THREAD): voluntary / involuntary context switches.
 * AIO_COUNTERS=0 disables all counters (columns empty; timestamps stay). */
#ifndef AIO_METRICS_H
#define AIO_METRICS_H

#include <mpi.h>
#include <stdio.h>

enum {
    CTR_MAIN_CPU,  /* s, main thread CPU (user+sys) */
    CTR_BG_CPU,    /* s, CPU of all other threads of this process */
    CTR_VCSW,      /* main thread voluntary context switches (blocked/yielded) */
    CTR_IVCSW,     /* main thread involuntary context switches (preempted) */
    CTR_CYCLES,    /* perf: cycles */
    CTR_INSTR,     /* perf: instructions */
    CTR_LLC,       /* perf: cache-misses (last-level cache) */
    CTR_TASKCLK,   /* perf: task-clock, s on CPU */
    CTR_CTXSW,     /* perf: context-switches */
    CTR_MIGR,      /* perf: cpu-migrations */
    CTR_N
};
extern const char *const ctr_names[CTR_N];

typedef struct { double v[CTR_N]; } ctr_snap; /* cumulative raw values */

/* Open the counters for the calling thread (call from the main thread).
 * Reads AIO_COUNTERS; rank 0 logs what is available once. */
void ctr_init(int rank);
void ctr_finalize(void);
int ctr_enabled(void);
/* "perf-hw+sw", "perf-sw", "rusage" or "off". */
const char *ctr_status(void);
void ctr_read(ctr_snap *s);
/* acc[i] += b[i] - a[i] (NaN propagates; bg CPU = process - main thread). */
void ctr_accum(double *acc, const ctr_snap *a, const ctr_snap *b);
void ctr_nan(double *acc); /* acc[0..CTR_N) = NaN if counters are off, else 0 */

double rt_now(void); /* CLOCK_REALTIME seconds (join key with node samplers) */

/* ------------------------------------------------------- metric tables -- */
/* A table of per-rank, per-step values: local[step * ncol + col].  Rank 0
 * gathers all ranks and writes the per-rank CSV and aggregates per step. */
typedef enum { AGG_MAX, AGG_MIN, AGG_SUM, AGG_NONE } agg_t;
typedef struct { const char *name; agg_t agg; } mcol;

/* Gather local tables (steps * ncol doubles per rank) to rank 0; returns a
 * malloc'ed nranks * steps * ncol array on rank 0, NULL elsewhere.  Also
 * gathers host names (*hosts: nranks * MPI_MAX_PROCESSOR_NAME chars) and
 * pids on rank 0. */
double *mt_gather(const double *local, int steps, int ncol, MPI_Comm comm, char **hosts, int **pids);
#define MT(all, r, s, c, steps, ncol) (all)[((size_t)(r) * (steps) + (s)) * (ncol) + (c)]
/* Aggregate column c of step s over ranks, ignoring NaN (NaN if all are). */
double mt_agg(const double *all, int nranks, int steps, int ncol, int s, int c, agg_t op);
/* Rank holding the maximum of column c at step s (-1 if none). */
int mt_argmax(const double *all, int nranks, int steps, int ncol, int s, int c);
/* CSV value: empty for NaN; t_* (absolute times) with %.6f; else %.10g. */
void mt_put(FILE *f, const char *name, double v);
/* Mean over steps [first, steps) of per-step values v[s], ignoring NaN. */
double mt_mean(const double *v, int steps, int first);
/* Write "step,rank,host,pid,<cols...>" rows (step x rank). */
int mt_write_ranks(const char *path, const mcol *cols, int ncol, const double *all, int nranks, int steps,
                   const char *hosts, const int *pids);
/* Default per-rank CSV path from a steps CSV path: x.steps.csv -> x.ranks.csv. */
void mt_ranks_path(const char *steps_csv, char *out, size_t n);

#endif
