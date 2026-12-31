# P1 Tuolumne, 10 steps, second run (r2)

This is a second, independent run of the 188 configurations behind the figures (101 compact
rows), with the same code, settings and job layout as `../tuolumne-10step`
(the SMT fix, Spindle off, the per-config guard, and the N16- prefix for configs from the eval matrix).
There are no server-node PDC configs.
It ran Dec 22, 2026 as 23 jobs; all of them completed with 188 configs OK.

Files are as in `../tuolumne-10step`, plus `p1_tuolumne_10step_r1_vs_r2.csv`, which has
steady speedup (steps 2 to 9) for both runs, their mean and the relative difference.

Run to run agreement (steady speedup, 101 rows):
- median relative difference 1.8 percent; 24 rows differ by more than 5 percent, 8 by more than 10 percent
- 99 of 101 rows land on the same side of 1.0 (or within 0.03 of it) in both runs
- The largest differences are in GPU kernel + DLIO at 8 nodes (HDF5 0.1:1 went from 0.87 to 1.48,
  PDC 0.5:1 went from 1.65 to 1.03), Halo HDF5 0.1:1 shared core (0.92 to 1.12),
  STREAM HDF5 reserved core at 2:1 (1.17 to 1.39), and Halo PDC strong scaling at 16 nodes with
  1 rank per node (1.14 to 1.33). Treat these points with a two-run range, not one value.
