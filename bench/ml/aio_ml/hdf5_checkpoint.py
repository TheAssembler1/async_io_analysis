"""DLIO checkpoint plugin: every save_state() writes one HDF5 file (file-per-rank-per-state,
same layout as DLIO's PyTorch/DeepSpeed emulation: model_states-<r>, layer-<l>-model_states-<r>,
optim_states-<r>), one 1-D uint8 dataset per tensor (raw bytes, so bf16/fp16/fp32 all work).

Enable with   checkpoint.checkpoint_mechanism_classname: aio_ml.hdf5_checkpoint.HDF5Checkpointing

AIO_MODE=sync   H5Fcreate/H5Dcreate2/H5Dwrite/H5Fclose (+fsync) inside save_checkpoint.
AIO_MODE=async  all creates/writes go into one event set (closes after the wait) per checkpoint and
                save_checkpoint returns right after issuing them (like torch DCP
                async_save). The previous checkpoint's event set is waited for when the next
                checkpoint starts and at finalize; that wait is the visible I/O cost.
                fsync (checkpoint.fsync) is done after the wait.
Tensors are not modified between checkpoints in DLIO, so no snapshot copy is made here;
vol-async copies write buffers itself unless told not to (see EVALUATION.md, memory).
"""
import os
import time

import torch

from dlio_benchmark.checkpointing.pytorch_checkpointing import PyTorchCheckpointing, get_torch_datatype  # noqa: F401
from dlio_benchmark.checkpointing.base_checkpointing import BaseCheckpointing
from dlio_benchmark.utils.utility import DLIOMPI

from aio_ml import h5c, steplog


def _flatten(state, prefix=""):
    for k, v in state.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            yield from _flatten(v, key + ".")
        elif isinstance(v, torch.Tensor):
            yield key, v
        # non-tensor leaves (ints, strings) are ignored: negligible bytes


class HDF5Checkpointing(BaseCheckpointing):
    __instance = None

    @staticmethod
    def get_instance():
        if HDF5Checkpointing.__instance is None:
            HDF5Checkpointing.__instance = HDF5Checkpointing()
        return HDF5Checkpointing.__instance

    def __init__(self):
        self.h5 = h5c.get()
        self.use_async = os.environ.get("AIO_MODE", "sync") == "async" and self.h5.has_async
        self.es = None              # event set of the checkpoint in flight
        self.pending_paths = []     # files to fsync after the wait
        self.pending_fsync = False
        self.keepalive = []         # buffers/names referenced by in-flight ops
        self.spaces, self.dsets, self.fids = [], [], []
        super().__init__("h5")

    # tensor factory reused from the PyTorch emulation (same sizes, same RNG)
    def get_tensor_core(self, length, datatype="int8", randomize=True):
        return PyTorchCheckpointing.get_tensor_core(self, length, datatype, randomize)

    def set_madvise_mergeable(self, tensor):
        return PyTorchCheckpointing.set_madvise_mergeable(self, tensor)

    # --- write ------------------------------------------------------------------------
    def _wait_pending(self):
        if self.es is None:
            return
        t0 = time.perf_counter()
        self.h5.es_wait(self.es)
        self.h5.ESclose(self.es)
        if self.pending_fsync:
            for p in self.pending_paths:
                fd = os.open(p, os.O_RDONLY)
                os.fsync(fd)
                os.close(fd)
        for d in self.dsets:
            self.h5.Dclose(d)
        for f in self.fids:
            self.h5.Fclose(f)
        for sp in self.spaces:
            self.h5.Sclose(sp)
        self.dsets, self.fids = [], []
        steplog.add(io_wait_s=time.perf_counter() - t0)
        self.es, self.spaces, self.pending_paths, self.keepalive, self.pending_fsync = None, [], [], [], False

    def save_state(self, suffix, state, fsync=False):
        h, S = self.h5, h5c._SRC
        name = self.get_name(suffix)
        t0 = time.perf_counter()
        nbytes = 0
        if self.use_async:
            bname = name.encode()  # pointers handed to vol-async must outlive the ops
            self.keepalive.append(bname)
            f = h.ok(h.Fcreate_async(*S, bname, h5c.H5F_ACC_TRUNC, h5c.H5P_DEFAULT, h5c.H5P_DEFAULT, self.es),
                     "H5Fcreate_async")
            for key, t in _flatten(state):
                b = t.contiguous().view(torch.uint8).reshape(-1).numpy()
                sp = h.simple([b.size])
                bkey = key.encode()
                self.keepalive.append(bkey)
                d = h.ok(h.Dcreate_async(*S, f, bkey, h.T_UINT8, sp, h5c.H5P_DEFAULT, h5c.H5P_DEFAULT,
                                         h5c.H5P_DEFAULT, self.es), "H5Dcreate_async")
                h.ok(h.Dwrite_async(*S, d, h.T_UINT8, h5c.H5S_ALL, h5c.H5S_ALL, h5c.H5P_DEFAULT, b.ctypes.data, self.es),
                     "H5Dwrite_async")
                self.spaces.append(sp)      # closed after the wait, in case the VOL defers its copy
                self.dsets.append(d)        # H5Dclose/H5Fclose are synchronous, after the wait:
                self.keepalive.append(b)    # *_close_async with several files in flight crashes
                nbytes += b.size            # vol-async v1.9 (see hdf5_async_reader.py)
            self.fids.append(f)
            self.pending_paths.append(name)
            self.pending_fsync = self.pending_fsync or fsync
            steplog.add(io_issue_s=time.perf_counter() - t0, nbytes=nbytes)
        else:
            f = h.ok(h.Fcreate(name.encode(), h5c.H5F_ACC_TRUNC, h5c.H5P_DEFAULT, h5c.H5P_DEFAULT), "H5Fcreate")
            for key, t in _flatten(state):
                b = t.contiguous().view(torch.uint8).reshape(-1).numpy()
                sp = h.simple([b.size])
                d = h.ok(h.Dcreate2(f, key.encode(), h.T_UINT8, sp, h5c.H5P_DEFAULT, h5c.H5P_DEFAULT, h5c.H5P_DEFAULT),
                         "H5Dcreate2")
                h.ok(h.Dwrite(d, h.T_UINT8, h5c.H5S_ALL, h5c.H5S_ALL, h5c.H5P_DEFAULT, b.ctypes.data), "H5Dwrite")
                h.Dclose(d), h.Sclose(sp)
                nbytes += b.size
            h.Fclose(f)
            if fsync:
                fd = os.open(name, os.O_RDONLY)
                os.fsync(fd)
                os.close(fd)
            steplog.add(io_wait_s=time.perf_counter() - t0, nbytes=nbytes)

    def save_checkpoint(self, epoch, step_number):
        self._wait_pending()  # at most one checkpoint in flight
        if self.use_async:
            self.es = self.h5.ok(self.h5.EScreate(), "H5EScreate")
        super().save_checkpoint(epoch, step_number)

    # --- read (restart) -------------------------------------------------------------
    def load_state(self, suffix, state):
        h, S = self.h5, h5c._SRC
        name = self.get_name(suffix)
        t0 = time.perf_counter()
        es = h.ok(h.EScreate(), "H5EScreate") if self.use_async else None
        keep = [name.encode()]
        f = (h.Fopen_async(*S, keep[0], h5c.H5F_ACC_RDONLY, h5c.H5P_DEFAULT, es) if es
             else h.Fopen(name.encode(), h5c.H5F_ACC_RDONLY, h5c.H5P_DEFAULT))
        h.ok(f, "H5Fopen")
        bufs, dids, nbytes = [], [], 0
        for key, t in _flatten(state):
            b = torch.empty(t.numel() * t.element_size(), dtype=torch.uint8).numpy()
            if es:
                keep.append(key.encode())
                d = h.ok(h.Dopen_async(*S, f, keep[-1], h5c.H5P_DEFAULT, es), "H5Dopen_async")
                h.ok(h.Dread_async(*S, d, h.T_UINT8, h5c.H5S_ALL, h5c.H5S_ALL, h5c.H5P_DEFAULT, b.ctypes.data, es), "H5Dread_async")
                dids.append(d)
            else:
                d = h.ok(h.Dopen2(f, key.encode(), h5c.H5P_DEFAULT), "H5Dopen2")
                h.ok(h.Dread(d, h.T_UINT8, h5c.H5S_ALL, h5c.H5S_ALL, h5c.H5P_DEFAULT, b.ctypes.data), "H5Dread")
                h.Dclose(d)
            bufs.append(b)
            nbytes += b.size
        if es:
            h.es_wait(es)   # a restart cannot proceed before its data is in memory
            h.ESclose(es)
            for d in dids:
                h.Dclose(d)
            h.Fclose(f)
        else:
            h.Fclose(f)
        steplog.add(io_wait_s=time.perf_counter() - t0, nbytes=nbytes)

    def load_checkpoint(self, epoch, step_number):
        self._wait_pending()
        super().load_checkpoint(epoch, step_number)

    def finalize(self):
        self._wait_pending()
        super().finalize()
