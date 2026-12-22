/* waitloop: does compute slowdown follow how a background thread waits?
 *
 * Every MPI rank runs a compute kernel (src/kernels.c: dgemm or stream, fixed work per unit) on its
 * main thread and one background thread pinned to AIO_ASYNC_CPU (set by bench/common/aio_bind.sh
 * for the placement: shared core, SMT sibling or a reserved core).  Per step the background thread
 *   1. does a fixed active part A: memcpy passes over a buffer (fixed work, calibrated alone), then
 *   2. waits a fixed wall-clock time W, in one of these ways:
 *        none            no wait (A only)
 *        block           pthread_cond_timedwait until the deadline (one sleep, no polling)
 *        poll:P:d        loop: busy-poll an atomic flag for d*P us, then clock_nanosleep (1-d)*P us
 *                        (d = 1: pure spin; d = 0: sleep P us per loop, check, sleep again)
 *      and records its CPU time (CLOCK_THREAD_CPUTIME_ID), loop count and the measured time spent
 *      polling and sleeping -> measured d = poll / (poll + sleep), and d_cpu = wait CPU / W.
 * The model (paper sec. 3.6, Eq. 2) predicts compute slowdown = s_a * (A + d*W).
 *
 * For each wait config the program runs, in the same allocation:
 *   thread  : background thread alone (main thread blocked in pthread_cond_wait, no compute)
 *   combined: compute + background thread started together at the start of every step
 * and compute-alone baselines ("base") wherever they appear in --configs.
 * Compute per step is calibrated (all ranks, alone) to --comp-s seconds, long enough that the
 * background cycle (A stretched by sharing, plus W) ends inside the compute phase.
 *
 * Output: <out>.csv, one row per (config, phase, step) with means over ranks, and <out>.bind.csv
 * (rank, host, main cpu, async cpu, cpus seen by sched_getcpu on each thread).
 */
#define _GNU_SOURCE
#include "aio_bench.h"
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/prctl.h>
#include <unistd.h>

static double mono(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + 1e-9 * t.tv_nsec; }
double now(void) { return mono(); }  /* used by src/kernels/minighost_bspma.c */
static double tcpu(void) { struct timespec t; clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t); return t.tv_sec + 1e-9 * t.tv_nsec; }

enum { W_NONE, W_BLOCK, W_POLL, W_YIELD };
typedef struct { char name[48]; int base, mode; double period_us, duty; int csleep_n; double csleep_ms; } wcfg;

/* ---- background thread ---- */
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv_start, cv_done, cv_wait;  /* cv_wait: CLOCK_MONOTONIC, never signalled */
static int go_seq = 0, done_seq = 0, quit = 0;
static wcfg cur;
static long a_passes = 1;
static double wait_s = 2.5;
static size_t buf_bytes = 8u << 20;
static char *bsrc, *bdst;
static atomic_int flag;           /* the polled "completion" flag; never set during the wait */
static int async_cpu = -1, seen_async_cpu = -1;
static volatile uint64_t sink;

typedef struct { double a_wall, a_cpu, w_wall, w_cpu, poll, sleep; long loops; } tstat;
static tstat ts;

static void active_part(long passes)
{
    for (long p = 0; p < passes; p++) {
        memcpy(bdst, bsrc, buf_bytes);
        sink += (uint64_t)bdst[(p * 4099) % buf_bytes];
        bsrc[(p * 131) % buf_bytes] ^= 1;
    }
}

static void do_wait(tstat *s)
{
    double t0 = mono(), dl = t0 + wait_s;
    if (cur.mode == W_BLOCK) {
        struct timespec abs; clock_gettime(CLOCK_MONOTONIC, &abs);
        double d = wait_s; abs.tv_sec += (time_t)d; abs.tv_nsec += (long)((d - (time_t)d) * 1e9);
        if (abs.tv_nsec >= 1000000000L) { abs.tv_sec++; abs.tv_nsec -= 1000000000L; }
        pthread_mutex_lock(&mu);
        while (mono() < dl) { s->loops++; if (pthread_cond_timedwait(&cv_wait, &mu, &abs) == ETIMEDOUT) break; }
        pthread_mutex_unlock(&mu);
        s->sleep += mono() - t0;
    } else if (cur.mode == W_YIELD) {  /* spin, but give the CPU away on every check */
        double t = t0;
        while (t < dl) { s->loops++; if (atomic_load_explicit(&flag, memory_order_acquire)) break; sched_yield(); t = mono(); }
        s->poll += t - t0;
    } else if (cur.mode == W_POLL) {
        double tp = cur.duty * cur.period_us * 1e-6, tsl = (1.0 - cur.duty) * cur.period_us * 1e-6;
        double t = t0;
        while (t < dl) {
            s->loops++;
            if (tp > 0) {
                double pe = t + tp < dl ? t + tp : dl, t1;
                do { if (atomic_load_explicit(&flag, memory_order_acquire)) break; t1 = mono(); } while (t1 < pe);
                t1 = mono(); s->poll += t1 - t; t = t1;
            }
            if (tsl > 0 && t < dl) {
                double sl = t + tsl < dl ? tsl : dl - t;
                struct timespec r = {(time_t)sl, (long)((sl - (time_t)sl) * 1e9)};
                clock_nanosleep(CLOCK_MONOTONIC, 0, &r, NULL);
                double t1 = mono(); s->sleep += t1 - t; t = t1;
            }
        }
    }
    s->w_wall = mono() - t0;
}

static void *bg_main(void *arg)
{
    (void)arg;
    if (async_cpu >= 0) {
        cpu_set_t m; CPU_ZERO(&m); CPU_SET(async_cpu, &m);
        pthread_setaffinity_np(pthread_self(), sizeof m, &m);
    }
    int seen = 0;
    pthread_mutex_lock(&mu);
    for (;;) {
        while (go_seq == seen && !quit) pthread_cond_wait(&cv_start, &mu);
        if (quit) break;
        seen = go_seq;
        pthread_mutex_unlock(&mu);
        tstat s = {0};
        double c0 = tcpu(), t0 = mono();
        active_part(a_passes);
        double c1 = tcpu(), t1 = mono();
        s.a_wall = t1 - t0; s.a_cpu = c1 - c0;
        if (cur.mode != W_NONE) do_wait(&s);
        s.w_cpu = tcpu() - c1;
        seen_async_cpu = sched_getcpu();
        pthread_mutex_lock(&mu);
        ts = s; done_seq = seen;
        pthread_cond_broadcast(&cv_done);
    }
    pthread_mutex_unlock(&mu);
    return NULL;
}

static void bg_start(void) { pthread_mutex_lock(&mu); go_seq++; pthread_cond_broadcast(&cv_start); pthread_mutex_unlock(&mu); }
static tstat bg_join(void)  /* blocks (futex), no CPU */
{
    pthread_mutex_lock(&mu);
    while (done_seq != go_seq) pthread_cond_wait(&cv_done, &mu);
    tstat s = ts;
    pthread_mutex_unlock(&mu);
    return s;
}

/* ---- config parsing ---- */
static int parse_cfg(const char *s, wcfg *c)
{
    memset(c, 0, sizeof *c);
    snprintf(c->name, sizeof c->name, "%s", s);
    if (!strcmp(s, "base")) { c->base = 1; return 0; }
    if (!strcmp(s, "none")) { c->mode = W_NONE; return 0; }
    if (!strcmp(s, "block")) { c->mode = W_BLOCK; return 0; }
    if (sscanf(s, "poll:%lf:%lf", &c->period_us, &c->duty) == 2) { c->mode = W_POLL; return 0; }
    if (!strcmp(s, "yield")) { c->mode = W_YIELD; return 0; }
    double tp, tz;  /* pl:<poll us>:<sleep us> */
    if (sscanf(s, "pl:%lf:%lf", &tp, &tz) == 2 && tp + tz > 0) { c->mode = W_POLL; c->period_us = tp + tz; c->duty = tp / (tp + tz); return 0; }
    /* csleep:<n units>:<ms>: no waiter; the compute itself sleeps <ms> after every <n> units */
    if (sscanf(s, "csleep:%d:%lf", &c->csleep_n, &c->csleep_ms) == 2 && c->csleep_n > 0) { c->base = 1; return 0; }
    return -1;
}

int main(int argc, char **argv)
{
    int prov;
    MPI_Init_thread(&argc, &argv, MPI_THREAD_MULTIPLE, &prov);
    int rank, np; MPI_Comm_rank(MPI_COMM_WORLD, &rank); MPI_Comm_size(MPI_COMM_WORLD, &np);
    const char *kname = "dgemm", *configs = "base,none,block,poll:1000:0.5", *out = "waitloop", *tag = "";
    int steps = 10, tsteps = 3;
    double comp_s = 4.0, active_s = 0.5;
    for (int i = 1; i + 1 < argc; i += 2) {
        if (!strcmp(argv[i], "--kernel")) kname = argv[i + 1];
        else if (!strcmp(argv[i], "--steps")) steps = atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--tsteps")) tsteps = atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--comp-s")) comp_s = atof(argv[i + 1]);
        else if (!strcmp(argv[i], "--active-s")) active_s = atof(argv[i + 1]);
        else if (!strcmp(argv[i], "--wait-s")) wait_s = atof(argv[i + 1]);
        else if (!strcmp(argv[i], "--buf-mib")) buf_bytes = (size_t)atol(argv[i + 1]) << 20;
        else if (!strcmp(argv[i], "--configs")) configs = argv[i + 1];
        else if (!strcmp(argv[i], "--out")) out = argv[i + 1];
        else if (!strcmp(argv[i], "--tag")) tag = argv[i + 1];
        else { if (!rank) fprintf(stderr, "waitloop: unknown option %s\n", argv[i]); MPI_Abort(MPI_COMM_WORLD, 1); }
    }
    int k = kernel_parse(kname);
    if (k != K_DGEMM && k != K_STREAM && k != K_HALO) { if (!rank) fprintf(stderr, "waitloop: kernel must be dgemm, stream or halo\n"); MPI_Abort(MPI_COMM_WORLD, 1); }

    const char *e;
    int main_cpu = (e = getenv("AIO_MAIN_CPU")) ? atoi(e) : -1;
    async_cpu = (e = getenv("AIO_ASYNC_CPU")) ? atoi(e) : -1;
    if (main_cpu >= 0) { cpu_set_t m; CPU_ZERO(&m); CPU_SET(main_cpu, &m); sched_setaffinity(0, sizeof m, &m); }

    pthread_condattr_t ca; pthread_condattr_init(&ca); pthread_condattr_setclock(&ca, CLOCK_MONOTONIC);
    pthread_cond_init(&cv_wait, &ca);
    pthread_cond_init(&cv_start, NULL); pthread_cond_init(&cv_done, NULL);
    bsrc = malloc(buf_bytes); bdst = malloc(buf_bytes);
    memset(bsrc, 1, buf_bytes); memset(bdst, 2, buf_bytes);
    kernel_setup(k, MPI_COMM_WORLD, 0);

    pthread_t th; pthread_create(&th, NULL, bg_main, NULL);

    /* calibrate compute: all ranks together, alone */
    double tu, units = 4;
    for (;;) {
        MPI_Barrier(MPI_COMM_WORLD);
        double t0 = mono(); kernel_run(k, units); double t = mono() - t0, tm;
        MPI_Allreduce(&t, &tm, 1, MPI_DOUBLE, MPI_MAX, MPI_COMM_WORLD);
        tu = tm / units;
        if (tm > 1.0) break;
        units *= tm > 0.05 ? 1.5 / tm : 30;
    }
    units = comp_s / tu;
    /* calibrate the active part: background thread alone (main thread blocked) */
    memset(&cur, 0, sizeof cur); cur.mode = W_NONE;
    a_passes = 4;
    for (; active_s > 0;) {  /* --active-s 0: no active part (compute-only profiling runs) */
        MPI_Barrier(MPI_COMM_WORLD);
        bg_start(); tstat s = bg_join(); double tm;
        MPI_Allreduce(&s.a_wall, &tm, 1, MPI_DOUBLE, MPI_MAX, MPI_COMM_WORLD);
        if (tm > 0.3) { a_passes = (long)(a_passes * active_s / tm + 0.5); if (a_passes < 1) a_passes = 1; break; }
        a_passes *= tm > 0.01 ? (long)(0.5 / tm) + 1 : 20;
    }
    if (!rank) printf("waitloop: timer slack %d ns (PR_GET_TIMERSLACK, main thread)\n", prctl(PR_GET_TIMERSLACK, 0, 0, 0, 0));
    if (!rank) printf("waitloop: kernel %s, %d ranks, units %.0f (%.3f ms/unit, comp %.2f s), active %ld x %zu MiB memcpy (~%.2f s), wait %.2f s\n",
                      kname, np, units, tu * 1e3, comp_s, a_passes, buf_bytes >> 20, active_s, wait_s);

    FILE *f = NULL;
    if (!rank) {
        char p[1024]; snprintf(p, sizeof p, "%s.csv", out); f = fopen(p, "w");
        fprintf(f, "tag,kernel,ranks,config,mode,period_us,duty_req,phase,step,units,a_passes,wait_req_s,"
                   "comp_mean_s,comp_max_s,a_wall_s,a_cpu_s,w_wall_s,w_cpu_s,poll_s,sleep_s,loops,d_meas,d_cpu,thread_cpu_s\n");
    }
    int seen_main_cpu = -1;
    char *list = strdup(configs);
    for (char *sv, *tok = strtok_r(list, ",", &sv); tok; tok = strtok_r(NULL, ",", &sv)) {
        wcfg c;
        if (parse_cfg(tok, &c)) { if (!rank) fprintf(stderr, "waitloop: bad config %s\n", tok); MPI_Abort(MPI_COMM_WORLD, 1); }
        cur = c;
        for (int ph = c.base ? 2 : 0; ph < 3; ph++) {  /* 0 thread alone, 1 combined, 2 compute alone */
            if (c.base && ph != 2) continue;
            if (!c.base && ph == 2) break;
            int n = ph == 0 ? tsteps : steps;
            for (int st = 1; st <= n; st++) {
                MPI_Barrier(MPI_COMM_WORLD);
                double comp = 0; tstat s = {0};
                if (ph != 2) bg_start();
                double cslept = 0;
                if (ph != 0 && c.csleep_n > 0) {
                    double t0 = mono(), left = units;
                    while (left > 0.5) {
                        double n = left < c.csleep_n ? left : c.csleep_n;
                        kernel_run(k, n); left -= n;
                        if (left > 0.5) {
                            double z0 = mono();
                            struct timespec r = {(time_t)(c.csleep_ms / 1e3), (long)(fmod(c.csleep_ms, 1e3) * 1e6)};
                            clock_nanosleep(CLOCK_MONOTONIC, 0, &r, NULL);
                            cslept += mono() - z0;
                        }
                    }
                    comp = mono() - t0 - cslept; s.sleep = cslept; s.loops = (long)(units / c.csleep_n);
                    seen_main_cpu = sched_getcpu();
                } else if (ph != 0) { double t0 = mono(); kernel_run(k, units); comp = mono() - t0; seen_main_cpu = sched_getcpu(); }
                if (ph != 2) s = bg_join();
                double v[10] = {comp, s.a_wall, s.a_cpu, s.w_wall, s.w_cpu, s.poll, s.sleep, (double)s.loops,
                                s.poll + s.sleep > 0 ? s.poll / (s.poll + s.sleep) : 0, s.w_wall > 0 ? s.w_cpu / s.w_wall : 0};
                double sum[10], cmax;
                MPI_Reduce(v, sum, 10, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
                MPI_Reduce(&comp, &cmax, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
                if (!rank) {
                    for (int i = 0; i < 10; i++) sum[i] /= np;
                    const char *phs[] = {"thread", "combined", "alone"};
                    const char *md = c.csleep_n ? "csleep" : c.base ? "base" : c.mode == W_NONE ? "none" : c.mode == W_BLOCK ? "block" : c.mode == W_YIELD ? "yield" : "poll";
                    fprintf(f, "%s,%s,%d,%s,%s,%g,%g,%s,%d,%.0f,%ld,%g,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.1f,%.4f,%.4f,%.6f\n",
                            tag, kname, np, c.name, md, c.csleep_n ? c.csleep_n : c.period_us,
                            c.csleep_n ? c.csleep_ms : c.mode == W_POLL ? c.duty : c.mode == W_YIELD ? 1 : (c.mode == W_BLOCK ? 0 : -1),
                            phs[ph], st, ph ? units : 0, a_passes, c.mode == W_NONE ? 0 : wait_s, sum[0], ph ? cmax : 0,
                            sum[1], sum[2], sum[3], sum[4], sum[5], sum[6], sum[7], sum[8], sum[9], sum[2] + sum[4]);
                    fflush(f);
                }
            }
        }
    }
    if (!rank) fclose(f);

    /* binding actually seen */
    char host[64]; gethostname(host, sizeof host);
    char line[256];
    snprintf(line, sizeof line, "%d,%s,%d,%d,%d,%d\n", rank, host, main_cpu, async_cpu, seen_main_cpu, seen_async_cpu);
    char *all = rank ? NULL : malloc((size_t)np * 256);
    MPI_Gather(line, 256, MPI_CHAR, all, 256, MPI_CHAR, 0, MPI_COMM_WORLD);
    if (!rank) {
        char p[1024]; snprintf(p, sizeof p, "%s.bind.csv", out); FILE *b = fopen(p, "w");
        fprintf(b, "rank,host,main_cpu,async_cpu,seen_main_cpu,seen_async_cpu\n");
        for (int r = 0; r < np; r++) fputs(all + (size_t)r * 256, b);
        fclose(b);
    }
    pthread_mutex_lock(&mu); quit = 1; pthread_cond_broadcast(&cv_start); pthread_mutex_unlock(&mu);
    pthread_join(th, NULL);
    kernel_teardown(k);
    MPI_Finalize();
    return 0;
}
