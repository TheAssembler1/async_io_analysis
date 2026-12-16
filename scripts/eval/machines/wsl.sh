# WSL laptop: correctness tests only, never timings. One node, MPICH, PDC over TCP loopback.
export EVAL_PREFIX=${EVAL_PREFIX:-$AIO_ROOT/deps/eval}
export EVAL_RUNDIR=${EVAL_RUNDIR:-$AIO_ROOT/deps/eval/runs}
export EVAL_CC=mpicc EVAL_CXX=mpicxx EVAL_FC=mpif90 EVAL_ARCH=-march=native
export EVAL_SW4_FC=gfortran   # SW4 needs Fortran only for quadpack; the system mpif90 would link a second MPI
export EVAL_BLAS="-L$EVAL_PREFIX/lib -lopenblas"
export EVAL_LAUNCHER=mpirun
export EVAL_COMPONENTS="libfabric mpich mercury pdc argobots hdf5 volasync adios2 openblas bench"
export EVAL_J=${EVAL_J:-8}
export PKG_CONFIG_PATH=$EVAL_PREFIX/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}
export HG_TRANSPORT=${HG_TRANSPORT:-ofi+tcp} HG_HOST=${HG_HOST:-127.0.0.1}
