# base4: compute sized from each system's own sync I/O, 4 nodes (Perlmutter, Dec 29)

Harness: `run.sh` AIO_IO_BASE / AIO_CALIB_TAG (commit fd1f3ce5). For an ADIOS2 or PDC base, the job first runs that
system's I/O alone (AIO_KERNEL_FORCE=none, sync, 10 steps, no compute between writes, so PDC's 3 s idle flush cannot
collide with a write); its t_io_step becomes the I/O calibration of the key, and compute = ratio x that time. The HDF5
base is the normal calibration (HDF5 I/O alone, sync). Speedup = sync / async of the same system; run = sum of the 10
steps; steady = steps 2-9; PDC also with close_server added to both runs.

## GPU DGEMM, each system at its own base (bsg-n4-own 64173013, m1248_g, 4 GPU nodes, 36 min, 20 runs all rc 0)
4 ranks per node (1 per A100), 1024 MiB per rank, cublasDgemm N = 4096, HDF5/ADIOS2 shared, PDC reserved, 1 run.
Run IDs BSG{H,A,P}-GD-r{2,0.5,0.1}-{system}-{s,a}-N4; base runs BSG-IO-{adios2,pdc}-N4. `bsg.py` (run in the results
dir on Perlmutter, needs bench/common/collect.py for the PDC close) gives `bsg_gpu.txt`. Base I/O per step: HDF5 from the
calibration (calib not exported), ADIOS2 1.715 s, PDC 1.166 s.

```
base adios2: t_io_step 1.715
base pdc: t_io_step 1.166
base hdf5 r2: compute 7.70  run 115.6/87.5 = 1.32  steady 1.41
base hdf5 r0.5: compute 1.94  run 57.8/48.9 = 1.18  steady 1.25
base hdf5 r0.1: compute 0.39  run 42.6/49.3 = 0.87  steady 0.87
base adios2 r2: compute 3.43  run 51.2/43.5 = 1.18  steady 1.21
base adios2 r0.5: compute 0.86  run 25.3/22.6 = 1.12  steady 1.16
base adios2 r0.1: compute 0.19  run 18.8/21.9 = 0.86  steady 0.86
base pdc r2: compute 2.33  run 49.8/46.1 = 1.08  steady 1.12 | +close 1.3/2.5 -> 1.05
base pdc r0.5: compute 0.58  run 17.2/16.2 = 1.06  steady 1.07 | +close 13.0/13.2 -> 1.03
base pdc r0.1: compute 0.14  run 12.9/12.8 = 1.01  steady 1.01 | +close 13.1/13.3 -> 1.00
```

- MEASURED: at its own base HDF5 gains 1.32 (2:1) and 1.18 (0.5:1) and loses at 0.1:1 (0.87); ADIOS2 1.18 / 1.12 / 0.86;
  PDC 1.08 / 1.06 / 1.01 (1.05 / 1.03 / 1.00 with the close).
- MEASURED: PDC's own base does not hold once there is compute between writes: with 2.24 s of compute (2:1 of the 1.17 s
  base) the sync PDC write takes 4.66 s per step (issue 2.88 + wait 1.78 s, steps 2-9), four times the I/O-alone time, so
  the run is effectively about 0.5:1 and async gains 1.08 (async issue 2.29 + wait 1.45 s). The cause of the slower
  write is not known (1 run); the I/O-alone run writes back-to-back.
- The CPU base runs (bs-n4-bhdf5/badios2/bpdc, 64172959/62/68) are still queued.
