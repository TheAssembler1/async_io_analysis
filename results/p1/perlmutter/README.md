# P1 evaluation runs, Perlmutter

Partial: 229 of 313 configs up to 8 nodes (2026-12-19). The sensitivity, traced and 16-node runs are on hold.

**HDF5 and ADIOS2 write results are provisional.** They used one writer per node (HDF5: also one stripe per node), which
limited the write speed. Raw sync write of 64 GiB per step at 8 nodes, with 8 / 16 / 32 writers: HDF5 10.7 / 6.6 / 7.1 s,
ADIOS2 10.2 / 5.6 / 3.2 s (PDC, 32 servers: 3.7-3.8 s). Steps in `writer-count-test/` (`h5`/`ad` = HDF5/ADIOS2,
then the writer count; `r2`/`r01` = compute:I/O 2:1 / 0.1:1).

**Superseded PDC rows, do not use:** the 10 rows with a `pdc_final_flush_s` value are from the old PDC setup: a final
flush inside the run and the same servers for writing and reading. Their reruns are queued.

- 3 steps per run. The first step is warm-up, so per-step means rest on 2 steps and one run; treat small
  differences as noise.
- `p1_perlmutter.csv`: one row per config. `.steps.csv`: one row per step. `runs/`: raw per-config files.
- Timed reads of files start with the page cache dropped (`bench/common/drop_cache.py`).
- PDC (new setup, PDC rows without `pdc_final_flush_s`): no flush inside the run. `pdc_close_server_s` is
  `close_server`'s "total close time": it writes and fsyncs what is left in the servers' memory, about the last step.
  It is not in the step times. The servers write earlier steps in the background during compute, so it is not the full
  write time. HDF5 and ADIOS2 flush to storage every step.
- PDC reads: the servers are restarted and the page cache dropped between writing and reading.
  `pdc_close_server_staging_s` is the `close_server` that ended the writing of the input.
- Placements differ between rows: async HDF5/ADIOS2 usually share the ranks' cores, PDC uses reserved ones.
- CosmoFlow rows say `Write` in "I/O direction", but the workload only reads.
- SW4, WarpX, Nyx use their own output interval (ratio `app`): 200, 10 and 2 time steps.
