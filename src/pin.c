/* Thread placement for aio_bench.  Two ways, both off unless set:
 *
 *   AIO_PIN=iocore     main thread on the first CPU of the rank's mask, every
 *                      other thread on the remaining CPUs (older scripts).
 *   AIO_CPUMAP=m:b,... one entry per rank on the node, in local-rank order:
 *                      main thread on CPU m, every other thread of the process
 *                      (async VOL execution stream, BP5 writer, PDC progress
 *                      thread, MPI helpers) on CPUs b ("b" or "b1+b2").  m = b is
 *                      the shared placement.  scripts/eval/placement.py makes it.
 *                      m:b:o puts only threads created by the I/O library on b
 *                      and the rest (CUDA's own threads, for one) on o; the
 *                      library is AIO_IO_LIB, by default libabt, which runs the
 *                      async VOL.  For applications, see src/apptrace.c.
 *
 * The data managers start their threads at different times (PDC one per
 * transfer, BP5 one per step), so with AIO_CPUMAP this file interposes
 * pthread_create and every new thread moves itself before it runs any of its
 * own code.  pin_snapshot() records where the threads really are during the
 * run and pin_report() writes that out, so a run whose placement did not take
 * effect can be rejected. */
#define _GNU_SOURCE
#include "aio_bench.h"
#include <dirent.h>
#include <dlfcn.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

static int prank, plocal, mapped;
static cpu_set_t bg_set, other_set;
static int split; /* the map has a third field */
static int other_tid[256];
static volatile int others;
static char snap[4096];
static volatile int started; /* threads created through the wrapper */

typedef struct { void *(*fn)(void *); void *arg; int io; } tramp_t;

static void add_other(int tid)
{
    int i = __sync_fetch_and_add(&others, 1);
    if (i < 256) other_tid[i] = tid;
}

static int is_other(int tid)
{
    for (int i = 0; i < others && i < 256; i++)
        if (other_tid[i] == tid) return 1;
    return 0;
}

/* Was the thread created by code inside the I/O library? */
static int from_io_lib(void *caller)
{
    const char *lib = getenv("AIO_IO_LIB");
    Dl_info d;
    return dladdr(caller, &d) && d.dli_fname && strstr(d.dli_fname, lib && *lib ? lib : "libabt");
}

static void *tramp(void *p)
{
    tramp_t t = *(tramp_t *)p;
    free(p);
    if (mapped && split && !t.io) {
        add_other((int)syscall(SYS_gettid));
        sched_setaffinity(0, sizeof other_set, &other_set);
    } else if (mapped) sched_setaffinity(0, sizeof bg_set, &bg_set);
    __sync_fetch_and_add(&started, 1);
    return t.fn(t.arg);
}

int pthread_create(pthread_t *th, const pthread_attr_t *attr, void *(*fn)(void *), void *arg)
{
    static int (*real)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
    if (!real) real = (int (*)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *))dlsym(RTLD_NEXT, "pthread_create");
    tramp_t *t = malloc(sizeof *t);
    if (!t) return 11; /* EAGAIN */
    *t = (tramp_t){fn, arg, !split || from_io_lib(__builtin_return_address(0))};
    int rc = real(th, attr, tramp, t);
    if (rc) free(t);
    return rc;
}

static void cpus_of(int tid, char *out, size_t len)
{
    cpu_set_t s;
    size_t o = 0;
    out[0] = 0;
    if (sched_getaffinity(tid, sizeof s, &s)) return;
    if (CPU_COUNT(&s) > 8) { snprintf(out, len, "%d-cpus", CPU_COUNT(&s)); return; }
    for (int c = 0; c < CPU_SETSIZE && o + 8 < len; c++)
        if (CPU_ISSET(c, &s)) o += snprintf(out + o, len - o, "%s%d", o ? "+" : "", c);
}

static void cpu_list(const char *b, cpu_set_t *set) /* "3" or "3+4+5" */
{
    CPU_ZERO(set);
    for (; b; b = strchr(b, '+') ? strchr(b, '+') + 1 : NULL) CPU_SET(atoi(b), set);
}

/* Apply AIO_CPUMAP; call right after MPI_Init_thread. */
void pin_init(MPI_Comm comm)
{
    MPI_Comm node;
    MPI_Comm_rank(comm, &prank);
    MPI_Comm_split_type(comm, MPI_COMM_TYPE_SHARED, 0, MPI_INFO_NULL, &node);
    MPI_Comm_rank(node, &plocal);
    MPI_Comm_free(&node);
    const char *map = getenv("AIO_CPUMAP");
    if (!map || !*map) return;
    char *dup = strdup(map), *save, *e = strtok_r(dup, ",", &save);
    for (int i = 0; e && i < plocal; i++) e = strtok_r(NULL, ",", &save);
    char *colon = e ? strchr(e, ':') : NULL;
    if (!colon) {
        fprintf(stderr, "[pin] AIO_CPUMAP has no entry for local rank %d\n", plocal);
        MPI_Abort(comm, 7);
    }
    cpu_set_t ms;
    CPU_ZERO(&ms);
    CPU_SET(atoi(e), &ms);
    char *third = strchr(colon + 1, ':');
    if (third) *third++ = 0;
    cpu_list(colon + 1, &bg_set);
    if (third) { cpu_list(third, &other_set); split = 1; }
    DIR *d = opendir("/proc/self/task"); /* helpers MPI has already started */
    for (struct dirent *t; d && (t = readdir(d));) {
        int tid = atoi(t->d_name);
        if (tid <= 0 || tid == getpid()) continue;
        if (split) add_other(tid);
        sched_setaffinity(tid, sizeof bg_set, split ? &other_set : &bg_set);
    }
    if (d) closedir(d);
    if (sched_setaffinity(0, sizeof ms, &ms)) {
        fprintf(stderr, "[pin] local rank %d cannot run on CPU %d: not in the mask the launcher gave it\n", plocal, atoi(e));
        MPI_Abort(comm, 7);
    }
    mapped = 1;
    free(dup);
}

/* Remember every thread's CPUs now; call while the background I/O is running. */
void pin_snapshot(void)
{
    size_t o = 0;
    snap[0] = 0;
    DIR *d = opendir("/proc/self/task");
    for (struct dirent *t; d && (t = readdir(d));) {
        int tid = atoi(t->d_name);
        char c[128];
        if (tid <= 0 || o + 160 > sizeof snap) continue;
        cpus_of(tid, c, sizeof c);
        if (!c[0]) continue; /* exited since readdir: BP5 starts and ends a thread every step */
        o += snprintf(snap + o, sizeof snap - o, "%s%s=%s", o ? " " : "", tid == getpid() ? "main" : is_other(tid) ? "other" : "bg", c);
    }
    if (d) closedir(d);
}

/* One line per rank: rank, host, local rank, threads started so far, snapshot. */
void pin_report(const char *path, MPI_Comm comm)
{
    char line[4600], host[128] = "";
    int n;
    gethostname(host, sizeof host - 1);
    MPI_Comm_size(comm, &n);
    snprintf(line, sizeof line, "%d,%s,%d,%d,%s", prank, host, plocal, started, snap);
    char *all = prank ? NULL : malloc((size_t)n * sizeof line);
    MPI_Gather(line, sizeof line, MPI_CHAR, all, sizeof line, MPI_CHAR, 0, comm);
    if (prank) return;
    FILE *f = fopen(path, "w");
    if (f) {
        fprintf(f, "rank,host,local_rank,threads_started,threads\n");
        for (int i = 0; i < n; i++) fprintf(f, "%s\n", all + (size_t)i * sizeof line);
        fclose(f);
    }
    free(all);
}

/* Call from the main thread.  The first call remembers the rank's mask;
 * later calls also move threads created since then (the async VOL creates
 * its execution stream when HDF5 initializes), which inherit the main
 * thread's single CPU. */
void pin_threads(void)
{
    static cpu_set_t orig;
    static int have;
    const char *mode = getenv("AIO_PIN");
    if (!mode || strcmp(mode, "iocore")) return;
    if (!have) { sched_getaffinity(0, sizeof orig, &orig); have = 1; }
    cpu_set_t first, rest = orig;
    int c0 = -1;
    for (int c = 0; c < CPU_SETSIZE && c0 < 0; c++)
        if (CPU_ISSET(c, &orig)) c0 = c;
    CPU_ZERO(&first);
    CPU_SET(c0, &first);
    CPU_CLR(c0, &rest);
    if (!CPU_COUNT(&rest)) {
        if (prank == 0) fprintf(stderr, "AIO_PIN=iocore needs at least 2 CPUs per rank, leaving threads as they are\n");
        return;
    }
    sched_setaffinity(0, sizeof first, &first);
    DIR *d = opendir("/proc/self/task");
    for (struct dirent *e; d && (e = readdir(d));) {
        int tid = atoi(e->d_name);
        if (tid > 0 && tid != getpid()) sched_setaffinity(tid, sizeof rest, &rest);
    }
    if (d) closedir(d);
    if (prank == 0 && getenv("AIO_DEBUG")) {
        char cpus[1024];
        cpus_of(0, cpus, sizeof cpus);
        fprintf(stderr, "[pin] rank 0 main on CPU %s, other threads on the rest\n", cpus);
    }
}
