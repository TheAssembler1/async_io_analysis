"""Minimal ctypes binding to the HDF5 C library, including the HDF5 >= 1.13 event-set
API (H5ES*, H5*_async).

Why not h5py: h5py has no binding for H5Dread_async/H5Dwrite_async/H5ES*, and the async
VOL's *implicit* mode only makes metadata operations asynchronous (dataset I/O stays
synchronous), so h5py + HDF5_VOL_CONNECTOR=async gives no overlap for bulk data.

Library choice (first hit wins):
  $AIO_ML_LIBHDF5                       explicit path
  $AIO_PREFIX/lib/libhdf5.so            the thread-safe parallel HDF5 1.14 from bench/deps
  h5py.libs/libhdf5-*.so                h5py wheel copy (smoke tests only; no async VOL)
The async VOL itself is selected by the usual env (HDF5_VOL_CONNECTOR="async under_vol=0;
under_info={}", HDF5_PLUGIN_PATH=$AIO_PREFIX/lib), which bench/common/launch.sh sets when
AIO_DM=hdf5 and AIO_MODE=async. With the native VOL the *_async calls run synchronously,
which is what the sync baseline wants (same code path, no overlap).
"""
import ctypes as C
import glob
import os
import threading

hid_t = C.c_int64
herr_t = C.c_int
hsize_t = C.c_uint64
H5P_DEFAULT = 0
H5S_ALL = 0
H5F_ACC_RDONLY = 0x0000
H5F_ACC_TRUNC = 0x0002
H5S_SELECT_SET = 0
H5ES_WAIT_FOREVER = C.c_uint64(0xFFFFFFFFFFFFFFFF).value

_lock = threading.Lock()
_lib = None
_SRC = (b"aio_ml", b"py", C.c_uint(0))  # app_file, app_func, app_line for *_async


def _find_lib():
    cands = []
    if os.environ.get("AIO_ML_LIBHDF5"):
        cands.append(os.environ["AIO_ML_LIBHDF5"])
    if os.environ.get("AIO_PREFIX"):
        cands.append(os.path.join(os.environ["AIO_PREFIX"], "lib", "libhdf5.so"))
    try:
        import importlib.util
        spec = importlib.util.find_spec("h5py")
        if spec and spec.origin:
            site = os.path.dirname(os.path.dirname(spec.origin))
            cands += sorted(glob.glob(os.path.join(site, "h5py.libs", "libhdf5-*.so*")))
    except Exception:
        pass
    cands.append("libhdf5.so")
    for c in cands:
        if c == "libhdf5.so" or os.path.exists(c):
            try:
                return C.CDLL(c, mode=C.RTLD_GLOBAL), c
            except OSError:
                continue
    raise OSError(f"no usable libhdf5 among {cands}")


def _sig(lib, name, res, args):
    f = getattr(lib, name)
    f.restype, f.argtypes = res, args
    return f


class H5:
    """Thin wrapper; every call checks the return code."""

    def __init__(self):
        lib, self.path = _find_lib()
        self.lib = lib
        A = [C.c_char_p, C.c_char_p, C.c_uint]  # app_file, app_func, app_line
        s = lambda *a: _sig(lib, *a)
        s("H5open", herr_t, [])()
        maj, mi, rel = C.c_uint(), C.c_uint(), C.c_uint()
        s("H5get_libversion", herr_t, [C.POINTER(C.c_uint)] * 3)(C.byref(maj), C.byref(mi), C.byref(rel))
        self.version = (maj.value, mi.value, rel.value)
        self.has_async = hasattr(lib, "H5Dread_async") and hasattr(lib, "H5EScreate")
        self.T_UINT8 = hid_t.in_dll(lib, "H5T_NATIVE_UCHAR_g").value
        # sync API (works on 1.10+)
        self.Fopen = s("H5Fopen", hid_t, [C.c_char_p, C.c_uint, hid_t])
        self.Fcreate = s("H5Fcreate", hid_t, [C.c_char_p, C.c_uint, hid_t, hid_t])
        self.Fclose = s("H5Fclose", herr_t, [hid_t])
        self.Dopen2 = s("H5Dopen2", hid_t, [hid_t, C.c_char_p, hid_t])
        self.Dcreate2 = s("H5Dcreate2", hid_t, [hid_t, C.c_char_p, hid_t, hid_t, hid_t, hid_t, hid_t])
        self.Dclose = s("H5Dclose", herr_t, [hid_t])
        self.Dget_space = s("H5Dget_space", hid_t, [hid_t])
        self.Dread = s("H5Dread", herr_t, [hid_t, hid_t, hid_t, hid_t, hid_t, C.c_void_p])
        self.Dwrite = s("H5Dwrite", herr_t, [hid_t, hid_t, hid_t, hid_t, hid_t, C.c_void_p])
        self.Screate_simple = s("H5Screate_simple", hid_t, [C.c_int, C.POINTER(hsize_t), C.POINTER(hsize_t)])
        self.Sclose = s("H5Sclose", herr_t, [hid_t])
        self.Sget_ndims = s("H5Sget_simple_extent_ndims", C.c_int, [hid_t])
        self.Sget_dims = s("H5Sget_simple_extent_dims", C.c_int, [hid_t, C.POINTER(hsize_t), C.POINTER(hsize_t)])
        self.Sselect_hyperslab = s("H5Sselect_hyperslab", herr_t,
                                   [hid_t, C.c_int, C.POINTER(hsize_t), C.POINTER(hsize_t), C.POINTER(hsize_t), C.POINTER(hsize_t)])
        if self.has_async:
            self.EScreate = s("H5EScreate", hid_t, [])
            self.ESwait = s("H5ESwait", herr_t, [hid_t, C.c_uint64, C.POINTER(C.c_size_t), C.POINTER(C.c_bool)])
            self.ESclose = s("H5ESclose", herr_t, [hid_t])
            self.ESget_count = s("H5ESget_count", herr_t, [hid_t, C.POINTER(C.c_size_t)])
            self.Fopen_async = s("H5Fopen_async", hid_t, A + [C.c_char_p, C.c_uint, hid_t, hid_t])
            self.Fcreate_async = s("H5Fcreate_async", hid_t, A + [C.c_char_p, C.c_uint, hid_t, hid_t, hid_t])
            self.Fclose_async = s("H5Fclose_async", herr_t, A + [hid_t, hid_t])
            self.Dopen_async = s("H5Dopen_async", hid_t, A + [hid_t, C.c_char_p, hid_t, hid_t])
            self.Dcreate_async = s("H5Dcreate_async", hid_t, A + [hid_t, C.c_char_p, hid_t, hid_t, hid_t, hid_t, hid_t, hid_t])
            self.Dclose_async = s("H5Dclose_async", herr_t, A + [hid_t, hid_t])
            self.Dread_async = s("H5Dread_async", herr_t, A + [hid_t, hid_t, hid_t, hid_t, hid_t, C.c_void_p, hid_t])
            self.Dwrite_async = s("H5Dwrite_async", herr_t, A + [hid_t, hid_t, hid_t, hid_t, hid_t, C.c_void_p, hid_t])

    @staticmethod
    def ok(rc, what):
        if rc < 0:
            raise RuntimeError(f"HDF5 call failed: {what} (rc={rc})")
        return rc

    # --- helpers -------------------------------------------------------------------
    def dims(self, dset):
        sp = self.ok(self.Dget_space(dset), "H5Dget_space")
        n = self.Sget_ndims(sp)
        d = (hsize_t * n)()
        self.Sget_dims(sp, d, None)
        self.Sclose(sp)
        return [int(x) for x in d]

    def simple(self, dims):
        arr = (hsize_t * len(dims))(*dims)
        return self.ok(self.Screate_simple(len(dims), arr, None), "H5Screate_simple")

    def row_selection(self, dims, row):
        """file space selecting dims[1:] at index `row` of dim 0, and matching mem space."""
        fs = self.simple(dims)
        start = (hsize_t * len(dims))(row, *([0] * (len(dims) - 1)))
        count = (hsize_t * len(dims))(1, *dims[1:])
        self.ok(self.Sselect_hyperslab(fs, H5S_SELECT_SET, start, None, count, None), "H5Sselect_hyperslab")
        ms = self.simple([1, *dims[1:]])
        return fs, ms

    def es_wait(self, es):
        n, err = C.c_size_t(0), C.c_bool(False)
        self.ok(self.ESwait(es, H5ES_WAIT_FOREVER, C.byref(n), C.byref(err)), "H5ESwait")
        if err.value:
            raise RuntimeError("HDF5 event set reported a failed async operation")


def get():
    global _lib
    with _lock:
        if _lib is None:
            _lib = H5()
        return _lib
