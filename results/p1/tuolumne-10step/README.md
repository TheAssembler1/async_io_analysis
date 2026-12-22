# P1 evaluation runs, Tuolumne, 10 steps

Same settings as `../tuolumne/` and `../tuolumne-n16/` (the 3-step datasets), 10 steps per run, one run per config,
code f3a5094 (HDF5 reads without collective buffering, as on Perlmutter). Submitted 2026-12-21: 507 configs in 97 jobs.
This is thAll 501 configs finished (2026-12-22, 0 failures). The two 3-step ID sets clash, so the configs of
`../tuolumne-n16` carry the prefix `N16-` here (`N16-T1-0088` and so on), in the tables and in `runs/`.
The SMT sibling runs use the binding fix (295e3bda): 0 of 7200 client ranks have the async thread on their own CPU.
A second run of the figure configs (188) is running; it will go to `../tuolumne-10step-r2`.

d columns as in `../perlmutter-10step/`: `p1_tuolumne_10step.compact.csv` (one row per async method,
  grouped by figure: steady steps 2-9 mean and sample sd, step 1 and step 10 apart, final drain, totals; made by
  `compact.py`), `p1_tuolumne_10step.summary.csv` (`bench/common/summary_table.py`), `p1_tuolumne_10step.csv`,
  `.steps.csv`, `runs/`.
- PDC in GPU kernel + DLIO uses the rank-by-rank input layout (5696520).
- PDC on a separate server node is left out (Noah, 2026-12-22): its 8-node jobs were cancelled, the 3 16-node
  configs ran but are dropped from the tables.
- Left out: Nyx HDF5 async on 1 node (hung twice in the 3-step runs).
- Spindle was turned off for these runs (SPINDLE_FLUXOPT=disable): its launches hung now and then.
- Each config has a time limit with one retry after a hang; a retried run keeps the first log as `<id>.hang1.log`.
- GPU kernel + DLIO writes a checkpoint every other step, so its steady sd covers steps with and without one.
- Single-run outliers in a sync baseline: STREAM + VPIC-IO PDC sync, 16 nodes, 0.1:1 (steady sd 1.1 s on 7.4 s, so
  speedup 2.8) and Halo + VPIC-IO HDF5 sync, 16 nodes, 0.1:1 (sd 8.6 s). The second run will show whether they repeat.
