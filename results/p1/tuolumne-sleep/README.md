# Sleep kernel on Tuolumne, 1 to 64 nodes

The CPU-kernel figure points, run with a sleep in place of the compute kernel. The sleep uses almost no CPU, memory bandwidth or network, so
these runs show what asynchronous I/O gains when the application does not compete with the background I/O.
One run per point, 182 configs, run Dec 30 2026, 0 failures, no retries, 331 node-hours. 10 steps per run.

- **Sleep length:** DGEMM's standalone compute time (`t_alone`) at the same nodes, ranks, size and ratio, passed through a units
  file and never recalibrated (same rule as Perlmutter, bench-setup 20ff79b6). The 1- to 8-node reads use Halo's `t_alone`, because
  DGEMM reads were only run on 16 nodes.
- **Baselines:** each point has its own sync run with the sleep kernel. Placements share the sync run of their point.
- **Left out:** Halo restart reads, the GPU kernel, and the applications.
- **IDs:** `SL-<DGEMM ID>`; `SLN16-` and `SLN16r-` for 16 nodes.

Files: `sleep_vs_dgemm.csv` (one row per point: sleep and reference kernel side by side), `p1_tuolumne_sleep.summary.csv`, `.csv`,
`.steps.csv`, `runs/` (same columns as `../tuolumne-10step`). `gensleep.py` and `genall.sh` made the jobs; `mkmatrix.py` and
`sleepcmp.py` made the tables.

Columns in `sleep_vs_dgemm.csv`, steady steps 2 to 9:
- `sleep_io_left_s`, `ref_io_left_s`: async step minus async compute, the I/O time left in the step.
- `ref_compute_growth_s`: async compute minus standalone compute of the reference kernel.

## Measured

**The sleep did not slow down.** Async compute stays within 0.01 s of the sleep length at every point. The sync steps agree with the
reference kernel's: median difference 1.0%, largest 11.7%.

**Steady-step speedup (sync / async), default placement, all points**

| Method | Pattern | Points | Sleep, range (median) | DGEMM or Halo, range (median) |
|---|---|---|---|---|
| HDF5, shared core | write | 23 | 1.02-1.63 (1.17) | 0.73-1.12 (0.93) |
| ADIOS2, shared core | write | 23 | 1.02-1.60 (1.14) | 0.99-1.05 (1.01) |
| PDC, reserved core | write | 17 | 0.99-1.23 (1.00) | 0.99-1.22 (1.01) |
| HDF5, shared core | read | 11 | 1.42-1.54 (1.50) | 1.03-1.17 (1.10) |
| PDC, reserved core | read | 11 | 1.11-1.51 (1.25) | 1.12-1.61 (1.24) |

HDF5 and ADIOS2 on a shared core are faster with sleep than with the kernel at every point. PDC on a reserved core shows no
consistent difference.

**Compute:I/O ratio, 8 nodes, writes: sleep (DGEMM)**

| Method | 2:1 | 0.5:1 | 0.1:1 |
|---|---|---|---|
| HDF5, shared core | 1.17 (0.95) | 1.44 (1.12) | 1.13 (0.99) |
| ADIOS2, shared core | 1.15 (1.01) | 1.55 (1.03) | 1.14 (1.03) |
| PDC, reserved core | 1.00 (0.99) | 1.07 (1.10) | 1.06 (1.02) |

With sleep, 0.5:1 gives the largest speedup for all three methods. At 16 nodes it is also the largest for HDF5 and ADIOS2.
The ratio is set against HDF5's sync write, so ADIOS2 and PDC do less I/O per unit of compute than the label says.

**Weak scaling, HDF5 writes on a shared core, 2:1.** Two separate losses: I/O left in the step, and compute growth.

| Nodes | Sleep speedup | DGEMM speedup | I/O left, sleep (s) | I/O left, DGEMM (s) | DGEMM compute growth (s) |
|---|---|---|---|---|---|
| 1 | 1.49 | 1.04 | 0.3 | 0.6 | 7.2 |
| 2 | 1.32 | 1.00 | 2.8 | 1.8 | 8.1 |
| 4 | 1.28 | 0.98 | 3.1 | 3.5 | 7.4 |
| 8 | 1.17 | 0.95 | 5.2 | 3.8 | 7.8 |
| 16 | 1.12 | 0.84 | 7.8 | 8.8 | 9.1 |
| 32 | 1.07 | 0.73 | 9.6 | 11.7 | 15.0 |
| 64 | 1.03 | 0.76 | 21.2 | 21.5 | 28.6 |

- The I/O left is similar with sleep and with DGEMM, so competition with the compute does not explain it. It grows with the node count.
- The compute growth appears only with DGEMM. With a reserved core it is 0.05 s or less, and DGEMM's speedup is then close to that of
  sleep: 1.50 and 1.51 at 1 node, 1.30 and 1.30 at 32, 1.23 and 1.17 at 64. The largest gap is at 4 nodes, 1.46 and 1.37.
- At 64 nodes the async write leaves 21 s of I/O in each step, although the compute (54 s) is longer than the sync write (23 s).

**Reads.** HDF5 on a shared core leaves no I/O in the steady steps with sleep or with the kernels on 1 to 8 nodes. Its speedup is lower with Halo
because Halo's compute grows by 4.7 to 5.2 s.

**PDC at 0.5:1, 8 nodes.** PDC's sync I/O is 3.9 s per step, against 1.7 s at 2:1 and 1.6 s at 0.1:1, with no compute running. The slower sync
I/O at this ratio is therefore not caused by the compute kernel. It is consistent with the server's idle flush, which was not logged.

## Limits

- One run per point. HDF5 steps vary: at 64 nodes on a shared core, the largest per-rank I/O wait ranges from 14 to 33 s over the steady steps.
- Why HDF5's async write leaves more I/O at larger node counts was not tested.
- With sleep, HDF5 at 8 nodes still differs by placement: 1.17 shared, 1.33 reserved, 1.46 on the core's second virtual core. The sleeping rank
  leaves its core idle, so core sharing with the compute does not explain this. It may be run-to-run variation.
- The reference for the 16-node HDF5 reserved point is N16-T1-0089 against the sync run T1-0107, from another job.
