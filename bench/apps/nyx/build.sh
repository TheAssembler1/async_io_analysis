#!/usr/bin/env bash
# Build Nyx (Exec/Scaling, 3D, GPU) with AMReX native HDF5 plotfiles + the HDF5 async API,
# against the HDF5 1.14 in $AIO_PREFIX (bench/deps/build_deps.sh; never cray-hdf5 / spack).
#
#   AIO_MACHINE=perlmutter|tuolumne|local  bench/apps/nyx/build.sh
#
# Installs $AIO_APPS_PREFIX/nyx-<ver>/bin/nyx_Scaling and nyx-<ver>/env.sh.
# Notes:
#  * AMReX's CMake refuses AMReX_HDF5_ASYNC ("not yet supported", AMReXOptions.cmake) and its
#    GNU make no longer has USE_HDF5_ASYNC, but the code path (#ifdef AMREX_USE_HDF5_ASYNC in
#    Src/Extern/HDF5/AMReX_PlotFileUtilHDF5.cpp: H5Fopen/H5Dcreate/H5Dwrite/H5Fclose_async into
#    a global event set, H5ESwait at the start of the next plotfile and at Finalize) is
#    intact: we define the macro through the compiler flags. It needs only libhdf5 >= 1.13
#    (H5ES API); the async VOL connector is loaded at run time (HDF5_VOL_CONNECTOR).
#    With the native VOL the same binary writes synchronously (sync baseline).
#  * The AMReX code frees its write buffers right after H5Dwrite_async, so vol-async must be
#    built with ENABLE_WRITE_MEMCPY=ON (bench/deps/build_deps.sh does).
#  * Nyx_HEATCOOL=OFF: no SUNDIALS dependency.
# Refs: https://amrex-codes.github.io/amrex/docs_html/IO.html (HDF5 plotfiles),
#       https://amrex-astro.github.io/Nyx/docs_html/ (building), Nyx CMakeLists.txt options.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export AIO_ROOT=${AIO_ROOT:-$(cd "$HERE/../../.." && pwd)}
: "${AIO_MACHINE:?set AIO_MACHINE=perlmutter|tuolumne|local}"
[ "$AIO_MACHINE" = perlmutter ] && export AIO_NODE_TYPE=${AIO_NODE_TYPE:-gpu}
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh"
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/deps/versions.sh"
# shellcheck source=/dev/null
source "$HERE/../app_versions.sh"

AIO_APPS_PREFIX=${AIO_APPS_PREFIX:-$AIO_PREFIX/apps}
SRC=$AIO_APPS_PREFIX/src
BLD=$AIO_APPS_PREFIX/build
INST=$AIO_APPS_PREFIX/nyx-$NYX_VERSION
J=${AIO_BUILD_JOBS:-16}
mkdir -p "$SRC" "$BLD" "$INST/bin" "$AIO_APPS_PREFIX/logs"
LOG=$AIO_APPS_PREFIX/logs/nyx-build.log
echo "Nyx build $(date) machine=$AIO_MACHINE prefix=$AIO_PREFIX" | tee "$LOG"
if [ ! -e "$AIO_PREFIX/.ready-hdf5" ] && [ -z "${AIO_SKIP_DEPS_CHECK:-}" ]; then
  echo "ERROR: $AIO_PREFIX/.ready-hdf5 missing: run bench/deps/build_deps.sh first" >&2; exit 1
fi

case "${AIO_GPU_RUNTIME:-none}" in
  cuda)
    BACKEND=CUDA; OMP=OFF
    export CC=$AIO_CC CXX=$AIO_CXX
    export CUDACXX=${CUDACXX:-$(command -v nvcc)} CUDAHOSTCXX=$AIO_CXX
    export CUDAARCHS=${AIO_CUDA_ARCH:-80}
    GPU_ARGS=(-DCMAKE_CUDA_ARCHITECTURES="$CUDAARCHS" -DAMReX_CUDA_ARCH="${CUDAARCHS:0:1}.${CUDAARCHS:1}"
              -DCMAKE_CUDA_FLAGS="-DAMREX_USE_HDF5_ASYNC")
    ;;
  hip)
    BACKEND=HIP; OMP=OFF
    export CC=${AIO_HIP_CC:-$(command -v amdclang || echo "$AIO_CC")}
    export CXX=${AIO_HIP_CXX:-$(command -v amdclang++ || echo "$AIO_CXX")}
    export HIPCXX=$CXX
    export AMREX_AMD_ARCH=${AIO_GPU_ARCH:-gfx942}
    export LDFLAGS="${LDFLAGS:-} ${PE_MPICH_GTL_DIR_amd_gfx942:-} ${PE_MPICH_GTL_LIBS_amd_gfx942:-}"  # CONFIRM
    GPU_ARGS=(-DAMReX_AMD_ARCH="$AMREX_AMD_ARCH" -DCMAKE_HIP_ARCHITECTURES="$AMREX_AMD_ARCH"
              -DCMAKE_HIP_FLAGS="-DAMREX_USE_HDF5_ASYNC")
    ;;
  *)
    BACKEND=NONE; OMP=ON
    export CC=${AIO_MPICC:-mpicc} CXX=${AIO_MPICXX:-mpicxx}
    GPU_ARGS=()
    ;;
esac
echo "backend=$BACKEND CC=$CC CXX=$CXX" | tee -a "$LOG"

# ---------------------------------------------------------------- sources + patches
if [ ! -d "$SRC/Nyx/.git" ]; then git clone --quiet "$NYX_REPO" "$SRC/Nyx"; fi
git -C "$SRC/Nyx" fetch --quiet --tags origin || true
git -C "$SRC/Nyx" checkout --quiet --force "$NYX_VERSION"
git -C "$SRC/Nyx" clean -fdq   # files added by the patch survive the checkout and would make it fail
git -C "$SRC/Nyx" submodule update --init --quiet subprojects/amrex   # not sundials
git -C "$SRC/Nyx/subprojects/amrex" checkout --quiet --force "$NYX_AMREX_COMMIT"
apply_patch() {
  if git -C "$1" apply --reverse --check "$2" 2>/dev/null; then echo "already applied: $(basename "$2")"
  else git -C "$1" apply "$2"; echo "applied $(basename "$2")"; fi
}
apply_patch "$SRC/Nyx" "$HERE/patches/nyx-$NYX_VERSION-aio.patch"
apply_patch "$SRC/Nyx/subprojects/amrex" "$HERE/patches/amrex-hdf5-aio-timing.patch"

# ---------------------------------------------------------------- configure + build
B=$BLD/nyx-$NYX_VERSION-$AIO_MACHINE-$BACKEND
cmake -S "$SRC/Nyx" -B "$B" -DCMAKE_BUILD_TYPE=Release \
  -DNyx_MPI=ON -DNyx_MPI_THREAD_MULTIPLE=ON -DNyx_OMP=$OMP -DNyx_GPU_BACKEND=$BACKEND \
  -DNyx_HYDRO=ON -DNyx_HEATCOOL=OFF -DNyx_SINGLE_PRECISION_PARTICLES=ON \
  -DAMReX_HDF5=ON -DAMReX_TINY_PROFILE=ON \
  -DHDF5_PREFER_PARALLEL=ON -DHDF5_DIR="$AIO_PREFIX/cmake" -DHDF5_ROOT="$AIO_PREFIX" \
  -DCMAKE_PREFIX_PATH="$AIO_PREFIX" \
  -DCMAKE_CXX_FLAGS="-DAMREX_USE_HDF5_ASYNC" \
  -DCMAKE_BUILD_RPATH="$AIO_PREFIX/lib" -DCMAKE_INSTALL_RPATH="$AIO_PREFIX/lib" \
  "${GPU_ARGS[@]}" 2>&1 | tee -a "$LOG"
# FindHDF5 module mode (amdclang) leaves HDF5_DIR-NOTFOUND and sets HDF5_C_INCLUDE_DIR instead
v=$(grep -E "^(HDF5_DIR|HDF5_C_INCLUDE_DIR):[A-Z]+=/" "$B/CMakeCache.txt" | head -1 | cut -d= -f2- || true)
case "$v" in "$AIO_PREFIX"*) echo "ok: HDF5_DIR=$v" ;;
  *) echo "ERROR: HDF5_DIR='$v' not under $AIO_PREFIX" >&2; exit 1 ;; esac
[ "${AIO_CONFIGURE_ONLY:-0}" = 1 ] && { echo "configure only: done"; exit 0; }
cmake --build "$B" -j "$J" --target nyx_Scaling >> "$LOG" 2>&1 || { tail -30 "$LOG"; exit 1; }
EXE=$(find "$B/Exec/Scaling" -maxdepth 1 -type f -name 'nyx_Scaling*' -perm -u+x | head -1)
cp -f "$EXE" "$INST/bin/nyx_Scaling"
cat > "$INST/env.sh" <<EOF
# generated by bench/apps/nyx/build.sh $(date -I)
export NYX_EXE=$INST/bin/nyx_Scaling NYX_VERSION=$NYX_VERSION NYX_BACKEND=$BACKEND
export LD_LIBRARY_PATH=$AIO_PREFIX/lib\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}
EOF
echo "Nyx: $INST/bin/nyx_Scaling"
ldd "$INST/bin/nyx_Scaling" | grep -E "hdf5" | tee -a "$LOG" || true
