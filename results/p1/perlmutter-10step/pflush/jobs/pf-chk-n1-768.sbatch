#!/bin/bash -l
#SBATCH -J pf-chk-n1-768
#SBATCH -N 1
#SBATCH -C cpu
#SBATCH -q debug
#SBATCH -t 00:30:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -A m1248
#SBATCH -o ./%x-%j.out
# PDC per-step durable flush check, 768 MiB per rank: I/O-only sync, then sleep 2:1 sync/async
set -uo pipefail
export AIO_STAGE=job
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu
export AIO_ROOT=$PSCRATCH/aio_p1/build-pflush
export AIO_SCRATCH=$PSCRATCH/aio_p1/pflush
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_SCRATCH/results
UF=$AIO_SCRATCH/calib
mkdir -p "$AIO_OUTDIR" "$UF"
STATUS="$AIO_OUTDIR/pf-chk-n1-768.status"
run_config() {
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}
( export AIO_KERNEL_FORCE=none AIO_PDC_STEP_FLUSH=1 AIO_CONFIG_ID=PF-IO-768m-N1 AIO_TIER=T1 AIO_WORKLOAD='Sleep + VPIC-IO' AIO_KERNEL=none AIO_PATTERN=vpic AIO_DM=pdc AIO_MODE=sync AIO_DIRECTION=write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=768 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING='Strong' AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_IO_ONLY_BASE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1; run_config bench/synthetic/run.sh )
python3 "$AIO_ROOT/bench/common/sleep_units.py" --from-io "$AIO_OUTDIR/PF-IO-768m-N1.csv" 2:1 "$UF/pf-sleep-N1-768m-r2to1.units.csv"
( export AIO_PDC_STEP_FLUSH=1 AIO_CONFIG_ID=PF-SL-768m-s-N1 AIO_TIER=T1 AIO_WORKLOAD='Sleep + VPIC-IO' AIO_KERNEL=sleep AIO_PATTERN=vpic AIO_DM=pdc AIO_MODE=sync AIO_DIRECTION=write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=768 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING='Strong' AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_UNITS_FILE="$UF/pf-sleep-N1-768m-r2to1.units.csv"; run_config bench/synthetic/run.sh )
( export AIO_PDC_STEP_FLUSH=1 AIO_CONFIG_ID=PF-SL-768m-a-N1 AIO_TIER=T1 AIO_WORKLOAD='Sleep + VPIC-IO' AIO_KERNEL=sleep AIO_PATTERN=vpic AIO_DM=pdc AIO_MODE=async AIO_DIRECTION=write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=768 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING='Strong' AIO_BASELINE_ID='PF-SL-768m-s-N1' AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_UNITS_FILE="$UF/pf-sleep-N1-768m-r2to1.units.csv"; run_config bench/synthetic/run.sh )
