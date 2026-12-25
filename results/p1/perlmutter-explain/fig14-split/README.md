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
