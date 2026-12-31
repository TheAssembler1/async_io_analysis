#!/bin/bash -l
#SBATCH -J wm2f-hdf5-r3 -N 1 -C cpu -q regular -t 03:00:00 -A m2621 --exclusive --network=job_vni -o ./%x-%j.out
# full sweep repeat 3, hdf5, 10 steps, shuffled order (seed 3)
set -uo pipefail
export AIO_STAGE=job AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu AIO_ROOT=$PSCRATCH/aio_p1/root-wm
export AIO_SCRATCH=$PSCRATCH/aio_p1/wm2/scratch AIO_RESULTS=$PSCRATCH/aio_p1/wm2/full
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_RESULTS; mkdir -p "$AIO_OUTDIR" "$AIO_SCRATCH"
export AIO_BENCH_EXE=$PSCRATCH/aio_p1/wm2/ys_exe.sh YS_REAL=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench
export YS_LIB=$AIO_ROOT/bench/common/libyieldsleep.so
STATUS=$AIO_OUTDIR/wm2f-hdf5-r3.status
C=$PSCRATCH/aio_p1/wm2/results/calib
run() {  # <id> <dm> <mode> <placement> <kernel: dgemm|sleep> [VAR=value ...]
  ( id=$1 dm=$2 mode=$3 pl=$4 k=$5; shift 5
    export AIO_CONFIG_ID=$id AIO_TIER=WM2 AIO_WORKLOAD="DGEMM + VPIC-IO" AIO_KERNEL=dgemm AIO_PATTERN=vpic AIO_DM=$dm AIO_MODE=$mode AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=$pl AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=10 AIO_RATIO=2:1 AIO_REGIME="Full overlap" AIO_SCALING=Weak AIO_BASELINE_ID= AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1
    export AIO_UNITS_FILE=$C/perlmutter-dgemm-vpic-N1xP32-256m-r2to1.units.csv
    if [ "$k" = sleep ]; then export AIO_KERNEL_FORCE=sleep AIO_UNITS_FILE=$C/sleep-dgemm-vpic-N1xP32.units.csv; fi
    [ "$dm" = pdc ] && export AIO_PDC_XFER_LOG=$AIO_OUTDIR/$id.xfer.csv
    for kv in "$@"; do export "$kv"; done
    [ "${AIO_YS_ON:-0}" = 1 ] && export AIO_YS_LOG=$AIO_OUTDIR/$id.ys.csv && rm -f "$AIO_YS_LOG"
    s=$(date +%s); echo "=== $id ($dm $mode $pl $k $*)"
    bash "$AIO_ROOT/bench/synthetic/run.sh" > "$AIO_OUTDIR/$id.log" 2>&1; rc=$?
    echo "$id,$rc,$s,$(date +%s)" >> "$STATUS"; echo "=== $id rc=$rc" )
}
run r3-H-y100us-sh-dgemm hdf5 async shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=100000" "AIO_YS_EVERY=1"
run r3-H-y10us-sh-sleep hdf5 async shared sleep "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=10000" "AIO_YS_EVERY=1"
run r3-H-y100us-k10-sh-sleep hdf5 async shared sleep "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=100000" "AIO_YS_EVERY=10"
run r3-H-y1ms-sh-dgemm hdf5 async shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=1000000" "AIO_YS_EVERY=1"
run r3-H-y1ms-k10-sh-dgemm hdf5 async shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=1000000" "AIO_YS_EVERY=10"
run r3-H-spin-sh-dgemm hdf5 async shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=0"
run r3-H-y10us-sh-dgemm hdf5 async shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=10000" "AIO_YS_EVERY=1"
run r3-H-y1ms-sh-sleep hdf5 async shared sleep "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=1000000" "AIO_YS_EVERY=1"
run r3-H-y100us-k10-sh-dgemm hdf5 async shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=100000" "AIO_YS_EVERY=10"
run r3-H-sync-sh-dgemm hdf5 sync shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=0"
run r3-H-y10ms-sh-dgemm hdf5 async shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=10000000" "AIO_YS_EVERY=1"
run r3-H-sync-sh-sleep hdf5 sync shared sleep "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=0"
run r3-H-y10ms-sh-sleep hdf5 async shared sleep "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=10000000" "AIO_YS_EVERY=1"
run r3-H-spin-sh-sleep hdf5 async shared sleep "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=0"
run r3-H-y100us-sh-sleep hdf5 async shared sleep "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=100000" "AIO_YS_EVERY=1"
run r3-H-y1ms-k10-sh-sleep hdf5 async shared sleep "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=1000000" "AIO_YS_EVERY=10"
