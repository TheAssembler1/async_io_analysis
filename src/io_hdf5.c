/* HDF5 backend (parallel HDF5, MPI-IO VFD), h5bench VPIC-IO / BD-CATS-IO
 * layout: one shared file <dir>/<fname>.h5; step s is the group
 * "Timestep_<s>" holding one 1-D dataset per variable (global extent
 * n*nranks, rank r owns [n*r, n*(r+1)), contiguous layout).
 * Every call uses the *_async API with an event set (one for writes, one
 * for reads): under the native VOL the calls complete synchronously; with
 * the async VOL connector (HDF5_VOL_CONNECTOR="async under_vol=0;under_info={}",
 * set by aio_launch for AIO_DM=hdf5 AIO_MODE=async) they are queued and run
 * by its Argobots background thread.  Durable writes end each step with
 * H5Fflush (MPI_File_sync).  The async VOL executes H5Fflush_async as a
 * blocking call (it waits for every queued operation), so in async mode the
 * flush is issued in write_wait, after the step's queued writes completed:
 * the step is durable when write_wait returns, as in sync mode.  Reads build the file selection locally so
 * that no call needs the result of an earlier queued H5Dopen.
 *   AIO_HDF5_INDEP=1  independent raw-data I/O and metadata writes. */
#include "aio_bench.h"
#include <hdf5.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    hid_t file, fapl, dxpl, esw, esr;
    int dirty; /* async: a durable step awaits its flush */
    int avol;  /* the async VOL connector is active */
} hdf5_state;

/* Event-set statistics (io_stats): count = events not yet retired by a wait. */
static double es_count(hid_t es)
{
    size_t n = 0;
    return H5ESget_count(es, &n) < 0 ? NAN : (double)n;
}

static hid_t h5type(vtype_t t)
{
    return t == V_FLOAT ? H5T_NATIVE_FLOAT : t == V_INT ? H5T_NATIVE_INT : H5T_NATIVE_DOUBLE;
}

static int hdf5_open(io_ctx *c, int how)
{
    hdf5_state *s = calloc(1, sizeof *s);
    char path[4096];
    snprintf(path, sizeof path, "%s/%s.h5", c->dir, c->fname);
    s->esw = H5EScreate();
    s->esr = H5EScreate();
    s->fapl = H5Pcreate(H5P_FILE_ACCESS);
    H5Pset_fapl_mpio(s->fapl, c->comm, romio_hints());
    int indep = getenv("AIO_HDF5_INDEP") && atoi(getenv("AIO_HDF5_INDEP"));
    H5Pset_coll_metadata_write(s->fapl, !indep);
    H5Pset_all_coll_metadata_ops(s->fapl, !indep);
    s->dxpl = H5Pcreate(H5P_DATASET_XFER);
    H5Pset_dxpl_mpio(s->dxpl, indep ? H5FD_MPIO_INDEPENDENT : H5FD_MPIO_COLLECTIVE);
    if (how == IO_READ)
        s->file = H5Fopen_async(path, H5F_ACC_RDONLY, s->fapl, s->esr);
    else
        s->file = H5Fcreate_async(path, H5F_ACC_TRUNC, H5P_DEFAULT, s->fapl, s->esw);
    if (s->file < 0) return -1;
    c->priv = s;
    {
        char vname[64] = "";
        H5VLget_connector_name(s->file, vname, sizeof vname);
        s->avol = !strcmp(vname, "async");
    }
    if (c->rank == 0) {
        char name[64] = "";
        H5VLget_connector_name(s->file, name, sizeof name);
        fprintf(stderr, "[hdf5] %s %s VOL connector: %s (async=%d)\n", how == IO_READ ? "open" : "create",
                path, name, c->async);
        if (c->async && strcmp(name, "async")) fprintf(stderr, "[hdf5] WARNING: async VOL not active\n");
        if (!c->async && !strcmp(name, "async"))
            fprintf(stderr, "[hdf5] WARNING: async VOL active in sync mode\n");
    }
    return 0;
}

static void eswait(io_ctx *c, hid_t es)
{
    size_t ninprog;
    hbool_t failed;
    H5ESwait(es, H5ES_WAIT_FOREVER, &ninprog, &failed);
    if (failed) { fprintf(stderr, "[hdf5] async operation failed\n"); MPI_Abort(c->comm, 4); }
}

static void hdf5_write_wait(io_ctx *c)
{
    hdf5_state *s = c->priv;
    eswait(c, s->esw);
    if (s->dirty) {
        H5Fflush_async(s->file, H5F_SCOPE_LOCAL, s->esw);
        eswait(c, s->esw);
        s->dirty = 0;
    }
}
static void hdf5_read_wait(io_ctx *c) { eswait(c, ((hdf5_state *)c->priv)->esr); }

static void selection(io_ctx *c, hid_t *fspace, hid_t *mspace)
{
    hsize_t n = c->n, dims = n * c->nranks, start = n * c->rank;
    *fspace = H5Screate_simple(1, &dims, NULL);
    *mspace = H5Screate_simple(1, &n, NULL);
    H5Sselect_hyperslab(*fspace, H5S_SELECT_SET, &start, NULL, &n, NULL);
}

static void hdf5_write_issue(io_ctx *c, int step, void *const *bufs)
{
    hdf5_state *s = c->priv;
    char name[64];
    hid_t fspace, mspace;
    snprintf(name, sizeof name, "Timestep_%d", step);
    io_stat_add(&c->st.pending_at_issue, es_count(s->esw));
    selection(c, &fspace, &mspace);
    hid_t grp = H5Gcreate_async(s->file, name, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT, s->esw);
    for (int v = 0; v < c->nvars; v++) {
        hid_t t = h5type(c->vars[v].type);
        hid_t dset = H5Dcreate_async(grp, c->vars[v].name, t, fspace, H5P_DEFAULT, H5P_DEFAULT,
                                     H5P_DEFAULT, s->esw);
        H5Dwrite_async(dset, t, mspace, fspace, s->dxpl, bufs[v], s->esw);
        H5Dclose_async(dset, s->esw);
    }
    H5Gclose_async(grp, s->esw);
    if (c->durable && !c->async) H5Fflush_async(s->file, H5F_SCOPE_LOCAL, s->esw);
    s->dirty = c->durable && c->async;
    H5Sclose(mspace);
    H5Sclose(fspace);
    io_stat_add(&c->st.queued_ops, es_count(s->esw));
    /* vol-async built with ENABLE_WRITE_MEMCPY=ON (bench/deps/build_deps.sh)
     * copies every H5Dwrite_async buffer in the calling thread at issue. */
    io_stat_add(&c->st.memcpy_bytes, s->avol ? (double)step_bytes(c) : 0);
    if (!c->async) hdf5_write_wait(c);
}

static void hdf5_read_issue(io_ctx *c, int step, void *const *bufs)
{
    hdf5_state *s = c->priv;
    char name[128];
    hid_t fspace, mspace;
    io_stat_add(&c->st.pending_at_issue, es_count(s->esr));
    selection(c, &fspace, &mspace);
    for (int v = 0; v < c->nvars; v++) {
        hid_t t = h5type(c->vars[v].type);
        snprintf(name, sizeof name, "Timestep_%d/%s", step, c->vars[v].name);
        hid_t dset = H5Dopen_async(s->file, name, H5P_DEFAULT, s->esr);
        H5Dread_async(dset, t, mspace, fspace, s->dxpl, bufs[v], s->esr);
        H5Dclose_async(dset, s->esr);
    }
    H5Sclose(mspace);
    H5Sclose(fspace);
    io_stat_add(&c->st.queued_ops, es_count(s->esr));
    io_stat_add(&c->st.memcpy_bytes, 0); /* reads land in the user buffer */
    if (!c->async) hdf5_read_wait(c);
}

static void hdf5_close(io_ctx *c)
{
    hdf5_state *s = c->priv;
    hdf5_write_wait(c);
    hdf5_read_wait(c);
    H5Fclose_async(s->file, s->esw);
    hdf5_write_wait(c);
    H5ESclose(s->esw);
    H5ESclose(s->esr);
    H5Pclose(s->dxpl);
    H5Pclose(s->fapl);
    free(s);
    c->priv = NULL;
}

const io_backend io_hdf5 = {"hdf5", hdf5_open, hdf5_write_issue, hdf5_write_wait,
                            hdf5_read_issue, hdf5_read_wait, hdf5_close, NULL, NULL};
