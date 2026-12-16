#!/usr/bin/env bash
# Build the pinned software stack and aio_bench for one machine into $EVAL_PREFIX.
# Components already built from the same recipe are skipped; REBUILD=1 builds them again.
#   build.sh [component ...]     default: $EVAL_COMPONENTS of scripts/eval/machines/<machine>.sh
# Components: libfabric mpich mercury pdc argobots hdf5 volasync adios2 openblas bench apptrace sw4,
# and on request gpu (kprofile_gpu) and h5bench. Same versions on every machine, written to
# $EVAL_PREFIX/versions.txt, which the driver copies next to the results.
set -euo pipefail
source "$(dirname "$0")/env.sh"
HERE=$AIO_ROOT/scripts/eval
SRC=$EVAL_PREFIX/src B=$EVAL_PREFIX/build P=$EVAL_PREFIX J=$EVAL_J
mkdir -p "$SRC" "$B" "$P/bin" "$P/lib"

LIBFABRIC_V=1.18.0 MERCURY_V=2.4.1 ARGOBOTS_V=1.2 HDF5_V=1.14.6 ADIOS2_V=2.12.1 OPENBLAS_V=0.3.34 MPICH_V=4.2.3
PDC_REPO=https://github.com/TheAssembler1/pdc.git      PDC_COMMIT=dc19214f77896505e27509124115f4030389ca14      # nested-containers
VOLASYNC_REPO=https://github.com/hpc-io/vol-async.git  VOLASYNC_COMMIT=6312630ed645b09fbadd3d1b7e96f98f2e9928be
H5BENCH_REPO=https://github.com/hpc-io/h5bench.git     H5BENCH_REF=${H5BENCH_REF:-master}

fetch() { [ -s "$SRC/$2" ] || curl -fsSL --retry 3 -o "$SRC/$2" "$1"; }
unpack() { rm -rf "${SRC:?}/$2" && tar xf "$SRC/$1" -C "$SRC"; }
record() { sed -i "/^$1 /d" "$P/versions.txt" 2> /dev/null || true; echo "$1 $2" >> "$P/versions.txt"; }
checkout() { # checkout DIR REPO COMMIT: pristine tree at COMMIT
  [ -d "$SRC/$1/.git" ] || git clone -q "$2" "$SRC/$1"
  git -C "$SRC/$1" cat-file -e "$3^{commit}" 2> /dev/null || git -C "$SRC/$1" fetch -q origin
  git -C "$SRC/$1" checkout -q -f "$3" && git -C "$SRC/$1" clean -fdq
}
cm() { # cm NAME SRCDIR [cmake args]
  local n=$1 s=$2; shift 2; rm -rf "${B:?}/$n"
  cmake -S "$s" -B "$B/$n" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$P" -DCMAKE_PREFIX_PATH="$P" \
    -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_C_COMPILER="$EVAL_CC" -DBUILD_TESTING=OFF "$@"
  cmake --build "$B/$n" -j"$J" && cmake --install "$B/$n"
}

build_libfabric() { # WSL only; the Cray systems have their own, with the cxi provider
  fetch https://github.com/ofiwg/libfabric/releases/download/v$LIBFABRIC_V/libfabric-$LIBFABRIC_V.tar.bz2 libfabric.tar.bz2
  unpack libfabric.tar.bz2 libfabric-$LIBFABRIC_V
  (cd "$SRC/libfabric-$LIBFABRIC_V" && ./configure -q --prefix="$P" CC=gcc CFLAGS=-O2 --enable-tcp=yes --enable-rxm=yes \
    --enable-sockets=yes --disable-verbs --disable-psm3 --disable-efa --disable-usnic --disable-opx && make -s -j"$J" && make -s install)
  record libfabric $LIBFABRIC_V
}

build_mpich() { # WSL only: Ubuntu 24.04's MPICH 4.2.0 starts every rank as its own MPI_COMM_WORLD
  fetch https://github.com/pmodels/mpich/releases/download/v$MPICH_V/mpich-$MPICH_V.tar.gz mpich.tar.gz
  unpack mpich.tar.gz mpich-$MPICH_V
  (cd "$SRC/mpich-$MPICH_V" && ./configure -q --prefix="$P" CC=gcc CXX=g++ --disable-fortran \
    --with-device=ch4:ofi --with-libfabric="$P" --enable-romio --with-hwloc=embedded && make -s -j"$J" && make -s install)
  record mpich $MPICH_V
}

build_mercury() {
  pkg-config --exists libfabric || { echo "libfabric not found by pkg-config"; return 1; }
  fetch https://github.com/mercury-hpc/mercury/releases/download/v$MERCURY_V/mercury-$MERCURY_V.tar.bz2 mercury.tar.bz2
  unpack mercury.tar.bz2 mercury-$MERCURY_V
  cm mercury "$SRC/mercury-$MERCURY_V" -DBUILD_SHARED_LIBS=ON -DMERCURY_USE_BOOST_PP=ON -DMERCURY_USE_CHECKSUMS=OFF \
    -DNA_USE_OFI=ON -DNA_USE_SM=OFF
  cp "$HERE/patches/mercury_list.h" "$P/include/"   # PDC includes it; Mercury dropped it after 2.3
  record mercury "$MERCURY_V (libfabric $(pkg-config --modversion libfabric))"
}

# The PDC fixes live in a private repository, so they are fetched here, not kept in this one.
PATCHES_REPO=TheAssembler1/tuolumne_benchmark PATCHES_COMMIT=6192aba2aa6b41923c8f88d65775d9e98cc17fa7
PDC_PATCHES=${PDC_PATCHES:-$SRC/pdc-patches/scripts/patches}
fetch_pdc_patches() {
  ls "$PDC_PATCHES"/pdc-*.patch > /dev/null 2>&1 && return 0
  local d=$SRC/pdc-patches url urls=("git@github.com:$PATCHES_REPO.git" "https://github.com/$PATCHES_REPO.git") auth=()
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    # git asks this helper, so the token is never in a command line, a log or .git/config.
    urls=("https://github.com/$PATCHES_REPO.git" "git@github.com:$PATCHES_REPO.git")
    auth=(-c credential.helper= -c 'credential.helper=!f() { echo username=x-access-token; echo "password=$GITHUB_TOKEN"; }; f')
  fi
  for url in "${urls[@]}"; do
    rm -rf "$d"; git init -q "$d"
    GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="ssh -o BatchMode=yes" git "${auth[@]}" -C "$d" fetch -q --depth 1 "$url" $PATCHES_COMMIT &&
      git -C "$d" checkout -q FETCH_HEAD && return 0
  done
  rm -rf "$d"
  if [ -n "${GITHUB_TOKEN:-}" ]; then echo "GITHUB_TOKEN is set, but GitHub did not accept it for $PATCHES_REPO."
  else echo "GITHUB_TOKEN is not set here. In .bashrc it needs 'export', and a new shell or 'source ~/.bashrc'."; fi
  echo "Cannot read $PATCHES_REPO, which has the PDC patches. Set GITHUB_TOKEN to a token that can read it,"
  echo "or copy its scripts/patches here and set PDC_PATCHES=<that directory>."
  return 1
}

build_pdc() { # one PDC on every machine, with the fixes from tuolumne_benchmark
  fetch_pdc_patches
  checkout pdc $PDC_REPO $PDC_COMMIT
  for p in "$PDC_PATCHES"/pdc-*.patch "$HERE"/patches/pdc-local-*.patch; do patch -d "$SRC/pdc" -p1 -s < "$p"; done
  # Full path: given just "cc", CMake takes /usr/bin/cc as the MPI compiler and finds no MPI.
  MERCURY_DIR=$P cm pdc "$SRC/pdc" -DBUILD_SHARED_LIBS=ON -DPDC_ENABLE_MPI=ON -DPDC_SERVER_CACHE=ON \
    -DMPI_C_COMPILER="$(command -v "$EVAL_CC")" -DCMAKE_C_FLAGS=-fcommon -DCMAKE_C_STANDARD_LIBRARIES=-lrt -DMERCURY_DIR="$P/share/cmake/mercury"
  # PDC builds without MPI if CMake does not find it; then every client and server believes it is alone.
  nm -D "$P/lib/libpdc.so" | grep MPI_Comm_split_type > /dev/null || { echo "PDC was built without MPI"; return 1; }
  record pdc "$PDC_COMMIT + $(ls "$PDC_PATCHES"/pdc-*.patch "$HERE"/patches/pdc-local-*.patch | wc -l) patches"
}

build_argobots() {
  fetch https://github.com/pmodels/argobots/releases/download/v$ARGOBOTS_V/argobots-$ARGOBOTS_V.tar.gz argobots.tar.gz
  unpack argobots.tar.gz argobots-$ARGOBOTS_V
  (cd "$SRC/argobots-$ARGOBOTS_V" && ./configure -q CC="$EVAL_CC" --prefix="$P" && make -s -j"$J" && make -s install)
  record argobots $ARGOBOTS_V
}

build_hdf5() { # parallel and thread-safe: the async VOL needs both
  fetch https://github.com/HDFGroup/hdf5/releases/download/hdf5_$HDF5_V/hdf5-$HDF5_V.tar.gz hdf5.tar.gz
  unpack hdf5.tar.gz hdf5-$HDF5_V
  cm hdf5 "$SRC/hdf5-$HDF5_V" -DBUILD_SHARED_LIBS=ON -DBUILD_STATIC_LIBS=OFF -DHDF5_ENABLE_PARALLEL=ON \
    -DHDF5_ENABLE_THREADSAFE=ON -DALLOW_UNSUPPORTED=ON -DHDF5_BUILD_CPP_LIB=OFF -DHDF5_BUILD_FORTRAN=OFF \
    -DHDF5_BUILD_HL_LIB=ON -DHDF5_BUILD_EXAMPLES=OFF -DHDF5_ENABLE_Z_LIB_SUPPORT=OFF -DHDF5_ENABLE_SZIP_SUPPORT=OFF
  grep -q "Threadsafety: ON" "$P/lib/libhdf5.settings" && grep -q "Parallel HDF5: ON" "$P/lib/libhdf5.settings"
  record hdf5 $HDF5_V
}

build_volasync() { # with the Dec 2026 fix for lost and stuck writes (#59), which also replaced the slow wait loop
  checkout vol-async $VOLASYNC_REPO $VOLASYNC_COMMIT
  cm volasync "$SRC/vol-async" -DHDF5_DIR="$P/cmake" -DABT_DIR="$P" -DENABLE_WRITE_MEMCPY=ON
  ls "$P/lib/libh5async.so"; record vol-async "$VOLASYNC_COMMIT"
}

build_adios2() {
  fetch https://github.com/ornladios/ADIOS2/archive/refs/tags/v$ADIOS2_V.tar.gz adios2.tar.gz
  unpack adios2.tar.gz ADIOS2-$ADIOS2_V
  patch -p1 -d "$SRC/ADIOS2-$ADIOS2_V" < "$AIO_ROOT/scripts/local/adios2-fsync.patch"   # opt-in, ADIOS2_FSYNC=1
  local off=() x
  for x in Fortran Python HDF5 SST CUDA Kokkos Campaign ZeroMQ Blosc2 BZip2 ZFP SZ MGARD PNG AWSSDK DataSpaces DAOS UCX; do
    off+=("-DADIOS2_USE_$x=OFF"); done
  cm adios2 "$SRC/ADIOS2-$ADIOS2_V" -DCMAKE_CXX_COMPILER="$EVAL_CXX" -DADIOS2_USE_MPI=ON -DADIOS2_BUILD_EXAMPLES=OFF "${off[@]}"
  record adios2 "$ADIOS2_V + opt-in fsync patch"
}

build_openblas() {
  fetch https://github.com/OpenMathLib/OpenBLAS/releases/download/v$OPENBLAS_V/OpenBLAS-$OPENBLAS_V.tar.gz openblas.tar.gz
  unpack openblas.tar.gz OpenBLAS-$OPENBLAS_V
  make -s -C "$SRC/OpenBLAS-$OPENBLAS_V" CC=gcc FC=false NOFORTRAN=1 USE_OPENMP=0 USE_THREAD=0 ${EVAL_BLAS_TARGET:+TARGET=$EVAL_BLAS_TARGET} -j"$J"
  make -s -C "$SRC/OpenBLAS-$OPENBLAS_V" PREFIX="$P" NOFORTRAN=1 ${EVAL_BLAS_TARGET:+TARGET=$EVAL_BLAS_TARGET} install
  record openblas $OPENBLAS_V
}

build_h5bench() { # VPIC-IO / BD-CATS-IO, to cross-check aio_bench's layout and rates
  [ -d "$SRC/h5bench/.git" ] || git clone -q --recurse-submodules "$H5BENCH_REPO" "$SRC/h5bench"
  git -C "$SRC/h5bench" checkout -q "$H5BENCH_REF"
  HDF5_HOME=$P cm h5bench "$SRC/h5bench" -DWITH_ASYNC_VOL=ON -DCMAKE_C_FLAGS="-I$P/include -L$P/lib"
  record h5bench "$(git -C "$SRC/h5bench" rev-parse HEAD)"
}

build_kprofile() { # needs only MPI and a BLAS
  local s=$AIO_ROOT/src
  "$EVAL_CC" -O2 $EVAL_ARCH -Wall -I"$s" -I"$P/include" -o "$P/bin/kprofile" "$s"/{kprofile,pin,kernels,gpu_stub}.c \
    -L"$P/lib" -Wl,-rpath,"$P/lib" $EVAL_BLAS -ldl -lpthread -lm
}

build_gpu() { # the same kprofile with the CUDA or HIP kernel in place of the stub
  local s=$AIO_ROOT/src
  eval_gpu_flags
  "${EVAL_GPUCC[@]}" -c "$s/gpu_kernels.cu" -o "$B/gpu_kernels.o"
  "$EVAL_CC" -O2 $EVAL_ARCH -Wall -I"$s" -I"$P/include" -o "$P/bin/kprofile_gpu" "$s"/{kprofile,pin,kernels}.c "$B/gpu_kernels.o" \
    -L"$P/lib" -Wl,-rpath,"$P/lib" $EVAL_BLAS "${EVAL_GPULIB[@]}" -ldl -lpthread -lm
}

build_bench() {
  local s=$AIO_ROOT/src
  "$EVAL_CC" -O2 $EVAL_ARCH -Wall -I"$s" -DHAVE_PDC -DPDC_COLL_API -I"$P/include" -o "$EVAL_BENCH" \
    "$s"/{aio_bench,trace,pin,kernels,io_posix,io_mpiio,io_hdf5,io_adios2,io_pdc,gpu_stub}.c \
    -L"$P/lib" -L"$P/lib64" -Wl,-rpath,"$P/lib" -Wl,-rpath,"$P/lib64" \
    -lhdf5 -ladios2_c_mpi -ladios2_c -lpdc -lpdc_commons -lmercury $EVAL_BLAS -ldl -lrt -lpthread -lm
  build_kprofile
  record aio_bench "$(git -C "$AIO_ROOT" describe --always --dirty)"
}

build_apptrace() { # LD_PRELOAD library that pins and times an application (src/apptrace.c)
  "$EVAL_CC" -O2 -g -Wall -shared -fPIC -I"$AIO_ROOT/src" -o "$P/lib/libapptrace.so" "$AIO_ROOT"/src/{apptrace,pin}.c -ldl -lpthread
  record apptrace "$(git -C "$AIO_ROOT" describe --always --dirty)"
}

build_sw4() { # EQSIM's solver, CPU build, HDF5 checkpoints that the async VOL can overlap with the next steps
  local SW4_COMMIT=584dfb31   # here, not with the versions above, so that adding SW4 rebuilds nothing else
  checkout sw4 https://github.com/geodynamics/sw4.git $SW4_COMMIT
  git -C "$SRC/sw4" apply "$HERE/patches/sw4-async-checkpoint.patch"
  rm -rf "${B:?}/sw4"
  cmake -S "$SRC/sw4" -B "$B/sw4" -DCMAKE_BUILD_TYPE=Release -DUSE_HDF5=ON -DHDF5_ROOT="$P" \
    -DCMAKE_C_COMPILER="$(command -v "$EVAL_CC")" -DCMAKE_CXX_COMPILER="$(command -v "$EVAL_CXX")" \
    -DCMAKE_Fortran_COMPILER="$(command -v "${EVAL_SW4_FC:-$EVAL_FC}")" -DCMAKE_CXX_FLAGS="-DUSE_HDF5_ASYNC $EVAL_ARCH" \
    -DBLAS_LIBRARIES="$P/lib/libopenblas.so" -DLAPACK_LIBRARIES="$P/lib/libopenblas.so"
  cmake --build "$B/sw4" -j"$J"
  cp "$B/sw4/bin/sw4" "$P/bin/sw4"
  record sw4 "$SW4_COMMIT + async checkpoint patch"
}

# What a component was built from: its function, the versions and the patches.
recipe() { { declare -f "build_$1" cm; grep -E '^[A-Z0-9]+_(V|REPO|COMMIT)=|^LIBFABRIC_V' "$HERE/build.sh"; cat "$AIO_ROOT"/scripts/local/*.patch; echo "$(command -v "$EVAL_CC") $EVAL_ARCH"; [ "$1" != sw4 ] || cat "$HERE/patches/sw4-async-checkpoint.patch"; [ "$1" != pdc ] || cat "$HERE"/patches/pdc-local-*.patch; } | sha256sum; }

for c in ${*:-$EVAL_COMPONENTS}; do
  case $c in bench | kprofile | gpu | apptrace) ;; *)
    if [ "${REBUILD:-0}" != 1 ] && [ "$(cat "$B/$c.recipe" 2> /dev/null)" = "$(recipe "$c")" ]; then echo "=== $c (already built)"; continue; fi ;;
  esac
  echo "=== $c"
  rm -f "$B/$c.recipe"
  # A subshell with its own set -e: `build_x || ...` would switch set -e off inside build_x.
  set +e; (set -e; "build_$c") > "$B/$c.log" 2>&1; rc=$?; set -e
  [ $rc = 0 ] || { echo "=== $c FAILED, see $B/$c.log"; tail -n 25 "$B/$c.log"; exit 1; }
  recipe "$c" > "$B/$c.recipe"
done
echo "installed in $P:"; cat "$P/versions.txt" 2> /dev/null || true
