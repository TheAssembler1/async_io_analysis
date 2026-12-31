/* aio_bench: pair a public compute kernel with a public I/O pattern and run
 * it through one data manager (HDF5 + async VOL, ADIOS2 BP5, PDC), sync or
 * async.  Per step (one rank's view; every phase ends with a barrier):
 *
 *   vpic (VPIC-IO write, h5bench layout: 8 particle fields per rank per step)
 *     compute(s) -> [async: wait write s-1] -> issue write s
 *   bdcats (BD-CATS-IO read of a staged VPIC-IO file, all 8 fields)
 *     sync:  read s -> compute(s)
 *     async: wait read s -> issue read s+1 (prefetch) -> compute(s)
 *            (read 0 is issued at the start of step 0)
 *   restart (read the previous checkpoint while the halo exchange runs)
 *     sync:  read s -> compute(s)
 *     async: issue read s -> compute(s) -> wait read s
 *   vpic+bdcats (VPIC-IO + BD-CATS-IO: read step s while the write of step
 *     s+1 is in flight; step 0 is written before the timed loop)
 *     [async: wait write s] -> issue write s+1 -> compute(s) + read s
 *
 * Compute: a fixed number of kernel work units per step, identical for all
 * data managers.  Units come from --units, --units-from <summary.csv> (the
 * sync HDF5 baseline run's row), or are calibrated (all ranks concurrently,
 * no I/O) so that the standalone compute time is --tcomp, or
 * ratio x (baseline I/O time) with --ratio R --io-from <summary.csv|seconds>.
 * The standalone compute time (compute alone) is measured before the timed
 * loop; growth of the compute phase in the loop is interference from I/O.
 *
 * Output: one summary CSV row (--csv, rank 0) and a per-step CSV
 * (--steps-csv): step,rank_max_compute_s,compute_alone_s,io_issue_s,
 * io_wait_s,datamove_s,bytes (each time is the max over ranks; the final
 * drain + close is charged to the last step's io_wait_s), followed by the
 * root-cause columns (absolute phase timestamps, per-phase thread/process
 * counters, halo MPI split, DM internals; bench/synthetic/README.md); with
 * --ranks-csv the same per rank (step x rank).  AIO_COUNTERS=0 disables the
 * counters. */
#define _GNU_SOURCE
#include "aio_bench.h"
#include "aio_metrics.h"
#include "gpu_api.h"
#include <errno.h>
#include <getopt.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

double now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

MPI_Info romio_hints(void)
{
    const char *env = getenv("AIO_ROMIO_HINTS");
    if (!env || !*env) return MPI_INFO_NULL;
    MPI_Info info;
    char *s = strdup(env), *save, *kv;
    MPI_Info_create(&info);
    for (kv = strtok_r(s, ",", &save); kv; kv = strtok_r(NULL, ",", &save)) {
        char *eq = strchr(kv, '=');
        if (eq) { *eq = 0; MPI_Info_set(info, kv, eq + 1); }
    }
    free(s);
    return info;
}

size_t vtype_size(vtype_t t) { return t == V_DOUBLE ? 8 : 4; }

size_t step_bytes(const io_ctx *c)
{
    size_t b = 0;
    for (int v = 0; v < c->nvars; v++) b += c->n * vtype_size(c->vars[v].type);
    return b;
}

/* h5bench VPIC-IO particle record (h5bench_patterns/h5bench_write.c). */
static const io_var vpic_vars[8] = {
    {"x", V_FLOAT},    {"y", V_FLOAT},  {"z", V_FLOAT},  {"id_1", V_INT},
    {"id_2", V_FLOAT}, {"px", V_FLOAT}, {"py", V_FLOAT}, {"pz", V_FLOAT}};
static const io_var restart_vars[1] = {{"grid", V_DOUBLE}};

static const io_backend *find_backend(const char *s)
{
    const io_backend *all[] = {&io_hdf5, &io_adios2, &io_pdc};
    for (size_t i = 0; i < sizeof all / sizeof *all; i++)
        if (!strcmp(s, all[i]->name)) return all[i];
    return NULL;
}

static int pattern_parse(const char *s)
{
    if (!strcmp(s, "vpic") || !strcmp(s, "write")) return P_VPIC;
    if (!strcmp(s, "bdcats") || !strcmp(s, "read")) return P_BDCATS;
    if (!strcmp(s, "restart")) return P_RESTART;
    if (!strcmp(s, "vpic+bdcats") || !strcmp(s, "mixed")) return P_MIXED;
    return -1;
}
static const char *pattern_names[] = {"vpic", "bdcats", "restart", "vpic+bdcats"};

/* Value of column `col` in the last data row of a summary CSV (rows whose
 * "kernel" column differs from `kernel` are skipped when kernel != NULL).
 * Returns 0 on success. */
static int csv_lookup(const char *file, const char *col, const char *kernel, double *out)
{
    FILE *f = fopen(file, "r");
    if (!f) return -1;
    char line[8192], hdr[8192];
    int ci = -1, ki = -1, found = -1;
    if (!fgets(hdr, sizeof hdr, f)) { fclose(f); return -1; }
    hdr[strcspn(hdr, "\r\n")] = 0;
    {
        char *save, *tok = strtok_r(hdr, ",", &save);
        for (int i = 0; tok; tok = strtok_r(NULL, ",", &save), i++) {
            if (!strcmp(tok, col)) ci = i;
            if (!strcmp(tok, "kernel")) ki = i;
        }
    }
    if (ci < 0) { fclose(f); return -1; }
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        double val = 0;
        int ok = 1, have = 0;
        char *p = line;
        for (int i = 0; p; i++) {
            char *comma = strchr(p, ',');
            if (comma) *comma = 0;
            if (i == ci) { char *e; val = strtod(p, &e); have = (e != p); }
            if (i == ki && kernel && strcmp(p, kernel)) ok = 0;
            p = comma ? comma + 1 : NULL;
        }
        if (ok && have) { *out = val; found = 0; }
    }
    fclose(f);
    return found;
}

static double parse_ratio(const char *s)
{
    double a = atof(s), b = 1;
    const char *colon = strchr(s, ':');
    if (colon) b = atof(colon + 1);
    return b > 0 ? a / b : 0;
}

/* Root-cause counters of the standalone runs (summed over the alone reps
 * while alone_on is set): CTR_N counters, then halo MPI seconds, halo run
 * seconds, kernel seconds of this rank, halo Allreduce seconds. */
enum { A_HMPI = CTR_N, A_HRUN, A_KERN, A_HALLR, A_N };
static int alone_on;
static double alone_acc[A_N];

/* x < 0 -> 0, NaN stays NaN */
static double clamp0(double x) { return x < 0 ? 0 : x; }

/* h[0] = MPI s (incl. Allreduce), h[1] = run s, h[2] = Allreduce s */
static void halo_times(kernel_t k, double *h)
{
    if (k == K_HALO) minighost_times(&h[0], &h[1], &h[2]);
    else h[0] = h[1] = h[2] = NAN;
}

/* Standalone (no I/O) kernel time, max over ranks; *dm gets the output
 * (data movement) part. */
static double timed_max(kernel_t k, double units, MPI_Comm comm, void *buf, size_t bytes, double *dm)
{
    double t[2], tmax[2], h0[3], h1[3];
    ctr_snap c0, c1;
    MPI_Barrier(comm);
    if (alone_on) { ctr_read(&c0); halo_times(k, h0); }
    double t0 = now();
    kernel_run(k, units);
    double t1 = now();
    if (alone_on) {
        ctr_read(&c1);
        halo_times(k, h1);
        ctr_accum(alone_acc, &c0, &c1);
        alone_acc[A_HMPI] += h1[0] - h0[0];
        alone_acc[A_HRUN] += h1[1] - h0[1];
        alone_acc[A_HALLR] += h1[2] - h0[2];
        alone_acc[A_KERN] += t1 - t0;
    }
    kernel_output(k, buf, bytes);
    t[0] = now() - t0;
    t[1] = now() - t1;
    MPI_Allreduce(t, tmax, 2, MPI_DOUBLE, MPI_MAX, comm);
    if (dm) *dm = tmax[1];
    return tmax[0];
}

/* Find the number of work units whose concurrent standalone run takes tcomp.
 * Work is linear in units, so calibrate against a short target (at most
 * CAL_TARGET seconds) and scale; the standalone baseline measured afterwards
 * at the full length reports any residual error. */
#define CAL_TARGET 2.0
#define GPU_WARMUP 5.0
static double calibrate(kernel_t k, double tcomp, MPI_Comm comm, void *buf, size_t bytes)
{
    if (k == K_SLEEP) return tcomp * 1e6;
    /* GPUs idle at a low clock and boost only under sustained load: warm the
     * device up and calibrate GPU kernels at the full length. */
    int gpu = (k == K_GPU_SPIN || k == K_GPU_BLOCK || k == K_GPU_DGEMM);
    double target = (gpu || tcomp < CAL_TARGET) ? tcomp : CAL_TARGET;
    double u = 1, t;
    timed_max(k, u, comm, buf, bytes, NULL); /* warm up */
    if (gpu)
        for (double w = 0; w < GPU_WARMUP; u *= 2) w += timed_max(k, u, comm, buf, bytes, NULL);
    while ((t = timed_max(k, u, comm, buf, bytes, NULL)) < 0.1 * target) u *= 4;
    for (int it = 0; it < 2; it++) {
        u = u * target / t;
        if (k != K_SPIN && u < 1) u = 1;
        t = timed_max(k, u, comm, buf, bytes, NULL);
    }
    u = u * target / t * (tcomp / target);
    /* Integer-unit kernels (dgemm, stream, halo) run round(units). */
    if (k == K_DGEMM || k == K_STREAM || k == K_HALO || k == K_EP) u = u < 1 ? 1 : (double)(long)(u + 0.5);
    return u;
}

static void usage(void)
{
    fprintf(stderr,
            "usage: aio_bench --io {hdf5|adios2|pdc|none} --mode {sync|async}\n"
            "         --pattern {vpic|bdcats|restart|vpic+bdcats}\n"
            "         --kernel {none|sleep|spin|dgemm|stream|halo|gpu-spin|gpu-block|gpu-dgemm|ep}\n"
            "         [--tcomp s=2 | --ratio C:I --io-from {summary.csv|seconds}]\n"
            "         [--units u | --units-from summary.csv]\n"
            "         [--mb MiB/rank=64] [--steps n=5] [--dir path=.] [--stage-dir path=dir]\n"
            "         [--stage | --stage-inline] [--no-fsync] [--alone-reps n=3]\n"
            "         [--tag label] [--config id] [--workload name] [--csv file] [--steps-csv file]\n"
            "         [--ranks-csv file (per-rank root-cause rows)]\n"
            "         [--dgemm-n N=256] [--stream-n elems=4194304] [--mg-n n=100] [--mg-vars v=5]\n");
}

int main(int argc, char **argv)
{
    int provided, rank, nranks;
    MPI_Init_thread(&argc, &argv, MPI_THREAD_MULTIPLE, &provided);
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &nranks);
    /* MPI file errors return silently by default; make them abort instead
     * (also covers the MPI-IO calls HDF5 makes underneath). */
    MPI_File_set_errhandler(MPI_FILE_NULL, MPI_ERRORS_ARE_FATAL);

    const char *io_name = "none", *mode = "sync", *kname = "sleep", *dir = ".", *tag = "", *csv = NULL;
    const char *steps_csv = NULL, *pname = "vpic", *stage_dir = NULL, *units_from = NULL, *io_from = NULL;
    const char *ratio_s = NULL, *config = "", *workload = "", *ranks_csv = NULL;
    double tcomp = 2.0, units = -1, mb = 64;
    int steps = 5, durable = 1, alone_reps = 3, stage = 0, stage_inline = 0;
    enum { O_PATTERN = 256, O_STEPSCSV, O_STAGEDIR, O_STAGE, O_STAGEINL, O_UNITSFROM, O_IOFROM,
           O_RATIO, O_CONFIG, O_WORKLOAD, O_DGEMMN, O_STREAMN, O_MGN, O_MGVARS, O_RANKSCSV };
    static struct option opts[] = {
        {"io", 1, 0, 'i'}, {"mode", 1, 0, 'm'}, {"kernel", 1, 0, 'k'}, {"tcomp", 1, 0, 't'},
        {"mb", 1, 0, 'b'}, {"steps", 1, 0, 's'}, {"dir", 1, 0, 'd'}, {"units", 1, 0, 'u'},
        {"tag", 1, 0, 'g'}, {"csv", 1, 0, 'c'}, {"no-fsync", 0, 0, 'n'},
        {"alone-reps", 1, 0, 'a'}, {"pattern", 1, 0, O_PATTERN}, {"steps-csv", 1, 0, O_STEPSCSV},
        {"stage-dir", 1, 0, O_STAGEDIR}, {"stage", 0, 0, O_STAGE}, {"stage-inline", 0, 0, O_STAGEINL},
        {"units-from", 1, 0, O_UNITSFROM}, {"io-from", 1, 0, O_IOFROM}, {"ratio", 1, 0, O_RATIO},
        {"config", 1, 0, O_CONFIG}, {"workload", 1, 0, O_WORKLOAD}, {"dgemm-n", 1, 0, O_DGEMMN},
        {"stream-n", 1, 0, O_STREAMN}, {"mg-n", 1, 0, O_MGN}, {"mg-vars", 1, 0, O_MGVARS},
        {"ranks-csv", 1, 0, O_RANKSCSV},
        {0, 0, 0, 0}};
    for (int o; (o = getopt_long(argc, argv, "", opts, NULL)) != -1;) {
        switch (o) {
        case 'i': io_name = optarg; break;
        case 'm': mode = optarg; break;
        case 'k': kname = optarg; break;
        case 't': tcomp = atof(optarg); break;
        case 'b': mb = atof(optarg); break;
        case 's': steps = atoi(optarg); break;
        case 'd': dir = optarg; break;
        case 'u': units = atof(optarg); break;
        case 'g': tag = optarg; break;
        case 'c': csv = optarg; break;
        case 'n': durable = 0; break;
        case 'a': alone_reps = atoi(optarg); break;
        case O_PATTERN: pname = optarg; break;
        case O_STEPSCSV: steps_csv = optarg; break;
        case O_STAGEDIR: stage_dir = optarg; break;
        case O_STAGE: stage = 1; break;
        case O_STAGEINL: stage_inline = 1; break;
        case O_UNITSFROM: units_from = optarg; break;
        case O_IOFROM: io_from = optarg; break;
        case O_RATIO: ratio_s = optarg; break;
        case O_CONFIG: config = optarg; break;
        case O_WORKLOAD: workload = optarg; break;
        case O_DGEMMN: kparams.dgemm_n = atoi(optarg); break;
        case O_STREAMN: kparams.stream_n = atol(optarg); break;
        case O_MGN: kparams.mg_n = atoi(optarg); break;
        case O_MGVARS: kparams.mg_vars = atoi(optarg); break;
        case O_RANKSCSV: ranks_csv = optarg; break;
        default: if (!rank) usage(); MPI_Abort(MPI_COMM_WORLD, 1);
        }
    }
    int k = kernel_parse(kname), pat = pattern_parse(pname);
    const io_backend *be = strcmp(io_name, "none") ? find_backend(io_name) : NULL;
    if (k < 0 || pat < 0 || (strcmp(io_name, "none") && !be) || steps < 1) {
        if (!rank) usage();
        MPI_Abort(MPI_COMM_WORLD, 1);
    }
    if (!stage_dir) stage_dir = dir;
    if (provided < MPI_THREAD_MULTIPLE && !rank) fprintf(stderr, "warning: MPI_THREAD_MULTIPLE not provided\n");
    /* Counters of the main thread (perf_event_open is per thread; the other
     * threads, including those the DM starts later, are covered by process
     * CPU time minus main-thread CPU time). */
    ctr_init(rank);
    int nnodes;
    {
        MPI_Comm node;
        int lrank, leader;
        MPI_Comm_split_type(MPI_COMM_WORLD, MPI_COMM_TYPE_SHARED, rank, MPI_INFO_NULL, &node);
        MPI_Comm_rank(node, &lrank);
        leader = lrank == 0;
        MPI_Allreduce(&leader, &nnodes, 1, MPI_INT, MPI_SUM, MPI_COMM_WORLD);
        MPI_Comm_free(&node);
    }

    /* ---- I/O layout ---- */
    int rd = (pat == P_BDCATS || pat == P_RESTART);
    io_ctx ctx = {MPI_COMM_WORLD, rank, nranks, !strcmp(mode, "async"), durable,
                  rd ? stage_dir : dir, pat == P_RESTART ? "restart" : "vpic", 0, NULL, 0, NULL,
                  {NAN, NAN, NAN, NAN, NAN, NAN}};
    if (pat == P_RESTART) { ctx.nvars = 1; ctx.vars = restart_vars; }
    else { ctx.nvars = 8; ctx.vars = vpic_vars; }
    size_t rec = 0;
    for (int v = 0; v < ctx.nvars; v++) rec += vtype_size(ctx.vars[v].type);
    ctx.n = (size_t)(mb * 1048576.0) / rec;
    if (ctx.n == 0) ctx.n = 1;
    size_t sb = step_bytes(&ctx);

    /* Buffer sets: two alternating sets so that an in-flight async write or
     * prefetch never shares memory with the step being computed; a third
     * for the reads of vpic+bdcats. */
    enum { NSETS = 3 };
    void *mem[NSETS], *bufs[NSETS][IO_MAXVARS];
    for (int b = 0; b < NSETS; b++) {
        if (posix_memalign(&mem[b], 4096, sb)) MPI_Abort(MPI_COMM_WORLD, 1);
        char *p = mem[b];
        for (int v = 0; v < ctx.nvars; v++) {
            bufs[b][v] = p;
            for (size_t i = 0; i < ctx.n; i++) {
                if (ctx.vars[v].type == V_INT) ((int *)p)[i] = (int)(rank * ctx.n + i);
                else if (ctx.vars[v].type == V_FLOAT) ((float *)p)[i] = (float)(rank + 1e-3 * (i % 1000));
                else ((double *)p)[i] = rank + 1e-6 * i;
            }
            p += ctx.n * vtype_size(ctx.vars[v].type);
        }
    }
    if (!rank) { mkdir(dir, 0755); mkdir(stage_dir, 0755); }
    MPI_Barrier(MPI_COMM_WORLD);

    /* ---- staging of read inputs (sync, untimed) ---- */
    if ((stage || stage_inline) && rd && be) {
        io_ctx sc = ctx;
        sc.async = 0;
        sc.durable = 1;
        double t0 = now();
        if (be->open(&sc, IO_WRITE)) { if (!rank) fprintf(stderr, "stage: backend %s unavailable\n", io_name); MPI_Abort(MPI_COMM_WORLD, 6); }
        for (int s = 0; s < steps; s++) be->write_issue(&sc, s, bufs[s % 2]);
        be->write_wait(&sc);
        be->close(&sc);
        MPI_Barrier(MPI_COMM_WORLD);
        if (!rank)
            fprintf(stderr, "staged %s/%s %s: %d steps x %.1f MiB/rank x %d ranks in %.3f s\n", io_name,
                    pattern_names[pat], stage_dir, steps, sb / 1048576.0, nranks, now() - t0);
    }
    if (stage) {
        if (!rd && !rank) fprintf(stderr, "--stage: pattern %s reads no input, nothing staged\n", pattern_names[pat]);
        for (int b = 0; b < NSETS; b++) free(mem[b]);
        MPI_Finalize();
        return 0;
    }

    /* ---- compute sizing, calibration and standalone baseline (no I/O) ---- */
    double ratio = ratio_s ? parse_ratio(ratio_s) : 0, io_base = 0;
    if (ratio_s) {
        if (!io_from) { if (!rank) fprintf(stderr, "--ratio needs --io-from\n"); MPI_Abort(MPI_COMM_WORLD, 1); }
        char *e;
        io_base = strtod(io_from, &e);
        if (*e || e == io_from) {
            if (csv_lookup(io_from, "t_io_step", NULL, &io_base)) {
                if (!rank) fprintf(stderr, "--io-from %s: no t_io_step value\n", io_from);
                MPI_Abort(MPI_COMM_WORLD, 1);
            }
        }
        tcomp = ratio * io_base;
        if (!rank) fprintf(stderr, "tcomp = %.4g x base I/O %.4f s = %.4f s\n", ratio, io_base, tcomp);
    }
    if (units_from && k != K_NONE) {
        if (csv_lookup(units_from, "units", kname, &units)) {
            if (!rank) fprintf(stderr, "--units-from %s: no units for kernel %s\n", units_from, kname);
            MPI_Abort(MPI_COMM_WORLD, 1);
        }
        double tt;
        if (!csv_lookup(units_from, "tcomp_target", kname, &tt)) tcomp = tt;
        if (!ratio_s && !csv_lookup(units_from, "ratio", kname, &tt)) ratio = tt;
    }
    kernel_setup(k, MPI_COMM_WORLD, sb);
    /* AIO_GPU_PINNED=1 (GPU kernels): page-lock the I/O buffer sets, which are also the D2H destination
     * of the kernel output. Default (unset): pageable posix_memalign memory, which the CUDA/HIP driver
     * copies through a pinned staging buffer with the CPU. */
    int pinned = 0;
    {
        const char *e = getenv("AIO_GPU_PINNED");
        int gk = (k == K_GPU_SPIN || k == K_GPU_BLOCK || k == K_GPU_DGEMM);
        if (e && atoi(e) == 1 && gk) {
            pinned = 1;
            for (int b = 0; b < NSETS; b++)
                if (gpu_host_register(mem[b], sb)) {
                    fprintf(stderr, "aio_bench: rank %d: AIO_GPU_PINNED: host register failed\n", rank);
                    MPI_Abort(MPI_COMM_WORLD, 1);
                }
            if (!rank) printf("aio: I/O buffers pinned (AIO_GPU_PINNED=1), %d x %zu bytes per rank\n", NSETS, sb);
        }
    }
    double t_alone = 0, t_dm_alone = 0;
    if (k != K_NONE) {
        if (units < 0) units = calibrate(k, tcomp, MPI_COMM_WORLD, mem[0], sb);
        MPI_Bcast(&units, 1, MPI_DOUBLE, 0, MPI_COMM_WORLD);
        ctr_nan(alone_acc);
        alone_acc[A_HMPI] = alone_acc[A_HRUN] = alone_acc[A_KERN] = alone_acc[A_HALLR] = 0;
        alone_on = 1;
        for (int r = 0; r < alone_reps; r++) {
            double dm;
            t_alone += timed_max(k, units, MPI_COMM_WORLD, mem[0], sb, &dm) / alone_reps;
            t_dm_alone += dm / alone_reps;
        }
        alone_on = 0;
    } else {
        units = 0;
    }

    /* ---- open ---- */
    double t_init = now();
    int how = pat == P_VPIC ? IO_WRITE : pat == P_MIXED ? IO_RDWR : IO_READ;
    if (be && be->open(&ctx, how)) {
        if (!rank) fprintf(stderr, "backend %s unavailable for pattern %s\n", io_name, pattern_names[pat]);
        MPI_Abort(MPI_COMM_WORLD, 6);
    }
    MPI_Barrier(MPI_COMM_WORLD);
    t_init = now() - t_init;

    /* vpic+bdcats: write step 0 (untimed), then time reading it alone; the
     * standalone read time joins the compute-alone baseline. */
    double t_read_alone = 0;
    if (pat == P_MIXED && be) {
        be->write_issue(&ctx, 0, bufs[0]);
        be->write_wait(&ctx);
        for (int r = 0; r < alone_reps; r++) {
            double a, t, tm;
            MPI_Barrier(MPI_COMM_WORLD);
            a = now();
            be->read_issue(&ctx, 0, bufs[2]);
            be->read_wait(&ctx);
            t = now() - a;
            MPI_Allreduce(&t, &tm, 1, MPI_DOUBLE, MPI_MAX, MPI_COMM_WORLD);
            t_read_alone += tm / alone_reps;
        }
    }

    /* ---- timed loop ---- */
    enum { TC, TI, TW, TD, NT };
    double *tm = calloc((size_t)steps * NT, sizeof *tm);
#define T(s, x) tm[(size_t)(s) * NT + (x)]
    /* Root-cause table, per step and rank (see README "Root-cause columns").
     * Phases: compute = the COMPUTE interval (kernel + output + DM compute
     * hooks); io = the rest of the step (issue, wait, barrier, reads of
     * vpic+bdcats). */
    enum { R_TSS, R_TCS, R_TCE, R_TIE, R_TSE, R_COMP, R_ISSUE, R_WAIT, R_CC, R_CI = R_CC + CTR_N,
           R_IPC = R_CI + CTR_N, R_LLCK, R_KBW, R_HMPI, R_HSTEN, R_ST, R_HALLR = R_ST + (int)IO_STATS_N, R_N };
    double *rt = malloc((size_t)steps * R_N * sizeof *rt);
#define RT(s, x) rt[(size_t)(s) * R_N + (x)]
    for (size_t i = 0; i < (size_t)steps * R_N; i++) rt[i] = NAN;
    double kbpu = kernel_bytes_per_unit(k);
    double a, b, h0[3], h1[3];
    ctr_snap cs_step, cs_c0, cs_c1, cs_end;
#define COMPUTE(s, outbuf)                                                   \
    do {                                                                     \
        ctr_read(&cs_c0);                                                    \
        halo_times(k, h0);                                                   \
        RT(s, R_TCS) = rt_now();                                             \
        a = now();                                                           \
        if (be && be->compute_begin) be->compute_begin(&ctx);                \
        if (k != K_NONE) kernel_run(k, units);                               \
        b = now();                                                           \
        if (k != K_NONE) kernel_output(k, outbuf, sb);                       \
        if (be && be->compute_end) be->compute_end(&ctx);                    \
        T(s, TD) += now() - b;                                               \
        T(s, TC) += b - a;                                                   \
        RT(s, R_TCE) = rt_now();                                             \
        halo_times(k, h1);                                                   \
        ctr_read(&cs_c1);                                                    \
        ctr_accum(&RT(s, R_CC), &cs_c0, &cs_c1);                             \
        RT(s, R_HMPI) = h1[0] - h0[0];                                       \
        RT(s, R_HSTEN) = (h1[1] - h0[1]) - (h1[0] - h0[0]);                  \
        RT(s, R_HALLR) = h1[2] - h0[2];                                      \
        RT(s, R_KBW) = kbpu > 0 && b > a ? kbpu * units / (b - a) / 1e9 : NAN; \
        ctr_accum(&RT(s, R_CI), &cs_step, &cs_c0);                           \
        cs_step = cs_c1;                                                     \
    } while (0)
    /* TIMED is used for I/O calls and the I/O-phase barrier only. */
#define TIMED(s, x, stmt) do { a = now(); stmt; T(s, x) += now() - a; RT(s, R_TIE) = rt_now(); } while (0)
#define BARRIER(s) TIMED(s, TW, MPI_Barrier(MPI_COMM_WORLD))

    const int issue_barrier = getenv("AIO_ISSUE_BARRIER") && atoi(getenv("AIO_ISSUE_BARRIER"));
    MPI_Barrier(MPI_COMM_WORLD);
    double t0 = now();
    for (int s = 0; s < steps; s++) {
        void **cur = bufs[s % 2];
        for (size_t i = 0; i < IO_STATS_N; i++) ((double *)&ctx.st)[i] = NAN;
        ctr_nan(&RT(s, R_CC));
        ctr_nan(&RT(s, R_CI));
        RT(s, R_TSS) = rt_now();
        ctr_read(&cs_step);
        switch (pat) {
        case P_VPIC:
            COMPUTE(s, cur[0]);
            if (be) {
                if (ctx.async) TIMED(s, TW, be->write_wait(&ctx));
                TIMED(s, TI, be->write_issue(&ctx, s, cur));
                if (!ctx.async) TIMED(s, TW, be->write_wait(&ctx));
            }
            /* The I/O phase ends when every rank has finished it; without this
             * barrier, ranks that finish early would charge the imbalance to
             * the next compute phase (e.g., waiting in a halo exchange). */
            BARRIER(s);
            break;
        case P_BDCATS:
            if (be) {
                if (!ctx.async || s == 0) TIMED(s, TI, be->read_issue(&ctx, s, cur));
                TIMED(s, TW, be->read_wait(&ctx));
                if (ctx.async && s + 1 < steps) TIMED(s, TI, be->read_issue(&ctx, s + 1, bufs[(s + 1) % 2]));
            }
            BARRIER(s);
            COMPUTE(s, cur[0]);
            break;
        case P_RESTART:
            if (be) TIMED(s, TI, be->read_issue(&ctx, s, cur));
            if (be && !ctx.async) TIMED(s, TW, be->read_wait(&ctx));
            /* AIO_ISSUE_BARRIER=1 (diagnostic, off by default): every rank finishes
             * issuing before any starts computing, so compute no longer absorbs
             * issue skew (time charged to issue). */
            if (be && issue_barrier) TIMED(s, TI, MPI_Barrier(MPI_COMM_WORLD));
            COMPUTE(s, bufs[2][0]); /* cur is still being read into */
            if (be && ctx.async) TIMED(s, TW, be->read_wait(&ctx));
            BARRIER(s);
            break;
        case P_MIXED:
            if (be) {
                void **wb = bufs[(s + 1) % 2];
                if (ctx.async) TIMED(s, TW, be->write_wait(&ctx));
                TIMED(s, TI, be->write_issue(&ctx, s + 1, wb));
                if (!ctx.async) TIMED(s, TW, be->write_wait(&ctx));
            }
            BARRIER(s);
            /* foreground work: kernel (if any) + BD-CATS read of step s */
            COMPUTE(s, bufs[2][0]);
            if (be) {
                TIMED(s, TC, be->read_issue(&ctx, s, bufs[2]));
                TIMED(s, TC, be->read_wait(&ctx));
            }
            break;
        }
        ctr_read(&cs_end);
        ctr_accum(&RT(s, R_CI), &cs_step, &cs_end);
        RT(s, R_TSE) = rt_now();
        if (s + 1 < steps) memcpy(&RT(s, R_ST), &ctx.st, sizeof ctx.st);
        if (rank == 0 && getenv("AIO_DEBUG"))
            fprintf(stderr, "[aio] step %d comp=%.4f issue=%.4f wait=%.4f dm=%.4f\n", s, T(s, TC),
                    T(s, TI), T(s, TW), T(s, TD));
    }
    double tf = now();
    ctr_read(&cs_step);
    if (be) {
        be->write_wait(&ctx);
        be->read_wait(&ctx);
        be->close(&ctx);
    }
    MPI_Barrier(MPI_COMM_WORLD);
    double t_end = now();
    tf = t_end - tf;
    T(steps - 1, TW) += tf;
    double total = t_end - t0;
    /* The final drain + close belongs to the last step's I/O phase. */
    ctr_read(&cs_end);
    ctr_accum(&RT(steps - 1, R_CI), &cs_step, &cs_end);
    RT(steps - 1, R_TIE) = RT(steps - 1, R_TSE) = rt_now();
    memcpy(&RT(steps - 1, R_ST), &ctx.st, sizeof ctx.st);
    for (int s = 0; s < steps; s++) {
        RT(s, R_COMP) = T(s, TC);
        RT(s, R_ISSUE) = T(s, TI);
        RT(s, R_WAIT) = T(s, TW);
        /* process and thread CPU clocks are read a few ns apart: clamp the
         * resulting sub-microsecond negative background CPU */
        RT(s, R_CC + CTR_BG_CPU) = clamp0(RT(s, R_CC + CTR_BG_CPU));
        RT(s, R_CI + CTR_BG_CPU) = clamp0(RT(s, R_CI + CTR_BG_CPU));
        RT(s, R_IPC) = RT(s, R_CC + CTR_INSTR) / RT(s, R_CC + CTR_CYCLES);
        RT(s, R_LLCK) = 1e3 * RT(s, R_CC + CTR_LLC) / RT(s, R_CC + CTR_INSTR);
    }

    /* ---- reduce: per-step max over ranks ---- */
    double *tmax = calloc((size_t)steps * NT, sizeof *tmax), *iorank = calloc(steps, sizeof *iorank);
    double *iomax = calloc(steps, sizeof *iomax), tf_max, total_max;
    for (int s = 0; s < steps; s++) iorank[s] = T(s, TI) + T(s, TW);
    MPI_Reduce(tm, tmax, steps * NT, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(iorank, iomax, steps, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(&tf, &tf_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(&total, &total_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);

    /* ---- root-cause table: gather every rank (who was slow), aggregate per step ---- */
    static char cnames[2 * CTR_N][40];
    mcol rcol[R_N];
    {
        static const char *const stn[IO_STATS_N] = {"dm_pending_at_issue", "dm_queued_ops", "adios_begin_step_s",
                                                    "adios_puts_s", "adios_end_step_s", "io_memcpy_bytes"};
        const mcol fixed[] = {{"t_step_start", AGG_MIN}, {"t_compute_start", AGG_MIN}, {"t_compute_end", AGG_MAX},
                              {"t_io_end", AGG_MAX},     {"t_step_end", AGG_MAX},      {"compute_s", AGG_MAX},
                              {"io_issue_s", AGG_MAX},   {"io_wait_s", AGG_MAX}};
        for (int i = 0; i < R_CC; i++) rcol[i] = fixed[i];
        for (int i = 0; i < CTR_N; i++) {
            snprintf(cnames[i], sizeof cnames[i], "%s_compute", ctr_names[i]);
            snprintf(cnames[CTR_N + i], sizeof cnames[i], "%s_io", ctr_names[i]);
            rcol[R_CC + i] = (mcol){cnames[i], AGG_MAX};
            rcol[R_CI + i] = (mcol){cnames[CTR_N + i], AGG_MAX};
        }
        rcol[R_IPC] = (mcol){"ipc_compute", AGG_NONE};
        rcol[R_LLCK] = (mcol){"llc_miss_per_kinst_compute", AGG_NONE};
        rcol[R_KBW] = (mcol){"kernel_bw_gbs", AGG_SUM};
        rcol[R_HMPI] = (mcol){"halo_mpi_s", AGG_MAX};
        rcol[R_HSTEN] = (mcol){"halo_stencil_s", AGG_MAX};
        for (int i = 0; i < (int)IO_STATS_N; i++) rcol[R_ST + i] = (mcol){stn[i], AGG_MAX};
        rcol[R_ST + (int)IO_STATS_N - 1].agg = AGG_SUM; /* io_memcpy_bytes: summed like `bytes` */
        rcol[R_HALLR] = (mcol){"halo_allreduce_s", AGG_MAX}; /* part of halo_mpi_s */
    }
    char *hosts = NULL;
    int *pids = NULL;
    double *rall = mt_gather(rt, steps, R_N, MPI_COMM_WORLD, &hosts, &pids);
    /* standalone counters: sums (for ratios) and max over ranks, per rep */
    double asum[A_N + 1], amax[A_N + 1];
    for (int i = 0; i < A_N; i++) alone_acc[i] /= alone_reps > 0 ? alone_reps : 1;
    if (k == K_NONE || alone_reps < 1) for (int i = 0; i < A_N; i++) alone_acc[i] = NAN;
    {
        double loc[A_N + 1];
        memcpy(loc, alone_acc, sizeof alone_acc);
        loc[CTR_BG_CPU] = clamp0(loc[CTR_BG_CPU]);
        loc[A_HRUN] -= loc[A_HMPI]; /* stencil part of the halo kernel */
        /* achieved kernel bandwidth of this rank alone (same definition as kernel_bw_gbs) */
        loc[A_N] = kbpu > 0 && loc[A_KERN] > 0 ? kbpu * units / loc[A_KERN] / 1e9 : NAN;
        MPI_Reduce(loc, asum, A_N + 1, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
        MPI_Reduce(loc, amax, A_N + 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    }
    double kbw_alone = asum[A_N] / nnodes;

    if (!rank) {
        double comp = 0, io = 0, iss = 0, wt = 0, dm = 0;
        double alone = t_alone + t_read_alone;
        double step_b = (double)sb * nranks * (pat == P_MIXED ? 2 : 1);
#define TM(s, x) tmax[(size_t)(s) * NT + (x)]
        for (int s = 0; s < steps; s++) {
            comp += TM(s, TC) / steps; iss += TM(s, TI) / steps; wt += TM(s, TW) / steps;
            dm += TM(s, TD) / steps; io += iomax[s] / steps;
        }
        double gb = step_b * steps / 1e9;
        /* Per-step root-cause values (appended to the steps CSV; their means
         * over steps 1.. go to the summary). */
        enum { NSV_MAX = 64 };
        const char *svn[NSV_MAX];
        int nsv = 0;
        double *sv = malloc((size_t)steps * NSV_MAX * sizeof *sv);
#define SV(s, j) sv[(size_t)(s) * NSV_MAX + (j)]
        for (int s = 0; s < steps; s++) {
            int j = 0;
#define ADD(nm, v) do { svn[j] = (nm); SV(s, j) = (v); j++; } while (0)
#define AGG(c) mt_agg(rall, nranks, steps, R_N, s, (c), rcol[c].agg)
#define SUMC(c) mt_agg(rall, nranks, steps, R_N, s, (c), AGG_SUM)
            for (int c = R_TSS; c <= R_TSE; c++) ADD(rcol[c].name, AGG(c));
            ADD("slowest_rank", mt_argmax(rall, nranks, steps, R_N, s, R_COMP));
            for (int c = R_CC; c < R_CC + 2 * CTR_N; c++) ADD(rcol[c].name, AGG(c));
            ADD("ipc_compute", SUMC(R_CC + CTR_INSTR) / SUMC(R_CC + CTR_CYCLES));
            ADD("llc_miss_per_kinst_compute", 1e3 * SUMC(R_CC + CTR_LLC) / SUMC(R_CC + CTR_INSTR));
            ADD("kernel_bw_node_gbs", SUMC(R_KBW) / nnodes);
            ADD("kernel_bw_alone_node_gbs", kbw_alone);
            for (int c = R_HMPI; c < R_N; c++) ADD(rcol[c].name, AGG(c));
            nsv = j;
#undef ADD
#undef AGG
#undef SUMC
        }
        if (steps_csv) {
            FILE *f = fopen(steps_csv, "w");
            if (!f) fprintf(stderr, "cannot write %s: %s\n", steps_csv, strerror(errno));
            else {
                fprintf(f, "step,rank_max_compute_s,compute_alone_s,io_issue_s,io_wait_s,datamove_s,bytes");
                for (int j = 0; j < nsv; j++) fprintf(f, ",%s", svn[j]);
                fprintf(f, ",counters\n");
                for (int s = 0; s < steps; s++) {
                    fprintf(f, "%d,%.6f,%.6f,%.6f,%.6f,%.6f,%.0f", s, TM(s, TC), alone, TM(s, TI),
                            TM(s, TW), TM(s, TD), step_b);
                    for (int j = 0; j < nsv; j++) { fputc(',', f); mt_put(f, svn[j], SV(s, j)); }
                    fprintf(f, ",%s\n", ctr_status());
                }
                fclose(f);
            }
        }
        if (ranks_csv) mt_write_ranks(ranks_csv, rcol, R_N, rall, nranks, steps, hosts, pids);
        FILE *f = csv ? fopen(csv, "a") : stdout;
        if (!f) { fprintf(stderr, "cannot write %s: %s\n", csv, strerror(errno)); f = stdout; }
        int new_file = f != stdout && ftell(f) == 0;
        if (new_file)
            fprintf(f, "config,workload,io,mode,pattern,kernel,tag,durable,nranks,mib_per_rank,steps,"
                       "ratio,tcomp_target,units,t_alone,t_read_alone,t_dm_alone,t_comp,slowdown,t_dm,"
                       "t_io_issue,t_io_wait,t_io_step,t_final,t_total,t_init,gb,gbs");
        /* root-cause summary: means over steps 1.. (step 0 = warm-up) of the
         * steps-CSV columns below, plus the standalone (alone) counterparts */
        static const char *const sumcols[] = {
            "main_cpu_s_compute", "bg_cpu_s_compute", "main_cpu_s_io", "bg_cpu_s_io", "vcsw_compute",
            "ivcsw_compute", "vcsw_io", "ivcsw_io", "task_clock_s_compute", "ctx_switches_compute",
            "cpu_migrations_compute", "ipc_compute", "llc_miss_per_kinst_compute", "kernel_bw_node_gbs",
            "halo_mpi_s", "halo_stencil_s", "dm_pending_at_issue", "dm_queued_ops", "adios_begin_step_s",
            "adios_puts_s", "adios_end_step_s", "io_memcpy_bytes", "halo_allreduce_s"};
        const int nsum = (int)(sizeof sumcols / sizeof *sumcols);
        if (new_file) {
            for (int i = 0; i < nsum; i++) fprintf(f, ",%s", sumcols[i]);
            fprintf(f, ",ipc_alone,llc_miss_per_kinst_alone,main_cpu_s_alone,bg_cpu_s_alone,"
                       "kernel_bw_alone_node_gbs,halo_mpi_alone_s,halo_stencil_alone_s,halo_allreduce_alone_s,"
                       "nnodes,counters\n");
        }
        fprintf(f, "%s,%s,%s,%s,%s,%s,%s,%d,%d,%.3f,%d,%.4g,%.4f,%.6g,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,"
                   "%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f",
                config, workload, io_name, mode, pattern_names[pat], kname, tag, durable, nranks,
                sb / 1048576.0, steps, ratio, tcomp, units, t_alone, t_read_alone, t_dm_alone, comp,
                alone > 0 ? comp / alone : 0, dm, iss, wt, io, tf_max, total_max, t_init, gb,
                total_max > 0 ? gb / total_max : 0);
        /* (the row has no trailing newline yet) */
        {
            double *col = malloc(steps * sizeof *col);
            for (int i = 0; i < nsum; i++) {
                int j = 0;
                while (j < nsv && strcmp(svn[j], sumcols[i])) j++;
                for (int s = 0; s < steps; s++) col[s] = j < nsv ? SV(s, j) : NAN;
                fputc(',', f);
                mt_put(f, sumcols[i], mt_mean(col, steps, 1));
            }
            free(col);
            double av[] = {asum[CTR_INSTR] / asum[CTR_CYCLES], 1e3 * asum[CTR_LLC] / asum[CTR_INSTR],
                           amax[CTR_MAIN_CPU], amax[CTR_BG_CPU],
                           kbw_alone, amax[A_HMPI], amax[A_HRUN], amax[A_HALLR]};
            for (size_t i = 0; i < sizeof av / sizeof *av; i++) { fputc(',', f); mt_put(f, "", av[i]); }
            fprintf(f, ",%d,%s\n", nnodes, ctr_status());
        }
        if (f != stdout) fclose(f);
        free(sv);
        fprintf(stderr,
                "%s/%s/%s/%s P=%d alone=%.3f comp=%.3f (x%.2f) io/step=%.3f (issue %.3f wait %.3f) "
                "final=%.3f total=%.3f\n",
                io_name, mode, pattern_names[pat], kname, nranks, alone, comp, alone > 0 ? comp / alone : 0,
                io, iss, wt, tf_max, total_max);
    }
    free(rall);
    free(hosts);
    free(pids);
    free(rt);
    ctr_finalize();
    if (pinned) for (int bb = 0; bb < NSETS; bb++) gpu_host_unregister(mem[bb]);
    kernel_teardown(k);
    for (int bb = 0; bb < NSETS; bb++) free(mem[bb]);
    MPI_Finalize();
    return 0;
}
