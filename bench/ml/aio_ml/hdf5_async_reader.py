"""DLIO reader plugin: HDF5 sample reads through the C API, optionally asynchronous.

Enable with   reader.reader_classname: aio_ml.hdf5_async_reader.HDF5AsyncReader
Files are the ones DLIO's own HDF5 generator writes: dataset 'records_0' of shape
(num_samples_per_file, d1, d2) uint8.

Modes (AIO_MODE):
  sync   H5Fopen/H5Dread/H5Fclose in read_index (what DLIO's h5py reader does).
  async  explicit async VOL: each sample gets an event set; on every read_index the reader
         keeps the next AIO_ML_PREFETCH samples of this rank's epoch order (the dict order
         of the global index map, which dlio_sampler follows) in flight with
         H5Fopen_async/H5Dopen_async/H5Dread_async (closes are synchronous, after the wait), then H5ESwait()s only
         for the sample being returned. The overlap of reads with the emulated compute is
         therefore done by the async VOL background thread, not by DataLoader workers:
         run with reader.read_threads: 0 (forking after Argobots starts is unsafe).

Buffer sizing without a blocking metadata call: for 1-sample files the buffer is
os.stat(file).st_size bytes (>= dataset bytes) and the read uses H5S_ALL; for packed files
the (uniform) shape is read once, synchronously, from the first file.
"""
import os
import time
from collections import OrderedDict

import numpy as np

from dlio_benchmark.reader.reader_handler import FormatReader

from aio_ml import h5c, steplog

_DEBUG = os.environ.get("AIO_ML_DEBUG") == "1"


class HDF5AsyncReader(FormatReader):
    def __init__(self, dataset_type, thread_index, epoch):
        super().__init__(dataset_type, thread_index)
        self.h5 = h5c.get()
        want_async = os.environ.get("AIO_MODE", "sync") == "async"
        self.use_async = want_async and self.h5.has_async
        if want_async and not self.h5.has_async and self._args.my_rank == 0:
            self.logger.warning(f"aio_ml: {self.h5.path} {self.h5.version} has no async API, reading synchronously")
        self.depth = int(os.environ.get("AIO_ML_PREFETCH", str(self.batch_size)))
        self.spf = int(self._args.num_samples_per_file)
        self.dset = b"records_0"
        self.order = list(self.global_index_map.keys()) if self.global_index_map else []
        self.pos = {g: i for i, g in enumerate(self.order)}
        self.inflight = OrderedDict()   # gidx -> (es, buf, fs, ms)
        self.files = OrderedDict()      # packed files kept open: name -> (fid, did)
        self.shape = None

    # DLIO abstract interface ----------------------------------------------------------
    def open(self, filename):
        return filename

    def close(self, filename):
        pass

    def get_sample(self, filename, sample_index):
        pass

    def next(self):
        for batch in super().next():
            yield batch

    def is_index_based(self):
        return True

    def is_iterator_based(self):
        return False

    # reads ----------------------------------------------------------------------------
    def _packed_shape(self, name):
        if self.shape is None:
            h = self.h5
            f = h.ok(h.Fopen(name.encode(), h5c.H5F_ACC_RDONLY, h5c.H5P_DEFAULT), "H5Fopen")
            d = h.ok(h.Dopen2(f, self.dset, h5c.H5P_DEFAULT), "H5Dopen2")
            self.shape = h.dims(d)
            h.Dclose(d), h.Fclose(f)
        return self.shape

    def _read_sync(self, name, row):
        h = self.h5
        f = h.ok(h.Fopen(name.encode(), h5c.H5F_ACC_RDONLY, h5c.H5P_DEFAULT), "H5Fopen")
        d = h.ok(h.Dopen2(f, self.dset, h5c.H5P_DEFAULT), "H5Dopen2")
        dims = h.dims(d)
        buf = np.empty(int(np.prod(dims[1:])), dtype=np.uint8)
        fs, ms = h.row_selection(dims, row)
        h.ok(h.Dread(d, h.T_UINT8, ms, fs, h5c.H5P_DEFAULT, buf.ctypes.data), "H5Dread")
        h.Sclose(fs), h.Sclose(ms), h.Dclose(d), h.Fclose(f)
        steplog.add(nbytes=buf.nbytes)
        return buf

    def _issue(self, gidx):
        h, S = self.h5, h5c._SRC
        name, row = self.global_index_map[gidx]
        bname = name.encode()  # must outlive the async ops: vol-async may keep the pointer
        t0 = time.perf_counter()
        es = h.ok(h.EScreate(), "H5EScreate")
        if self.spf == 1:
            buf = np.empty(os.stat(name).st_size, dtype=np.uint8)
            f = h.ok(h.Fopen_async(*S, bname, h5c.H5F_ACC_RDONLY, h5c.H5P_DEFAULT, es), "H5Fopen_async")
            d = h.ok(h.Dopen_async(*S, f, self.dset, h5c.H5P_DEFAULT, es), "H5Dopen_async")
            h.ok(h.Dread_async(*S, d, h.T_UINT8, h5c.H5S_ALL, h5c.H5S_ALL, h5c.H5P_DEFAULT, buf.ctypes.data, es),
                 "H5Dread_async")
            # Closes are done synchronously after the wait: H5Dclose_async/H5Fclose_async with
            # several files in flight crashes vol-async v1.9 (double free in
            # H5VL_async_free_obj; reproduced in the smoke test, see EVALUATION.md).
            fs = ms = None
            closes = (d, f)
        else:
            dims = self._packed_shape(name)
            if name not in self.files:
                f = h.ok(h.Fopen_async(*S, bname, h5c.H5F_ACC_RDONLY, h5c.H5P_DEFAULT, es), "H5Fopen_async")
                d = h.ok(h.Dopen_async(*S, f, self.dset, h5c.H5P_DEFAULT, es), "H5Dopen_async")
                self.files[name] = (f, d, bname)
                while len(self.files) > max(4, self.depth):
                    _, (of, od, _) = self.files.popitem(last=False)
                    h.Dclose(od), h.Fclose(of)  # sync, see above
            f, d, _ = self.files[name]
            buf = np.empty(int(np.prod(dims[1:])), dtype=np.uint8)
            fs, ms = h.row_selection(dims, row)
            closes = ()
            h.ok(h.Dread_async(*S, d, h.T_UINT8, ms, fs, h5c.H5P_DEFAULT, buf.ctypes.data, es), "H5Dread_async")
        self.inflight[gidx] = (es, buf, fs, ms, bname, closes)
        if _DEBUG:
            print(f"[aio_ml r{self._args.my_rank}] issue {gidx} {name} es={es}", flush=True)
        steplog.add_read_issue(time.perf_counter() - t0)

    def _wait(self, gidx):
        h = self.h5
        es, buf, fs, ms, _, closes = self.inflight.pop(gidx)
        if _DEBUG:
            print(f"[aio_ml r{self._args.my_rank}] wait {gidx} es={es}", flush=True)
        h.es_wait(es)
        h.ESclose(es)
        if closes:
            h.Dclose(closes[0]), h.Fclose(closes[1])
        if fs is not None:
            h.Sclose(fs), h.Sclose(ms)
        steplog.add(nbytes=buf.nbytes)  # 1-sample files: st_size, i.e. incl. ~2 KiB of metadata
        return buf

    def read_index(self, image_idx, step):
        self.step, self.image_idx = step, image_idx
        FormatReader.read_images += 1
        if self.use_async:
            if image_idx not in self.inflight:
                self._issue(image_idx)
            p = self.pos.get(image_idx)
            if p is not None:
                for j in range(p + 1, min(p + 1 + self.depth, len(self.order))):
                    g = self.order[j]
                    if g not in self.inflight:
                        self._issue(g)
            self._wait(image_idx)
        else:
            name, row = self.global_index_map[image_idx]
            self._read_sync(name, row)
        self.preprocess()
        return self._args.resized_image

    def finalize(self):
        h, S = self.h5, h5c._SRC
        for g in list(self.inflight):
            self._wait(g)
        for f, d, _ in self.files.values():
            h.Dclose(d), h.Fclose(f)
        self.files.clear()
