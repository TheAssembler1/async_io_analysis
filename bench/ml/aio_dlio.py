#!/usr/bin/env python3
"""Entry point used by bench/ml/*/run.sh instead of the `dlio_benchmark` console script.

Adds, without patching DLIO's source:
  * per-step timing (bench/DESIGN.md steps.csv schema) via wrappers on DLIO's StatsCounter
    and framework.compute, reduced across ranks and written by rank 0;
  * a compute backend switch for the emulated accelerator time (AIO_ML_COMPUTE):
      sleep  DLIO default (time.sleep: no CPU/memory contention with I/O threads)
      spin   host busy-loop for the same wall time (1 core per rank; worst case for the
             async VOL background thread sharing the rank's cores)
      gpu    call `int aio_gpu_compute(double seconds)` from $AIO_ML_GPU_KERNEL_LIB
             (bench/gpu builds it: BabelStream-style kernels + timed H2D/D2H copies);
             return value ignored, H2D/D2H time reported via `double aio_gpu_last_datamove_s(void)`.
Hydra arguments are passed through unchanged, e.g.
  aio_dlio.py --config-dir bench/ml/configs workload=unet3d_hdf5_a100 ++workload.train.epochs=1
"""
import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from aio_ml import steplog  # noqa: E402


def _compute_backend():
    mode = os.environ.get("AIO_ML_COMPUTE", "sleep")
    if mode == "gpu":
        lib = ctypes.CDLL(os.environ["AIO_ML_GPU_KERNEL_LIB"])
        lib.aio_gpu_compute.argtypes, lib.aio_gpu_compute.restype = [ctypes.c_double], ctypes.c_int
        dm = getattr(lib, "aio_gpu_last_datamove_s", None)
        if dm is not None:
            dm.restype = ctypes.c_double

        def run(sec):
            lib.aio_gpu_compute(sec)
            if dm is not None:
                steplog.add(datamove_s=dm())
        return run
    if mode == "spin":
        def run(sec):
            end = time.perf_counter() + sec
            x = 0
            while time.perf_counter() < end:
                for i in range(2000):
                    x += i * i
        return run
    return None  # DLIO's own sleep


def _seconds(ct):
    if isinstance(ct, (int, float)):
        return float(ct)
    if isinstance(ct, dict) and "mean" in ct:
        return float(ct["mean"])
    return 0.0


def install_hooks():
    from dlio_benchmark.utils import statscounter
    from dlio_benchmark.framework import torch_framework

    SC = statscounter.StatsCounter
    orig_start_loading, orig_batch_loaded = SC.start_loading, SC.batch_loaded

    def start_loading(self, *a, **k):
        steplog.load_started()
        return orig_start_loading(self, *a, **k)

    def batch_loaded(self, epoch, step, block):
        steplog.load_finished()
        return orig_batch_loaded(self, epoch, step, block)

    SC.start_loading, SC.batch_loaded = start_loading, batch_loaded

    backend = _compute_backend()
    TF = torch_framework.TorchFramework
    orig_compute = TF.compute
    alone = os.environ.get("AIO_ML_COMPUTE_ALONE_S")

    def compute(self, batch, epoch_number, step, computation_time):
        sec = _seconds(computation_time)
        t0 = time.perf_counter()
        if backend is not None and sec > 0:
            backend(sec)
        else:
            orig_compute(self, batch, epoch_number, step, computation_time)
        dt = time.perf_counter() - t0
        steplog.compute_done(dt, float(alone) if alone else sec)

    TF.compute = compute


def main():
    from dlio_benchmark.utils.utility import DLIOMPI
    from dlio_benchmark import main as dlio_main

    install_hooks()
    DLIOMPI.get_instance().initialize()
    t0 = time.time()
    dlio_main.run_benchmark()
    wall = time.time() - t0
    from mpi4py import MPI
    comm = MPI.COMM_WORLD
    out, cfg = os.environ.get("AIO_OUTDIR"), os.environ.get("AIO_CONFIG_ID", "local")
    if out:
        extra = dict(config=cfg, workload=os.environ.get("AIO_ML_WORKLOAD", "?"), dm=os.environ.get("AIO_DM", "hdf5"),
                     mode=os.environ.get("AIO_MODE", "sync"), nodes=os.environ.get("AIO_NODES", "1"),
                     ppn=os.environ.get("AIO_PPN", str(comm.size)), ranks=comm.size,
                     compute_backend=os.environ.get("AIO_ML_COMPUTE", "sleep"), wall_s=f"{wall:.3f}")
        steplog.write(comm, os.path.join(out, f"{cfg}.steps.csv"), os.path.join(out, f"{cfg}.csv"), extra)
    DLIOMPI.get_instance().finalize()


if __name__ == "__main__":
    main()
