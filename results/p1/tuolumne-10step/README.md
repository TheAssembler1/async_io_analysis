# P1 evaluation runs, Tuolumne, 10 steps (partial)

Same settings as `../tuolumne/` and `../tuolumne-n16/` (the 3-step datasets), 10 steps per run, one run per config,
code f3a5094 (HDF5 reads without collective buffering, as on Perlmutter). Submitted 2026-12-21: 507 configs in 97 jobs.
This is the first collection, 79 configs (2026-12-22 05:30 UTC): 1, 2 and 4 nodes of Halo + VPIC-IO weak scaling,
GPU kernel + DLIO, EQSIM, WarpX, Nyx, CosmoFlow and reads, plus the 8-node GPU kernel + DLIO heatmap row with HDF5.
The 8- and 16-node VPIC-IO runs are still queued.

- Files and columns as in `../perlmutter-10step/`: `p1_tuolumne_10step.compact.csv` (one row per async method,
  grouped by figure: steady steps 2-9 mean and sample sd, step 1 and step 10 apart, final drain, totals; made by
  `compact.py`), `p1_tuolumne_10step.summary.csv` (`bench/common/summary_table.py`), `p1_tuolumne_10step.csv`,
  `.steps.csv`, `runs/`.
- PDC in GPU kernel + DLIO uses the rank-by-rank input layout (5696520).
- PDC on a separate server node is left out (Noah, 2026-12-22); its queued jobs were cancelled.
- Left out: Nyx HDF5 async on 1 node (hung twice in the 3-step runs).
- Spindle was turned off for these runs (SPINDLE_FLUXOPT=disable): its launches hung now and then.
- Each config has a time limit with one retry after a hang; a retried run keeps the first log as `<id>.hang1.log`.
- GPU kernel + DLIO writes a checkpoint every other step, so its steady sd covers steps with and without one.
