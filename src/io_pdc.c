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
 * unavailable. */
#include "aio_bench.h"
#include <stdio.h>
#include <stdlib.h>

#ifdef HAVE_PDC
#include <pdc.h>

typedef struct {
    pdcid_t obj[IO_MAXVARS], xfer[IO_MAXVARS];
    int pending;
} pdc_batch;

typedef struct {
    pdcid_t pdc, cont_prop, cont, obj_prop[3], local, remote;
    pdc_batch w, r;
} pdc_state;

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
    if (!b->pending) return;
    if (PDCregion_transfer_wait_all(b->xfer, c->nvars) != SUCCEED) {
        fprintf(stderr, "[pdc] PDCregion_transfer_wait_all failed\n");
        MPI_Abort(c->comm, 7);
    }
    for (int v = 0; v < c->nvars; v++) {
        PDCregion_transfer_close(b->xfer[v]);
        PDCobj_close(b->obj[v]);
    }
    b->pending = 0;
}

static void batch_start(io_ctx *c, pdc_batch *b, int step, void *const *bufs, pdc_access_t acc)
{
    pdc_state *s = c->priv;
    char name[128];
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

/* PDC's flush_obj_all RPC handler replies first and only then writes the server's region cache to
 * storage, inside the handler (PDC 1e42fbf, pdc_client_server_common.c), so PDCobj_flush_all_start()
 * returns before any cached data is written. A server runs one RPC handler at a time (PDC is built
 * without ENABLE_MULTITHREAD), so it answers a second flush-all only after the first flush has
 * finished: the pair returns once every server has handed its cached data to the file system, as
 * HDF5 and ADIOS2 have when their close returns. Rank 0 logs the time. */
static void pdc_flush_all_wait(void)
{
    double t0 = MPI_Wtime();
    PDCobj_flush_all_start();
    PDCobj_flush_all_start();
    fprintf(stderr, "aio: pdc final flush to storage %.3f s\n", MPI_Wtime() - t0);
}

static void pdc_close(io_ctx *c)
{
    pdc_state *s = c->priv;
    int wrote = s->w.obj[0] != 0;
    pdc_write_wait(c);
    pdc_read_wait(c);
    /* The PDC server caches regions in memory and flushes them later; flush
     * and wait so that, as for the other backends, all written data has been
     * handed to the storage layer when the run completes. */
    MPI_Barrier(c->comm);
    if (wrote && c->rank == 0) pdc_flush_all_wait();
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
