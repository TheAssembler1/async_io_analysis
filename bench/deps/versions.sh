# Single source of truth for every third-party version used by the benchmarks.
# Sourced by bench/deps/build_deps.sh (and by other bench/* build scripts that need a pin).
# Tags verified with `git ls-remote` against github.com on 2026-12-18.

# Argobots (async VOL background threads)
ARGOBOTS_VERSION=1.2
ARGOBOTS_URL=https://github.com/pmodels/argobots/releases/download/v${ARGOBOTS_VERSION}/argobots-${ARGOBOTS_VERSION}.tar.gz

# HDF5: parallel + thread-safe (async VOL requirement). Tag hdf5_1.14.6 -> 7bf3404
HDF5_VERSION=1.14.6
HDF5_URL=https://github.com/HDFGroup/hdf5/releases/download/hdf5_${HDF5_VERSION}/hdf5-${HDF5_VERSION}.tar.gz

# HDF5 asynchronous I/O VOL connector. Latest release tag v1.9 -> 4ca376c
VOLASYNC_REPO=https://github.com/hpc-io/vol-async.git
VOLASYNC_TAG=v1.9
VOLASYNC_PATCH=src/scripts/vol-async-wait.patch   # relative to AIO_ROOT

# ADIOS2 (BP5, AsyncWrite=Guided)
ADIOS2_VERSION=2.12.1
ADIOS2_REPO=https://github.com/ornladios/ADIOS2.git
ADIOS2_TAG=v${ADIOS2_VERSION}
ADIOS2_PATCH=src/scripts/adios2-fsync.patch       # relative to AIO_ROOT

# Mercury RPC (PDC transport). Tag v2.4.1 -> 9449e52
MERCURY_VERSION=2.4.1
MERCURY_URL=https://github.com/mercury-hpc/mercury/releases/download/v${MERCURY_VERSION}/mercury-${MERCURY_VERSION}.tar.bz2

# libfabric: on Perlmutter/Tuolumne use the Cray-provided libfabric (CXI provider, module
# `libfabric`); it is only built from source when AIO_LIBFABRIC=build (local machine,
# tcp/shm providers). Tag v1.22.0 -> d92438e
LIBFABRIC_VERSION=1.22.0
LIBFABRIC_URL=https://github.com/ofiwg/libfabric/releases/download/v${LIBFABRIC_VERSION}/libfabric-${LIBFABRIC_VERSION}.tar.bz2

# PDC (Proactive Data Containers), hpc-io/pdc develop pinned to a commit (2026-12-18 head).
PDC_REPO=https://github.com/hpc-io/pdc.git
PDC_COMMIT=1e42fbf007381695fc61756cd50fa91ccd65098c

# h5bench (VPIC-IO / BD-CATS-IO kernels), release 1.6 -> 675c86d
H5BENCH_REPO=https://github.com/hpc-io/h5bench.git
H5BENCH_TAG=1.6

# Darshan (trace mode AIO_TRACE=darshan: DXT POSIX/MPI-IO/HDF5 traces). Tag darshan-3.4.7 -> ba0b5b1
# (git ls-remote 2026-12-18). Built against our HDF5 (--enable-hdf5-mod); not in the default set.
DARSHAN_REPO=https://github.com/darshan-hpc/darshan.git
DARSHAN_TAG=darshan-3.4.7

# Trace-only variants (not in the default set; same pins as vol-async / pdc above):
#   vol-async-trace  vol-async with ENABLE_DBG_MSG -> $AIO_PREFIX/lib/hdf5_plugin_trace
#   pdc-timing       PDC with PDC_TIMING=ON        -> $AIO_PREFIX/pdc-timing
AIO_DEPS_TRACE_COMPONENTS="darshan vol-async-trace pdc-timing"

AIO_DEPS_COMPONENTS_DEFAULT="argobots hdf5 vol-async adios2 libfabric mercury pdc h5bench"

# Workload-specific pins live next to their build scripts and are sourced from there:
#   bench/ml/ml_versions.sh        mlcommons/storage, dlio_benchmark, torch
#   bench/apps/app_versions.sh     WarpX/AMReX, openPMD-api, Nyx
#   bench/apps/sw4/versions.sh     SW4 (raja branch), RAJA, Umpire
#   src/GPU_SOURCES.md, src/kernels/SOURCES.md   vendored BabelStream / mt-dgemm / STREAM / miniGhost commits
BABELSTREAM_COMMIT=e01b4a41c98c09c5dfba486efe09cf2e8cd138b8
