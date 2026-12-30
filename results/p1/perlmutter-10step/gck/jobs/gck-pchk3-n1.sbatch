#!/bin/bash -l
#SBATCH -J gck-pchk3-n1
#SBATCH -N 1
#SBATCH -C gpu&hbm40g
#SBATCH -q debug
#SBATCH -t 00:30:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -A m1248_g
#SBATCH -o ./%x-%j.out
#SBATCH --gpus-per-node=4
# PDC check 3: full checkpoint, 13 x 1 GiB objects, one start per chunk; then 6 GiB
set -uo pipefail
export AIO_STAGE=job
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=gpu
export AIO_ROOT=$PSCRATCH/aio_p1/build-gck
export AIO_SCRATCH=$PSCRATCH/aio_p1/gck
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_SCRATCH/results
UF=$AIO_SCRATCH/calib
mkdir -p "$AIO_OUTDIR" "$UF"
STATUS="$AIO_OUTDIR/gck-pchk3-n1.status"
run_config() {
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  timeout -k 5 480 bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  if [ $rc -ge 124 ]; then squeue -s -j $SLURM_JOB_ID -h -o %i | grep -v "batch\|extern" | xargs -r scancel -s KILL; sleep 15; fi
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}
( export AIO_GCK_PARAMS="$AIO_OUTDIR/gck-pchk3-pdc-N1.params.csv" AIO_CONFIG_ID=GCK-PCHK3-pdcs-N1 AIO_TIER=GCK AIO_WORKLOAD='GPU DGEMM + checkpoint' AIO_KERNEL=gpu-dgemm AIO_PATTERN=ckpt AIO_DM=pdc AIO_MODE=sync AIO_DIRECTION=write AIO_PLACEMENT=reserved AIO_NODE_TYPE=gpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=12517 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING='Strong' AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1; run_config bench/gpu/ckpt_run.sh )
( export AIO_GCK_PARAMS="$AIO_OUTDIR/gck-pchk3-pdc-N1.params.csv" AIO_CONFIG_ID=GCK-PCHK3-pdca-N1 AIO_TIER=GCK AIO_WORKLOAD='GPU DGEMM + checkpoint' AIO_KERNEL=gpu-dgemm AIO_PATTERN=ckpt AIO_DM=pdc AIO_MODE=async AIO_DIRECTION=write AIO_PLACEMENT=reserved AIO_NODE_TYPE=gpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=12517 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING='Strong' AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1; run_config bench/gpu/ckpt_run.sh )
( export AIO_GCK_CKPT_MIB=6144 AIO_GCK_NCKPT=1 AIO_GCK_TAIL=10 AIO_GCK_PARAMS="$AIO_OUTDIR/gck-pchk3-6144.params.csv" AIO_CONFIG_ID=GCK-PCHK3-pdcs-m6144-N1 AIO_TIER=GCK AIO_WORKLOAD='GPU DGEMM + checkpoint' AIO_KERNEL=gpu-dgemm AIO_PATTERN=ckpt AIO_DM=pdc AIO_MODE=sync AIO_DIRECTION=write AIO_PLACEMENT=reserved AIO_NODE_TYPE=gpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=4 AIO_MIB_PER_RANK=12517 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING='Strong' AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1; run_config bench/gpu/ckpt_run.sh )
