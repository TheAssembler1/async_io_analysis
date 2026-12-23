# Pins for bench/ml (to be merged into bench/deps/versions.sh, the single pin file).
# Verified 2026-12-18 with `git ls-remote` / git clone.

# MLCommons Storage benchmark (configs + rules we derive from). Tag v3.0 (results 2026-09-01).
MLC_STORAGE_REPO=https://github.com/mlcommons/storage.git
MLC_STORAGE_TAG=v3.0
MLC_STORAGE_COMMIT=465aff574cfb98aae684cabda8515a1060b27c80   # v2.0 tag = 7e71ca162d8f9e7ae4b5b698d7d79b0883817f25
# DLIO (argonne-lcf). MLPerf Storage v3.0 itself pins the fork mlcommons/DLIO_local_changes@edaf4bb;
# we use upstream (has reader_classname / checkpoint_mechanism_classname plugin hooks) at:
DLIO_REPO=https://github.com/argonne-lcf/dlio_benchmark.git
DLIO_COMMIT=6ab539d2ef964a718d8f55980575b7cfce227631             # main, 2026-12-14
# Python stack. DLIO's own extras pin torch 2.5.1 (no cp313 wheels); 2.9.x works with DLIO@above.
ML_TORCH_VERSION=2.9.1
ML_MPI4PY_VERSION=4.1.2      # built from source against the machine MPI (Cray MPICH)
ML_H5PY_VERSION=3.16.0       # built from source against $AIO_PREFIX HDF5 (1.14.6, parallel, thread-safe)
