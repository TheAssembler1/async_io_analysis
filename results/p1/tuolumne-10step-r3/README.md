# P1 Tuolumne, 10 steps, third run (r3)

This is a third independent run of the same 188 figure configurations as `../tuolumne-10step-r2`
(101 compact rows), with the same code, settings and job scripts. It ran Dec 22 to 23, 2026 as
23 jobs, and all 188 configs are OK.

`p1_tuolumne_10step_3runs.csv` has steady speedup (steps 2 to 9) for runs 1, 2 and 3, with the
median, min, max and range / median for each row.

Three-run spread of steady speedup (101 rows):
- The median of range / median is 3.4 percent. 10 rows spread by more than 10 percent and 5 by more than 20 percent.
- In 89 rows all three runs fall on the same side of 1.0, or within 0.03 of it.

The widest rows, as runs 1 / 2 / 3:

| Row | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| GPU kernel + DLIO, 8 nodes, HDF5, 0.1:1 | 0.87 | 1.48 | 0.85 |
| GPU kernel + DLIO, 8 nodes, PDC, 0.5:1 | 1.65 | 1.03 | 1.44 |
| Halo, 16 nodes, HDF5, 0.1:1, shared core | 1.13 | 1.02 | 0.78 |
| Halo, 8 nodes, HDF5, 0.1:1, shared core | 0.92 | 1.12 | 0.91 |
| STREAM, 8 nodes, HDF5, 2:1, SMT sibling | 1.45 | 1.43 | 1.16 |
| STREAM, 8 nodes, HDF5, 2:1, reserved core | 1.17 | 1.39 | 1.43 |
| Halo strong scaling, 16 nodes, PDC, 1 rank per node | 1.14 | 1.33 | 1.35 |

Use the median with a min to max bar for figures.
