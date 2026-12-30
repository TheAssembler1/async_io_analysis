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

## CPU, every system at every base (bs-n4-bhdf5 / badios2 / bpdc, jobs 64172959 / 62 / 68, all rc 0)
4 nodes x 32 ppn, 256 MiB per rank, VPIC-IO writes, kernels DGEMM / STREAM / Halo / Sleep, ratios 2:1, 0.5:1, 0.1:1,
HDF5/ADIOS2 shared core, PDC reserved, 1 run per point. Compute for base B is sized from B's I/O-only sync run
(`runs/BS-IO-{adios2,pdc}-N4`, `AIO_IO_BASE`; HDF5 = the normal calibration): ADIOS2 3.161 s, PDC 0.906 s per step.
Run IDs `BS{H,A,P}-{DG,ST,HA,SL}-r{2,0.5,0.1}-{system}-{s,a}-N4`. Table: `bs_cpu.md` (`python3 bs.py <results dir>`, run
on Perlmutter: the PDC close comes from the pdc_server logs, not exported). The HDF5-base 2:1 Halo and Sleep points were
not rerun (shown as missing in `bs_cpu.md`); they are T2-0085..0090 (`../../runs`) and SLP-WK-000{1..6}-N4 (`../runs`):
Halo 0.85 / 0.93 / 1.01, Sleep 1.35 / 1.18 / 1.00 (HDF5 / ADIOS2 / PDC).

Whole-run speedup at 2:1, DGEMM / Sleep (HDF5, ADIOS2, PDC):

| base (2:1 compute) | HDF5 | ADIOS2 | PDC (with close) |
|---|---|---|---|
| HDF5 (16.4 s) | 0.92 / 1.35 | 1.00 / 1.18 | 1.00 / 1.00 (1.00 / 1.00) |
| ADIOS2 (6.3 s) | 1.00 / 1.56 | 1.00 / 1.35 | 1.08 / 1.09 (1.07 / 1.08) |
| PDC (1.8 s) | 0.88 / 0.96 | 0.99 / 1.43 | 1.01 / 1.01 (1.00 / 1.01) |

- MEASURED: at its own base each system's sleep speedup is HDF5 1.35, ADIOS2 1.35 (2:1) / 1.37 (0.5:1), PDC 1.01;
  with DGEMM 0.92, 1.00 / 0.99, 1.01. With Halo every own-base HDF5/ADIOS2 point loses (0.81-0.90).
- MEASURED: PDC at its own base gains nothing (1.00-1.04 with every kernel and ratio): at 2:1 the sync step is 1.81 s
  compute + 0.92 s write, and the async issue alone takes 0.87 s (steps 2-9), so almost none of the write is hidden.
  Unlike the GPU own-base run, the CPU sync PDC write stays at the I/O-alone time (0.92 vs 0.906 s).
- MEASURED: ADIOS2 at its own base with DGEMM: compute grows from 6.33 s (sync) to 9.08 s (async) and the async issue
  takes 2.87 s, vs 0.39 s with sleep: contention slows both the compute and the ADIOS2 buffer hand-off.
- MEASURED: PDC close_server is ~3 s when compute per step is >= ~3 s and ~28 s when it is shorter (PDC base all
  ratios; other bases at 0.1:1 and ADIOS2-base 0.5:1). One outlier: PDC base, Halo 0.1:1 async close 37.1 s
  (run+close speedup 0.82, run alone 1.03). INFERRED: with short compute the 3 s idle flush rarely fires, so close does the
  whole flush.
