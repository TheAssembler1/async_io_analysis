# P1 evaluation runs, Tuolumne, remaining 16-node configs

All 97 configs, 16 nodes, run 2026-12-21 on code 6556b53 (the same code and settings as `../tuolumne`). 3 steps, one run
each; treat small differences as noise. Together with the 16-node rows of `../tuolumne` this covers all figures up to
16 nodes.

- **Config IDs here are not the IDs of `../tuolumne`**: the two sets come from different matrices and reuse the same IDs.
  Join on the workload, nodes, ranks per node, compute:I/O, data manager, mode and placement columns, never on the ID.
- `p1_tuolumne_n16.table.csv`: one row per config, same columns as `../tuolumne/p1_tuolumne.table.csv` (explained there),
  plus `sync_baseline`, the sync run used for the speedups.
- The placement runs (VPIC-IO, 2:1) have no sync run in this set. Their baselines are the 16-node sync runs in
  `../tuolumne` (same nodes, ranks and data per step, but another job on another day). The default placements at 2:1 are
  also in `../tuolumne`.
- The caveats in `../tuolumne/README.md` apply: step 3 carries the final drain, HDF5 reads used collective read buffering
  (unlike the redone Perlmutter reads), `close_server_s` is in no other column, Llama 3 has 6 steps and the table shows 3.
- T5-0243 and T5-0244 (Halo + BD-CATS-IO, PDC) ran in a later job than their HDF5 counterparts, on the same day.
- **GPU kernel + DLIO with PDC is superseded**: the input was stored step by step, so each step read from only a few PDC
  servers. Fixed in 5696520; the 10-step runs use the new layout.
- PDC on separate server nodes (T1-0094, T1-0119, T1-0144): 2 extra nodes serve 16 nodes.
- CosmoFlow steps take 0.1 s or less, so its speedup means little.
