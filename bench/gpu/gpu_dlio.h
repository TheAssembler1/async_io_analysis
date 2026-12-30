/* gpu_dlio: GPU kernel + DLIO-style data loader + async checkpoint driver.
 * Shared declarations between the driver (gpu_dlio.c) and its data-manager
 * backends (dl_io_hdf5.c, dl_io_pdc.c). */
#ifndef GPU_DLIO_H
#define GPU_DLIO_H

#include <mpi.h>
#include <stddef.h>
#include <stdint.h>

double dl_now(void);
/* MPI_Info from AIO_ROMIO_HINTS="key=val,..." (same convention as aio_bench). */
MPI_Info dl_romio_hints(void);

typedef struct dl_ctx {
    MPI_Comm comm;
    int rank, nranks, ppn;
    int async;              /* 0 = blocking reads/writes, 1 = asynchronous */
    int durable;            /* checkpoint completes only when flushed (H5Fflush / PDC flush) */
    const char *dir;        /* dataset directory (--data-dir, default --dir) */
    const char *ckpt_dir;   /* checkpoint directory (--dir = AIO_DATADIR) */
    const char *name;       /* dataset name, e.g. "dlio_unet3d" */
    size_t sample_bytes;    /* bytes per sample (multiple of 4) */
    int batch;              /* samples per batch per rank */
    size_t batch_bytes;     /* sample_bytes * batch */
    uint64_t nsamples;      /* samples in the dataset */
    size_t ckpt_bytes;      /* checkpoint bytes per rank (multiple of 4) */
    int fpp;                /* HDF5 layout: 1 = one file per sample (DLIO num_samples_per_file=1),
                               0 = one shared file with all samples */
    void *priv;             /* backend state */
    /* gpu_ckpt (checkpoint-only driver): */
    int noread;             /* no dataset: open() only creates the checkpoint target */
    int ckpt_waiter;        /* PDC async: a helper thread waits for the checkpoint transfer and
                               stores its completion time in ckpt_done_rt (main thread makes no
                               PDC call until ckpt_wait joins it) */
    int ckpt_flush_at_wait; /* HDF5 async + durable: issue H5Fflush in ckpt_wait, after the queued
                               write completed (the async VOL runs H5Fflush_async as a blocking call
                               that waits for every queued operation, so flushing at issue makes the
                               checkpoint synchronous; src/io_hdf5.c does the same) */
    size_t ckpt_chunk_bytes; /* PDC: split each rank's checkpoint into transfers of at most this many
                               bytes (0 = one transfer). A single 12 GiB transfer segfaulted the clients. */
    volatile double ckpt_done_rt; /* CLOCK_REALTIME when the last checkpoint transfer completed
                               (PDC: transfer to the servers; HDF5: when ckpt_wait returned), 0 = unknown */
} dl_ctx;

/* Each backend implements a DLIO-style reader plus a checkpoint writer.
 * The dataset holds nsamples samples of sample_bytes; a batch is `batch`
 * consecutive samples starting at sample row0.  HDF5: one file per sample
 * with dataset "records_0" uint8 [1][sample_bytes] (DLIO's HDF5 generator
 * layout for num_samples_per_file=1), or (fpp=0) one shared file with
 * "records" uint8 [nsamples][sample_bytes].  PDC: one float object. */
typedef struct dl_io {
    const char *name;
    /* Create the dataset and write this rank's nbatches batches starting at
     * rows row0[i] (collective, blocking, untimed); fill() fills `buf` with
     * the content of the batch at a row. */
    int  (*generate)(dl_ctx *c, int nbatches, const uint64_t *row0, void *buf,
                     void (*fill)(const dl_ctx *c, void *buf, uint64_t row0));
    /* Return 1 if a dataset with matching shape already exists (reuse). */
    int  (*exists)(dl_ctx *c);
    /* Open the dataset for reading and create the checkpoint target. */
    int  (*open)(dl_ctx *c);
    /* Read one batch into buf; slot 0/1 selects the request (double buffer).
     * Blocking backends return when the data is in buf. */
    void (*read_issue)(dl_ctx *c, int slot, uint64_t row0, void *buf);
    void (*read_wait)(dl_ctx *c, int slot);
    /* Write checkpoint `idx` (ckpt_bytes per rank) from buf. */
    void (*ckpt_issue)(dl_ctx *c, int idx, const void *buf);
    void (*ckpt_wait)(dl_ctx *c);
    void (*close)(dl_ctx *c);
    /* Non-blocking: 1 if the read of `slot` (0/1) or, with slot 2, the
     * checkpoint is still in flight, 0 if done or nothing pending
     * (diagnostic for --sub-steps; may be NULL). */
    int  (*busy)(dl_ctx *c, int slot);
} dl_io;

extern const dl_io dl_io_hdf5, dl_io_pdc;

#endif
