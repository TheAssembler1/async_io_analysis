# Machine profile: NERSC Perlmutter (Slurm, HPE Cray EX, Slingshot-11, Lustre $PSCRATCH).
# Sourced by bench/deps/build_deps.sh, bench/common/defaults.sh and generated job scripts.
#   AIO_NODE_TYPE=cpu|gpu selects the partition (and a separate deps prefix: GPU builds link
#   the CUDA GTL through craype-accel-nvidia80, which must not leak into CPU-node binaries).
# Refs:
#   https://docs.nersc.gov/systems/perlmutter/software/      (gpu module default; cudatoolkit +
#        craype-accel-nvidia80; "At run time MPICH_GPU_SUPPORT_ENABLED=1 must be set")
#   https://docs.nersc.gov/development/compilers/wrappers/   (cc/CC/ftn; dynamic linking default)
#   https://docs.nersc.gov/systems/perlmutter/running-jobs/  (-C cpu|gpu, -c 2*floor(128/ppn) CPU,
#        2*floor(64/ppn) GPU, --cpu-bind=cores, --gpus-per-node=4)
#   https://docs.nersc.gov/jobs/affinity/
export AIO_MACHINE=perlmutter
export AIO_SCHEDULER=slurm
export AIO_LAUNCHER=srun
export AIO_NODE_TYPE=${AIO_NODE_TYPE:-cpu}

if command -v module >/dev/null 2>&1 && [ -z "${AIO_SKIP_MODULES:-}" ]; then
  if [ "$AIO_NODE_TYPE" = gpu ]; then
    module load gpu                                   # NERSC meta-module (default on login)
    module load PrgEnv-gnu cray-mpich cudatoolkit craype-accel-nvidia80
  else
    module load cpu                                   # unloads gpu/cudatoolkit/accel defaults
    module load PrgEnv-gnu cray-mpich
  fi
  module load cmake libfabric                         # cmake/3.30.2, libfabric/2.3.1 (2026-12)
  module unload cray-hdf5 cray-hdf5-parallel darshan 2>/dev/null || true  # we build our own HDF5
fi

# Cray compiler wrappers: cc/CC/ftn already are MPI compilers (cray-mpich).
export AIO_CC=cc AIO_CXX=CC AIO_FC=ftn
export AIO_MPICC=cc AIO_MPICXX=CC AIO_MPIFC=ftn
export AIO_MPI_FLAVOR=cray-mpich

if [ "$AIO_NODE_TYPE" = gpu ]; then
  # GPU node: 1x EPYC 7763 (64 cores, SMT2) + 4x A100 (sm_80)
  export AIO_CORES_PER_NODE=64 AIO_SMT=2 AIO_GPUS_PER_NODE=4
  export AIO_GPU_ARCH=sm_80 AIO_CUDA_ARCH=80 AIO_GPU_RUNTIME=cuda
  export AIO_GPU_REVERSE=1   # GPU 3 is on the socket quarter of cores 0-15, GPU 0 on 48-63 (nvidia-smi topo -m)
  export MPICH_GPU_SUPPORT_ENABLED=${MPICH_GPU_SUPPORT_ENABLED:-1}
  export AIO_SLURM_CONSTRAINT=gpu
else
  # CPU node: 2x EPYC 7763 (2 x 64 cores, SMT2 -> 256 hw threads), 8 NUMA domains (NPS4)
  export AIO_CORES_PER_NODE=128 AIO_SMT=2 AIO_GPUS_PER_NODE=0
  export AIO_GPU_ARCH=none AIO_GPU_RUNTIME=none
  # sbatch/srun inherit the login shell, where the default gpu module sets this to 1; a binary
  # without the CUDA GTL then aborts in MPI_Init.
  export MPICH_GPU_SUPPORT_ENABLED=0
  export AIO_SLURM_CONSTRAINT=cpu
fi
# Logical CPU numbering (Slurm/Linux on Perlmutter): core c has hw threads c and c+AIO_CORES_PER_NODE.

# libfabric: Cray libfabric (CXI provider) from the `libfabric` module; Mercury uses ofi+cxi.
export AIO_LIBFABRIC=system
export AIO_OFI_PROVIDER=cxi
export AIO_MERCURY_TRANSPORT=${AIO_MERCURY_TRANSPORT:-ofi+cxi}
# Separate srun steps (PDC servers vs clients) share a VNI only with --network=job_vni (launch.sh
# passes it, job scripts request it); aio_bind.sh puts the job VNI first in SLINGSHOT_VNIS.
# PDC builds its address as <transport>://$HG_HOST:<port>; for cxi the host is the NIC name, and
# the trailing colon keeps the appended port from being read as part of it.
export HG_HOST=${HG_HOST:-cxi0:}

export AIO_SCRATCH=${AIO_SCRATCH:-${PSCRATCH:-/pscratch/sd/${USER:0:1}/$USER}/async_io}
# Software prefix: /global/common/software/<project> is NERSC's recommended install area for
# software used on compute nodes, but its quota is shared by the project (full for m2621 in
# 2026-12) and $HOME is limited to 40 GB; default to scratch (purged when unused for weeks).
export AIO_PREFIX=${AIO_PREFIX:-${PSCRATCH:-/pscratch/sd/${USER:0:1}/$USER}/aio-deps/$AIO_NODE_TYPE}
export AIO_SLURM_QOS=${AIO_SLURM_QOS:-regular}
export AIO_LUSTRE=1
