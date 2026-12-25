/* yield_sleep.c: LD_PRELOAD shim that turns some sched_yield calls into sleeps, to vary how a real
 * waiting thread splits its wait between polling and sleeping (results/p1/perlmutter-waitmodel/hdf5-real/).
 *
 * Cray MPICH's progress wait calls sched_yield on every turn (results/p1/perlmutter-10step/mpi-trace/), so a
 * thread waiting inside MPI polls without ever giving up its CPU.  With this shim, every AIO_YS_EVERY-th
 * sched_yield of a thread in scope becomes nanosleep(AIO_YS_SLEEP_NS); the others pass through.
 *
 *   AIO_YS_SLEEP_NS  sleep per replaced yield, ns (unset or 0: shim does nothing, only counts)
 *   AIO_YS_EVERY     replace every k-th yield (default 1 = all)
 *   AIO_YS_SCOPE     bg (default): only threads other than the process's main thread (the vol-async
 *                    Argobots thread in an async HDF5 run); all: every thread
 *   AIO_YS_LOG       file to append one line per process at exit:
 *                    pid,rank,yields_in_scope,yields_out_of_scope,sleeps,sleep_req_s,sleep_actual_s
 *
 *   cc -O2 -shared -fPIC -o libyieldsleep.so yield_sleep.c -ldl -lpthread
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static int (*real_yield)(void);
static long sleep_ns, every = 1;
static int scope_all, inited;
static unsigned long n_in, n_out, n_sleep;
static double t_req, t_act;
static __thread unsigned long my_count;

static void init(void)
{
    real_yield = (int (*)(void))dlsym(RTLD_NEXT, "sched_yield");
    const char *s = getenv("AIO_YS_SLEEP_NS");
    sleep_ns = s ? atol(s) : 0;
    s = getenv("AIO_YS_EVERY");
    every = s && atol(s) > 0 ? atol(s) : 1;
    s = getenv("AIO_YS_SCOPE");
    scope_all = s && !strcmp(s, "all");
    inited = 1;
}

static double mono(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + 1e-9 * t.tv_nsec;
}

int sched_yield(void)
{
    if (!inited) init();
    int in = scope_all || syscall(SYS_gettid) != getpid();
    if (!in) {
        __atomic_add_fetch(&n_out, 1, __ATOMIC_RELAXED);
        return real_yield();
    }
    __atomic_add_fetch(&n_in, 1, __ATOMIC_RELAXED);
    if (sleep_ns > 0 && ++my_count % every == 0) {
        struct timespec ts = {sleep_ns / 1000000000L, sleep_ns % 1000000000L};
        double a = mono();
        nanosleep(&ts, NULL);
        double b = mono();
        __atomic_add_fetch(&n_sleep, 1, __ATOMIC_RELAXED);
        /* doubles: updated without atomics; a rare lost update only blurs the log */
        t_req += sleep_ns * 1e-9;
        t_act += b - a;
        return 0;
    }
    return real_yield();
}

__attribute__((destructor)) static void done(void)
{
    const char *p = getenv("AIO_YS_LOG");
    if (!p || !*p) return;
    FILE *f = fopen(p, "a");
    if (!f) return;
    const char *r = getenv("SLURM_PROCID");
    fprintf(f, "%d,%s,%lu,%lu,%lu,%.6f,%.6f\n", (int)getpid(), r ? r : "", n_in, n_out, n_sleep, t_req, t_act);
    fclose(f);
}
