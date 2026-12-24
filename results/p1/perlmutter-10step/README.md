# P1 evaluation runs, Perlmutter, 10 steps (partial: 459 of 521 configs)

Same settings as `../perlmutter/` (the 3-step dataset): 10 steps per run, one run per config. Submitted 2026-12-21.
Collected 2026-12-24 00:30Z: 459 configs, all with rc 0. That is the first 295, the 9 SMT reruns (below), and the
configs finished since: 16-node DGEMM and STREAM strong scaling (all 42 each), 8-node reads, the 16-node Halo restart read, 16-node reads at 1, 2, 32 and part of 4 ranks per node and the 64 MiB
sensitivity runs. Still queued: the other 16-node reads (rest of 4; 8, 16, 64 ranks per node). The 1024 MiB sensitivity jobs were cancelled
(`cancelled_1024m.txt`).

- **Compact table fix (2026-12-23).** The `p1_perlmutter_10step.compact.csv` committed before this date had not been
  regenerated after the SMT reruns, so its SMT-sibling rows showed the superseded runs. It is regenerated now; the
  summary CSV was already correct.
- **SMT reruns.** The 9 SMT-sibling configs (T1-0001/3/6/26/28/31/51/53/56) were rerun after the `aio_bind.sh` fix
  (be8a937). Before the fix, every rank warned "no SMT sibling" and the async thread shared the main CPU, so the old
  SMT results were really shared-core results. They are in `superseded-smt-bind/` on Perlmutter and are not used
  here. In the new runs `bind.csv` has async = main + 128 on every rank.
- `rep2-heatmap/`: second run of the 8-node heatmap (54 configs, jobs 63708092/4/6). Steady speedup spread between
  runs: median 0.8%, 3 of 27 above 5% (all HDF5 shared core). See its README.
- `rep2-gpu/`: second run of every GPU config (job chain 63662401-32). `gpu_repeats.csv` (`repeat_table.py`, run 1 =
  this directory) shows the steady speedup within 0.4% between runs (median); 2 of 58 differ by more than 5%
  (WarpX 16 nodes ADIOS2: 0.87 and 0.92; CosmoFlow 1 node HDF5: 0.61 and 0.66).
- `reserved/rep1`, `reserved/rep2`: HDF5 and ADIOS2 on a reserved core at 0.5:1 and 0.1:1 (8 nodes), each run with
  its own sync runs in the same job (jobs 63663112/3). Config IDs ending `-RC`.
- `fixedcompute/rep1`, `rep2`: DGEMM + VPIC-IO 8 nodes at 64 and 128 MiB per rank, with the compute fixed at the
  256 MiB 2:1 amount (`AIO_UNITS_FILE`, 18,152 units, ~13.9 s). Jobs 63663173/5. The 256 MiB runs of these jobs are
  in the `.csv` files but not in their summaries, because their sync baselines carry the main run's IDs.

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
