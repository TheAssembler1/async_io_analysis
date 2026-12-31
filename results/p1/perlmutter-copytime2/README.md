# Copy-time run 2: are copies slower while background I/O is actually in flight?

Follow-up to `../perlmutter-copytime/`. That run measured one extra copy per step and found that background I/O
slowed it by at most 0.9% (PDC async). But it could not tell whether that copy overlapped the I/O at all. Here the
kernel is split into 8 parts per step (new `gpu_dlio --sub-steps 8`, commit c5c8e194), with an extra copy before
each part. Each copy records whether background I/O was in flight just before and just after it (`dl_io.busy()`;
`--copies-csv`, one row per copy). The copies can then be split by I/O state within the same async run.

Same setup as run 1: GPU kernel + DLIO on 2 Perlmutter GPU nodes (8 ranks, A100-40GB), unet3d shape (979 MiB batch
per rank per step, 1 GiB checkpoint every 2 steps), 10 steps, HDF5 async on a shared core, PDC on a reserved core
(4 servers per node). The extra copy is 10% or 25% of standalone compute, split over the 8 parts.

- Busy test: HDF5 `H5ESwait(es, 0)` on the read or checkpoint event set. PDC: a waiter thread per async read, which
  calls `PDCregion_transfer_wait` and sets a flag (`AIO_GPU_READ_WAITER=1`, set by gpu_dlio with sub-steps). PDC
  checkpoint busy is reported as unknown.
- Jobs: 63792916 (check 1: `PDCregion_transfer_status` blocked about 1.2 s per poll and destroyed the overlap, so
  the waiter thread was added; not used), 63793169 (check 2: 1 repeat of the 25% async cases, `runs/*-r0*`, used as
  a 4th repeat), 63793508 (main: HDF5/PDC x sync/async x 10%/25% x 3 repeats, 51 min). All rc 0. About 2 GPU node-h
  in all. Job scripts and generator in `jobs/`.
- `analyze.py runs/` writes `copytime2.csv` (mean over repeats); `--per-run` writes `per_run.csv`. Steady steps
  1..N-2. Slowdown = copy time / copy-alone time in the same run (all 8 GPUs copying, no I/O, measured before the
  timed loop). "In flight" = busy before AND after the copy.

## Result

| DM | copy | mode | copies with I/O in flight | slowdown, I/O in flight | slowdown, no I/O | slowdown, all copies | step s |
|---|---|---|---|---|---|---|---|
| HDF5 | 10% | sync | 0% | – | 1.000 | 1.000 | 6.97 |
| HDF5 | 10% | async | 100%* | 1.002 | – | 1.002 | 7.00 |
| HDF5 | 25% | sync | 0% | – | 1.000 | 1.000 | 7.52 |
| HDF5 | 25% | async | 100%* | 1.004 | – | 1.004 | 7.44 |
| PDC | 10% | sync | 0% | – | 1.000 | 1.000 | 4.08 |
| PDC | 10% | async | 57% | **1.063** | 1.001 | 1.037 | 2.85 |
| PDC | 25% | sync | 0% | – | 1.000 | 1.000 | 4.37 |
| PDC | 25% | async | 50% | **1.067** | 1.000 | 1.034 | 3.16 |

Per run (`per_run.csv`): PDC async in-flight slowdown 1.054-1.074 over 7 runs, no-I/O 0.9998-1.003; HDF5 async
1.002-1.004; sync 0.9998-1.000.

## Findings

- **MEASURED: a PDC read in flight slows the GPU copies by 6-7%.** Copies made while the next batch is being read are
  1.054-1.074× their copy-alone time. Copies in the same runs with no read in flight are 1.000. That is about half
  the copies: the read finishes about halfway through the 8 parts. Averaged over all copies this is 3.4-3.7%, against
  0.9% in run 1, where the single copy came after the kernel, when the read had mostly finished.
- INFERRED: the PDC servers' transfer into the client's pinned host buffers competes with the copies for host memory
  or PCIe bandwidth.
- **MEASURED: in absolute terms it is small.** Copies are 10-25% of compute, and half of them pay 6-7%. That costs
  0.3-0.8% of compute per step, against an async step that is 28-30% shorter than sync (2.85 vs 4.08 s and 3.16 vs
  4.37 s).
- **HDF5 async: about 0.2-0.4% (MEASURED), but the overlap is uncertain.** `H5ESwait(es, 0)` reported I/O in flight
  for every copy, which probably overstates it (operations count as pending until they are retired). Each poll also
  takes 41-51 ms on the main thread. The step is about the same as sync here (7.00 vs 6.97 s; 7.44 vs 7.52 s).
  INFERRED: the 8 polls per step and the shared core eat the overlap gain, so this split-kernel setup is not
  representative of the HDF5 async gain in the main runs.

## Use in the paper

Background I/O does slow application data movement, but only while it is actually moving data, and only for PDC:
6-7% per copy during a PDC read, nothing measurable for HDF5. Across a whole step this is under 1% of compute. This
supports treating the compute-side cost of async I/O as mostly CPU time (`../perlmutter-explain/warpx/`), not
contention for copy bandwidth.
