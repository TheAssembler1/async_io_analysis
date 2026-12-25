# Fig 14 split: rank-to-rank cost, I/O-phase interference, and what async adds (existing data)

Noah, Dec 25: separate how much the ranks slow each other on their own from what async I/O adds. A sync run already
separates the phases (its I/O does not overlap compute), so no new runs were needed. `split.py` writes
`fig14_split.csv` from the main and 32-node tables. Steady steps 2-9; in-loop values are the max over ranks per step.
Weak = 1-32 nodes at 32 ranks per node; strong = 16 nodes at 1-64 ranks per node (its 32-ppn point is the weak
16-node row). Default placement (HDF5 and ADIOS2 on a shared core, PDC servers on reserved cores).

Columns (all seconds per step):
- `compute_alone_s`: the kernel alone, all ranks, no I/O, measured before the timed loop (mean of 3 reps). It
  includes the halo exchange and the Allreduce among the ranks (`halo_mpi_alone_s`), so it is the rank-to-rank cost
  without any I/O.
- `sync_compute_s`: compute in the sync run (I/O done separately, between compute phases). `interference_s` = sync
  compute − compute alone.
- `async_compute_s`: compute in the async run (I/O in the background). `async_added_s` = async compute − sync compute.
- `sync_io_s`: the sync run's I/O phase (issue + wait). `async_exposed_io_s`: what is left visible in async.
- `*_halo_mpi_s`, `*_allreduce_s`: MPI part of compute; the Allreduce alone only in the 32-node runs (newer binary).

## Findings (MEASURED unless marked)

- **Sync compute equals compute alone for HDF5 and ADIOS2** (interference −0.3 to +0.1 s at every point). The
  sync I/O phase leaves no after-effect on the next compute phase. Exception: HDF5 strong 4 ppn shows −3.0 s because
  its standalone measurement is wrong (22.8 s; known, `../outliers/README.md` row 6).
- **PDC sync compute is 0.8-3.1 s above compute alone**, growing with nodes in weak scaling (0.80 → 1.18 s) and largest
  at 1-2 ppn in strong scaling (3.1, 2.8 s). Almost all of it is halo MPI (for example weak 32 nodes: 7.99 s against
  6.86 alone). INFERRED: the co-located PDC servers keep working between I/O phases (their poll loop and server-side
  flush, the hidden server work in the paper), which slows some ranks, and the others wait in the halo exchange.
- **What async adds is almost entirely halo MPI wait.** HDF5: +8.3 s (1 node) to +14.1 s (32 nodes) in weak scaling, and
  9-17 s in strong scaling. Of that, the halo MPI share is 8.4-14.0 s. ADIOS2: +3.5 to +4.3 s (weak), 3.5-17 s (strong,
  largest at 1 ppn). PDC: −0.65 to +0.52 s (none). At 32 nodes the Allreduce alone accounts for 13.7 s of HDF5's
  +14.1 s, and 4.1 s of ADIOS2's +4.3 s.
- INFERRED: the background writer threads share the ranks' cores (HDF5, ADIOS2), so some ranks fall behind during
  compute, and every rank waits for them at the halo exchange and the global sum. Pure rank-to-rank cost without I/O
  (`halo_mpi_alone_s`) grows from 1.5 s (1 node) to 6.8 s (32 nodes) and is the same in all three DMs.

So, per point: rank-to-rank cost = `halo_mpi_alone_s` (in `compute_alone_s`); I/O-phase interference on compute =
`interference_s` (about 0 for HDF5 and ADIOS2, about 1 s for PDC from its servers); what async adds =
`async_added_s` (mostly extra halo MPI / Allreduce wait).

## When the background write actually finished (existing data, Noah Dec 25)

`bgspan.py` (run on Perlmutter over the sampler files; output `bg_s10.csv`, `bg_s32.csv`) uses the sampler's per-thread
`wchar` (bytes passed to `write()` by each thread, sampled every 100 ms) on the first node of each run. For each
write step, the window runs from the issue (end of compute; VPIC pattern) to the next issue. It records the time after
issue by which 99% of the window's bytes had been written (`t99`), by thread class: rank main thread (sync writes),
rank background threads (vol-async Argobots thread, ADIOS2 async threads) and PDC server threads. `bg_write_span.csv`
has the steady-step means (steps 2-8) per Fig 14 point, with the config IDs.

What "done" means here: the node's ranks (or servers) have handed all bytes to `write()`, i.e. into the Lustre
client (page cache / RPCs in flight). It does not mean the data is on the OSTs (no fsync). Resolution: 100 ms; first
node only (all ranks on that node). Check: for sync runs `t99` matches the measured sync I/O phase (for example weak
1 node HDF5 6.96 vs 7.09 s, ADIOS2 2.95 vs 3.01 s).

Steady means, seconds after issue (MEASURED):

| series | HDF5 sync I/O | HDF5 async bg done | ADIOS2 sync I/O | ADIOS2 async bg done | PDC client sync I/O | PDC server writes done (sync / async) |
|---|---|---|---|---|---|---|
| weak 1 n | 7.1 | 11.8 | 3.0 | 5.6 | 0.9 | 11.3 / 11.5 |
| weak 2 n | 7.4 | 13.8 | 3.1 | 5.5 | 0.9 | 11.3 / 11.4 |
| weak 4 n | 7.4 | 14.1 | 3.1 | 5.7 | 0.9 | 10.9 / 11.0 |
| weak 8 n | 8.5 | 16.0 | 3.3 | 5.5 | 1.0 | 11.1 / 11.2 |
| weak 16 n | 8.2 | 15.4 | 3.6 | 5.7 | 1.0 | 11.1 / 11.1 |
| weak 32 n | 9.6 | 17.4 | 3.2 | 5.6 | 1.0 | 10.9 / 11.0 |
| strong 1 ppn | 18.4 | 29.7 | 14.0 | 23.8 | 42.2 | 49.8 / 50.1 |
| strong 2 ppn | 19.0 | 17.2 | 6.6 | 11.6 | 7.6 | 19.7 / 18.1 |
| strong 4 ppn | 9.7 | 16.3 | 3.7 | 6.1 | 3.0 | 10.9 / 11.0 |
| strong 8 ppn | 9.7 | 15.2 | 3.7 | 6.5 | 2.0 | 10.1 / 10.2 |
| strong 16 ppn | 10.7 | 16.7 | 3.6 | 6.1 | 1.4 | 9.9 / 10.0 |
| strong 64 ppn | 8.9 | 16.4 | 3.2 | 5.3 | 1.2 | 12.7 / 12.7 |

- **HDF5 and ADIOS2: the background write takes 1.6-1.9× as long as the same write in sync**, and finishes well inside
  the next compute phase (async compute 14-47 s), so it is fully hidden but slower. Consistent with the writer thread
  getting only part of a shared core (`../warpx/`).
- **PDC: the client's sync I/O (0.9-1.0 s weak) is only the transfer to the servers.** The servers write the data to
  Lustre afterwards, from about 5 s to 11 s after issue, in both sync and async runs (the idle-flush). So the actual
  storage write of PDC is about 10 s after issue at every weak-scaling point, during the next compute phase, in both
  modes. INFERRED: this is the hidden server work that raises PDC's sync compute by about 1 s (above).
- The PDC client-to-server transfer itself does not go through `write()` (Mercury/RDMA), so its completion time is
  not visible here; in sync it is the I/O phase (about 1 s), in async it is not timestamped.
- Strong 2 ppn HDF5: the sync I/O phase (19.0 s) is longer than its `t99` (10.4 s); the rest of that phase is not
  `write()` time (metadata or collective waiting), so the async `t99` (17.2 s) is not directly comparable there.

**PDC hand-off completion (Dec 25).** The PDC weak rows of `bg_write_span.csv` now also give
`async_pdc_handoff_done_s`: when the last rank's transfer to the servers completed, after the first issue
(0.94-0.97 s at 1-32 nodes), from the hand-off log runs in `../pdc-xferlog/weak/`. The server storage writes
(`async_srv_t99_s`) finish about 10 s later.
