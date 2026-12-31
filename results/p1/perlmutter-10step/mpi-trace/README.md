# Where the ranks wait during an HDF5 collective write (Perlmutter, 1 node)

These runs are trace runs. Their IDs end in `-trace` and they are kept out of every timing table and figure.

**Setup**
- Config T2-0073 (Halo + VPIC-IO, HDF5 sync, 1 node x 32 ranks, 256 MiB per rank, 2:1), 3 steps.
- Compute is sized from the 10-step calibration file.
- Binding is the normal one, and the Cray MPI-IO hints are those of the main runs (2 aggregators per node, collective buffering).
- Jobs: 63666944 for the runs below except gdb, and 63706738 for gdb.
- `MPICH_MPIIO_TIMERS=1`, `MPICH_MPIIO_STATS=1`, `MPICH_MPIIO_AGGREGATOR_PLACEMENT_DISPLAY=1`.

| run | what |
|---|---|
| `ref-trace` | no tracer (reference; MPI-IO timers in `runs/T2-0073-ref-trace.log`) |
| `perfA-trace` | `perf record -g` on rank 0 (writer) and rank 8 (non-writer) |
| `straceB-trace` | `strace -f -c` on rank 8 |
| `stracettB-trace` | `strace -f -tt -T` on rank 8 (syscall counts + a 40k-line sample taken during a write) |
| `perfC-trace` | as A with `MPICH_OFI_CQ_STALL=1 MPICH_OFI_CQ_MIN_PPN_PER_NIC=1` |
| `gdb-trace` | `gdb -batch "thread apply all bt"` on ranks 0 and 8, about every 1.5 s (`gdb/`) |

**Limits on the compute nodes** (`node_limits.txt`)
- `perf_event_paranoid` = 2 and `kptr_restrict` = 1. So perf samples `cycles:u` only, and kernel addresses show unresolved.
- ptrace works, so strace and gdb ran without a workaround.
- In the perf data the user stacks stop at `__sched_yield`, because libc has no frame pointers. That is why I also ran the gdb sampler, which gives full stacks.

## Findings

1. **Writers are ranks 0 and 1** (aggregator placement display: `AGG 0 = rank 0`, `AGG 1 = rank 1`).

2. **Where the non-writers wait in a write** (gdb on rank 8, the samples taken during I/O). They wait in two places, both inside
   `H5Dwrite -> H5FD__mpio_write_selection -> PMPI_File_write_at_all -> ADIOI_CRAY_WriteStridedColl`:
   - **`MPI_Barrier`** (`MPIR_CRAY_Barrier -> MPIDI_Cray_shared_mem_coll_bcast -> sched_yield`): 23 of the 34
     I/O samples. This is the wait for the writers to finish `pwrite` (`MPICH_MPIIO_WRITE_EXIT_BARRIER=1`, the default).
   - **`MPI_Waitall`** in `ADIOI_CRAY_W_Exchange_data` (`MPID_Progress_wait -> sched_yield`): 11 samples. This
     is the wait while the aggregators pull the rank's data over CMA (`process_vm_readv`, done by the writers).

   The MPI-IO timers agree. For all ranks, "wait for coll" (Level 2, `coll.3`) is 42% of the collective write time,
   up to 688 M ticks on one rank. The writers spend 70% in `file write` (`pwrite64`) and 26% in `data send`.

3. **Cray MPICH's wait loop calls `sched_yield` on every turn.** rank 8 makes 772k `sched_yield` calls over the run
   (`strace_c.r8.txt`; 626k in the `-tt` run), which is 88% of its syscall time. Its other syscalls are
   `process_vm_readv` (14k) and next to nothing else: there are no `futex`, `poll`, `nanosleep` or `ioctl` waits.
   No other thread is runnable on that CPU, so the yield returns at once. The rank's CPU stays busy for the whole
   wait:
   - Non-writers: main-thread CPU / I/O time = 1.00 (98% under strace). That is about 2 voluntary context switches
     per step.
   - Writers: 0.96, because they spend most of it in the kernel inside `pwrite64`.

   From the perf data, the non-writer's cycles in the I/O phase are about 72% kernel (the `sched_yield` syscall)
   and 28% user (the libmpi progress loop): rank 8 had 4.4e9 user cycles in 6.47 s of CPU.

4. **`MPICH_OFI_CQ_STALL=1` does not lower the non-writers' CPU.** CPU / I/O time is 1.00 in both A and C, and the I/O
   time per step is the same, 6.65 s. On one node all of this traffic goes through shared memory and CMA, not the
   NIC completion queue, so the OFI CQ settings never come into play. A multi-node run would be needed to see an
   effect on the NIC path.

5. **The gdb sampler perturbs the run, and its compute-phase samples are an artifact.** It stops rank 0 or rank 8
   for a moment each time:
   - The other rank then waits in miniGhost's `MPI_Allreduce`, again with `sched_yield`, and this shows in the
     compute-phase samples.
   - gdb also slowed the I/O phase, to 14.8 s per step.

   The I/O-phase stacks are not affected, apart from their timing.

So for the model: a non-writer rank in a sync HDF5 collective write is a busy waiter with d ≈ 1 (it spins in
`sched_yield`). Nothing else runs on its core in the sync case, so the wait costs no compute there. Async HDF5
waits are another matter (see `../../perlmutter-waitmodel/` for what a waiting thread costs a compute thread on the
same core).

## Files
- `runs/`: per-run summary, steps, per-rank (CPU time and counters per phase), binding and log. The ref log has the
  full MPI-IO timer and statistics block.
- `perf/`: `perf report` text per run and rank. `*.dso.txt` is by shared object, `*.sym.txt` by symbol,
  `*.report.txt` / `*.callgraph.txt` are with call graphs.
- `strace/`: `-c` summary, syscall counts of the `-tt` run, and a gzipped `-tt -T` sample from inside a write.
- `gdb/`: raw stack samples (`=== <unix time>` per sample).
- `wrap.sh`, `wrap_gdb.sh`, `trace.sbatch`, `gdb.sbatch`: how it was run.
- Paths are shown as `$PSCRATCH` / `$HOME`.
