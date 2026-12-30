# GPU checkpoint copy test: do host-to-device batch copies slow down during an async model checkpoint?

Approved by Noah on Dec 30 ("Yes", about 4 + 1.2 GPU node-h on m1248_g). Driver `bench/gpu/gpu_ckpt.c`, run by
`bench/gpu/ckpt_run.sh` (commits 64a8e7b8 and af782ed7).

## Setup

- 2 Perlmutter GPU nodes (A100-40GB), 4 ranks per node, one GPU per rank (8 ranks).
- **Training step:** cuBLAS DGEMM sized to 0.10 s, plus an H2D copy of one batch from a pinned host pool (no read
  I/O), then a barrier. Step with no I/O: 0.115 s.
- **Checkpoint:** shaped like Llama 3 8B in the MLPerf Storage checkpointing workload, 12517 MiB per rank (about
  105 GB in all). Each checkpoint is a D2H copy into pinned host memory, then an HDF5 or PDC write.
- **1:1 window:** one checkpoint every K + 100 steps. K steps take as long as the sync checkpoint measured alone in
  the same job (HDF5 50.7 s, K = 445; PDC 6.23 s, K = 55). The blocking wait comes after K steps, then 100 steps run
  with no I/O (the "tail", which gives control copies in the same run). Two checkpoints per run.
- **Configs:** HDF5 sync; HDF5 async (vol-async) on a shared core or a reserved core; PDC sync and async, servers
  on reserved cores (4 per node). Main set: 280 MiB batch (about 11 ms copy, about 10% of a step), 3 repeats.
  Token set: 128 KiB batch (one 8192-token Llama sequence, ids and labels as int64), 1 run.
- **Durable:** HDF5 flushes the checkpoint (H5Fflush). The async run issues that flush in the wait, because vol-async
  runs H5Fflush_async as a blocking call (`ckpt_flush_at_wait`). PDC servers write to storage on their own.
- **PDC checkpoints** are written as 1 GiB chunks, one object per chunk, each started and waited separately. A single
  transfer of 2000 MiB or more segfaulted the clients, and one 12 GiB-per-rank object, or one start_all over 13 x 1 GiB,
  hung (checks below).
- Every copy is timed and tagged by phase (`gck.py`): **io** = while the checkpoint write is in flight (HDF5: the
  vol-async thread's writes seen by the per-thread sampler; PDC: issue to transfer done); **srv** = PDC servers still
  writing to storage; **tail** = no I/O. Slowdown = copy time / the same copy alone, measured before the timed loop.

## Results (main set, 280 MiB batch, 3 repeats: mean (min-max) [each run])

| config | window s | speedup vs sync | copy slowdown while write in flight | p95 | step s in window / tail |
|---|---|---|---|---|---|
| HDF5 sync | 104.63 (103.75-106.07) [106.07, 104.08, 103.75] | 1.00 | - | - | - / 0.115 |
| HDF5 async, shared core | 64.18 (63.82-64.78) [64.78, 63.94, 63.82] | 1.63 | 1.007 [1.007, 1.008, 1.007] | 1.045-1.061 | 0.1302-0.1307 / 0.1151-0.1153 |
| HDF5 async, reserved core | 61.52 (60.61-61.99) [61.94, 61.99, 60.61] | 1.70 | 1.006 [1.006, 1.006, 1.006] | 1.029-1.030 | 0.1198-0.1201 / 0.1151-0.1154 |
| PDC sync | 20.01 (16.62-26.78) [26.78, 16.62, 16.62] | 1.00 | - | - | - / 0.115 |
| PDC async | 16.56 (16.53-16.60) [16.60, 16.53, 16.54] | 1.21 (per run 1.61, 1.005, 1.005) | 1.096 [1.095, 1.096, 1.097] (18 copies) | 2.16-2.18 | 0.114 / 0.115 |

Window = D2H start to the end of the blocking wait after K steps, per checkpoint, mean of 2 checkpoints. Ideal HDF5
async window is about 52 s (checkpoint and K steps both about 51 s, plus the D2H); ideal speedup about 2.0.

- **MEASURED: the batch copies themselves barely slow down.** During the 50 s HDF5 background write, copies are
  1.006-1.008x their copy-alone time (p95 up to 1.06x). Copies use about 0.4% of a CPU (they DMA from pinned memory).
  Tail copies (no I/O) 1.000.
- **MEASURED: what slows is the rest of the step on a shared core.** Step time in the window 0.130 s against 0.115 s
  in the tail (+13%) on a shared core, 0.120 s (+4%) on a reserved core. This, plus the issue (3.9-4.0 s: vol-async
  copies the 12 GiB buffer before returning) and the final wait (2.3-7.2 s: the deferred flush and the end of the
  write), is the gap to the ideal.
- **MEASURED: PDC async issue does the transfer.** The issue takes 13.8-14.0 s (largest checkpoint), as long as the
  sync write in runs 2 and 3, so almost no copy overlaps a transfer (18 copies, 1.096x). Copies overlap the servers'
  write to storage instead: 862 copies at 1.009-1.011x. Run 1's sync checkpoint 2 blocked for 32.3 s while the
  servers were still writing checkpoint 1 (about 49 GiB per node; the 100 tail steps last about 11 s), which gives
  the 1.61x of run 1; in runs 2 and 3 sync and async windows are equal (1.005).
- **Token batch (128 KiB, 1 run, `tok_copies.md`):** the copy is 11 us alone and 14 us in the tail, 23 us (p95 31 us)
  during the HDF5 write on a shared core and 18 us on a reserved core. That is about 0.01% of a 0.1 s step. The step
  slowdown is the same as with the big batch: 0.117 s against 0.105 s on a shared core (+11%), 0.107 s (+1.7%) on a
  reserved core. Windows: HDF5 sync 106.18 s, shared 62.98 s (1.69x), reserved 61.81 s (1.72x); PDC sync 26.32 s
  (checkpoint 2 blocked 32.2 s, as in main run 1), async 16.66 s.
- CAVEAT: with a 128 KiB copy, ratios to copy-alone are dominated by CUDA call overhead (tail copies are already
  1.3x), so use the microseconds.

`summary_raw.md` has every run (per-phase copy counts and slowdowns, step times, copy CPU share); it was produced on
Perlmutter because the HDF5 phase split needs the sampler files, which are not exported. `gck.py runs GCK-r` here
gives the same numbers except the HDF5 io phase.

## Checks and fixes (`checks_raw.md`)

- Smoke (1 node, 1 GiB checkpoint): HDF5 async issue first took 4.6-4.8 s, the whole write, because H5Fflush_async at
  issue blocks in vol-async; fixed by deferring the flush to the wait (second smoke: issue 0.33 s).
- 2-node check (`GCK-CHK-*`, job 64227622): HDF5 as above; PDC sync segfaulted (one 12.2 GiB transfer per rank).
- PDC 1 GiB transfers into one object hung for 30 min (job 64228244, `GCK-PCHK-pdcs-N1`: clients and servers spinning,
  nothing written); one object per chunk with start_all hung again (job 64230077, cancelled after 8 min).
- PDC probe (job 64229559, `GCK-PROBE-*`): single transfers of 2000, 2100 and 4200 MiB segfaulted; 3 x 1 GiB worked.
- PDC check 3 (job 64230978, `GCK-PCHK3-*`): one object per 1 GiB chunk, started one by one: full size works.

## gpu_dlio flush check (`flushcheck/`)

The earlier gpu_dlio HDF5 async checkpoints (10-step heatmap "GPU kernel + DLIO" rows, 32-node, copy-time runs)
issue H5Fflush_async right after the write, which blocks. `AIO_GPU_CKPT_FLUSH_AT_WAIT=1` (af782ed7, default off)
defers it. One-node check (job 64231219, F0-T2-0179 sync, F0-T2-0180 async, units of the original runs):

- Checkpoint-step issue 0.33 s (original 5.08 s), but the next step's read_wait takes 4.32-4.87 s (original 0.03 s).
- Totals: fixed async 79.51 s, original async 80.62 s, sync in the same job 85.62 s (original 85.99 s).
- The sampler shows the batch read finished during the checkpoint step's compute (about 1.9 s into the step); the
  next step's read_wait (H5ESwait plus the synchronous closes of the sample files) returns only when vol-async's
  background thread finishes the checkpoint write. Any HDF5 call from the main thread waits for the whole write.
- So the original gpu_dlio HDF5 async result stands; no rerun was made. gpu_ckpt overlaps because it makes no HDF5
  call between issue and wait.

## Cost

GPU node-h on m1248_g: smoke 0.10, 2-node check 0.41, PDC checks 0.77 (incl. the 0.50 timeout), probe 0.05,
HDF5 main + tokens 1.49 (job 64229632), PDC main + tokens 0.55 (job 64231467), gpu_dlio flush check 0.07.
Total 3.39 of the approved 5.2.

Files: `runs/` (summary csv, `.ckpt.csv` per rank per checkpoint, `.copies.csv.gz` one row per copy, logs, env,
threads), `calib/` (window parameters), `jobs/` (sbatch, status, submitted.txt), `flushcheck/`.
