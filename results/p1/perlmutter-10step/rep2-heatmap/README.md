# Second run of the 8-node heatmap (10 steps)

Same 54 configs as the 8-node heatmap in `../` (DGEMM, STREAM, Halo + VPIC-IO; 8 nodes, 32 ranks per node,
256 MiB per rank; ratios 0.1:1, 0.5:1, 2:1; HDF5 and ADIOS2 on a shared core, PDC on a reserved core; each with its
sync baseline in the same job). Same settings and calibration (copied from run 1). Jobs 63708092 (DGEMM),
63708094 (STREAM), 63708096 (Halo), 2026-12-22/23, about 20 node-h in all. All 54 configs rc 0.

- `p1_perlmutter_10step_rep2_heatmap.{csv,steps.csv,summary.csv}`, `runs/`: export of run 2 alone.
- `heatmap_repeats.csv`: `bench/common/repeat_table.py ../p1_perlmutter_10step.summary.csv
  p1_perlmutter_10step_rep2_heatmap.summary.csv`, only the 27 async methods that have both runs (n = 2): mean, min
  and max of each value over the two runs.

Steady-step speedup, spread between runs ((max - min) / mean): median 0.8%; 24 of 27 within 4%. Three above 5%, all
HDF5 on a shared core: STREAM 0.5:1 (0.895-0.944), Halo 0.1:1 (0.794-0.896), STREAM 0.1:1 (0.815-0.943). No method
changes side of 1.0 between runs except DGEMM ADIOS2 0.5:1 (0.995-1.011), PDC DGEMM 2:1 (1.000-1.011) and STREAM
HDF5 2:1 (0.990-1.009), which are within 1% of 1.0 in both runs.
