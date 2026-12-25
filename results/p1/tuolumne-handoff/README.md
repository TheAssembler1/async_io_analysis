# Tuolumne handoff (Dec 25 2026)

State of the Tuolumne work when it moved to a new thread. The last time SSH worked was
about Dec 24 04:30 UTC, so the job states below may be out of date. Check the live states with
`flux jobs -a $(cut -d" " -f3 <set>/submitted.txt)`.

All work is under `/p/lustre5/$USER/aio_p1` on Tuolumne. Submit with `flux batch` on bank `uva`,
partition pbatch. pdebug is for short tests only, and chained jobs are not allowed there
(see `news job.lim.tuolumne`). Jobs named `rbench-*` and `euler-*` are Noah's: don't touch them.
The old 3-step `vpic_io_bd_cats` jobs (aio-T1-0175, T2-0357/0361/0365) are held at
urgency 0 on purpose. Leave them.

**Planned outage: Tuolumne down 01/07 0800-2000 Pacific, Lustre5 down 0800-1800.**
Large runs must finish before then.

## Already published (branch claude/project-thread-4fbpas)

| What | Path | Commit |
|---|---|---|
| 10-step, run 1 (501 configs) | results/p1/tuolumne-10step | 8c421365 |
| why tables | results/p1/tuolumne-10step/why | 53f954c2 |
| run 2 (188 configs) | results/p1/tuolumne-10step-r2 | 022a2905 |
| run 3 (188 configs, 3-run csv) | results/p1/tuolumne-10step-r3 | 054a8430 |
| Halo neighbor diagnostic | results/p1/halo-neighbor-diag | 7a8cf58e |
| outlier explanations | results/p1/tuolumne-outliers | d1b08c83 |

bench-setup holds everything up to r3 (merge e1f6b476). Noah approved the merges.

Table tools used for every export are copied here: summary_table.py, compact.py, figdata.py
(step walls, io_visible_s), decomp.py and mapping.py. Per-config outputs are merged into one directory,
and the n16 ID set gets the prefix `N16-`. Repeat points are reported as every run plus mean and min-max,
never a median.

## Code copies on Tuolumne (`aio_p1/`)

- `code-s10`: f3a5094 plus the SMT bind fix. Used by the 10-step, r2 and r3 runs.
- `code-s10gpu`: the same, plus the PDC DLIO input layout fix (5696520).
- `code-diag`: adds the AIO_MG_SPLIT timer (face exchange vs Allreduce).
- `code-scale`: code-s10 plus the Perlmutter halo_allreduce_s / halo_allreduce_alone_s patch (f23670b2).
  Built with `bash -lc 'source bench/machines/tuolumne.sh; make PDC=1 GPU=hip'`, which needs the login
  shell for modules. Used by the scale, fc and xr jobs.

Don't rebuild the shared deps while jobs run.

## Job sets (all in `aio_p1/s10/`, each with `submitted.txt` whose columns are: file name jobid)

### 1. Scaling (`s10/scale`): Noah chose "Up to 128 nodes"

Plan from the coordinator, about 890 node-hours in total:
- two runs (a, b) at 32 and 64 nodes, and one run (a) at 128 nodes;
- small DGEMM weak points at 1, 2 and 4 nodes;
- Halo HDF5 reserved-core points at 1, 2 and 4 nodes.

Go smallest first, and check each scale before submitting the next. If the measured 32- and 64-node times push the
total well past 890 nh, post a new estimate to Noah before 128.

- Generator: `s10/genscale.py N a|b` writes `scale/jobs/{halo,dgemm}_n{N}_{run}.flux`.
  - Each job has 7 configs, taken from the 16-node scripts plus the reserved line. Config IDs are `S{NNN}{run}-<id>`.
  - The 1-, 2- and 4-node Halo jobs keep only sync HDF5 and reserved HDF5.
  - run_config deletes each config's data after it is measured:
    `rm -rf "$AIO_SCRATCH/$AIO_TIER/$AIO_CONFIG_ID" "$AIO_SCRATCH/$AIO_TIER/$AIO_CONFIG_ID-calib"`.
- Environment at submit: `AIO_ROOT=code-scale`, `AIO_RESULTS=scale/results-{a,b}`,
  `AIO_SCRATCH=scale/scratch-{a,b}`, `AIO_CALIB_DIR=s10/calib`.
- Submitted Dec 23 16:25 UTC: 1, 2, 4 and 32 nodes, runs a and b (16 jobs).
  Last known state (Dec 24 ~04:30 UTC): 12 done, 1 running, 3 queued, no failures.
- Cost estimate already posted: 32 nodes about 70 nh per run, 64 about 170, 128 about 400.

**Checking 32 nodes:**
1. Merge results-a and results-b.
2. Make the summary with summary_table.py, then check s_a (async speedup) for Halo and DGEMM against the 16-node values in
   tuolumne-10step.
3. For Halo, split MPI time into face exchange (`halo_mpi_s - halo_allreduce_s`) and the grid-sum Allreduce
   (`halo_allreduce_s`; compute-alone value `halo_allreduce_alone_s`). These are the same columns Perlmutter uses.
4. Check every `.status` has rc 0, and that scratch-{a,b} is empty for finished configs.
5. Post per-scale results with Halo and DGEMM s_a.

**Next:**
- `python3 genscale.py 64 a; python3 genscale.py 64 b`, then submit the 64-node jobs.
- After checking 64: `genscale.py 128 a`.
- Time limits used: small Halo jobs 45m, small DGEMM jobs 80m, 32-node jobs 153m and 134m. Scale the limits for 64 and 128 from the
  measured 32-node runtimes.
- Results go to results/p1/tuolumne-scale (not yet created).

### 2. Fixed-compute sweep (`s10/fc`)

- Workloads: DGEMM, STREAM and Halo, each with VPIC-IO.
- Settings: 8 nodes, 32 rpn, 10 steps. Compute is fixed at the 2:1 / 256 MiB units.
- Sizes: 32, 64, 96, 128, 192 and 384 MiB per rank.
- Methods: HDF5 and ADIOS2, sync and async on a shared core.
- 72 configs in 6 jobs (`fc/jobs/{dgemm,stream,halo}_{s,l}.flux`, from `genfc.py`), about 55 nh, urgency 12.
- Settings at submit: `AIO_UNITS_FILE=s10/calib/tuolumne-<wl>-vpic-N8xP32-256m-r2to1.units.csv`, `AIO_CALIB_DIR=fc/calib`.
  Config IDs are `<id>-F<MiB>`.
- Test passed: units 34023 identical; compute-alone 20.41 vs 20.37 s.
- Last known state: 6 queued.
- When done, export to results/p1/tuolumne-10step-fixedcompute in the same format as tuolumne-10step.

### 3. Outlier reruns (`s10/xr`)

- 6 jobs from `genx.py NAME SRC ID:SUFFIX...`, about 31 nh, urgency 12. Rule: keep the originals and report old and new
  values together, labelled measured, inferred or unknown.
- `halo01_n16`: **done**. Interleaved S A A S gives speedups 0.822 and 0.816 (sync 11.8-12.0 s, async 14.5-14.6 s),
  against 1.13, 1.02 and 0.78 in runs 1-3. Results are in `xr/results-n16`. Not pushed yet: add them to the tuolumne-outliers README.
- `gpu_hdf5`, `gpu_pdc`: pairwise speedups for GPU+DLIO (the swings come from Lustre I/O on one side).
- `halo4_adios2`: order test A S S A for Halo at 4 rpn, ADIOS2.
  - Why: the ADIOS2-async launch's compute-alone time is slower than the sync launch's in 12/12 cases (1-8 rpn, 3 runs),
    all in MPI time, cause unknown.
  - Step 1 of the async run is also slow: speedup 0.90/0.93/0.94; compute 39.1/38.7/38.0 s vs sync 32.8/33.1/32.1;
    MPI 10.7/10.4/9.6 vs 4.4/4.7/3.8.
  - Per-step MPI is flat within 0.3 s, so it is not a stall. It is a launch-level offset.
  - What to check: whether the offset follows launch order or ADIOS2. Compare the compute-alone and step-1 times for each launch.
- `reads_dgemm`, `reads_stream`: a repeat of the read points (in the outliers README, reads are hidden, and HDF5 loses its gain to
  background CPU).
- Last known state: those 5 jobs were queued.
- When done, update results/p1/tuolumne-outliers/README.md and push.

## Watching

`watchall.sh` (copied here) polls scale, fc and xr every 5 minutes. It exits on a non-zero status, on a set
finishing, on a lost login, or after 1h50m. It uses `ssh tuolumne` through an open ControlMaster login.

## Dropped

- The Fig 14 "sync I/O alone" runs: Noah pointed out that a normal sync run already gives the split, because its phases don't overlap.
  Nothing was submitted.
- VPIC-IO + BD-CATS-IO and the PDC separate-server-node placement were removed from the study earlier.
