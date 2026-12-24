#!/bin/bash -l
#SBATCH -J numa-re
#SBATCH -N 1
#SBATCH -C cpu
#SBATCH -q regular
#SBATCH -t 00:40:00
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -A m2621
#SBATCH -o ./%x-%j.out
# account: submit with  sbatch -A $AIO_ACCOUNT <this file>
# selected configs: T1-0008-N8 T1-0014 T1-0020 T1-0001 T1-0002 T1-0003 T1-0004 T1-0005 T1-0006 T1-0009-N8 T1-0010-N8 T1-0011-N8 T1-0012-N8 T1-0013-N8 T1-0015 T1-0016 T1-0017 T1-0018 T1-0019 T1-0021 T1-0022 T1-0023 T1-0024 T1-0025
set -uo pipefail
export AIO_STAGE=job
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu
export AIO_ROOT=${AIO_ROOT:-$HOME/async_io_analysis}
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=${AIO_RESULTS:-$AIO_SCRATCH/results}
mkdir -p "$AIO_OUTDIR"
STATUS="$AIO_OUTDIR/numa-re.status"
# record the default Lustre layout once per job (I-O Config sheet)
{ command -v lfs >/dev/null && lfs getstripe -d "$AIO_SCRATCH"; } > "$AIO_OUTDIR/numa-re.lustre_default" 2>&1 || true

run_config() {  # runs in a subshell with the config's env
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}

meminfo() {  # $1 = output csv; per NUMA node FilePages, MemFree, Dirty (kB) every second
  echo "t,node,file_kb,free_kb,dirty_kb" > "$1"
  while :; do t=$(date +%s.%N)
    for n in /sys/devices/system/node/node[0-9]*; do
      awk -v t="$t" -v n="${n##*node}" '/FilePages/{f=$4} /MemFree/{m=$4} /Dirty:/{d=$4} END{print t","n","f","m","d}' "$n/meminfo"
    done >> "$1"; sleep 1; done
}
variant() {  # $1 = config id suffix, then env assignments for the config
  local id=$1; shift
  meminfo "$AIO_OUTDIR/$id.numa.csv" & local mp=$!
  local ep=
  if [ "${EVICT:-0}" = 1 ]; then python3 "$E/evict.py" "$AIO_SCRATCH/NU" & ep=$!; fi
  ( export AIO_CONFIG_ID=$id AIO_TIER=NU AIO_WORKLOAD='Halo + VPIC-IO' AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=hdf5 AIO_MODE=sync AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=shared AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=14 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID='' AIO_IS_BASELINE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 "$@"; run_config bench/synthetic/run.sh )
  kill $mp ${ep:-} 2>/dev/null; wait $mp ${ep:-} 2>/dev/null
  rm -rf "$AIO_SCRATCH/NU/$id"
}
E=$PSCRATCH/aio_p1/explain/numa
variant NU-e-check AIO_STEPS=1 AIO_BENCH_EXE=$PSCRATCH/aio_p1/explain/numa/rankcpu MPICH_RANK_REORDER_METHOD=3 MPICH_RANK_REORDER_FILE=$PSCRATCH/aio_p1/explain/numa/rank_order.txt MPICH_RANK_REORDER_DISPLAY=1 MPICH_MPIIO_AGGREGATOR_PLACEMENT_DISPLAY=1
variant NU-f-reorder MPICH_RANK_REORDER_METHOD=3 MPICH_RANK_REORDER_FILE=$PSCRATCH/aio_p1/explain/numa/rank_order.txt MPICH_RANK_REORDER_DISPLAY=1 MPICH_MPIIO_AGGREGATOR_PLACEMENT_DISPLAY=1
variant NU-g-default2 MPICH_MPIIO_AGGREGATOR_PLACEMENT_DISPLAY=1
