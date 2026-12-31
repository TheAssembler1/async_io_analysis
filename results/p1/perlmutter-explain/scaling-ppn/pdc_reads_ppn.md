# Why the PDC read speedup at 16 nodes dips at 4-8 ranks per node and rises again at 16-32

Data: `pdc_reads_ppn.csv` (made by `pdc_reads_ppn.py` from `../../perlmutter-10step/p1_perlmutter_10step.summary.csv`;
steady steps 2-9). BD-CATS-IO reads, 16 nodes, 8 GiB per node per step (MiB per rank = 8192 / ppn), compute:I/O 2:1.
Ceiling = sync step / max(compute, sync read), the speedup with perfect overlap and no slowdown. No new runs.

| ppn | compute s | PDC sync read s | read/compute | ceiling | async compute growth s | async exposed wait s | speedup DGEMM / STREAM | ideal % DGEMM / STREAM |
|---|---|---|---|---|---|---|---|---|
| 1 | 17.1 / 16.2 | 39.2 / 38.9 | 2.29 / 2.40 | 1.44 / 1.42 | 0.30 / 1.09 | 16.2 / 13.1 | 1.68 / 1.81 | 117 / 128 |
| 2 | 17.1 / 15.8 | 10.3 / 11.3 | 0.60 / 0.72 | 1.60 / 1.72 | 0.35 / 1.35 | 2.34 / 2.23 | 1.39 / 1.40 | 86 / 81 |
| 4 | 11.0 / 10.7 | 3.96 / 3.96 | 0.36 / 0.37 | 1.36 / 1.37 | 0.35 / 0.76 | 1.17 / 1.18 | 1.20 / 1.16 | 88 / 85 |
| 8 | 7.8 / 7.6 | 3.36 / 3.36 | 0.43 / 0.44 | 1.43 / 1.44 | **0.93 / 0.77** | 0.91 / 0.93 | 1.16 / 1.18 | **81 / 82** |
| 16 | 7.7 / 7.7 | 3.19 / 3.21 | 0.41 / 0.42 | 1.41 / 1.42 | 0.22 / 0.38 | 0.79 / 0.75 | 1.25 / 1.24 | 88 / 87 |
| 32 | 6.3 / 6.4 | 3.23 / 3.21 | 0.51 / 0.50 | 1.51 / 1.50 | 0.17 / 0.61 | 0.78 / 0.79 | 1.31 / 1.23 | 87 / 82 |
| 64 (added Dec 24) | 6.3 / 6.2 | 3.39 / 3.40 | 0.54 / 0.55 | 1.54 / 1.55 | 0.49 / 0.58 | 0.71 / 0.74 | 1.29 / 1.28 | 84 / 83 |

## Why

1. **MEASURED: from 4 ranks per node up, PDC's sync read stays about the same (3.2-4.0 s), while the compute shrinks
   (11.0 → 6.3 s).** The compute is sized from the HDF5 sync read (compute = 2 × the HDF5 read; README "Compute
   sizing"). The HDF5 read gets faster with more ranks per node (5.3 → 3.0 s), so the compute does too. PDC's read
   does not follow: it stays near 3.2 s from ppn 8 on. INFERRED: with 4 servers per node serving the same 8 GiB per
   node, the server side sets PDC's read time, not the number of clients. So PDC's read:compute ratio rises from 0.36
   (ppn 4) to 0.50 (ppn 32), and its ceiling rises from 1.36 to 1.50. **The rise at 16-32 is mostly the ceiling
   rising**, because the anchor (HDF5-sized compute) shrinks under a flat PDC read.
2. **MEASURED: from 1 to 4 ranks per node, the PDC sync read collapses (39 → 10 → 4 s).** That is the fall explained
   in `README.md`: a read 2.3× the compute at ppn 1, 0.6× at ppn 2. The ppn 1 points exceed their ceiling (117-128%)
   because PDC's async read there is faster than its sync read, and the ppn 1 runs never reach a steady state (steps
   grow 45 → 65 s; caveat in `README.md`). They are not comparable to the rest.
3. **MEASURED: the dip at ppn 8 is extra compute growth in the async run.** At ppn 8 the async compute grows by 0.93 s
   (DGEMM), against 0.35 at ppn 4 and 0.22 at ppn 16. Ideal% drops to 81-82, against 85-88 at ppn 4 and 16. Exposed
   wait follows the trend (0.91 s), so the dip is not the read. The cause is unknown (one run per point). The same
   ppn 8 dip shows in STREAM only in ideal%, not in compute growth (0.77 s, similar to ppn 4). INFERRED, unverified:
   server and client placement at 16 cores per rank group could interfere differently at ppn 8.
4. **MEASURED: what async hides is about the same from ppn 4 on.** Exposed wait falls slowly (1.17 → 0.78 s), and
   compute growth stays small (0.2-0.9 s). The achieved fraction of the ceiling is 81-88% throughout. So async
   efficiency is flat from ppn 4 on; the speedup's shape comes from the ceiling (point 1) and the ppn 8 compute growth
   (point 3).

Suggested wording: "PDC's read speedup tracks its overlap ceiling, which depends on the ratio of PDC's read time to
the compute. Compute is sized from HDF5's read, which shrinks with more ranks per node while PDC's server-bound read
does not. So the ceiling, and the speedup, rise again at 16-32 ranks per node. Async PDC achieves 81-88% of its
ceiling at every point from 4 ranks per node up."

The 64 ranks-per-node point (job 63625025, added after the first version of this note) fits: compute stays at
6.3 s, PDC's read 3.4 s, ceiling 1.54, speedup 1.29 / 1.28, 83-84% of the ceiling (MEASURED).
