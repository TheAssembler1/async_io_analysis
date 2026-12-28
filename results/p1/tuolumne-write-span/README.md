# When each background write finishes, Tuolumne (existing samples, no new runs)

`bg_write_span.csv` has one row per scaling point for HDF5 and ADIOS2 on a shared core with VPIC-IO at 2:1: Halo weak scaling (1 to
64 nodes, 32 ranks per node), Halo strong scaling (16 nodes, 1 to 64 ranks per node; its 32-rank point is the weak 16-node
row) and DGEMM weak scaling. The figure value is `async_write_done_s`.

Method: as in `../perlmutter-explain/fig14-split`. The sampler records the bytes each thread passes to `write()` every 100 ms.
The window of a step runs from the issue (end of compute) to the next issue, and the write is done when 99% of the window's
bytes have gone through `write()`. Steady steps 2 to 9, averaged over the runs.

Two differences from the Perlmutter table:
- `async_write_done_s` and `sync_write_done_s` use the last node to finish. The Perlmutter table uses the first node (by name) only;
  `async_done_first_node_s` is that value here. They differ by 0.8 s or less, except for ADIOS2
  at 32 nodes (DGEMM, 1.3 s) and 64 nodes (DGEMM 1.5 s, Halo 1.1 s).
- Points have 1 to 3 runs (`runs`). `async_done_run_min_s` and `_max_s` give the range of the run means,
  `async_done_step_min_s` and `_max_s` the range over single steps.

"Done" means handed to `write()`, not stored on the OSTs: there is no fsync.

**Checks (measured).** Sync completion is within 0.42 s of the measured sync I/O time up to 32 nodes, and within 0.8 s at 64. The async bytes add up
to 97 to 100% of the data written per step.

**Findings (measured).**
- ADIOS2's background write takes 1.4 to 2.0 times as long as its sync write. For Halo weak scaling it finishes 5.4 to 6.3 s after issue.
- HDF5's takes 1.4 to 3.2 times as long. For Halo weak scaling it finishes 12.8 s after issue on 1 node, 21.6 s on 16,
  28.7 s on 32 and 57.4 s on 64, against 8.7, 10.9, 12.1 and 25.2 s in sync. For DGEMM it is 40.8 s on 32 nodes and 76.5 s on 64.
- At 32 and 64 nodes only 28 nodes write HDF5 data, the number of OSTs in the file system.

**Placing the mark.** The time counts from the issue at the end of a step's compute, so the write finishes during the next step.
HDF5's issue call itself blocks for up to 18.8 s (`async_issue_s`), so the write runs `async_write_done_s - async_issue_s`
into the next compute phase, not `async_write_done_s`.

`bg_steps.csv.gz` has every node and step. `bgspan_all.py` made it on Tuolumne, and `bgtab.py` made the table from it and `points.csv`.
