#!/bin/bash -l
#SBATCH -J ct2-check2
#SBATCH -N 2
#SBATCH -C gpu&hbm40g
#SBATCH -q regular
#SBATCH -t 00:45:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -o ./%x-%j.out
#SBATCH --gpus-per-node=4
#SBATCH -A m2621_g
# copy-time run 2: gpu_dlio --xcopy-frac --sub-steps from build-xcopy2
set -uo pipefail
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=gpu
export AIO_ROOT=${AIO_ROOT:-$HOME/async_io_analysis}
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=${AIO_RESULTS:-$AIO_SCRATCH/results}
mkdir -p "$AIO_OUTDIR"
STATUS="$AIO_OUTDIR/ct2-check2.status"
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

export AIO_GPU_EXE=$PSCRATCH/aio_p1/build-xcopy2/build/gpu_dlio AIO_STAGE_ROOT=$PSCRATCH/aio_p1/copytime/stage AIO_GPU_SUB_STEPS=8
( export AIO_CONFIG_ID=CT2-pdc-async-x25-r0 AIO_TIER=CT2 AIO_WORKLOAD='GPU kernel + DLIO' AIO_KERNEL=gpu_kernel AIO_PATTERN=dlio AIO_DM=pdc AIO_MODE=async AIO_DIRECTION=mixed AIO_DIRECTION_LABEL='Mixed (read + async write)' AIO_PLACEMENT=reserved AIO_NODE_TYPE=gpu AIO_NODES=2 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=1024 AIO_STEPS=10 AIO_RATIO=1:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID=CT2-pdc-sync-x25-r0 AIO_IS_BASELINE=0 AIO_PRIORITY=P2 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_GPU_XCOPY_FRAC=0.25 AIO_GPU_TCOMP=2.0; run_config $PSCRATCH/aio_p1/build-xcopy2/bench/gpu/run.sh )
( export AIO_CONFIG_ID=CT2-hdf5-async-x25-r0 AIO_TIER=CT2 AIO_WORKLOAD='GPU kernel + DLIO' AIO_KERNEL=gpu_kernel AIO_PATTERN=dlio AIO_DM=hdf5 AIO_MODE=async AIO_DIRECTION=mixed AIO_DIRECTION_LABEL='Mixed (read + async write)' AIO_PLACEMENT=shared AIO_NODE_TYPE=gpu AIO_NODES=2 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=1024 AIO_STEPS=10 AIO_RATIO=1:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID=CT2-hdf5-sync-x25-r0 AIO_IS_BASELINE=0 AIO_PRIORITY=P2 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_GPU_XCOPY_FRAC=0.25 AIO_GPU_TCOMP=3.3; run_config $PSCRATCH/aio_p1/build-xcopy2/bench/gpu/run.sh )
