# Pageable vs pinned D2H copy during HDF5 async writes (GPU DGEMM + VPIC-IO)

Approved by Noah on Dec 30 (23:51Z, "yes" to the 1-node pinned-memory test, about 0.6 GPU node-h). Job 64240350,
1 Perlmutter GPU node, 24.9 min, 0.41 GPU node-h on m1248_g. All 18 runs rc 0.

**Question:** in the 8-node GPU DGEMM runs (`../slp`, GD-T1-0008/0014) the D2H copy of the kernel output took about
2.1x as long during HDF5 async writes on a shared core. aio_bench copies the output (cudaMemcpyAsync) straight into
the I/O buffer, which is pageable `posix_memalign` memory, so the CUDA driver stages the copy through a pinned buffer
with the CPU. Is the slowdown that CPU work competing with the vol-async thread?

**Setup:** GPU DGEMM + VPIC-IO, HDF5, 0.5:1, 1024 MiB per rank, 4 ranks (one per A100), 10 steps, 1 node.
Pageable (default) vs pinned (`AIO_GPU_PINNED=1`, commit eabcbaaa: the three I/O buffer sets are page-locked with
cudaHostRegister after kernel setup), each with HDF5 sync, async on a shared core and async on a reserved core.
3 repeats, interleaved; one calibration shared by all runs. Binary built from the current branch in `build-pin`.
Steady steps 2-9; D2H = `datamove_s` (max over ranks per step). Run-queue wait = main thread's schedstat wait from the
sampler over the timed loop, per step, mean over ranks. `pin.py runs` reproduces `summary_raw.md` except the
run-queue column (needs the sampler files, not exported).

## Results (mean (min-max) [each run])

| memory | config | D2H s | D2H vs sync | main CPU s/step in compute | main run-queue wait s/step | t_total s | speedup vs sync |
|---|---|---|---|---|---|---|---|
| pageable | sync | 0.1010 (0.0896-0.1090) [0.1090, 0.1044, 0.0896] | 1.00 | 0.091-0.111 | 0.117 | 66.20 | 1.000 |
| pageable | async shared | 0.1630 (0.1600-0.1649) [0.1600, 0.1649, 0.1641] | 1.61 | 0.087-0.089 | 0.439 | 52.07 | 1.271 [1.270, 1.258, 1.286] |
| pageable | async reserved | 0.0973 (0.0954-0.0984) [0.0984, 0.0981, 0.0954] | 0.96 | 0.095-0.096 | 0.006 | 49.74 | 1.331 [1.343, 1.329, 1.321] |
| pinned | sync | 0.0410 (0.0409-0.0410) [0.0409, 0.0409, 0.0410] | 1.00 | 0.002 | 0.119 | 62.03 | 1.000 |
| pinned | async shared | 0.0457 (0.0451-0.0461) [0.0461, 0.0459, 0.0451] | 1.12 | 0.002 | 0.373 | 51.42 | 1.206 [1.210, 1.198, 1.211] |
| pinned | async reserved | 0.0415 (0.0413-0.0415) [0.0415, 0.0415, 0.0413] | 1.01 | 0.002 | 0.005 | 49.59 | 1.251 [1.253, 1.243, 1.257] |

- **MEASURED: the pageable copy uses the CPU, the pinned one does not.** Main-thread CPU time in the compute phase
  (DGEMM + D2H) is 0.09-0.11 s per step with pageable memory and 0.002 s with pinned. The pinned copy is 2.5x faster
  even with no I/O (0.041 vs 0.101 s per GiB).
- **MEASURED: the D2H slowdown on a shared core comes from that CPU work.** Pageable: 1.61x during async writes on a
  shared core, 0.96x on a reserved core. Pinned: 1.12x shared, 1.01x reserved. (1 node gives 1.61x where 8 nodes
  gave 2.0-2.1x.) The rest of the pinned shared-core slowdown (+4.7 ms per copy) and the run-queue wait (0.37 s per
  step, against 0.005 on a reserved core) is the main thread waiting for the core the vol-async thread is using.
- **MEASURED: in absolute terms the async runs barely change.** Async totals: pageable 52.07 s shared / 49.74 s
  reserved, pinned 51.42 / 49.59. Pinning mainly speeds up the sync baseline (66.20 -> 62.03 s, the copy is 60 ms
  shorter per step), so the speedups vs sync drop: 1.27 -> 1.21 shared, 1.33 -> 1.25 reserved.
- INFERRED: the GPU DGEMM D2H slowdown in the paper is a property of copying into pageable memory on a core shared
  with the vol-async thread. Pinned memory (as in the checkpoint test, `../gck`, 1.006-1.008x) or a reserved core
  removes most of it.

Files: `runs/` (summary csv, steps, logs, env, bind, threads), `jobs/` (sbatch, status), `pin.py`, `summary_raw.md`.
