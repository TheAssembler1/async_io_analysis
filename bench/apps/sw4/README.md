# EQSIM / SW4 for the async I/O study

Matrix rows:
- **EQSIM (SW4)**: HDF5 and PDC, write; 1–128 nodes; 4 ranks per node (one per A100 or MI300A); about 1 GiB per rank per output; 15 outputs.
- **EQSIM restart read**: HDF5 and PDC; async read overlapped with mesh/material setup; 10 steps.

| file | purpose |
|---|---|
| `versions.sh` | pins SW4 `raja`@`e3a889a` (2026-11-18), RAJA v2026.07.0, Umpire v2026.07.1 (merge into `bench/deps/versions.sh`) |
| `build.sh` | builds RAJA and Umpire, clones SW4, applies the patches, runs `make` with `configs/make.inc.$AIO_MACHINE`, installs to `$AIO_PREFIX/sw4/bin/sw4` |
| `configs/make.inc.{perlmutter,tuolumne,local}` | SW4 Make configs: CUDA sm_80, HIP gfx942 (`Makefile.hipcc`), CPU OpenMP |
| `patches/0001-...patch` | async-safe HDF5 checkpoint, per-step timers and CSV, restart-read prefetch (below) |
| `pdc/` | PDC native-API port: `CheckPointPDC.C`, `0002-pdc-hooks.patch`, `DESIGN.md` (design, open points, effort) |
| `gen_input.py` | weak-scaling LOH.1-like deck: write / alone / prep / restart variants, plus `meta.json` |
| `run.sh` | DESIGN.md contract → `aio_launch` → `$AIO_OUTDIR/<id>.csv` and `.steps.csv` |
| `summarize.py` | turns the raw SW4 step CSVs into DESIGN.md result files (same summary columns as WarpX/Nyx) |

## Findings about upstream SW4

- **Code and releases.** The newest release tag is v3.0 (2023-07). `master` holds the CPU code
  (last commit 2023-12). The GPU (RAJA CUDA/HIP) code is on the `raja` branch, active through
  2026-11. A CMake rewrite, `unified-backends` (`SW4_BACKEND=CUDA|HIP`), was validated with
  CUDA on Perlmutter in 2026-10; its "HIP remains to be tested".
  https://github.com/geodynamics/sw4 (branches `raja`, `unified-backends`;
  `doc/unified-backends-validation.md` on `unified-backends`)
- **Build configs.** `configs/make.raja.perlmutter.gcc` covers nvcc + PrgEnv-gnu, sm_80,
  staged MPI buffers and `MPICH_GPU_SUPPORT_ENABLED=0`. `configs/make.rzadams` covers MI300A:
  hipcc, `gfx942:xnack-:sramecc+`, cray-mpich + `mpi_gtl_hsa`. `FRONTIER.INSTALL.txt` gives
  the HIP recipe: RAJA, Umpire, PROJ, then `make -f Makefile.hipcc`. I found no NERSC- or
  LLNL-hosted SW4 build page. The in-repo configs are the reference.
- **HDF5 features.**
  - `checkpoint ... hdf5=1` writes one shared file per checkpoint (`CheckPoint.C`).
  - `ssioutput` / ESSI writes velocity volumes over time (`ESSI3DHDF5.C`).
  - `sfileoutput` writes the material model.
  - `image ... hdf5` writes 2-D planes; rank 0 gathers and writes them.
  - `rec ... hdf5` writes SAC-HDF5 receivers.
  - SW4's own (non-HDF5) checkpoint uses `Parallel_IO`, which is plain MPI-IO / POSIX. That
    path is not used here.
- **Existing async support.** `-DUSE_HDF5_ASYNC` (Houjun Tang, 2021, commits 8c2aa26 and
  bfd827a) switches the checkpoint and ESSI calls to `H5*_async` with an event set.
  `H5ESwait` runs at the next checkpoint and at the end of `solve()`. Under that flag,
  `main.C` requests `MPI_THREAD_MULTIPLE`. ExaIO (HUG 2022) lists EQSIM as "developed code to
  integrate asynchronous I/O for checkpointing". The async VOL paper (Tang et al., IEEE TPDS
  33(4) 2022) evaluates VPIC-IO, BD-CATS, Nyx and Castro, not SW4. I found no SW4 async I/O
  paper.
  - https://www.hdfgroup.org/wp-content/uploads/2022/06/2022-06-ExaIO-Project-HUG-Europe.pdf
  - https://sdm.lbl.gov/~sbyna/research/papers/2021/2021-TPDS-Tang-async-IO-HDF5.pdf
  - https://www.hdfgroup.org/wp-content/uploads/2021/10/HUG21-EQSIM.pdf (EQSIM HDF5: ZFP, SAC-HDF5, rupture HDF5)
- **Bug in upstream async checkpointing (verified here).** `write_checkpoint_hdf5` reuses and
  then `delete[]`s its one buffer right after `H5Dwrite_async`. vol-async copies write buffers
  only when built with `ENABLE_WRITE_MEMCPY=ON` (default OFF; vol-async
  `docs/source/example.rst`). With a default vol-async v1.9 build, the `Um0` dataset in the
  checkpoint held wrong data: 161,376 of its values differed from the sync file. Patch 0001
  fixes this by keeping one buffer per dataset until the `H5ESwait`; after the fix the async
  file is bitwise equal to the sync one. `bench/deps` builds vol-async with
  `ENABLE_WRITE_MEMCPY=ON`, which also hides the bug, but adds a ~1 GiB host memcpy to the
  issue time.
- **Other upstream async gaps.**
  - ESSI (`ssioutput`) calls `H5ESwait` inside every flush (`write_progress`), so image output
    is effectively synchronous even with the async VOL.
  - The restart read is synchronous and happens in `solve()`, after all setup.

## Patch 0001 (applies to `raja`@e3a889a; verified in this container)

What it changes:
- `CheckPoint::pack_checkpoint` migrates managed memory to the host with an explicit
  `cudaMemPrefetchAsync(cudaCpuDeviceId)`, syncs, packs every field into its own buffer, then
  prefetches back to the device. On MI300A nothing migrates. `AIO_SW4_PREFETCH=0` disables
  the explicit prefetch. The time is reported as `datamove_s`.
- Buffers are freed in `finalize_hdf5()` after `H5ESwait`. That wait is timed as `io_wait_s`.
- HDF5 file access uses a dedicated duplicated communicator, so the async VOL's background
  collectives never share `MPI_COMM_WORLD` with the solver. Without it, the async restart
  deadlocked here.
- Restart: `CheckPoint::prefetch_restart_hdf5()` is called in `EW::setupRun` right after
  `assign_local_bcs()`, which is the earliest point the windows are known. It issues
  `H5Dread_async` into staging buffers. `read_checkpoint_hdf5()` waits and scatters.
  `AIO_SW4_RESTART_PREFETCH=0` keeps the original synchronous read.
- `src/AioStepLog.h` plus hooks in `solve.C` write the DESIGN.md per-step CSV when
  `AIO_SW4_STEPS_CSV` and `AIO_SW4_INTERVAL` are set:
  - compute = interval wall time minus time inside output calls.
  - issue = output-call time minus wait and datamove.
  - wait = the `H5ESwait` that completed that row's checkpoint.
  - bytes = checkpoint bytes, summed over ranks.
  - A restart run writes one row with step 0: the setup time that overlapped the read, plus
    the read's issue, wait and datamove.

Verified on the CPU build (Open MPI 4.1, HDF5 1.14.6, vol-async v1.9, RAJA OpenMP):
- builds;
- the sync and async checkpoints are bitwise identical;
- a sync or async restart followed by 5 steps is bitwise identical to a continuous run;
- CSV bytes match `gen_input.py`'s prediction exactly;
- `build.sh` and `run.sh` work end to end (`AIO_MACHINE=local`: write sync/async, read sync/async).

Not verified: anything on a GPU. That includes nvcc/hipcc compilation of the patch, the CUDA
prefetch calls, and the Perlmutter/Tuolumne make.inc files.

## Problem sizing (`gen_input.py`)

- The deck uses LOH.1 material and source, h = 50 m, depth about 17 km, supergrid 30, and one
  Cartesian grid.
- SW4 decomposes only in x and y. Each rank owns a `side × side × nz` column, with side
  chosen so the checkpoint (Um + U, 3 components, double: 48 B per point) is about
  1024 MiB per rank. At 1 node that is 4 ranks (2 × 2), about 25 × 25 × 17 km. At 128 nodes
  it is 512 ranks (32 × 16).
- `--image-mib` takes part of the budget for an ESSI volume. It defaults to 0 because
  `ssioutput` is synchronous (see above).
- Cadence: `AIO_SW4_STEPS_PER_OUTPUT` time steps per output (default 200 — CONFIRM after the
  sync calibration run), or `auto` from the sync-HDF5 baseline summary using `AIO_RATIO`. The
  matrix ratio is "app", so compute per output is fixed by the deck and is identical across
  DMs.

## CONFIRM (needs Noah or the HPC accounts)

1. Build everything on Perlmutter (`AIO_NODE_TYPE=gpu`) and on Tuolumne. Open questions are
   the C++20 flag, the Umpire/camp combination, LAPACK (libsci), gfortran on Tuolumne, and
   hipcc vs amdclang++.
2. GPU memory per rank at about 22.4 M points (`print_hwm` in the SW4 log). The estimate is
   well under 40 GB (A100) and 128 GB (MI300A).
3. Steps per output: the default is 200. Calibrate with T3 sync-HDF5 at 1 and 16 nodes.
4. Whether the restart row's "10 timesteps" means 10 repeated restarts (as implemented) or
   one restart followed by 10 intervals.
5. The image-output share (ESSI, synchronous) and whether to patch ESSI to defer its wait and
   double-buffer.
6. PDC open points: see `pdc/DESIGN.md`.
