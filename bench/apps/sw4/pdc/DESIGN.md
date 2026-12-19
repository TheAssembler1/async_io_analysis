# SW4 checkpoint/restart on the PDC native API

Decision (Noah, "To Confirm" #7): vol-pdc blocks, so SW4 checkpoint/restart is ported to the
PDC native API. This directory holds a skeleton of that port:

- `CheckPointPDC.C`: the port, copied into `sw4/src/`.
- `0002-pdc-hooks.patch`: declarations, dispatch, input option and Makefile changes. It applies
  on top of `../patches/0001`.

`build.sh` uses both when `SW4_WITH_PDC=1`.

**Status:** the skeleton passes a C++ syntax/type check against the PDC headers at the pinned
commit (`1e42fbf`, using stub `pdc_config.h` files). With PDC off, the patched SW4 builds and
behaves exactly as before. The PDC path has not been linked or run, because this container has
no PDC/Mercury build.

## What SW4 does today (raja branch e3a889a)

| piece | file / function |
|---|---|
| input `checkpoint cycleInterval= file= hdf5=1 restartfile= restartpath=` | `parseInputFile.C: EW::processCheckPoint` |
| when to write | `CheckPoint::timeToWrite`, called from `solve.C` (time loop, after images/ESSI) |
| write | `CheckPoint::write_checkpoint_hdf5`: rank 0 creates the file and one 1-D dataset per field (Um, U, VEM_m, VE_m per grid); then collective `H5Fopen`; then each rank writes its `[myoff, myoff+npts)` hyperslab (`H5Dwrite`, MPI-IO collective) |
| async (existing, `-DUSE_HDF5_ASYNC`) | the same calls as `_async` on one event set. `H5ESwait` runs at the start of the next checkpoint (`finalize_hdf5`) and at the end of `solve()` |
| restart read | `CheckPoint::read_checkpoint_hdf5` (sync, called in `solve()` after `setupRun`). The header (time, cycle, dt, sizes) is in file attributes |
| retention | `cycle_checkpoints` keeps the last two files and unlinks older ones |
| SW4's own binary format (not used) | `write_checkpoint` / `read_checkpoint` via `Parallel_IO` (plain MPI-IO / POSIX) |

## Port

The PDC port mirrors the HDF5 layout and its async semantics. The shared code comes from
patch 0001: `pack_checkpoint` (D2H migration and packing), `scatter_restart`, the restart
prefetch in `setupRun`, and the timers.

| HDF5 path | PDC path (`CheckPointPDC.C`) |
|---|---|
| file `ck.cycle=N.sw4checkpoint` | container `sw4ckpt`; objects `ck.cycle=N.sw4checkpoint/<field>` |
| `H5Dcreate` (rank 0) | `PDCobj_create_coll(cont, name, prop, 0, MPI_COMM_WORLD)` with `PDC_DOUBLE` and 1-D dims = global length |
| attributes time/cycle/dt/... | `PDCobj_put_tag` on `<file>/Um0` |
| hyperslab `[myoff, npts)` | `PDCregion_create` local `{0,npts}` and remote `{myoff,npts}` |
| `H5Dwrite_async` | `PDCregion_transfer_create(buf, PDC_WRITE, ...)` + `PDCregion_transfer_start_all` |
| `H5ESwait` at the next checkpoint | `PDCregion_transfer_wait_all` in `finalize_pdc()` at the next checkpoint and at the end (`close_pdc`) |
| sync mode | `pdc=sync`: `finalize_pdc()` runs right after the start |
| unlink the file before the previous one | `PDCobj_del` of the objects before the previous checkpoint (rank 0) |
| restart `H5Dread` | `prefetch_restart_pdc` in `setupRun` (`PDCobj_open_coll` + `PDC_READ` transfers + `start_all`); `read_checkpoint_pdc` in `solve()` waits, reads tags and scatters |

Hooks (`0002-pdc-hooks.patch`):
- `CheckPoint.h`: PDC members and methods (`#ifdef USE_PDC`), `set_use_pdc`, `usePDC`.
- `parseInputFile.C`: `checkpoint ... pdc=async|sync|1|0`.
- `setupRun.C`: `prefetch_restart_pdc()` after `assign_local_bcs()`.
- `solve.C`: dispatch at the write and the restart read, `close_pdc()` at the end.
- `Makefile`: `pdc=yes` → `-DUSE_PDC -I$(PDC_HOME)/include -lpdc -lpdc_commons`, plus `CheckPointPDC.o`.

## Open points (CONFIRM)

1. **Durability.** With `PDC_SERVER_CACHE=ON` (build_deps.sh), `transfer_wait` returns once
   the data is in server memory; the servers write it out after 3 s idle and at the end.
   `close_pdc()` waits for that final write (flush-all twice: PDC answers the first before
   writing, the second only after) and adds it to the final wait, as `src/io_pdc.c` does.
   `AIO_SW4_PDC_FLUSH=1` also waits for the write at every checkpoint.
2. **Region partitioning.** `PDC_REGION_LOCAL` sends each rank's region to a server on its own
   node. `PDC_REGION_STATIC` spreads each region over all servers. Benchmark both, with
   `transfer_start_all` vs `_start_all_coll`.
3. **Restart in a new job.** Objects only persist across jobs if the PDC servers checkpoint
   their metadata (on by default, `PDC_DISABLE_CHECKPOINT`) and are restarted with
   `pdc_server restart`. `run.sh` avoids the question: the prep write and the restarts run in
   one job, with one server session.
4. **Container open-or-create.** `PDCcont_open_coll` is tried before `PDCcont_create_coll`.
   Check how PDC reports "not found" (a 0 id, or an error print and abort).
5. **Server memory.** 4 servers per node × 4 GiB per node per checkpoint, with 2 checkpoints
   retained. Check `PDCobj_del` frees server cache and storage.
6. **Server threads.** On Perlmutter, check `PDC_SERVER_NTHREAD` and core placement against
   `AIO_PLACEMENT=reserved` (launch.sh).

## Effort estimate

- Bring-up on the local PDC stack: about 2–3 days. Make it compile and link against the real
   PDC install, run a 4-rank smoke test with ofi+tcp servers, and check data equality against
   the HDF5 checkpoint (restart result bitwise equal to a continuous run, as was checked for
   HDF5).
- Perlmutter + Tuolumne (ofi+cxi, placement, scaling 1–128 nodes): about 2–3 days, plus
   queue time. This mostly depends on PDC/Mercury on CXI, which is not SW4-specific.
- Total: about 1–1.5 weeks of one person. The SW4 side is about 450 lines (this skeleton plus
   hooks), and most of the risk is in the PDC runtime.
