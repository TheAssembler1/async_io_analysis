# P1 evaluation runs, Perlmutter

Partial: the configs finished so far (GPU apps and GPU kernel at 1-8 nodes; Halo writes at 1-4 nodes and reads at 1).

**Not comparable yet:** T2-0181, T2-0182, T2-0189, T3-0003, T3-0004, T3-0011, T3-0012 and T3-0037 to T3-0040 ran on
80 GB A100 nodes (GPU kernel about 18% faster there); the other GPU configs ran on 40 GB ones. Reruns on 40 GB nodes
are queued.

- 3 steps per run. The first step is warm-up, so per-step means rest on 2 steps and one run; treat small
  differences as noise.
- `p1_perlmutter.csv`: one row per config. `.steps.csv`: one row per step. `runs/`: raw per-config files.
- Timed reads of files start with the page cache dropped (`bench/common/drop_cache.py`).
- PDC: each run ends with a timed flush and fsync of the servers' data (in the last step's `io_wait`).
  During the run PDC keeps its in-memory semantics; HDF5 and ADIOS2 flush to storage every step.
- `pdc_final_flush_s`: that flush's time. It covers only data still in the servers' memory, about the last step;
  they write earlier steps to storage in the background. `pdc_final_flush_from` = `staging`: the launch that wrote a
  read config's input, so it is a write time, not a read time. T5-0144: log line lost, but its servers did flush.
- `pdc_close_server_s`: `close_server`'s own "total close time", after the data was already flushed.
- Placements differ between rows: async HDF5/ADIOS2 usually share the ranks' cores, PDC uses reserved ones.
- CosmoFlow rows say `Write` in "I/O direction", but the workload only reads.
- SW4, WarpX, Nyx use their own output interval (ratio `app`): 200, 10 and 2 time steps.
