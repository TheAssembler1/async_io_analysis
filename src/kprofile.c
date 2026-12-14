/* kprofile: run each compute kernel alone, without any I/O, and report which
 * resource it uses.  One CSV row per kernel, judged by scripts/eval/characterize.py.
 *
 *   flops, memory traffic   hardware counters of the main thread (perf_event_open,
 *                           user mode only), next to what the source implies
 *   peak memory bandwidth   measured here first, by a read-only sweep and a
 *                           triad over arrays the kernels do not use
 *   MPI time and bytes      PMPI wrappers; bytes are split by destination node
 *   NIC bytes               Slingshot port counters in /sys, all NICs of the node
 *   clock                   from the spin kernel, a chain of 6 one-cycle operations
 *                           per iteration, so that FLOP/cycle is known even
 *                           where the machine does not allow counters
 *   crowding                slowdown from one rank per node to all of them, with
 *                           the other ranks spinning in MPI so that the clock is
 *                           the same.  Near 1 unless ranks share a bottleneck;
 *                           needs no counters.
 *
 *   kprofile --kernels dgemm,stream --seconds 2 --csv file */
#define _GNU_SOURCE
#include "aio_bench.h"
#include <getopt.h>
#include <glob.h>
#include <linux/perf_event.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

double now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

/* ---- MPI time and traffic ---- */
static double mpi_t, mpi_bytes, mpi_offnode;
static int *node_of; /* world rank -> node; the kernels never reorder ranks */

static void sent(double bytes, int dest)
{
    mpi_bytes += bytes;
    if (node_of && dest >= 0) {
        int me;
        PMPI_Comm_rank(MPI_COMM_WORLD, &me);
        if (node_of[dest] != node_of[me]) mpi_offnode += bytes;
    }
}
#define TIMED(call) do { double t_ = now(); int rc_ = (call); mpi_t += now() - t_; return rc_; } while (0)

int MPI_Isend(const void *b, int n, MPI_Datatype t, int d, int tag, MPI_Comm c, MPI_Request *r)
{
    int sz;
    PMPI_Type_size(t, &sz);
    sent((double)n * sz, d);
    TIMED(PMPI_Isend(b, n, t, d, tag, c, r));
}
int MPI_Irecv(void *b, int n, MPI_Datatype t, int s, int tag, MPI_Comm c, MPI_Request *r) { TIMED(PMPI_Irecv(b, n, t, s, tag, c, r)); }
int MPI_Waitall(int n, MPI_Request r[], MPI_Status s[]) { TIMED(PMPI_Waitall(n, r, s)); }
int MPI_Allreduce(const void *a, void *b, int n, MPI_Datatype t, MPI_Op o, MPI_Comm c) { TIMED(PMPI_Allreduce(a, b, n, t, o, c)); }
int MPI_Sendrecv(const void *sb, int sn, MPI_Datatype st, int d, int stag, void *rb, int rn, MPI_Datatype rt, int s, int rtag,
                 MPI_Comm c, MPI_Status *status)
{
    int sz;
    PMPI_Type_size(st, &sz);
    sent((double)sn * sz, d);
    TIMED(PMPI_Sendrecv(sb, sn, st, d, stag, rb, rn, rt, s, rtag, c, status));
}

/* ---- counters ---- */
enum { C_CYC, C_INS, C_FLOP, C_MEM, C_STALL, C_N };
#define MAXEV 10
static struct { int group, fd; double weight; } ev[MAXEV];
static int nev;
static const char *cpu_vendor = "unknown";

static void ev_open(int group, uint32_t type, uint64_t config, double weight)
{
    struct perf_event_attr a;
    memset(&a, 0, sizeof a);
    a.size = sizeof a;
    a.type = type;
    a.config = config;
    a.exclude_kernel = a.exclude_hv = 1;
    a.read_format = PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
    int fd = syscall(SYS_perf_event_open, &a, 0, -1, -1, 0);
    if (fd < 0 || nev == MAXEV) return;
    ev[nev].group = group; ev[nev].fd = fd; ev[nev++].weight = weight;
}

static void counters_open(void)
{
    char line[256];
    FILE *f = fopen("/proc/cpuinfo", "r");
    while (f && fgets(line, sizeof line, f)) {
        if (strstr(line, "GenuineIntel")) { cpu_vendor = "intel"; break; }
        if (strstr(line, "AuthenticAMD")) { cpu_vendor = "amd"; break; }
    }
    if (f) fclose(f);
    ev_open(C_CYC, PERF_TYPE_HARDWARE, PERF_COUNT_HW_CPU_CYCLES, 1);
    ev_open(C_INS, PERF_TYPE_HARDWARE, PERF_COUNT_HW_INSTRUCTIONS, 1);
    if (!strcmp(cpu_vendor, "intel")) { /* Skylake and later */
        ev_open(C_FLOP, PERF_TYPE_RAW, 0x01c7, 1); /* FP_ARITH double: scalar, 128, 256, 512; FMA counts twice */
        ev_open(C_FLOP, PERF_TYPE_RAW, 0x04c7, 2);
        ev_open(C_FLOP, PERF_TYPE_RAW, 0x10c7, 4);
        ev_open(C_FLOP, PERF_TYPE_RAW, 0x40c7, 8);
        ev_open(C_MEM, PERF_TYPE_RAW, 0x412e, 64);          /* LONGEST_LAT_CACHE.MISS, with L1/L2 prefetches */
        ev_open(C_STALL, PERF_TYPE_RAW, 0x060006a3, 1);     /* CYCLE_ACTIVITY.STALLS_L3_MISS */
    } else if (!strcmp(cpu_vendor, "amd")) { /* Zen 3 and 4, from the kernel's event lists */
        ev_open(C_FLOP, PERF_TYPE_RAW, 0x0f03, 1);          /* fp_ret_sse_avx_ops add, mult, div, mac: counts FLOPs */
        ev_open(C_MEM, PERF_TYPE_RAW, 0x4844, 64);          /* ls_any_fills_from_sys: local + remote memory */
        ev_open(C_MEM, PERF_TYPE_RAW, 0xff72, 64);          /* l2_pf_miss_l2_l3: L2 prefetches from memory */
    }
}

/* Totals so far, scaled for multiplexing; -1 where the machine has no counter. */
static void counters_read(double v[C_N])
{
    for (int i = 0; i < C_N; i++) v[i] = -1;
    for (int i = 0; i < nev; i++) {
        uint64_t r[3] = {0, 0, 0};
        if (read(ev[i].fd, r, sizeof r) != (ssize_t)sizeof r || !r[2]) continue;
        if (v[ev[i].group] < 0) v[ev[i].group] = 0;
        v[ev[i].group] += ev[i].weight * r[0] * ((double)r[1] / r[2]);
    }
}

/* Bytes sent by this node's Slingshot NICs since boot, or -1. */
static double nic_bytes(void)
{
    const char *pat[] = {"/sys/class/cxi/cxi*/device/telemetry/hni_sts_tx_ok_octets",
                         "/sys/class/cxi/cxi*/device/telemetry/hni_tx_ok_octets"};
    double sum = -1, v;
    for (int p = 0; p < 2 && sum < 0; p++) {
        glob_t g;
        if (!glob(pat[p], 0, NULL, &g))
            for (size_t i = 0; i < g.gl_pathc; i++) {
                FILE *f = fopen(g.gl_pathv[i], "r");
                if (f && fscanf(f, "%lf", &v) == 1) sum = (sum < 0 ? 0 : sum) + v;
                if (f) fclose(f);
            }
        globfree(&g);
    }
    return sum;
}

static double cpu_seconds(void)
{
    struct rusage u;
    getrusage(RUSAGE_THREAD, &u);
    return u.ru_utime.tv_sec + u.ru_stime.tv_sec + 1e-6 * (u.ru_utime.tv_usec + u.ru_stime.tv_usec);
}

/* ---- peak memory bandwidth per node, all ranks at once ---- */
typedef double vec __attribute__((vector_size(32)));

static double peak_bandwidth(MPI_Comm comm, int per_node, double seconds, double *read_bw, double *triad_bw)
{
    size_t n = (64L << 20) / sizeof(vec); /* 3 x 64 MiB per rank */
    vec *a = NULL, *b = NULL, *c = NULL, s[4] = {{0}};
    if (posix_memalign((void **)&a, 64, n * 32) || posix_memalign((void **)&b, 64, n * 32) || posix_memalign((void **)&c, 64, n * 32))
        MPI_Abort(comm, 1);
    for (size_t i = 0; i < n; i++) a[i] = b[i] = c[i] = (vec){1, 1, 1, 1};
    double best[2] = {0, 0};
    for (int which = 0; which < 2; which++) {
        double start = now(), stop = 0;
        while (!stop) {
            PMPI_Barrier(comm);
            double t = now(), tm;
            if (which == 0)
                for (int v = 0; v < 3; v++) {
                    vec *p = v == 0 ? a : v == 1 ? b : c;
                    for (size_t i = 0; i < n; i += 4) { s[0] += p[i]; s[1] += p[i + 1]; s[2] += p[i + 2]; s[3] += p[i + 3]; }
                    __asm__ volatile("" : : "x"(s[0]), "x"(s[1]), "x"(s[2]), "x"(s[3]) : "memory");
                }
            else {
                for (size_t i = 0; i < n; i++) a[i] = b[i] + 3.0 * c[i];
                __asm__ volatile("" ::: "memory");
            }
            t = now() - t;
            PMPI_Allreduce(&t, &tm, 1, MPI_DOUBLE, MPI_MAX, comm);
            double bw = (which ? 128.0 : 96.0) * n * per_node / tm; /* the store also reads its line */
            if (bw > best[which]) best[which] = bw;
            stop = now() - start > seconds;
            PMPI_Bcast(&stop, 1, MPI_DOUBLE, 0, comm);
        }
    }
    free(a); free(b); free(c);
    *read_bw = best[0]; *triad_bw = best[1];
    return best[0] > best[1] ? best[0] : best[1];
}

/* Slowest participating rank's time for `units`; ranks not `on` only wait. */
static double burst(kernel_t k, double units, int on)
{
    PMPI_Barrier(MPI_COMM_WORLD);
    double t = now(), m;
    if (on) kernel_run(k, units);
    t = on ? now() - t : 0;
    PMPI_Allreduce(&t, &m, 1, MPI_DOUBLE, MPI_MAX, MPI_COMM_WORLD);
    return m;
}

int main(int argc, char **argv)
{
    int prov, rank, n, lrank, per_node;
    MPI_Init_thread(&argc, &argv, MPI_THREAD_MULTIPLE, &prov);
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &n);
    pin_init(MPI_COMM_WORLD);
    const char *want = getenv("AIO_EXPECT_RANKS"); /* a broken launcher starts n separate runs of one */
    if (want && atoi(want) != n) { fprintf(stderr, "started with %d ranks, expected %s\n", n, want); MPI_Abort(MPI_COMM_WORLD, 8); }
    MPI_Comm node;
    MPI_Comm_split_type(MPI_COMM_WORLD, MPI_COMM_TYPE_SHARED, 0, MPI_INFO_NULL, &node);
    MPI_Comm_rank(node, &lrank);
    MPI_Comm_size(node, &per_node);
    int leader = rank, *map = malloc(n * sizeof *map);
    PMPI_Bcast(&leader, 1, MPI_INT, 0, node);
    PMPI_Allgather(&leader, 1, MPI_INT, map, 1, MPI_INT, MPI_COMM_WORLD);
    node_of = map;

    char *kernels = strdup("spin,dgemm,stream,halo,allreduce");
    const char *csv = NULL, *tag = "";
    double seconds = 2, mb = 256;
    static struct option opts[] = {{"kernels", 1, 0, 'k'}, {"seconds", 1, 0, 's'}, {"csv", 1, 0, 'c'}, {"tag", 1, 0, 'g'}, {"mb", 1, 0, 'b'}, {0, 0, 0, 0}};
    for (int o; (o = getopt_long(argc, argv, "", opts, NULL)) != -1;) {
        if (o == 'k') kernels = strdup(optarg);
        else if (o == 's') seconds = atof(optarg);
        else if (o == 'c') csv = optarg;
        else if (o == 'g') tag = optarg;
        else if (o == 'b') mb = atof(optarg);
        else MPI_Abort(MPI_COMM_WORLD, 1);
    }
    size_t out_bytes = (size_t)(mb * 1048576);
    double rbw, tbw, peak = peak_bandwidth(MPI_COMM_WORLD, per_node, seconds, &rbw, &tbw);
    if (!rank) fprintf(stderr, "peak memory bandwidth per node: read %.1f GB/s, triad %.1f GB/s\n", rbw / 1e9, tbw / 1e9);
    counters_open();
    if (!rank) {
        int par = -9;
        FILE *p = fopen("/proc/sys/kernel/perf_event_paranoid", "r");
        if (p) { if (fscanf(p, "%d", &par) != 1) par = -9; fclose(p); }
        fprintf(stderr, "hardware counters: %s, %d events open (perf_event_paranoid %d); NIC counters: %s\n", cpu_vendor, nev, par,
                nic_bytes() >= 0 ? "yes" : "no");
    }
    double su = 100, st; /* millions of iterations */
    while ((st = burst(K_SPIN, su, 1)) < 0.5) su *= 2;
    double ghz = su * 1e6 * 6 / st / 1e9;
    FILE *f = NULL;
    if (!rank) {
        f = csv ? fopen(csv, "a") : stdout;
        if (!f) MPI_Abort(MPI_COMM_WORLD, 1);
        if (!csv || ftell(f) == 0)
            fprintf(f, "tag,kernel,nodes,ranks_per_node,units,seconds,cpu_util,ipc,flop_per_cycle,gflops_rank,gflops_rank_expected,"
                       "mem_gbs_node,mem_gbs_node_expected,mem_stall_frac,peak_mem_gbs_node,crowding,mpi_frac,mpi_gbs_node,offnode_frac,"
                       "footprint_mib,gpu_kernel_frac,gpu_h2d_gbs,gpu_d2h_gbs,clock_ghz,nic_tx_gbs_node\n");
    }
    char *save;
    for (char *s = strtok_r(kernels, ",", &save); s; s = strtok_r(NULL, ",", &save)) {
        int k = kernel_parse(s);
        if (k < 0) { if (!rank) fprintf(stderr, "unknown kernel %s\n", s); MPI_Abort(MPI_COMM_WORLD, 1); }
        int gpu = k == K_GPU_SPIN || k == K_GPU_BLOCK;
        kernel_setup(k, MPI_COMM_WORLD, out_bytes);
        void *out = gpu ? malloc(out_bytes) : NULL;
        double units = 1, t;
        if (k == K_SLEEP) units = seconds * 1e6;
        else {
            burst(k, 1, 1);
            while ((t = burst(k, units, 1)) < 0.1 * seconds) units *= 4;
            units = units * seconds / t;
            units = (double)(long)(units + 1);
        }
        double iso = 0;
        int local = k == K_SPIN || k == K_DGEMM || k == K_STREAM;
        for (int i = 0; i < 3 && local && per_node > 1; i++) {
            t = burst(k, units, lrank == 0);
            if (!i || t < iso) iso = t;
        }

        /* Three bursts; the fastest one counts, as for the peak bandwidth. */
        double best_t = 0, best[16], nic = -1;
        kernel_cost w = kernel_unit_cost(k);
        enum { V_CPU, V_IPC, V_FPC, V_FLOPS, V_MEM, V_STALL, V_MPI, V_BYTES, V_OFF, V_G0, V_G1, V_G2, V_N };
        double avg[V_N], tmax;
        for (int rep = 0; rep < 3; rep++) {
            double c0[C_N], c1[C_N];
            PMPI_Barrier(MPI_COMM_WORLD);
            mpi_t = mpi_bytes = mpi_offnode = 0;
            gpu_stats(NULL);
            double nic0 = nic_bytes(), u0 = cpu_seconds(), t0 = now();
            counters_read(c0);
            kernel_run(k, units);
            if (gpu) kernel_output(k, out, out_bytes);
            counters_read(c1);
            double u1 = cpu_seconds();
            t = now() - t0;
            PMPI_Barrier(MPI_COMM_WORLD);
            double nic1 = nic0 >= 0 ? (nic_bytes() - nic0) / (now() - t0) : -1;
            double g[3] = {0, 0, 0};
            gpu_stats(g);
            double d[C_N], v[V_N];
            int have[C_N];
            for (int i = 0; i < C_N; i++) { have[i] = c0[i] >= 0 && c1[i] >= 0; d[i] = c1[i] - c0[i]; }
            v[V_CPU] = (u1 - u0) / t;
            v[V_IPC] = have[C_CYC] && have[C_INS] ? d[C_INS] / d[C_CYC] : -1e9;
            v[V_FPC] = have[C_CYC] && have[C_FLOP] ? d[C_FLOP] / d[C_CYC] : -1e9;
            v[V_FLOPS] = have[C_FLOP] ? d[C_FLOP] / t : -1e18;
            v[V_MEM] = have[C_MEM] ? d[C_MEM] / t : -1e18;
            v[V_STALL] = have[C_STALL] ? d[C_STALL] / d[C_CYC] : -1e9;
            v[V_MPI] = mpi_t / t; v[V_BYTES] = mpi_bytes / t; v[V_OFF] = mpi_offnode / t;
            v[V_G0] = g[0] / t; v[V_G1] = g[1] / t; v[V_G2] = g[2] / t;
            PMPI_Reduce(v, avg, V_N, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
            PMPI_Allreduce(&t, &tmax, 1, MPI_DOUBLE, MPI_MAX, MPI_COMM_WORLD);
            if (rep == 0 || tmax < best_t) {
                best_t = tmax; nic = nic1;
                memcpy(best, avg, sizeof avg);
            }
        }
        tmax = best_t;
        memcpy(avg, best, sizeof avg);
        if (!rank) {
            for (int i = 0; i < V_N; i++) avg[i] /= n;
#define CELL(fmt, x) do { if ((x) >= 0) fprintf(f, "," fmt, (x)); else fprintf(f, ","); } while (0)
            fprintf(f, "%s,%s,%d,%d,%.6g,%.3f", tag, s, n / per_node, per_node, units, tmax);
            CELL("%.3f", avg[V_CPU]); CELL("%.2f", avg[V_IPC]); CELL("%.2f", avg[V_FPC]); CELL("%.2f", avg[V_FLOPS] / 1e9);
            fprintf(f, ",%.2f", w.flops * units / tmax / 1e9);
            CELL("%.2f", avg[V_MEM] * per_node / 1e9);
            fprintf(f, ",%.2f", w.mem_bytes * units * per_node / tmax / 1e9);
            CELL("%.3f", avg[V_STALL]);
            fprintf(f, ",%.2f", peak / 1e9);
            CELL("%.3f", iso > 0 ? tmax / iso : -1);
            fprintf(f, ",%.3f,%.2f", avg[V_MPI], avg[V_BYTES] * per_node / 1e9);
            CELL("%.3f", avg[V_BYTES] > 0 ? avg[V_OFF] / avg[V_BYTES] : -1);
            fprintf(f, ",%.1f", w.footprint / 1048576);
            if (gpu) fprintf(f, ",%.3f,%.2f,%.2f", avg[V_G0], avg[V_G1] / 1e9, avg[V_G2] / 1e9);
            else fprintf(f, ",,,");
            fprintf(f, ",%.2f", ghz);
            CELL("%.3f", nic / 1e9);
            fprintf(f, "\n");
            fflush(f);
        }
        kernel_teardown(k);
        free(out);
    }
    if (!rank && csv) fclose(f);
    MPI_Finalize();
    return 0;
}
