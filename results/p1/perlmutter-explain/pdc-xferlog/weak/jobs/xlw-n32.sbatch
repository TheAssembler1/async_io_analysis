#!/bin/bash -l
#SBATCH -J xlw-n32
#SBATCH -N 32
#SBATCH -C cpu
#SBATCH -q regular
#SBATCH -t 00:30:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -A m2621
#SBATCH -o ./%x-%j.out
# account: submit with  sbatch -A $AIO_ACCOUNT <this file>
# explain: Fig 14 weak PDC async with AIO_PDC_XFER_LOG (hand-off completion), copy of T1-0063-N32, build-xferlog binary
set -uo pipefail
export AIO_SCRATCH=$PSCRATCH/aio_p1/explain/xferlog-weak
export AIO_STAGE=job
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu
export AIO_ROOT=${AIO_ROOT:-$HOME/async_io_analysis}
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=${AIO_RESULTS:-$AIO_SCRATCH/results}
mkdir -p "$AIO_OUTDIR"
STATUS="$AIO_OUTDIR/xlw-n32.status"
# record the default Lustre layout once per job (I-O Config sheet)
{ command -v lfs >/dev/null && lfs getstripe -d "$AIO_SCRATCH"; } > "$AIO_OUTDIR/xlw-n32.lustre_default" 2>&1 || true

run_config() {  # runs in a subshell with the config's env
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}
( export AIO_CONFIG_ID=XLW-T1-0063-N32 AIO_TIER=T1 AIO_WORKLOAD='Halo + VPIC-IO' AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=pdc AIO_MODE=async AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=32 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING='Weak + Strong' AIO_BASELINE_ID=T1-0062-N32 AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench AIO_PDC_XFER_LOG=$AIO_OUTDIR/XLW-T1-0063-N32.xfer.csv; run_config bench/synthetic/run.sh )
