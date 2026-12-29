#!/usr/bin/env bash
# Synthetic workloads: a public compute kernel paired with a public I/O pattern
# (src/aio_bench), run through one data manager, sync or async.
#
#   AIO_WORKLOAD="DGEMM + VPIC-IO" AIO_DM=hdf5 AIO_MODE=async bench/synthetic/run.sh
#
# Workloads (exact run-matrix names) -> aio_bench --kernel / --pattern:
#   'DGEMM + VPIC-IO'        dgemm  vpic          write  hdf5 adios2 pdc
#   'Sleep + VPIC-IO'        sleep  vpic          write  hdf5 adios2 pdc   (AIO_UNITS_FILE required)
#   'Sleep + BD-CATS-IO'     sleep  bdcats        read   hdf5 adios2 pdc   (AIO_UNITS_FILE required)
#   'GPU DGEMM + VPIC-IO'    gpu-dgemm vpic       write  hdf5 adios2 pdc   (GPU build; N from AIO_GPU_DGEMM_N)
#   'GPU DGEMM + BD-CATS-IO' gpu-dgemm bdcats     read   hdf5 adios2 pdc
#   'STREAM + VPIC-IO'       stream vpic          write  hdf5 adios2 pdc
#   'Halo + VPIC-IO'         halo   vpic          write  hdf5 adios2 pdc
#   'DGEMM + BD-CATS-IO'     dgemm  bdcats        read   hdf5 adios2 pdc
#   'STREAM + BD-CATS-IO'    stream bdcats        read   hdf5 adios2 pdc
#   'Halo + BD-CATS-IO'      halo   bdcats        read   hdf5 adios2 pdc
#   'EP + VPIC-IO'           ep     vpic          write  hdf5 adios2 pdc
#   'EP + BD-CATS-IO'        ep     bdcats        read   hdf5 adios2 pdc
#   'VPIC-IO + BD-CATS-IO'   none   vpic, then bdcats      hdf5 pdc   (two results, see below)
#   'Halo + restart read'    halo   restart       read   hdf5 adios2 pdc
#
# Environment: the bench/DESIGN.md contract (AIO_DM, AIO_MODE, AIO_NODES, AIO_PPN, AIO_STEPS,
# AIO_MIB_PER_RANK, AIO_RATIO, AIO_CONFIG_ID, AIO_OUTDIR, AIO_DATADIR, ...) plus
#   AIO_WORKLOAD       one of the names above (required)
#   AIO_BENCH_EXE      default $AIO_ROOT/src/aio_bench (build: make -C src [PDC=1] ...)
#   AIO_UNITS_FILE     summary CSV whose last row's `units` sizes the compute (see below)
#   AIO_CALIB_DIR      where calibration results are kept (default $AIO_OUTDIR/calib)
#   AIO_STAGE          auto|job|step: where read inputs come from (see below; default auto)
#   AIO_STAGE_ONLY=1   only stage the read input (the separate staging job) and exit
#   AIO_STAGE_ROOT     persistent staging root (default $AIO_SCRATCH/stage)
#   AIO_NO_FSYNC=1     non-durable writes (--no-fsync)
#   AIO_DGEMM_N, AIO_STREAM_N, AIO_MG_N, AIO_MG_VARS   kernel problem sizes (aio_bench defaults)
#   AIO_RANKS_CSV=0    do not write the per-rank root-cause file $AIO_OUTDIR/<config>.ranks.csv
#   AIO_COUNTERS=0     no perf / CPU-time counters (root-cause counter columns stay empty)
#
# Output: $AIO_OUTDIR/<config>.csv (summary), <config>.steps.csv (DESIGN.md columns + root-cause
# columns, max over ranks), <config>.ranks.csv (step x rank); see README.md "Root-cause columns".
#
# Compute sizing (common across DMs; DESIGN.md rule), two passes, cached per
# (machine, kernel, pattern, nodes, ppn, MiB/rank, ratio) in $AIO_CALIB_DIR/<key>.*:
#   pass 1  <key>.io.csv     sync HDF5, kernel none: base I/O time per step (t_io_step)
#   pass 2  <key>.units.csv  sync HDF5 with the kernel, --ratio $AIO_RATIO --io-from pass 1:
#                            tcomp = ratio x t_io_step; aio_bench calibrates the number of
#                            kernel work units whose standalone time is tcomp and records it
#                            (column `units`).  When the config being run is itself the sync
#                            HDF5 one, its own run is pass 2.
#   every other DM / mode then runs --units-from <key>.units.csv (same units, no recalibration),
#   so per-step work is identical; compute_alone_s is re-measured in each run.
# Run the sync HDF5 config of each key first (or concurrently-run jobs may calibrate twice).
#
# Read inputs (BD-CATS-IO reads a VPIC-IO file, restart read reads checkpoints) are written
# by `aio_bench --stage` with sync I/O.  The page cache cannot be dropped on the HPC systems, so
# staging is a separate launch: AIO_STAGE=job expects a previous job (AIO_STAGE_ONLY=1, same
# config) to have staged into $AIO_STAGE_ROOT and fails otherwise; AIO_STAGE=step stages as a
# separate aio_launch step of this job; auto = use an existing stage, else stage as a step.
# 'VPIC-IO + BD-CATS-IO' (Noah, Dec 19) is two results from one config: VPIC-IO writes alone
# (<config>-W), then BD-CATS-IO, a new application, reads what that VPIC-IO run wrote
# (<config>-R); the page cache is dropped and PDC's servers are restarted in between.
# PDC always stages as a step of this job: its objects live in this job's servers and
# $AIO_DATADIR (both removed at the end of the job).
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export AIO_ROOT=${AIO_ROOT:-$(cd "$here/../.." && pwd)}

: "${AIO_WORKLOAD:?set AIO_WORKLOAD (e.g. 'DGEMM + VPIC-IO')}"
case $AIO_WORKLOAD in
  'DGEMM + VPIC-IO')       kernel=dgemm  pattern=vpic        dir=write ;;
  'STREAM + VPIC-IO')      kernel=stream pattern=vpic        dir=write ;;
  'Halo + VPIC-IO')        kernel=halo   pattern=vpic        dir=write ;;
  'DGEMM + BD-CATS-IO')    kernel=dgemm  pattern=bdcats      dir=read ;;
  'STREAM + BD-CATS-IO')   kernel=stream pattern=bdcats      dir=read ;;
  'Halo + BD-CATS-IO')     kernel=halo   pattern=bdcats      dir=read ;;
  # second compute-bound kernel (NPB EP-style, scalar FP, cache resident) to confirm the DGEMM result
  'EP + VPIC-IO')          kernel=ep     pattern=vpic        dir=write ;;
  'EP + BD-CATS-IO')       kernel=ep     pattern=bdcats      dir=read ;;
  'VPIC-IO + BD-CATS-IO')  kernel=none   pattern=vpic        dir=write; then_bdcats=1 ;;
  'Halo + restart read')   kernel=halo   pattern=restart     dir=read ;;
  # no-contention baseline: the I/O beside a sleep as long as DGEMM's standalone compute (t_alone) at the
  # same nodes, ranks, size and ratio; units (us) from bench/common/sleep_units.py via AIO_UNITS_FILE
  'Sleep + VPIC-IO')       kernel=sleep  pattern=vpic        dir=write ;;
  'Sleep + BD-CATS-IO')    kernel=sleep  pattern=bdcats      dir=read ;;
  # GPU nodes (AIO_NODE_TYPE=gpu, one rank per GPU): cuBLAS/hipBLAS DGEMM, D2H copy of the output each step
  'GPU DGEMM + VPIC-IO')    kernel=gpu-dgemm pattern=vpic     dir=write ;;
  'GPU DGEMM + BD-CATS-IO') kernel=gpu-dgemm pattern=bdcats   dir=read ;;
  *) echo "run.sh: unknown AIO_WORKLOAD '$AIO_WORKLOAD'" >&2; exit 2 ;;
esac
# AIO_KERNEL_FORCE=sleep (control runs, off by default): replace the workload's kernel, e.g. to run the
# I/O beside a sleep of the same length (no compute on the core); give the units with AIO_UNITS_FILE.
[ -n "${AIO_KERNEL_FORCE:-}" ] && kernel=$AIO_KERNEL_FORCE
if [ "$kernel" = sleep ] && [ ! -s "${AIO_UNITS_FILE:-}" ]; then
  echo "run.sh: kernel sleep needs a non-empty AIO_UNITS_FILE (bench/common/sleep_units.py); it is never calibrated" >&2; exit 2
fi
then_bdcats=${then_bdcats:-0}
export AIO_DIRECTION=$dir
# shellcheck source=../common/launch.sh
source "$AIO_ROOT/bench/common/launch.sh"

if [ "$then_bdcats" = 1 ] && [ "$AIO_DM" = adios2 ]; then
  echo "run.sh: '$AIO_WORKLOAD' is defined for hdf5 and pdc only" >&2; exit 3
fi
exe=${AIO_BENCH_EXE:-$AIO_ROOT/src/aio_bench}
[ -x "$exe" ] || { echo "run.sh: $exe missing (make -C $AIO_ROOT/src$([ "$AIO_DM" = pdc ] && echo ' PDC=1'))" >&2; exit 2; }
# One BLAS / OpenMP thread per rank: the kernels are MPI-only.
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1

cfg=$AIO_CONFIG_ID
mkdir -p "$AIO_OUTDIR"
common=(--pattern "$pattern" --mb "$AIO_MIB_PER_RANK" --steps "$AIO_STEPS"
        --workload "$AIO_WORKLOAD" --tag "$AIO_PLACEMENT")
[ "${AIO_NO_FSYNC:-0}" = 1 ] && common+=(--no-fsync)
[ -n "${AIO_DGEMM_N:-}" ] && common+=(--dgemm-n "$AIO_DGEMM_N")
[ -n "${AIO_STREAM_N:-}" ] && common+=(--stream-n "$AIO_STREAM_N")
[ -n "${AIO_MG_N:-}" ] && common+=(--mg-n "$AIO_MG_N")
[ -n "${AIO_MG_VARS:-}" ] && common+=(--mg-vars "$AIO_MG_VARS")

stage_key() {  # <dm>
  echo "$1-${pattern/+/_}-N${AIO_NODES}xP${AIO_PPN}-${AIO_MIB_PER_RANK}m-s${AIO_STEPS}"
}
reads_input() { [ "$pattern" = bdcats ] || [ "$pattern" = restart ]; }

# Stage the read input for DM $1 into $2 as its own launch (sync I/O, untimed).
stage_into() {  # <dm> <dir>
  local d=$2
  if [ "$1" != pdc ]; then
    rm -rf "$d"
    "$AIO_COMMON/stripe.sh" "$d" "$(_aio_stripe_count)" "$AIO_STRIPE_SIZE"
  fi
  aio_setup
  local ap=${AIO_ADIOS2_PARAMS:-}   # ADIOS2: write with the writers' parameters, not the reader's
  [ "$1" != adios2 ] || export AIO_ADIOS2_PARAMS=$(_aio_adios2_write_params false)
  aio_launch "$exe" --io "$1" --mode sync --stage --stage-dir "$d" --dir "$d" "${common[@]}"
  [ "$1" != adios2 ] || export AIO_ADIOS2_PARAMS=$ap
  [ "$1" = pdc ] || touch "$d/.staged"
}

# Set STAGE_DIR to the staged input of the current DM, staging it if needed/allowed.
# (Not called in $(...): a launch in a subshell would stop the PDC servers on exit.)
staged_input() {
  if [ "$AIO_DM" = pdc ]; then
    STAGE_DIR=$AIO_DATADIR/stage
    stage_into pdc "$STAGE_DIR" >&2
    # Restart the servers (Noah, Dec 19) so the timed reads are not served from their memory:
    # close_server checkpoints the metadata, the restarted servers find the objects by name.
    AIO_PDC_CLOSE_TAG=staging aio_pdc_restart >&2   # close_server = staging's final write
    return
  fi
  STAGE_DIR=${AIO_STAGE_ROOT:-$AIO_SCRATCH/stage}/$(stage_key "$AIO_DM")
  if [ ! -e "$STAGE_DIR/.staged" ]; then
    if [ "${AIO_STAGE:-auto}" = job ]; then
      echo "run.sh: no staged input in $STAGE_DIR; run the staging job first (AIO_STAGE_ONLY=1)" >&2; exit 4
    fi
    [ "${AIO_STAGE_ONLY:-0}" = 1 ] || echo "run.sh: staging $STAGE_DIR as a step of this job (page cache stays warm)" >&2
    stage_into "$AIO_DM" "$STAGE_DIR" >&2
  fi
}

# ---------------------------------------------------------------- staging job
if [ "${AIO_STAGE_ONLY:-0}" = 1 ]; then
  reads_input || { echo "run.sh: '$AIO_WORKLOAD' reads no staged input"; exit 0; }
  [ "$AIO_DM" != pdc ] || { echo "run.sh: PDC stages inside the run job; nothing to do" >&2; exit 0; }
  staged_input
  exit 0
fi

# ---------------------------------------------------------------- compute sizing
calib=${AIO_CALIB_DIR:-$AIO_OUTDIR/calib}
key="$AIO_MACHINE-$kernel-${pattern/+/_}-N${AIO_NODES}xP${AIO_PPN}-${AIO_MIB_PER_RANK}m-r${AIO_RATIO/:/to}"
# AIO_IO_BASE=<file> (off by default): size the compute from another system's sync I/O time instead of
# HDF5's: the file is that system's I/O-only sync run summary (AIO_KERNEL_FORCE=none, its t_io_step);
# it becomes this key's I/O calibration and pass 1 is skipped. AIO_CALIB_TAG (e.g. bpdc) keeps such keys
# apart from the HDF5-based ones.
key="$key${AIO_CALIB_TAG:+-$AIO_CALIB_TAG}"
if [ -n "${AIO_IO_BASE:-}" ] && [ "$kernel" != none ]; then
  [ -s "$AIO_IO_BASE" ] || { echo "run.sh: AIO_IO_BASE $AIO_IO_BASE is missing or empty" >&2; exit 2; }
  [ -n "${AIO_CALIB_TAG:-}" ] || { echo "run.sh: AIO_IO_BASE needs AIO_CALIB_TAG" >&2; exit 2; }
  mkdir -p "$calib"; [ -s "$calib/$key.io.csv" ] || cp "$AIO_IO_BASE" "$calib/$key.io.csv"
fi
units_file=${AIO_UNITS_FILE:-$calib/$key.units.csv}
is_baseline=0
[ "$AIO_DM" = hdf5 ] && [ "$AIO_MODE" = sync ] && is_baseline=1
sizing=()

# Calibration lock: two jobs that share a calibration key (e.g. the server-node job and the
# compute-only job of the same workload at the same node count) must not size the compute twice,
# or the DMs of one key would run different compute. mkdir is atomic on Lustre. The holder
# releases on exit (its EXIT trap, also on scancel/time limit); a lock whose Slurm job is gone,
# or older than AIO_CALIB_LOCK_STALE seconds, is taken over. After AIO_CALIB_LOCK_WAIT seconds
# of waiting the config calibrates by itself and says so.
calib_lock=
calib_unlock() {
  [ -n "$calib_lock" ] || return 0
  rm -rf "$calib_lock"; calib_lock=
}
calib_lock_stale() {
  local d=$1 owner age
  owner=$(cat "$d/owner" 2>/dev/null) || owner=
  # Configs of one job run one after another, so a lock left by this same job is a dead holder's.
  [ -z "$owner" ] || [ "${owner%% *}" = - ] || [ "${owner%% *}" != "${SLURM_JOB_ID:-${FLUX_JOB_ID:-}}" ] || return 0
  if [ -n "$owner" ] && [ "${owner%% *}" != - ] && command -v squeue >/dev/null 2>&1; then
    [ -n "$(squeue -h -j "${owner%% *}" -o %T 2>/dev/null)" ] || return 0
  fi
  age=$(( $(date +%s) - $(stat -c %Y "$d" 2>/dev/null || date +%s) ))
  [ "$age" -gt "${AIO_CALIB_LOCK_STALE:-7200}" ]
}
calib_lock_acquire() {
  local d=$calib/$key.lock waited=0
  until mkdir "$d" 2>/dev/null; do
    if calib_lock_stale "$d"; then
      echo "run.sh: taking over stale calibration lock $d ($(cat "$d/owner" 2>/dev/null))" >&2
      rm -rf "$d"; continue
    fi
    if [ "$waited" -ge "${AIO_CALIB_LOCK_WAIT:-5400}" ]; then
      echo "run.sh: WARNING calibration lock $d still held after ${waited}s; calibrating without it" >&2
      return 0
    fi
    [ "$waited" -gt 0 ] || echo "run.sh: waiting for another job to calibrate $key ($(cat "$d/owner" 2>/dev/null))" >&2
    sleep 20; waited=$((waited + 20))
  done
  echo "${SLURM_JOB_ID:-${FLUX_JOB_ID:--}} $(hostname) $$ $cfg" > "$d/owner"
  calib_lock=$d
  local prev; prev=$(trap -p EXIT | sed -e "s/^trap -- '//" -e "s/' EXIT\$//")
  # shellcheck disable=SC2064
  trap "calib_unlock; ${prev:-:}" EXIT
}

if [ "$kernel" != none ]; then
  mkdir -p "$calib"
  if [ ! -s "$units_file" ] && [ -z "${AIO_UNITS_FILE:-}" ]; then
    calib_lock_acquire
  fi
  if [ -s "$units_file" ]; then
    calib_unlock   # another job finished the calibration while this one waited
    sizing=(--units-from "$units_file")
  else
    # Pass 1 (and pass 2 unless this is the baseline config) as sync HDF5 launches in a
    # subshell with its own DM environment and data directory.
    if [ ! -s "$calib/$key.io.csv" ] || [ "$is_baseline" = 0 ]; then
      (
        export AIO_DM=hdf5 AIO_MODE=sync AIO_CONFIG_ID=$cfg-calib AIO_DATADIR=$AIO_DATADIR-calib
        export AIO_PLACEMENT=shared
        unset HDF5_VOL_CONNECTOR AIO_ADIOS2_PARAMS; _AIO_SETUP_DONE=; AIO_PDC_PID=
        rd=()
        if reads_input; then staged_input; rd=(--stage-dir "$STAGE_DIR"); fi
        if [ ! -s "$calib/$key.io.csv" ]; then
          ! reads_input || aio_drop_cache "$STAGE_DIR"
          rm -f "$calib/$key.io.csv.tmp"
          aio_launch "$exe" --io hdf5 --mode sync --kernel none --dir "$AIO_DATADIR" "${rd[@]}" \
            "${common[@]}" --config "$key-io" --csv "$calib/$key.io.csv.tmp"
          mv "$calib/$key.io.csv.tmp" "$calib/$key.io.csv"
        fi
        if [ "$is_baseline" = 0 ]; then
          ! reads_input || aio_drop_cache "$STAGE_DIR"
          rm -f "$calib/$key.units.csv.tmp"
          aio_launch "$exe" --io hdf5 --mode sync --kernel "$kernel" --dir "$AIO_DATADIR" "${rd[@]}" \
            "${common[@]}" --ratio "$AIO_RATIO" --io-from "$calib/$key.io.csv" --config "$key-units" \
            --csv "$calib/$key.units.csv.tmp" --steps-csv "$calib/$key.units.steps.csv"
          mv "$calib/$key.units.csv.tmp" "$units_file"
        fi
      )
    fi
    if [ "$is_baseline" = 1 ]; then
      # Keeps the lock until its timed run has written the units file (below).
      sizing=(--ratio "$AIO_RATIO" --io-from "$calib/$key.io.csv")
    else
      calib_unlock
      sizing=(--units-from "$units_file")
    fi
  fi
fi

# ---------------------------------------------------------------- VPIC-IO, then BD-CATS-IO
if [ "$then_bdcats" = 1 ]; then
  VDIR=$AIO_DATADIR/vpic
  [ "$AIO_DM" = pdc ] || { rm -rf "$VDIR"; "$AIO_COMMON/stripe.sh" "$VDIR" "$(_aio_stripe_count)" "$AIO_STRIPE_SIZE"; }
  nofs=(); [ "${AIO_NO_FSYNC:-0}" = 1 ] && nofs=(--no-fsync)
  rk() { [ "${AIO_RANKS_CSV:-1}" = 0 ] || echo "--ranks-csv $AIO_OUTDIR/$1.ranks.csv"; }
  for x in W R; do rm -f "$AIO_OUTDIR/$cfg-$x.csv" "$AIO_OUTDIR/$cfg-$x.steps.csv" "$AIO_OUTDIR/$cfg-$x.ranks.csv"; done
  # 1) VPIC-IO alone (its own result)
  # shellcheck disable=SC2046
  aio_launch "$exe" --io "$AIO_DM" --mode "$AIO_MODE" --kernel none --dir "$VDIR" \
    --pattern vpic --mb "$AIO_MIB_PER_RANK" --steps "$AIO_STEPS" --workload "VPIC-IO" --tag "$AIO_PLACEMENT" \
    "${nofs[@]}" --config "$cfg-W" --csv "$AIO_OUTDIR/$cfg-W.csv" \
    --steps-csv "$AIO_OUTDIR/$cfg-W.steps.csv" $(rk "$cfg-W")
  # 2) BD-CATS-IO, a new application, reads what VPIC-IO wrote: new PDC servers (close_server is
  #    VPIC-IO's final write, tag "vpic"), page cache dropped
  if [ "$AIO_DM" = pdc ]; then AIO_PDC_CLOSE_TAG=vpic aio_pdc_restart >&2; aio_drop_cache "$AIO_DATADIR"
  else aio_drop_cache "$VDIR"; fi
  export AIO_DIRECTION=read
  # shellcheck disable=SC2046
  aio_launch "$exe" --io "$AIO_DM" --mode "$AIO_MODE" --kernel none --dir "$VDIR" --stage-dir "$VDIR" \
    --pattern bdcats --mb "$AIO_MIB_PER_RANK" --steps "$AIO_STEPS" --workload "BD-CATS-IO" --tag "$AIO_PLACEMENT" \
    --config "$cfg-R" --csv "$AIO_OUTDIR/$cfg-R.csv" --steps-csv "$AIO_OUTDIR/$cfg-R.steps.csv" $(rk "$cfg-R")
  exit 0
fi

# ---------------------------------------------------------------- timed run
args=(--io "$AIO_DM" --mode "$AIO_MODE" --kernel "$kernel" --dir "$AIO_DATADIR" "${common[@]}"
      "${sizing[@]}" --config "$cfg" --csv "$AIO_OUTDIR/$cfg.csv" --steps-csv "$AIO_OUTDIR/$cfg.steps.csv")
if reads_input; then
  staged_input; args+=(--stage-dir "$STAGE_DIR")
  if [ "$AIO_DM" = pdc ]; then aio_drop_cache "$AIO_DATADIR"; else aio_drop_cache "$STAGE_DIR"; fi
fi
[ "${AIO_RANKS_CSV:-1}" = 0 ] || args+=(--ranks-csv "$AIO_OUTDIR/$cfg.ranks.csv")
rm -f "$AIO_OUTDIR/$cfg.csv" "$AIO_OUTDIR/$cfg.steps.csv" "$AIO_OUTDIR/$cfg.ranks.csv"
aio_launch "$exe" "${args[@]}"
# The sync HDF5 run sized its compute itself: it is pass 2 for every other DM / mode.
if [ "$is_baseline" = 1 ] && [ "$kernel" != none ] && [ ! -s "$units_file" ]; then
  cp "$AIO_OUTDIR/$cfg.csv" "$units_file.tmp" && mv "$units_file.tmp" "$units_file"
fi
calib_unlock
