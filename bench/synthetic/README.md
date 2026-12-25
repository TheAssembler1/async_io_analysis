# Synthetic workloads (compute kernel x I/O pattern)

`run.sh` runs one run-matrix row through `src/aio_bench` (see the header of run.sh for the
environment and the workload table, and `src/kernels/SOURCES.md` for the kernels).

## What each pairing does per step

| pattern | HDF5 (+ async VOL) | ADIOS2 BP5 | PDC |
|---|---|---|---|
| VPIC-IO write (`vpic`) | shared file, group `Timestep_s`, 8 1-D datasets (x,y,z,id_1,id_2,px,py,pz; 6 float + int + float), one contiguous block per rank; `H5Dwrite_async`; async waits step s-1 before issuing s; durable flush (sync: per step; async: in the wait, since the async VOL runs `H5Fflush` blocking) | one variable per field, one ADIOS step per step, deferred `Put`; async = `AsyncWrite=Guided` with Enter/ExitComputationBlock around compute | one object per field per step (`PDCobj_create_coll`), one region per rank per object, `PDCregion_transfer_start_all`; async waits before next step |
| BD-CATS-IO read (`bdcats`) | `H5Dread_async` of all 8 fields of the staged file; async: step s+1 is issued (prefetch) before compute of step s | streaming BeginStep/EndStep; async: deferred `Get` + Threads=4, MaxOpenFilesAtOnce=512 (reads happen at EndStep, in ADIOS2's threads); sync: `Get(Sync)`, Threads=1 | `PDCobj_open_coll` + region transfer `PDC_READ`; async: started for step s+1 before compute of step s |
| restart read (`restart`, Halo only) | read checkpoint s (1 double array) issued before the miniGhost step, waited after it | as BD-CATS (BeginStep + deferred Get before compute, EndStep after) | transfer started before compute, waited after |
| VPIC-IO + BD-CATS-IO (`vpic+bdcats`) | write of step s+1 issued, then step s is read (same file) while it is in flight; read time is the "compute" segment | not supported | same with PDC objects |

## Compute sizing (common across data managers)

1. Pass 1 (`<key>.io.csv`): sync HDF5, no compute -> base I/O time per step `t_io_step`.
2. Pass 2 (`<key>.units.csv`): sync HDF5 with the kernel, `--ratio $AIO_RATIO --io-from pass1`:
   `tcomp = ratio x t_io_step`; aio_bench calibrates the number of kernel work units whose
   standalone (all ranks, no I/O) time is `tcomp` and records `units`. If the config being run is
   the sync HDF5 one, that run is pass 2.
3. All other DMs / modes: `--units-from <key>.units.csv` (no recalibration).

`<key>` = machine, kernel, pattern, nodes x ppn, MiB/rank, ratio; files live in
`$AIO_CALIB_DIR` (default `$AIO_OUTDIR/calib`), or give `AIO_UNITS_FILE` explicitly.

## Output

`$AIO_OUTDIR/<config>.csv` (one summary row; `t_alone` = compute alone, `t_comp` = compute in
the loop, `t_io_issue` / `t_io_wait`, `t_read_alone` for VPIC-IO + BD-CATS-IO) and
`$AIO_OUTDIR/<config>.steps.csv`:
`step,rank_max_compute_s,compute_alone_s,io_issue_s,io_wait_s,datamove_s,bytes`
(each a max over ranks; base compute = compute_alone_s, compute inflation =
rank_max_compute_s - compute_alone_s; base I/O = the sync run's io_issue_s + io_wait_s, I/O
inflation = async/other run minus that; the final drain + close is in the last step's io_wait_s).

## Root-cause columns

Appended after the DESIGN.md columns of `<config>.steps.csv` (one row per step, aggregated over
ranks as stated), repeated per rank in `<config>.ranks.csv` (`step,rank,host,pid,...`, one row
per step x rank; `AIO_RANKS_CSV=0` disables it), and averaged over steps 1.. (step 0 = warm-up)
in the summary `<config>.csv`. The GPU driver (`bench/gpu/gpu_dlio`) writes the same timestamp,
counter and `io_memcpy_bytes` columns plus its bandwidth columns. Code: `src/aio_metrics.[ch]`.
An empty field means "not available / not applicable" (never 0).

**Phases.** *compute* = the kernel interval (aio_bench: kernel + output + ADIOS2 computation-block
hooks; gpu_dlio: `gpu_bs_run`). *io* = everything else in the step (issue, wait, barrier; reads of
VPIC-IO + BD-CATS-IO; gpu_dlio: batch read, H2D, D2H, checkpoint). In aio_bench the final
drain + close belongs to the last step's io phase (as `io_wait_s`); in gpu_dlio it is `t_final`.

**Counters** are read only at phase boundaries: 4 snapshots per step, each = 2 `clock_gettime`
(thread + process CPU clock) + `getrusage(RUSAGE_THREAD)` + one `read()` of a perf event group
(~1 us per snapshot here). perf events come from `perf_event_open` on the main thread (no PAPI):
kernel+user counting if allowed, else user-space only (`perf_event_paranoid >= 2` without
CAP_PERFMON; then context switches / migrations come from getrusage only). If an event cannot be
opened (no PMU in a VM, paranoid 3, seccomp) its columns stay empty; rank 0 logs once
`[metrics] counters: perf-hw+sw | perf-sw | rusage | off`, also written to the `counters` column.
`AIO_COUNTERS=0` turns all counters off (timestamps, halo split and DM columns remain).

`AIO_ISSUE_BARRIER=1` (diagnostic, off by default; restart pattern only) adds an `MPI_Barrier` after the read issue and before compute, charged to issue, so the compute interval no longer absorbs issue skew between ranks. Added 2026-12-24 for `results/p1/perlmutter-explain/pdc-restart-read/`.

`AIO_PDC_XFER_LOG=<file>` (diagnostic, off by default; PDC writes) logs when each write step's transfer to the PDC servers completed (rank,step,mode,issue_t,started_t,done_t,joined_t, CLOCK_REALTIME). In async mode a waiter thread calls `PDCregion_transfer_wait_all`; the main thread joins it before any other PDC call. No measurable cost at 1 node. Added 2026-12-25 for `results/p1/perlmutter-explain/pdc-xferlog/`.

`AIO_KERNEL_FORCE=sleep` (control, off by default; run.sh) replaces the workload's kernel, for I/O beside a sleep of the compute's length; pass the units with `AIO_UNITS_FILE`. `bench/common/yield_sleep.c` is an LD_PRELOAD shim that turns `sched_yield` calls of non-main threads into sleeps (`AIO_YS_SLEEP_NS`, `AIO_YS_EVERY`, `AIO_YS_LOG`). Both added 2026-12-25 for `results/p1/perlmutter-waitmodel/{hdf5,pdc}-real/`.

| column(s) | steps-CSV aggregate | the "why" question it answers |
|---|---|---|
| `t_step_start`, `t_compute_start`, `t_compute_end`, `t_io_end`, `t_step_end` | min for starts, max for ends (per rank in ranks CSV) | CLOCK_REALTIME seconds: join key with the per-node sampler (bench/common) -- what did the node (Lustre, NIC, GPU, other threads) do *during* this rank's compute vs I/O phase? `t_io_end` = return of the step's last I/O call or I/O barrier |
| `slowest_rank` | rank with the largest compute time | Is the inflation uniform or one rank/node (look it up in ranks CSV: `host`) -- e.g. the rank sharing a core with a PDC server or the Argobots thread? |
| `main_cpu_s_compute`, `main_cpu_s_io` | max | CPU time the main thread got. compute phase: wall (`rank_max_compute_s`) much larger than main CPU => the rank was *descheduled* (core contention), not slowed on-core |
| `bg_cpu_s_compute` | max | CPU used by all other threads of the process (async VOL Argobots thread, ADIOS2 AsyncWrite thread, Mercury/PDC client and MPI progress threads) *while the kernel ran* = async work that actually overlapped compute. ~0 => the async I/O did not progress during compute (deferred to the wait) |
| `bg_cpu_s_io` | max | background-thread CPU in the I/O phase (work left for the wait; polling/spinning threads show bg CPU ~ wall time) |
| `vcsw_*`, `ivcsw_*` | max | main-thread voluntary (blocked: MPI/IO waits, mutex, e.g. HDF5 global lock held by the background thread) and involuntary (preempted by another runnable thread on the same core) context switches per phase |
| `task_clock_s_*`, `ctx_switches_*`, `cpu_migrations_*` | max | perf software events of the main thread: on-CPU time, switches, migrations to another core (cache/NUMA locality loss when the async thread or a server competes for the core) |
| `cycles_*`, `instructions_*`, `llc_misses_*` | max | perf hardware events (main thread). Empty where no PMU is exposed (this container) |
| `ipc_compute` | sum(instructions)/sum(cycles) over ranks | Lower IPC with I/O than alone (`ipc_alone` in summary) => on-core interference: memory stalls or SMT sibling sharing; same IPC but longer wall => descheduling |
| `llc_miss_per_kinst_compute` | 1000 sum(LLC misses)/sum(instructions) | Cache pollution by the DM's copies / threads (vs `llc_miss_per_kinst_alone`) |
| `kernel_bw_node_gbs`, `kernel_bw_alone_node_gbs` | sum over ranks of per-rank bytes/kernel time, / nodes (alone: same, standalone runs) | STREAM only (STREAM accounting: 24 B per element per Triad sweep, no write-allocate). Achieved memory bandwidth per node with I/O vs alone: a drop explains STREAM's inflation as memory-bandwidth contention with the I/O copies (`io_memcpy_bytes`) and the DM's threads |
| `halo_mpi_s`, `halo_stencil_s` | max | miniGhost split: time in MPI (Irecv/Isend posting, Waitany, Allreduce) vs everything else (pack, unpack, stencil, grid sum). MPI growth => network / progress interference (NIC shared with Lustre/Mercury traffic, delayed peers); stencil growth => core/memory interference. Summary: `halo_mpi_alone_s`, `halo_stencil_alone_s` |
| `halo_allreduce_s` | max | The grid-sum MPI_Allreduce part of `halo_mpi_s` alone (it stays included in `halo_mpi_s`, so face exchange = `halo_mpi_s` - `halo_allreduce_s`). A delayed rank holds up every rank at the next Allreduce, so growth here with flat face-exchange time points at a straggler rather than the network. Summary: `halo_allreduce_alone_s`. Added 2026-12-23; earlier runs do not have it |
| `dm_pending_at_issue` | max | HDF5: `H5ESget_count` of the event set before issuing the step = operations not yet retired by a wait. With wait-before-issue (VPIC-IO async) it is 0 by construction; non-zero shows ops queued behind earlier ones |
| `dm_queued_ops` | max | HDF5: `H5ESget_count` after issuing (operations handed to the Argobots thread this step: group/dataset create, writes, closes); PDC: region transfer requests started |
| `adios_begin_step_s`, `adios_puts_s`, `adios_end_step_s` | max | ADIOS2 time per call. Async: BeginStep blocks while the previous step's background write runs (=> I/O slower than compute); `adios_puts_s` includes an explicit PerformPuts = copy of the deferred blocks into the BP5 buffer (the copy EndStep would make anyway with AsyncWrite); EndStep = metadata aggregation + hand-off. Sync: no PerformPuts (it would force a copy; large deferred blocks are written from the user buffer), EndStep = the whole write. Reads: BeginStep, EndStep (= the deferred Gets) |
| `io_memcpy_bytes` | sum over ranks (like `bytes`) | Estimated bytes the DM copies in the application process (memory traffic competing with STREAM): HDF5 async VOL built with ENABLE_WRITE_MEMCPY = write bytes (copied at issue, main thread), native VOL / reads 0; ADIOS2 async = write bytes (BP5Serializer forces the copy with AsyncWrite), sync 0; PDC = write and read bytes (PDC_REGION_STATIC copies regions into per-server buffers at start and out of bulk buffers at completion, client side; the server's copies are in the pdc_server process). gpu_dlio: HDF5 async checkpoint bytes, PDC batch + checkpoint bytes |
| `counters` | - | which counter set was available |

gpu_dlio only (steps CSV; per rank `h2d_gbs`, `d2h_gbs` in the ranks CSV):

| column | meaning / question |
|---|---|
| `h2d_gbs`, `h2d_alone_gbs` | batch bytes / H2D time of the slowest rank, in the run vs standalone: PCIe (A100) / xGMI-HBM (MI300A) bandwidth lost to concurrent I/O DMA or host memory traffic |
| `d2h_gbs`, `d2h_alone_gbs` | same for the checkpoint D2H (checkpoint steps only) |

Summary-only: `ipc_alone`, `llc_miss_per_kinst_alone`, `main_cpu_s_alone`, `bg_cpu_s_alone`
(background CPU with no I/O = MPI/runtime noise floor), `kernel_bw_alone_node_gbs`,
`halo_mpi_alone_s`, `halo_stencil_alone_s`, `halo_allreduce_alone_s` (standalone reps, mean per rep), `nnodes`.

Overhead: one snapshot costs ~1.0 us (perf-sw: one group read + 2 clock_gettime + getrusage;
CLOCK_REALTIME stamp 0.03 us), 4 snapshots per step per rank; the miniGhost split adds ~2
`clock_gettime` per MPI call (<1 us per miniGhost step). Local check (1 node x 4 ranks, 3 steps,
HDF5 async, 8 interleaved runs each, medians, counters on / `AIO_COUNTERS=0`): STREAM + VPIC-IO
t_comp 0.0164 / 0.0162 s, t_total 0.226 / 0.294 s; Halo + VPIC-IO t_comp 0.0711 / 0.0766 s,
t_total 0.409 / 0.372 s -- differences are run-to-run noise (4 ranks + async threads + sampler on
4 cores), no systematic cost.
