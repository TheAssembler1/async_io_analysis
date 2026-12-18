#!/usr/bin/env bash
# Install the ML workload stack (DLIO + our HDF5/PDC plugins) into a Python venv.
#   AIO_MACHINE=perlmutter|tuolumne|local  AIO_PREFIX=<deps>  bench/ml/install.sh
# Needs bench/deps/build_deps.sh done first (HDF5 1.14.6 parallel+thread-safe, vol-async, PDC).
# Venv: $AIO_ML_VENV (default $AIO_PREFIX/venv-ml). Everything pinned in ml_versions.sh.
#
# Torch is only used to allocate checkpoint tensors on the host (accelerator compute is
# emulated by DLIO or by bench/gpu's kernel library), so the CPU wheel is used on all machines.
# mpi4py and h5py are built from source against the machine MPI and $AIO_PREFIX's HDF5, so the
# process loads exactly one libhdf5 (the one the async VOL was built against).
set -euo pipefail
AIO_ROOT=${AIO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
export AIO_ROOT
: "${AIO_MACHINE:?set AIO_MACHINE=perlmutter|tuolumne|local}"
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh"
# shellcheck source=ml_versions.sh
source "$AIO_ROOT/bench/ml/ml_versions.sh"
: "${AIO_PREFIX:?set AIO_PREFIX}"
VENV=${AIO_ML_VENV:-$AIO_PREFIX/venv-ml}
# Ahead of any other HDF5 in the user's LD_LIBRARY_PATH, as bench/common/defaults.sh does at run time
export LD_LIBRARY_PATH="$AIO_PREFIX/lib:$AIO_PREFIX/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

case $AIO_MACHINE in
  perlmutter) module load python/3.11 2>/dev/null || module load python ;;  # CONFIRM module name
  tuolumne)   module load python/3.11 2>/dev/null || module load python ;;  # CONFIRM (LLNL: python/3.11.x)
esac
PY=${AIO_ML_PYTHON:-python3}
"$PY" -c 'import sys; assert sys.version_info >= (3, 10), sys.version'

[ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
P=$VENV/bin/pip
"$P" install -q --upgrade pip wheel setuptools

# torch: CPU build (download.pytorch.org); fall back to PyPI if that index is unreachable
"$P" install -q --index-url https://download.pytorch.org/whl/cpu "torch==$ML_TORCH_VERSION" \
  || "$P" install -q "torch==$ML_TORCH_VERSION"

# MPI + HDF5 bindings from source
MPICC_FOR_PY=$AIO_MPICC
[ "$AIO_MACHINE" = perlmutter ] && MPICC_FOR_PY="cc -shared"   # NERSC mpi4py recipe
MPICC="$MPICC_FOR_PY" "$P" install -q --no-cache-dir --no-binary=mpi4py "mpi4py==$ML_MPI4PY_VERSION"
if [ -f "$AIO_PREFIX/lib/libhdf5.so" ]; then
  # --no-build-isolation (h5py must build against the mpi4py above) needs the build tools here.
  # No wheel fallback: the wheel bundles a second libhdf5 that the async VOL does not know.
  "$P" install -q "Cython>=3.0,<4" "numpy>=1.23.5" pkgconfig
  # LDSHARED: conda Pythons link with their own lib dir first in RPATH, which holds another libhdf5
  # and wins over LD_LIBRARY_PATH.
  HDF5_MPI=ON HDF5_DIR=$AIO_PREFIX CC=$AIO_MPICC LDSHARED="$AIO_MPICC -shared -L$AIO_PREFIX/lib -Wl,-rpath,$AIO_PREFIX/lib" \
    "$P" install -q --no-cache-dir --no-binary=h5py --no-build-isolation --no-deps --force-reinstall "h5py==$ML_H5PY_VERSION"
  ldd "$("$VENV/bin/python" -c 'import h5py.h5 as m; print(m.__file__)')" | grep -q "$AIO_PREFIX/lib/libhdf5" \
    || { echo "ERROR: h5py does not use $AIO_PREFIX/lib/libhdf5.so" >&2; exit 1; }
else
  echo "WARNING: $AIO_PREFIX/lib/libhdf5.so missing (run bench/deps/build_deps.sh); using h5py wheel"
  "$P" install -q "h5py==$ML_H5PY_VERSION"
fi

# DLIO core deps (its setup.py also pulls tensorflow + nvidia-dali-cuda110, which fail/are unused)
"$P" install -q "hydra-core>=1.3.2" "Pillow>=9.3.0" "PyYAML>=6.0" "numpy>=1.23.5" omegaconf pandas psutil \
  "pydftracer>=2.0.6"
"$P" install -q --no-deps "git+$DLIO_REPO@$DLIO_COMMIT"

# MLCommons storage repo: reference configs only (not installed: its mlpstorage CLI needs py3.12
# exactly and drives DLIO through its own launcher, which we replace with aio_launch).
SRC=$AIO_PREFIX/src
mkdir -p "$SRC"
[ -d "$SRC/mlc-storage/.git" ] || git clone -q "$MLC_STORAGE_REPO" "$SRC/mlc-storage"
git -C "$SRC/mlc-storage" fetch -q --tags && git -C "$SRC/mlc-storage" checkout -q "$MLC_STORAGE_COMMIT"

"$VENV/bin/python" - <<EOF
import torch, h5py, mpi4py, dlio_benchmark, sys
sys.path.insert(0, "$AIO_ROOT/bench/ml")
from aio_ml import h5c
h = h5c.get()
print("torch", torch.__version__, "h5py", h5py.version.version, "(HDF5", h5py.version.hdf5_version + ")",
      "mpi4py", mpi4py.__version__, "| aio_ml libhdf5", h.path, h.version, "async API:", h.has_async)
EOF
echo "$DLIO_COMMIT" > "$VENV/.ready-ml"
echo "bench/ml installed into $VENV"
