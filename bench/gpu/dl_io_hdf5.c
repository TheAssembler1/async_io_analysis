/* HDF5 backend for gpu_dlio.
 *
 * Dataset, default (fpp=1, DLIO's HDF5 layout for num_samples_per_file=1,
 * as in MLPerf Storage unet3d): <dir>/<name>/img_<i>_of_<n>.h5, each with
 * dataset "records_0" uint8 [1][sample_bytes], opened by one process with
 * the default (sec2) driver like DLIO's h5py reader.  A batch read is, per
 * sample, H5Fopen_async/H5Dopen_async/H5Dread_async into the batch's event
 * set; the handles are closed after the batch was waited for, as in bench/ml's
 * HDF5AsyncReader: with *_close_async and several files in flight vol-async
 * v1.9 crashes, and reads failed on 2 Perlmutter nodes.
 * Shared layout (fpp=0): <dir>/<name>.h5, dataset "records" uint8
 * [nsamples][sample_bytes] (contiguous), MPI-IO VFD, one independent
 * H5Dread_async per batch.
 * Reads use one event set per buffer slot so a prefetch can be waited on
 * separately from checkpoints.
 *
 * Checkpoints: <ckpt_dir>/<name>_ckpt.h5, one dataset "ckptNNN" float
 * [nranks * ckpt_bytes/4] per checkpoint, collective H5Dwrite_async (the
 * aio_bench src/io_hdf5.c convention) and H5Fflush when durable.
 *
 * As in src/io_hdf5.c, both modes use the *_async API; with the native VOL
 * they complete synchronously, with the async VOL connector
 * (HDF5_VOL_CONNECTOR="async under_vol=0;under_info={}") they run in its
 * Argobots background thread.  Built against HDF5 < 1.13 (no *_async API)
 * the calls fall back to their synchronous versions. */
#include "gpu_dlio.h"
#include <hdf5.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

#if !H5_VERSION_GE(1, 13, 0)
#define H5ES_NONE 0
#define H5ES_WAIT_FOREVER 0
#define H5EScreate() ((hid_t)0)
#define H5ESclose(es) ((void)(es))
#define H5ESwait(es, t, n, f) (*(n) = 0, *(f) = 0, 0)
#define H5Fcreate_async(n, fl, cp, ap, es) H5Fcreate(n, fl, cp, ap)
#define H5Fopen_async(n, fl, ap, es) H5Fopen(n, fl, ap)
#define H5Fclose_async(f, es) H5Fclose(f)
#define H5Fflush_async(f, sc, es) H5Fflush(f, sc)
#define H5Dcreate_async(l, n, t, s, lc, dc, da, es) H5Dcreate2(l, n, t, s, lc, dc, da)
#define H5Dopen_async(l, n, da, es) H5Dopen2(l, n, da)
#define H5Dclose_async(d, es) H5Dclose(d)
#define H5Dwrite_async(d, mt, ms, fs, x, b, es) H5Dwrite(d, mt, ms, fs, x, b)
#define H5Dread_async(d, mt, ms, fs, x, b, es) H5Dread(d, mt, ms, fs, x, b)
#endif

typedef struct {
    hid_t fapl, dxpl_coll, dxpl_ind, fapl_sample;
    hid_t fapl_gen, fapl_sample_gen;   /* native VOL: dataset generation */
    hid_t dfile, dset, dspace;   /* dataset (read) */
    hid_t cfile;                 /* checkpoint file */
    hid_t es_read[2], es_ckpt;
    hid_t *open[2];              /* fpp: file, dataset of each sample in flight */
    int nopen[2];
    int ckpt_dirty;              /* ckpt_flush_at_wait: a durable checkpoint awaits its flush */
} h5_state;

static void es_wait(dl_ctx *c, hid_t es, const char *what)
{
    size_t ninprog = 0;
    hbool_t failed = 0;
    if (H5ESwait(es, H5ES_WAIT_FOREVER, &ninprog, &failed) < 0 || failed) {
        fprintf(stderr, "[gpu_dlio hdf5] rank %d: %s failed\n", c->rank, what);
#if H5_VERSION_GE(1, 13, 0)
        H5ES_err_info_t e;
        size_t n = 0;
        if (H5ESget_err_info(es, 1, &e, &n) >= 0 && n > 0) {
            fprintf(stderr, "[gpu_dlio hdf5] rank %d: first failed call: %s(%s)\n", c->rank,
                    e.api_name ? e.api_name : "?", e.api_args ? e.api_args : "");
            H5Eprint2(e.err_stack_id, stderr);
        }
#endif
        MPI_Abort(c->comm, 4);
    }
}

static h5_state *state(dl_ctx *c)
{
    if (!c->priv) {
        h5_state *s = calloc(1, sizeof *s);
        s->fapl = H5Pcreate(H5P_FILE_ACCESS);
        H5Pset_fapl_mpio(s->fapl, c->comm, dl_romio_hints());
        H5Pset_coll_metadata_write(s->fapl, 1);
        s->dxpl_coll = H5Pcreate(H5P_DATASET_XFER);
        H5Pset_dxpl_mpio(s->dxpl_coll, H5FD_MPIO_COLLECTIVE);
        s->dxpl_ind = H5Pcreate(H5P_DATASET_XFER);
        H5Pset_dxpl_mpio(s->dxpl_ind, H5FD_MPIO_INDEPENDENT);
        s->fapl_sample = H5Pcreate(H5P_FILE_ACCESS); /* default driver (sec2) */
        /* Generation is untimed and always uses the native VOL: with the async
         * VOL, the collective create/write sequence below hung intermittently
         * (2-rank Open MPI test, vol-async v1.9, 64 MiB rows). */
        s->fapl_gen = H5Pcopy(s->fapl);
        s->fapl_sample_gen = H5Pcopy(s->fapl_sample);
#if H5_VERSION_GE(1, 12, 0)
        H5Pset_vol(s->fapl_gen, H5VL_NATIVE, NULL);
        H5Pset_vol(s->fapl_sample_gen, H5VL_NATIVE, NULL);
#endif
        s->es_read[0] = H5EScreate();
        s->es_read[1] = H5EScreate();
        s->es_ckpt = H5EScreate();
        s->dfile = s->dset = s->dspace = s->cfile = -1;
        c->priv = s;
    }
    return c->priv;
}

static void path(const dl_ctx *c, const char *suffix, char *out, size_t n)
{
    snprintf(out, n, "%s/%s%s.h5", *suffix ? c->ckpt_dir : c->dir, c->name, suffix);
}

/* DLIO file naming: img_<i>_of_<n> (1-based i). */
static void sample_path(const dl_ctx *c, uint64_t i, char *out, size_t n)
{
    snprintf(out, n, "%s/%s/img_%llu_of_%llu.h5", c->dir, c->name, (unsigned long long)i + 1,
             (unsigned long long)c->nsamples);
}

static int fpp_generate(dl_ctx *c, int nbatches, const uint64_t *row0, void *buf,
                        void (*fill)(const dl_ctx *, void *, uint64_t))
{
    h5_state *s = state(c);
    char p[4096];
    snprintf(p, sizeof p, "%s/%s", c->dir, c->name);
    if (c->rank == 0) mkdir(p, 0755);
    MPI_Barrier(c->comm);
    hsize_t dims[2] = {1, c->sample_bytes};
    hid_t es = s->es_ckpt;
    for (int i = 0; i < nbatches; i++) {
        fill(c, buf, row0[i]);
        for (int k = 0; k < c->batch; k++) {
            sample_path(c, row0[i] + k, p, sizeof p);
            hid_t f = H5Fcreate_async(p, H5F_ACC_TRUNC, H5P_DEFAULT, s->fapl_sample_gen, es);
            hid_t sp = H5Screate_simple(2, dims, NULL);
            hid_t d = H5Dcreate_async(f, "records_0", H5T_NATIVE_UINT8, sp, H5P_DEFAULT, H5P_DEFAULT,
                                      H5P_DEFAULT, es);
            H5Dwrite_async(d, H5T_NATIVE_UINT8, H5S_ALL, H5S_ALL, H5P_DEFAULT,
                           (const char *)buf + (size_t)k * c->sample_bytes, es);
            H5Dclose_async(d, es);
            H5Fclose_async(f, es);
            H5Sclose(sp);
            es_wait(c, es, "sample file generation");
        }
    }
    return 0;
}

static int h5_generate(dl_ctx *c, int nbatches, const uint64_t *row0, void *buf,
                       void (*fill)(const dl_ctx *, void *, uint64_t))
{
    /* Explicit *_async calls, each waited for: the fill buffer is reused, and
     * the async VOL's implicit mode would not guarantee that it was consumed. */
    if (c->fpp) return fpp_generate(c, nbatches, row0, buf, fill);
    h5_state *s = state(c);
    char p[4096];
    path(c, "", p, sizeof p);
    hid_t es = s->es_ckpt;
    hid_t f = H5Fcreate_async(p, H5F_ACC_TRUNC, H5P_DEFAULT, s->fapl_gen, es);
    hsize_t dims[2] = {c->nsamples, c->sample_bytes};
    hid_t fspace = H5Screate_simple(2, dims, NULL);
    hid_t dcpl = H5Pcreate(H5P_DATASET_CREATE);
    H5Pset_alloc_time(dcpl, H5D_ALLOC_TIME_EARLY);
    H5Pset_fill_time(dcpl, H5D_FILL_TIME_NEVER);
    hid_t d = H5Dcreate_async(f, "records", H5T_NATIVE_UINT8, fspace, H5P_DEFAULT, dcpl, H5P_DEFAULT, es);
    es_wait(c, es, "create dataset");
    if (f < 0 || d < 0) return -1;
    hsize_t cnt[2] = {(hsize_t)c->batch, c->sample_bytes};
    hid_t mspace = H5Screate_simple(2, cnt, NULL);
    for (int i = 0; i < nbatches; i++) {
        hsize_t start[2] = {row0[i], 0};
        fill(c, buf, row0[i]);
        H5Sselect_hyperslab(fspace, H5S_SELECT_SET, start, NULL, cnt, NULL);
        H5Dwrite_async(d, H5T_NATIVE_UINT8, mspace, fspace, s->dxpl_coll, buf, es);
        es_wait(c, es, "dataset generation write");
    }
    H5Sclose(mspace);
    H5Pclose(dcpl);
    H5Sclose(fspace);
    H5Dclose_async(d, es);
    H5Fflush_async(f, H5F_SCOPE_GLOBAL, es);
    H5Fclose_async(f, es);
    es_wait(c, es, "dataset generation close");
    return 0;
}

static int h5_exists(dl_ctx *c)
{
    h5_state *s = state(c);
    int ok = 0;
    if (c->rank == 0 && c->fpp) {
        /* name encodes the shape; check the first and last sample files */
        char p[4096];
        struct stat st;
        sample_path(c, 0, p, sizeof p);
        ok = stat(p, &st) == 0 && (uint64_t)st.st_size >= c->sample_bytes;
        sample_path(c, c->nsamples - 1, p, sizeof p);
        ok = ok && stat(p, &st) == 0 && (uint64_t)st.st_size >= c->sample_bytes;
    } else if (c->rank == 0) {
        char p[4096];
        struct stat st;
        path(c, "", p, sizeof p);
        if (stat(p, &st) == 0) {
            hid_t f = H5Fopen(p, H5F_ACC_RDONLY, s->fapl_sample_gen);
            if (f >= 0) {
                hid_t d = H5Dopen2(f, "records", H5P_DEFAULT);
                if (d >= 0) {
                    hid_t sp = H5Dget_space(d);
                    hsize_t dims[2] = {0, 0};
                    ok = H5Sget_simple_extent_ndims(sp) == 2 && H5Sget_simple_extent_dims(sp, dims, NULL) == 2 &&
                         dims[0] >= c->nsamples && dims[1] == c->sample_bytes;
                    H5Sclose(sp);
                    H5Dclose(d);
                }
                H5Fclose(f);
            }
        }
    }
    MPI_Bcast(&ok, 1, MPI_INT, 0, c->comm);
    return ok;
}

static int h5_open(dl_ctx *c)
{
    h5_state *s = state(c);
    char p[4096];
    if (!c->fpp) {
        path(c, "", p, sizeof p);
        s->dfile = H5Fopen_async(p, H5F_ACC_RDONLY, s->fapl, s->es_read[0]);
        s->dset = H5Dopen_async(s->dfile, "records", H5P_DEFAULT, s->es_read[0]);
        es_wait(c, s->es_read[0], "open dataset");
        if (s->dfile < 0 || s->dset < 0) return -1;
        s->dspace = H5Dget_space(s->dset);
    }
    path(c, "_ckpt", p, sizeof p);
    s->cfile = H5Fcreate_async(p, H5F_ACC_TRUNC, H5P_DEFAULT, s->fapl, s->es_ckpt);
    es_wait(c, s->es_ckpt, "create checkpoint file");
    if (s->cfile < 0) return -1;
    if (c->rank == 0) {
        char vol[64] = "";
        H5VLget_connector_name(s->cfile, vol, sizeof vol);
        fprintf(stderr, "[gpu_dlio hdf5] VOL connector: %s (async=%d)\n", vol, c->async);
        if (c->async && strcmp(vol, "async")) fprintf(stderr, "[gpu_dlio hdf5] WARNING: async VOL not active\n");
    }
    return 0;
}

static void h5_read_wait(dl_ctx *c, int slot)
{
    h5_state *s = state(c);
    es_wait(c, s->es_read[slot], "read");
    for (int k = 0; k < s->nopen[slot]; k++) {
        H5Dclose(s->open[slot][2 * k + 1]);
        H5Fclose(s->open[slot][2 * k]);
    }
    s->nopen[slot] = 0;
}

static void h5_read_issue(dl_ctx *c, int slot, uint64_t row0, void *buf)
{
    h5_state *s = state(c);
    if (c->fpp) {
        char p[4096];
        if (!s->open[slot]) s->open[slot] = malloc(2 * (size_t)c->batch * sizeof(hid_t));
        for (int k = 0; k < c->batch; k++) {
            sample_path(c, row0 + k, p, sizeof p);
            hid_t f = H5Fopen_async(p, H5F_ACC_RDONLY, s->fapl_sample, s->es_read[slot]);
            hid_t d = H5Dopen_async(f, "records_0", H5P_DEFAULT, s->es_read[slot]);
            if (H5Dread_async(d, H5T_NATIVE_UINT8, H5S_ALL, H5S_ALL, H5P_DEFAULT,
                              (char *)buf + (size_t)k * c->sample_bytes, s->es_read[slot]) < 0) {
                fprintf(stderr, "[gpu_dlio hdf5] rank %d: H5Dread_async %s failed\n", c->rank, p);
                MPI_Abort(c->comm, 4);
            }
            s->open[slot][2 * k] = f;
            s->open[slot][2 * k + 1] = d;
            s->nopen[slot] = k + 1;
        }
        if (!c->async) h5_read_wait(c, slot);
        return;
    }
    hsize_t start[2] = {row0, 0}, cnt[2] = {(hsize_t)c->batch, c->sample_bytes};
    hid_t fspace = H5Scopy(s->dspace);
    hid_t mspace = H5Screate_simple(2, cnt, NULL);
    H5Sselect_hyperslab(fspace, H5S_SELECT_SET, start, NULL, cnt, NULL);
    if (H5Dread_async(s->dset, H5T_NATIVE_UINT8, mspace, fspace, s->dxpl_ind, buf, s->es_read[slot]) < 0) {
        fprintf(stderr, "[gpu_dlio hdf5] rank %d: H5Dread_async failed\n", c->rank);
        MPI_Abort(c->comm, 4);
    }
    H5Sclose(mspace);
    H5Sclose(fspace);
    if (!c->async) es_wait(c, s->es_read[slot], "read");
}

static void h5_ckpt_wait(dl_ctx *c)
{
    struct timespec t;
    h5_state *s = state(c);
    es_wait(c, s->es_ckpt, "checkpoint");
    if (s->ckpt_dirty) {
        H5Fflush_async(s->cfile, H5F_SCOPE_LOCAL, s->es_ckpt);
        es_wait(c, s->es_ckpt, "checkpoint flush");
        s->ckpt_dirty = 0;
    }
    clock_gettime(CLOCK_REALTIME, &t);
    c->ckpt_done_rt = t.tv_sec + 1e-9 * t.tv_nsec;
}

static int h5_busy(dl_ctx *c, int slot)
{
    h5_state *s = state(c);
    size_t ninprog = 0;
    hbool_t failed = 0;
    if (!c->async) return 0;
    if (H5ESwait(slot < 2 ? s->es_read[slot] : s->es_ckpt, 0, &ninprog, &failed) < 0) return -1;
    return ninprog > 0;
}

static void h5_ckpt_issue(dl_ctx *c, int idx, const void *buf)
{
    h5_state *s = state(c);
    char name[32];
    hsize_t n = c->ckpt_bytes / sizeof(float), dims = n * c->nranks, start = n * c->rank;
    snprintf(name, sizeof name, "ckpt%03d", idx);
    hid_t fspace = H5Screate_simple(1, &dims, NULL);
    hid_t mspace = H5Screate_simple(1, &n, NULL);
    hid_t d = H5Dcreate_async(s->cfile, name, H5T_NATIVE_FLOAT, fspace, H5P_DEFAULT, H5P_DEFAULT,
                              H5P_DEFAULT, s->es_ckpt);
    H5Sselect_hyperslab(fspace, H5S_SELECT_SET, &start, NULL, &n, NULL);
    H5Dwrite_async(d, H5T_NATIVE_FLOAT, mspace, fspace, s->dxpl_coll, buf, s->es_ckpt);
    H5Dclose_async(d, s->es_ckpt);
    if (c->durable && c->async && c->ckpt_flush_at_wait) s->ckpt_dirty = 1;
    else if (c->durable) H5Fflush_async(s->cfile, H5F_SCOPE_LOCAL, s->es_ckpt);
    H5Sclose(mspace);
    H5Sclose(fspace);
    if (!c->async) h5_ckpt_wait(c);
}

static void h5_close(dl_ctx *c)
{
    h5_state *s = state(c);
    h5_read_wait(c, 0);
    h5_read_wait(c, 1);
    h5_ckpt_wait(c);
    if (s->dspace >= 0) H5Sclose(s->dspace);
    if (s->dset >= 0) H5Dclose_async(s->dset, s->es_read[0]);
    if (s->dfile >= 0) H5Fclose_async(s->dfile, s->es_read[0]);
    if (s->cfile >= 0) H5Fclose_async(s->cfile, s->es_ckpt);
    h5_read_wait(c, 0);
    h5_ckpt_wait(c);
    H5ESclose(s->es_read[0]);
    H5ESclose(s->es_read[1]);
    H5ESclose(s->es_ckpt);
    H5Pclose(s->dxpl_coll);
    H5Pclose(s->dxpl_ind);
    H5Pclose(s->fapl);
    H5Pclose(s->fapl_sample);
    H5Pclose(s->fapl_gen);
    H5Pclose(s->fapl_sample_gen);
    free(s->open[0]);
    free(s->open[1]);
    free(s);
    c->priv = NULL;
}

const dl_io dl_io_hdf5 = {"hdf5", h5_generate, h5_exists, h5_open, h5_read_issue, h5_read_wait,
                          h5_ckpt_issue, h5_ckpt_wait, h5_close, h5_busy};
