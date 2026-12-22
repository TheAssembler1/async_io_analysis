# P1 evaluation runs, Perlmutter, 10 steps (partial)

Same settings as `../perlmutter/` (the 3-step dataset), 10 steps per run, one run per config. Submitted 2026-12-21,
295 of 521 configs finished and collected on 2026-12-22. Still missing: 8-node reads (4 configs), 16-node DGEMM and
STREAM strong scaling, 16-node reads, and the data-size sensitivity runs (64 and 1024 MiB per rank).

- `p1_perlmutter_10step.compact.csv`: one row per async method, grouped by figure. Steady steps 2-9 (mean and
  sample standard deviation), step 1 and step 10 in their own columns, the final drain, totals. Made by `compact.py`
  from `p1_perlmutter_10step.summary.csv` (`bench/common/summary_table.py`, which explains the columns).
- `p1_perlmutter_10step.csv`: one row per config; `.steps.csv`: one row per step; `runs/`: raw files.
- The compact table leaves out PDC with its servers on a separate node (Noah, 2026-12-22: too different a setup
  to compare); the full tables keep it.
- PDC in GPU kernel + DLIO uses the rank-by-rank input layout (commit 5696520); the 8-node PDC configs were rerun with it.
- The 3 PDC server-node configs (T1-0007, T1-0032, T1-0057) ran in their own 9-node job after the first attempt was
  given 8 nodes and failed at once.

The caveats in `../perlmutter/README.md` hold, except those about 3 steps. With 10 steps: HDF5 async writes vary a lot
from step to step (standard deviation up to 3.6 s), ADIOS2 and PDC very little. CosmoFlow steps take about 0.02 s, too
short to show anything; WarpX and Nyx compute about 1 s per output.
