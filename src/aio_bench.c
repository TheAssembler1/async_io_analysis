/* aio_bench: alternate a compute phase with an I/O phase for a number of
 * steps, using a selectable compute surrogate and I/O backend.
 *
 *   for each step:  compute(t_comp)  ->  write step (blocking or async)  ->  barrier
 *   async:          issuing step i first waits for step i-1 (one in flight)
 *
 * The compute surrogate is calibrated, with all ranks running concurrently
 * and no I/O, to a fixed amount of work whose standalone duration is
 * --tcomp seconds.  Any growth of the compute phase in the timed loop is
 * therefore interference from the I/O path.
 *
 * --op read reads the output of an earlier --op write run with the same
 * layout, size and rank count:
 *   for each step:  start the read  ->  compute  ->  wait for the data  ->  barrier
 * and checks what it read.  The page cache for --dir (and AIO_DROP_DIR) is
 * dropped first, so that the data comes from storage.
 *
 * Output: one CSV row (rank 0) with per-step means of the max over ranks, and
 * with --steps-csv one row per step, in which wall = compute_max + io. */
#define _GNU_SOURCE
#include "aio_bench.h"
#include <fcntl.h>
#include <ftw.h>
#include <getopt.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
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

const char *const vpic_names[8] = {"x", "y", "z", "px", "py", "pz", "id_1", "id_2"};

static int sync_file(const char *path, const struct stat *st, int type, struct FTW *w)
{
    (void)st; (void)w;
    if (type != FTW_F) return 0;
    int fd = open(path, O_RDONLY);
    if (fd < 0) return 0;
    if (fsync(fd)) { perror(path); MPI_Abort(MPI_COMM_WORLD, 5); }
    close(fd);
    return 0;
}

void fsync_tree(const char *dir) { nftw(dir, sync_file, 32, FTW_PHYS); }

static double cached_bytes; /* still in the page cache after dropping it */

static int drop_file(const char *path, const struct stat *st, int type, struct FTW *w)
{
    sync_file(path, st, type, w); /* dirty pages cannot be dropped */
    int fd = type == FTW_F ? open(path, O_RDONLY) : -1;
    if (fd < 0) return 0;
    posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED);
    long pg = sysconf(_SC_PAGESIZE);
    size_t win = 1UL << 30;
    unsigned char *in = malloc(win / pg);
    for (off_t o = 0; in && o < st->st_size; o += win) { /* count what stayed */
        size_t len = st->st_size - o < (off_t)win ? (size_t)(st->st_size - o) : win;
        void *m = mmap(NULL, len, PROT_READ, MAP_SHARED, fd, o);
        if (m == MAP_FAILED) break;
        if (!mincore(m, len, in))
            for (size_t i = 0; i < (len + pg - 1) / pg; i++) cached_bytes += (in[i] & 1) * (double)pg;
        munmap(m, len);
    }
    free(in);
    close(fd);
    return 0;
}

/* Bytes this node has read from its block devices (0 if not exported). */
static double node_bytes_read(void)
{
    char line[128];
    double kb = 0;
    FILE *f = fopen("/proc/vmstat", "r");
    while (f && fgets(line, sizeof line, f))
        if (sscanf(line, "pgpgin %lf", &kb) == 1) break;
    if (f) fclose(f);
    return kb * 1024;
}

/* Contents: element i of variable v on a rank, except that element 0 is the
 * compute phase's to change and element 1 holds the step. */
static void fill(const io_ctx *c, char *buf)
{
    size_t vb = c->bytes / c->nvars;
    for (int v = 0; v < c->nvars; v++) {
        char *p = buf + v * vb;
        if (c->nvars == 1) for (size_t i = 0; i < vb / 8; i++) ((double *)p)[i] = c->rank + 1e-6 * i;
        else if (var_is_int(c, v)) for (size_t i = 0; i < vb / 4; i++) ((int32_t *)p)[i] = (int32_t)(i * 2 + v);
        else for (size_t i = 0; i < vb / 4; i++) ((float *)p)[i] = (float)(c->rank + v) + 1e-3f * (i % 1000);
    }
}

static void stamp(const io_ctx *c, char *buf, int step)
{
    for (int v = 0; v < c->nvars; v++) {
        char *p = buf + v * (c->bytes / c->nvars);
        if (c->nvars == 1) ((double *)p)[1] = step;
        else if (var_is_int(c, v)) ((int32_t *)p)[1] = step;
        else ((float *)p)[1] = step;
    }
}

static int stamp_ok(const io_ctx *c, const char *buf, int step)
{
    int ok = 1;
    for (int v = 0; v < c->nvars; v++) {
        const char *p = buf + v * (c->bytes / c->nvars);
        ok &= step == (c->nvars == 1 ? (int)((double *)p)[1] : var_is_int(c, v) ? ((int32_t *)p)[1] : (int)((float *)p)[1]);
    }
    return ok;
}

static const io_backend *find_backend(const char *s)
{
    const io_backend *all[] = {&io_posix, &io_mpiio, &io_hdf5, &io_adios2, &io_pdc};
    for (size_t i = 0; i < sizeof all / sizeof *all; i++)
        if (!strcmp(s, all[i]->name)) return all[i];
    return NULL;
}

/* label: phase name for the trace, or NULL (calibration bursts) */
static double timed_max(kernel_t k, double units, MPI_Comm comm, void *buf, size_t bytes, const char *label)
{
    double t0, t, tmax;
    MPI_Barrier(comm);
    t0 = now();
    kernel_run(k, units);
    kernel_output(k, buf, bytes);
    t = now() - t0;
    if (label) trace_phase(label, -1, t0, t0 + t);
    MPI_Allreduce(&t, &tmax, 1, MPI_DOUBLE, MPI_MAX, comm);
    return tmax;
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
    /* GPUs idle at a low clock and boost only under sustained load, so a short
     * calibration burst would underestimate their speed: warm the device up
     * for GPU_WARMUP seconds and calibrate GPU kernels at the full length. */
    int gpu = (k == K_GPU_SPIN || k == K_GPU_BLOCK);
    double target = (gpu || tcomp < CAL_TARGET) ? tcomp : CAL_TARGET;
    double u = 1, t;
    timed_max(k, u, comm, buf, bytes, NULL); /* warm up */
    if (gpu)
        for (double w = 0; w < GPU_WARMUP; u *= 2) w += timed_max(k, u, comm, buf, bytes, NULL);
    while ((t = timed_max(k, u, comm, buf, bytes, NULL)) < 0.1 * target) u *= 4;
    for (int it = 0; it < 2; it++) {
        u = u * target / t;
        t = timed_max(k, u, comm, buf, bytes, NULL);
    }
    return u * target / t * (tcomp / target);
}

static void usage(void)
{
    fprintf(stderr,
            "usage: aio_bench --io {posix|mpiio|hdf5|adios2|pdc|none} --mode {sync|async}\n"
            "                 --kernel {none|sleep|spin|dgemm|stream|halo|allreduce|heat|net|gpu-spin|gpu-block}\n"
            "                 [--op {write|read}] [--layout {flat|vpic}] [--steps-csv file] [--units-file file]\n"
            "                 [--tcomp s=2] [--mb MiB/rank=64] [--steps n=5] [--dir path=.]\n"
            "                 [--units u] [--tag label] [--csv file] [--no-fsync] [--fsync-end]\n"
            "                 [--alone-reps n=3]\n");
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
    const char *want = getenv("AIO_EXPECT_RANKS"); /* a broken launcher starts n separate runs of one */
    if (want && atoi(want) != nranks) { fprintf(stderr, "started with %d ranks, expected %s\n", nranks, want); MPI_Abort(MPI_COMM_WORLD, 8); }
    pin_init(MPI_COMM_WORLD);
    pin_threads();
    trace_init(rank);

    const char *io_name = "none", *mode = "sync", *kname = "sleep", *dir = ".", *tag = "", *csv = NULL;
    const char *layout = "flat", *op = "write", *steps_csv = NULL, *units_file = NULL;
    double tcomp = 2.0, units = -1, mb = 64;
    int steps = 5, durable = 1, alone_reps = 3, flush_end = 0;
    static struct option opts[] = {
        {"io", 1, 0, 'i'}, {"mode", 1, 0, 'm'}, {"kernel", 1, 0, 'k'}, {"tcomp", 1, 0, 't'},
        {"mb", 1, 0, 'b'}, {"steps", 1, 0, 's'}, {"dir", 1, 0, 'd'}, {"units", 1, 0, 'u'},
        {"tag", 1, 0, 'g'}, {"csv", 1, 0, 'c'}, {"no-fsync", 0, 0, 'n'},
        {"alone-reps", 1, 0, 'a'}, {"fsync-end", 0, 0, 'e'}, {"layout", 1, 0, 'L'},
        {"op", 1, 0, 'O'}, {"steps-csv", 1, 0, 'S'}, {"units-file", 1, 0, 'U'}, {0, 0, 0, 0}};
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
        case 'e': durable = 0; flush_end = 1; break; /* no per-step flush, one at the end */
        case 'L': layout = optarg; break;
        case 'O': op = optarg; break;
        case 'S': steps_csv = optarg; break;
        case 'U': units_file = optarg; break; /* read if it exists, else calibrate and write it */
        default: if (!rank) usage(); MPI_Abort(MPI_COMM_WORLD, 1);
        }
    }
    int k = kernel_parse(kname);
    const io_backend *be = strcmp(io_name, "none") ? find_backend(io_name) : NULL;
    if (k < 0 || (strcmp(io_name, "none") && !be)) { if (!rank) usage(); MPI_Abort(MPI_COMM_WORLD, 1); }
    if (provided < MPI_THREAD_MULTIPLE && !rank) fprintf(stderr, "warning: MPI_THREAD_MULTIPLE not provided\n");

    int reading = !strcmp(op, "read"), nvars = !strcmp(layout, "vpic") ? 8 : 1;
    if ((nvars == 1 && strcmp(layout, "flat")) || (!reading && strcmp(op, "write")) || (reading && (!be || !be->read_issue))) {
        if (!rank) usage();
        MPI_Abort(MPI_COMM_WORLD, 1);
    }
    io_ctx ctx = {MPI_COMM_WORLD, rank, nranks, (size_t)(mb * 1048576.0) / 64 * 64,
                  !strcmp(mode, "async"), durable, dir, NULL, flush_end, nvars, reading};
    /* Two buffers, used in turn: when step s is issued, the step before last is
     * complete, so the compute phase never touches a buffer still being written. */
    char *bufs[2], *buf;
    for (int i = 0; i < 2; i++) {
        if (posix_memalign((void **)&bufs[i], 4096, ctx.bytes)) MPI_Abort(MPI_COMM_WORLD, 1);
        if (reading) memset(bufs[i], 0xff, ctx.bytes);
        else fill(&ctx, bufs[i]);
    }
    buf = bufs[0];
    if (!rank) mkdir(dir, 0755);

    /* ---- calibration and standalone baseline (no I/O) ---- */
    kernel_setup(k, MPI_COMM_WORLD, ctx.bytes);
    double t_alone = 0;
    if (k != K_NONE) {
        if (units < 0 && units_file && !rank) {
            FILE *f = fopen(units_file, "r");
            if (f) { if (fscanf(f, "%lf", &units) != 1) units = -1; fclose(f); }
        }
        MPI_Bcast(&units, 1, MPI_DOUBLE, 0, MPI_COMM_WORLD);
        int known = units >= 0;
        if (!known) units = calibrate(k, tcomp, MPI_COMM_WORLD, buf, ctx.bytes);
        MPI_Bcast(&units, 1, MPI_DOUBLE, 0, MPI_COMM_WORLD);
        if (!known && units_file && !rank) {
            FILE *f = fopen(units_file, "w");
            if (f) { fprintf(f, "%.17g\n", units); fclose(f); }
        }
        for (int r = 0; r < alone_reps; r++)
            t_alone += timed_max(k, units, MPI_COMM_WORLD, buf, ctx.bytes, "alone") / alone_reps;
    }

    MPI_Comm node;
    int local;
    MPI_Comm_split_type(MPI_COMM_WORLD, MPI_COMM_TYPE_SHARED, 0, MPI_INFO_NULL, &node);
    MPI_Comm_rank(node, &local);
    double dev0 = 0;
    if (reading) {
        const char *more = getenv("AIO_DROP_DIR"); /* where the PDC servers keep their data */
        if (!local) {
            nftw(dir, drop_file, 32, FTW_PHYS);
            if (more && *more) nftw(more, drop_file, 32, FTW_PHYS);
            dev0 = node_bytes_read();
        }
        MPI_Barrier(MPI_COMM_WORLD);
    }

    /* ---- timed epoch loop ---- */
    double t_init = now();
    if (be && be->init(&ctx)) {
        if (!rank) fprintf(stderr, "backend %s unavailable\n", io_name);
        MPI_Abort(MPI_COMM_WORLD, 6);
    }
    t_init = now() - t_init;
    pin_threads(); /* again: HDF5 init starts the async VOL's thread */

    double *tc = calloc(steps, sizeof *tc), *ti = calloc(steps, sizeof *ti);
    double *tis = calloc(steps, sizeof *tis), *twt = calloc(steps, sizeof *twt), *tw = calloc(steps, sizeof *tw);
    long bad = 0;
    MPI_Barrier(MPI_COMM_WORLD);
    double t0 = now(), prev = t0;
    for (int s = 0; s < steps; s++) {
        double a, b, c, r0 = 0, r1 = 0;
        buf = bufs[s % 2];
        if (reading) {
            r0 = now();
            be->read_issue(&ctx, s, buf);
            r1 = now();
        }
        a = now();
        if (be && be->compute_begin) be->compute_begin(&ctx);
        if (k != K_NONE) { kernel_run(k, units); if (!reading) kernel_output(k, buf, ctx.bytes); }
        if (be && be->compute_end) be->compute_end(&ctx);
        b = now();
        if (s == steps / 2) pin_snapshot();
        if (reading) be->read_wait(&ctx);
        else {
            stamp(&ctx, buf, s);
            if (be) be->issue(&ctx, s, buf);
        }
        c = now();
        /* The I/O phase ends when every rank has finished it; without this
         * barrier, ranks that finish early would charge the imbalance to the
         * next compute phase (e.g., waiting in a halo exchange). */
        MPI_Barrier(MPI_COMM_WORLD);
        double e = now();
        tc[s] = b - a;
        ti[s] = e - b + (r1 - r0);
        tis[s] = reading ? r1 - r0 : c - b;
        twt[s] = reading ? c - b : 0;
        tw[s] = e - prev;
        prev = e;
        if (reading) trace_phase("read.issue", s, r0, r1);
        trace_phase("compute", s, a, b);
        trace_phase(reading ? "read.wait" : "issue", s, b, c);
        trace_phase("barrier", s, c, e);
        if (reading && !stamp_ok(&ctx, buf, s)) bad++;
    }
    double tf = now();
    if (be) { be->wait(&ctx); be->fini(&ctx); }
    double t_end = now();
    trace_phase("drain", steps, tf, t_end);
    tf = t_end - tf;
    double total = t_end - t0, dev = reading && !local ? node_bytes_read() - dev0 : 0, dev_all = 0, cached_all = 0;
    MPI_Reduce(&cached_bytes, &cached_all, 1, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
    MPI_Reduce(&dev, &dev_all, 1, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
    if (reading && steps > 0) { /* the last step in full, the others by their stamp */
        char *want = NULL;
        if (posix_memalign((void **)&want, 4096, ctx.bytes)) MPI_Abort(MPI_COMM_WORLD, 1);
        fill(&ctx, want);
        stamp(&ctx, want, steps - 1);
        size_t skip = nvars == 1 ? 8 : 4, vb = ctx.bytes / nvars;
        for (int v = 0; v < nvars; v++) bad += memcmp(want + v * vb + skip, buf + v * vb + skip, vb - skip) != 0;
        free(want);
    }
    long bad_all = 0;
    MPI_Allreduce(&bad, &bad_all, 1, MPI_LONG, MPI_SUM, MPI_COMM_WORLD);
    if (bad_all && !rank) fprintf(stderr, "aio_bench: %ld checks of the data read FAILED\n", bad_all);

    /* ---- reduce: per-step max over ranks, then mean over steps ---- */
    double *tcm = calloc(steps, sizeof *tcm), *tim = calloc(steps, sizeof *tim);
    double io_rank = tf, io_max, tf_max, total_max;
    for (int s = 0; s < steps; s++) io_rank += ti[s];
    MPI_Reduce(tc, tcm, steps, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(ti, tim, steps, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(&io_rank, &io_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(&tf, &tf_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
    MPI_Reduce(&total, &total_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);

    if (steps_csv) {
        double *in[5] = {tw, tc, tc, tis, twt}, *out[5];
        for (int i = 0; i < 5; i++) {
            out[i] = calloc(steps, sizeof(double));
            MPI_Reduce(in[i], out[i], steps, MPI_DOUBLE, i == 2 ? MPI_SUM : MPI_MAX, 0, MPI_COMM_WORLD);
        }
        FILE *f = rank ? NULL : fopen(steps_csv, "w");
        if (f) {
            fprintf(f, "step,wall,compute_max,compute_mean,issue_max,wait_max,io\n");
            for (int s = 0; s < steps; s++)
                fprintf(f, "%d,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f\n", s, out[0][s], out[1][s], out[2][s] / nranks, out[3][s], out[4][s],
                        out[0][s] - out[1][s]);
            fclose(f);
        }
        for (int i = 0; i < 5; i++) free(out[i]);
    }
    const char *pins = getenv("AIO_PIN_REPORT");
    if (pins && *pins) pin_report(pins, MPI_COMM_WORLD);

    if (!rank) {
        double comp = 0, io = 0;
        for (int s = 0; s < steps; s++) { comp += tcm[s] / steps; io += tim[s] / steps; }
        double gb = (double)ctx.bytes * nranks * steps / 1e9;
        FILE *f = csv ? fopen(csv, "a") : stdout;
        if (f && csv && ftell(f) == 0)
            fprintf(f, "io,mode,kernel,tag,durable,nranks,mib_per_rank,steps,tcomp_target,units,"
                       "t_alone,t_comp,slowdown,t_io_step,t_final,t_io_obs,t_total,t_init,gb,"
                       "op,layout,storage_read_gb,bad,cached_gb\n");
        fprintf(f, "%s,%s,%s,%s,%d,%d,%.1f,%d,%.3f,%.6g,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.3f,%s,%s,%.3f,%ld,%.3f\n",
                io_name, mode, kname, tag, durable, nranks, mb, steps, tcomp, units, t_alone, comp,
                t_alone > 0 ? comp / t_alone : 0, io, tf_max, io_max, total_max, t_init, gb,
                op, layout, dev_all / 1e9, bad_all, cached_all / 1e9);
        if (csv) fclose(f);
        fprintf(stderr, "%s/%s/%s[%s] P=%d alone=%.3f comp=%.3f (x%.2f) io/step=%.3f final=%.3f total=%.3f\n",
                io_name, mode, kname, tag, nranks, t_alone, comp, t_alone > 0 ? comp / t_alone : 0, io,
                tf_max, total_max);
    }
    kernel_teardown(k);
    trace_fini();
    free(bufs[0]); free(bufs[1]);
    MPI_Finalize();
    return bad_all ? 3 : 0;
}
