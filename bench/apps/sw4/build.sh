#!/usr/bin/env bash
# Build SW4 (geodynamics/sw4, `raja` branch, pinned in versions.sh) for the EQSIM rows:
# RAJA + Umpire (CUDA sm_80 on Perlmutter GPU, HIP gfx942 on Tuolumne, OpenMP CPU on local),
# HDF5 1.14 (+ async VOL at run time) from $AIO_PREFIX (bench/deps/build_deps.sh), optional PDC.
#
#   AIO_MACHINE=perlmutter|tuolumne|local [SW4_WITH_PDC=0|1] [J=16] bench/apps/sw4/build.sh
#
# Steps (each skipped when its install exists; FORCE=1 redoes all):
#   1. RAJA $RAJA_TAG and Umpire $UMPIRE_TAG -> $AIO_APPS_PREFIX/sw4-tpl
#   2. clone SW4 at $SW4_COMMIT, apply patches/0001 (async-safe HDF5 checkpoint buffers,
#      timers -> per-step CSV, restart-read prefetch) [+ pdc/0002 + pdc/CheckPointPDC.C]
#   3. make sw4 with configs/make.inc.$AIO_MACHINE -> $AIO_PREFIX/sw4/bin/sw4 (+ env.sh)
# Build on a login node (Perlmutter: `module load gpu` env from machines/perlmutter.sh).
# Refs: SW4 Makefile + configs/make.raja.perlmutter.gcc, configs/make.rzadams (raja branch);
#       RAJA/Umpire CMake options: https://raja.readthedocs.io, https://umpire.readthedocs.io
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export AIO_ROOT=${AIO_ROOT:-$(cd "$HERE/../../.." && pwd)}
: "${AIO_MACHINE:?set AIO_MACHINE=perlmutter|tuolumne|local}"
[ "$AIO_MACHINE" = perlmutter ] && export AIO_NODE_TYPE=${AIO_NODE_TYPE:-gpu}
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh"
# shellcheck source=/dev/null
[ -f "$AIO_ROOT/bench/deps/versions.sh" ] && source "$AIO_ROOT/bench/deps/versions.sh"
# shellcheck source=versions.sh
source "$HERE/versions.sh"

J=${J:-${AIO_BUILD_JOBS:-16}}
AIO_APPS_PREFIX=${AIO_APPS_PREFIX:-$AIO_PREFIX/apps}
TPL=${SW4_TPL_PREFIX:-$AIO_APPS_PREFIX/sw4-tpl}
SRC=$AIO_APPS_PREFIX/src
INST=${SW4_PREFIX:-$AIO_PREFIX/sw4}
LOG=$AIO_APPS_PREFIX/logs
mkdir -p "$TPL" "$SRC" "$INST/bin" "$LOG"
if [ ! -e "$AIO_PREFIX/.ready-hdf5" ] && [ -z "${AIO_SKIP_DEPS_CHECK:-}" ]; then
  echo "ERROR: $AIO_PREFIX/.ready-hdf5 missing: run bench/deps/build_deps.sh first" >&2; exit 1
fi
export HDF5_HOME=${HDF5_HOME:-$AIO_PREFIX} PDC_HOME=${PDC_HOME:-$AIO_PREFIX}
export RAJA_HOME=$TPL UMPIRE_HOME=$TPL
[ -n "${SW4_WITH_PDC:-}" ] || { [ -e "$PDC_HOME/include/pdc.h" ] && SW4_WITH_PDC=1; }   # default: if PDC is built
export SW4_PDC=$([ "${SW4_WITH_PDC:-0}" = 1 ] && echo yes || echo no)

clone_at() {  # repo dir ref [--recursive]
  [ -d "$2/.git" ] || git clone -q ${4:+--recurse-submodules} "$1" "$2"
  git -C "$2" fetch -q origin "$3" 2>/dev/null || git -C "$2" fetch -q --tags origin
  git -C "$2" checkout -q -f "$3"
  [ -z "${4:-}" ] || git -C "$2" submodule update -q --init --recursive
}

# ---- 1. RAJA + Umpire ----------------------------------------------------------------------
case "${AIO_GPU_RUNTIME:-none}" in
  cuda)
    GPU_CMAKE=(-DENABLE_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES="${AIO_CUDA_ARCH:-80}"
               -DCMAKE_CUDA_HOST_COMPILER="$(command -v g++)" -DENABLE_OPENMP=OFF)
    TPL_CXX=$(command -v g++)        # CONFIRM: GNU host compiler (as upstream -ccbin gcc)
    ;;
  hip)
    # CONFIRM: amdclang++ from the loaded rocm module as RAJA/Umpire compiler on Tuolumne
    GPU_CMAKE=(-DENABLE_HIP=ON -DCMAKE_HIP_ARCHITECTURES="${AIO_GPU_ARCH:-gfx942}"
               -DROCM_PATH="${ROCM_PATH:-/opt/rocm}" -DENABLE_OPENMP=OFF)
    TPL_CXX=${AIO_HIP_CXX:-$(command -v amdclang++ || echo "${ROCM_PATH:-/opt/rocm}/llvm/bin/clang++")}
    ;;
  *)
    GPU_CMAKE=(-DENABLE_OPENMP=ON)
    TPL_CXX=$(command -v g++)
    ;;
esac
TPL_COMMON=(-DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$TPL" -DCMAKE_INSTALL_LIBDIR:STRING=lib  # untyped: CMake may make it $PWD/lib
            -DCMAKE_CXX_COMPILER="$TPL_CXX" -DCMAKE_CXX_STANDARD=20 -DENABLE_TESTS=OFF
            -DENABLE_EXAMPLES=OFF -DENABLE_BENCHMARKS=OFF -DENABLE_DOCS=OFF)

if [ ! -e "$TPL/.ready-raja-$RAJA_TAG" ] || [ -n "${FORCE:-}" ]; then
  echo "== RAJA $RAJA_TAG (${AIO_GPU_RUNTIME:-cpu})" | tee "$LOG/sw4-raja.log"
  clone_at "$RAJA_REPO" "$SRC/RAJA" "$RAJA_TAG" recursive >> "$LOG/sw4-raja.log" 2>&1
  rm -rf "$SRC/RAJA-build"
  cmake -S "$SRC/RAJA" -B "$SRC/RAJA-build" "${TPL_COMMON[@]}" "${GPU_CMAKE[@]}" \
    -DCAMP_USE_PLATFORM_DEFAULT_STREAM=ON `# was a -D in make.inc; camp now refuses that` \
    -DRAJA_ENABLE_TESTS=OFF -DRAJA_ENABLE_EXAMPLES=OFF -DRAJA_ENABLE_EXERCISES=OFF \
    -DRAJA_ENABLE_BENCHMARKS=OFF >> "$LOG/sw4-raja.log" 2>&1
  cmake --build "$SRC/RAJA-build" -j"$J" >> "$LOG/sw4-raja.log" 2>&1
  cmake --install "$SRC/RAJA-build" >> "$LOG/sw4-raja.log" 2>&1
  touch "$TPL/.ready-raja-$RAJA_TAG"
fi
if [ "${AIO_GPU_RUNTIME:-none}" != none ] && { [ ! -e "$TPL/.ready-umpire-$UMPIRE_TAG" ] || [ -n "${FORCE:-}" ]; }; then
  echo "== Umpire $UMPIRE_TAG" | tee "$LOG/sw4-umpire.log"
  clone_at "$UMPIRE_REPO" "$SRC/Umpire" "$UMPIRE_TAG" recursive >> "$LOG/sw4-umpire.log" 2>&1
  rm -rf "$SRC/Umpire-build"
  # CONFIRM: reuse RAJA's installed camp so both libraries agree on camp's resources/streams
  # (FILE_RESOURCE off as in upstream FRONTIER.INSTALL.txt)
  cmake -S "$SRC/Umpire" -B "$SRC/Umpire-build" "${TPL_COMMON[@]}" "${GPU_CMAKE[@]}" \
    -Dcamp_DIR="$TPL/lib/cmake/camp" -DUMPIRE_ENABLE_C=OFF -DUMPIRE_ENABLE_TOOLS=OFF \
    -DUMPIRE_ENABLE_FILE_RESOURCE=OFF \
    -DUMPIRE_ENABLE_TESTS=OFF >> "$LOG/sw4-umpire.log" 2>&1
  cmake --build "$SRC/Umpire-build" -j"$J" >> "$LOG/sw4-umpire.log" 2>&1
  cmake --install "$SRC/Umpire-build" >> "$LOG/sw4-umpire.log" 2>&1
  touch "$TPL/.ready-umpire-$UMPIRE_TAG"
fi

# ---- 2. SW4 source + patches -------------------------------------------------------------
S=$SRC/sw4
echo "== SW4 $SW4_BRANCH@$SW4_COMMIT (pdc=$SW4_PDC)" | tee "$LOG/sw4-build.log"
clone_at "$SW4_REPO" "$S" "$SW4_COMMIT" >> "$LOG/sw4-build.log" 2>&1
git -C "$S" clean -qfdx -e configs/make.inc
git -C "$S" apply "$HERE/patches/0001-sw4-aio-async-ckpt-restart-timers.patch"
# SW4 rebinds each rank to all cores near its GPU, undoing aio_bind.sh's placement: keep ours when set.
sed -i 's/nvmlDeviceSetCpuAffinity(nvdev)/(getenv("AIO_GROUP_CORES") ? NVML_SUCCESS : nvmlDeviceSetCpuAffinity(nvdev))/' "$S/src/Mspace.C"
if [ "$SW4_PDC" = yes ]; then
  git -C "$S" apply "$HERE/pdc/0002-pdc-hooks.patch"
  cp "$HERE/pdc/CheckPointPDC.C" "$HERE/pdc/pdc_cxx.h" "$S/src/"
  [ -e "$PDC_HOME/include/pdc.h" ] || { echo "ERROR: $PDC_HOME/include/pdc.h missing" >&2; exit 1; }
fi
cp "$HERE/configs/make.inc.$AIO_MACHINE" "$S/configs/make.inc"

# ---- 3. make ---------------------------------------------------------------------------------
export SW4_FC=${SW4_FC:-gfortran}                 # tuolumne make.inc only
export SW4_LAPACK_LIBS=${SW4_LAPACK_LIBS:--lsci_cray}  # tuolumne make.inc only. CONFIRM
MK=Makefile
[ "${AIO_GPU_RUNTIME:-none}" = hip ] && MK=Makefile.hipcc   # upstream HIP build (FRONTIER.INSTALL.txt)
(cd "$S" && make -f $MK -j"$J" sw4 HDF5_HOME="$HDF5_HOME" PDC_HOME="$PDC_HOME" \
   RAJA_HOME="$RAJA_HOME" UMPIRE_HOME="$UMPIRE_HOME") >> "$LOG/sw4-build.log" 2>&1 || {
  echo "ERROR: SW4 build failed, see $LOG/sw4-build.log" >&2; tail -30 "$LOG/sw4-build.log" >&2; exit 1; }
EXE=$(ls -t "$S"/optimize*/sw4 | head -1)
cp "$EXE" "$INST/bin/sw4.new" && mv -f "$INST/bin/sw4.new" "$INST/bin/sw4"   # works while a job runs the old one
cat > "$INST/env.sh" <<EOF
# SW4 $SW4_COMMIT built $(date -I) for $AIO_MACHINE (pdc=$SW4_PDC)
export LD_LIBRARY_PATH=$TPL/lib:$AIO_PREFIX/lib\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}
EOF
echo "$SW4_COMMIT pdc=$SW4_PDC raja=$RAJA_TAG umpire=$UMPIRE_TAG" > "$INST/.ready-sw4"
echo "SW4 installed: $INST/bin/sw4" | tee -a "$LOG/sw4-build.log"
