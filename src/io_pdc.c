/* PDC (Proactive Data Containers) backend, native API, following PDC's own
 * VPIC-IO / BD-CATS-IO tests (src/tests/misc/vpicio.c, bdcats.c):
 * container "<fname>"; one object "<fname>-<var>-<step>" per variable per
 * step (global extent n*nranks, created collectively with
 * PDCobj_create_coll); every rank transfers one region (its contiguous
 * block) per object; the transfers of a step are started together with
 * PDCregion_transfer_start_all and completed with PDCregion_transfer_wait_all.
 *   write async: start, return; wait before the next step's transfers
 *   read  async: transfer started before the compute phase, waited after
 *   sync: wait immediately after start.
 * Data movement to storage is done by the PDC servers (started by aio_launch
 * for AIO_DM=pdc, or src/scripts/run_pdc.sh).  Objects written by a staging
 * run are found by name only while the same servers (or servers restarted
 * from their metadata checkpoint) are running.
 * Compiled only with -DHAVE_PDC; otherwise the backend reports itself
 * unavailable.
 *
 * AIO_PDC_XFER_LOG=<file> (off when unset): log when each write batch's
 * transfer to the servers completed.  In async mode a waiter thread calls
 * PDCregion_transfer_wait_all right after start_all and records
 * CLOCK_REALTIME when it returns; write_wait then only joins it.  The main
 * thread makes no PDC call while the waiter runs: every PDC call in this
 * file first joins it (xfer_join).  In sync mode the main thread's own wait
 * is timed.  Per-rank rows are gathered to rank 0 at close and written as
 * CSV: rank,step,mode,issue_t,started_t,done_t,joined_t (epoch seconds;
 * issue = before object create, started = start_all returned, done =
 * wait_all returned, joined = write_wait joined the waiter).
 *
 * AIO_PDC_STEP_FLUSH=1 (off when unset): every write step is also handed to
 * storage, as HDF5 and ADIOS2 do with their per-step flush.  When a step's
 * transfers are complete (sync: right after wait_all; async: when the step
 * is waited, i.e. before the next step's transfers and at close), all ranks
 * meet in a barrier and rank 0 sends PDCobj_flush_all_start twice: the
 * servers' flush_obj_all handler replies before it writes the cache, and a
 * server runs one handler at a time, so the second call returns only after
 * every server has written its cached regions to the file system (see
 * f4766df).  In async mode the servers' own idle flush has usually written
 * the step during compute, so the pair then finds little to do.  Rank 0
 * logs "aio: pdc step flush <step> <s>" per step. */
#include "aio_bench.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <pthread.h>

#ifdef HAVE_PDC
#include <pdc.h>

typedef struct {
    pdcid_t obj[IO_MAXVARS], xfer[IO_MAXVARS];
    int pending;
    int waited;           /* the write waiter already completed wait_all */
} pdc_batch;

#define XLOG_MAX 4096
typedef struct { double step, issue, started, done, joined; } xlog_row;

typedef struct {
    pdcid_t pdc, cont_prop, cont, obj_prop[3], local, remote;
    pdc_batch w, r;
    /* AIO_PDC_XFER_LOG */
    const char *xlog_path;
    xlog_row *xlog;
    int nxlog;
    pthread_t wthr;
    int waiter;           /* a waiter thread is running on s->w */
    int wfail;
    int stepflush;        /* AIO_PDC_STEP_FLUSH */
    int wstep;            /* step of the pending write batch */
} pdc_state;

static double rt_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    return t.tv_sec + 1e-9 * t.tv_nsec;
}

typedef struct { pdc_state *s; int nvars; } waiter_arg;
static void *write_waiter(void *p)
{
    waiter_arg *a = p;
    pdc_state *s = a->s;
    if (PDCregion_transfer_wait_all(s->w.xfer, a->nvars) != SUCCEED) s->wfail = 1;
    s->xlog[s->nxlog - 1].done = rt_now();
    free(a);
    return NULL;
}

/* Join the write waiter, if any; afterwards the main thread may call PDC. */
static void xfer_join(io_ctx *c, pdc_state *s)
{
    if (!s->waiter) return;
    pthread_join(s->wthr, NULL);
    s->waiter = 0;
    s->xlog[s->nxlog - 1].joined = rt_now();
    if (s->wfail) {
        fprintf(stderr, "[pdc] PDCregion_transfer_wait_all failed (waiter)\n");
        MPI_Abort(c->comm, 7);
    }
}

static void xlog_dump(io_ctx *c, pdc_state *s)
{
    int n = s->nxlog, *cnt = NULL, *dis = NULL, tot = 0;
    double *all = NULL;
    if (c->rank == 0) { cnt = calloc(c->nranks, sizeof *cnt); dis = calloc(c->nranks, sizeof *dis); }
    int nd = n * 5;
    MPI_Gather(&nd, 1, MPI_INT, cnt, 1, MPI_INT, 0, c->comm);
    if (c->rank == 0) {
        for (int r = 0; r < c->nranks; r++) { dis[r] = tot; tot += cnt[r]; }
        all = malloc((tot ? tot : 1) * sizeof *all);
    }
    MPI_Gatherv(s->xlog, nd, MPI_DOUBLE, all, cnt, dis, MPI_DOUBLE, 0, c->comm);
    if (c->rank == 0) {
        FILE *f = fopen(s->xlog_path, "w");
        if (!f) fprintf(stderr, "[pdc] cannot write %s\n", s->xlog_path);
        else {
            fprintf(f, "rank,step,mode,issue_t,started_t,done_t,joined_t\n");
            for (int r = 0; r < c->nranks; r++)
                for (int i = 0; i < cnt[r]; i += 5) {
                    double *x = all + dis[r] + i;
                    fprintf(f, "%d,%d,%s,%.6f,%.6f,%.6f,%.6f\n", r, (int)x[0], c->async ? "async" : "sync",
                            x[1], x[2], x[3], x[4]);
                }
            fclose(f);
            fprintf(stderr, "[pdc] transfer log: %s\n", s->xlog_path);
        }
        free(all); free(cnt); free(dis);
    }
}

static pdc_var_type_t pdctype(vtype_t t)
{
    return t == V_FLOAT ? PDC_FLOAT : t == V_INT ? PDC_INT : PDC_DOUBLE;
}

static int pdc_open(io_ctx *c, int how)
{
    pdc_state *s = calloc(1, sizeof *s);
    uint64_t dims = (uint64_t)c->n * c->nranks, zero = 0, off = (uint64_t)c->n * c->rank, n = c->n;
    s->pdc = PDCinit("pdc");
    if (!s->pdc) return -1;
    s->cont_prop = PDCprop_create(PDC_CONT_CREATE, s->pdc);
    if (how == IO_READ)
        s->cont = PDCcont_open(c->fname, s->pdc);
    else
        s->cont = PDCcont_create_coll(c->fname, s->cont_prop, c->comm);
    if (!s->cont) {
        if (c->rank == 0) fprintf(stderr, "[pdc] container %s not found / not created\n", c->fname);
        return -1;
    }
    for (int t = 0; t < 3; t++) {
        s->obj_prop[t] = PDCprop_create(PDC_OBJ_CREATE, s->pdc);
        PDCprop_set_obj_type(s->obj_prop[t], pdctype((vtype_t)t));
        PDCprop_set_obj_dims(s->obj_prop[t], 1, &dims);
        PDCprop_set_obj_app_name(s->obj_prop[t], "aio_bench");
        PDCprop_set_obj_transfer_region_type(s->obj_prop[t], PDC_REGION_STATIC);
    }
    s->xlog_path = getenv("AIO_PDC_XFER_LOG");
    if (s->xlog_path && !*s->xlog_path) s->xlog_path = NULL;
    if (s->xlog_path) s->xlog = calloc(XLOG_MAX, sizeof *s->xlog);
    { const char *e = getenv("AIO_PDC_STEP_FLUSH"); s->stepflush = e && atoi(e) > 0; }
    if (s->stepflush && c->rank == 0) fprintf(stderr, "[pdc] per-step flush to storage on (AIO_PDC_STEP_FLUSH)\n");
    s->local = PDCregion_create(1, &zero, &n);
    s->remote = PDCregion_create(1, &off, &n);
    c->priv = s;
    if (c->rank == 0)
        fprintf(stderr, "[pdc] container %s (%s), %d objects/step\n", c->fname,
                how == IO_READ ? "read" : "write", c->nvars);
    return 0;
}

static void batch_wait(io_ctx *c, pdc_batch *b)
{
    pdc_state *s = c->priv;
    xfer_join(c, s);
    if (!b->pending) return;
    int timed = s->xlog && b == &s->w && !c->async;  /* async: the waiter already waited */
    if (b->waited) goto done;
    if (PDCregion_transfer_wait_all(b->xfer, c->nvars) != SUCCEED) {
        fprintf(stderr, "[pdc] PDCregion_transfer_wait_all failed\n");
        MPI_Abort(c->comm, 7);
    }
    if (timed) s->xlog[s->nxlog - 1].done = s->xlog[s->nxlog - 1].joined = rt_now();
done:
    b->waited = 0;
    for (int v = 0; v < c->nvars; v++) {
        PDCregion_transfer_close(b->xfer[v]);
        PDCobj_close(b->obj[v]);
    }
    b->pending = 0;
    if (s->stepflush && b == &s->w) {
        double t0 = MPI_Wtime();
        MPI_Barrier(c->comm);
        if (c->rank == 0) {
            PDCobj_flush_all_start();
            PDCobj_flush_all_start();
            fprintf(stderr, "aio: pdc step flush %d %.3f s\n", s->wstep, MPI_Wtime() - t0);
        }
        MPI_Barrier(c->comm);
    }
}

static void batch_start(io_ctx *c, pdc_batch *b, int step, void *const *bufs, pdc_access_t acc)
{
    pdc_state *s = c->priv;
    char name[128];
    xfer_join(c, s);
    int logit = s->xlog && b == &s->w && s->nxlog < XLOG_MAX;
    if (b == &s->w) s->wstep = step;
    if (logit) { s->xlog[s->nxlog].step = step; s->xlog[s->nxlog].issue = rt_now(); }
    for (int v = 0; v < c->nvars; v++) {
        snprintf(name, sizeof name, "%s-%s-%d", c->fname, c->vars[v].name, step);
        if (acc == PDC_WRITE)
            b->obj[v] = PDCobj_create_coll(s->cont, name, s->obj_prop[c->vars[v].type], 0, c->comm);
        else
            b->obj[v] = PDCobj_open_coll(name, s->pdc, c->comm);
        if (!b->obj[v]) { fprintf(stderr, "[pdc] object %s unavailable\n", name); MPI_Abort(c->comm, 7); }
        b->xfer[v] = PDCregion_transfer_create(bufs[v], acc, b->obj[v], s->local, s->remote);
    }
    io_stat_add(&c->st.queued_ops, c->nvars);
    /* PDC_REGION_STATIC partitioning copies every written region into
     * per-server buffers at start (static_region_partition, memcpy_subregion)
     * and every read region from the bulk buffers at completion
     * (pdc_region_transfer.c): one client-side copy of the step's bytes. */
    io_stat_add(&c->st.memcpy_bytes, (double)step_bytes(c));
    if (PDCregion_transfer_start_all(b->xfer, c->nvars) != SUCCEED) {
        fprintf(stderr, "[pdc] PDCregion_transfer_start_all failed\n");
        MPI_Abort(c->comm, 7);
    }
    b->pending = 1;
    if (logit) {
        s->xlog[s->nxlog++].started = rt_now();
        if (c->async) {
            waiter_arg *a = malloc(sizeof *a);
            a->s = s; a->nvars = c->nvars;
            s->wfail = 0;
            s->waiter = pthread_create(&s->wthr, NULL, write_waiter, a) == 0;
            b->waited = s->waiter;
            if (!s->waiter) {
                free(a);
                fprintf(stderr, "[pdc] waiter thread not started\n");
                MPI_Abort(c->comm, 7);
            }
        }
    }
    if (!c->async) batch_wait(c, b);
}

static void pdc_write_wait(io_ctx *c) { batch_wait(c, &((pdc_state *)c->priv)->w); }
static void pdc_read_wait(io_ctx *c) { batch_wait(c, &((pdc_state *)c->priv)->r); }

static void pdc_write_issue(io_ctx *c, int step, void *const *bufs)
{
    pdc_state *s = c->priv;
    batch_wait(c, &s->w);
    batch_start(c, &s->w, step, bufs, PDC_WRITE);
}

static void pdc_read_issue(io_ctx *c, int step, void *const *bufs)
{
    pdc_state *s = c->priv;
    batch_wait(c, &s->r);
    batch_start(c, &s->r, step, bufs, PDC_READ);
}

static void pdc_close(io_ctx *c)
{
    pdc_state *s = c->priv;
    pdc_write_wait(c);
    pdc_read_wait(c);
    if (s->xlog) { xlog_dump(c, s); free(s->xlog); }
    /* No final flush here (close_server is the final flush (Noah, Dec 19)): the servers keep written regions in
     * memory and write them to storage, then fsync (PDC_SERVER_FLUSH_FSYNC=1), when close_server
     * shuts them down, before they answer it (pdc_server.c: PDC_region_server_cache_finalize, then
     * HG_Respond). close_server's logged "total close time" is PDC's final write time. */
    MPI_Barrier(c->comm);
    PDCregion_close(s->local);
    PDCregion_close(s->remote);
    for (int t = 0; t < 3; t++) PDCprop_close(s->obj_prop[t]);
    PDCcont_close(s->cont);
    PDCprop_close(s->cont_prop);
    PDCclose(s->pdc);
    free(s);
    c->priv = NULL;
}

const io_backend io_pdc = {"pdc", pdc_open, pdc_write_issue, pdc_write_wait, pdc_read_issue,
                           pdc_read_wait, pdc_close, NULL, NULL};
#else
static int pdc_open(io_ctx *c, int how)
{
    (void)how;
    if (c->rank == 0) fprintf(stderr, "[pdc] aio_bench was built without PDC (make PDC=1)\n");
    return -1;
}
static void pdc_nop(io_ctx *c) { (void)c; }
static void pdc_nop_io(io_ctx *c, int step, void *const *bufs) { (void)c; (void)step; (void)bufs; }
const io_backend io_pdc = {"pdc", pdc_open, pdc_nop_io, pdc_nop, pdc_nop_io, pdc_nop, pdc_nop, NULL, NULL};
#endif
