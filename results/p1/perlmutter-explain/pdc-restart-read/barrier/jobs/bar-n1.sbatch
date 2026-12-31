#!/bin/bash -l
#SBATCH -J bar-n1
#SBATCH -N 1
#SBATCH -C cpu
#SBATCH -q regular
#SBATCH -t 00:40:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -A m2621
#SBATCH -o ./%x-%j.out
# account: submit with  sbatch -A $AIO_ACCOUNT <this file>
# explain: PDC Halo restart read, AIO_ISSUE_BARRIER=1 vs 0 (build-barrier binary)
set -uo pipefail
export AIO_STAGE=job
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu
export AIO_ROOT=${AIO_ROOT:-$HOME/async_io_analysis}
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=${AIO_RESULTS:-$AIO_SCRATCH/results}
mkdir -p "$AIO_OUTDIR"
STATUS="$AIO_OUTDIR/bar-n1.status"
# record the default Lustre layout once per job (I-O Config sheet)
{ command -v lfs >/dev/null && lfs getstripe -d "$AIO_SCRATCH"; } > "$AIO_OUTDIR/bar-n1.lustre_default" 2>&1 || true

run_config() {  # runs in a subshell with the config's env
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}

( export AIO_CONFIG_ID=BR-sync-n1 AIO_TIER=T5 AIO_WORKLOAD='Halo + restart read' AIO_KERNEL=halo AIO_PATTERN=restart AIO_DM=pdc AIO_MODE=sync AIO_DIRECTION=read AIO_DIRECTION_LABEL='Read (async restart)' AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-barrier/src/aio_bench ; run_config bench/synthetic/run.sh )
( export AIO_CONFIG_ID=BR-async-n1 AIO_TIER=T5 AIO_WORKLOAD='Halo + restart read' AIO_KERNEL=halo AIO_PATTERN=restart AIO_DM=pdc AIO_MODE=async AIO_DIRECTION=read AIO_DIRECTION_LABEL='Read (async restart)' AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID='' AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-barrier/src/aio_bench ; run_config bench/synthetic/run.sh )
( export AIO_CONFIG_ID=BR-async-bar-n1 AIO_TIER=T5 AIO_WORKLOAD='Halo + restart read' AIO_KERNEL=halo AIO_PATTERN=restart AIO_DM=pdc AIO_MODE=async AIO_DIRECTION=read AIO_DIRECTION_LABEL='Read (async restart)' AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID='' AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-barrier/src/aio_bench AIO_ISSUE_BARRIER=1; run_config bench/synthetic/run.sh )
( export AIO_CONFIG_ID=BR-sync-bar-n1 AIO_TIER=T5 AIO_WORKLOAD='Halo + restart read' AIO_KERNEL=halo AIO_PATTERN=restart AIO_DM=pdc AIO_MODE=sync AIO_DIRECTION=read AIO_DIRECTION_LABEL='Read (async restart)' AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-barrier/src/aio_bench AIO_ISSUE_BARRIER=1; run_config bench/synthetic/run.sh )
