/* gpu_ckpt: training-loop stand-in with one large model checkpoint per window, to measure how an
 * asynchronous checkpoint slows the host-to-device batch copies made while it is in flight.
 *
 * Per rank (one GPU):
 *   setup     cuBLAS DGEMM (the gpu-dgemm kernel) as the training step's compute; a pinned host
 *             pool of 2 batches (--batch-mib) served round-robin (no read I/O); a device buffer
 *             and a pinned host buffer of --ckpt-mib (the model / optimizer shard).
 *   calibrate (all ranks together, no I/O) DGEMM units per step for --step-s (or --units);
 *             copy-alone: --copy-reps H2D batch copies; a no-I/O step (copy + DGEMM + barrier).
 *   window    sizing (--window 0, sync runs): one untimed checkpoint (D2H + blocking write) gives
 *             the checkpoint time alone; K = round(t_ckpt / t_step_noio), so the K training steps take
 *             as long as the checkpoint (1:1).  --params-out writes units,K,...; --params-in reads them
 *             (async runs and repeats reuse the same units and K).
 *   timed     for w in 1..--nckpt:
 *               D2H of the checkpoint shard (timed), ckpt_issue (async: returns; sync: blocks),
 *               K steps, ckpt_wait (exposed), --tail steps (no checkpoint in flight: in-run control).
 *             A step = H2D copy of the next batch (timed with device events, wall clock, the copying
 *             thread's CPU time and run-queue wait), DGEMM units, MPI_Barrier (gradient allreduce).
 *   output    --copies-csv: one row per step and rank (CLOCK_REALTIME stamps, joinable with the
 *             sampler); --ckpt-csv: one row per checkpoint and rank (issue, transfer-done, wait);
 *             --csv: one summary row (rank 0).
 * No polling of the checkpoint while it is in flight: HDF5's end comes from the sampler (the async
 * VOL thread's writes) and ckpt_wait; PDC's transfer-done time from a waiter thread (dl_ctx.ckpt_waiter),
 * the servers' write to storage from the sampler. */
#define _GNU_SOURCE
#include "gpu_dlio.h"
#include "gpu_api.h"
#include <getopt.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>

int  gpu_dgemm_setup(size_t bytes);
void gpu_dgemm_run(double units);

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

static double rt(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

static double thread_cpu(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return ts.tv_sec + 1e-9 * ts.tv_nsec;
}

/* This thread's run-queue wait so far (schedstat field 2, ns -> s); -1 if unavailable. */
static int sched_fd = -2;
static double thread_rqwait(void)
{
    char p[96], b[128];
    if (sched_fd == -2) {
        snprintf(p, sizeof p, "/proc/self/task/%ld/schedstat", (long)syscall(SYS_gettid));
        FILE *f = fopen(p, "r");
        sched_fd = f ? fileno(f) : -1;   /* kept open for the run */
    }
    if (sched_fd < 0) return -1;
    ssize_t n = pread(sched_fd, b, sizeof b - 1, 0);
    if (n <= 0) return -1;
    b[n] = 0;
    unsigned long long run = 0, wait = 0;
    if (sscanf(b, "%llu %llu", &run, &wait) != 2) return -1;
    return 1e-9 * (double)wait;
}

static double max_over(double t, MPI_Comm comm)
{
    double m;
    MPI_Allreduce(&t, &m, 1, MPI_DOUBLE, MPI_MAX, comm);
    return m;
}

static int use_dgemm = 1;
static void compute(double units)
{
    if (use_dgemm) gpu_dgemm_run(units);
    else gpu_bs_run(units);   /* CPU stub build (local smoke tests): no cuBLAS */
}

static double timed_compute(double units, MPI_Comm comm)
{
    MPI_Barrier(comm);
    double t0 = dl_now();
    compute(units);
    return max_over(dl_now() - t0, comm);
}

static double calibrate(double tstep, MPI_Comm comm)
{
    double u = 1, t;
    for (int i = 0; i < 3; i++) timed_compute(4, comm);   /* warm up */
    while ((t = timed_compute(u, comm)) < 0.2 * tstep) u *= 2;
    for (int it = 0; it < 3; it++) {
        u = u * tstep / t;
        if (u < 1) u = 1;
        u = round(u);
        t = timed_compute(u, comm);
    }
    return u;
}

typedef struct {
    double win, step, inwin, t0, t1, h2d, cpu, rqw, t2;
} copy_row;
#define NCR 9
typedef struct {
    double idx, d2h, t_issue, t_issued, t_done, t_wait, t_waited;
} ckpt_row;
#define NKR 7

static void usage(void)
{
    fprintf(stderr,
            "gpu_ckpt --io hdf5|pdc --mode sync|async --dir D --ckpt-mib M --batch-mib B\n"
            "         (--step-s S | --units U) [--window K (0 = from the checkpoint time)] [--tail T]\n"
            "         [--nckpt N] [--copy-reps R] [--params-in F] [--params-out F] [--no-fsync]\n"
            "         [--config-id ID] [--csv F] [--copies-csv F] [--ckpt-csv F]\n");
}

int main(int argc, char **argv)
{
    int provided, rank, nranks;
    MPI_Init_thread(&argc, &argv, MPI_THREAD_MULTIPLE, &provided);
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &nranks);
    MPI_File_set_errhandler(MPI_FILE_NULL, MPI_ERRORS_ARE_FATAL);
    MPI_Comm comm = MPI_COMM_WORLD;

    const char *io_name = "hdf5", *mode = "sync", *dir = ".", *csv = NULL, *copies_csv = NULL, *ckpt_csv = NULL,
               *config_id = "", *pin = NULL, *pout = NULL;
    double ckpt_mib = 1024, batch_mib = 280, step_s = 0.1, units = -1;
    int window = 0, tail = 100, nckpt = 2, copy_reps = 50, durable = 1;
    static struct option opts[] = {
        {"io", 1, 0, 'i'}, {"mode", 1, 0, 'm'}, {"dir", 1, 0, 'd'}, {"ckpt-mib", 1, 0, 'C'},
        {"batch-mib", 1, 0, 'B'}, {"step-s", 1, 0, 's'}, {"units", 1, 0, 'u'}, {"window", 1, 0, 'K'},
        {"tail", 1, 0, 'T'}, {"nckpt", 1, 0, 'N'}, {"copy-reps", 1, 0, 'R'}, {"params-in", 1, 0, 'I'},
        {"params-out", 1, 0, 'O'}, {"no-fsync", 0, 0, 'n'}, {"config-id", 1, 0, 'g'}, {"csv", 1, 0, 'c'},
        {"copies-csv", 1, 0, 'Y'}, {"ckpt-csv", 1, 0, 'Z'}, {0, 0, 0, 0}};
    for (int o; (o = getopt_long(argc, argv, "", opts, NULL)) != -1;) {
        switch (o) {
        case 'i': io_name = optarg; break;
        case 'm': mode = optarg; break;
        case 'd': dir = optarg; break;
        case 'C': ckpt_mib = atof(optarg); break;
        case 'B': batch_mib = atof(optarg); break;
        case 's': step_s = atof(optarg); break;
        case 'u': units = atof(optarg); break;
        case 'K': window = atoi(optarg); break;
        case 'T': tail = atoi(optarg); break;
        case 'N': nckpt = atoi(optarg); break;
        case 'R': copy_reps = atoi(optarg); break;
        case 'I': pin = optarg; break;
        case 'O': pout = optarg; break;
        case 'n': durable = 0; break;
        case 'g': config_id = optarg; break;
        case 'c': csv = optarg; break;
        case 'Y': copies_csv = optarg; break;
        case 'Z': ckpt_csv = optarg; break;
        default: if (!rank) usage(); MPI_Abort(comm, 1);
        }
    }
    const dl_io *io = !strcmp(io_name, "hdf5") ? &dl_io_hdf5 : !strcmp(io_name, "pdc") ? &dl_io_pdc : NULL;
    if (!io || (strcmp(mode, "sync") && strcmp(mode, "async")) || nckpt < 1 || tail < 0) {
        if (!rank) usage();
        MPI_Abort(comm, 1);
    }
    if (provided < MPI_THREAD_MULTIPLE && !rank) fprintf(stderr, "warning: MPI_THREAD_MULTIPLE not provided\n");
    double pin_tckpt = 0, pin_tstep = 0;
    if (pin) {   /* units,K,t_ckpt_alone,t_step_noio from the sync run */
        double v[4] = {0};
        if (!rank) {
            FILE *f = fopen(pin, "r");
            char line[512];
            if (!f || !fgets(line, sizeof line, f) || !fgets(line, sizeof line, f) ||
                sscanf(line, "%lf,%lf,%lf,%lf", &v[0], &v[1], &v[2], &v[3]) != 4) {
                fprintf(stderr, "gpu_ckpt: cannot read --params-in %s\n", pin);
                MPI_Abort(comm, 1);
            }
            fclose(f);
        }
        MPI_Bcast(v, 4, MPI_DOUBLE, 0, comm);
        units = v[0]; window = (int)v[1]; pin_tckpt = v[2]; pin_tstep = v[3];
    }

    MPI_Comm node;
    int lrank, lsize, ppn;
    MPI_Comm_split_type(comm, MPI_COMM_TYPE_SHARED, rank, MPI_INFO_NULL, &node);
    MPI_Comm_rank(node, &lrank);
    MPI_Comm_size(node, &lsize);
    MPI_Allreduce(&lsize, &ppn, 1, MPI_INT, MPI_MAX, comm);

    size_t batch_bytes = ((size_t)(batch_mib * 1048576.0) + 3) / 4 * 4;
    size_t ckpt_bytes = ((size_t)(ckpt_mib * 1048576.0) + 3) / 4 * 4;

    /* GPU: DGEMM first (it sets blocking-sync device flags), then the copy buffers with the same flags. */
    if (gpu_dgemm_setup(0) != 0) {
        use_dgemm = 0;
        if (!rank) fprintf(stderr, "gpu_ckpt: no GPU DGEMM in this build; compute = BabelStream (smoke test)\n");
    }
    if (gpu_bs_setup(lrank, batch_bytes, ckpt_bytes, GPU_MEM_EXPLICIT, 1) != 0) {
        fprintf(stderr, "gpu_ckpt: rank %d: GPU setup failed\n", rank);
        MPI_Abort(comm, 2);
    }
    void *pool[2] = {gpu_host_alloc(batch_bytes), gpu_host_alloc(batch_bytes)};
    void *cbuf = gpu_host_alloc(ckpt_bytes);
    if (!pool[0] || !pool[1] || !cbuf) { fprintf(stderr, "gpu_ckpt: rank %d: host alloc failed\n", rank); MPI_Abort(comm, 2); }
    for (int b = 0; b < 2; b++) memset(pool[b], 0x3e + b, batch_bytes);
    memset(cbuf, 0, ckpt_bytes);

    dl_ctx c = {0};
    c.comm = comm; c.rank = rank; c.nranks = nranks; c.ppn = ppn;
    c.async = !strcmp(mode, "async");
    c.durable = durable;
    c.dir = c.ckpt_dir = dir;
    c.name = "gpu_ckpt";
    c.sample_bytes = 4; c.batch = 1; c.batch_bytes = 4; c.nsamples = 1;
    c.ckpt_bytes = ckpt_bytes;
    c.fpp = 1;
    c.noread = 1;
    c.ckpt_waiter = 1;
    c.ckpt_flush_at_wait = 1;
    {   /* PDC: 1 GiB transfers (like one transfer per group of tensors); AIO_GCK_PDC_CHUNK_MIB overrides */
        const char *e = getenv("AIO_GCK_PDC_CHUNK_MIB");
        c.ckpt_chunk_bytes = (size_t)((e ? atof(e) : 1024.0) * 1048576.0);
    }
    if (io->open(&c) != 0) { fprintf(stderr, "gpu_ckpt: rank %d: open failed\n", rank); MPI_Abort(comm, 3); }

    /* ---- calibration (no I/O) ---- */
    if (units <= 0) units = calibrate(step_s, comm);
    double tcomp = 0;
    for (int i = 0; i < 5; i++) tcomp += timed_compute(units, comm) / 5;
    double ca = 0, ca_cpu = 0, ca_rqw = 0, cmin = 1e30, cmax = 0;
    for (int i = 0; i < copy_reps; i++) {
        MPI_Barrier(comm);
        double c0 = thread_cpu(), w0 = thread_rqwait();
        double h = gpu_h2d(pool[i & 1], batch_bytes);
        double c1 = thread_cpu(), w1 = thread_rqwait();
        double hm = max_over(h, comm);
        if (i >= 2) {   /* first two: warm-up */
            ca += h; ca_cpu += c1 - c0; ca_rqw += (w0 >= 0 && w1 >= 0) ? w1 - w0 : 0;
            if (hm < cmin) cmin = hm;
            if (hm > cmax) cmax = hm;
        }
    }
    int nca = copy_reps > 2 ? copy_reps - 2 : 1;
    ca /= nca; ca_cpu /= nca; ca_rqw /= nca;
    double ca_mean;   /* mean over ranks of each rank's mean copy-alone time */
    MPI_Allreduce(&ca, &ca_mean, 1, MPI_DOUBLE, MPI_SUM, comm);
    ca_mean /= nranks;
    /* no-I/O step */
    double tstep = 0;
    for (int i = 0; i < 10; i++) {
        MPI_Barrier(comm);
        double t0 = dl_now();
        gpu_h2d(pool[i & 1], batch_bytes);
        compute(units);
        MPI_Barrier(comm);
        if (i >= 2) tstep += (dl_now() - t0) / 8;
    }
    tstep = max_over(tstep, comm);

    /* ---- window sizing from the checkpoint time alone ---- */
    double tckpt = pin_tckpt;
    int ckidx = 0;
    if (window <= 0) {
        MPI_Barrier(comm);
        double t0 = dl_now();
        gpu_d2h(cbuf, ckpt_bytes);
        int was = c.async;
        c.async = 0;
        io->ckpt_issue(&c, ckidx++, cbuf);
        io->ckpt_wait(&c);
        c.async = was;
        MPI_Barrier(comm);
        tckpt = max_over(dl_now() - t0, comm);
        window = (int)lround(tckpt / tstep);
        if (window < 1) window = 1;
    } else if (pin) {
        ckidx = 1;   /* keep checkpoint names distinct from the sizing run's */
    }
    if (pout && !rank) {
        FILE *f = fopen(pout, "w");
        if (f) {
            fprintf(f, "units,window,t_ckpt_alone_s,t_step_noio_s\n%.0f,%d,%.6f,%.6f\n", units, window, tckpt, tstep);
            fclose(f);
        }
    }
    if (!rank)
        fprintf(stderr, "gpu_ckpt: %s %s, %d ranks, ckpt %.0f MiB/rank, batch %.0f MiB, units %.0f (compute %.4f s), "
                        "copy alone %.4f s, step %.4f s, ckpt alone %.2f s -> window %d steps, tail %d, %d checkpoints\n",
                io_name, mode, nranks, ckpt_mib, batch_mib, units, tcomp, ca_mean, tstep, tckpt, window, tail, nckpt);

    /* ---- timed loop ---- */
    int nsteps = nckpt * (window + tail);
    copy_row *cr = calloc((size_t)nsteps, sizeof *cr);
    ckpt_row *kr = calloc((size_t)nckpt, sizeof *kr);
    double *wtime = calloc((size_t)nckpt, sizeof *wtime);
    int ns = 0;
    MPI_Barrier(comm);
    double T0 = dl_now();
    for (int w = 0; w < nckpt; w++) {
        double wt0 = dl_now();
        ckpt_row *k = &kr[w];
        k->idx = ckidx;
        k->d2h = gpu_d2h(cbuf, ckpt_bytes);
        k->t_issue = rt();
        io->ckpt_issue(&c, ckidx++, cbuf);
        k->t_issued = rt();
        for (int s = 0; s < window + tail; s++) {
            if (s == window) {
                k->t_wait = rt();
                io->ckpt_wait(&c);
                k->t_waited = rt();
                k->t_done = c.ckpt_done_rt;
            }
            copy_row *r = &cr[ns++];
            r->win = w; r->step = s; r->inwin = s < window;
            double c0 = thread_cpu(), w0 = thread_rqwait();
            r->t0 = rt();
            r->h2d = gpu_h2d(pool[s & 1], batch_bytes);
            r->t1 = rt();
            double c1 = thread_cpu(), w1 = thread_rqwait();
            r->cpu = c1 - c0;
            r->rqw = (w0 >= 0 && w1 >= 0) ? w1 - w0 : -1;
            compute(units);
            MPI_Barrier(comm);
            r->t2 = rt();
        }
        if (tail == 0) {
            k->t_wait = rt();
            io->ckpt_wait(&c);
            k->t_waited = rt();
            k->t_done = c.ckpt_done_rt;
        }
        MPI_Barrier(comm);
        wtime[w] = max_over(dl_now() - wt0, comm);
    }
    double ttot = max_over(dl_now() - T0, comm);
    io->close(&c);

    /* ---- output ---- */
    int nc = ns * NCR, nk = nckpt * NKR;
    double *all = NULL, *allk = NULL;
    if (!rank) { all = malloc((size_t)nc * nranks * sizeof *all); allk = malloc((size_t)nk * nranks * sizeof *allk); }
    MPI_Gather(cr, nc, MPI_DOUBLE, all, nc, MPI_DOUBLE, 0, comm);
    MPI_Gather(kr, nk, MPI_DOUBLE, allk, nk, MPI_DOUBLE, 0, comm);
    double cas[3] = {ca, ca_cpu, ca_rqw}, *allca = rank ? NULL : malloc(3 * (size_t)nranks * sizeof *allca);
    MPI_Gather(cas, 3, MPI_DOUBLE, allca, 3, MPI_DOUBLE, 0, comm);
    if (!rank) {
        if (copies_csv) {
            FILE *f = fopen(copies_csv, "w");
            fprintf(f, "rank,window,step,in_window,t_copy_start,t_copy_end,h2d_s,copy_alone_s,slowdown,copy_cpu_s,copy_rqwait_s,t_step_end\n");
            for (int r = 0; r < nranks; r++)
                for (int i = 0; i < ns; i++) {
                    double *x = all + ((size_t)r * ns + i) * NCR;
                    double a = allca[3 * r];
                    fprintf(f, "%d,%d,%d,%d,%.6f,%.6f,%.6f,%.6f,%.4f,%.6f,%.6f,%.6f\n", r, (int)x[0], (int)x[1], (int)x[2],
                            x[3], x[4], x[5], a, a > 0 ? x[5] / a : 0, x[6], x[7], x[8]);
                }
            fclose(f);
        }
        if (ckpt_csv) {
            FILE *f = fopen(ckpt_csv, "w");
            fprintf(f, "rank,idx,d2h_s,t_issue,t_issued,t_transfer_done,t_wait,t_waited,issue_s,wait_s\n");
            for (int r = 0; r < nranks; r++)
                for (int w = 0; w < nckpt; w++) {
                    double *x = allk + ((size_t)r * nckpt + w) * NKR;
                    fprintf(f, "%d,%d,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f\n", r, (int)x[0], x[1], x[2], x[3], x[4],
                            x[5], x[6], x[3] - x[2], x[6] - x[5]);
                }
            fclose(f);
        }
        /* summary: copy slowdown in the checkpoint window vs the tail (mean over ranks and steps) */
        double sw = 0, st = 0, cw = 0, ct = 0, iss = 0, wai = 0;
        int nw = 0, nt = 0;
        for (int r = 0; r < nranks; r++) {
            double a = allca[3 * r];
            for (int i = 0; i < ns; i++) {
                double *x = all + ((size_t)r * ns + i) * NCR;
                if (x[2]) { sw += x[5] / a; cw += x[6] / (x[4] - x[3] > 0 ? x[4] - x[3] : 1); nw++; }
                else { st += x[5] / a; ct += x[6] / (x[4] - x[3] > 0 ? x[4] - x[3] : 1); nt++; }
            }
            for (int w = 0; w < nckpt; w++) {
                double *x = allk + ((size_t)r * nckpt + w) * NKR;
                if (x[3] - x[2] > iss) iss = x[3] - x[2];
                if (x[6] - x[5] > wai) wai = x[6] - x[5];
            }
        }
        double wmean = 0;
        for (int w = 0; w < nckpt; w++) wmean += wtime[w] / nckpt;
        double cacpu = 0, cawall = 0;
        for (int r = 0; r < nranks; r++) { cacpu += allca[3 * r + 1]; cawall += allca[3 * r]; }
        if (csv) {
            FILE *f = fopen(csv, "a");
            fseek(f, 0, SEEK_END);
            if (ftell(f) == 0)
                fprintf(f, "config,io,mode,nranks,ppn,ckpt_mib,batch_mib,units,t_comp_s,t_step_noio_s,t_ckpt_alone_s,"
                           "window,tail,nckpt,copy_alone_s,copy_alone_cpu_share,window_s,total_s,max_issue_s,max_wait_s,"
                           "slowdown_in_window,slowdown_tail,copy_cpu_share_in_window,copy_cpu_share_tail,durable,ckpt_params_from\n");
            fprintf(f, "%s,%s,%s,%d,%d,%.0f,%.0f,%.0f,%.6f,%.6f,%.6f,%d,%d,%d,%.6f,%.4f,%.4f,%.4f,%.4f,%.4f,%.5f,%.5f,%.4f,%.4f,%d,%s\n",
                    config_id, io_name, mode, nranks, ppn, ckpt_mib, batch_mib, units, tcomp, tstep, tckpt, window, tail,
                    nckpt, ca_mean, cawall > 0 ? cacpu / cawall : 0, wmean, ttot, iss, wai, nw ? sw / nw : 0,
                    nt ? st / nt : 0, nw ? cw / nw : 0, nt ? ct / nt : 0, durable, pin ? pin : "measured");
            fclose(f);
        }
        fprintf(stderr, "gpu_ckpt: window %.2f s (mean of %d), total %.2f s, max issue %.3f s, max wait %.3f s, "
                        "copy slowdown in window %.4f, tail %.4f\n",
                wmean, nckpt, ttot, iss, wai, nw ? sw / nw : 0, nt ? st / nt : 0);
        (void)pin_tstep; (void)cmin; (void)cmax;
    }
    gpu_host_free(pool[0]); gpu_host_free(pool[1]); gpu_host_free(cbuf);
    gpu_bs_teardown();
    MPI_Finalize();
    return 0;
}
