"""STUB (not wired into run.sh yet): PDC native-API port of the aio_ml reader and checkpointer.
Design: bench/ml/pdc/PDC_PORT.md. Mirrors aio_ml/hdf5_async_reader.py and hdf5_checkpoint.py
with PDC objects instead of HDF5 files; PDC's region-transfer API is asynchronous by design
(PDCregion_transfer_start / _wait), so "async" = start early + wait late, "sync" = start+wait.

Signatures from hpc-io/pdc @1e42fbf (bench/deps/versions.sh), src/api/include/pdc.h.
"""
import ctypes as C
import os

pdcid_t = C.c_uint64
perr_t = C.c_int
PDC_CONT_CREATE, PDC_OBJ_CREATE = 0, 1     # pdc_prop_type_t
PDC_UINT8 = 6                              # pdc_var_type_t
PDC_READ, PDC_WRITE = 1, 2                 # pdc_access_t
PDC_OBJ_STATIC, PDC_REGION_STATIC = 0, 1   # pdc_region_partition_t


class PDC:
    def __init__(self, name=b"aio_ml"):
        lib = C.CDLL(os.path.join(os.environ["AIO_PREFIX"], "lib", "libpdc.so"), mode=C.RTLD_GLOBAL)
        U64P = C.POINTER(C.c_uint64)

        def s(n, r, a):
            f = getattr(lib, n)
            f.restype, f.argtypes = r, a
            return f
        self.init = s("PDCinit", pdcid_t, [C.c_char_p])
        self.close = s("PDCclose", perr_t, [pdcid_t])
        self.prop_create = s("PDCprop_create", pdcid_t, [C.c_int, pdcid_t])
        self.prop_set_obj_dims = s("PDCprop_set_obj_dims", perr_t, [pdcid_t, C.c_int, U64P])
        self.prop_set_obj_type = s("PDCprop_set_obj_type", perr_t, [pdcid_t, C.c_int])
        self.prop_set_region_type = s("PDCprop_set_obj_transfer_region_type", perr_t, [pdcid_t, C.c_int])
        self.cont_create = s("PDCcont_create", pdcid_t, [C.c_char_p, pdcid_t])
        self.cont_open = s("PDCcont_open", pdcid_t, [C.c_char_p, pdcid_t])
        self.obj_create = s("PDCobj_create", pdcid_t, [pdcid_t, C.c_char_p, pdcid_t])
        self.obj_open = s("PDCobj_open", pdcid_t, [C.c_char_p, pdcid_t])
        self.obj_close = s("PDCobj_close", perr_t, [pdcid_t])
        self.region_create = s("PDCregion_create", pdcid_t, [C.c_uint64, U64P, U64P])
        self.xfer_create = s("PDCregion_transfer_create", pdcid_t, [C.c_void_p, C.c_int, pdcid_t, pdcid_t, pdcid_t])
        self.xfer_start = s("PDCregion_transfer_start", perr_t, [pdcid_t])
        self.xfer_wait = s("PDCregion_transfer_wait", perr_t, [pdcid_t])
        self.xfer_start_all = s("PDCregion_transfer_start_all", perr_t, [C.POINTER(pdcid_t), C.c_int])
        self.xfer_wait_all = s("PDCregion_transfer_wait_all", perr_t, [C.POINTER(pdcid_t), C.c_int])
        self.xfer_close = s("PDCregion_transfer_close", perr_t, [pdcid_t])
        self.pdc = self.init(name)

    def region_1d(self, off, n):
        o, z = (C.c_uint64 * 1)(off), (C.c_uint64 * 1)(n)
        return self.region_create(1, o, z)

    def obj_1d_uint8(self, cont, name, nbytes):
        p = self.prop_create(PDC_OBJ_CREATE, self.pdc)
        d = (C.c_uint64 * 1)(nbytes)
        self.prop_set_obj_dims(p, 1, d)
        self.prop_set_obj_type(p, PDC_UINT8)
        self.prop_set_region_type(p, PDC_REGION_STATIC)
        return self.obj_create(cont, name, p)


# --- DLIO plugins (outline) ----------------------------------------------------------------
# class PDCAsyncReader(FormatReader):
#   dataset layout: one container per dataset ("aio_ml/<workload>"), one object per DLIO "file"
#   named by the file's basename, shape (num_samples_per_file * record_bytes,) uint8, written by
#   a PDC datagen (pdc/datagen.py, to do) with the same sizes/seed as DLIO's HDF5 generator.
#   DLIO still needs a file list: datagen also writes empty marker files with the same names,
#   so DLIO's own walk_node/global_index_map logic is reused unchanged.
#   read_index(g): same prefetch window as HDF5AsyncReader; _issue = PDCobj_open (cached) +
#     PDCregion_transfer_create(buf, PDC_READ, obj, local_region, remote_region(row)) +
#     PDCregion_transfer_start; _wait = PDCregion_transfer_wait + _close.
#   sync mode: create, start, wait back to back inside read_index.
#
# class PDCCheckpointing(BaseCheckpointing):
#   save_state(suffix, state): one object per tensor "<suffix>/<key>" (1-D uint8, nbytes),
#     xfer_create(PDC_WRITE) for all tensors then PDCregion_transfer_start_all; ids kept.
#   save_checkpoint: wait_all for the previous checkpoint first (one in flight), like HDF5.
#   load_state: PDCobj_open + read transfers + start_all + wait_all (restart is blocking).
#   fsync: PDC has no fsync; servers persist on transfer completion to PDC_DATA_LOC (CONFIRM
#     with the PDC team whether wait == durable, or whether PDCobj_close/flush is needed).
