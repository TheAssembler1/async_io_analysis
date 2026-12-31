/* gpu_dlio: GPU compute kernel fed by a DLIO-style data loader, with
 * periodic checkpoints, for the "GPU kernel + DLIO" workload (HDF5, PDC).
 *
 * Per rank (one GPU or APU per rank), step s = 0 .. steps-1:
 *
 *   read    async: wait for batch s (prefetched during step s-1), then issue
 *                  the read of batch s+1 into the other host buffer
 *           sync:  read batch s (blocking)
 *   H2D     gpu_h2d(batch s)                      -> datamove (device events)
 *   kernel  BabelStream triad+dot x units         -> compute (host wall),
 *                                                    kernel (device events)
 *   every K steps (s+1 % K == 0):
 *           wait for the previous checkpoint (async), gpu_d2h(out) -> datamove,
 *           write checkpoint (async: issue only; sync: blocking)
 *   extra copy (--xcopy-frac F > 0): H2D + D2H round trips of host buffers
 *           sized so that the copy alone takes F x standalone compute; timed
 *           with device events (xcopy_h2d_s, xcopy_d2h_s), standalone time
 *           xcopy_alone_s.  Measures how background I/O slows copies the
 *           application makes every step.
 *           With --sub-steps N > 1 the step's kernel is split into N parts and
 *           the extra copy into N equal copies, one before each part, so the
 *           copies are spread over the window the background read runs in;
 *           --copies-csv gets one row per copy and rank (wall start/end from the
 *           start of the timed loop, event times, and whether the next read /
 *           the checkpoint was still in flight before and after the copy:
 *           dl_io.busy, polled outside the copy).
 *   barrier (stands in for the data-parallel gradient allreduce)
 *
 * The dataset follows DLIO's HDF5 layout (default: one file per sample with
 * "records_0" uint8, as DLIO generates unet3d; --layout shared: one file)
 * with the sample size and batch size of an MLPerf Storage v2.0 workload
 * (--workload, default unet3d: 140 MiB samples, batch 7 = 979 MiB/step).  It is generated before the timed run
 * (untimed); rank r writes the batches that rank r+ppn (the next node) reads,
 * so a node never reads data it wrote from its page cache.  Reads of
 * successive "epochs" over the dataset rotate by one more node.
 *
 * Before the timed run, with all ranks running concurrently and no I/O:
 *   - the kernel is calibrated to --tcomp seconds (host wall, max over ranks),
 *     unless --units is given (pass the units of the sync HDF5 baseline to
 *     keep compute identical across data managers);
 *   - standalone compute, H2D and D2H times are measured (--alone-reps).
 *
 * Output (rank 0): summary row appended to --csv, per-step rows (max over
 * ranks) to --steps-csv; columns follow bench/DESIGN.md plus datamove_alone_s
 * and the separate h2d/d2h/kernel times, then the root-cause columns (phase
 * timestamps, per-phase thread/process counters, achieved H2D/D2H bandwidth;
 * src/aio_metrics.h, bench/synthetic/README.md "Root-cause columns"); per
 * rank with --ranks-csv.  Phases: compute = gpu_bs_run (kernel launch to
 * completion, host side); io = the rest of the step. */
#define _GNU_SOURCE
#include "gpu_dlio.h"
#include "gpu_api.h"
#include "aio_metrics.h"
#include <getopt.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

double dl_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

MPI_Info dl_romio_hints(void)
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

/* DLIO / MLPerf Storage v2.0 workload shapes (mlcommons/storage tag v2.0,
 * configs/dlio/workload/<name>_a100.yaml): record_length_bytes (mean; the
 * stdev is not modelled), reader.batch_size, train.computation_time (A100),
 * model.model_size.  MI300A has no MLPerf Storage config; the A100 values are
 * used unless a _mi300a variant exists.  Sample sizes are rounded up to a
 * multiple of 4. */
static const struct preset {
    const char *name;
    size_t sample_bytes;
    int batch;
    double comp_s;
    size_t model_bytes;
} presets[] = {
    {"unet3d", 146600628, 7, 0.636, 499153191},   /* 7 x 139.8 MiB = 979 MiB/batch */
    /* Tuolumne: same shape; computation_time of unet3d_h100.yaml (MI300A ~ H100
     * assumption, as bench/ml/configs/workload/unet3d_hdf5_mi300a.yaml). */
    {"unet3d_mi300a", 146600628, 7, 0.323, 499153191},
    {"resnet50", 114660, 400, 0.435, 0},          /* 43.7 MiB/batch */
    {"cosmoflow", 2828486, 1, 0.00551, 0},        /* 2.7 MiB/batch */
    {"custom", 1 << 20, 1, 0.1, 0},
};

static void fill_batch(const dl_ctx *c, void *buf, uint64_t row0)
{
    size_t spf = c->sample_bytes / sizeof(float);
    for (int k = 0; k < c->batch; k++) {
        float *x = (float *)buf + (size_t)k * spf;
        x[0] = (float)((row0 + k) % (1u << 24));
        for (size_t i = 1; i < spf; i++) x[i] = 0.25f + 1e-3f * (float)(i & 1023);
    }
}

static int check_batch(const dl_ctx *c, const void *buf, uint64_t row0)
{
    size_t spf = c->sample_bytes / sizeof(float);
    int bad = 0;
    for (int k = 0; k < c->batch; k++)
        bad += ((const float *)buf)[(size_t)k * spf] != (float)((row0 + k) % (1u << 24));
    return bad;
}

static double max_over(double t, MPI_Comm comm)
{
    double m;
    MPI_Allreduce(&t, &m, 1, MPI_DOUBLE, MPI_MAX, comm);
    return m;
}

static double timed_compute(double units, MPI_Comm comm, double *kern)
{
    MPI_Barrier(comm);
    double t0 = dl_now();
    double k = gpu_bs_run(units);
    double t = dl_now() - t0;
    if (kern) *kern = max_over(k, comm);
    return max_over(t, comm);
}

/* Units whose concurrent standalone run takes tcomp (as aio_bench's calibrate()). */
static double calibrate(double tcomp, double warmup, MPI_Comm comm)
{
    double u = 1, t;
    timed_compute(u, comm, NULL);
    for (double w = 0; w < warmup; u *= 2) w += timed_compute(u, comm, NULL);
    u = 1;
    while ((t = timed_compute(u, comm, NULL)) < 0.1 * tcomp) u *= 4;
    for (int it = 0; it < 2; it++) {
        u = u * tcomp / t;
        if (u < 1) u = 1;
        t = timed_compute(u, comm, NULL);
    }
    u = u * tcomp / t;
    return u < 1 ? 1 : round(u);
}

static void usage(void)
{
    fprintf(stderr,
            "usage: gpu_dlio --io {hdf5|pdc} --mode {sync|async} [--workload unet3d|unet3d_mi300a|resnet50|cosmoflow|custom]\n"
            "  [--sample-bytes B] [--batch N] [--steps n=10] [--ckpt-every K=2 (0: none)] [--ckpt-mib MiB=1024]\n"
            "  [--tcomp s (default: workload computation_time)] [--units u] [--mem explicit|unified]\n"
            "  [--host-wait spin|block] [--dataset-batches D (default: steps)] [--dir path=.]\n"
            "  [--data-dir path (dataset; default --dir)]\n"
            "  [--csv file] [--steps-csv file] [--config-id id] [--alone-reps n=3] [--warmup s]\n"
            "  [--layout fpp|shared (HDF5: file per sample as DLIO, or one shared file)]\n"
            "  [--no-fsync] [--reuse] [--gen-only] [--ranks-csv file]\n"
            "  [--xcopy-frac F (extra H2D+D2H per step = F x standalone compute; default 0 = none)]\n"
            "  [--sub-steps N (split kernel and extra copy into N parts per step)] [--copies-csv file]\n");
}

typedef struct {
    double comp, alone, issue, wait, dm, dm_alone, h2d, d2h, kern, sync, step, bytes, xh2d, xd2h, xalone;
} step_rec;
#define NREC (sizeof(step_rec) / sizeof(double))

int main(int argc, char **argv)
{
    int provided, rank, nranks;
    MPI_Init_thread(&argc, &argv, MPI_THREAD_MULTIPLE, &provided);
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &nranks);
    MPI_File_set_errhandler(MPI_FILE_NULL, MPI_ERRORS_ARE_FATAL);

    const char *io_name = "hdf5", *mode = "sync", *wl = "unet3d", *dir = ".", *csv = NULL,
               *steps_csv = NULL, *ranks_csv = NULL, *config_id = "", *mem = "explicit", *hostwait = "spin", *layout = "fpp", *data_dir = NULL;
    long long sample_bytes = 0;
    int batch = 0, steps = 10, ckpt_every = 2, alone_reps = 3, dsb = 0, durable = 1, reuse = 0, gen_only = 0;
    double ckpt_mib = 1024, tcomp = -1, units = -1, warmup = -1, xcopy_frac = 0;
    int nsub = 1;
    const char *copies_csv = NULL;
    static struct option opts[] = {
        {"io", 1, 0, 'i'}, {"mode", 1, 0, 'm'}, {"workload", 1, 0, 'w'}, {"sample-bytes", 1, 0, 'S'},
        {"batch", 1, 0, 'B'}, {"steps", 1, 0, 's'}, {"ckpt-every", 1, 0, 'K'}, {"ckpt-mib", 1, 0, 'C'},
        {"tcomp", 1, 0, 't'}, {"units", 1, 0, 'u'}, {"mem", 1, 0, 'M'}, {"host-wait", 1, 0, 'H'},
        {"dataset-batches", 1, 0, 'D'}, {"dir", 1, 0, 'd'}, {"csv", 1, 0, 'c'}, {"steps-csv", 1, 0, 'p'},
        {"config-id", 1, 0, 'g'}, {"alone-reps", 1, 0, 'a'}, {"warmup", 1, 0, 'W'},
        {"layout", 1, 0, 'L'}, {"data-dir", 1, 0, 'E'}, {"no-fsync", 0, 0, 'n'}, {"reuse", 0, 0, 'r'}, {"gen-only", 0, 0, 'G'}, {"ranks-csv", 1, 0, 'R'}, {"xcopy-frac", 1, 0, 'X'}, {"sub-steps", 1, 0, 'N'}, {"copies-csv", 1, 0, 'Y'}, {0, 0, 0, 0}};
    for (int o; (o = getopt_long(argc, argv, "", opts, NULL)) != -1;) {
        switch (o) {
        case 'i': io_name = optarg; break;
        case 'm': mode = optarg; break;
        case 'w': wl = optarg; break;
        case 'S': sample_bytes = atoll(optarg); break;
        case 'B': batch = atoi(optarg); break;
        case 's': steps = atoi(optarg); break;
        case 'K': ckpt_every = atoi(optarg); break;
        case 'C': ckpt_mib = atof(optarg); break;
        case 't': tcomp = atof(optarg); break;
        case 'u': units = atof(optarg); break;
        case 'M': mem = optarg; break;
        case 'H': hostwait = optarg; break;
        case 'D': dsb = atoi(optarg); break;
        case 'd': dir = optarg; break;
        case 'c': csv = optarg; break;
        case 'p': steps_csv = optarg; break;
        case 'g': config_id = optarg; break;
        case 'a': alone_reps = atoi(optarg); break;
        case 'W': warmup = atof(optarg); break;
        case 'L': layout = optarg; break;
        case 'E': data_dir = optarg; break;
        case 'n': durable = 0; break;
        case 'r': reuse = 1; break;
        case 'G': gen_only = 1; break;
        case 'R': ranks_csv = optarg; break;
        case 'X': xcopy_frac = atof(optarg); break;
        case 'N': nsub = atoi(optarg) > 0 ? atoi(optarg) : 1; break;
        case 'Y': copies_csv = optarg; break;
        default: if (!rank) usage(); MPI_Abort(MPI_COMM_WORLD, 1);
        }
    }
    const struct preset *pr = NULL;
    for (size_t i = 0; i < sizeof presets / sizeof *presets; i++)
        if (!strcmp(wl, presets[i].name)) pr = &presets[i];
    const dl_io *io = !strcmp(io_name, "hdf5") ? &dl_io_hdf5 : !strcmp(io_name, "pdc") ? &dl_io_pdc : NULL;
    int mem_mode = !strcmp(mem, "unified") ? GPU_MEM_UNIFIED : GPU_MEM_EXPLICIT;
    if (!pr || !io || steps < 1 || (strcmp(mode, "sync") && strcmp(mode, "async")) ||
        (strcmp(mem, "explicit") && strcmp(mem, "unified")) || (strcmp(layout, "fpp") && strcmp(layout, "shared"))) {
        if (!rank) usage();
        MPI_Abort(MPI_COMM_WORLD, 1);
    }
    if (provided < MPI_THREAD_MULTIPLE && !rank) fprintf(stderr, "warning: MPI_THREAD_MULTIPLE not provided\n");

    ctr_init(rank);

    /* ---- node-local rank / ranks per node ---- */
    MPI_Comm node;
    int lrank, lsize, ppn;
    MPI_Comm_split_type(MPI_COMM_WORLD, MPI_COMM_TYPE_SHARED, rank, MPI_INFO_NULL, &node);
    MPI_Comm_rank(node, &lrank);
    MPI_Comm_size(node, &lsize);
    MPI_Allreduce(&lsize, &ppn, 1, MPI_INT, MPI_MAX, MPI_COMM_WORLD);

    /* ---- shapes ---- */
    dl_ctx c = {0};
    c.comm = MPI_COMM_WORLD;
    c.rank = rank;
    c.nranks = nranks;
    c.ppn = ppn;
    c.async = !strcmp(mode, "async");
    c.durable = durable;
    {   /* AIO_GPU_CKPT_FLUSH_AT_WAIT=1: HDF5 async durable checkpoints issue H5Fflush_async in ckpt_wait
         * instead of right after the write. vol-async runs that flush as a blocking call that waits for
         * every queued operation, so with the default (0) the checkpoint issue returns only after the
         * write (and any queued read) is done, i.e. the checkpoint is effectively synchronous. */
        const char *e = getenv("AIO_GPU_CKPT_FLUSH_AT_WAIT");
        c.ckpt_flush_at_wait = e && atoi(e) == 1;
        if (rank == 0 && c.ckpt_flush_at_wait) printf("gpu_dlio: checkpoint flush deferred to ckpt_wait\n");
    }
    c.fpp = !strcmp(layout, "fpp");
    c.dir = data_dir ? data_dir : dir;
    c.ckpt_dir = dir;
    c.sample_bytes = (size_t)(sample_bytes > 0 ? sample_bytes : (long long)pr->sample_bytes);
    c.sample_bytes = (c.sample_bytes + 3) / 4 * 4;
    c.batch = batch > 0 ? batch : pr->batch;
    c.batch_bytes = c.sample_bytes * c.batch;
    c.ckpt_bytes = (size_t)(ckpt_mib * 1048576.0) / 4 * 4;
    if (dsb <= 0) dsb = steps;
    c.nsamples = (uint64_t)nranks * dsb * c.batch;
    char name[256];
    snprintf(name, sizeof name, "dlio_%s_s%zu_b%d_d%d_%s", wl, c.sample_bytes, c.batch, dsb, layout);
    c.name = name;
    if (tcomp < 0) tcomp = pr->comp_s;
    if (!rank) {
        mkdir(dir, 0755);
        mkdir(c.dir, 0755);
        fprintf(stderr, "[gpu_dlio] %s/%s workload=%s sample=%zu B batch=%d (%.1f MiB) dataset=%llu samples "
                        "(%.2f GiB, %s) ckpt=%.1f MiB every %d steps mem=%s runtime=%s ppn=%d\n",
                io->name, mode, wl, c.sample_bytes, c.batch, c.batch_bytes / 1048576.0,
                (unsigned long long)c.nsamples, (double)c.nsamples * c.sample_bytes / 1073741824.0, layout,
                c.ckpt_bytes / 1048576.0, ckpt_every, mem, gpu_runtime_name(), ppn);
    }
    MPI_Barrier(MPI_COMM_WORLD);

    /* ---- dataset generation (untimed): rank r writes slot r of every batch set ---- */
    double t_gen = dl_now();
    if (!(reuse && io->exists(&c))) {
        void *gbuf = NULL;
        if (posix_memalign(&gbuf, 4096, c.batch_bytes)) MPI_Abort(MPI_COMM_WORLD, 3);
        uint64_t *rows = malloc(dsb * sizeof *rows);
        for (int d = 0; d < dsb; d++) rows[d] = ((uint64_t)d * nranks + rank) * c.batch;
        if (io->generate(&c, dsb, rows, gbuf, fill_batch)) {
            if (!rank) fprintf(stderr, "[gpu_dlio] dataset generation failed (%s)\n", io->name);
            MPI_Abort(MPI_COMM_WORLD, 5);
        }
        free(rows);
        free(gbuf);
    } else if (!rank) {
        fprintf(stderr, "[gpu_dlio] reusing dataset %s\n", name);
    }
    MPI_Barrier(MPI_COMM_WORLD);
    t_gen = dl_now() - t_gen;
    if (!rank) fprintf(stderr, "[gpu_dlio] dataset ready in %.2f s\n", t_gen);
    if (gen_only) {
        io->close(&c);
        MPI_Comm_free(&node);
        MPI_Finalize();
        return 0;
    }

    /* ---- device + buffers ---- */
    int rt_cpu = !strcmp(gpu_runtime_name(), "cpu");
    if (gpu_bs_setup(lrank, c.batch_bytes, c.ckpt_bytes, mem_mode, !strcmp(hostwait, "block"))) {
        fprintf(stderr, "[gpu_dlio] rank %d: no GPU device (runtime %s)\n", rank, gpu_runtime_name());
        MPI_Abort(MPI_COMM_WORLD, 2);
    }
    if (rt_cpu && !rank) fprintf(stderr, "[gpu_dlio] WARNING: CPU fallback (gpu_stub): kernel and copies run on the host\n");
    void *hbuf[2] = {gpu_host_alloc(c.batch_bytes), gpu_host_alloc(c.batch_bytes)};
    void *cbuf = ckpt_every > 0 ? gpu_host_alloc(c.ckpt_bytes) : NULL;
    if (!hbuf[0] || !hbuf[1] || (ckpt_every > 0 && !cbuf)) MPI_Abort(MPI_COMM_WORLD, 3);
    if (cbuf) memset(cbuf, 0, c.ckpt_bytes);

    /* ---- calibration and standalone baselines (no I/O) ---- */
    fill_batch(&c, hbuf[0], 0);
    fill_batch(&c, hbuf[1], 0);
    gpu_h2d(hbuf[0], c.batch_bytes);
    if (warmup < 0) warmup = rt_cpu ? 0 : 5.0; /* GPUs boost only under sustained load */
    if (tcomp <= 0) units = 0;
    else if (units < 0) units = calibrate(tcomp, warmup, MPI_COMM_WORLD);
    MPI_Bcast(&units, 1, MPI_DOUBLE, 0, MPI_COMM_WORLD);
    double comp_alone = 0, kern_alone = 0, h2d_alone = 0, d2h_alone = 0;
    for (int r = 0; r < alone_reps; r++) {
        double k;
        MPI_Barrier(MPI_COMM_WORLD);
        h2d_alone += max_over(gpu_h2d(hbuf[r & 1], c.batch_bytes), MPI_COMM_WORLD) / alone_reps;
        comp_alone += timed_compute(units, MPI_COMM_WORLD, &k) / alone_reps;
        kern_alone += k / alone_reps;
        if (cbuf) {
            MPI_Barrier(MPI_COMM_WORLD);
            d2h_alone += max_over(gpu_d2h(cbuf, c.ckpt_bytes), MPI_COMM_WORLD) / alone_reps;
        }
    }
    if (!rank)
        fprintf(stderr, "[gpu_dlio] units=%.0f compute_alone=%.4f kernel_alone=%.4f h2d_alone=%.4f d2h_alone=%.4f\n",
                units, comp_alone, kern_alone, h2d_alone, d2h_alone);

    /* ---- extra per-step copy (--xcopy-frac): chunks of up to batch_bytes, each an
     * H2D of the consumed batch buffer and a D2H into its own pinned buffer ---- */
    size_t xchunk = c.batch_bytes, xbytes = 0;
    void *xbuf = NULL;
    double xcopy_alone = 0;
    if (xcopy_frac > 0 && mem_mode == GPU_MEM_EXPLICIT) {
        xbuf = gpu_host_alloc(xchunk);
        if (!xbuf) MPI_Abort(MPI_COMM_WORLD, 3);
        double pair = 0;
        for (int r = 0; r < 3; r++) {
            MPI_Barrier(MPI_COMM_WORLD);
            pair += max_over(gpu_h2d(hbuf[0], xchunk) + gpu_d2h(xbuf, xchunk), MPI_COMM_WORLD) / 3;
        }
        xbytes = pair > 0 ? (size_t)(xcopy_frac * comp_alone / pair * (double)xchunk) : 0;
        MPI_Bcast(&xbytes, sizeof xbytes, MPI_BYTE, 0, MPI_COMM_WORLD);
        for (int r = 0; r < alone_reps; r++) {
            MPI_Barrier(MPI_COMM_WORLD);
            double xs = 0;
            for (int k = 0; k < nsub; k++) {
                size_t lo = xbytes * k / nsub, hi = xbytes * (k + 1) / nsub;
                for (size_t done = lo; done < hi; done += xchunk) {
                    size_t b = hi - done < xchunk ? hi - done : xchunk;
                    xs += gpu_h2d(hbuf[r & 1], b) + gpu_d2h(xbuf, b);
                }
            }
            xcopy_alone += max_over(xs, MPI_COMM_WORLD) / (alone_reps > 0 ? alone_reps : 1);
        }
        if (!rank)
            fprintf(stderr, "[gpu_dlio] xcopy: frac=%.3f bytes=%.1f MiB pair(%.0f MiB)=%.4f alone=%.4f (%.1f%% of compute)\n",
                    xcopy_frac, xbytes / 1048576.0, xchunk / 1048576.0, pair, xcopy_alone,
                    comp_alone > 0 ? 100 * xcopy_alone / comp_alone : 0);
        if (!rank && nsub > 1)
            fprintf(stderr, "[gpu_dlio] sub-steps=%d: copy %.1f MiB before each kernel part, alone %.4f s\n", nsub,
                    xbytes / nsub / 1048576.0, xcopy_alone / nsub);
    } else if (xcopy_frac > 0 && !rank) {
        fprintf(stderr, "[gpu_dlio] WARNING: --xcopy-frac needs --mem explicit; no extra copy\n");
    }

    /* ---- timed loop ---- */
    double t_open = dl_now();
    if (io->open(&c)) {
        if (!rank) fprintf(stderr, "[gpu_dlio] backend %s unavailable\n", io->name);
        MPI_Abort(MPI_COMM_WORLD, 6);
    }
    t_open = dl_now() - t_open;

    int nnodes = (nranks + ppn - 1) / ppn;
    step_rec *rec = calloc(steps, sizeof *rec);
    /* per copy (--sub-steps): step, part, t_start, t_end, h2d, d2h, busy before, busy after, poll s */
    enum { CP_STEP, CP_SUB, CP_T0, CP_T1, CP_H2D, CP_D2H, CP_BB, CP_BA, CP_POLL, CP_N };
    int use_sub = nsub > 1 && xbytes > 0;
    double *cp = use_sub ? calloc((size_t)steps * nsub * CP_N, sizeof *cp) : NULL;
    if (use_sub) setenv("AIO_GPU_READ_WAITER", "1", 1); /* PDC: helper thread per async read (dl_io_pdc.c) */
    /* Root-cause table, per step and rank (src/aio_metrics.h). */
    enum { R_TSS, R_TCS, R_TCE, R_TIE, R_TSE, R_COMP, R_H2D, R_D2H, R_ISSUE, R_WAIT, R_CC,
           R_CI = R_CC + CTR_N, R_IPC = R_CI + CTR_N, R_LLCK, R_H2DBW, R_D2HBW, R_MEMCPY, R_N };
    double *rt = malloc((size_t)steps * R_N * sizeof *rt);
#define RT(s, x) rt[(size_t)(s) * R_N + (x)]
    for (size_t i = 0; i < (size_t)steps * R_N; i++) rt[i] = NAN;
    ctr_snap cs_step, cs_c0, cs_c1;
    /* Bytes the DM copies in this process: vol-async (ENABLE_WRITE_MEMCPY)
     * copies each checkpoint H5Dwrite_async buffer; PDC_REGION_STATIC copies
     * written regions into per-server buffers and read regions out of the
     * bulk buffers (estimates, see bench/synthetic/README.md). */
    const char *vol = getenv("HDF5_VOL_CONNECTOR");
    int is_pdc = !strcmp(io->name, "pdc"), avol = !is_pdc && c.async && vol && !strncmp(vol, "async", 5);
    int bad = 0, nckpt = 0;
    /* Row of the batch rank `rank` consumes at step s (see header). */
#define ROW(s) ((((uint64_t)((s) % dsb) * nranks) + (uint64_t)((rank + ((s) / dsb + 1) * (nnodes > 1 ? ppn : 0)) % nranks)) * c.batch)
    MPI_Barrier(MPI_COMM_WORLD);
    double t0 = dl_now(), t;
    if (c.async) {
        t = dl_now();
        io->read_issue(&c, 0, ROW(0), hbuf[0]);
        rec[0].issue += dl_now() - t;
    }
    for (int s = 0; s < steps; s++) {
        step_rec *R = &rec[s];
        int slot = s & 1, ck = ckpt_every > 0 && (s + 1) % ckpt_every == 0;
        ctr_nan(&RT(s, R_CC));
        ctr_nan(&RT(s, R_CI));
        RT(s, R_TSS) = rt_now();
        ctr_read(&cs_step);
        double a = dl_now();
        if (c.async) {
            t = dl_now();
            io->read_wait(&c, slot);
            R->wait += dl_now() - t;
            if (s + 1 < steps) {
                t = dl_now();
                io->read_issue(&c, slot ^ 1, ROW(s + 1), hbuf[slot ^ 1]);
                R->issue += dl_now() - t;
            }
        } else {
            t = dl_now();
            io->read_issue(&c, slot, ROW(s), hbuf[slot]);
            R->issue += dl_now() - t;
        }
        RT(s, R_TIE) = rt_now();
        bad += check_batch(&c, hbuf[slot], ROW(s));
        R->bytes += c.batch_bytes;

        R->h2d = gpu_h2d(hbuf[slot], c.batch_bytes);

        ctr_read(&cs_c0);
        RT(s, R_TCS) = rt_now();
        if (use_sub) {
            /* busy bits: 1 = next batch's read in flight, 2 = checkpoint in flight */
#define BUSY() ((c.async && s + 1 < steps && io->busy && io->busy(&c, slot ^ 1) > 0 ? 1 : 0) | \
                (c.async && io->busy && io->busy(&c, 2) > 0 ? 2 : 0))
            long ntot = (long)(units + 0.5);
            for (int k = 0; k < nsub; k++) {
                double *P = &cp[((size_t)s * nsub + k) * CP_N];
                double tp = dl_now();
                int bb = BUSY();
                P[CP_POLL] = dl_now() - tp;
                P[CP_STEP] = s; P[CP_SUB] = k; P[CP_BB] = bb;
                P[CP_T0] = dl_now() - t0;
                size_t lo = xbytes * k / nsub, hi = xbytes * (k + 1) / nsub;
                for (size_t done = lo; done < hi; done += xchunk) {
                    size_t b = hi - done < xchunk ? hi - done : xchunk;
                    P[CP_H2D] += gpu_h2d(hbuf[slot], b); /* same content as batch s: the kernel input is unchanged */
                    P[CP_D2H] += gpu_d2h(xbuf, b);
                }
                P[CP_T1] = dl_now() - t0;
                tp = dl_now();
                P[CP_BA] = BUSY();
                P[CP_POLL] += dl_now() - tp;
                R->xh2d += P[CP_H2D];
                R->xd2h += P[CP_D2H];
                long u = ntot * (k + 1) / nsub - ntot * k / nsub;
                t = dl_now();
                R->kern += gpu_bs_run((double)u);
                R->comp += dl_now() - t;
            }
#undef BUSY
        } else {
            t = dl_now();
            R->kern = gpu_bs_run(units);
            R->comp = dl_now() - t;
        }
        RT(s, R_TCE) = rt_now();
        ctr_read(&cs_c1);
        ctr_accum(&RT(s, R_CC), &cs_c0, &cs_c1);
        ctr_accum(&RT(s, R_CI), &cs_step, &cs_c0);
        cs_step = cs_c1;
        R->alone = comp_alone;
        R->dm_alone = h2d_alone;
        R->xalone = xcopy_alone;
        for (size_t done = 0; !use_sub && done < xbytes; done += xchunk) {
            size_t b = xbytes - done < xchunk ? xbytes - done : xchunk;
            R->xh2d += gpu_h2d(hbuf[slot], b); /* batch s was consumed by the kernel above */
            R->xd2h += gpu_d2h(xbuf, b);
        }

        if (ck && use_sub && c.async && is_pdc && s + 1 < steps) {
            /* the PDC read waiter thread must finish before the main thread makes a PDC call */
            t = dl_now();
            io->read_wait(&c, slot ^ 1);
            R->wait += dl_now() - t;
        }
        if (ck) {
            t = dl_now();
            io->ckpt_wait(&c);
            R->wait += dl_now() - t;
            R->d2h = gpu_d2h(cbuf, c.ckpt_bytes);
            R->dm_alone += d2h_alone;
            t = dl_now();
            io->ckpt_issue(&c, nckpt++, cbuf);
            R->issue += dl_now() - t;
            R->bytes += c.ckpt_bytes;
            RT(s, R_TIE) = rt_now();
        }
        R->dm = R->h2d + R->d2h;
        t = dl_now();
        MPI_Barrier(MPI_COMM_WORLD);
        R->sync = dl_now() - t;
        R->step = dl_now() - a;
        RT(s, R_TSE) = rt_now();
        ctr_read(&cs_c1);
        ctr_accum(&RT(s, R_CI), &cs_step, &cs_c1);
        RT(s, R_MEMCPY) = (is_pdc ? (double)c.batch_bytes : 0) + (ck && (is_pdc || avol) ? (double)c.ckpt_bytes : 0);
    }
    double tf = dl_now();
    io->ckpt_wait(&c);
    io->close(&c);
    double t_end = dl_now();
    tf = t_end - tf;
    double total = t_end - t0;
    /* (the final checkpoint drain + close is t_final, not part of any step) */
    for (int s = 0; s < steps; s++) {
        int ck = ckpt_every > 0 && (s + 1) % ckpt_every == 0;
        RT(s, R_COMP) = rec[s].comp;
        RT(s, R_H2D) = rec[s].h2d;
        RT(s, R_D2H) = ck ? rec[s].d2h : NAN;
        RT(s, R_ISSUE) = rec[s].issue;
        RT(s, R_WAIT) = rec[s].wait;
        for (int x = R_CC + CTR_BG_CPU; x <= R_CI + CTR_BG_CPU; x += CTR_N)
            if (RT(s, x) < 0) RT(s, x) = 0; /* thread/process clocks read ns apart */
        RT(s, R_IPC) = RT(s, R_CC + CTR_INSTR) / RT(s, R_CC + CTR_CYCLES);
        RT(s, R_LLCK) = 1e3 * RT(s, R_CC + CTR_LLC) / RT(s, R_CC + CTR_INSTR);
        RT(s, R_H2DBW) = rec[s].h2d > 0 ? c.batch_bytes / rec[s].h2d / 1e9 : NAN;
        RT(s, R_D2HBW) = ck && rec[s].d2h > 0 ? c.ckpt_bytes / rec[s].d2h / 1e9 : NAN;
    }
    static char cnames[2 * CTR_N][40];
    mcol rcol[R_N];
    {
        const mcol fixed[] = {{"t_step_start", AGG_MIN}, {"t_compute_start", AGG_MIN}, {"t_compute_end", AGG_MAX},
                              {"t_io_end", AGG_MAX},     {"t_step_end", AGG_MAX},      {"compute_s", AGG_MAX},
                              {"h2d_s", AGG_MAX},        {"d2h_s", AGG_MAX},           {"io_issue_s", AGG_MAX},
                              {"io_wait_s", AGG_MAX}};
        for (int i = 0; i < R_CC; i++) rcol[i] = fixed[i];
        for (int i = 0; i < CTR_N; i++) {
            snprintf(cnames[i], sizeof cnames[i], "%s_compute", ctr_names[i]);
            snprintf(cnames[CTR_N + i], sizeof cnames[i], "%s_io", ctr_names[i]);
            rcol[R_CC + i] = (mcol){cnames[i], AGG_MAX};
            rcol[R_CI + i] = (mcol){cnames[CTR_N + i], AGG_MAX};
        }
        rcol[R_IPC] = (mcol){"ipc_compute", AGG_NONE};
        rcol[R_LLCK] = (mcol){"llc_miss_per_kinst_compute", AGG_NONE};
        rcol[R_H2DBW] = (mcol){"h2d_gbs", AGG_MIN};
        rcol[R_D2HBW] = (mcol){"d2h_gbs", AGG_MIN};
        rcol[R_MEMCPY] = (mcol){"io_memcpy_bytes", AGG_SUM};
    }
    char *hosts = NULL;
    int *pids = NULL;
    double *rall = mt_gather(rt, steps, R_N, MPI_COMM_WORLD, &hosts, &pids);

    /* ---- reduce: per-step max over ranks; bytes summed ---- */
    step_rec *mx = calloc(steps, sizeof *mx);
    double *byt = malloc(steps * sizeof *byt), *bsum = malloc(steps * sizeof *bsum);
    for (int s = 0; s < steps; s++) byt[s] = rec[s].bytes;
    MPI_Reduce(rec, mx, (int)(steps * NREC), MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    /* extra copy per step: max over ranks of each rank's H2D + D2H sum */
    double *xloc = malloc(steps * sizeof *xloc), *rec_x = calloc(steps, sizeof *rec_x);
    for (int s = 0; s < steps; s++) xloc[s] = rec[s].xh2d + rec[s].xd2h;
    MPI_Reduce(xloc, rec_x, steps, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    free(xloc);
    if (use_sub) {
        size_t ncp = (size_t)steps * nsub * CP_N;
        double *cpall = rank ? NULL : malloc(ncp * nranks * sizeof *cpall);
        MPI_Gather(cp, (int)ncp, MPI_DOUBLE, cpall, (int)ncp, MPI_DOUBLE, 0, MPI_COMM_WORLD);
        FILE *f = !rank && copies_csv ? fopen(copies_csv, "w") : NULL;
        if (f) {
            fprintf(f, "rank,step,sub,t_start_s,t_end_s,h2d_s,d2h_s,copy_s,copy_alone_s,busy_before,busy_after,poll_s\n");
            for (int r = 0; r < nranks; r++)
                for (size_t i = 0; i < (size_t)steps * nsub; i++) {
                    const double *P = &cpall[((size_t)r * steps * nsub + i) * CP_N];
                    fprintf(f, "%d,%d,%d,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%d,%d,%.6f\n", r, (int)P[CP_STEP], (int)P[CP_SUB],
                            P[CP_T0], P[CP_T1], P[CP_H2D], P[CP_D2H], P[CP_H2D] + P[CP_D2H], xcopy_alone / nsub,
                            (int)P[CP_BB], (int)P[CP_BA], P[CP_POLL]);
                }
            fclose(f);
        }
        free(cpall);
        free(cp);
    }
    MPI_Reduce(byt, bsum, steps, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
    double tf_max, total_max, open_max;
    int bad_sum = 0;
    MPI_Reduce(&tf, &tf_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(&total, &total_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(&t_open, &open_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(&bad, &bad_sum, 1, MPI_INT, MPI_SUM, 0, MPI_COMM_WORLD);
    double dot = gpu_bs_last_dot();

    if (!rank) {
        if (!steps_csv && csv) {
            static char p[4096];
            size_t n = strlen(csv);
            if (n > 4 && !strcmp(csv + n - 4, ".csv")) snprintf(p, sizeof p, "%.*s.steps.csv", (int)(n - 4), csv);
            else snprintf(p, sizeof p, "%s.steps.csv", csv);
            steps_csv = p;
        }
        step_rec m = {0};
        for (int s = 0; s < steps; s++) {
            double *ms = (double *)&m, *xs = (double *)&mx[s];
            for (size_t j = 0; j < NREC; j++) ms[j] += xs[j] / steps;
        }
        double rd_gb = (double)c.batch_bytes * nranks * steps / 1e9, wr_gb = (double)c.ckpt_bytes * nranks * nckpt / 1e9;
        /* root-cause values per step (appended to the steps CSV; means over
         * steps 1.. in the summary) */
        enum { NSV_MAX = 64 };
        const char *svn[NSV_MAX];
        int nsv = 0;
        double *sv = malloc((size_t)steps * NSV_MAX * sizeof *sv);
#define SV(s, j) sv[(size_t)(s) * NSV_MAX + (j)]
        double h2d_abw = h2d_alone > 0 ? c.batch_bytes / h2d_alone / 1e9 : NAN;
        double d2h_abw = cbuf && d2h_alone > 0 ? c.ckpt_bytes / d2h_alone / 1e9 : NAN;
        for (int s = 0; s < steps; s++) {
            int j = 0;
#define ADD(nm, v) do { svn[j] = (nm); SV(s, j) = (v); j++; } while (0)
#define AGG(x) mt_agg(rall, nranks, steps, R_N, s, (x), rcol[x].agg)
#define SUMC(x) mt_agg(rall, nranks, steps, R_N, s, (x), AGG_SUM)
            for (int x = R_TSS; x <= R_TSE; x++) ADD(rcol[x].name, AGG(x));
            ADD("slowest_rank", mt_argmax(rall, nranks, steps, R_N, s, R_COMP));
            for (int x = R_CC; x < R_CC + 2 * CTR_N; x++) ADD(rcol[x].name, AGG(x));
            ADD("ipc_compute", SUMC(R_CC + CTR_INSTR) / SUMC(R_CC + CTR_CYCLES));
            ADD("llc_miss_per_kinst_compute", 1e3 * SUMC(R_CC + CTR_LLC) / SUMC(R_CC + CTR_INSTR));
            ADD("h2d_gbs", AGG(R_H2DBW));
            ADD("h2d_alone_gbs", h2d_abw);
            ADD("d2h_gbs", AGG(R_D2HBW));
            ADD("d2h_alone_gbs", d2h_abw);
            ADD("io_memcpy_bytes", AGG(R_MEMCPY));
            nsv = j;
#undef ADD
#undef AGG
#undef SUMC
        }
        if (steps_csv) {
            FILE *f = fopen(steps_csv, "w");
            if (f) {
                fprintf(f, "step,rank_max_compute_s,compute_alone_s,io_issue_s,io_wait_s,datamove_s,bytes,"
                           "datamove_alone_s,h2d_s,d2h_s,kernel_s,sync_s,step_s,ckpt");
                for (int j = 0; j < nsv; j++) fprintf(f, ",%s", svn[j]);
                fprintf(f, ",xcopy_s,xcopy_h2d_s,xcopy_d2h_s,xcopy_alone_s,counters\n");
                for (int s = 0; s < steps; s++) {
                    fprintf(f, "%d,%.6f,%.6f,%.6f,%.6f,%.6f,%.0f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%d", s, mx[s].comp,
                            mx[s].alone, mx[s].issue, mx[s].wait, mx[s].dm, bsum[s], mx[s].dm_alone, mx[s].h2d,
                            mx[s].d2h, mx[s].kern, mx[s].sync, mx[s].step,
                            ckpt_every > 0 && (s + 1) % ckpt_every == 0);
                    for (int j = 0; j < nsv; j++) { fputc(',', f); mt_put(f, svn[j], SV(s, j)); }
                    fprintf(f, ",%.6f,%.6f,%.6f,%.6f,%s\n", rec_x[s], mx[s].xh2d, mx[s].xd2h, mx[s].xalone,
                            ctr_status());
                }
                fclose(f);
            }
        }
        if (ranks_csv) mt_write_ranks(ranks_csv, rcol, R_N, rall, nranks, steps, hosts, pids);
        static const char *const sumcols[] = {
            "main_cpu_s_compute", "bg_cpu_s_compute", "main_cpu_s_io", "bg_cpu_s_io", "vcsw_compute",
            "ivcsw_compute", "vcsw_io", "ivcsw_io", "ipc_compute", "llc_miss_per_kinst_compute",
            "h2d_gbs", "h2d_alone_gbs", "d2h_gbs", "d2h_alone_gbs", "io_memcpy_bytes"};
        const int nsum = (int)(sizeof sumcols / sizeof *sumcols);
        FILE *f = csv ? fopen(csv, "a") : stdout;
        int new_file = f && (!csv || ftell(f) == 0);
        if (new_file)
            fprintf(f, "config_id,workload,dm,mode,mem,layout,runtime,host_wait,nranks,ppn,steps,sample_bytes,batch,"
                       "batch_mib,dataset_batches,ckpt_every,ckpt_mib,n_ckpt,tcomp_target,units,"
                       "compute_alone_s,compute_s,compute_slowdown,kernel_alone_s,kernel_s,"
                       "h2d_alone_s,h2d_s,d2h_alone_s,d2h_s,datamove_alone_s,datamove_s,"
                       "io_issue_s,io_wait_s,sync_s,step_s,t_final,t_total,t_open,t_gen,read_gb,write_gb,"
                       "bad_samples,dot");
        if (new_file) {
            for (int i = 0; i < nsum; i++) fprintf(f, ",%s", sumcols[i]);
            fprintf(f, ",xcopy_frac,xcopy_mib,xcopy_alone_s,xcopy_s,xcopy_h2d_s,xcopy_d2h_s,counters\n");
        }
        if (f) {
            fprintf(f, "%s,%s,%s,%s,%s,%s,%s,%s,%d,%d,%d,%zu,%d,%.2f,%d,%d,%.1f,%d,%.4f,%.6g,"
                       "%.6f,%.6f,%.4f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,"
                       "%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.3f,%.3f,%.3f,%d,%.6g",
                    config_id, wl, io->name, mode, mem, layout, gpu_runtime_name(), hostwait, nranks, ppn, steps,
                    c.sample_bytes, c.batch, c.batch_bytes / 1048576.0, dsb, ckpt_every, c.ckpt_bytes / 1048576.0,
                    nckpt, tcomp, units, comp_alone, m.comp, comp_alone > 0 ? m.comp / comp_alone : 0, kern_alone,
                    m.kern, h2d_alone, m.h2d, d2h_alone, m.d2h, m.dm_alone, m.dm, m.issue, m.wait, m.sync, m.step,
                    tf_max, total_max, open_max, t_gen, rd_gb, wr_gb, bad_sum, dot);
            /* root-cause means over steps 1.. (step 0 = warm-up) */
            double *col = malloc(steps * sizeof *col);
            for (int i = 0; i < nsum; i++) {
                int j = 0;
                while (j < nsv && strcmp(svn[j], sumcols[i])) j++;
                for (int s = 0; s < steps; s++) col[s] = j < nsv ? SV(s, j) : NAN;
                fputc(',', f);
                mt_put(f, sumcols[i], mt_mean(col, steps, 1));
            }
            free(col);
            /* extra copy: mean over steps 1.. (step 0 = warm-up), as the root-cause columns */
            double xs = 0, xh = 0, xd = 0;
            for (int s = 1; s < steps; s++) { xs += rec_x[s]; xh += mx[s].xh2d; xd += mx[s].xd2h; }
            int ns = steps > 1 ? steps - 1 : 1;
            fprintf(f, ",%.3f,%.1f,%.6f,%.6f,%.6f,%.6f,%s\n", xcopy_frac, xbytes / 1048576.0, xcopy_alone, xs / ns,
                    xh / ns, xd / ns, ctr_status());
            if (csv) fclose(f);
        }
        fprintf(stderr,
                "[gpu_dlio] %s/%s P=%d compute=%.4f (alone %.4f, x%.2f) datamove=%.4f (alone %.4f) "
                "io_issue=%.4f io_wait=%.4f final=%.3f total=%.3f bad=%d\n",
                io->name, mode, nranks, m.comp, comp_alone, comp_alone > 0 ? m.comp / comp_alone : 0, m.dm,
                m.dm_alone, m.issue, m.wait, tf_max, total_max, bad_sum);
        if (bad_sum) fprintf(stderr, "[gpu_dlio] ERROR: %d samples read back with wrong content\n", bad_sum);
        free(sv);
    }
    free(rall);
    free(hosts);
    free(pids);
    free(rt);
    ctr_finalize();
    gpu_host_free(hbuf[0]);
    gpu_host_free(hbuf[1]);
    gpu_host_free(cbuf);
    if (xbuf) gpu_host_free(xbuf);
    free(rec_x);
    gpu_bs_teardown();
    free(rec);
    free(mx);
    free(byt);
    free(bsum);
    MPI_Comm_free(&node);
    MPI_Finalize();
    return bad_sum ? 7 : 0;
}
