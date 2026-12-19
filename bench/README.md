# bench/: building and running the async I/O study

Contract for all workloads: `bench/DESIGN.md`. Pinned versions: `bench/deps/versions.sh`.

## 1. Build the I/O stack (once per machine / node type)

```bash
# Perlmutter (login node). CPU and GPU nodes get separate prefixes (GPU links the CUDA GTL).
AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu J=32 bench/deps/build_deps.sh
AIO_MACHINE=perlmutter AIO_NODE_TYPE=gpu J=32 bench/deps/build_deps.sh
# Tuolumne (login node; PrgEnv-cray by default, AIO_PRGENV=gnu to switch)
AIO_MACHINE=tuolumne J=32 bench/deps/build_deps.sh
# Workstation / container smoke stack (Open MPI or MPICH on PATH)
AIO_MACHINE=local AIO_PREFIX=$HOME/deps-local J=4 bench/deps/build_deps.sh
```

Components: argobots hdf5 vol-async adios2 libfabric(local only) mercury pdc h5bench. Pass names to
build a subset. Trace-mode builds (only on request): darshan vol-async-trace pdc-timing. Each one logs to `$AIO_PREFIX/logs/<c>.log` and writes `$AIO_PREFIX/.ready-<c>`
when it succeeds. A rerun skips a component whose pin is unchanged; `FORCE=1` rebuilds it.
The default `AIO_PREFIX` comes from `bench/machines/<machine>.sh`.

## 2. Generate job scripts from the run matrix

```bash
export AIO_ACCOUNT=<NERSC project | LLNL bank>   # or pass -A / --bank at submission
python3 bench/common/matrix.py --out jobs --machine perlmutter --priority P1
python3 bench/common/matrix.py --out jobs --machine tuolumne --tier 1 --workload '~VPIC'
```

This writes one script per batch job (grouped by the matrix's "Starts new batch job" column)
under `jobs/<machine>/`, plus `jobs/index.csv`. Use `--per-config` to get one script per config.
Perlmutter scripts are sbatch files (`-C cpu|gpu -q regular`). Tuolumne scripts are flux batch
files (`-q pbatch --exclusive`). Nothing is submitted for you: run `sbatch jobs/perlmutter/X.sbatch`
or `flux batch jobs/tuolumne/X.flux` yourself.

## 3. Inside a job

Each config runs `bash $AIO_ROOT/<workload>/run.sh` with the DESIGN.md variables exported. It
also gets `AIO_WORKLOAD`, `AIO_KERNEL` (dgemm|stream|halo|...), `AIO_PATTERN`
(vpic|bdcats|restart|dlio|app), `AIO_NODE_TYPE`, `AIO_BASELINE_ID` and `AIO_REGIME`.
A run.sh does:

```bash
source "$AIO_ROOT/bench/common/launch.sh"
aio_launch "$exe" --steps "$AIO_STEPS" ...       # srun / flux run / mpiexec + binding + DM env
```

`aio_launch` creates and stripes `$AIO_DATADIR` (HDF5: 2 x nodes stripes of 16M; ADIOS2/PDC: 1 x 16M,
skipped when the directory is not on Lustre). It exports the DM environment:
- HDF5: `HDF5_VOL_CONNECTOR`, `HDF5_PLUGIN_PATH`, `HDF5_ASYNC_EXE_DCLOSE`, `MPICH_MPIIO_HINTS`.
- ADIOS2: `AIO_ADIOS2_PARAMS`, a `k=v;...` list of BP5 parameters the workload passes to `IO::SetParameters`.
- PDC: `PDC_TMPDIR`, `PDC_DATA_LOC`, `HG_TRANSPORT`. It starts `pdc_server` in the allocation
  (4 per node) and stops the servers on exit.

`bench/common/aio_bind.sh` pins every process for the placement:
- shared: the async thread runs on the rank's core.
- smt: the async thread runs on the core's SMT sibling.
- reserved: the async thread runs on an idle paired core.
- server-node: PDC servers run on extra nodes.

It exports `AIO_MAIN_CPU`, `AIO_ASYNC_CPU` and `AIO_BIND_CPUS`. For async HDF5 it also sets
`ABT_SET_AFFINITY`. Useful switches:
- `AIO_BIND_VERBOSE=1` prints each process's binding.
- `AIO_DRYRUN=1` prints the launch commands without running them.
- `AIO_KEEP_DATA=1` keeps `$AIO_DATADIR`.
- `aio_launch -n 1 <tool>` runs a single-rank helper.

## 4. Collect

```bash
python3 bench/common/collect.py --outdir $PSCRATCH/async_io/results -o results.csv --steps
```

This joins every `<config>.csv` with the matrix columns and the job's return code. With `--steps`
it also writes `results.steps.csv` with all per-step rows.

## 5. Root-cause data (why a result happens)

Every config also writes, per node, `$AIO_OUTDIR/<config>.node<host>.{samples,node,cpu}.csv.gz`,
`.threads.csv`, `.gpu.csv` (GPU nodes), `.sampler.json`, plus `<config>.env.json` and
`<config>.bind.csv`. Signals and meaning: DESIGN.md "Root-cause data".

```bash
python3 bench/common/collect.py --outdir $AIO_OUTDIR -o results.csv --steps --why [--why-per-step]
#  -> results.why_threads.csv (phase x thread class: cpu_s, run_delay_s, cpu_s_on_own_main_cpu,
#     write_syscall_bytes, cpus, ...), results.why_node.csv (Lustre llite/osc bytes, dirty /
#     writeback pages, net / CXI, PSI per phase), and a per-config summary on stdout
```

Switches: `AIO_SAMPLE=0` (off), `AIO_SAMPLE_MS` (100), `AIO_SAMPLE_SLOW_MS` (1000: csw, osc,
idle threads), `AIO_SAMPLE_FAST_IO=0` (per-thread write bytes only every slow tick), `AIO_SAMPLE_COMM` (extra process names), `AIO_SAMPLE_CXI` (CXI counter names),
`AIO_ENV_SNAPSHOT=0`.
Trace mode for a traced subset: `AIO_TRACE=darshan,adios2,asyncvol,pdc,gpu` or `all`
(-> `$AIO_OUTDIR/trace/<config>/`). Build the trace variants once:
`bench/deps/build_deps.sh darshan vol-async-trace pdc-timing`.

## Local smoke test

```bash
export AIO_MACHINE=local AIO_PREFIX=$HOME/deps-local AIO_DM=hdf5 AIO_MODE=async AIO_PPN=4
source bench/common/launch.sh
aio_launch h5bench_write vpic.cfg "$AIO_DATADIR/vpic.h5"   # h5bench VPIC-IO, async VOL
```
