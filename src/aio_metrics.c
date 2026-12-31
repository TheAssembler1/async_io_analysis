/* aio_metrics: see aio_metrics.h. */
#define _GNU_SOURCE
#include "aio_metrics.h"
#include <errno.h>
#include <linux/perf_event.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

const char *const ctr_names[CTR_N] = {"main_cpu_s",   "bg_cpu_s",    "vcsw",          "ivcsw",
                                      "cycles",       "instructions", "llc_misses",   "task_clock_s",
                                      "ctx_switches", "cpu_migrations"};

static int enabled = -1;
static int perf_fd = -1;          /* group leader */
static int perf_fds[CTR_N];       /* fd per counter (-1: unavailable) */
static int perf_slot[CTR_N];      /* index in the group read (-1: unavailable) */
static int perf_n;                /* members in the group */
static int hw_ok;
static const char *status = "off";

double rt_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

static double cpu_clock(clockid_t id)
{
    struct timespec ts;
    if (clock_gettime(id, &ts)) return NAN;
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

static int perf_open(uint32_t type, uint64_t config, int group, int excl_kernel)
{
    struct perf_event_attr a;
    memset(&a, 0, sizeof a);
    a.size = sizeof a;
    a.type = type;
    a.config = config;
    a.exclude_kernel = excl_kernel;
    a.exclude_hv = 1;
    a.read_format = PERF_FORMAT_GROUP | PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
    return (int)syscall(SYS_perf_event_open, &a, 0 /* this thread */, -1, group, PERF_FLAG_FD_CLOEXEC);
}

void ctr_init(int rank)
{
    const char *e = getenv("AIO_COUNTERS");
    enabled = !(e && !strcmp(e, "0"));
    for (int i = 0; i < CTR_N; i++) perf_fds[i] = perf_slot[i] = -1;
    if (!enabled) {
        status = "off";
        if (rank == 0) fprintf(stderr, "[metrics] counters disabled (AIO_COUNTERS=0)\n");
        return;
    }
    static const struct { int id; uint32_t type; uint64_t cfg; } ev[] = {
        {CTR_CYCLES, PERF_TYPE_HARDWARE, PERF_COUNT_HW_CPU_CYCLES},
        {CTR_TASKCLK, PERF_TYPE_SOFTWARE, PERF_COUNT_SW_TASK_CLOCK},
        {CTR_INSTR, PERF_TYPE_HARDWARE, PERF_COUNT_HW_INSTRUCTIONS},
        {CTR_LLC, PERF_TYPE_HARDWARE, PERF_COUNT_HW_CACHE_MISSES},
        {CTR_CTXSW, PERF_TYPE_SOFTWARE, PERF_COUNT_SW_CONTEXT_SWITCHES},
        {CTR_MIGR, PERF_TYPE_SOFTWARE, PERF_COUNT_SW_CPU_MIGRATIONS},
    };
    int excl = 0, err_hw = 0, err_any = 0;
    for (int pass = 0; pass < 2 && perf_fd < 0; pass++) {
        excl = pass; /* perf_event_paranoid >= 2 without CAP_PERFMON: user-space only */
        for (size_t i = 0; i < sizeof ev / sizeof *ev; i++) {
            /* context switches / migrations are kernel-mode events: not counted with exclude_kernel */
            if (excl && (ev[i].id == CTR_CTXSW || ev[i].id == CTR_MIGR)) continue;
            int fd = perf_open(ev[i].type, ev[i].cfg, perf_fd, excl);
            if (fd < 0) {
                if (ev[i].type == PERF_TYPE_HARDWARE && !err_hw) err_hw = errno;
                if (!err_any) err_any = errno;
                continue;
            }
            if (perf_fd < 0) perf_fd = fd;
            perf_fds[ev[i].id] = fd;
            perf_slot[ev[i].id] = perf_n++;
            if (ev[i].type == PERF_TYPE_HARDWARE) hw_ok = 1;
        }
        if (perf_fd < 0) err_hw = err_hw ? err_hw : err_any;
    }
    status = perf_fd < 0 ? "rusage" : hw_ok ? "perf-hw+sw" : "perf-sw";
    if (rank == 0) {
        FILE *p = fopen("/proc/sys/kernel/perf_event_paranoid", "r");
        int par = -99;
        if (p) { if (fscanf(p, "%d", &par) != 1) par = -99; fclose(p); }
        fprintf(stderr, "[metrics] counters: %s (perf_event_paranoid=%d%s%s%s)\n", status, par,
                perf_fd >= 0 && excl ? ", user-space only" : "",
                !hw_ok ? ", hardware events unavailable: " : "", !hw_ok ? strerror(err_hw ? err_hw : ENOENT) : "");
    }
}

void ctr_finalize(void)
{
    for (int i = 0; i < CTR_N; i++)
        if (perf_fds[i] >= 0) { close(perf_fds[i]); perf_fds[i] = -1; }
    perf_fd = -1;
}

int ctr_enabled(void) { return enabled > 0; }
const char *ctr_status(void) { return status; }

void ctr_read(ctr_snap *s)
{
    for (int i = 0; i < CTR_N; i++) s->v[i] = NAN;
    if (enabled <= 0) return;
    double th = cpu_clock(CLOCK_THREAD_CPUTIME_ID);
    s->v[CTR_MAIN_CPU] = th;
    s->v[CTR_BG_CPU] = cpu_clock(CLOCK_PROCESS_CPUTIME_ID); /* process total; ctr_accum subtracts main */
    struct rusage ru;
    if (!getrusage(RUSAGE_THREAD, &ru)) {
        s->v[CTR_VCSW] = (double)ru.ru_nvcsw;
        s->v[CTR_IVCSW] = (double)ru.ru_nivcsw;
    }
    if (perf_fd >= 0) {
        uint64_t buf[3 + CTR_N];
        ssize_t n = read(perf_fd, buf, sizeof buf);
        if (n >= (ssize_t)(3 * sizeof(uint64_t)) && buf[0] == (uint64_t)perf_n) {
            /* scale if multiplexed (time_running < time_enabled) */
            double scale = buf[2] > 0 ? (double)buf[1] / (double)buf[2] : NAN;
            for (int i = 0; i < CTR_N; i++)
                if (perf_slot[i] >= 0) {
                    double v = (double)buf[3 + perf_slot[i]] * scale;
                    s->v[i] = i == CTR_TASKCLK ? v * 1e-9 : v;
                }
        }
    }
}

void ctr_accum(double *acc, const ctr_snap *a, const ctr_snap *b)
{
    for (int i = 0; i < CTR_N; i++) acc[i] += b->v[i] - a->v[i];
    /* bg = process delta - main-thread delta */
    acc[CTR_BG_CPU] -= b->v[CTR_MAIN_CPU] - a->v[CTR_MAIN_CPU];
}

void ctr_nan(double *acc)
{
    for (int i = 0; i < CTR_N; i++) acc[i] = 0;
    if (enabled <= 0) for (int i = 0; i < CTR_N; i++) acc[i] = NAN;
}

/* ------------------------------------------------------- metric tables -- */
double *mt_gather(const double *local, int steps, int ncol, MPI_Comm comm, char **hosts, int **pids)
{
    int rank, nranks, len;
    MPI_Comm_rank(comm, &rank);
    MPI_Comm_size(comm, &nranks);
    size_t n = (size_t)steps * ncol;
    double *all = rank == 0 ? malloc(n * nranks * sizeof *all) : NULL;
    MPI_Gather(local, (int)n, MPI_DOUBLE, all, (int)n, MPI_DOUBLE, 0, comm);
    char name[MPI_MAX_PROCESSOR_NAME] = "";
    MPI_Get_processor_name(name, &len);
    int pid = (int)getpid();
    char *h = rank == 0 ? malloc((size_t)nranks * MPI_MAX_PROCESSOR_NAME) : NULL;
    int *p = rank == 0 ? malloc(nranks * sizeof *p) : NULL;
    MPI_Gather(name, MPI_MAX_PROCESSOR_NAME, MPI_CHAR, h, MPI_MAX_PROCESSOR_NAME, MPI_CHAR, 0, comm);
    MPI_Gather(&pid, 1, MPI_INT, p, 1, MPI_INT, 0, comm);
    if (hosts) *hosts = h; else free(h);
    if (pids) *pids = p; else free(p);
    return all;
}

double mt_agg(const double *all, int nranks, int steps, int ncol, int s, int c, agg_t op)
{
    double r = NAN;
    for (int k = 0; k < nranks; k++) {
        double v = MT(all, k, s, c, steps, ncol);
        if (isnan(v)) continue;
        if (isnan(r)) r = v;
        else if (op == AGG_MAX) r = v > r ? v : r;
        else if (op == AGG_MIN) r = v < r ? v : r;
        else r += v;
    }
    return r;
}

int mt_argmax(const double *all, int nranks, int steps, int ncol, int s, int c)
{
    int best = -1;
    for (int k = 0; k < nranks; k++) {
        double v = MT(all, k, s, c, steps, ncol);
        if (!isnan(v) && (best < 0 || v > MT(all, best, s, c, steps, ncol))) best = k;
    }
    return best;
}

void mt_put(FILE *f, const char *name, double v)
{
    if (isnan(v) || isinf(v)) return;
    if (name[0] == 't' && name[1] == '_') fprintf(f, "%.6f", v);
    else fprintf(f, "%.10g", v);
}

double mt_mean(const double *v, int steps, int first)
{
    double sum = 0;
    int n = 0;
    if (first >= steps) first = 0;
    for (int s = first; s < steps; s++)
        if (!isnan(v[s])) { sum += v[s]; n++; }
    return n ? sum / n : NAN;
}

int mt_write_ranks(const char *path, const mcol *cols, int ncol, const double *all, int nranks, int steps,
                   const char *hosts, const int *pids)
{
    FILE *f = fopen(path, "w");
    if (!f) { fprintf(stderr, "cannot write %s: %s\n", path, strerror(errno)); return -1; }
    fprintf(f, "step,rank,host,pid");
    for (int c = 0; c < ncol; c++) fprintf(f, ",%s", cols[c].name);
    fprintf(f, "\n");
    for (int s = 0; s < steps; s++)
        for (int r = 0; r < nranks; r++) {
            fprintf(f, "%d,%d,%s,%d", s, r, hosts ? hosts + (size_t)r * MPI_MAX_PROCESSOR_NAME : "",
                    pids ? pids[r] : 0);
            for (int c = 0; c < ncol; c++) {
                fputc(',', f);
                mt_put(f, cols[c].name, MT(all, r, s, c, steps, ncol));
            }
            fputc('\n', f);
        }
    fclose(f);
    return 0;
}

void mt_ranks_path(const char *steps_csv, char *out, size_t n)
{
    size_t l = strlen(steps_csv);
    if (l > 10 && !strcmp(steps_csv + l - 10, ".steps.csv"))
        snprintf(out, n, "%.*s.ranks.csv", (int)(l - 10), steps_csv);
    else if (l > 4 && !strcmp(steps_csv + l - 4, ".csv"))
        snprintf(out, n, "%.*s.ranks.csv", (int)(l - 4), steps_csv);
    else
        snprintf(out, n, "%s.ranks.csv", steps_csv);
}
