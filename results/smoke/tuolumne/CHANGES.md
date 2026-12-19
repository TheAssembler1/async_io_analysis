# Tuolumne smoke results, 2026-12-18

146 configs at 1 and 2 nodes, 2-5 steps, one sample each. Not paper numbers. Columns are as for
results/smoke/perlmutter; start with figdata.csv.

Which build produced which rows:
- `dm=pdc` (54 configs): PDC with `bench/deps/pdc-client-progress-timeout.patch`, i.e. client progress
  thread at HG_Progress timeout 0 ms, sleep 1 ms, the best setting of the sweep on branch perlmutter-jobs.
  `pdc_untuned_figdata.csv` has the same 54 configs with PDC's default (100 ms, 1 ms), for comparison.
- Of these, the 4 STREAM + VPIC-IO configs with placement shared and smt were rerun with the per-placement
  defaults of bench/common/defaults.sh (servers: 0 ms, 1000 us idle sleep, instead of PDC's busy loop). The
  settings of the other 50 (reserved, server-node) are what defaults.sh sets now, so they were not rerun.
  `pdc_server_setting_repeats.csv`: 3 alternating repeats of both server settings. Busy loop to new setting:
  compute 3.8-4.3 to 2.8-3.0 s per step, server CPU about 70% to 6% of a core
  (shared, 1 node, first repeat).
- `dm=hdf5`, `mode=async` (36 configs): vol-async with two use-after-free fixes (bd1a2a0, d75fabd).
  S-sw4-restart-hdf5-async-shared-N2 hung with that library (4 of 5 runs). Its row comes from a run with a
  third fix (ae6f0c0: a queued task was never started), with which 10 of 10 runs passed.
- All other rows: first run, unaffected by either change.

Known problems in single rows:
- PDC sometimes stalls for several seconds in a step; cause not known. With busy servers on shared cores,
  S-stream-vpic-pdc-async-shared-N2 stalled in 4 of 8 completed runs (up to 30 s in a step). With the new server setting it did
  not in 3 repeats (too few to call it fixed), but one S-stream-vpic-pdc-async-smt-N1 repeat had a 6 s step (normally 2 s). The published rows
  for these configs are from runs without a stall. The untuned S-halo-vpic-pdc-async-reserved-N1 also had a 15 s stall.
- S-nyx-hdf5-async-shared-N2 crashed with the old library. With the two fixes it passed 13 of 13 runs, with the third one 10 of 10.
- Wall times of some 2-node reruns were 2-3 times longer than in the first runs while their per-step
  times were similar. Cause not known.
- All `dm=pdc` rows: run before f4766df, so the servers' final write to storage is not in any time (the last flush
  returned before the data was written).
- Rows with reads (BD-CATS-IO, restart read, CosmoFlow, GPU kernel + DLIO, SW4 restart): run before the page cache was
  dropped ahead of timed reads (7dd8e6f, a4f0623), so reads may have come from memory.
- STREAM I/O times (2026-12-19): `io_issue_s` + `io_wait_s` include the time fast ranks wait for slow ranks to finish
  computing, about 1.5-2.2 s per step for STREAM here and little for the other kernels. `figdata.csv` now takes `io_visible_s`
  from the step timestamps; the old sum is in `io_rank_max_s`. `io_s` in `pdc_server_setting_repeats.csv` and
  `pdc_untuned_figdata.csv` still have the old definition.
