# Changes to the Perlmutter smoke results

## 2026-12-18: async HDF5 rerun with the fixed async VOL

- Rerun: all 34 configs with `dm=hdf5`, `mode=async`, at 1 and 2 nodes (20 CPU, 14 GPU); all pass.
  - CPU: {dgemm,stream,halo}-vpic, stream-vpic smt and reserved, {dgemm,stream,halo}-bdcats, halo-restart, vpic-bdcats
  - GPU: gpu-explicit, cosmoflow, llama3ckpt, sw4-write, sw4-restart, warpx, nyx
- Library: vol-async v1.9 (4ca376c) with `src/scripts/vol-async-wait.patch` as of commit d75fabd. Against the
  earlier results the patch adds two use-after-free fixes: `H5VL_async_request_wait` (bd1a2a0) and
  `async_attr_write_fn` (d75fabd).
- Same sizes, steps and config IDs. The compute sizing of the earlier sync HDF5 runs was reused, so the sync
  results stay valid as baselines. Nothing else changed: every non-async-HDF5 row and file is as before.
- Reads were slower in this rerun: halo-restart compute per step 1.46 s (N1) and 1.88 s (N2), earlier 0.87 and
  0.98 s. This is not the library. Old and new library, alternated 4 times each in one job on the same nodes:

  | compute s/step (steps 2-3) | old library | new library |
  |---|---|---|
  | halo-restart N1 | 1.46, 0.87, 0.87, 0.88 | 0.92, 0.89, 0.87, 0.87 |
  | halo-restart N2 | 1.92, 0.94, 0.94, 0.95 | 1.00, 0.98, 0.95, 0.96 |

  The slow state also appeared with the old library (first pass of the job); its cause is not known. The published
  numbers are the rerun as measured, one sample per config: do not read a library effect into them.
