#!/usr/bin/env bash
# One-node validation of a build: run inside an allocation (nothing here submits jobs).
#   AIO_MACHINE=perlmutter|tuolumne AIO_SCRATCH=<fresh dir> bench/validate.sh facts|stream|halo|pdc|gpu...
# stream / halo: '<kernel> + VPIC-IO' with hdf5 sync, hdf5 async, adios2 async, pdc async (default
#   placements), hdf5 async reserved, and hdf5 async again without profiling (<id>-noprof).
# gpu: 'GPU kernel + DLIO', hdf5 sync + async, 4 ranks. facts: counters, SMT, CXI, Lustre stats.
# Results in $AIO_OUTDIR (default $AIO_SCRATCH/results): <id>.*, <id>.log, <id>.status.
set -uo pipefail
export AIO_ROOT=${AIO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}
: "${AIO_MACHINE:?}" "${AIO_SCRATCH:?}"
export AIO_OUTDIR=${AIO_OUTDIR:-$AIO_SCRATCH/results} AIO_BIND_VERBOSE=1 AIO_NODES=1
mkdir -p "$AIO_OUTDIR"

run1() {  # <id> <script> [VAR=value...]
  local id=$1 script=$2 t0 rc; shift 2
  t0=$(date +%s)
  env AIO_CONFIG_ID="$id" "$@" timeout -k 30 "${AIO_VALIDATE_TIMEOUT:-420}" bash "$AIO_ROOT/$script" > "$AIO_OUTDIR/$id.log" 2>&1
  rc=$?
  echo "$id,$rc,$t0,$(date +%s)" > "$AIO_OUTDIR/$id.status"
  echo "$(date +%T) $id rc=$rc $(( $(date +%s) - t0 ))s"
}

synthetic() {  # <tag> <workload>
  local s=bench/synthetic/run.sh c=(AIO_WORKLOAD="$2" AIO_PPN=32 AIO_MIB_PER_RANK=64 AIO_STEPS=5)
  run1 "V-$1-hdf5-sync" $s "${c[@]}" AIO_DM=hdf5 AIO_MODE=sync      # first: sizes the compute
  run1 "V-$1-hdf5-async" $s "${c[@]}" AIO_DM=hdf5 AIO_MODE=async
  run1 "V-$1-hdf5-async-noprof" $s "${c[@]}" AIO_DM=hdf5 AIO_MODE=async AIO_SAMPLE=0 AIO_COUNTERS=0 AIO_RANKS_CSV=0
  run1 "V-$1-hdf5-async-reserved" $s "${c[@]}" AIO_DM=hdf5 AIO_MODE=async AIO_PLACEMENT=reserved
  run1 "V-$1-adios2-async" $s "${c[@]}" AIO_DM=adios2 AIO_MODE=async
  run1 "V-$1-pdc-async" $s "${c[@]}" AIO_DM=pdc AIO_MODE=async
}

facts() {
  hostname; uname -r
  echo "perf_event_paranoid $(cat /proc/sys/kernel/perf_event_paranoid)"
  echo "online $(cat /sys/devices/system/cpu/online) smt $(cat /sys/devices/system/cpu/smt/control) siblings(cpu0) $(cat /sys/devices/system/cpu/cpu0/topology/thread_siblings_list)"
  echo "allowed $(awk '/^Cpus_allowed_list/{print $2}' /proc/self/status)"
  ls -d /sys/class/cxi/cxi*/device/telemetry; ls /sys/class/cxi/cxi0/device/telemetry | grep -E '^hni_sts_.x_ok_octets|^hni_.x_paused_0|^hni_pkts_(sent|recv)_by_tc_0|^pct_no_tct_nacks'
  if command -v flux > /dev/null; then echo "cmdline $(grep -oE '(isolcpus|nohz_full|rcu_nocbs|irqaffinity)=[^ ]*' /proc/cmdline | tr '\n' ' ')"
    flux run -N1 -n4 -x -o mpibind=verbose:1 true 2>&1 | head -8; fi
  echo "llite: $( (cat /proc/fs/lustre/llite/*/stats || PATH=$PATH:/usr/sbin lctl get_param -n 'llite.*.stats') 2>&1 | tail -2 | tr '\n' ' ')"
}

for w in "$@"; do
  case $w in
    facts) facts > "$AIO_OUTDIR/facts.$(hostname -s).txt" 2>&1 ;;
    stream) synthetic stream 'STREAM + VPIC-IO' ;;
    halo) synthetic halo 'Halo + VPIC-IO' ;;
    pdc) for r in $(seq "${AIO_VALIDATE_REPS:-1}"); do for k in STREAM Halo; do   # PDC only, repeated;
           # reuses the compute sizing in $AIO_CALIB_DIR if set
           run1 "V-${k,,}-pdc-async-r$r" bench/synthetic/run.sh AIO_WORKLOAD="$k + VPIC-IO" AIO_PPN=32 AIO_MIB_PER_RANK=64 AIO_STEPS=5 AIO_DM=pdc AIO_MODE=async
         done; done ;;
    gpu) for m in sync async; do
           run1 "V-gpu-hdf5-$m" bench/gpu/run.sh AIO_DM=hdf5 AIO_MODE=$m AIO_PPN=4 AIO_STEPS=5 AIO_MIB_PER_RANK=256
         done ;;
    *) echo "validate.sh: unknown target $w" >&2; exit 2 ;;
  esac
done
