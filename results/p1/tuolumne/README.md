# P1 evaluation runs, Tuolumne

410 of 411 configs, up to 8 nodes plus 16-node strong scaling, run 2026-12-19 on code 6556b53. 3 steps, one run each;
treat small differences as noise.

- `p1_tuolumne.table.csv`: one row per config. Seconds. `compute_alone_s`: compute per step without I/O (apps: from the
  sync run). `raw_io_s`: sync I/O per step, mean of steps 2 and 3. `step1_s`..`step3_s`: wall time of each step; step 3
  includes `drain_s`, the final wait and close. `total_s`: the whole timed run. `speedup_*`: sync / async time of the
  same data manager. `close_server_s`: PDC's final write to storage after the run, in no other column.
- `p1_tuolumne.csv`: collect.py's table (matrix columns + every result column). `p1_tuolumne.steps.csv`: one row per
  step. `runs/`: per-config summary, steps, core binding and environment. The per-thread / per-node CPU tables
  (collect.py --why) are not included: too slow for this many runs. `writer-count-test/`: writers per node.
- **3-step effect:** in async writes nothing overlaps the last write, so step 3 carries the drain. In async reads the last
  step issues no next read. Step 2 is the only step free of both the start and the end. Step 2 of an async write can
  still carry backlog from step 1.
- **HDF5 reads used collective read buffering** (the MPI-IO default), not the direct reads (3a606bd) used for the redone
  Perlmutter reads. Do not compare HDF5 read times between the machines.
- Writers per node: HDF5 2, ADIOS2 4. PDC: 4 servers per node, restarted between writing and reading.
- Default async placements differ: HDF5 and ADIOS2 share the ranks' cores, PDC uses reserved cores. The placement study
  (8 nodes, VPIC-IO, 2:1) has shared, SMT and reserved for all three.
- App rows without timestamps (EQSIM, WarpX, Nyx, DLIO): step = compute + issue + wait + data copies, `total_s` = their
  sum; no separate drain. Llama 3 has 6 steps, the table shows 3.
- Missing: T3-0210 (Nyx, HDF5 async, 1 node). It hung until its time limit twice.
- T2-0351 (Halo + VPIC-IO, HDF5 sync, 16 nodes, 64 ranks per node) failed in the first batch and was run again on
  2026-12-21. Its `compute_alone_s` (26.2 s) came out higher than the compute in its own steps (22.2 s), so its `raw_io_s`
  (6.7 s) is too low: the measured I/O time per step is 10.6 s. Step times and speedups are not affected.
- Outlier: T2-0355 (Halo + VPIC-IO, PDC sync, 16 nodes, 64 ranks per node), step 2 stalled for 137 s.
- PDC on separate server nodes (T1-0106, T1-0131, T1-0156): 4 servers on 1 extra node serve 8 nodes; async steps take up
  to 90 s.
- **GPU kernel + DLIO with PDC is superseded**: the input was stored step by step, so each step read from only a few PDC
  servers. Fixed in 5696520; the 10-step runs use the new layout.
- VPIC-IO + BD-CATS-IO was dropped from the study.
