# PDC with ~10 s of durable I/O per step (per-step flush), 1-node check and 32 nodes

Noah (Dec 30): "we need one where the IO takes like 10 sec on PDC" and "run at one scale 32 nodes with just PDC just
to show what the performance is like when it has enough IO to overlap significantly"; plan approved ("yes let's do this").
A separate PDC result: its write size (640 MiB/rank) and sync semantics differ from the other runs.

## Why a per-step flush, not just more data (existing data)
- PDC's async issue (object create + `PDCregion_transfer_start_all`, which does the transfer to the servers) is close
  to the whole sync write at every size: 8 nodes x 32 ppn, 64 MiB/rank sync 0.27 / issue 0.23 s, 256 MiB 0.95 / 0.85 s,
  1024 MiB 5.5-9.4 / 4.3-8.7 s (T4, 3-step runs in `../../perlmutter/`); 16-node strong sweep (8 GiB per node) ppn 1
  39 / 18.6 s, ppn 2 6.6 / 4.7 s, ppn 4 4.4 / 2.8 s. A 10 s sync write by size alone (~1-1.5 GiB/rank) would leave
  little to hide, and 10 steps of 32-48 GiB per node in the server cache would approach node memory (512 GB).
- Default PDC sync returns once the data is in server memory; HDF5 and ADIOS2 sync runs flush (fsync) every step.

## The option (`src/io_pdc.c`, commit 92687ebf, `AIO_PDC_STEP_FLUSH=1`, off by default)
When a write step's transfers are complete (sync: right after wait_all; async: when the step is waited, i.e. before
the next step's transfers and at close), all ranks barrier and rank 0 sends `flush_obj_all` twice. The handler replies
before it writes the cache, and a server runs one handler at a time, so the second call returns after every server has
written its cache; with our PDC patch (`bench/deps/pdc-server-flush-fsync.patch`, `PDC_SERVER_FLUSH_FSYNC=1`) the
flush also fsyncs. Rank 0 logs each flush (`step_flush.txt`). Binary: `$PSCRATCH/aio_p1/build-pflush` (build-slp +
this io_pdc.c). All runs: PDC, 32 ppn, 4 servers per node, reserved core, VPIC-IO writes, 10 steps, sampler on.

## Runs
- 1-node check (debug jobs 64215518 / 19 / 20, 0.79 node-h): per size 512 / 640 / 768 MiB/rank an I/O-only sync run
  (`PF-IO-<m>-N1`) and sleep 2:1 sync/async with sleep = 2 x that run's sync I/O (`PF-SL-<m>-{s,a}-N1`).
- 32 nodes (job 64216763, 44.5 min, 23.7 node-h, all rc 0): `PF-IO-640m-N32`; DGEMM 2:1 sync/async with compute sized
  from PDC's own sync I/O (`AIO_IO_BASE`, `AIO_CALIB_TAG=pflush`; pass 2 calibration `PF-DG-640m-s-N32-calib`, which
  as usual for the harness ran with sync HDF5 I/O and took about 12 min of the job); sleep 2:1 sync/async with
  sleep = DGEMM t_alone (`calib/`).
- `summary.md` = `python3 pf.py`; `pdc_close.csv` from `collect.pdc_shutdown` on the server logs (not exported).

## Results (`summary.md`)
| pair | sync steady step s (compute + I/O) | async steady step s | speedup run | with close | ideal |
|---|---|---|---|---|---|
| 1 node, sleep, 512 MiB | 21.78 (14.55 + 7.23) | 16.25 | 1.28 | 1.28 | 1.50 |
| 1 node, sleep, 640 MiB | 30.20 (21.01 + 9.19) | 23.10 | 1.27 | 1.27 | 1.44 |
| 1 node, sleep, 768 MiB | 37.84 (25.13 + 12.71) | 27.72 | 1.31 | 1.31 | 1.51 |
| 32 nodes, DGEMM, 640 MiB | 34.25 (23.14 + 11.80) | 25.85 | 1.27 | 1.27 | 1.48 |
| 32 nodes, sleep, 640 MiB | 34.49 (23.41 + 11.08) | 25.69 | 1.29 | 1.29 | 1.47 |

- MEASURED: sync PDC I/O with the per-step flush: 10.29 s per step at 640 MiB/rank on 1 node, 11.49 s on 32 nodes
  (I/O-only runs). The sync flush takes 5.5 / 7.0 / 8.5 s at 512 / 640 / 768 MiB/rank on 1 node (2.8-2.9 GiB/s per
  node); on 32 nodes 7.1-12.6 s (most steps 7.1-7.5 s; a few 9-12.6 s).
- MEASURED: async pays the issue (transfer to the servers, 2.2 s at 640 MiB/rank, 32 nodes) plus wait (1.6 s sleep,
  2.6 s DGEMM; mostly the end-of-I/O barrier and the flush pair). The async flush pair takes 0.02-0.04 s per step
  with sleep and 0.75-0.97 s with DGEMM (servers' idle flush has written most of the step during compute); only the
  last step's flush (8.6 s at 32 nodes) is exposed, so the last async step is as long as a sync step.
- MEASURED: at 32 nodes DGEMM gains about as much as sleep (1.27 vs 1.29); DGEMM compute grows 0.44 s with async
  (23.58 vs 23.14 s) on the reserved core. close_server is 0.36 s in every run (nothing left to flush).
- MEASURED: memory: lowest free node memory 228 / 169 / 144 GiB at 512 / 640 / 768 MiB/rank on 1 node (of ~490 GiB).
- One run per point. For comparison, default PDC (no per-step flush, 256 MiB/rank, 0.9 s sync I/O) gives 1.00-1.01 at
  32 nodes (`../w32/`, `../slp/`).
