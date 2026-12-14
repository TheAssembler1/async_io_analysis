# NERSC Perlmutter CPU nodes (PrgEnv-gnu, Cray MPICH, Slingshot via system libfabric).
module load PrgEnv-gnu cray-mpich cmake > /dev/null 2>&1
# cray-hdf5 is not thread-safe, which the async VOL needs; darshan adds its own overhead.
module unload darshan cray-hdf5 cray-hdf5-parallel cray-libsci > /dev/null 2>&1
export EVAL_PREFIX=${EVAL_PREFIX:-$PSCRATCH/aio_eval}
export EVAL_RUNDIR=${EVAL_RUNDIR:-$PSCRATCH/async_io}
export EVAL_CC=cc EVAL_CXX=CC EVAL_FC=ftn EVAL_ARCH=-march=znver3
# The same OpenBLAS on both machines, so that dgemm is the same code; AVX2 code path.
export EVAL_BLAS="-L$EVAL_PREFIX/lib -lopenblas" EVAL_BLAS_TARGET=ZEN
# The gpu module, loaded by default, turns this on; programs built without it then abort in MPI_Init.
export MPICH_GPU_SUPPORT_ENABLED=0
export EVAL_LAUNCHER=srun
export EVAL_COMPONENTS="openblas kprofile mercury pdc argobots hdf5 volasync adios2 bench"
export EVAL_J=${EVAL_J:-16}
export MPICH_MAX_THREAD_SAFETY=multiple
# The server appends :<port>, so the NIC name needs its own trailing colon.
export HG_TRANSPORT=${HG_TRANSPORT:-ofi+cxi} HG_HOST=${HG_HOST:-cxi0:}
export EVAL_WRAP=$AIO_ROOT/scripts/perlmutter/cxi_env.sh   # job VNI first, so servers and clients can talk
eval_gpu_flags() { # for build.sh gpu
  module load cudatoolkit > /dev/null 2>&1
  EVAL_GPUCC=(nvcc -O2 -Xcompiler -fPIC) EVAL_GPULIB=(-L"${CUDA_HOME:-$CUDATOOLKIT_HOME}/lib64" -lcudart -lstdc++)
}
