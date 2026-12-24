# Major outliers among the Perlmutter points used in the paper figures

Data: `../../perlmutter-10step/` (the compact table's figure groups heatmap_8n, placement, strong_16n,
weak+strong_16n, weak, apps, reads, gpu_dlio and sensitivity, plus rep2-heatmap and rep2-gpu). Labels:
**MEASURED** (from CSVs and raw files) and **INFERRED** (my reading). Rerun cost = `job_wall_s` x compute nodes
(main CSV), for the configs named.

## Checks

1. **Repeats.** Flag if the speedup or a steady mean differs by more than 10% between runs (`heatmap_repeats.csv`,
   `gpu_repeats.csv`).
2. **Trend.** Flag if the speedup is more than 8-10% off the mean of its two neighbours along ppn, nodes, ratio or
   MiB, and off each neighbour by more than 8%.
3. **One bad step.** Recompute the steady speedup with the single worst step removed (sync and async), and flag a
   change above 3%. Also flag steady CoV above 8% and more than 3x the figure/DM median. Each flagged step was
   traced in `ranks.csv` on Perlmutter to see whether one host or all of them were slow.

`outliers.csv` lists the ranked results with config IDs, value, expected value, evidence, cause and rerun cost.

## Ranked list

| # | point (figure) | IDs sync / async | value → expected | cause | rerun? | node-h |
|---|---|---|---|---|---|---|
| 1 | HDF5 16 nodes, ppn 16 (strong_16n): DGEMM, STREAM, Halo, plus Halo ppn 64 | T2-0025/0026, T2-0061/0062, T2-0139/0140, T2-0145/0146 | DGEMM 0.942 → 0.870; STREAM 1.004 → 0.964 (above 1.0 only because of this); Halo 0.879 → 0.867; Halo ppn64 0.829 → 0.777 | sync step 7 takes 7.6-16.7 s too long on **every** node | probe: rerun T2-0025 once | 1.96 (all four sync: 6.87) |
| 2 | Heatmap 8 nodes, 0.1:1, HDF5 (heatmap_8n): STREAM, Halo | T1-0045/0046, T1-0070/0071 | run 1 vs run 2: 0.815 vs 0.943 (14.6%), 0.794 vs 0.896 (12.1%) | same sync step-7 stall (+16 s in STREAM run 2; +9.7 s in both Halo runs), plus HDF5 async step noise | yes: a third run, then use the median | 0.52 + 0.58 = 1.10 |
| 3 | Placement 8 nodes, DGEMM HDF5 SMT sibling | T1-0008-N8 / T1-0001 | 1.232 (sd 3.34) → 1.311 without step 8 | async step 8 +9.5 s on all 8 nodes (the write issued in step 7); no repeat exists | yes (cheap) | 0.55 |
| 4 | 16 nodes, Halo ADIOS2 ppn 4 (strong_16n) | T2-0129 / T2-0130 | 0.871 (sd 3.32, neighbours 0.07-0.2) → 0.911 | one step +9.4 s: every rank's halo MPI time +9.3 s, stencil normal; a network/MPI stall, not the DM, no slow node | yes, async only (or drop the step) | 1.57 (pair 3.05) |
| 5 | Llama 3 8B, 1 node, HDF5 write (apps) | T3-0081 / T3-0082 | 0.887 vs 1.285 at 2 nodes | async write steps 38-51 s on every step vs sync 33-38 s; async sd 19.2 s; the only app point without a repeat (rep2 T3-0082 has no results); probably real | yes, to confirm (GPU nodes) | 0.91 |
| 6 | Halo HDF5 ppn 4 sync baseline (strong_16n raw I/O, ideal%) | T2-0127 | raw compute 22.77 vs 19.7 in-loop | bad standalone-compute measurement; raw_io 6.70 instead of 9.75; speedup unaffected | no: use the in-loop compute | 0 |
| 7 | PDC ppn 1, 16 nodes, all three workloads | T2-0005/0006, T2-0041/0042, T2-0119/0120 | sync sd about 8 s | steps grow 45 → 65 s (sync) and 42 → 56 s (async) over the run; repeatable across workloads; not memory | no: add a caveat that 1.15-1.20 depends on run length | 0 |

Full recommended set (rows 1-probe, 2, 3, 4-async, 5): 1.96 + 1.10 + 0.55 + 1.57 + 0.91 ≈ **6.1 node-h**
(5.2 CPU, 0.9 GPU). Rerunning every row-1 sync baseline as well brings it to about 11 node-h. Per the frozen-settings
rule, these are suggestions to put to Noah, not runs to submit.

## The HDF5 7th-write stall (rows 1-3)

- **MEASURED:** across the HDF5 VPIC-IO sync runs, the slowest steady step is write 7 (steady step 7) in 12 of 39
  runs. That includes the largest spikes: T2-0025 +16.7 s, T2-0061 +14.0 s, T1-0070 +9.8 s (and +9.6 s in its
  rep2), T1-0058-N8 +8.8 s, T2-0145 +8.1 s, T2-0139 +7.6 s, and rep2 T1-0045 +16 s. At 8 nodes and 16 nodes with 32-64
  ppn, the steps also run about 2 s slower from write 7 on (T1-0008/0033/0045, T2-0031/0067). In async runs, the
  same write shows up one step later: T1-0001 +9.5 s, T1-0002 +1.9 s. Each time, every host was slow together
  (`ranks.csv`).
- **INFERRED:** the stall happens at the same write index in configs that write different amounts (64 vs 128 GiB per
  step) and take different time per step (7-30 s). File size, elapsed time or a bad node therefore cannot explain
  it. Something in the HDF5 write path triggers on the 7th write into the shared file (for example a metadata or
  group-structure reallocation). Its size varies from 0 to 17 s. A rerun will likely hit the stall again, at a
  different size. So the more robust fix for figures is a median or trimmed steady mean for HDF5, with a caveat;
  reruns only add samples. The ppn 16 probe (row 1) shows whether the 17 s size repeats.

## Checked and not counted as outliers

- **PDC at 0.5:1 in the heatmap** (T1-0019/0069/0044, speedup 1.24-1.36, async sd 1.0-1.7 s, against about 1.0 at
  0.1:1 and 2:1). Steps alternate 4.3 / 6.3 s (steps 5, 7, 9 slow) in exactly the same pattern in rep2 (spread
  ≤ 3.4%). A deterministic mechanism, not noise; worth explaining in the paper.
- **PDC reads at ppn 4** (T5-0011/0012, 1.195 against 1.385 at ppn 2 and 1.311 at ppn 32). Steady sd ≤ 0.07, and
  ideal% is 87.9 against 86.4 and 86.9. Async efficiency is the same; the ceiling is lower because PDC's sync read
  is faster there relative to the HDF5-calibrated compute.
- **WarpX ADIOS2 at 4 nodes** (T3-0041/0042, 0.840 and 0.876 in the two runs, against about 0.96 at 2 nodes and
  0.87-0.92 at 8). About 7% below its neighbours, under the threshold, and reproduced.
- **Nyx HDF5** (async sd 3.6-4.8 s at every node count): bimodal on every step and repeated, a property of the app.
  **CosmoFlow** steps take about 0.02 s, too short to judge (its 9% repeat spread is noise at that scale).
  **GPU kernel + DLIO**: the sd comes from checkpointing on every second step.
- **STREAM PDC shared core** (T1-0030, 1.026 against 0.83 / 0.82 for DGEMM / Halo). Steady sd is 0.03. It matches
  STREAM absorbing interference on a shared core (as STREAM ADIOS2 does), so it is not a glitch. No repeat exists.
- **HDF5 16 nodes ppn 1** (T2-0001/0037/0115): sync spikes of 8-12 s at steps 4-5, sd 3.3-4.5 s. HDF5 sync at
  1 rank per node is noisy throughout; removing the worst step moves the speedup by only 3.5-4.9%.
