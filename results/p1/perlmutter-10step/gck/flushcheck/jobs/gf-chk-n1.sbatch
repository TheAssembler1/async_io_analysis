#!/bin/bash -l
#SBATCH -J gf-chk-n1
#SBATCH -N 1
#SBATCH -C gpu&hbm40g
#SBATCH -q debug
#SBATCH -t 00:20:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -A m1248_g
#SBATCH -o ./%x-%j.out
#SBATCH --gpus-per-node=4
# gpu_dlio HDF5 rerun: checkpoint flush deferred to ckpt_wait (AIO_GPU_CKPT_FLUSH_AT_WAIT=1), units from the original runs
set -uo pipefail
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=gpu
export AIO_ROOT=$PSCRATCH/aio_p1/build-gflush
export AIO_SCRATCH=$PSCRATCH/aio_p1/gflush
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_SCRATCH/results AIO_CALIB_DIR=$AIO_SCRATCH/calib AIO_GPU_CKPT_FLUSH_AT_WAIT=1
mkdir -p "$AIO_OUTDIR"
STATUS="$AIO_OUTDIR/gf-chk-n1.status"
run_config() {
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}
( export AIO_CONFIG_ID=F0-T2-0179 AIO_TIER=T2 AIO_WORKLOAD='GPU kernel + DLIO' AIO_KERNEL=gpu_kernel AIO_PATTERN=dlio AIO_DM=hdf5 AIO_MODE=sync AIO_DIRECTION=mixed AIO_DIRECTION_LABEL='Mixed (read + async write)' AIO_PLACEMENT=shared AIO_NODE_TYPE=gpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=1024 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P2 AIO_SAMPLE=1 AIO_COUNTERS=1; run_config bench/gpu/run.sh )
( export AIO_CONFIG_ID=F0-T2-0180 AIO_TIER=T2 AIO_WORKLOAD='GPU kernel + DLIO' AIO_KERNEL=gpu_kernel AIO_PATTERN=dlio AIO_DM=hdf5 AIO_MODE=async AIO_DIRECTION=mixed AIO_DIRECTION_LABEL='Mixed (read + async write)' AIO_PLACEMENT=shared AIO_NODE_TYPE=gpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=1024 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID=F0-T2-0179 AIO_IS_BASELINE=0 AIO_PRIORITY=P2 AIO_SAMPLE=1 AIO_COUNTERS=1; run_config bench/gpu/run.sh )
