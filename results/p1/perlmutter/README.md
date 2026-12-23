# P1 evaluation runs, Perlmutter

521 configs, up to 8 nodes plus 16-node strong and weak scaling, run 2026-12-18 to 12-20, plus two repeats of
the 8-node heat-map configs. 3 steps each; 10-step runs of all 521 configs were submitted on 2026-12-21 and will go
into their own folder. VPIC-IO + BD-CATS-IO was dropped from the study.

- `p1_perlmutter.summary.csv`: one row per async method next to its sync run, in seconds (made by
  `bench/common/summary_table.py` as of commit e64074a, which explains the columns; the script now reports steady steps,
  first step and last step for runs of any length). `p1_perlmutter.csv`: one row per config.
  `p1_perlmutter.steps.csv`: one row per step. `runs/`: raw per-config files.
  `p1_perlmutter.why_threads.csv`, `.why_node.csv`: CPU, thread and network samples per step and phase for 430 of the
  521 configs (`bench/common/why.py`). Not covered: the apps (their steps have no timestamps) and three sync 16-node
  reads (T5-0069-N16, T5-0107-N16, T5-0109-N16), which ran without the sampler by mistake.
- `p1_perlmutter.repeats.csv`: mean, min and max over the 3 runs (this one and `repeats/rep1`, `repeats/rep2`) of
  the 8-node heat-map configs (DGEMM, STREAM, Halo with VPIC-IO at 2:1, 0.5:1, 0.1:1; GPU kernel + DLIO), default
  placement (`bench/common/repeat_table.py`). Every other config ran once. The repeats ran on 2026-12-20, one after
  the other; repeat 1's DGEMM configs are from a rerun, because a first attempt overlapped repeat 2 on the same files.
- 16-node weak scaling (IDs ending `-N16`): Halo + BD-CATS-IO, Halo + restart read, GPU kernel + DLIO and the apps,
  2:1 or app ratio, default placement; the 8-node configs with 16 nodes. Halo + VPIC-IO at 16 nodes is the strong-scaling
  run with 32 ranks per node. `writer-count-test/`: writers per node.

## Read this before using a number

- **Steps 1, 2 and 3 of an async run are not alike.** In writes, step 3 includes the final drain, a write that no compute
  overlaps. In reads, step 1 includes a read that nothing overlaps and step 3 issues no next read. Only step 2 has both
  the overlapped I/O and its background load. The summary lists all three steps, the drain and the totals.
  `speedup_step2` rests on one step; `speedup_total` includes the I/O that nothing overlaps, so 3 steps understate
  what async gains in a long run at 2:1. At 0.5:1 and 0.1:1 writes can pile up, and then step 2 is too optimistic
  and the drain is real cost.
- **PDC step times leave out `close_server`**, which writes and fsyncs what is still in the servers' memory (own
  columns). PDC sync writes also return before the data is on disk. HDF5 and ADIOS2 flush to storage every step.
- **Default placements differ:** async HDF5 and ADIOS2 share the ranks' cores, PDC uses reserved ones. Only the 8-node
  2:1 writes have all placements.
- **Strong scaling at 1 and 2 ranks per node also changes the writer count**, because writers cannot outnumber ranks.
- Writers per node: HDF5 2 (and 2 stripes), ADIOS2 4, from a test at 8 nodes only. 64 GiB per step, sync, with 8 / 16 /
  32 writers: HDF5 10.7 / 6.6 / 7.1 s, ADIOS2 10.2 / 5.6 / 3.2 s. PDC: 4 servers per node.
- HDF5 reads go direct (`romio_cb_read=disable`). Tuolumne's used collective buffering: do not compare HDF5 reads
  between the machines.
- Apps use their own output interval (ratio `app`): SW4 200, WarpX 10, Nyx 2 time steps. WarpX and Nyx compute only about
  1 s per output, so there is little to overlap. Their step = compute + issue + wait + data copies (no timestamps).
- **PDC in GPU kernel + DLIO is superseded** (all 14 configs here and their repeats). The input object was stored step by
  step, and PDC splits an object over its servers by position, so 1 to 4 of the 8 nodes served each step's reads. Read
  times are too high, the more so with more steps. The benchmark now stores it rank by rank (`bench/gpu/dl_io_pdc.c`):
  a sync read-only step at 8 nodes, 2:1, takes 8.2 s instead of 10.4 s (3 steps) and 17 s (10 steps). HDF5 is not affected.
- GPU kernel + DLIO and Llama: not every step writes a checkpoint, so compare totals, not step 2. Llama has 6 steps
  (the summary shows steps 1 to 3) and its reads come from cache.
- CosmoFlow's 3 steps take about 0.02 s each: too short to show anything. Its rows say `Write`, but it only reads.
- `measured_ratio` uses each data manager's own I/O time. The compute is sized for 2:1, 0.5:1 or 0.1:1 against sync HDF5,
  so ADIOS2 and PDC ratios are higher.
- Timed reads start with the page cache dropped, and PDC's servers are restarted between writing and reading
  (`pdc_close_server_staging_s`: the `close_server` that ended the writing of the input).
- SW4 and EQSIM restart with PDC, and CosmoFlow, were run before the writer and read settings changed. Those settings
  do not apply to PDC; CosmoFlow was not repeated.
