#!/bin/bash -l
#flux: --job-name=aio-bindtest
#flux: -N 1
#flux: -t 20m
#flux: -q pdebug
#flux: --exclusive
#flux: --output=./{{name}}-{{id}}.out
#flux: --bank=uva
set -uo pipefail
export SPINDLE_FLUXOPT=disable
show='echo "rank $FLUX_TASK_RANK cpus $(taskset -cp $$ | sed "s/.*: //") omp=${OMP_NUM_THREADS:-unset} places=${OMP_PLACES:-unset}"'
for o in "" "--exclusive" "--exclusive --cores-per-task=2" "--cores-per-task=2"; do
  echo "=== flux run -N1 -n32 $o"; flux run -N1 -n32 $o bash -c "$show" 2>&1 | sort -k2 -n
done
echo "=== mpibind verbose"; flux run -N1 -n32 --exclusive -o mpibind=verbose:1 true 2>&1
export AIO_MACHINE=tuolumne AIO_NODE_TYPE=apu
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_RESULTS; mkdir -p "$AIO_OUTDIR"
export AIO_LAUNCH_BIND=launcher
c() { ( export AIO_CONFIG_ID=$1 AIO_TIER=T1 AIO_WORKLOAD='DGEMM + VPIC-IO' AIO_KERNEL=dgemm AIO_PATTERN=vpic AIO_DM=hdf5 AIO_MODE=$2 AIO_DIRECTION=write AIO_PLACEMENT=shared AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=5 AIO_RATIO=2:1 AIO_REGIME='Full overlap' AIO_SCALING=Weak AIO_BASELINE_ID='' AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1
  timeout 9m bash "$AIO_ROOT/bench/synthetic/run.sh" > "$AIO_OUTDIR/$1.log" 2>&1; echo "$1 rc=$?"
  rm -rf "$AIO_SCRATCH/$AIO_TIER/$AIO_CONFIG_ID" ); }
c BT-sync sync; c BT-async async
