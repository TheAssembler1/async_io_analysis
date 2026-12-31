# WarpX: writer thread on its own core vs shared (Perlmutter GPU, job 63795767, Dec 24 2026)

Test for `../README.md` (explain item 2). The same WarpX configs as T3-0035/0036/0034, run with the same settings and
binary, except for `AIO_PLACEMENT`. With `reserved`, the async thread goes on the next, idle core of the rank's
16-core group (`runs/*.bind.csv`: main CPU 0, async CPU 1, etc.). With `shared`, as in the paper, both threads run on
one hardware thread. One 2-node job, run in order: WX-sync-n1, WX-h5-shared-n1, WX-h5-reserved-n1, WX-ad-reserved-n1,
WX-h5-reserved-n2. All exited 0. Steady output steps 2-9 (`analyze.py` writes `wtest.csv`).

| run | compute | issue | wait | step | speedup vs sync | sync reference |
|---|---|---|---|---|---|---|
| HDF5 sync, 1 node (control) | 0.68 | 7.42 (write) | – | 8.20 | 1.00 | this job |
| HDF5 async, shared, 1 node (paper setting, repeat) | 1.56 | 0.77 | 10.35 | 12.81 | **0.64** (paper: 0.66) | this job |
| HDF5 async, reserved, 1 node | 0.81 | 0.70 | 7.42 | 9.03 | **0.91** | this job |
| HDF5 async, reserved, 2 nodes | 1.54 | 0.93 | 15.16 | 17.78 | **0.94** (paper shared: 0.65) | T3-0039 (original run) |
| ADIOS2 async, reserved, 1 node | 0.72 | 0.67 | 1.69 | 3.44 | **1.21** (paper shared: 0.97) | T3-0033 (original run) |

Times are seconds per output interval.

## Findings

- **MEASURED: CPU sharing causes the async loss.** A core of its own for the writer thread removes the compute
  inflation at 1 node (1.56 → 0.81 s, against 0.68 s sync). It takes HDF5 from 0.64 to 0.91 and ADIOS2 from 0.97 to
  1.21. At 2 nodes, HDF5 goes from 0.65 to 0.94.
- **MEASURED: the HDF5 background write takes as long as the sync write once it has a core.** At 1 node, compute plus
  wait is 8.2 s, against a 7.4 s sync write. With the shared core it was 11.9 s.
- **MEASURED: what is left of the HDF5 loss** is the per-output issue (0.7-0.9 s, INFERRED to be the 2 GiB buffer
  copy) plus a write that is 5-17× longer than the compute. Even with perfect overlap, the most HDF5 could gain here
  is about 1.09 at 1 node (`../README.md`, finding 6).
- **MEASURED: at 2 nodes, compute is still inflated (1.54 vs 0.74 s sync)** even with its own core. INFERRED: the
  collective write's MPI traffic competes with the PIC steps' halo exchange, or a rank still waits on its writer at
  the step's collectives. This part is not settled.
- ADIOS2 with reserved: compute is 0.72 s against 0.67 s sync, and the write is almost fully hidden (wait 1.7 s
  against a 3.2 s sync write). 1.21 is close to its overlap ceiling of 1.19-1.26.

## Caveats

- One run per setting. The shared-core repeat (0.64) matches the paper's 0.66, so the run-to-run spread looks small.
- The ADIOS2 and 2-node HDF5 speedups use the original sync runs as the reference, because this job had no sync
  control for those. The 1-node HDF5 sync control here (8.20 s) is within 2% of the original (8.33 s).
- The paper's WarpX points stay at the frozen setting (shared). This test only explains them.
