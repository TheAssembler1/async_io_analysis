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
