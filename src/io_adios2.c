/* ADIOS2 backend (BP5 engine), one variable per field.
 * Write: one output stream <dir>/<fname>.bp; each aio_bench step is an
 *   ADIOS step with one global 1-D array per variable (deferred Put).
 *   Async mode sets BP5 AsyncWrite (default "Guided", overridable with
 *   AIO_ADIOS2_ASYNC_MODE) so that buffered data is written by ADIOS2's own
 *   background thread after EndStep; in Guided mode the compute phase is
 *   bracketed with Enter/ExitComputationBlock.  Durability (fdatasync per
 *   step) needs the patched ADIOS2 (ADIOS2_FSYNC, set here from --no-fsync).
 * Read: streaming BeginStep/EndStep over the staged file.
 *   async: deferred Get(), engine parameters Threads=4, MaxOpenFilesAtOnce=512;
 *          read_issue = BeginStep + Get(deferred), read_wait = EndStep, so
 *          the reads are performed by ADIOS2 (its reader threads) at EndStep.
 *   sync:  Get(Mode::Sync), Threads=1.
 *   No aio_bench-side background thread is used.
 * Extra engine parameters: AIO_ADIOS2_PARAMS="Key=Value;Key=Value". */
#define _GNU_SOURCE
#include "aio_bench.h"
#include <stdio.h>
#ifdef HAVE_ADIOS2
#define ADIOS2_USE_MPI 1
#include <adios2_c.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    adios2_adios *adios;
    adios2_io *io;
    adios2_variable *var[IO_MAXVARS];
    adios2_engine *eng;
    int guided, rstep, in_step;
} bp5_state;

#define CHK(x) do { if ((x) != adios2_error_none) { \
    fprintf(stderr, "[adios2] %s failed\n", #x); MPI_Abort(c->comm, 5); } } while (0)

static adios2_type a2type(vtype_t t)
{
    return t == V_FLOAT ? adios2_type_float : t == V_INT ? adios2_type_int32_t : adios2_type_double;
}

static void extra_params(io_ctx *c, adios2_io *io)
{
    const char *extra = getenv("AIO_ADIOS2_PARAMS");
    if (!extra || !*extra) return;
    char *dup = strdup(extra), *save, *kv;
    for (kv = strtok_r(dup, ";", &save); kv; kv = strtok_r(NULL, ";", &save)) {
        char *eq = strchr(kv, '=');
        if (eq) { *eq = 0; CHK(adios2_set_parameter(io, kv, eq + 1)); }
    }
    free(dup);
}

static int bp5_open(io_ctx *c, int how)
{
    if (how == IO_RDWR) {
        if (c->rank == 0) fprintf(stderr, "[adios2] read-while-write (VPIC-IO + BD-CATS-IO) not supported\n");
        return -1;
    }
    bp5_state *s = calloc(1, sizeof *s);
    char path[4096];
    snprintf(path, sizeof path, "%s/%s.bp", c->dir, c->fname);
    s->adios = adios2_init_mpi(c->comm);
    s->io = adios2_declare_io(s->adios, how == IO_READ ? "r" : "w");
    CHK(adios2_set_engine(s->io, "BP5"));
    const char *mode = getenv("AIO_ADIOS2_ASYNC_MODE");
    if (!mode) mode = "Guided";
    if (how == IO_WRITE) {
        /* The patched FilePOSIX::Flush reads ADIOS2_FSYNC on first use. */
        setenv("ADIOS2_FSYNC", c->durable ? "1" : "0", 1);
        CHK(adios2_set_parameter(s->io, "AsyncWrite", c->async ? mode : "false"));
        s->guided = c->async && !strcmp(mode, "Guided");
    } else {
        CHK(adios2_set_parameter(s->io, "Threads", c->async ? "4" : "1"));
        CHK(adios2_set_parameter(s->io, "MaxOpenFilesAtOnce", "512"));
    }
    extra_params(c, s->io);
    if (how == IO_WRITE) {
        size_t shape = c->n * c->nranks, start = c->n * c->rank, count = c->n;
        for (int v = 0; v < c->nvars; v++) {
            s->var[v] = adios2_define_variable(s->io, c->vars[v].name, a2type(c->vars[v].type), 1,
                                               &shape, &start, &count, adios2_constant_dims_true);
            if (!s->var[v]) return -1;
        }
    }
    s->eng = adios2_open(s->io, path, how == IO_READ ? adios2_mode_read : adios2_mode_write);
    if (!s->eng) return -1;
    if (c->rank == 0) {
        const char *e = getenv("AIO_ADIOS2_PARAMS");
        if (how == IO_WRITE)
            fprintf(stderr, "[adios2] write %s BP5 AsyncWrite=%s %s\n", path, c->async ? mode : "false", e ? e : "");
        else
            fprintf(stderr, "[adios2] read %s BP5 %s Threads=%d MaxOpenFilesAtOnce=512 %s\n", path,
                    c->async ? "deferred Get" : "Get(Sync)", c->async ? 4 : 1, e ? e : "");
    }
    c->priv = s;
    return 0;
}

static void bp5_write_issue(io_ctx *c, int step, void *const *bufs)
{
    bp5_state *s = c->priv;
    adios2_step_status st;
    (void)step;
    /* In async mode, BeginStep/EndStep block only if the previous step's
     * background write is still running.  Root-cause stats: time in
     * BeginStep, Put (+PerformPuts) and EndStep.  Async: PerformPuts is
     * called explicitly so that the copy of the deferred blocks into the BP5
     * buffer (BP5Serializer::DumpDeferredBlocks, forced by AsyncWrite) is
     * timed apart from EndStep; EndStep would make the same copy.  Sync:
     * no PerformPuts (it would force a copy that EndStep avoids: large
     * deferred blocks are written from the user buffer). */
    double t0 = now();
    CHK(adios2_begin_step(s->eng, adios2_step_mode_append, -1.0f, &st));
    double t1 = now();
    for (int v = 0; v < c->nvars; v++) CHK(adios2_put(s->eng, s->var[v], bufs[v], adios2_mode_deferred));
    if (c->async) CHK(adios2_perform_puts(s->eng));
    double t2 = now();
    CHK(adios2_end_step(s->eng));
    double t3 = now();
    io_stat_add(&c->st.a2_begin_s, t1 - t0);
    io_stat_add(&c->st.a2_puts_s, t2 - t1);
    io_stat_add(&c->st.a2_end_s, t3 - t2);
    io_stat_add(&c->st.memcpy_bytes, c->async ? (double)step_bytes(c) : 0);
}

static void bp5_write_wait(io_ctx *c) { (void)c; /* completion is only observable at Close */ }

static void bp5_read_issue(io_ctx *c, int step, void *const *bufs)
{
    bp5_state *s = c->priv;
    adios2_step_status st;
    size_t start = c->n * c->rank, count = c->n;
    if (step != s->rstep && c->rank == 0)
        fprintf(stderr, "[adios2] WARNING: streaming reader at step %d, asked for %d\n", s->rstep, step);
    double t0 = now();
    CHK(adios2_begin_step(s->eng, adios2_step_mode_read, -1.0f, &st));
    io_stat_add(&c->st.a2_begin_s, now() - t0);
    if (st != adios2_step_status_ok) {
        fprintf(stderr, "[adios2] no step %d in staged file (status %d)\n", step, (int)st);
        MPI_Abort(c->comm, 5);
    }
    s->in_step = 1;
    s->rstep++;
    for (int v = 0; v < c->nvars; v++) {
        adios2_variable *var = adios2_inquire_variable(s->io, c->vars[v].name);
        if (!var) { fprintf(stderr, "[adios2] variable %s missing\n", c->vars[v].name); MPI_Abort(c->comm, 5); }
        CHK(adios2_set_selection(var, 1, &start, &count));
        CHK(adios2_get(s->eng, var, bufs[v], c->async ? adios2_mode_deferred : adios2_mode_sync));
    }
    if (!c->async) {
        double t1 = now();
        CHK(adios2_end_step(s->eng));
        io_stat_add(&c->st.a2_end_s, now() - t1);
        s->in_step = 0;
    }
}

static void bp5_read_wait(io_ctx *c)
{
    bp5_state *s = c->priv;
    if (s->in_step) {
        double t1 = now();
        CHK(adios2_end_step(s->eng));
        io_stat_add(&c->st.a2_end_s, now() - t1);
        s->in_step = 0;
    }
}

static void bp5_close(io_ctx *c)
{
    bp5_state *s = c->priv;
    bp5_read_wait(c);
    CHK(adios2_close(s->eng));
    adios2_finalize(s->adios);
    free(s);
    c->priv = NULL;
}

static void bp5_cbegin(io_ctx *c)
{
    bp5_state *s = c->priv;
    if (s->guided) adios2_enter_computation_block(s->adios);
}

static void bp5_cend(io_ctx *c)
{
    bp5_state *s = c->priv;
    if (s->guided) adios2_exit_computation_block(s->adios);
}

const io_backend io_adios2 = {"adios2", bp5_open, bp5_write_issue, bp5_write_wait, bp5_read_issue,
                              bp5_read_wait, bp5_close, bp5_cbegin, bp5_cend};
#else
static int bp5_open(io_ctx *c, int how)
{
    (void)how;
    if (c->rank == 0) fprintf(stderr, "[adios2] aio_bench was built with ADIOS2=0\n");
    return -1;
}
static void bp5_nop(io_ctx *c) { (void)c; }
static void bp5_nop_io(io_ctx *c, int step, void *const *bufs) { (void)c; (void)step; (void)bufs; }
const io_backend io_adios2 = {"adios2", bp5_open, bp5_nop_io, bp5_nop, bp5_nop_io, bp5_nop, bp5_nop, NULL, NULL};
#endif
