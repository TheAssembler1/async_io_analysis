#!/bin/bash -l
#SBATCH -J xl-n1
#SBATCH -N 1
#SBATCH -C cpu
#SBATCH -q debug
#SBATCH -t 00:30:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -A m2621
#SBATCH -o ./%x-%j.out
# account: submit with  sbatch -A $AIO_ACCOUNT <this file>
# explain: PDC write transfer-completion log (AIO_PDC_XFER_LOG) on vs off, build-xferlog binary
set -uo pipefail
export AIO_SCRATCH=$PSCRATCH/aio_p1/explain/xferlog
export AIO_STAGE=job
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu
export AIO_ROOT=${AIO_ROOT:-$HOME/async_io_analysis}
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=${AIO_RESULTS:-$AIO_SCRATCH/results}
mkdir -p "$AIO_OUTDIR"
STATUS="$AIO_OUTDIR/xl-n1.status"
# record the default Lustre layout once per job (I-O Config sheet)
{ command -v lfs >/dev/null && lfs getstripe -d "$AIO_SCRATCH"; } > "$AIO_OUTDIR/xl-n1.lustre_default" 2>&1 || true

run_config() {  # runs in a subshell with the config's env
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}

( export AIO_CONFIG_ID=XL-sync-on AIO_MODE=sync AIO_TIER=T5 AIO_WORKLOAD='Halo + VPIC-IO' AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=pdc AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench AIO_BASELINE_ID='' AIO_PDC_XFER_LOG=$AIO_OUTDIR/XL-sync-on.xfer.csv; run_config bench/synthetic/run.sh )
( export AIO_CONFIG_ID=XL-async-off-a AIO_MODE=async AIO_TIER=T5 AIO_WORKLOAD='Halo + VPIC-IO' AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=pdc AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench AIO_BASELINE_ID=''; run_config bench/synthetic/run.sh )
( export AIO_CONFIG_ID=XL-async-on-a AIO_MODE=async AIO_TIER=T5 AIO_WORKLOAD='Halo + VPIC-IO' AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=pdc AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench AIO_BASELINE_ID='' AIO_PDC_XFER_LOG=$AIO_OUTDIR/XL-async-on-a.xfer.csv; run_config bench/synthetic/run.sh )
( export AIO_CONFIG_ID=XL-sync-off AIO_MODE=sync AIO_TIER=T5 AIO_WORKLOAD='Halo + VPIC-IO' AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=pdc AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench AIO_BASELINE_ID=''; run_config bench/synthetic/run.sh )
( export AIO_CONFIG_ID=XL-async-on-b AIO_MODE=async AIO_TIER=T5 AIO_WORKLOAD='Halo + VPIC-IO' AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=pdc AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench AIO_BASELINE_ID='' AIO_PDC_XFER_LOG=$AIO_OUTDIR/XL-async-on-b.xfer.csv; run_config bench/synthetic/run.sh )
( export AIO_CONFIG_ID=XL-async-off-b AIO_MODE=async AIO_TIER=T5 AIO_WORKLOAD='Halo + VPIC-IO' AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=pdc AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=reserved AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench AIO_BASELINE_ID=''; run_config bench/synthetic/run.sh )
