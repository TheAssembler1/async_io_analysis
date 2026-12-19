# PDC native-API port of the ML reader and checkpointer (design, not implemented)

Status: `aio_pdc.py` has the ctypes binding (signatures from hpc-io/pdc @1e42fbf) and the
plugin outline. `common.sh` exits with code 3 for `AIO_DM=pdc` until this is done.
Estimated effort: about 1 week, including a PDC datagen and validation at 1-4 nodes.

## Mapping
| DLIO / HDF5 (aio_ml) | PDC |
|---|---|
| dataset folder | container `aio_ml/<workload>` (`PDCcont_create/open`) |
| HDF5 file `img_i_of_N.hdf5`, dataset `records_0` (spf, d1, d2) uint8 | object `img_i_of_N`, 1-D uint8 of `spf*record_bytes`; `PDC_REGION_STATIC` |
| sample row hyperslab | remote region `[row*rb, rb)` (`PDCregion_create`) |
| `H5Dread_async` + `H5ESwait` | `PDCregion_transfer_create(READ)` + `_start` ... `_wait` |
| checkpoint file per rank/state, dataset per tensor | object per tensor `ckpt/<step>/<state>-<rank>/<key>`; `_start_all` / `_wait_all` |
| fsync | none; confirm what `transfer_wait` guarantees (open question) |

DLIO still drives the training loop. PDC datagen writes zero-byte marker files with the same
names, so DLIO's file list, shuffling and `global_index_map` work unchanged. Only the
reader and checkpoint classes change, and both are selected by the same YAML keys
(`reader_classname`, `checkpoint_mechanism_classname`).

## Semantics to match the HDF5 path
* Sync: create, start and wait back to back inside `read_index` / `save_state`.
* Async: the same prefetch window (`AIO_ML_PREFETCH`) and one checkpoint in flight, waited at
  the next checkpoint. Issue time and wait time go to the same `steplog` fields.
* Servers: `aio_launch` starts `AIO_PDC_SERVERS_PER_NODE`=4 `pdc_server`s per node.
  `AIO_PLACEMENT` decides where they run (default `reserved`).

## Risks
* PDC object counts: a 405B checkpoint means ~6 states x 512 ranks x hundreds of tensors per
  checkpoint, i.e. about 10^5 objects. Server metadata may dominate. Fallback: pack all
  tensors of one `save_state` into one object, with a region per tensor (same bytes, fewer
  objects).
* Many small reads (RetinaNet, 315 KiB) are an RPC-per-region pattern. Batch them with
  `transfer_start_all` per batch.
* Python plus Mercury progress threads plus `fork`: keep `read_threads: 0`, as with vol-async.
