# Machine profile: local workstation / container (smoke tests only).
# Sourced by bench/deps/build_deps.sh, bench/common/defaults.sh and job scripts.
# MPI: whatever mpicc/mpiexec is on PATH (Open MPI or MPICH). Network: libfabric tcp/shm.
export AIO_MACHINE=local
export AIO_SCHEDULER=none
export AIO_LAUNCHER=mpiexec

# Compilers: plain GNU + MPI wrappers
export AIO_CC=${AIO_CC:-gcc} AIO_CXX=${AIO_CXX:-g++} AIO_FC=${AIO_FC:-gfortran}
export AIO_MPICC=${AIO_MPICC:-mpicc} AIO_MPICXX=${AIO_MPICXX:-mpicxx} AIO_MPIFC=${AIO_MPIFC:-mpif90}

# Node shape, detected
AIO_SOCKETS=$(lscpu 2>/dev/null | awk -F: '/^Socket\(s\)/{gsub(/ /,"",$2);print $2}')
AIO_CORES_PER_SOCKET=$(lscpu 2>/dev/null | awk -F: '/^Core\(s\) per socket/{gsub(/ /,"",$2);print $2}')
export AIO_SMT=$(lscpu 2>/dev/null | awk -F: '/^Thread\(s\) per core/{gsub(/ /,"",$2);print $2}')
export AIO_CORES_PER_NODE=$(( ${AIO_SOCKETS:-1} * ${AIO_CORES_PER_SOCKET:-$(nproc)} ))
export AIO_SMT=${AIO_SMT:-1}
export AIO_GPUS_PER_NODE=0 AIO_GPU_ARCH=none AIO_GPU_RUNTIME=none

# Libfabric: built from source (tcp + shm providers) for Mercury/PDC
export AIO_LIBFABRIC=build
export AIO_OFI_PROVIDER=${AIO_OFI_PROVIDER:-tcp}     # Mercury NA string: ofi+tcp
export AIO_MERCURY_TRANSPORT=${AIO_MERCURY_TRANSPORT:-ofi+tcp}

export AIO_SCRATCH=${AIO_SCRATCH:-${TMPDIR:-/tmp}/${USER:-$(id -un)}/async_io}
export AIO_PREFIX=${AIO_PREFIX:-$HOME/deps-local}

# Open MPI in containers runs as root and the container has fewer cores than ranks sometimes.
if mpiexec --version 2>/dev/null | grep -q 'Open MPI\|OpenRTE'; then
  export AIO_MPI_FLAVOR=openmpi
  export OMPI_ALLOW_RUN_AS_ROOT=1 OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1
  export OMPI_MCA_rmaps_base_oversubscribe=1
else
  export AIO_MPI_FLAVOR=mpich
fi
