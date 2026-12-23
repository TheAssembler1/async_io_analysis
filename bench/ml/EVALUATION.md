# ML workloads: what replaces "BERT (DLIO)" (evaluated 2026-12-18)

> **Status (Dec 18):** the deck, paper and run matrix use **MLPerf CosmoFlow (DLIO)** (training
> reads) and **MLPerf Llama 3 8B checkpoint (DLIO)**. `bench/ml/run.sh` maps those row names to
> `cosmoflow/run.sh` and `llama3_ckpt/run.sh`. UNet3D and RetinaNet below remain available as
> alternatives (`AIO_ML_WORKLOAD=unet3d|retinanet`) but are not in the matrix.

**Noah's concern is right: BERT is outdated.** MLPerf Storage dropped BERT after v0.5. v2.0
(Aug 2025) had UNet3D, ResNet-50 and CosmoFlow (A100/H100 emulation), plus new Llama 3
checkpointing (8B/70B/405B/1T). v3.0 (results 2026-09-01) kept UNet3D. It dropped ResNet-50
and CosmoFlow, added RetinaNet, and moved emulation to B200/MI355X. It also added S3 and
two non-DLIO workloads: VectorDB (Milvus/DiskANN) and KV-cache (Llama-3.1 8B/70B, `.npy` +
fsync). **No MLPerf Storage workload is "agentic"** (none in v2.0, v3.0 or the repo's main
branch; main also has Flux and DLRM configs). LBANN has no storage benchmark of its own.
DLIO is Argonne's. MLPerf Storage's reference code is DLIO, in a fork that mlcommons/storage
pins.

| Workload (MLPerf ver.) | I/O pattern | Read / write size | Accel. emulation | Use? |
|---|---|---|---|---|
| **UNet3D** (v2, v3) | shuffled whole-sample reads, bandwidth-bound | 7 x ~140 MiB per rank per step (~980 MiB) | A100 0.636 s, H100 0.323, B200 0.162 | **Yes**: large async prefetch reads; maps directly to HDF5 (1 dataset per file) |
| **Llama 3 ckpt 8B/70B/405B** (v2, v3) | file per rank, large sequential writes + fsync; restart reads | 105 GB (8 ranks) / 912 GB (64) / 5.29 TB (512) per ckpt; ~10-14 GB per rank | none (no compute in MLPerf); we add compute between ckpts | **Yes**: async checkpointing is today's main LLM-training I/O. 8/64/512 ranks = **2/16/128 nodes x 4 GPUs** exactly |
| RetinaNet (v3) | random small reads, IOPS-bound | 24 x 315 KiB per rank per step | B200 0.0476 s @24, MI355 0.0713 @36 | Optional: small-I/O contrast. Packed 256/file in HDF5, so it is no longer a metadata test |
| ResNet-50, CosmoFlow (v2 only) | TFRecord, small/medium reads | 114 KB / 2.7 MB samples | A100/H100 | No: dropped in v3; TF data loader |
| BERT (v0.5 only) | tiny 2.5 KB records | 48 x 2.5 KB per step | V100 | No: unrepresentative, read volume negligible |
| VectorDB, KV-cache (v3) | inference/serving; Milvus or `np.save`/`np.load` | 6 KiB vectors; 128-320 KiB/token objects | n/a | No: not DLIO, not training, no natural HDF5/PDC mapping |
| Flux, DLRM (main branch) | parquet | 2.1 MB / 761 B samples | B200/MI355 | Maybe later: not in v3.0 rules yet |

**Recommendation.** Replace "BERT (DLIO)" with two DLIO workloads that share one code path:
(1) **UNet3D-HDF5** (training reads, async prefetch) and (2) **Llama 3 checkpointing-HDF5**
(async checkpoint writes overlapping emulated training compute; 8B, 70B and 405B at their
MLPerf process counts). Pair both with the GPU kernel (`AIO_ML_COMPUTE=gpu`). Keep RetinaNet
as an optional small-I/O point. Sources:
[v2.0 results](https://mlcommons.org/2025/08/mlperf-storage-v2-0-results/),
[benchmark page / v3.0](https://mlcommons.org/benchmarks/storage/),
[v3.0 coverage](https://www.blocksandfiles.com/ai-ml/2026/09/01/mlperf-storage-benchmark-updated-for-modern-ai/5293617),
[NVIDIA v3.0 blog](https://docs.nvidia.com/aistore/blog/mlperf-storage-v3.md),
[LLNL ATS-6 MLPerf Storage](https://software.llnl.gov/benchmarks/81_mlpstor/mlpstor.html),
[SNIA SDC25](https://www.snia.org/sniadeveloper/session/19318), and the configs and
`Rules.md` in mlcommons/storage at tags `v2.0` and `v3.0`.

## How the I/O goes through HDF5 / async VOL
* DLIO supports `format: hdf5` natively (h5py generator and reader). h5py has **no**
  `H5Dread_async`/`H5Dwrite_async`/`H5ES*`. The async VOL's *implicit* mode makes only
  metadata asynchronous, not dataset I/O, so h5py + async VOL gives no data overlap.
* Chosen design: a small ctypes binding to libhdf5 (`aio_ml/h5c.py`) plus two DLIO plugins
  (no fork of DLIO needed):
  * `HDF5AsyncReader` (`reader.reader_classname`) keeps the next `AIO_ML_PREFETCH` samples
    of the rank's epoch order in flight. Each sample is `H5Fopen_async` / `H5Dopen_async` /
    `H5Dread_async` in its own event set, and only the sample being returned is
    `H5ESwait`ed. Requires `read_threads: 0`.
  * `HDF5Checkpointing` (`checkpoint_mechanism_classname`) writes one file per rank per
    state and one dataset per tensor (raw bytes). In async mode it issues everything into
    one event set and waits at the next checkpoint, like `torch.distributed.checkpoint`
    `async_save`.
* `aio_dlio.py` wraps DLIO. It writes `steps.csv` and the summary in the DESIGN schema, and
  swaps the compute emulation: `sleep` (DLIO; uses no CPU, so it cannot contend), `spin`,
  or `gpu` (`aio_gpu_compute(double)` from bench/gpu; the interface still has to be agreed).

## Deviations from MLPerf Storage rules (we do not submit, so this is OPEN-style)
HDF5 replaces npz/jpeg/`torch.save`. We use our own reader and checkpointer. `read_threads`
is 0 (the async VOL does the prefetch, not DataLoader workers). Dataset size is one epoch of
`AIO_STEPS` steps, not 5x host memory. Page-cache effects are limited by single-epoch
reads, but not eliminated. Checkpoints run interleaved with compute; MLPerf runs 10 writes
then 10 reads back to back. Non-MLPerf rank counts strong-scale the checkpoint. MI300A has
**no MLPerf emulation**: we assume MI300A ≈ H100 (dense BF16 ~980 vs 989 TFLOPS, HBM
5.3 vs 3.35 TB/s) and use the H100 UNet3D time, 0.323 s. RetinaNet A100/MI300A times are
the B200 time scaled by the UNet3D ratios (assumption).

## Smoke test (container: 4 cores, no GPU; 1 node, 2 ranks, 4 steps, local disk + page cache)
DLIO@6ab539d, torch 2.9.1 CPU, HDF5 1.14.6 + vol-async v1.9 (bench/deps). All runs go
through `run.sh` → `aio_launch`. UNet3D (2 MiB samples) read wait per step: sync
0.010-0.025 s, async 0.054-0.10 s. RetinaNet: sync 0.022-0.028 s, async 0.013-0.025 s.
Llama-smoke checkpoint (319 MB per rank): sync write 0.26-0.37 s; async issue 0.26-0.30 s
plus wait 0.11-0.29 s. Async is not yet a win here because vol-async copies the write
buffer at issue time (`ENABLE_WRITE_MEMCPY=ON`), and with cached files there is no device
latency to hide. These are mechanics checks, not results. Issues found:
1. **vol-async v1.9 crash**: `H5Dclose_async`/`H5Fclose_async` with several files in flight
   gives a double free in `H5VL_async_free_obj`. Reproduced standalone. Workaround: closes
   are synchronous, after the wait.
2. **`HDF5_ASYNC_EXE_DCLOSE=1`** (the sheet default) postpones execution to close and
   removes the overlap (read wait 2-3x higher). ML runs set it to 0.
3. One **intermittent hang** in async checkpoint restart-read (2 ranks, aio_bind, `shared`
   placement), seen in 1 of 9 runs and not reproduced since. Needs a stack trace if it recurs.
4. `pip install dlio_benchmark` fails: its metadata pulls in `nvidia-dali-cuda110`, which
   cannot be built here. torch 2.5.1 (DLIO's pin) has no cp313 wheel, and
   download.pytorch.org is blocked in this container. Fixed with `install.sh`: `--no-deps`,
   torch 2.9.1, and mpi4py/h5py built from source.

## Open questions for Noah
1. Is UNet3D + Llama-ckpt (+ optional RetinaNet) acceptable, or do you want an
   inference-side workload (KV-cache) despite it not being DLIO/HDF5-shaped?
2. Lustre budget: UNet3D at 128 nodes x 4 x 7 x 20 steps is 71,680 files ≈ 9.6 TiB
   (MI300A: about 1.5 TiB/s of demand). Use fewer steps, smaller samples
   (`AIO_ML_RECORD_BYTES`), or a shared dataset generated once?
3. Compute between checkpoints: derive it from `AIO_RATIO` x the sync-HDF5 baseline (as now),
   or use realistic Llama step times (e.g. checkpoint every N steps of ~X s)?
4. Host memory: vol-async's buffer copy doubles checkpoint memory (70B: ~28 GB per rank,
   which fits on the A100 nodes' 256 GB). On MI300A this copy lives in the 512 GB of HBM
   that the "GPU" also uses. Cap it (`HDF5_ASYNC_MAX_MEM_MB`) or build vol-async without
   memcpy?
5. MI300A compute assumption (≈ H100): accept it, or calibrate on 1 APU with the MLPerf
   Training UNet3D reference?
