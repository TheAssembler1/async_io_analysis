# GPU kernel + DLIO on Tuolumne: HDF5 checkpoint flush moved to the wait

`gpu_dlio` called `H5Fflush_async` right after each checkpoint write. The HDF5 async VOL runs that call as a blocking call that waits for
queued operations, so the call returned only after the checkpoint was written. All 21 HDF5 async runs of this workload in
`../tuolumne-10step`, `-r2`, `-r3` and `../tuolumne-outliers` have this problem. PDC does not use this code.

These runs issue the flush in the checkpoint wait instead (`AIO_GPU_CKPT_FLUSH_AT_WAIT=1`). `flush_in_wait.patch` holds only the flush change of
commit af782ed7, applied to the code of the earlier runs. 30 configs, run Dec 30 2026, 0 failures, no retries, 9.9 node-hours: three runs at
8 nodes, one at 1, 2, 4 and 16, each with its own sync baseline. IDs are `GF<run>-<old ID>`.

## Whole-run speedup (sync / async, including the final drain)

| Nodes | Ratio | Flush at issue (old) | Flush in the wait (new) |
|---|---|---|---|
| 1 | 2:1 | 1.01 | 0.99 |
| 2 | 2:1 | 1.01 | 1.01 |
| 4 | 2:1 | 1.01 | 0.97 |
| 8 | 2:1 | 1.02, 1.02, 1.01 | 0.99, 0.97, 0.96 |
| 8 | 0.5:1 | 0.99, 0.95, 0.94 | 0.98, 0.88, 0.93 |
| 8 | 0.1:1 | 0.87, 1.39, 0.85 | 0.81, 0.87, 0.85 |
| 16 | 2:1 | 1.10 | 0.95 |
| 16 | 0.5:1 | 1.05 | 1.09 |
| 16 | 0.1:1 | 0.91 | 0.91 |

**Measured.**
- The change does not make HDF5 async faster overall.
- Issuing a checkpoint takes 0.5 to 0.9 s in most steps. The sync checkpoint steps spend 6.5 to 14.7 s on I/O.
- The step after a checkpoint then waits 7.3 to 11.4 s for its input batch, and most runs end with a drain of 8 to 12 s.
- In three runs, one checkpoint issue still took about 13 s: GF1-T1-0196, GF2-T1-0192 and GF1-N16-T1-0164. The next read then did not wait.

**Not established.** Why the read waits. Its batch was requested before the checkpoint, and no flush is queued at that point. Two candidates are the
single background thread of the async VOL and the HDF5 global lock held during the collective write.

Use `fix_vs_old.csv` for whole-run speedups. `speedup_total` in `p1_tuolumne_gpu_dlio_fix.summary.csv` leaves out the final drain, which is large in
these runs, so it is too high here. `gengd.py` made the jobs.
