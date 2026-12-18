# Machine profile: LLNL Tuolumne (El Capitan-class: HPE Cray EX, 4x AMD MI300A APU per node,
# Slingshot-11, Flux, Lustre /p/lustre5).
# Refs:
#   https://hpc.llnl.gov/hardware/compute-platforms/tuolumne   (96 cores/node, 4 MI300A, 512 GB,
#        Flux; queues pdebug (1 h, 16 nodes) / pbatch (24 h, 256 nodes/job); /p/lustre5)
#   https://hpc.llnl.gov/documentation/user-guides/using-el-capitan-systems/introduction-and-quickstart/pro-tips
#        ("2 hardware threads per core"; "The remaining 12 cores are reserved for system and
#        lustre processes" -> 84 user cores/node; use `flux run --exclusive`)
#   https://hpc.llnl.gov/documentation/user-guides/using-el-capitan-systems/running-jobs-flux-and-mpi
#        (mpibind is on by default; --exclusive; --bank=)
#   https://hpc.llnl.gov/el-capitan-systems-compilers-and-user-environment
#        (cce / rocmcc / gcc; -magic wrappers add -lxpmem + GTL for cray-mpich >= 8.1.30)
#   https://warpx.readthedocs.io/en/latest/install/hpc/tuolumne.html
#        (module load rocm/6.4.1; MPICH_GPU_SUPPORT_ENABLED=1; AMREX_AMD_ARCH=gfx942;
#        MPICH_OFI_NIC_POLICY=GPU; #flux: --setattr=bank=...; --queue=pbatch)
export AIO_MACHINE=tuolumne
export AIO_SCHEDULER=flux
export AIO_LAUNCHER=flux
export AIO_NODE_TYPE=${AIO_NODE_TYPE:-apu}

if command -v module >/dev/null 2>&1 && [ -z "${AIO_SKIP_MODULES:-}" ]; then
  # CONFIRM: default PE on Tuolumne is PrgEnv-cray (cce); switch with AIO_PRGENV=gnu.
  if [ "${AIO_PRGENV:-cray}" = gnu ]; then
    module load PrgEnv-gnu 2>/dev/null || module swap PrgEnv-cray PrgEnv-gnu
  else
    module load PrgEnv-cray
  fi
  module load cray-mpich
  module load rocm/${AIO_ROCM_VERSION:-6.4.1}       # CONFIRM: rocm version matching the cce/cray-mpich release
  module load craype-accel-amd-gfx942               # CONFIRM: module name (Cray PE accel target for MI300A)
  module load cmake                                 # CONFIRM: cmake/3.29.2 per WarpX doc
  module load libfabric 2>/dev/null || true         # CONFIRM: libfabric (CXI) normally loaded by craype-network-ofi
  module unload cray-hdf5 cray-hdf5-parallel 2>/dev/null || true
fi

# Cray compiler wrappers (cc/CC/ftn wrap cce or gcc + cray-mpich)
export AIO_CC=cc AIO_CXX=CC AIO_FC=ftn
export AIO_MPICC=cc AIO_MPICXX=CC AIO_MPIFC=ftn
export AIO_MPI_FLAVOR=cray-mpich

# Node: 4 sockets x MI300A (24 Zen4 cores each, SMT2); 12 cores reserved for OS/Lustre -> 84 user
# cores. launch.sh discovers the usable cores from the job's cpuset, so the exact reserved
# core IDs do not need to be hard-coded. CONFIRM: SMT siblings visible to Flux jobs.
export AIO_CORES_PER_NODE=84 AIO_CORES_PHYS=96 AIO_SMT=2
export AIO_GPUS_PER_NODE=4 AIO_GPU_ARCH=gfx942 AIO_GPU_RUNTIME=hip
export AMREX_AMD_ARCH=gfx942 HIP_ARCH=gfx942
export MPICH_GPU_SUPPORT_ENABLED=${MPICH_GPU_SUPPORT_ENABLED:-1}
export MPICH_OFI_NIC_POLICY=${MPICH_OFI_NIC_POLICY:-GPU}
# CONFIRM: with craype-accel-amd-gfx942 loaded, binaries link the ROCm GTL; MPICH_GPU_SUPPORT_ENABLED=1
# is then required at run time even for CPU-only workloads.

export AIO_LIBFABRIC=system
export AIO_OFI_PROVIDER=cxi
export AIO_MERCURY_TRANSPORT=${AIO_MERCURY_TRANSPORT:-ofi+cxi}
# CONFIRM: Flux on Tuolumne allocates Slingshot VNIs per job; check that pdc_server and client
# `flux run` steps in the same batch job can talk over ofi+cxi (else fall back to ofi+tcp).

export AIO_SCRATCH=${AIO_SCRATCH:-/p/lustre5/$USER/async_io}
# /usr/workspace is NFS; the WarpX doc keeps deps on /p/lustre5. CONFIRM preferred install area.
export AIO_PREFIX=${AIO_PREFIX:-/p/lustre5/$USER/async_io/deps-tuolumne}
export AIO_FLUX_QUEUE=${AIO_FLUX_QUEUE:-pbatch}
export AIO_LUSTRE=1
