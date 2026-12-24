#!/bin/bash -l
#SBATCH -J ct-check
#SBATCH -N 2
#SBATCH -C gpu&hbm40g
#SBATCH -q regular
#SBATCH -t 01:15:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -o ./%x-%j.out
#SBATCH --gpus-per-node=4
#SBATCH -A m2621_g
# copy-time run: gpu_dlio --xcopy-frac from build-xcopy, run.sh from build-xcopy
set -uo pipefail
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=gpu
export AIO_ROOT=${AIO_ROOT:-$HOME/async_io_analysis}
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=${AIO_RESULTS:-$AIO_SCRATCH/results}
mkdir -p "$AIO_OUTDIR"
STATUS="$AIO_OUTDIR/ct-check.status"
# record the default Lustre layout once per job (I-O Config sheet)
{ command -v lfs >/dev/null && lfs getstripe -d "$AIO_SCRATCH"; } > "$AIO_OUTDIR/T2-0181_gpu_kernel_dlio_n1.lustre_default" 2>&1 || true

run_config() {  # runs in a subshell with the config's env
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  bash "$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}

export AIO_GPU_EXE=$PSCRATCH/aio_p1/build-xcopy/build/gpu_dlio
( export AIO_CONFIG_ID=CT-hdf5-sync-x10-r0 AIO_TIER=CT AIO_WORKLOAD='GPU kernel + DLIO' AIO_KERNEL=gpu_kernel AIO_PATTERN=dlio AIO_DM=hdf5 AIO_MODE=sync AIO_DIRECTION=mixed AIO_DIRECTION_LABEL='Mixed (read + async write)' AIO_PLACEMENT=shared AIO_NODE_TYPE=gpu AIO_NODES=2 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=1024 AIO_STEPS=10 AIO_RATIO=1:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P2 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_GPU_XCOPY_FRAC=0.10; run_config $PSCRATCH/aio_p1/build-xcopy/bench/gpu/run.sh )
( export AIO_CONFIG_ID=CT-hdf5-async-x10-r0 AIO_TIER=CT AIO_WORKLOAD='GPU kernel + DLIO' AIO_KERNEL=gpu_kernel AIO_PATTERN=dlio AIO_DM=hdf5 AIO_MODE=async AIO_DIRECTION=mixed AIO_DIRECTION_LABEL='Mixed (read + async write)' AIO_PLACEMENT=shared AIO_NODE_TYPE=gpu AIO_NODES=2 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=1024 AIO_STEPS=10 AIO_RATIO=1:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID=CT-hdf5-sync-x10-r0 AIO_IS_BASELINE=0 AIO_PRIORITY=P2 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_GPU_XCOPY_FRAC=0.10; run_config $PSCRATCH/aio_p1/build-xcopy/bench/gpu/run.sh )
