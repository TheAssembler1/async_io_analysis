#!/bin/bash -l
#SBATCH -J t2-0073-trace -N 1 -C cpu -q debug -t 00:30:00 -A m2621 --exclusive --network=job_vni -o ./%x-%j.out
set -uo pipefail
export AIO_STAGE=job AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu AIO_ROOT=$HOME/async_io_analysis
export AIO_SCRATCH=$PSCRATCH/aio_p1/mpitrace/scratch AIO_RESULTS=$PSCRATCH/aio_p1/mpitrace/results
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_RESULTS; mkdir -p "$AIO_OUTDIR" "$AIO_SCRATCH"
export TRACE_DIR=$PSCRATCH/aio_p1/mpitrace/trace AIO_BENCH_EXE=$PSCRATCH/aio_p1/mpitrace/wrap.sh
export AIO_UNITS_FILE=$PSCRATCH/aio_p1/s10/results/calib/perlmutter-halo-vpic-N1xP32-256m-r2to1.units.csv
export MPICH_MPIIO_TIMERS=1 MPICH_MPIIO_AGGREGATOR_PLACEMENT_DISPLAY=1 MPICH_MPIIO_STATS=1
STATUS=$AIO_OUTDIR/trace.status
{ echo "perf_event_paranoid $(cat /proc/sys/kernel/perf_event_paranoid)"; echo "ptrace_scope $(cat /proc/sys/kernel/yama/ptrace_scope 2>/dev/null || echo n/a)"; echo "kptr_restrict $(cat /proc/sys/kernel/kptr_restrict)"; perf --version; strace -V | head -1; } > $AIO_OUTDIR/node_limits.txt 2>&1
run() {  # <suffix> <trace kind> [env...]
  local id=T2-0073-$1 kind=$2; shift 2
  ( export AIO_CONFIG_ID=$id AIO_TIER=T2 AIO_WORKLOAD="Halo + VPIC-IO" AIO_KERNEL=halo AIO_PATTERN=vpic AIO_DM=hdf5 AIO_MODE=sync AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=shared AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=3 AIO_RATIO=2:1 AIO_REGIME="Full overlap" AIO_SCALING=Weak AIO_BASELINE_ID="" AIO_IS_BASELINE=1 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1 TRACE_KIND=$kind "$@"
    s=$(date +%s); echo "=== $id ($kind $*)"
    env "$@" bash "$AIO_ROOT/bench/synthetic/run.sh" > "$AIO_OUTDIR/$id.log" 2>&1; rc=$?
    echo "$id,$rc,$s,$(date +%s)" >> "$STATUS"; echo "=== $id rc=$rc" )
}
run ref-trace none
run perfA-trace perf
run straceB-trace strace
run stracettB-trace stracett
run perfC-trace perf MPICH_OFI_CQ_STALL=1 MPICH_OFI_CQ_MIN_PPN_PER_NIC=1
# perf reports on the compute node (same binaries/libraries)
for d in $TRACE_DIR/T2-0073-perf*; do for f in $d/perf.r*.data; do [ -s "$f" ] || continue
  perf report -i "$f" --stdio --no-children --sort dso,symbol --percent-limit 0.5 > "${f%.data}.report.txt" 2>&1
  perf report -i "$f" --stdio --no-children -G --sort symbol --percent-limit 2 > "${f%.data}.callgraph.txt" 2>&1
done; done
