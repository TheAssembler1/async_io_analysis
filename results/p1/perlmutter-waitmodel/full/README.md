# Full polling sweep (3 shuffled repeats, 10 steps): interim

The jobs are `wm2f-pdc-r1..3` (63875354, 63875360, 63875366) and `wm2f-hdf5-r1..3` (63875357, 63875364, 63875368). Generator: `../pdc-real/gen.py full <rep>`. Results are in `$PSCRATCH/aio_p1/wm2/full`.

**Interim, 2026-12-25 15:20Z**
- Done:
  - HDF5 repeats 1 and 2, plus 13 of 16 runs of repeat 3.
  - PDC repeat 1, 32 of 38 runs of repeat 2, and 19 of 38 runs of repeat 3.
  - Every run so far ended rc 0.
- Files:
  - `interim_all.csv`: `../pdc-real/wm2.py` over every finished run.
  - `interim_agg.csv`: `../pdc-real/agg.py`; per setting, the mean, each run's value and the range.
- Final tables follow when all six jobs are done.
