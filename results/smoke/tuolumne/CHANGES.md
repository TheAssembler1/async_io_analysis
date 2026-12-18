# Tuolumne smoke results, 2026-12-18

146 configs at 1 and 2 nodes, 2-5 steps, one sample each. Not paper numbers. Columns are as for
results/smoke/perlmutter; start with figdata.csv.

Which build produced which rows:
- `dm=pdc` (54 configs): PDC with `bench/deps/pdc-client-progress-timeout.patch`, i.e. client progress
  thread at HG_Progress timeout 0 ms, sleep 1 ms, the best setting of the sweep on branch perlmutter-jobs.
  `pdc_untuned_figdata.csv` has the same 54 configs with PDC's default (100 ms, 1 ms), for comparison.
- `dm=hdf5`, `mode=async` (36 configs): vol-async with two use-after-free fixes (bd1a2a0, d75fabd).
  S-sw4-restart-hdf5-async-shared-N2 hung with that library (4 of 5 runs). Its row comes from a run with a
  third fix (ae6f0c0: a queued task was never started), with which 10 of 10 runs passed.
- All other rows: first run, unaffected by either change.

Known problems in single rows:
- S-stream-vpic-pdc-async-shared-N2 has an I/O time of 25 s per step because of stalls. Of 4 repeats, two ran
  without a stall (about 3.4 s per step) and two stalled for 12-14 s in the last step. The untuned
  S-halo-vpic-pdc-async-reserved-N1 also has a 15 s stall in its last step, so the stalls are not
  specific to the tuned build. Cause not known.
- S-nyx-hdf5-async-shared-N2 crashed with the old library. With the two fixes it passed 13 of 13 runs, with the third one 10 of 10.
- Wall times of some 2-node reruns were 2-3 times longer than in the first runs while their per-step
  times were similar. Cause not known.
