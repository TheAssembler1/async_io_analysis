#!/usr/bin/env bash
# WarpX weak-scaling I/O run (matrix row "WarpX"): one configuration, per bench/DESIGN.md.
#   AIO_DM=hdf5|adios2  AIO_MODE=sync|async  AIO_NODES  AIO_PPN(=4, one rank per GPU/APU)
#   AIO_STEPS (= number of outputs, 15)  AIO_MIB_PER_RANK (2048)  AIO_RATIO (compute:I/O)
#   AIO_CONFIG_ID  AIO_OUTDIR  AIO_DATADIR  (+ AIO_MACHINE, AIO_ROOT, AIO_PREFIX)
# App-specific knobs (all optional):
#   AIO_APP_STEPS_PER_OUTPUT=N|auto  compute steps between outputs (auto: from AIO_APP_CALIB,
#                                    the sync-HDF5 baseline <config>.csv; else 10, CONFIRM)
#   AIO_APP_CALIB=<summary csv>      AIO_APP_ALONE=1 (extra output-disabled run -> compute_alone)
#   AIO_HDF5_COLLECTIVE=1|0          collective (default) or independent H5Dwrite
#   AIO_HDF5_ALIGNMENT=<bytes>       OPENPMD_HDF5_ALIGNMENT (H5Pset_alignment), CONFIRM vs I-O Config
# Output: $AIO_OUTDIR/$AIO_CONFIG_ID.csv, .steps.csv; run dir $AIO_OUTDIR/$AIO_CONFIG_ID.warpx/
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export AIO_ROOT=${AIO_ROOT:-$(cd "$HERE/../../.." && pwd)}
[ "${AIO_MACHINE:-}" = perlmutter ] && export AIO_NODE_TYPE=${AIO_NODE_TYPE:-gpu}
# app defaults win over bench/common/defaults.sh (which assumes 32 CPU ranks/node)
_IN_PPN=${AIO_PPN:-}; _IN_STEPS=${AIO_STEPS:-}; _IN_MIB=${AIO_MIB_PER_RANK:-}
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/common/launch.sh"            # defaults.sh + machine file + aio_launch
export AIO_PPN=${_IN_PPN:-4} AIO_STEPS=${_IN_STEPS:-15} AIO_MIB_PER_RANK=${_IN_MIB:-2048}
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/apps/app_versions.sh"
AIO_APPS_PREFIX=${AIO_APPS_PREFIX:-$AIO_PREFIX/apps}
# shellcheck source=/dev/null
source "$AIO_APPS_PREFIX/warpx-$WARPX_VERSION/env.sh"   # WARPX_EXE, LD_LIBRARY_PATH

DM=$AIO_DM; MODE=$AIO_MODE
case "$DM" in hdf5|adios2) ;; *) echo "WarpX: AIO_DM=$DM not supported (hdf5|adios2)" >&2; exit 2 ;; esac
[ "$AIO_DIRECTION" = write ] || { echo "WarpX: write-only workload" >&2; exit 2; }
NODES=$AIO_NODES; PPN=$AIO_PPN; OUTPUTS=$AIO_STEPS; MIB=$AIO_MIB_PER_RANK
GPU=1; [ "${AIO_GPU_RUNTIME:-none}" = none ] && GPU=0
CFG=$AIO_CONFIG_ID
RUN=$AIO_OUTDIR/$CFG.warpx

# ------------------------------------------------------------------ data-manager environment
# aio_setup (bench/common/launch.sh): creates + stripes AIO_DATADIR, exports the fixed DM
# environment (MPI-IO hints, async VOL connector + HDF5_ASYNC_EXE_DCLOSE, AIO_ADIOS2_PARAMS)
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
export OPENPMD_HDF5_ASYNC=0 OPENPMD_ADIOS2_ASYNC_WRITE=0
# collective H5Dwrite (matches the romio_cb_write hints and AMReX's plotfile writer); openPMD's
# default is independent. CONFIRM against the I-O Config sheet.
[ "${AIO_HDF5_COLLECTIVE:-1}" = 1 ] && export OPENPMD_HDF5_INDEPENDENT=OFF
# openPMD HDF5 default chunks=auto: 4 MiB chunks, partially filled -> file 2.5x the data locally
# (8 MiB/rank). Contiguous layout like AMReX/Nyx; AIO_WARPX_H5_CHUNKS=auto restores. CONFIRM at 2 GiB/rank.
export OPENPMD_HDF5_CHUNKS=${AIO_WARPX_H5_CHUNKS:-none}
[ -n "${AIO_HDF5_ALIGNMENT:-}" ] && export OPENPMD_HDF5_ALIGNMENT=$AIO_HDF5_ALIGNMENT
if [ "$DM" = hdf5 ] && [ "$MODE" = async ]; then
  # connector (HDF5_VOL_CONNECTOR/HDF5_PLUGIN_PATH) comes from aio_setup.
  # openPMD-api aio patch: H5Dwrite_async/H5Dclose_async/H5Fclose_async at file close, event-set
  # wait when the Series is destroyed (= next output). Without it every H5Dwrite blocks
  # (implicit mode: vol-async runs H5Dwrite with req == NULL synchronously).
  export OPENPMD_HDF5_ASYNC=1
  # openPMD issues many small metadata ops (attributes, H5Lexists/H5Aexists): run them
  # synchronously, only dataset I/O asynchronously (measured locally: flush 2.1 s -> 0.3 s)
  export HDF5_ASYNC_DISABLE_IMPLICIT_NON_DSET_RW=${HDF5_ASYNC_DISABLE_IMPLICIT_NON_DSET_RW:-1}
  # NOT HDF5_ASYNC_EXE_FCLOSE=1: with openPMD's blocking metadata calls it deadlocked locally
  # (EXE_DCLOSE from the I-O Config sheet was tested OK with the patch)
  # vol-async copies write buffers (ENABLE_WRITE_MEMCPY); budget per process > one output
  export HDF5_ASYNC_MAX_MEM_MB=${HDF5_ASYNC_MAX_MEM_MB:-$(( ${MIB%.*} * 2 + 1024 ))}
  export ABT_THREAD_STACKSIZE=${ABT_THREAD_STACKSIZE:-100000}   # vol-async known issue
fi
ADIOS2_PARAMS=""
if [ "$DM" = adios2 ]; then
  # AIO_ADIOS2_PARAMS (I-O Config sheet, from aio_setup) -> engine parameters, except AsyncWrite:
  # openPMD-api only switches its flush target to "buffer" when AsyncWrite comes from
  # OPENPMD_ADIOS2_ASYNC_WRITE=1 (sets "On" == Guided); as an engine parameter openPMD would
  # keep flushing to disk (PerformDataWrite) inside the step.
  IFS=';' read -r -a _kv <<< "${AIO_ADIOS2_PARAMS:-}"
  for kv in "${_kv[@]}"; do
    [ -n "$kv" ] || continue
    case "${kv%%=*}" in
      AsyncWrite) case "${kv#*=}" in false|False|Off|off|Sync|sync|0) ;; *) export OPENPMD_ADIOS2_ASYNC_WRITE=1 ;; esac ;;
      *) ADIOS2_PARAMS+="${ADIOS2_PARAMS:+;}$kv" ;;
    esac
  done
  [ "$MODE" = async ] && export OPENPMD_ADIOS2_ASYNC_WRITE=1
  [ "$MODE" = sync ] && export OPENPMD_ADIOS2_ASYNC_WRITE=0
fi
export OPENPMD_ADIOS2_HAVE_PROFILING=1      # BP5 profiling.json (DC_WaitOnAsync*, ES_*)
case "$AIO_MACHINE" in
  perlmutter|tuolumne)
    export MPICH_OFI_NIC_POLICY=${MPICH_OFI_NIC_POLICY:-GPU}      # WarpX job scripts
    export MPICH_GPU_SUPPORT_ENABLED=${MPICH_GPU_SUPPORT_ENABLED:-1}
    export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1}                  # GPU build, no OpenMP
    ;;
  *) export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1} ;;
esac

# ------------------------------------------------------------------ one launch
run_one() {  # dir noio(0|1) [alone-csv]
  local dir=$1 noio=$2 alone=${3:-} gen=() rc=0
  mkdir -p "$dir"
  [ "$noio" = 1 ] && gen+=(--noio)
  [ -n "$ADIOS2_PARAMS" ] && gen+=(--adios2-params "$ADIOS2_PARAMS")
  python3 "$HERE/gen_inputs.py" --out "$dir" --datadir "$AIO_DATADIR" \
    --nodes "$NODES" --ppn "$PPN" --mib-per-rank "$MIB" --outputs "$OUTPUTS" \
    --steps-per-output "${AIO_APP_STEPS_PER_OUTPUT:-auto}" --ratio "${AIO_RATIO:-2:1}" \
    --calib "${AIO_APP_CALIB:-}" --dm "$DM" --mode "$MODE" --machine "$AIO_MACHINE" \
    --gpu "$GPU" "${gen[@]}" > /dev/null
  env | grep -E '^(OPENPMD_|HDF5_|ABT_|MPICH_|OMP_|AIO_)' | sort > "$dir/env.txt"
  ( cd "$dir" && aio_launch "$WARPX_EXE" inputs ) > "$dir/stdout.txt" 2> "$dir/stderr.txt" || rc=$?
  [ -d "$AIO_DATADIR/diags" ] && du -sb "$AIO_DATADIR/diags" > "$dir/written_bytes.txt" 2>/dev/null || true
  local pargs=(warpx --log "$dir/stdout.txt" --meta "$dir/meta.json" --config "$CFG"
               --outdir "$AIO_OUTDIR" --mode "$MODE" --dm "$DM")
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
[ "$RC" = 0 ] || echo "WarpX $CFG: exit code $RC (see $RUN/stderr.txt)" >&2
exit "$RC"
