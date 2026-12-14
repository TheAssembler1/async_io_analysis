# LLNL Tuolumne (MI300A nodes, Flux, Cray MPICH, Slingshot via system libfabric).
module load cray-mpich cmake libfabric > /dev/null 2>&1 || true
export EVAL_PREFIX=${EVAL_PREFIX:-/p/lustre5/$USER/aio_eval}
export EVAL_RUNDIR=${EVAL_RUNDIR:-/p/lustre5/$USER/async_io}
export EVAL_CC=${EVAL_CC:-$(command -v cc || command -v mpicc)}
export EVAL_CXX=${EVAL_CXX:-$(command -v CC || command -v mpicxx)}
export EVAL_FC=${EVAL_FC:-$(command -v ftn || command -v mpif90)}
EVAL_ARCH=-march=znver4
echo 'int x;' | "$EVAL_CC" $EVAL_ARCH -x c -c -o /dev/null - 2> /dev/null || EVAL_ARCH=-march=native   # older compilers
export EVAL_ARCH
# The same OpenBLAS on both machines, so that dgemm is the same code; AVX2 code path.
export EVAL_BLAS="-L$EVAL_PREFIX/lib -lopenblas" EVAL_BLAS_TARGET=ZEN
export MPICH_GPU_SUPPORT_ENABLED=0
export EVAL_LAUNCHER=flux
export EVAL_COMPONENTS="openblas kprofile mercury pdc argobots hdf5 volasync adios2 bench"
export EVAL_J=${EVAL_J:-32}
export MPICH_MAX_THREAD_SAFETY=multiple
export HG_TRANSPORT=${HG_TRANSPORT:-ofi+cxi} HG_HOST=${HG_HOST:-cxi0:}
eval_gpu_flags() { # for build.sh gpu
  module load rocm > /dev/null 2>&1
  EVAL_GPUCC=(hipcc -x hip -O2 -fPIC --offload-arch=gfx942) EVAL_GPULIB=(-L"${ROCM_PATH:?module load rocm first}/lib" -Wl,-rpath,"$ROCM_PATH/lib" -lamdhip64 -lstdc++)
}
