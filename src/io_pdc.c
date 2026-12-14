/* PDC (Proactive Data Containers) backend.  Each step is a PDC object of
 * nranks*bytes; every rank transfers its region with the region-transfer
 * API.  Asynchronous mode starts the transfer and waits for it before the
 * next step; blocking mode waits immediately.  Data movement to storage is
 * performed by the PDC servers (launched separately, see scripts/local/run_pdc.sh).
 *
 * AIO_PDC_SHIFT=k makes rank r write the region of rank (r+k) mod nranks.
 * With the static partition each server owns a contiguous range of ranks'
 * regions, so a shift of one node's worth of ranks sends every client's
 * data to the servers on the next node instead of its own.
 *
 * The vpic layout makes one object per variable and step and starts their
 * eight transfers one by one, as PDC's own vpicio example does.  --op read
 * opens the objects and reads them back with the same calls.
 *
 * Compiled only with -DHAVE_PDC (make pdc builds aio_bench_pdc against an
 * existing PDC install); without PDC the backend reports itself unavailable. */
#include "aio_bench.h"
#include <stdio.h>
#include <stdlib.h>

#ifdef HAVE_PDC
#include <pdc.h>

/* PDC after "Standardize Collective Client Calls" (#310) renamed the
 * collective create calls; build with -DPDC_COLL_API against those. */
#ifdef PDC_COLL_API
#define CONT_CREATE(name, prop, comm) PDCcont_create_coll(name, prop, comm)
#define OBJ_CREATE(cont, name, prop, comm) PDCobj_create_coll(cont, name, prop, 0, comm)
#else
#define CONT_CREATE(name, prop, comm) PDCcont_create_col(name, prop)
#define OBJ_CREATE(cont, name, prop, comm) PDCobj_create_mpi(cont, name, prop, 0, comm)
#endif

typedef struct {
    pdcid_t pdc, cont_prop, cont, obj_prop[2], obj[8], local, remote, xfer[8];
    int pending, shift;
} pdc_state;

static int pdc_init(io_ctx *c)
{
    pdc_state *s = calloc(1, sizeof *s);
    const char *shift = getenv("AIO_PDC_SHIFT");
    if (shift) s->shift = atoi(shift);
    uint64_t dims = (uint64_t)(c->bytes / c->nvars / (c->nvars == 1 ? 8 : 4)) * c->nranks;
    s->pdc = PDCinit("pdc");
    s->cont_prop = PDCprop_create(PDC_CONT_CREATE, s->pdc);
    s->cont = c->reading ? PDCcont_open_coll("aio_bench", s->pdc, c->comm) : CONT_CREATE("aio_bench", s->cont_prop, c->comm);
    if (!s->cont) return -1;
    for (int i = 0; i < 2; i++) { /* 0: reals, 1: the vpic layout's integers */
        s->obj_prop[i] = PDCprop_create(PDC_OBJ_CREATE, s->pdc);
        PDCprop_set_obj_type(s->obj_prop[i], c->nvars == 1 ? PDC_DOUBLE : i ? PDC_INT : PDC_FLOAT);
        PDCprop_set_obj_dims(s->obj_prop[i], 1, &dims);
        PDCprop_set_obj_transfer_region_type(s->obj_prop[i], PDC_REGION_STATIC);
    }
    c->priv = s;
    return 0;
}

static void ck(io_ctx *c, int ok, const char *what, int step)
{
    if (ok) return;
    fprintf(stderr, "[pdc] rank %d: %s failed at step %d\n", c->rank, what, step);
    MPI_Abort(c->comm, 5);
}

static void pdc_wait(io_ctx *c)
{
    pdc_state *s = c->priv;
    if (!s->pending) return;
    for (int v = 0; v < c->nvars; v++) {
        ck(c, PDCregion_transfer_wait(s->xfer[v]) >= 0, "transfer_wait", -1);
        PDCregion_transfer_close(s->xfer[v]);
    }
    PDCregion_close(s->local);
    PDCregion_close(s->remote);
    for (int v = 0; v < c->nvars; v++) PDCobj_close(s->obj[v]);
    s->pending = 0;
}

static void pdc_step(io_ctx *c, int step, char *buf, pdc_access_t access)
{
    pdc_state *s = c->priv;
    char name[64];
    uint64_t n = c->bytes / c->nvars / (c->nvars == 1 ? 8 : 4), zero = 0;
    uint64_t off = n * (uint64_t)((c->rank + s->shift % c->nranks + c->nranks) % c->nranks);
    pdc_wait(c);
    s->local = PDCregion_create(1, &zero, &n);
    s->remote = PDCregion_create(1, &off, &n);
    for (int v = 0; v < c->nvars; v++) {
        if (c->nvars == 1) snprintf(name, sizeof name, "step%03d", step);
        else snprintf(name, sizeof name, "step%03d_%s", step, var_name(c, v));
        s->obj[v] = access == PDC_READ ? PDCobj_open_coll(name, s->pdc, c->comm)
                                       : OBJ_CREATE(s->cont, name, s->obj_prop[var_is_int(c, v)], c->comm);
        ck(c, s->obj[v] != 0, access == PDC_READ ? "open" : "create", step);
    }
    for (int v = 0; v < c->nvars; v++) {
        s->xfer[v] = PDCregion_transfer_create(buf + v * (c->bytes / c->nvars), access, s->obj[v], s->local, s->remote);
        ck(c, s->xfer[v] != 0 && PDCregion_transfer_start(s->xfer[v]) >= 0, "transfer_start", step);
    }
    s->pending = 1;
    if (!c->async) pdc_wait(c);
}

static void pdc_issue(io_ctx *c, int step, const void *buf) { pdc_step(c, step, (char *)buf, PDC_WRITE); }
static void pdc_read(io_ctx *c, int step, void *buf) { pdc_step(c, step, buf, PDC_READ); }

static void pdc_fini(io_ctx *c)
{
    pdc_state *s = c->priv;
    pdc_wait(c);
    /* The PDC server caches regions in memory and flushes them later; flush
     * before the timed run ends so that, as for the other backends, all data
     * has been handed to the storage layer when the run completes. */
    MPI_Barrier(c->comm);
    if (c->rank == 0 && !c->reading) PDCobj_flush_all_start();
    MPI_Barrier(c->comm);
    PDCprop_close(s->obj_prop[0]);
    PDCprop_close(s->obj_prop[1]);
    PDCcont_close(s->cont);
    PDCprop_close(s->cont_prop);
    PDCclose(s->pdc);
    free(s);
}
#else
static int pdc_init(io_ctx *c)
{
    if (c->rank == 0) fprintf(stderr, "[pdc] aio_bench was built without PDC (-DHAVE_PDC)\n");
    return -1;
}
static void pdc_issue(io_ctx *c, int step, const void *buf) { (void)c; (void)step; (void)buf; }
static void pdc_read(io_ctx *c, int step, void *buf) { (void)c; (void)step; (void)buf; }
static void pdc_wait(io_ctx *c) { (void)c; }
static void pdc_fini(io_ctx *c) { (void)c; }
#endif

const io_backend io_pdc = {"pdc", pdc_init, pdc_issue, pdc_wait, pdc_fini, NULL, NULL, pdc_read, pdc_wait};
