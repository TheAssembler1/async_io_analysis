#!/usr/bin/env bash
# Build openPMD-api (with the aio HDF5-async patch) and WarpX (3D, GPU) against the HDF5 1.14 +
# ADIOS2 that bench/deps/build_deps.sh installed into $AIO_PREFIX (never cray-hdf5 / spack).
#
#   AIO_MACHINE=perlmutter|tuolumne|local  bench/apps/warpx/build.sh
#
# Installs into $AIO_APPS_PREFIX (default $AIO_PREFIX/apps):
#   openpmd-api-<ver>-aio/   libopenPMD (MPI, HDF5, ADIOS2)
#   warpx-<ver>/bin/warpx    + warpx-<ver>/env.sh (sourced by run.sh)
# Refs:
#   WarpX Perlmutter: https://warpx.readthedocs.io/en/latest/install/hpc/perlmutter.html
#     (Tools/machines/perlmutter-nersc/perlmutter_gpu_warpx.profile.example: PrgEnv-gnu,
#      craype-accel-nvidia80, cudatoolkit, CC/CXX=cc/CC, CUDAHOSTCXX=CC, CUDAARCHS=80)
#   WarpX Tuolumne:   https://warpx.readthedocs.io/en/latest/install/hpc/tuolumne.html
#     (tuolumne_mi300a_warpx.profile.example: rocm/6.4.1, CC/CXX=amdclang/amdclang++,
#      HIPCXX=CXX, AMREX_AMD_ARCH=gfx942, MPICH_GPU_SUPPORT_ENABLED=1, GTL via LDFLAGS)
#   WarpX CMake options: cmake/dependencies/{AMReX,openPMD}.cmake, CMakeLists.txt (26.12)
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
OPMD_INST=$AIO_APPS_PREFIX/openpmd-api-$OPENPMD_VERSION-aio
WARPX_INST=$AIO_APPS_PREFIX/warpx-$WARPX_VERSION
J=${AIO_BUILD_JOBS:-16}
CONFIGURE_ONLY=${AIO_CONFIGURE_ONLY:-0}     # 1: build openPMD-api, only configure WarpX
mkdir -p "$SRC" "$BLD" "$AIO_APPS_PREFIX/logs"
LOG=$AIO_APPS_PREFIX/logs/warpx-build.log
echo "WarpX build $(date) machine=$AIO_MACHINE prefix=$AIO_PREFIX" | tee "$LOG"

for c in hdf5 adios2; do
  if [ ! -e "$AIO_PREFIX/.ready-$c" ] && [ -z "${AIO_SKIP_DEPS_CHECK:-}" ]; then
    echo "ERROR: $AIO_PREFIX/.ready-$c missing: run bench/deps/build_deps.sh first" >&2; exit 1
  fi
done

# ---------------------------------------------------------------- compilers / GPU backend
case "${AIO_GPU_RUNTIME:-none}" in
  cuda)
    COMPUTE=CUDA
    export CC=$AIO_CC CXX=$AIO_CXX
    export CUDACXX=${CUDACXX:-$(command -v nvcc)} CUDAHOSTCXX=$AIO_CXX
    export CUDAARCHS=${AIO_CUDA_ARCH:-80}
    GPU_ARGS=(-DCMAKE_CUDA_ARCHITECTURES="$CUDAARCHS" -DAMReX_CUDA_ARCH="${CUDAARCHS:0:1}.${CUDAARCHS:1}")
    # CONFIRM: WarpX's profile pins gcc-native/13.2 because gcc 14 + nvcc 13.x broke pybind11;
    # we build no Python, but load gcc-native/13.2 if nvcc rejects the default host compiler.
    ;;
  hip)
    COMPUTE=HIP
    # WarpX Tuolumne profile: amdclang/amdclang++ (not the Cray wrappers) + GTL for GPU-aware MPI
    export CC=${AIO_HIP_CC:-$(command -v amdclang || echo "$AIO_CC")}
    export CXX=${AIO_HIP_CXX:-$(command -v amdclang++ || echo "$AIO_CXX")}
    export HIPCXX=$CXX
    export AMREX_AMD_ARCH=${AIO_GPU_ARCH:-gfx942}
    # CONFIRM: GTL variables are set by craype-accel-amd-gfx942 / cray-mpich on Tuolumne
    export LDFLAGS="${LDFLAGS:-} ${PE_MPICH_GTL_DIR_amd_gfx942:-} ${PE_MPICH_GTL_LIBS_amd_gfx942:-}"
    GPU_ARGS=(-DAMReX_AMD_ARCH="$AMREX_AMD_ARCH" -DCMAKE_HIP_ARCHITECTURES="$AMREX_AMD_ARCH")
    ;;
  *)
    COMPUTE=OMP
    export CC=${AIO_MPICC:-mpicc} CXX=${AIO_MPICXX:-mpicxx}
    GPU_ARGS=()
    ;;
esac
echo "compute=$COMPUTE CC=$CC CXX=$CXX" | tee -a "$LOG"

# ---------------------------------------------------------------- sources
git_at() {  # repo dir ref
  local repo=$1 dir=$2 ref=$3
  if [ ! -d "$SRC/$dir/.git" ]; then
    git clone --quiet "$repo" "$SRC/$dir"
  fi
  git -C "$SRC/$dir" fetch --quiet --tags origin || true
  git -C "$SRC/$dir" checkout --quiet --force "$ref"
}
apply_patch() {  # dir patch
  if git -C "$1" apply --reverse --check "$2" 2>/dev/null; then
    echo "patch already applied: $(basename "$2")"
  else
    git -C "$1" apply "$2"; echo "applied $(basename "$2")"
  fi
}
git_at "$OPENPMD_REPO" openPMD-api "$OPENPMD_VERSION"
apply_patch "$SRC/openPMD-api" "$HERE/patches/openpmd-api-$OPENPMD_VERSION-hdf5-async.patch"
# openPMD's FetchContent of release tarballs can be blocked behind proxies: use git clones
git_at "$NLOHMANN_JSON_REPO" nlohmann_json "$NLOHMANN_JSON_TAG"
git_at "$TOML11_REPO" toml11 "$TOML11_COMMIT"
git_at "$WARPX_REPO" warpx "$WARPX_VERSION"
apply_patch "$SRC/warpx" "$HERE/patches/warpx-$WARPX_VERSION-aio-profiling.patch"

check_cache() {  # cache var-regex: value must lie under $AIO_PREFIX
  local cache=$1 re=$2 v
  v=$(grep -E "^($re):[A-Z]+=" "$cache" | head -1 | cut -d= -f2- || true)
  case "$v" in
    "$AIO_PREFIX"*) echo "ok: $re -> $v" ;;
    *) echo "ERROR: $re -> '$v' is not under AIO_PREFIX=$AIO_PREFIX ($cache)" >&2; exit 1 ;;
  esac
}

# ---------------------------------------------------------------- openPMD-api
OB=$BLD/openpmd-api-$OPENPMD_VERSION-$AIO_MACHINE
CC_O=${AIO_MPICC:-$CC} CXX_O=${AIO_MPICXX:-$CXX}
[ "$COMPUTE" = HIP ] && CXX_O=$CXX && CC_O=$CC     # same toolchain as WarpX on Tuolumne
CC=$CC_O CXX=$CXX_O cmake -S "$SRC/openPMD-api" -B "$OB" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$OPMD_INST" -DCMAKE_INSTALL_LIBDIR=lib \
  -DBUILD_SHARED_LIBS=ON \
  -DopenPMD_USE_MPI=ON -DopenPMD_USE_HDF5=ON -DopenPMD_USE_ADIOS2=ON \
  -DopenPMD_USE_PYTHON=OFF -DopenPMD_BUILD_TESTING=OFF -DopenPMD_BUILD_EXAMPLES=OFF \
  -DopenPMD_BUILD_CLI_TOOLS=OFF -DopenPMD_INSTALL=ON \
  -DopenPMD_json_src="$SRC/nlohmann_json" -DopenPMD_toml11_src="$SRC/toml11" \
  -DHDF5_PREFER_PARALLEL=ON -DHDF5_DIR="$AIO_PREFIX/cmake" -DHDF5_ROOT="$AIO_PREFIX" \
  -DADIOS2_DIR="$AIO_PREFIX/lib/cmake/adios2" \
  -DCMAKE_PREFIX_PATH="$AIO_PREFIX" -DCMAKE_INSTALL_RPATH="$AIO_PREFIX/lib;$OPMD_INST/lib" \
  2>&1 | tee -a "$LOG"
check_cache "$OB/CMakeCache.txt" "HDF5_DIR|HDF5_C_INCLUDE_DIR"
check_cache "$OB/CMakeCache.txt" "ADIOS2_DIR"
cmake --build "$OB" -j "$J" >> "$LOG" 2>&1 || { tail -30 "$LOG"; exit 1; }
cmake --install "$OB" >> "$LOG"

# ---------------------------------------------------------------- WarpX
WB=$BLD/warpx-$WARPX_VERSION-$AIO_MACHINE-$COMPUTE
OMP_ARG=()
[ "$COMPUTE" = OMP ] || OMP_ARG=(-DAMReX_OMP=OFF)
cmake -S "$SRC/warpx" -B "$WB" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$WARPX_INST" \
  -DWarpX_COMPUTE="$COMPUTE" -DWarpX_DIMS=3 -DWarpX_PRECISION=DOUBLE \
  -DWarpX_MPI=ON -DWarpX_MPI_THREAD_MULTIPLE=ON \
  -DWarpX_OPENPMD=ON -DWarpX_openpmd_internal=OFF \
  -DWarpX_QED=OFF -DWarpX_FFT=OFF -DWarpX_EB=OFF -DWarpX_PYTHON=OFF -DWarpX_APP=ON \
  -DWarpX_LIB=OFF -DWarpX_IPO=OFF \
  -DWarpX_amrex_internal=ON -DWarpX_amrex_branch="$WARPX_AMREX_BRANCH" \
  -DAMReX_TINY_PROFILE=ON \
  -DopenPMD_DIR="$OPMD_INST/lib/cmake/openPMD" \
  -DCMAKE_PREFIX_PATH="$OPMD_INST;$AIO_PREFIX" \
  -DCMAKE_INSTALL_RPATH="$OPMD_INST/lib;$AIO_PREFIX/lib" -DCMAKE_BUILD_WITH_INSTALL_RPATH=OFF \
  "${GPU_ARGS[@]}" "${OMP_ARG[@]}" 2>&1 | tee -a "$LOG"
grep -E "^openPMD_DIR" "$WB/CMakeCache.txt" | tee -a "$LOG" || true
[ "$CONFIGURE_ONLY" = 1 ] && { echo "configure only: done"; exit 0; }
cmake --build "$WB" -j "$J" >> "$LOG" 2>&1 || { tail -30 "$LOG"; exit 1; }
cmake --install "$WB" >> "$LOG"
EXE=$(ls -1 "$WARPX_INST"/bin/warpx.3d* 2>/dev/null | head -1 || true)
[ -n "$EXE" ] || EXE=$(ls -1 "$WB"/bin/warpx.3d* | head -1)   # CONFIRM install layout
ln -sf "$EXE" "$WARPX_INST/bin/warpx" 2>/dev/null || { mkdir -p "$WARPX_INST/bin"; ln -sf "$EXE" "$WARPX_INST/bin/warpx"; }

cat > "$WARPX_INST/env.sh" <<EOF
# generated by bench/apps/warpx/build.sh $(date -I)
export WARPX_EXE=$WARPX_INST/bin/warpx
export WARPX_VERSION=$WARPX_VERSION OPENPMD_VERSION=$OPENPMD_VERSION WARPX_COMPUTE=$COMPUTE
export LD_LIBRARY_PATH=$OPMD_INST/lib:$AIO_PREFIX/lib\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}
EOF
echo "WarpX: $EXE"
ldd "$EXE" | grep -E "openPMD|hdf5|adios2" | tee -a "$LOG" || true
