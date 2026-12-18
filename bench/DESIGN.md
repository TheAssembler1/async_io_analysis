# bench/ layout and contracts (shared by every benchmark)

Goal: every workload in the evaluation plan (eval_run_matrix.xlsx) is buildable and runnable
on Perlmutter (Slurm, Cray MPICH, A100 + Milan CPU nodes, Lustre $PSCRATCH) and
Tuolumne (Flux, Cray MPICH, MI300A APU nodes, ROCm, Lustre /p/lustre5) with each data manager:
HDF5 1.14.x + async VOL (Argobots), ADIOS2 BP5 (AsyncWrite=Guided), PDC (native API, servers in-job).
Not studied: Lustre, MPI-IO. Storage settings are fixed (see "I-O Config" sheet).

## Directory ownership
| path | contents |
|---|---|
| bench/machines/{perlmutter,tuolumne,local}.sh | modules, compilers, MPI, GPU arch, scratch root, `AIO_LAUNCHER` |
| bench/deps/build_deps.sh | builds argobots, hdf5, vol-async, adios2, mercury(+libfabric/CXI on HPC), pdc, h5bench into `$AIO_PREFIX` |
| bench/common/ | `launch.sh` (aio_launch: srun/flux + placement binding + DM env + PDC servers), `stripe.sh`, `matrix.py` (run-matrix row -> job script), `collect.py` |
| src/ | aio_bench harness: public kernels (mt-dgemm, STREAM, miniGhost) + I/O patterns (VPIC-IO write, BD-CATS-IO read, restart read) for hdf5/adios2/pdc |
| src/gpu_* + bench/gpu/ | BabelStream (CUDA/HIP) kernel + timed host-device copies, GPU kernel + DLIO pairing |
| bench/ml/ | MLPerf Storage v2 / DLIO workloads (HDF5 format, async checkpoint), PDC port |
| bench/apps/{sw4,warpx,nyx}/ | build scripts, inputs, DM switches, I/O patches |

## Environment contract (every run.sh reads these; defaults in bench/common/defaults.sh)
AIO_MACHINE=perlmutter|tuolumne|local, AIO_ROOT (repo root), AIO_PREFIX (deps install),
AIO_DM=hdf5|adios2|pdc, AIO_MODE=sync|async, AIO_DIRECTION=write|read|mixed,
AIO_NODES, AIO_PPN, AIO_STEPS, AIO_MIB_PER_RANK, AIO_RATIO (compute:I/O, e.g. 2:1),
AIO_PLACEMENT=shared|smt|reserved|server-node (default shared for hdf5/adios2, reserved for pdc),
AIO_PDC_SERVERS_PER_NODE=4, AIO_CONFIG_ID (e.g. T1-0001), AIO_OUTDIR (results dir),
AIO_DATADIR (scratch dir for this config; created + striped by launch.sh, removed after).

Each workload provides `bench/<...>/<workload>/run.sh` that uses only these variables, calls
`aio_launch <exe> <args>` from bench/common/launch.sh, and writes
`$AIO_OUTDIR/<config>.csv` (one summary row) and `$AIO_OUTDIR/<config>.steps.csv`
(per step: step,rank_max_compute_s,compute_alone_s,io_issue_s,io_wait_s,datamove_s,bytes).
Time breakdown segments needed by figures: base compute, compute inflation, base I/O,
I/O inflation, (GPU) data movement + data movement inflation.

## Rules
- Use public, well-known codes; pin versions/commits in one place (bench/deps/versions.sh).
- Never hard-code Noah's paths/accounts; account comes from `AIO_ACCOUNT` (Slurm -A / Flux bank).
- Compute time per step is common across DMs (sized from the sync HDF5 baseline, not per-DM).
- Nothing here submits jobs; scripts generate job files and run locally in `local` mode for smoke tests.
