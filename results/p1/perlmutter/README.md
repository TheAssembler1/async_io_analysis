# P1 evaluation runs, Perlmutter

Partial: the configs finished so far (all GPU apps at 1, 2, 4 and 8 nodes; CPU configs at 1 node).

- 3 steps per run. The first step is warm-up, so per-step means rest on 2 steps and one run; treat small
  differences as noise.
- `p1_perlmutter.csv`: one row per config. `.steps.csv`: one row per step. `runs/`: raw per-config files.
- Timed reads of files start with the page cache dropped (`bench/common/drop_cache.py`).
- PDC: each run ends with a timed flush and fsync of the servers' data (in the last step's `io_wait`).
  During the run PDC keeps its in-memory semantics; HDF5 and ADIOS2 flush to storage every step.
- Placements differ between rows: async HDF5/ADIOS2 usually share the ranks' cores, PDC uses reserved ones.
- CosmoFlow rows say `Write` in "I/O direction", but the workload only reads.
- SW4, WarpX, Nyx use their own output interval (ratio `app`): 200, 10 and 2 time steps.
