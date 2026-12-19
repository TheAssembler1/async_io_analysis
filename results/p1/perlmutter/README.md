# P1 evaluation runs, Perlmutter

Partial: 152 of 313 configs up to 8 nodes (2026-12-19). 16-node strong scaling is queued.

**Superseded PDC rows, do not use:** PDC rows with a `pdc_final_flush_s` value, and T5-0144, are from the old PDC setup
(36 rows): a final flush inside the run and the same servers for writing and reading. GPU kernel + DLIO read its data
from memory there (1.4 s of I/O per step at 2 nodes in sync mode, 3.7 s from storage). All 36 are queued for a rerun.
T2-0181, T2-0182, T2-0189, T3-0003, T3-0004, T3-0011 and T3-0012 also ran on 80 GB A100 nodes (the rest: 40 GB).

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
