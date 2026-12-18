#!/usr/bin/env bash
# Nyx weak-scaling HDF5 plotfile run (matrix row "Nyx"): one configuration, per bench/DESIGN.md.
#   AIO_DM=hdf5 (only)  AIO_MODE=sync|async  AIO_NODES  AIO_PPN(=4)  AIO_STEPS (outputs, 15)
#   AIO_MIB_PER_RANK (1024)  AIO_RATIO  AIO_CONFIG_ID  AIO_OUTDIR  AIO_DATADIR
# Optional: AIO_APP_STEPS_PER_OUTPUT=N|auto (default 2, CONFIRM), AIO_APP_CALIB=<summary csv>,
#           AIO_APP_ALONE=1, AIO_HDF5_ALIGNMENT (-> HDF5_ALIGNMENT_SIZE read by AMReX)
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export AIO_ROOT=${AIO_ROOT:-$(cd "$HERE/../../.." && pwd)}
[ "${AIO_MACHINE:-}" = perlmutter ] && export AIO_NODE_TYPE=${AIO_NODE_TYPE:-gpu}
_IN_PPN=${AIO_PPN:-}; _IN_STEPS=${AIO_STEPS:-}; _IN_MIB=${AIO_MIB_PER_RANK:-}
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/common/launch.sh"            # defaults.sh + machine file + aio_launch
export AIO_PPN=${_IN_PPN:-4} AIO_STEPS=${_IN_STEPS:-15} AIO_MIB_PER_RANK=${_IN_MIB:-1024}
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/apps/app_versions.sh"
AIO_APPS_PREFIX=${AIO_APPS_PREFIX:-$AIO_PREFIX/apps}
# shellcheck source=/dev/null
source "$AIO_APPS_PREFIX/nyx-$NYX_VERSION/env.sh"     # NYX_EXE

DM=$AIO_DM; MODE=$AIO_MODE
[ "$DM" = hdf5 ] || { echo "Nyx: AIO_DM=$DM not supported (hdf5 only)" >&2; exit 2; }
[ "$AIO_DIRECTION" = write ] || { echo "Nyx: write-only workload" >&2; exit 2; }
NODES=$AIO_NODES; PPN=$AIO_PPN; OUTPUTS=$AIO_STEPS; MIB=$AIO_MIB_PER_RANK
GPU=1; [ "${AIO_GPU_RUNTIME:-none}" = none ] && GPU=0
CFG=$AIO_CONFIG_ID
RUN=$AIO_OUTDIR/$CFG.nyx

# aio_setup: creates + stripes AIO_DATADIR; DM env (MPI-IO hints; async: HDF5_VOL_CONNECTOR,
# HDF5_PLUGIN_PATH, HDF5_ASYNC_EXE_DCLOSE; sync: connector unset -> native VOL, and the same
# binary's H5*_async calls complete immediately)
aio_setup
# HDF5_PLUGIN_PATH=$AIO_PREFIX/lib (from aio_setup) makes HDF5 dlopen every .so in that dir while
# searching for the connector; with the full deps tree one of them segfaulted in libkrb5 init
# (local, deps-local).  Point it at a dir holding only the async VOL.
if [ -n "${HDF5_VOL_CONNECTOR:-}" ] && [ -z "${AIO_KEEP_PLUGIN_PATH:-}" ]; then
  _plug=$RUN/h5plugins
  mkdir -p "$_plug" && ln -sf "${HDF5_PLUGIN_PATH%%:*}/libh5async.so" "$_plug/libh5async.so"
  export HDF5_PLUGIN_PATH=$_plug
fi
mkdir -p "$RUN"
export AMREX_HDF5_AIO_TIMING=1                       # amrex aio patch: AIO_HDF5_PLOTFILE lines
[ -n "${AIO_HDF5_ALIGNMENT:-}" ] && export HDF5_ALIGNMENT_SIZE=$AIO_HDF5_ALIGNMENT
if [ "$MODE" = async ]; then
  # AMReX frees its buffers right after H5Dwrite_async: vol-async must copy them
  # (ENABLE_WRITE_MEMCPY); if the copy exceeds this budget the write silently becomes synchronous.
  export HDF5_ASYNC_MAX_MEM_MB=${HDF5_ASYNC_MAX_MEM_MB:-$(( ${MIB%.*} * 2 + 1024 ))}
  export ABT_THREAD_STACKSIZE=${ABT_THREAD_STACKSIZE:-100000}
  # Do NOT set HDF5_ASYNC_DISABLE_IMPLICIT_NON_DSET_RW=1 here: with AMReX's plotfile writer it
  # produced files with no datasets (4984 B, silently) locally.  The implicit path costs a fixed
  # ~0.5 s/plotfile locally (vol-async polling on blocking non-dset ops), amortised at 1 GiB/rank.
  export HDF5_ASYNC_DISABLE_IMPLICIT_NON_DSET_RW=0
fi
case "$AIO_MACHINE" in
  perlmutter|tuolumne)
    export MPICH_OFI_NIC_POLICY=${MPICH_OFI_NIC_POLICY:-GPU}
    export MPICH_GPU_SUPPORT_ENABLED=${MPICH_GPU_SUPPORT_ENABLED:-1}
    export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1}
    ;;
  *) export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1} ;;
esac

run_one() {  # dir noio(0|1) [alone-csv]
  local dir=$1 noio=$2 alone=${3:-} gen=() rc=0
  mkdir -p "$dir"
  [ "$noio" = 1 ] && gen+=(--noio)
  python3 "$HERE/gen_inputs.py" --out "$dir" --datadir "$AIO_DATADIR" \
    --nodes "$NODES" --ppn "$PPN" --mib-per-rank "$MIB" --outputs "$OUTPUTS" \
    --steps-per-output "${AIO_APP_STEPS_PER_OUTPUT:-auto}" --ratio "${AIO_RATIO:-2:1}" \
    --calib "${AIO_APP_CALIB:-}" --mode "$MODE" --machine "$AIO_MACHINE" --gpu "$GPU" \
    "${gen[@]}" > /dev/null
  env | grep -E '^(AMREX_|HDF5_|ABT_|MPICH_|OMP_|AIO_)' | sort > "$dir/env.txt"
  ( cd "$dir" && aio_launch "$NYX_EXE" inputs ) > "$dir/stdout.txt" 2> "$dir/stderr.txt" || rc=$?
  # AIO_HDF5_FINAL_WAIT lines go to stderr (printed by every rank at amrex::Finalize)
  grep -h "AIO_HDF5_FINAL_WAIT" "$dir/stderr.txt" >> "$dir/stdout.txt" 2>/dev/null || true
  du -sb "$AIO_DATADIR" > "$dir/written_bytes.txt" 2>/dev/null || true
  local pargs=(nyx --log "$dir/stdout.txt" --meta "$dir/meta.json" --config "$CFG"
               --outdir "$AIO_OUTDIR" --mode "$MODE" --dm hdf5)
  [ "$noio" = 1 ] && pargs+=(--noio)
  [ -n "$alone" ] && pargs+=(--alone "$alone")
  python3 "$HERE/../common_tinyprofiler.py" "${pargs[@]}" || { [ "$rc" = 0 ] && rc=1; }
  return $rc
}

RC=0
ALONE=""
if [ "${AIO_APP_ALONE:-0}" = 1 ]; then
  run_one "$RUN/alone" 1 || RC=$?
  ALONE=$AIO_OUTDIR/$CFG.alone.steps.csv
fi
run_one "$RUN" 0 "$ALONE" || RC=$?
[ "$RC" = 0 ] || echo "Nyx $CFG: exit code $RC (see $RUN/stderr.txt)" >&2
exit "$RC"
