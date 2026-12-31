# PDC hand-off log, weak scaling 1-32 nodes

Jobs `xlw-n1..n32` (63855152, 63855153, 63855157, 63855158, 63855160, 63855167; m2621; all rc 0): the Fig 14 PDC
async weak points (Halo + VPIC-IO, 2:1, 32 ranks/node, 256 MiB/rank, 10 steps, 4 PDC servers per node on reserved
cores, busy upstream server loop) rerun with `AIO_PDC_XFER_LOG` (`../README.md`), s10/s32 calibration, binary
`build-xferlog`. One async run per node count; no repeats. Results: `$PSCRATCH/aio_p1/explain/xferlog-weak`.

Files: `weak.py` → `weak.csv`; `xlw_bgspan_steps.csv` (server `write()` per step, first node, from
`../../fig14-split/bgspan.py`); `runs/` (steps.csv, xfer.csv, summary csv, bind.csv); `jobs/`.
Values are means over the steady steps 2-9. Times after issue are from the step's end of compute.

| nodes | ranks | GiB/step | hand-off after start_all, mean / max rank, s | last rank done after first issue, s | issue (create + start_all), mean / max rank, s | hand-off GB/s | server write: first / 99% after issue, s | server write GB/s per node | async wait, s | step, s | original step (Fig 14), s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 32 | 8.000 | 0.34 / 0.61 | 0.96 | 0.54 / 0.84 | 12 | 4.9 / 11.4 | 1.32 | 0.59 | 15.29 | 15.29 |
| 2 | 64 | 16.000 | 0.33 / 0.61 | 0.94 | 0.54 / 0.84 | 25 | 4.9 / 11.4 | 1.32 | 0.62 | 15.30 | 15.25 |
| 4 | 128 | 32.000 | 0.32 / 0.61 | 0.96 | 0.55 / 0.86 | 49 | 4.9 / 11.2 | 1.35 | 0.62 | 14.94 | 15.11 |
| 8 | 256 | 64.000 | 0.33 / 0.62 | 0.96 | 0.54 / 0.86 | 96 | 4.8 / 11.1 | 1.38 | 0.63 | 15.61 | 15.64 |
| 16 | 512 | 128.000 | 0.32 / 0.61 | 0.96 | 0.56 / 0.87 | 195 | 4.8 / 11.0 | 1.38 | 0.62 | 16.94 | 16.97 |
| 32 | 1024 | 256.000 | 0.32 / 0.61 | 0.97 | 0.55 / 0.87 | 385 | 4.8 / 10.9 | 1.41 | 0.63 | 25.50 | 25.65 |

- MEASURED: the client-to-server hand-off does not grow with scale. The slowest rank's transfer finishes 0.61 s after
  its start_all at every node count (mean rank 0.32-0.34 s), and the last rank is done 0.94-0.97 s after the first
  rank's issue. Aggregate hand-off throughput therefore scales linearly (12 GB/s at 1 node, 385 GB/s at 32).
- MEASURED: the issue phase (object create + start_all on the main thread) is 0.54-0.56 s mean, 0.84-0.87 s on the
  slowest rank, flat with scale. It is part of the exposed I/O, with the async wait (0.59-0.63 s).
- MEASURED: the servers start writing about 4.8-4.9 s after issue and reach 99% at 10.9-11.4 s, 1.32-1.41 GB/s per
  node (first node), well inside the next 14-25 s compute phase. Server completion gets slightly earlier with scale.
- MEASURED: logging does not change the step: within 0.17 s of the original runs at every node count (the 32-node
  compute includes the 1024-rank Allreduce, `../../../perlmutter-32node/`).
- Caveat: one run per point, sampler on the first node only for the server times. The async wait (about 0.6 s) is
  not the transfer itself, which is already complete before the next compute phase ends.

`../../fig14-split/bg_write_span.csv` now carries, for the PDC weak rows, `async_pdc_handoff_done_s` (last rank
done after first issue), `async_pdc_handoff_max_rank_s` and `xferlog_id`.
