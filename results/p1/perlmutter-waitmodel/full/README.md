# Full polling sweep (3 shuffled repeats, 10 steps): final

Jobs: `wm2f-pdc-r1..3` (63875354, 63875360, 63875366) and `wm2f-hdf5-r1..3` (63875357, 63875364, 63875368), 1 node,
m2621. Generator: `../pdc-real/gen.py full <rep>` (setting order shuffled per repeat). Results:
`$PSCRATCH/aio_p1/wm2/full`. All 162 runs (16 HDF5 + 38 PDC settings × 3) ended rc 0.

- `final_all.csv`: `../pdc-real/wm2.py` over every run (one row per run, steady steps 2-9).
- `final_agg.csv`: `../pdc-real/agg.py`; per setting the MEAN of the 3 runs, every run's value, and the min-max range.
- `interim_*.csv`: the interim tables of 15:20Z (superseded, kept for reference).
- Prediction outcomes: the "Results" sections of `../hdf5-real/README.md` and `../pdc-real/README.md`.

Compute inflation is the rank-max compute minus compute alone. For PDC it uses `infl_clean_s` (compute alone = mean of
the same repeat's reserved-placement DGEMM runs), because busy shared-core servers also slow the in-launch alone
measurement (see `../pdc-real/README.md`, "Compute-alone fix"). The prediction `pred_infl_s` is the CPU that other
threads took on the slowest rank's core during compute.

**Per-run check.** Of the 81 DGEMM runs, 75 have |measured − predicted| ≤ max(0.3 s, 15%). The 6 others are all PDC
client loops with 10 µs and 100 µs sleeps (+1.6 to +1.7 s and +0.6 to +0.7 s, every repeat), the case the
predictions named in advance (wakeup cost not in the CPU count).

No setting was rerun. The widest spread is HDF5 `y1ms` with DGEMM (inflation 4.62-5.94 s, overlapping `y10us` and
`y100us`); its prediction tracks it run by run (5.07 s mean predicted vs 5.21 s measured).
