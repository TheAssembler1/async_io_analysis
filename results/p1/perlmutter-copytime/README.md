# Copy-time run: does background I/O slow the host-device copies an application makes every step?

Noah, 2026-12-23 ("yes run it"). GPU kernel + DLIO on 2 Perlmutter GPU nodes (4 A100-40GB each, 8 ranks),
unet3d DLIO shape (979 MiB batch per rank per step, 1 GiB checkpoint every 2 steps, the same sizes as the
existing 2-node runs), compute:I/O 1:1 (compute alone 3.824 s per step; sync HDF5 I/O 3.822 s), 10 steps.
HDF5 async on a shared core, PDC on a reserved core (4 servers per node), as the main runs.

Extra copy (new `gpu_dlio --xcopy-frac F`, commit 2fe52081): after the kernel in every step, H2D + D2H round
trips of pinned host buffers (chunks of one batch) sized so that the copy alone takes F x standalone compute;
F = 0.10 (4.84 GB per GPU per step) and 0.25 (12.1 GB). Timed with CUDA events. `copy_alone` = the same copy
with all 8 GPUs copying and no I/O, measured inside each run before the timed loop.

Jobs: 63784522 (check, 1 repeat of HDF5 at 10%, `runs/*-r0*`, not in the table), 63785099 (24 runs: 3 repeats
x 10%/25% x HDF5/PDC x sync/async, 52 min). All rc 0. About 2.2 GPU node-h in all. Binary in its own build
dir (`$PSCRATCH/aio_p1/build-xcopy`); job scripts in `jobs/` (gen.py on Perlmutter).

`copytime.csv` (`analyze.py runs/`): steady steps 1-8, mean over 3 repeats.

| DM | copy | mode | copy s | copy-alone s | vs copy-alone | vs sync | step s |
|---|---|---|---|---|---|---|---|
| HDF5 | 10% | sync | 0.3823 | 0.3823 | 1.000 | | 7.61 |
| HDF5 | 10% | async | 0.3823 | 0.3823 | 1.000 | 1.000 | 6.93 |
| HDF5 | 25% | sync | 0.9555 | 0.9554 | 1.000 | | 8.13 |
| HDF5 | 25% | async | 0.9557 | 0.9557 | 1.000 | 1.000 | 7.50 |
| PDC | 10% | sync | 0.3834 | 0.3821 | 1.003 | | 6.29 |
| PDC | 10% | async | 0.3857 | 0.3822 | 1.009 | 1.006 | 4.85 |
| PDC | 25% | sync | 0.9582 | 0.9556 | 1.003 | | 6.75 |
| PDC | 25% | async | 0.9642 | 0.9554 | 1.009 | 1.006 | 5.44 |

- Background I/O slows the copies by at most 0.9% (PDC async, both sizes); HDF5 async: none. Spread between
  repeats 0.01-0.05%, so the PDC difference is real but small. The PDC D2H part grows more (+1.4%) than H2D
  (+0.2%).
- Compute is unchanged in every case (3.824 s, x1.000).
- HDF5 async does 2.6 of its 3.8 s read inside the issue call (before compute and the copy), so less of its read
  overlaps the copy than PDC's, whose reads run in the servers.

## How long background I/O overlapped the compute + copy phase (estimate, added Dec 24)

Not measured directly (no per-step timestamp for when the background I/O finishes). Estimate from steady steps 2..9, mean of 3 repeats:
hidden I/O = sync I/O time (issue + wait) - async exposed I/O (issue + wait); window = compute + extra copy.

| Case | Sync I/O s | Async issue s | Async wait s | Hidden I/O s | Compute+copy s | Share of window with I/O active |
|---|---|---|---|---|---|---|
| HDF5 10% | 3.38 | 2.60 | 0.05 | 0.74 | 4.21 | ~18% |
| HDF5 25% | 3.29 | 2.60 | 0.04 | 0.65 | 4.78 | ~14% |
| PDC 10% | 2.03 | 0.36 | 0.25 | 1.43 | 4.21 | ~34% |
| PDC 25% | 1.91 | 0.36 | 0.26 | 1.29 | 4.79 | ~27% |

So the background I/O ran during only about 14-34% of the compute + copy phase, not the whole timestep. Steady-step sync I/O (1.9-3.4 s) is below the 3.82 s calibration (which included step 1 and checkpoint steps), and PDC's sync I/O is shorter than HDF5's, so the 1:1 ratio is closer to 2:1 for PDC. The background I/O may or may not have coincided with the copy itself (the copy is ~0.4/1.0 s after the kernel). The <=0.9% copy slowdown is therefore an upper bound on what this setup can show, not proof that full-overlap I/O leaves copies untouched. A stronger test would size compute to PDC's steady I/O and place the copy at the start of compute.
