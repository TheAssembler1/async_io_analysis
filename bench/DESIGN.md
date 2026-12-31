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
| bench/common/ | `launch.sh` (aio_launch: srun/flux + placement binding + DM env + PDC servers), `stripe.sh`, `matrix.py` (run-matrix row -> job script), `collect.py`; root-cause data: `sampler.py` (per-node /proc sampler), `envsnap.py` (env.json), `why.py` (`collect.py --why`) |
| src/ | aio_bench harness: public kernels (mt-dgemm, STREAM, miniGhost) + I/O patterns (VPIC-IO write, BD-CATS-IO read, restart read) for hdf5/adios2/pdc |
| src/gpu_* + bench/gpu/ | BabelStream (CUDA/HIP) kernel + timed host-device copies, GPU kernel + DLIO pairing |
| bench/ml/ | MLPerf Storage v2 / DLIO workloads (HDF5 format, async checkpoint), PDC port |
| bench/apps/{sw4,warpx,nyx}/ | build scripts, inputs, DM switches, I/O patches |

## Environment contract (every run.sh reads these; defaults in bench/common/defaults.sh)
AIO_MACHINE=perlmutter|tuolumne|local, AIO_ROOT (repo root), AIO_PREFIX (deps install),
AIO_DM=hdf5|adios2|pdc, AIO_MODE=sync|async, AIO_DIRECTION=write|read|mixed,
AIO_NODES, AIO_PPN, AIO_STEPS, AIO_MIB_PER_RANK, AIO_RATIO (compute:I/O, e.g. 2:1),
AIO_PLACEMENT=shared|smt|reserved|server-node (default shared for hdf5/adios2, reserved for pdc;
for pdc, reserved gives both the servers and each client's progress thread idle cores),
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
- PDC progress loops are set per placement in bench/common/defaults.sh (Noah, Dec 18): a loop that shares
  a core with the application gets the low-contention setting (HG_Progress timeout 0 ms + 1 ms sleep;
  client from the knob study on branch perlmutter-jobs, results/perlmutter/knobs*.csv; server checked in
  results/smoke/perlmutter/server_knobs/), a loop on its own core gets the highest-throughput setting
  (server: PDC's busy loop). Client thread has its own core only in reserved; servers in reserved and
  server-node. Override per run with AIO_PDC_CLIENT_PROGRESS / AIO_PDC_SERVER_PROGRESS, never PDC_*.
- Durability (Dec 19): HDF5 (H5Fflush) and ADIOS2 (fdatasync) end every step with the data on the file
  system. PDC returns once the data is in server memory (its design; the servers write it out after 3 s
  idle, without fsync). There is no final flush inside a PDC run (Noah, Dec 19): close_server is the
  final flush. The servers write their cache and fsync their files (PDC_SERVER_FLUSH_FSYNC=1 from
  defaults.sh, bench/deps/pdc-server-flush-fsync.patch) in PDC_region_server_cache_finalize, before they
  answer close_server, so close_server's logged "total close time" is PDC's final write
  (collect.py: pdc_close_server_s, slowest rank of the last call; pdc_close_server_staging_s for the
  call that ended a read config's staging). Report it as a separate column next to the step times.
- Writers per node (Noah, Dec 19), at every node count: HDF5 2 x nodes stripes and cb_nodes (2 MPI-IO
  aggregators per node), ADIOS2 BP5 NumAggregators = 4 x nodes, never more writers than ranks; PDC has
  4 servers per node. The earlier rule (one writer per node) limited the write speed: 64 GiB per step on
  8 Perlmutter nodes, sync, 8 / 16 / 32 writers: HDF5 10.7 / 6.6 / 7.1 s, ADIOS2 10.2 / 5.6 / 3.2 s
  (results/p1/perlmutter/writer-count-test). Same test on 8 Tuolumne nodes: HDF5 10.7 / 10.2 / 11.3 s,
  ADIOS2 9.0 / 5.4 / 3.2 s (results/p1/tuolumne/writer-count-test), so the HDF5 writer count hardly
  matters there; Tuolumne's Lustre has 28 OSTs, the limit on its stripe count. Only 8 nodes were tested. Read inputs are staged with the
  same settings. Compute is sized from the HDF5 time with these settings: use a new calibration folder,
  never one made with the old rule. Overrides for tests: AIO_STRIPE_COUNT, AIO_ADIOS2_PARAMS.
- HDF5 reads (Noah, Dec 19): romio_cb_read=disable, every rank reads its own data, as ADIOS2 and PDC do.
  With the MPI-IO default the data goes through the 2 aggregators per node: 4.95 instead of 3.2 s per step
  (Halo + BD-CATS-IO, sync, 64 GiB per step on 8 Perlmutter nodes). Read calibrations made before are void.
- Fresh application for reads (Noah, Dec 19): a read config never reads data from the memory of the
  processes that wrote it. HDF5/ADIOS2 stage in a separate launch; PDC also restarts its servers from
  their metadata checkpoint after staging (synthetic) and before every SW4 restart, so reads come
  from storage. Page caches are dropped where the machine allows (aio_drop_cache).
- Nothing here submits jobs; scripts generate job files and run locally in `local` mode for smoke tests.

## Root-cause data
Goal: for every result, enough data to say *why* (e.g. "compute was inflated 1.7x because the
Argobots thread used 3.4 s of CPU on the ranks' own cores and the main threads waited 3.4 s
runnable"). Three layers, all joined on absolute CLOCK_REALTIME seconds:

1. In-process (src/, other owner): per step and rank `t_compute_start`, `t_compute_end`, `t_io_end`
   (+ per-phase rusage / perf counters) in `<config>.steps.csv` (max/min over ranks) and
   `<config>.ranks.csv` (step x rank, with host + pid).
2. Per-node sampler (`bench/common/sampler.py`, AIO_SAMPLE=1 default, AIO_SAMPLE_MS=100): one
   process per node for the whole config (`srun --overlap` / `flux exec -r all` / background).
   Finds the workload processes by the `AIO_BIND_ROLE` marker aio_bind.sh exports right before
   exec (any exe name) or by name (AIO_SAMPLE_COMM), and writes `<config>.node<host>.*`.
3. Static context (`envsnap.py`): `<config>.env.json` + `<config>.bind.csv`.

### Profiling overhead policy
The measurement must not cause the slowdown it is explaining.
- **Timed runs** use only layers 1-3. In-process counters cost ~1 us per snapshot, 4 snapshots
  per step per rank (counters are read at phase boundaries only, no sampling interrupts). The
  sampler uses a few percent of ONE core at 100 ms (measured on Perlmutter: 6-8% with 32 ranks on
  a CPU node, 2.5% with 4 ranks on a GPU node) and is pinned (sampler.py `pin_housekeeping`) to
  `AIO_SAMPLE_CPU` or the last usable physical core, at nice 10. For CPU workloads that core is
  never in a rank's group (ranks use the first 1-2 cores of their group); aio_bind.sh warns if a
  binding ever includes it. Its /proc reads touch no workload memory.
- **Overhead control:** `matrix.py --profiling both --config <ids>` runs each selected config
  twice (profiled, then `<id>-noprof` with sampler, counters and per-rank rows off);
  `collect.py --overhead` reports the per-step compute / I/O / step time difference and flags any
  beyond 2 standard errors of the unprofiled step-to-step spread. Plan: one Tier 1 config per
  workload x DM x machine in the first P1 jobs; if any flag, raise AIO_SAMPLE_MS to 200-500 or
  set AIO_SAMPLE=0 for that workload. Local check (2 ranks, hdf5 async, 3 pairs): compute
  -3.3%, -0.7%, +0.9%, none significant (step-to-step CV 9-16%).
- **Trace mode** (`AIO_TRACE`, `matrix.py --trace`: Darshan DXT, async VOL debug log, PDC timing,
  ADIOS2 profiling, nsys/rocprofv3) is heavy. It only runs in separate jobs, under
  `<id>-trace` config IDs, and traced results are never used for timing figures.

| signal (file) | source | the "why" it answers |
|---|---|---|
| per-thread run_s, cpu (samples.csv.gz) | schedstat f1, stat f39 | who used the rank's core during compute: main vs async thread (Argobots ES, BP5 writer) vs pdc_server; `cpu_s_on_own_main_cpu` = CPU taken from that rank's compute core |
| per-thread wait_s (run-delay) | schedstat f2 | was the main thread runnable but not running (core contention) -> compute inflation not explained by memory bandwidth |
| vcsw / nvcsw (slow rows) | status | blocking (locks, MPI, HDF5 global mutex) vs preemption |
| per-thread rchar/wchar/syscr/syscw | /proc/.../task/tid/io | which thread issued the write()/read() syscalls and in which phase (async thread writing during compute = true overlap) |
| minflt/majflt | stat | page-fault cost of staging buffers (ENABLE_WRITE_MEMCPY copies, BP5 buffers) |
| tid=0 process rows -> class short_lived | /proc/pid/stat | CPU of threads that live < one scan (BP5 AsyncWrite per-step thread, Mercury helpers) |
| threads.csv affinity, aff_changes | status Cpus_allowed_list | binding actually in effect per thread (vs intended main/async CPU from aio_bind.sh) |
| node vm_nr_dirtied / vm_nr_written / nr_dirty / nr_writeback, mem Dirty/Writeback | /proc/vmstat, meminfo | did the "write" only reach the page cache (writeback later, possibly during compute) |
| llite vs osc bytes | Lustre client stats | bytes handed to Lustre vs bytes sent to OSTs per phase = how much I/O really overlapped compute |
| PSI cpu/memory/io, procs_running/blocked, per-CPU busy/iowait (cpu.csv.gz) | /proc/pressure, /proc/stat | node-level contention / stalls, OS noise on the job CPUs |
| net / Slingshot CXI counters | /sys/class/net, /sys/class/cxi/*/device/telemetry | PDC client->server and MPI-IO aggregation traffic, pause/backpressure (congestion) during compute |
| GPU util, PCIe rx/tx (gpu.csv) | `nvidia-smi dmon` / `amd-smi monitor`, 1 s, one process per node from aio_bind.sh local rank 0 | GPU busy vs host-device copies competing with I/O |
| env.json / bind.csv | envsnap.py, aio_bind.sh | topology, binding applied per rank, dirty_* thresholds, Lustre striping, versions, perf_event_paranoid |

`collect.py --why` (why.py) cuts every step into compute = [t_compute_start, t_compute_end] and
io = [t_compute_end, t_io_end] (each rank's own windows for its threads when ranks.csv exists),
splits each sampler row over phases by time overlap and sums per phase x thread class
(main / async = busiest non-main thread of a client / helper / pdc_server / short_lived) ->
`<o>.why_threads.csv`, and node counters per phase (+ share of each counter in each phase) ->
`<o>.why_node.csv`. Without the phase columns a config is skipped with a warning.
Resolution: 100 ms rows; phases much shorter than that are smeared (see `sample_coverage_s`).
Context switches and utime/stime/faults of pinned threads are read every AIO_SAMPLE_SLOW_MS
(1 s), Lustre osc stats too.

Sampler overhead (measured; every run records it in `<config>.node<host>.sampler.json`,
`overhead_pct_of_one_core` = sampler CPU / wall, incl. Python start-up): 0.85-0.95% of one
core for the local 4-rank runs (12-51 threads); with 32 ranks x (2 busy + 3 idle) threads,
2.0% of one core at 100 ms (1.7% with AIO_SAMPLE_FAST_IO=0, 1.3% at AIO_SAMPLE_MS=200), i.e.
~0.03% of a core per busy thread per 100 ms tick on a contended 4-core VM. On
Perlmutter (2026-12) it is higher: 5.8-8.2% on CPU nodes (32 ranks, 32-238 threads), 2.4-2.5% on
GPU nodes (4 ranks). The sampler has a core of its own there, so this costs the ranks no CPU time.

Trace mode (`AIO_TRACE=none|darshan|adios2|asyncvol|pdc|gpu|all`, comma list, for the traced
subset only; outputs in `$AIO_OUTDIR/trace/<config>/`):
- darshan: LD_PRELOAD `$AIO_PREFIX/darshan/lib/libdarshan.so` (build_deps.sh `darshan`, 3.4.7
  built against our HDF5), DXT_ENABLE_IO_TRACE=1, DARSHAN_LOGPATH=trace dir. DXT gives
  per-operation POSIX/MPI-IO offsets + start/end times (relative to the log's start_time).
  Darshan 3.4.7 does not wrap the HDF5 `*_async` API, so the HDF5 module stays empty with the
  async VOL; POSIX/MPI-IO records show the async thread's real writes.
- adios2: `Profile=On;ProfileUnits=Microseconds` appended to AIO_ADIOS2_PARAMS; BP5's
  `<name>.bp/profiling.json` (per-rank ES_WriteData, BS_WaitOnAsync, MDAgg ... timings) is copied.
- asyncvol: vol-async v1.9 has no runtime trace/timing switch (only HDF5_ASYNC_EXE_*,
  HDF5_ASYNC_DELAY_MICROSECOND, HDF5_ASYNC_MAX_MEM_MB, ...; ENABLE_TIMING only fills
  H5ES get_exec_time). The compile-time ENABLE_DBG_MSG build (`vol-async-trace` ->
  `$AIO_PREFIX/lib/hdf5_plugin_trace`) logs every VOL call and background `*_fn` task
  entry/exit with gettimeofday() on rank 0 -> `asyncvol.rank0.log` (task timeline of the ES).
- pdc: PDC has no runtime timing env either (PDC_DEBUG = log level; PROFILE_ENABLE needs
  PDC_ENABLE_PROFILING). The `pdc-timing` build (PDC_ENABLE_TIMING; bench/deps/pdc-timing.patch
  fixes an upstream use-after-free in that code) writes `pdc_server_log_rank_<r>.csv` (per-RPC
  start-end, MPI_Wtime relative to server init) and `pdc_server_timings_<r>.csv` (totals).
- gpu: rank 0 of each node runs under `nsys profile --trace=cuda,nvtx,osrt` (Perlmutter) or
  `rocprofv3 --kernel-trace --memory-copy-trace` (Tuolumne).
