/* PDC backend for gpu_dlio (native PDC API; servers started by aio_launch).
 *
 * Dataset: container "gpu_dlio", object <name> of nsamples*sample_bytes/4
 * floats (1-D, PDC_REGION_STATIC), stored rank by rank: all batches of rank
 * 0, then all of rank 1, ...  (row_off).  PDC splits an object over its
 * servers by position, so storing it step by step (as until 2026-12-21) made
 * each step read from only 1/nbatches of the servers.  A batch read is a
 * PDC_READ region transfer of batch consecutive samples; asynchronous mode starts it and
 * waits before the batch is used, blocking mode waits immediately.
 * Checkpoints: one object "<name>_ckptNNN" of nranks*ckpt_bytes/4 floats per
 * checkpoint, PDC_WRITE region transfer per rank (the src/io_pdc.c
 * convention), flushed to storage at close.
 *
 * Note: data generated in the same run is likely still cached in the PDC
 * servers' memory, so reads may not reach storage.  For storage reads,
 * generate with --gen-only in one job step, restart the servers (restart
 * mode), and run with --reuse.  Compiled only with -DHAVE_PDC. */
#include "gpu_dlio.h"
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#ifdef HAVE_PDC
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-variable" /* pdc_logger.h statics */
#include <pdc.h>
#include <pthread.h>
#pragma GCC diagnostic pop

/* PDC renamed the collective calls (*_col / *_mpi -> *_coll with a comm
 * argument); build.sh defines PDC_HAVE_COLL when pdc_mpi.h has the new names
 * (the commit pinned in bench/deps/versions.sh does). */
#ifdef PDC_HAVE_COLL
#define CONT_CREATE(n, p, comm) PDCcont_create_coll(n, p, comm)
#define CONT_OPEN(n, pdc, comm) PDCcont_open_coll(n, pdc, comm)
#define OBJ_CREATE(cont, n, p, r, comm) PDCobj_create_coll(cont, n, p, r, comm)
#define OBJ_OPEN(n, pdc, comm) PDCobj_open_coll(n, pdc, comm)
#else
#define CONT_CREATE(n, p, comm) PDCcont_create_col(n, p)
#define CONT_OPEN(n, pdc, comm) PDCcont_open_col(n, pdc)
#define OBJ_CREATE(cont, n, p, r, comm) PDCobj_create_mpi(cont, n, p, r, comm)
#define OBJ_OPEN(n, pdc, comm) PDCobj_open_col(n, pdc)
#endif

typedef struct {
    pdcid_t pdc, cont_prop, cont, rec_prop, rec, ckpt_prop, ckpt_cprop;
    pdcid_t rxfer[2], rloc[2], rrem[2];
    int rpending[2];
    /* AIO_GPU_READ_WAITER=1 (set by gpu_dlio --sub-steps): a helper thread waits for each async read and
     * sets rdone, so busy() is a flag read. PDCregion_transfer_status cannot be used for this: it blocked
     * until the server had served the read (1.0-1.3 s in the check run). The main thread makes no PDC call
     * while a waiter runs: read_wait joins it, and gpu_dlio calls read_wait before any checkpoint call. */
    pthread_t rthr[2];
    int rwaiter[2];
    volatile int rdone[2];
    pdcid_t *cobj, *cxfer, *cloc, *crem; /* ncx transfers (dl_ctx.ckpt_chunk_bytes), one object each when chunked */
    int cpending, ncx;
    pthread_t cthr;       /* dl_ctx.ckpt_waiter */
    int cwaiter;
} pdc_state;

static pdc_state *state(dl_ctx *c)
{
    if (!c->priv) {
        pdc_state *s = calloc(1, sizeof *s);
        s->pdc = PDCinit("pdc");
        s->cont_prop = PDCprop_create(PDC_CONT_CREATE, s->pdc);
        c->priv = s;
    }
    return c->priv;
}

static pdcid_t rec_prop(dl_ctx *c, pdc_state *s)
{
    uint64_t dims = c->nsamples * (c->sample_bytes / sizeof(float));
    pdcid_t p = PDCprop_create(PDC_OBJ_CREATE, s->pdc);
    PDCprop_set_obj_type(p, PDC_FLOAT);
    PDCprop_set_obj_dims(p, 1, &dims);
    PDCprop_set_obj_transfer_region_type(p, PDC_REGION_STATIC);
    return p;
}

/* Offset (floats) in the object of the batch at row0 = (step * nranks + rank) * batch. */
static uint64_t row_off(const dl_ctx *c, uint64_t row0)
{
    uint64_t nb = c->nsamples / c->batch / c->nranks, b = row0 / c->batch;
    return ((b % c->nranks) * nb + b / c->nranks) * c->batch * (c->sample_bytes / sizeof(float));
}

static void xfer_blocking(pdcid_t obj, pdc_access_t acc, void *buf, uint64_t off, uint64_t n)
{
    uint64_t zero = 0;
    pdcid_t l = PDCregion_create(1, &zero, &n), r = PDCregion_create(1, &off, &n);
    pdcid_t x = PDCregion_transfer_create(buf, acc, obj, l, r);
    PDCregion_transfer_start(x);
    PDCregion_transfer_wait(x);
    PDCregion_transfer_close(x);
    PDCregion_close(l);
    PDCregion_close(r);
}

static int pdc_generate(dl_ctx *c, int nbatches, const uint64_t *row0, void *buf,
                        void (*fill)(const dl_ctx *, void *, uint64_t))
{
    pdc_state *s = state(c);
    uint64_t spf = c->sample_bytes / sizeof(float), n = (uint64_t)c->batch * spf;
    s->cont = CONT_CREATE("gpu_dlio", s->cont_prop, c->comm);
    s->rec_prop = rec_prop(c, s);
    s->rec = OBJ_CREATE(s->cont, c->name, s->rec_prop, 0, c->comm);
    if (!s->cont || !s->rec) return -1;
    for (int i = 0; i < nbatches; i++) {
        fill(c, buf, row0[i]);
        xfer_blocking(s->rec, PDC_WRITE, buf, row_off(c, row0[i]), n);
    }
    MPI_Barrier(c->comm);
    if (c->rank == 0) PDCobj_flush_start(s->rec);
    MPI_Barrier(c->comm);
    return 0;
}

static int pdc_exists(dl_ctx *c) { (void)c; return 1; /* trust --reuse */ }

static int pdc_open(dl_ctx *c)
{
    pdc_state *s = state(c);
    if (c->noread) { /* gpu_ckpt: no dataset, checkpoints only */
        s->cont = CONT_CREATE("gpu_ckpt", s->cont_prop, c->comm);
        if (!s->cont) return -1;
    } else if (!s->rec) { /* --reuse: dataset from an earlier job step */
        s->cont = CONT_OPEN("gpu_dlio", s->pdc, c->comm);
        s->rec = OBJ_OPEN(c->name, s->pdc, c->comm);
        if (!s->cont || !s->rec) return -1;
    }
    uint64_t dims = (uint64_t)(c->ckpt_bytes / sizeof(float)) * c->nranks;
    s->ckpt_prop = PDCprop_create(PDC_OBJ_CREATE, s->pdc);
    PDCprop_set_obj_type(s->ckpt_prop, PDC_FLOAT);
    PDCprop_set_obj_dims(s->ckpt_prop, 1, &dims);
    PDCprop_set_obj_transfer_region_type(s->ckpt_prop, PDC_REGION_STATIC);
    uint64_t chunk = c->ckpt_chunk_bytes / sizeof(float);
    if (chunk && chunk < c->ckpt_bytes / sizeof(float)) {
        /* chunked: object k holds every rank's chunk k (nranks x chunk floats), so each transfer goes
         * to its own object. On Perlmutter a single transfer of 2000 MiB or more
         * segfaulted the clients (1 GiB worked), and 13 x 1 GiB transfers into one 12.2 GiB-per-rank
         * object hung (clients and servers spinning, nothing written). */
        uint64_t cd = chunk * c->nranks;
        s->ckpt_cprop = PDCprop_create(PDC_OBJ_CREATE, s->pdc);
        PDCprop_set_obj_type(s->ckpt_cprop, PDC_FLOAT);
        PDCprop_set_obj_dims(s->ckpt_cprop, 1, &cd);
        PDCprop_set_obj_transfer_region_type(s->ckpt_cprop, PDC_REGION_STATIC);
    }
    return 0;
}

typedef struct { pdc_state *s; int slot; } waiter_arg;
static void *read_waiter(void *p)
{
    waiter_arg *a = p;
    PDCregion_transfer_wait(a->s->rxfer[a->slot]);
    __atomic_store_n(&a->s->rdone[a->slot], 1, __ATOMIC_RELEASE);
    free(a);
    return NULL;
}

static void pdc_read_wait(dl_ctx *c, int slot)
{
    pdc_state *s = state(c);
    if (!s->rpending[slot]) return;
    if (s->rwaiter[slot]) { pthread_join(s->rthr[slot], NULL); s->rwaiter[slot] = 0; }
    else PDCregion_transfer_wait(s->rxfer[slot]);
    PDCregion_transfer_close(s->rxfer[slot]);
    PDCregion_close(s->rloc[slot]);
    PDCregion_close(s->rrem[slot]);
    s->rpending[slot] = 0;
}

static void pdc_read_issue(dl_ctx *c, int slot, uint64_t row0, void *buf)
{
    pdc_state *s = state(c);
    uint64_t spf = c->sample_bytes / sizeof(float), n = (uint64_t)c->batch * spf, off = row_off(c, row0), zero = 0;
    pdc_read_wait(c, slot);
    s->rloc[slot] = PDCregion_create(1, &zero, &n);
    s->rrem[slot] = PDCregion_create(1, &off, &n);
    s->rxfer[slot] = PDCregion_transfer_create(buf, PDC_READ, s->rec, s->rloc[slot], s->rrem[slot]);
    PDCregion_transfer_start(s->rxfer[slot]);
    s->rpending[slot] = 1;
    s->rdone[slot] = 0;
    if (c->async && getenv("AIO_GPU_READ_WAITER") && atoi(getenv("AIO_GPU_READ_WAITER")) == 1) {
        waiter_arg *a = malloc(sizeof *a);
        a->s = s; a->slot = slot;
        s->rwaiter[slot] = pthread_create(&s->rthr[slot], NULL, read_waiter, a) == 0;
        if (!s->rwaiter[slot]) free(a);
    }
    if (!c->async) pdc_read_wait(c, slot);
}

static double rt_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    return t.tv_sec + 1e-9 * t.tv_nsec;
}

static void *ckpt_waiter(void *p)
{
    dl_ctx *c = p;
    pdc_state *s = c->priv;
    if (s->ncx == 1) PDCregion_transfer_wait(s->cxfer[0]);
    else for (int i = 0; i < s->ncx; i++) PDCregion_transfer_wait(s->cxfer[i]);
    c->ckpt_done_rt = rt_now();
    return NULL;
}

static void pdc_ckpt_wait(dl_ctx *c)
{
    pdc_state *s = state(c);
    if (!s->cpending) return;
    if (s->cwaiter) { pthread_join(s->cthr, NULL); s->cwaiter = 0; }
    else {
        if (s->ncx == 1) PDCregion_transfer_wait(s->cxfer[0]);
        else for (int i = 0; i < s->ncx; i++) PDCregion_transfer_wait(s->cxfer[i]);
        c->ckpt_done_rt = rt_now();
    }
    for (int i = 0; i < s->ncx; i++) {
        PDCregion_transfer_close(s->cxfer[i]);
        PDCregion_close(s->cloc[i]);
        PDCregion_close(s->crem[i]);
    }
    for (int i = 0; i < s->ncx; i++) if (s->cobj[i]) PDCobj_close(s->cobj[i]);
    free(s->cobj); free(s->cxfer); free(s->cloc); free(s->crem);
    s->cobj = s->cxfer = s->cloc = s->crem = NULL;
    s->cpending = 0;
}

static void pdc_ckpt_issue(dl_ctx *c, int idx, const void *buf)
{
    pdc_state *s = state(c);
    char name[300];
    uint64_t n = c->ckpt_bytes / sizeof(float), zero = 0, off = n * c->rank;
    pdc_ckpt_wait(c);
    uint64_t chunk = s->ckpt_cprop ? c->ckpt_chunk_bytes / sizeof(float) : n;
    s->ncx = (int)((n + chunk - 1) / chunk);
    s->cobj = calloc(s->ncx, sizeof *s->cobj);
    s->cxfer = calloc(s->ncx, sizeof *s->cxfer);
    s->cloc = calloc(s->ncx, sizeof *s->cloc);
    s->crem = calloc(s->ncx, sizeof *s->crem);
    for (int i = 0; i < s->ncx; i++) {
        uint64_t o = (uint64_t)i * chunk, len = n - o < chunk ? n - o : chunk;
        uint64_t ro = s->ckpt_cprop ? chunk * c->rank : off;
        if (s->ckpt_cprop) snprintf(name, sizeof name, "%s_ckpt%03d_c%03d", c->name, idx, i);
        else snprintf(name, sizeof name, "%s_ckpt%03d", c->name, idx);
        s->cobj[i] = OBJ_CREATE(s->cont, name, s->ckpt_cprop ? s->ckpt_cprop : s->ckpt_prop, 0, c->comm);
        s->cloc[i] = PDCregion_create(1, &zero, &len);
        s->crem[i] = PDCregion_create(1, &ro, &len);
        s->cxfer[i] = PDCregion_transfer_create((char *)buf + o * sizeof(float), PDC_WRITE, s->cobj[i],
                                                s->cloc[i], s->crem[i]);
    }
    /* one start per chunk: start_all over 13 x 1 GiB (12.2 GiB per rank) hung as well (it merges the
     * requests for one server into one transfer; 3 x 1 GiB worked) */
    for (int i = 0; i < s->ncx; i++) PDCregion_transfer_start(s->cxfer[i]);
    s->cpending = 1;
    c->ckpt_done_rt = 0;
    if (c->async && c->ckpt_waiter) {
        s->cwaiter = pthread_create(&s->cthr, NULL, ckpt_waiter, c) == 0;
        if (!s->cwaiter) fprintf(stderr, "[gpu_dlio pdc] checkpoint waiter not started\n");
    }
    if (!c->async) pdc_ckpt_wait(c);
}

static int pdc_busy(dl_ctx *c, int slot)
{
    pdc_state *s = state(c);
    if (slot == 2) return s->cpending ? -1 : 0; /* unknown: no non-blocking status (see rwaiter) */
    if (!s->rpending[slot]) return 0;
    if (!s->rwaiter[slot]) return -1;
    return !__atomic_load_n(&s->rdone[slot], __ATOMIC_ACQUIRE);
}

static void pdc_close(dl_ctx *c)
{
    pdc_state *s = state(c);
    pdc_read_wait(c, 0);
    pdc_read_wait(c, 1);
    pdc_ckpt_wait(c);
    /* No final flush here: as in src/io_pdc.c, the servers write their cache to storage (and fsync it,
     * PDC_SERVER_FLUSH_FSYNC=1) when close_server shuts them down, and close_server's logged
     * "total close time" is PDC's final write time (close_server is the final flush (Noah, Dec 19)). */
    MPI_Barrier(c->comm);
    if (s->rec) PDCobj_close(s->rec);
    if (s->rec_prop) PDCprop_close(s->rec_prop);
    if (s->ckpt_prop) PDCprop_close(s->ckpt_prop);
    if (s->ckpt_cprop) PDCprop_close(s->ckpt_cprop);
    PDCcont_close(s->cont);
    PDCprop_close(s->cont_prop);
    PDCclose(s->pdc);
    free(s);
    c->priv = NULL;
}
#else
static int pdc_generate(dl_ctx *c, int nbatches, const uint64_t *row0, void *buf,
                        void (*fill)(const dl_ctx *, void *, uint64_t))
{
    (void)nbatches; (void)row0; (void)buf; (void)fill;
    if (c->rank == 0) fprintf(stderr, "[gpu_dlio pdc] built without PDC (-DHAVE_PDC)\n");
    return -1;
}
static int pdc_exists(dl_ctx *c) { (void)c; return 0; }
static int pdc_open(dl_ctx *c)
{
    if (c->rank == 0) fprintf(stderr, "[gpu_dlio pdc] built without PDC (-DHAVE_PDC)\n");
    return -1;
}
static void pdc_read_issue(dl_ctx *c, int slot, uint64_t row0, void *buf) { (void)c; (void)slot; (void)row0; (void)buf; }
static void pdc_read_wait(dl_ctx *c, int slot) { (void)c; (void)slot; }
static void pdc_ckpt_issue(dl_ctx *c, int idx, const void *buf) { (void)c; (void)idx; (void)buf; }
static void pdc_ckpt_wait(dl_ctx *c) { (void)c; }
static void pdc_close(dl_ctx *c) { (void)c; }
static int pdc_busy(dl_ctx *c, int slot) { (void)c; (void)slot; return 0; }
#endif

const dl_io dl_io_pdc = {"pdc", pdc_generate, pdc_exists, pdc_open, pdc_read_issue, pdc_read_wait,
                         pdc_ckpt_issue, pdc_ckpt_wait, pdc_close, pdc_busy};
