#!/usr/bin/env bash
# Workloads 'EQSIM (SW4)' (AIO_DIRECTION=write) and 'EQSIM restart read' (AIO_DIRECTION=read),
# data managers hdf5 | pdc, AIO_MODE sync | async. SW4 built by bench/apps/sw4/build.sh.
#
#   AIO_MACHINE=perlmutter AIO_DM=hdf5 AIO_MODE=async AIO_NODES=16 bench/apps/sw4/run.sh
#
# write: LOH.1-like weak-scaling deck (gen_input.py), AIO_STEPS (15) checkpoints of
#   ~AIO_MIB_PER_RANK (1024) MiB/rank, one every AIO_SW4_STEPS_PER_OUTPUT time steps.
#   HDF5: `checkpoint ... hdf5=1`; sync/async = async VOL off/on (launch.sh env), same binary.
#   PDC:  `checkpoint ... pdc=sync|async` (native-API port, pdc/CheckPointPDC.C).
# read: one prep launch writes a single checkpoint (same DM, synchronous, not timed), then
#   AIO_STEPS (10) launches each restart from it and run AIO_SW4_RESTART_STEPS (10) time
#   steps; one steps.csv row per restart (= the restart read). async: the read is issued at
#   the start of EW::setupRun and waited for in solve(), overlapping mesh/material setup;
#   sync: SW4's unmodified read inside solve() (AIO_SW4_RESTART_PREFETCH=0).
#   CONFIRM (Noah): "10 timesteps" for the restart row = 10 repeated restarts (here) rather
#   than one restart followed by 10 compute intervals.
#
# Extra environment (all optional):
#   AIO_SW4_EXE                 default $AIO_PREFIX/sw4/bin/sw4 (build.sh)
#   AIO_SW4_STEPS_PER_OUTPUT    time steps between checkpoints: N (default 200) or 'auto'
#                               (= ceil(AIO_RATIO x io/compute) from the sync-HDF5 baseline
#                               summary $AIO_OUTDIR/$AIO_BASELINE_ID.csv, as WarpX/Nyx)
#   AIO_SW4_IMAGE_MIB           MiB/rank/output of ssioutput (ESSI HDF5) image volume taken out
#                               of AIO_MIB_PER_RANK (default 0; see gen_input.py NOTE)
#   AIO_SW4_RESTART_STEPS       time steps after each restart (default 10)
#   AIO_SW4_GEN_ARGS            extra gen_input.py arguments (smoke tests: "--h 100 --gp 8 ...")
#   AIO_APP_ALONE=1             write rows: first run the same deck without output to fill
#                               compute_alone_s (otherwise sync: = compute, async: empty)
#   AIO_SW4_PREFETCH=0          no explicit cudaMemPrefetchAsync around checkpoint packing
# Output: $AIO_OUTDIR/$AIO_CONFIG_ID.csv, .steps.csv; decks, logs and raw CSVs in
#   $AIO_OUTDIR/$AIO_CONFIG_ID.sw4/
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export AIO_ROOT=${AIO_ROOT:-$(cd "$here/../../.." && pwd)}
export AIO_MACHINE=${AIO_MACHINE:-local}
[ "$AIO_MACHINE" = perlmutter ] && export AIO_NODE_TYPE=gpu
# app defaults (before defaults.sh, which would apply the CPU-kernel defaults)
export AIO_PPN=${AIO_PPN:-4}                     # one rank per A100 / MI300A
export AIO_MIB_PER_RANK=${AIO_MIB_PER_RANK:-1024}
export AIO_DIRECTION=${AIO_DIRECTION:-write}
if [ -z "${AIO_STEPS:-}" ]; then
  if [ "$AIO_DIRECTION" = read ]; then AIO_STEPS=10; else AIO_STEPS=15; fi
fi
export AIO_STEPS
# shellcheck source=../../common/launch.sh
source "$AIO_ROOT/bench/common/launch.sh"

case $AIO_DM in hdf5|pdc) ;; *) echo "sw4/run.sh: AIO_DM=$AIO_DM not supported (hdf5|pdc)" >&2; exit 2;; esac
case $AIO_DIRECTION in write|read) ;; *) echo "sw4/run.sh: AIO_DIRECTION=$AIO_DIRECTION (write|read)" >&2; exit 2;; esac
SW4=${AIO_SW4_EXE:-$AIO_PREFIX/sw4/bin/sw4}
[ -x "$SW4" ] || [ "${AIO_DRYRUN:-0}" = 1 ] || { echo "sw4/run.sh: $SW4 missing (bench/apps/sw4/build.sh)" >&2; exit 2; }

# shellcheck source=/dev/null
[ -f "$(dirname "$SW4")/../env.sh" ] && source "$(dirname "$SW4")/../env.sh"
# SW4 is built with -DUSE_HDF5_ASYNC (MPI_Init_thread(MPI_THREAD_MULTIPLE) in main.C); Cray
# MPICH only grants it with this variable, and the async VOL needs it.
export MPICH_MAX_THREAD_SAFETY=multiple
# Perlmutter build stages MPI buffers on the host (-DSW4_STAGED_MPI_BUFFERS, no CUDA GTL linked,
# as in the upstream perlmutter config / the 2026-10 validation runs).
[ "$AIO_MACHINE" = perlmutter ] && export MPICH_GPU_SUPPORT_ENABLED=0
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1}

RUN=$AIO_OUTDIR/$AIO_CONFIG_ID.sw4
mkdir -p "$RUN"
SPO=${AIO_SW4_STEPS_PER_OUTPUT:-200}   # CONFIRM after the first sync-HDF5 calibration runs
CALIB=""
[ -n "${AIO_BASELINE_ID:-}" ] && CALIB=$AIO_OUTDIR/$AIO_BASELINE_ID.csv
# shellcheck disable=SC2206
GEN_EXTRA=(${AIO_SW4_GEN_ARGS:-})

gen() {  # gen <name> <variant> [extra gen_input args...]
  local name=$1 variant=$2; shift 2
  python3 "$here/gen_input.py" --out "$RUN/$name" --datadir "$AIO_DATADIR" \
    --nodes "$AIO_NODES" --ppn "$AIO_PPN" --variant "$variant" --dm "$AIO_DM" --mode "$AIO_MODE" \
    --mib-per-rank "$AIO_MIB_PER_RANK" --image-mib "${AIO_SW4_IMAGE_MIB:-0}" \
    --outputs "$AIO_STEPS" --steps-per-output "$SPO" --ratio "$AIO_RATIO" --calib "$CALIB" \
    "${GEN_EXTRA[@]}" "$@"
}
meta() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])" "$RUN/$1/meta.json" "$2"; }

# Run SW4 once: run_sw4 <name> <csv-interval> ; env AIO_SW4_* is passed through the launcher env
run_sw4() {
  local name=$1 interval=$2 rc=0
  export AIO_SW4_STEPS_CSV=$RUN/$name/steps.raw.csv AIO_SW4_INTERVAL=$interval
  rm -f "$AIO_SW4_STEPS_CSV"
  local t0; t0=$(date +%s.%N)
  (cd "$RUN/$name" && aio_launch "$SW4" "$RUN/$name/sw4.in") > "$RUN/$name/sw4.log" 2>&1 || rc=$?
  WALL=$(python3 -c "import time,sys; print(round(time.time()-float(sys.argv[1]),3))" "$t0")
  # SW4 does not check most HDF5 return codes: treat any HDF5 error stack as a failure
  if grep -q "HDF5-DIAG" "$RUN/$name/sw4.log"; then
    echo "sw4/run.sh: HDF5 errors in $RUN/$name/sw4.log" >&2; [ $rc = 0 ] && rc=3
  fi
  echo "sw4/run.sh: $name rc=$rc wall=${WALL}s" >&2
  return $rc
}

# aio_setup (datadir, striping, DM env, PDC servers, EXIT trap) in THIS shell, so the
# subshells used below share it and only this shell tears it down.
aio_setup
status=ok

if [ "$AIO_DIRECTION" = write ]; then
  ALONE=""
  if [ "${AIO_APP_ALONE:-0}" = 1 ]; then
    gen alone alone
    run_sw4 alone "$(meta alone steps_per_output)" || status=alone-failed
    ALONE=$RUN/alone/steps.raw.csv
  fi
  gen write write
  run_sw4 write "$(meta write steps_per_output)" || status=failed
  python3 "$here/summarize.py" --config "$AIO_CONFIG_ID" --outdir "$AIO_OUTDIR" \
    --meta "$RUN/write/meta.json" --steps "$RUN/write/steps.raw.csv" --alone "$ALONE" \
    --mode "$AIO_MODE" --dm "$AIO_DM" --kind write --wall "$WALL" --status "$status"
else
  # 1) prep: one synchronous checkpoint with the same DM (not part of the measurement)
  gen prep prep --mode sync
  ( unset HDF5_VOL_CONNECTOR; export AIO_SW4_STEPS_CSV=""; run_sw4 prep 0 ) || { status=prep-failed; }
  CK=$(grep -o 'ck\.cycle=[0-9]*\.sw4checkpoint' "$RUN/prep/sw4.log" | tail -1 || true)
  CYC=$(meta prep steps_per_output)
  [ -n "$CK" ] || { echo "sw4/run.sh: prep wrote no checkpoint" >&2; status=prep-failed; }
  # 2) AIO_STEPS restarts
  gen restart restart --restart-file "${CK:-none}" --restart-path "$AIO_DATADIR" \
    --restart-cycle "$CYC" --restart-steps "${AIO_SW4_RESTART_STEPS:-10}"
  if [ "$AIO_MODE" = sync ]; then export AIO_SW4_RESTART_PREFETCH=0; else export AIO_SW4_RESTART_PREFETCH=1; fi
  CSVS=()
  WSUM=0
  if [ "$status" = ok ]; then
    for i in $(seq 1 "$AIO_STEPS"); do
      mkdir -p "$RUN/restart.$i" && cp "$RUN/restart/sw4.in" "$RUN/restart/meta.json" "$RUN/restart.$i/"
      # PDC: restart the servers before every timed restart, so the read comes from storage and not
      # from the region cache of the servers that took the prep checkpoint (or served the previous
      # restart) -- like the HDF5 restart, a fresh application (Noah, Dec 19). close_server after the
      # prep is the prep checkpoint's final write (tag "staging" for collect.py).
      if [ "$i" = 1 ]; then AIO_PDC_CLOSE_TAG=staging aio_pdc_restart >&2; else aio_pdc_restart >&2; fi
      aio_drop_cache "$AIO_DATADIR"   # this node wrote (and read) the checkpoint
      run_sw4 "restart.$i" 0 || status=failed
      CSVS+=("$RUN/restart.$i/steps.raw.csv")
      WSUM=$(python3 -c "print($WSUM+$WALL)")
    done
  fi
  python3 "$here/summarize.py" --config "$AIO_CONFIG_ID" --outdir "$AIO_OUTDIR" \
    --meta "$RUN/restart/meta.json" --steps "${CSVS[@]:-none}" \
    --mode "$AIO_MODE" --dm "$AIO_DM" --kind restart --wall "$WSUM" --status "$status"
fi
[ "$status" = ok ]
