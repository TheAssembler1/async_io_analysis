#!/usr/bin/env bash
# Build the I/O software stack into $AIO_PREFIX for one machine.
#   AIO_MACHINE=perlmutter|tuolumne|local  AIO_PREFIX=<install dir>  [J=<jobs>] [FORCE=1]
#   bench/deps/build_deps.sh [component...]
# Components (default order): argobots hdf5 vol-async adios2 libfabric mercury pdc h5bench
#   libfabric is skipped unless the machine profile sets AIO_LIBFABRIC=build.
# Trace-mode components (on request only, for AIO_TRACE): darshan vol-async-trace pdc-timing
# Versions come from bench/deps/versions.sh. Each component logs to $AIO_PREFIX/logs/<c>.log
# and writes $AIO_PREFIX/.ready-<c> (containing its pin) on success; a component whose
# .ready file matches the current pin is skipped (idempotent). FORCE=1 rebuilds.
#
# Run on a login node (Perlmutter) / login node (Tuolumne): both allow compiling there.
# Perlmutter: https://docs.nersc.gov/development/compilers/wrappers/
# Tuolumne:   https://hpc.llnl.gov/documentation/user-guides/using-el-capitan-systems
set -euo pipefail
AIO_ROOT=${AIO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
export AIO_ROOT
: "${AIO_MACHINE:?set AIO_MACHINE=perlmutter|tuolumne|local}"
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh"
# shellcheck source=versions.sh
source "$AIO_ROOT/bench/deps/versions.sh"
: "${AIO_PREFIX:?set AIO_PREFIX}"
J=${J:-16}
SRC=$AIO_PREFIX/src
LOGS=$AIO_PREFIX/logs
mkdir -p "$SRC" "$LOGS" "$AIO_PREFIX/bin" "$AIO_PREFIX/lib"

export CMAKE_PREFIX_PATH="$AIO_PREFIX${CMAKE_PREFIX_PATH:+:$CMAKE_PREFIX_PATH}"
export PKG_CONFIG_PATH="$AIO_PREFIX/lib/pkgconfig:$AIO_PREFIX/lib64/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
export LD_LIBRARY_PATH="$AIO_PREFIX/lib:$AIO_PREFIX/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
CMAKE_COMMON=(-DCMAKE_INSTALL_PREFIX="$AIO_PREFIX" -DCMAKE_BUILD_TYPE=Release
  -DCMAKE_INSTALL_LIBDIR=lib -DBUILD_SHARED_LIBS=ON -DCMAKE_POLICY_VERSION_MINIMUM=3.5
  -DCMAKE_INSTALL_RPATH="$AIO_PREFIX/lib" -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON)

fetch() {  # url file
  if [ ! -s "$2" ]; then curl -fsSL --retry 3 -o "$2.part" "$1" && mv "$2.part" "$2"; fi
}
git_at() {  # repo dir ref
  [ -d "$2/.git" ] || { rm -rf "$2"; git clone -q "$1" "$2"; }
  git -C "$2" fetch -q --tags origin 2>/dev/null || true
  git -C "$2" reset -q --hard && git -C "$2" clean -qfdx
  git -C "$2" checkout -q "$3"
}

build_argobots() {  # plain C (no MPI)
  fetch "$ARGOBOTS_URL" argobots-$ARGOBOTS_VERSION.tar.gz
  rm -rf argobots-$ARGOBOTS_VERSION && tar xf argobots-$ARGOBOTS_VERSION.tar.gz
  cd argobots-$ARGOBOTS_VERSION
  # --enable-affinity: needed for ABT_SET_AFFINITY (async VOL ES pinning per placement)
  CC=$AIO_CC ./configure --prefix="$AIO_PREFIX" --libdir="$AIO_PREFIX/lib" --enable-affinity
  make -j"$J"
  make install
}
pin_argobots() { echo "$ARGOBOTS_VERSION+affinity"; }

build_hdf5() {  # parallel + thread-safe (required by vol-async); NOT cray-hdf5
  fetch "$HDF5_URL" hdf5-$HDF5_VERSION.tar.gz
  rm -rf hdf5-$HDF5_VERSION hdf5-build && tar xf hdf5-$HDF5_VERSION.tar.gz
  CC=$AIO_MPICC cmake -S hdf5-$HDF5_VERSION -B hdf5-build "${CMAKE_COMMON[@]}" \
    -DHDF5_ENABLE_PARALLEL=ON -DHDF5_ENABLE_THREADSAFE=ON -DALLOW_UNSUPPORTED=ON \
    -DHDF5_BUILD_HL_LIB=ON -DHDF5_BUILD_CPP_LIB=OFF -DHDF5_BUILD_FORTRAN=OFF -DHDF5_BUILD_JAVA=OFF \
    -DBUILD_TESTING=OFF -DHDF5_BUILD_EXAMPLES=OFF -DHDF5_BUILD_TOOLS=ON \
    -DHDF5_ENABLE_Z_LIB_SUPPORT=OFF -DHDF5_ENABLE_SZIP_SUPPORT=OFF
  cmake --build hdf5-build -j"$J"
  cmake --install hdf5-build
}
pin_hdf5() { echo "$HDF5_VERSION"; }

build_vol-async() {
  git_at "$VOLASYNC_REPO" vol-async "$VOLASYNC_TAG"
  # 1 s / 100 ms back-offs in H5VL_async_request_wait -> 1 ms (see paper)
  git -C vol-async apply "$AIO_ROOT/$VOLASYNC_PATCH"
  rm -rf vol-async-build
  CC=$AIO_MPICC CXX=$AIO_MPICXX cmake -S vol-async -B vol-async-build "${CMAKE_COMMON[@]}" \
    -DHDF5_DIR="$AIO_PREFIX/cmake" -DHDF5_ROOT="$AIO_PREFIX" -DABT_DIR="$AIO_PREFIX" \
    -DENABLE_WRITE_MEMCPY=ON -DBUILD_TESTING=OFF
  cmake --build vol-async-build -j"$J"
  cmake --install vol-async-build
  # HDF5 dlopens every library in HDF5_PLUGIN_PATH while searching for a connector; with
  # $AIO_PREFIX/lib that loads mercury, libfabric, adios2... and crashed in libkrb5 init.
  # Give the async VOL a directory of its own.
  mkdir -p "$AIO_PREFIX/lib/hdf5_plugin"
  ln -sf ../libh5async.so "$AIO_PREFIX/lib/hdf5_plugin/libh5async.so"
}
pin_vol-async() { echo "$VOLASYNC_TAG+$(md5sum < "$AIO_ROOT/$VOLASYNC_PATCH" | cut -c1-8)"; }

build_adios2() {
  # git tag (github archive tarballs come from codeload.github.com, which may be blocked)
  git_at "$ADIOS2_REPO" ADIOS2-$ADIOS2_VERSION "$ADIOS2_TAG"
  rm -rf adios2-build
  # opt-in per-step fdatasync (ADIOS2_FSYNC=1), see adios2-fsync.patch
  patch -p1 -d ADIOS2-$ADIOS2_VERSION < "$AIO_ROOT/$ADIOS2_PATCH"
  CC=$AIO_MPICC CXX=$AIO_MPICXX FC=$AIO_MPIFC cmake -S ADIOS2-$ADIOS2_VERSION -B adios2-build "${CMAKE_COMMON[@]}" \
    -DADIOS2_USE_MPI=ON -DADIOS2_USE_Fortran=OFF -DADIOS2_USE_Python=OFF -DADIOS2_USE_HDF5=OFF \
    -DADIOS2_USE_SST=OFF -DADIOS2_USE_CUDA=OFF -DADIOS2_USE_Kokkos=OFF -DADIOS2_USE_Campaign=OFF \
    -DADIOS2_USE_ZeroMQ=OFF -DADIOS2_USE_Blosc2=OFF -DADIOS2_USE_BZip2=OFF -DADIOS2_USE_ZFP=OFF \
    -DADIOS2_USE_SZ=OFF -DADIOS2_USE_MGARD=OFF -DADIOS2_USE_PNG=OFF -DADIOS2_USE_AWSSDK=OFF \
    -DADIOS2_USE_DataSpaces=OFF -DADIOS2_USE_DAOS=OFF -DADIOS2_USE_UCX=OFF -DADIOS2_USE_libfabric=OFF \
    -DBUILD_TESTING=OFF -DADIOS2_BUILD_EXAMPLES=OFF
  cmake --build adios2-build -j"$J"
  cmake --install adios2-build
}
pin_adios2() { echo "$ADIOS2_VERSION+$(md5sum < "$AIO_ROOT/$ADIOS2_PATCH" | cut -c1-8)"; }

build_libfabric() {  # only for AIO_LIBFABRIC=build (local); HPC machines use Cray libfabric (CXI)
  fetch "$LIBFABRIC_URL" libfabric-$LIBFABRIC_VERSION.tar.bz2
  rm -rf libfabric-$LIBFABRIC_VERSION && tar xf libfabric-$LIBFABRIC_VERSION.tar.bz2
  cd libfabric-$LIBFABRIC_VERSION
  CC=$AIO_CC ./configure --prefix="$AIO_PREFIX" --libdir="$AIO_PREFIX/lib" \
    --enable-tcp --enable-shm --enable-sockets=no --enable-verbs=no --enable-psm3=no \
    --enable-efa=no --enable-usnic=no --enable-opx=no --enable-ucx=no --disable-static
  make -j"$J"
  make install
}
pin_libfabric() { echo "$LIBFABRIC_VERSION"; }

build_mercury() {  # NA OFI (cxi on HPC, tcp locally) + SM
  fetch "$MERCURY_URL" mercury-$MERCURY_VERSION.tar.bz2
  rm -rf mercury-$MERCURY_VERSION mercury-build && tar xf mercury-$MERCURY_VERSION.tar.bz2
  local ofi=()
  [ -n "${AIO_LIBFABRIC_DIR:-}" ] && ofi=(-DOFI_ROOT="$AIO_LIBFABRIC_DIR")
  # CONFIRM: the Cray `libfabric` module provides libfabric.pc (else set AIO_LIBFABRIC_DIR)
  pkg-config --exists libfabric || [ -n "${AIO_LIBFABRIC_DIR:-}" ] || { echo "libfabric.pc not found (module load libfabric?)"; return 1; }
  echo "libfabric $(pkg-config --modversion libfabric 2>/dev/null) ${AIO_LIBFABRIC_DIR:-$(pkg-config --variable=libdir libfabric 2>/dev/null)}"
  CC=$AIO_CC CXX=$AIO_CXX cmake -S mercury-$MERCURY_VERSION -B mercury-build "${CMAKE_COMMON[@]}" "${ofi[@]}" \
    -DNA_USE_OFI=ON -DNA_USE_SM=ON -DNA_USE_UCX=OFF -DNA_USE_PSM=OFF -DNA_USE_PSM2=OFF \
    -DMERCURY_USE_BOOST_PP=ON -DMERCURY_USE_CHECKSUMS=OFF -DBUILD_TESTING=OFF -DBUILD_EXAMPLES=OFF
  cmake --build mercury-build -j"$J"
  cmake --install mercury-build
}
pin_mercury() { echo "$MERCURY_VERSION+ofi"; }

# pdc-idle-flush-use-after-free: the server's idle-flush thread walks the cache list while a client's
#   flush frees it.
# pdc-obj-create-uninitialized: PDC_obj_create uses two server ids that only global objects set.
#   Cray clang (cce 20, -O3) therefore drops the "global?" test, every rank of PDCobj_create_coll
#   creates the object, and the server's "identical metadata" message then prints its rank as %s:
#   segfault of every server but 0 at the first object. GCC keeps the test.
# pdc-client-progress-timeout: env PDC_CLIENT_PROGRESS_TIMEOUT_MS / PDC_CLIENT_PROGRESS_SLEEP_US for the
#   client's progress thread. Unset = HG_Progress timeout 0 instead of 100 ms (sleep between calls stays
#   1 ms). In PDC's busy mode the timeout is time spent spinning on
#   the rank's core. Best setting of the knob sweep on Perlmutter (branch perlmutter-jobs,
#   results/perlmutter/knobs*.csv, ofi+cxi, 32 clients): thread CPU 50% -> 0%, compute slowdown on a
#   shared core 1.96x -> 1.01x (STREAM 1.35x -> 1.04x), transfer close 30-60 ms -> 1 ms. The transfer
#   itself runs slower while the rank computes (fma 26.7 -> 21.8 GiB/s), but compute + transfer drops
#   4.6 s -> 2.3 s. The sweep did not cover the servers, which still busy-poll.
# pdc-server-progress-knobs: env PDC_SERVER_PROGRESS_TIMEOUT_MS / PDC_SERVER_PROGRESS_SLEEP_US for the
#   server's main loop (HG_Progress timeout; sleep after an idle HG_Progress). Unset = upstream (200 ms,
#   no sleep): the server spins a whole core even when idle (local check: 100% -> 3% of a core with
#   0 ms / 1000 us). Not used by any run until a setting is validated on Perlmutter.
# pdc-timing.patch is applied only by build_pdc-timing (it touches PDC_TIMING code alone).
pdc_patches() { local f; for f in "$AIO_ROOT"/bench/deps/pdc-*.patch; do [ "${f##*/}" = pdc-timing.patch ] || echo "$f"; done; }
patch_pdc() {  # <dir>
  local f; for f in $(pdc_patches); do patch -p1 -d "$1" < "$f" || return 1; done
}

build_pdc() {
  git_at "$PDC_REPO" pdc "$PDC_COMMIT"
  patch_pdc pdc
  # Mercury >= 2.3 no longer ships mercury_list.h; PDC includes it but uses none of its macros.
  grep -rl '#include "mercury_list.h"' pdc/src | xargs -r sed -i 's|#include "mercury_list.h"|/* aio: mercury_list.h dropped (Mercury 2.4) */|'
  rm -rf pdc-build
  # -lrt: PDC uses shm_open without linking librt, which glibc < 2.34 (Tuolumne, RHEL 8) needs
  CC=$AIO_MPICC CXX=$AIO_MPICXX cmake -S pdc -B pdc-build "${CMAKE_COMMON[@]}" \
    -DMERCURY_DIR="$AIO_PREFIX/share/cmake/mercury" \
    -DCMAKE_C_STANDARD_LIBRARIES=-lrt -DPDC_ENABLE_MPI=ON -DMPI_C_COMPILER="$(command -v "$AIO_MPICC")" -DBUILD_TESTING=OFF -DBUILD_MPI_TESTING=OFF -DPDC_ENABLE_FASTBIT=OFF \
    -DPDC_SERVER_CACHE=ON -DCMAKE_C_FLAGS="-Wno-error -fcommon ${AIO_PDC_CFLAGS:-}"  # tentative definitions shared across files (gcc>=10 / clang default -fno-common)
  cmake --build pdc-build -j"$J"
  cmake --install pdc-build
  # PDC does not always install every runtime tool; copy the server binaries explicitly.
  for b in pdc_server close_server; do
    [ -x "$AIO_PREFIX/bin/$b" ] || { f=$(find pdc-build -name "$b" -type f -perm -u+x | head -1); [ -n "$f" ] && cp "$f" "$AIO_PREFIX/bin/"; }
  done
  [ -x "$AIO_PREFIX/bin/pdc_server" ]
  # Given just "cc", FindMPI can pick /usr/bin/cc, find no MPI, and PDC silently builds without it:
  # every client and server then believes it is alone (hence MPI_C_COMPILER above and this check).
  nm -D "$AIO_PREFIX/lib/libpdc.so" | grep MPI_Comm_ > /dev/null || { echo "PDC was built without MPI"; return 1; }
}
pin_pdc() { echo "$PDC_COMMIT+$(cat $(pdc_patches) | md5sum | cut -c1-8)"; }

build_h5bench() {  # VPIC-IO / BD-CATS-IO kernels with async VOL support
  git_at "$H5BENCH_REPO" h5bench "$H5BENCH_TAG"
  git -C h5bench submodule update -q --init --recursive || true
  rm -rf h5bench-build
  HDF5_HOME=$AIO_PREFIX ASYNC_HOME=$AIO_PREFIX HDF5_DIR=$AIO_PREFIX \
  CC=$AIO_MPICC CXX=$AIO_MPICXX cmake -S h5bench -B h5bench-build "${CMAKE_COMMON[@]}" \
    -DHDF5_ROOT="$AIO_PREFIX" -DHDF5_PREFER_PARALLEL=ON -DHDF5_NO_FIND_PACKAGE_CONFIG_FILE=OFF \
    -DWITH_ASYNC_VOL=ON -DCMAKE_C_FLAGS="-I$AIO_PREFIX/include -L$AIO_PREFIX/lib" \
    -DBUILD_SHARED_LIBS=OFF   # h5bench does not install libh5bench_util.so
  HDF5_HOME=$AIO_PREFIX ASYNC_HOME=$AIO_PREFIX cmake --build h5bench-build -j"$J"
  cmake --install h5bench-build
}
pin_h5bench() { echo "$H5BENCH_TAG+async+static"; }

# ---------------------------------------------------------------- trace-mode builds (AIO_TRACE)
build_darshan() {  # darshan-runtime: POSIX, MPI-IO, HDF5 (our HDF5), DXT; logs to $DARSHAN_LOGPATH
  git_at "$DARSHAN_REPO" darshan "$DARSHAN_TAG"
  (cd darshan && ./prepare.sh)
  rm -rf darshan-build && mkdir darshan-build && cd darshan-build
  # --with-log-path-by-env: the run sets DARSHAN_LOGPATH=$AIO_OUTDIR/trace/<config>/darshan
  # --with-jobid-env: Slurm / Flux job id (NONE locally -> pid)
  local jobid=NONE
  case ${AIO_SCHEDULER:-none} in slurm) jobid=SLURM_JOB_ID ;; flux) jobid=FLUX_JOB_ID ;; esac
  CC=$AIO_MPICC ../darshan/darshan-runtime/configure --prefix="$AIO_PREFIX/darshan" \
    --with-log-path-by-env=DARSHAN_LOGPATH --with-jobid-env=$jobid \
    --enable-hdf5-mod --with-hdf5="$AIO_PREFIX"          # DXT module is on by default in 3.4
  make -j"$J"
  make install
  # darshan-util (darshan-parser / darshan-dxt-parser) to read the logs; needs zlib headers
  cd .. && rm -rf darshan-util-build && mkdir darshan-util-build && cd darshan-util-build
  { CC=$AIO_CC ../darshan/darshan-util/configure --prefix="$AIO_PREFIX/darshan" && make -j"$J" && make install; } \
    || echo "darshan-util not built (zlib-devel?); parse logs elsewhere (pip install darshan / module load darshan)"
  [ -e "$AIO_PREFIX/darshan/lib/libdarshan.so" ]
}
pin_darshan() { echo "$DARSHAN_TAG+hdf5-$HDF5_VERSION"; }

build_vol-async-trace() {  # vol-async with ENABLE_DBG_MSG: rank-0 timeline of VOL calls / ABT tasks
  git_at "$VOLASYNC_REPO" vol-async-trace "$VOLASYNC_TAG"
  git -C vol-async-trace apply "$AIO_ROOT/$VOLASYNC_PATCH"
  rm -rf vol-async-trace-build
  CC=$AIO_MPICC CXX=$AIO_MPICXX cmake -S vol-async-trace -B vol-async-trace-build "${CMAKE_COMMON[@]}" \
    -DCMAKE_INSTALL_PREFIX="$AIO_PREFIX/vol-async-trace" -DCMAKE_INSTALL_RPATH="$AIO_PREFIX/lib" \
    -DHDF5_DIR="$AIO_PREFIX/cmake" -DHDF5_ROOT="$AIO_PREFIX" -DABT_DIR="$AIO_PREFIX" \
    -DENABLE_WRITE_MEMCPY=ON -DENABLE_DBG_MSG=ON -DBUILD_TESTING=OFF
  cmake --build vol-async-trace-build -j"$J"
  cmake --install vol-async-trace-build
  mkdir -p "$AIO_PREFIX/lib/hdf5_plugin_trace"
  ln -sf "$AIO_PREFIX/vol-async-trace/lib/libh5async.so" "$AIO_PREFIX/lib/hdf5_plugin_trace/libh5async.so"
}
pin_vol-async-trace() { echo "$(pin_vol-async)+dbgmsg"; }

build_pdc-timing() {  # PDC with timing (server/client per-RPC timestamp logs) in its own prefix.
  # NB: the subdirectories test PDC_ENABLE_TIMING (the top-level option PDC_TIMING alone does nothing)
  git_at "$PDC_REPO" pdc-timing "$PDC_COMMIT"
  patch_pdc pdc-timing
  # upstream reads freed args in the PDC_TIMING block of transfer_request_wait_all_bulk_transfer_cb
  # (server segfault on the first PDCregion_transfer_wait_all); moved before the free
  git -C pdc-timing apply "$AIO_ROOT/bench/deps/pdc-timing.patch"
  grep -rl '#include "mercury_list.h"' pdc-timing/src | xargs -r sed -i 's|#include "mercury_list.h"|/* aio: mercury_list.h dropped (Mercury 2.4) */|'
  rm -rf pdc-timing-build
  CC=$AIO_MPICC CXX=$AIO_MPICXX cmake -S pdc-timing -B pdc-timing-build "${CMAKE_COMMON[@]}" \
    -DCMAKE_INSTALL_PREFIX="$AIO_PREFIX/pdc-timing" -DCMAKE_INSTALL_RPATH="$AIO_PREFIX/pdc-timing/lib;$AIO_PREFIX/lib" \
    -DMERCURY_DIR="$AIO_PREFIX/share/cmake/mercury" \
    -DCMAKE_C_STANDARD_LIBRARIES=-lrt -DPDC_ENABLE_MPI=ON -DMPI_C_COMPILER="$(command -v "$AIO_MPICC")" -DBUILD_TESTING=OFF -DBUILD_MPI_TESTING=OFF -DPDC_ENABLE_FASTBIT=OFF \
    -DPDC_SERVER_CACHE=ON -DPDC_TIMING=ON -DPDC_ENABLE_TIMING=ON -DCMAKE_C_FLAGS="-Wno-error -fcommon ${AIO_PDC_CFLAGS:-}"
  cmake --build pdc-timing-build -j"$J"
  cmake --install pdc-timing-build
  for b in pdc_server close_server; do
    [ -x "$AIO_PREFIX/pdc-timing/bin/$b" ] || { f=$(find pdc-timing-build -name "$b" -type f -perm -u+x | head -1); [ -n "$f" ] && mkdir -p "$AIO_PREFIX/pdc-timing/bin" && cp "$f" "$AIO_PREFIX/pdc-timing/bin/"; }
  done
  [ -x "$AIO_PREFIX/pdc-timing/bin/pdc_server" ]
}
pin_pdc-timing() { echo "$(pin_pdc)+enable-timing+$(md5sum < "$AIO_ROOT/bench/deps/pdc-timing.patch" | cut -c1-8)"; }

COMPONENTS=${*:-$AIO_DEPS_COMPONENTS_DEFAULT}
echo "AIO_MACHINE=$AIO_MACHINE AIO_PREFIX=$AIO_PREFIX J=$J"
echo "CC=$AIO_CC MPICC=$AIO_MPICC ($(command -v "$AIO_MPICC" || echo missing))"
for c in $COMPONENTS; do
  if [ "$c" = libfabric ] && [ "${AIO_LIBFABRIC:-system}" != build ]; then
    echo "=== libfabric: using system libfabric (${AIO_LIBFABRIC_DIR:-pkg-config})"; continue
  fi
  declare -F "build_$c" >/dev/null || { echo "unknown component '$c' (known: $AIO_DEPS_COMPONENTS_DEFAULT $AIO_DEPS_TRACE_COMPONENTS)"; exit 2; }
  pin=$(pin_"$c")
  stamp=$AIO_PREFIX/.ready-$c
  if [ -z "${FORCE:-}" ] && [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$pin" ]; then
    echo "=== $c $pin: up to date"; continue
  fi
  rm -f "$stamp"
  echo "=== building $c $pin (log: $LOGS/$c.log)"
  set +e
  (set -ex; cd "$SRC"; build_"$c") > "$LOGS/$c.log" 2>&1
  rc=$?
  set -e
  if [ $rc = 0 ]; then
    echo "$pin" > "$stamp"; echo "=== $c OK"
  else
    echo "=== $c FAILED; tail of $LOGS/$c.log:"; tail -20 "$LOGS/$c.log"; exit 1
  fi
done
