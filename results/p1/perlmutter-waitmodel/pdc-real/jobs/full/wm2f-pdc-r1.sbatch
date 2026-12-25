#!/bin/bash -l
#SBATCH -J wm2f-pdc-r1 -N 1 -C cpu -q regular -t 06:30:00 -A m2621 --exclusive --network=job_vni -o ./%x-%j.out
# full sweep repeat 1, pdc, 10 steps, shuffled order (seed 1)
set -uo pipefail
export AIO_STAGE=job AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu AIO_ROOT=$PSCRATCH/aio_p1/root-wm
export AIO_SCRATCH=$PSCRATCH/aio_p1/wm2/scratch AIO_RESULTS=$PSCRATCH/aio_p1/wm2/full
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_RESULTS; mkdir -p "$AIO_OUTDIR" "$AIO_SCRATCH"
export AIO_BENCH_EXE=$PSCRATCH/aio_p1/wm2/ys_exe.sh YS_REAL=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench
export YS_LIB=$AIO_ROOT/bench/common/libyieldsleep.so
STATUS=$AIO_OUTDIR/wm2f-pdc-r1.status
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
run r1-P-cl-s10us-sh-dgemm pdc async shared dgemm "AIO_PDC_CLIENT_PROGRESS=0 10"
run r1-P-sv-upstream-rs-dgemm pdc async reserved dgemm "AIO_PDC_SERVER_PROGRESS=upstream"
run r1-P-cl-spin-sh-dgemm pdc async shared dgemm "AIO_PDC_CLIENT_PROGRESS=0 0"
run r1-P-sv-upstream-sh-sleep pdc async shared sleep "AIO_PDC_SERVER_PROGRESS=upstream"
run r1-P-sv-s100us-sh-sleep pdc async shared sleep "AIO_PDC_SERVER_PROGRESS=0 100"
run r1-P-sv-s100us-sh-dgemm pdc async shared dgemm "AIO_PDC_SERVER_PROGRESS=0 100"
run r1-P-sv-spin-sh-sleep pdc async shared sleep "AIO_PDC_SERVER_PROGRESS=0 0"
run r1-P-cl-s1ms-sh-sleep pdc async shared sleep "AIO_PDC_CLIENT_PROGRESS=0 1000"
run r1-P-sv-s100us-rs-dgemm pdc async reserved dgemm "AIO_PDC_SERVER_PROGRESS=0 100"
run r1-P-sync-rs-sleep pdc sync reserved sleep
run r1-P-cl-spin-sh-sleep pdc async shared sleep "AIO_PDC_CLIENT_PROGRESS=0 0"
run r1-P-sv-upstream-rs-sleep pdc async reserved sleep "AIO_PDC_SERVER_PROGRESS=upstream"
run r1-P-cl-s10ms-sh-sleep pdc async shared sleep "AIO_PDC_CLIENT_PROGRESS=0 10000"
run r1-P-cl-s100us-sh-dgemm pdc async shared dgemm "AIO_PDC_CLIENT_PROGRESS=0 100"
run r1-P-sv-s10us-sh-sleep pdc async shared sleep "AIO_PDC_SERVER_PROGRESS=0 10"
run r1-P-cl-s10us-sh-sleep pdc async shared sleep "AIO_PDC_CLIENT_PROGRESS=0 10"
run r1-P-sync-sh-sleep pdc sync shared sleep
run r1-P-sv-s1ms-rs-dgemm pdc async reserved dgemm "AIO_PDC_SERVER_PROGRESS=0 1000"
run r1-P-sv-s10us-sh-dgemm pdc async shared dgemm "AIO_PDC_SERVER_PROGRESS=0 10"
run r1-P-sv-spin-rs-sleep pdc async reserved sleep "AIO_PDC_SERVER_PROGRESS=0 0"
run r1-P-cl-s100us-sh-sleep pdc async shared sleep "AIO_PDC_CLIENT_PROGRESS=0 100"
run r1-P-sv-spin-rs-dgemm pdc async reserved dgemm "AIO_PDC_SERVER_PROGRESS=0 0"
run r1-P-sv-upstream-sh-dgemm pdc async shared dgemm "AIO_PDC_SERVER_PROGRESS=upstream"
run r1-P-sv-s10ms-rs-dgemm pdc async reserved dgemm "AIO_PDC_SERVER_PROGRESS=0 10000"
run r1-P-sv-spin-sh-dgemm pdc async shared dgemm "AIO_PDC_SERVER_PROGRESS=0 0"
run r1-P-cl-upstream-sh-sleep pdc async shared sleep "AIO_PDC_CLIENT_PROGRESS=upstream"
run r1-P-sync-rs-dgemm pdc sync reserved dgemm
run r1-P-cl-s1ms-sh-dgemm pdc async shared dgemm "AIO_PDC_CLIENT_PROGRESS=0 1000"
run r1-P-sv-s10ms-sh-dgemm pdc async shared dgemm "AIO_PDC_SERVER_PROGRESS=0 10000"
run r1-P-sync-sh-dgemm pdc sync shared dgemm
run r1-P-cl-s10ms-sh-dgemm pdc async shared dgemm "AIO_PDC_CLIENT_PROGRESS=0 10000"
run r1-P-sv-s1ms-rs-sleep pdc async reserved sleep "AIO_PDC_SERVER_PROGRESS=0 1000"
run r1-P-sv-s10us-rs-dgemm pdc async reserved dgemm "AIO_PDC_SERVER_PROGRESS=0 10"
run r1-P-sv-s10us-rs-sleep pdc async reserved sleep "AIO_PDC_SERVER_PROGRESS=0 10"
run r1-P-cl-upstream-sh-dgemm pdc async shared dgemm "AIO_PDC_CLIENT_PROGRESS=upstream"
run r1-P-sv-s10ms-sh-sleep pdc async shared sleep "AIO_PDC_SERVER_PROGRESS=0 10000"
run r1-P-sv-s10ms-rs-sleep pdc async reserved sleep "AIO_PDC_SERVER_PROGRESS=0 10000"
run r1-P-sv-s100us-rs-sleep pdc async reserved sleep "AIO_PDC_SERVER_PROGRESS=0 100"
