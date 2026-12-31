# Shared by bench/ml/*/run.sh. Source after setting ML_WORKLOAD.
# Contract: bench/DESIGN.md (AIO_* env). ML-specific knobs (all optional):
#   AIO_ML_VENV          venv from bench/ml/install.sh            (default $AIO_PREFIX/venv-ml)
#   AIO_ML_ACCEL         a100|mi300a|smoke compute emulation      (default from AIO_MACHINE)
#   AIO_ML_COMPUTE       sleep|spin|gpu emulated-compute backend  (default sleep; gpu = bench/gpu pairing)
#   AIO_ML_GPU_KERNEL_LIB  shared lib with aio_gpu_compute(double) (AIO_ML_COMPUTE=gpu)
#   AIO_ML_COMPUTE_S     override compute seconds per step / per checkpoint interval
#   AIO_ML_DATASET_DIR   persistent training dataset (generated once, reused; 'datadir' = per-run)
#   AIO_ML_PREFETCH      async reader: samples in flight per rank   (default = batch size)
#   AIO_ML_PHASE         all|datagen|run                            (default all)
set -euo pipefail
ML_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
AIO_ROOT=${AIO_ROOT:-$(cd "$ML_DIR/../.." && pwd)}
export AIO_ROOT

# 4 ranks per node, one per GPU (Perlmutter A100) / APU (Tuolumne MI300A)
export AIO_PPN=${AIO_PPN:-4}
# vol-async: execute as soon as issued. HDF5_ASYNC_EXE_DCLOSE=1 (sheet default for the
# h5bench kernels) postpones execution to H5Dclose, which our reader/checkpointer issue only
# after the wait (vol-async v1.9 crashes on *_close_async with several files in flight), so it
# would remove all overlap (smoke test: read wait 2-3x higher with it on).
export AIO_HDF5_EXE_DCLOSE=${AIO_ML_EXE_DCLOSE:-0}
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/common/launch.sh"

case $AIO_DM in
  hdf5) ;;
  pdc)    echo "bench/ml: AIO_DM=pdc reader/checkpoint port is a stub (see bench/ml/pdc/PDC_PORT.md)" >&2; exit 3 ;;
  *)      echo "bench/ml: AIO_DM=$AIO_DM not supported for ML workloads (hdf5, pdc planned)" >&2; exit 3 ;;
esac

PYV=${AIO_ML_VENV:-$AIO_PREFIX/venv-ml}/bin/python
[ -x "$PYV" ] || { echo "bench/ml: no venv at ${PYV%/bin/python}; run bench/ml/install.sh" >&2; exit 2; }
if [ -z "${AIO_ML_ACCEL:-}" ]; then
  case $AIO_MACHINE in perlmutter) AIO_ML_ACCEL=a100 ;; tuolumne) AIO_ML_ACCEL=mi300a ;; *) AIO_ML_ACCEL=smoke ;; esac
fi
export AIO_ML_ACCEL AIO_ML_WORKLOAD=$ML_WORKLOAD
export PYTHONPATH=$ML_DIR${PYTHONPATH:+:$PYTHONPATH}
export AIO_ML_COMPUTE=${AIO_ML_COMPUTE:-sleep}
RANKS=$(( AIO_NODES * AIO_PPN ))
DLIO_OUT=$AIO_OUTDIR/dlio/$AIO_CONFIG_ID

# Hydra/DLIO overrides common to every launch
ml_common_args() {
  echo "--config-dir $ML_DIR/configs hydra.run.dir=$DLIO_OUT/hydra ++workload.output.folder=$DLIO_OUT"
}

# ml_run <workload-yaml> [hydra overrides...]
ml_run() {
  local wl=$1; shift
  mkdir -p "$DLIO_OUT"
  # shellcheck disable=SC2046
  aio_launch "$PYV" "$ML_DIR/aio_dlio.py" $(ml_common_args) "workload=$wl" "$@"
}

# ml_datagen <workload-yaml> <data_folder> <num_files> [overrides...]
# Generates with DLIO's own HDF5 generator (h5py, synchronous, no VOL) unless the folder already
# holds >= num_files files (marker .aio_ml_files). Runs use the first num_files files.
ml_datagen() {
  local wl=$1 dir=$2 n=$3; shift 3
  local have=0; [ -f "$dir/.aio_ml_files" ] && have=$(cat "$dir/.aio_ml_files")
  if [ "$have" -ge "$n" ]; then echo "bench/ml: reusing $dir ($have files)"; return 0; fi
  mkdir -p "$dir"
  "$AIO_COMMON/stripe.sh" "$dir" 1 "$AIO_STRIPE_SIZE" || true   # file per sample: 1 stripe
  # shellcheck disable=SC2046
  aio_launch env -u HDF5_VOL_CONNECTOR AIO_MODE=sync "$PYV" "$ML_DIR/aio_dlio.py" $(ml_common_args) \
    "workload=$wl" ++workload.workflow.generate_data=True ++workload.workflow.train=False \
    ++workload.workflow.checkpoint=False "++workload.dataset.data_folder=$dir" \
    "++workload.dataset.num_files_train=$n" "$@"
  echo "$n" > "$dir/.aio_ml_files"
}

ml_dataset_dir() {  # <tag>
  local d=${AIO_ML_DATASET_DIR:-$AIO_SCRATCH/ml_data/$1}
  [ "$d" = datadir ] && d=$AIO_DATADIR/dataset
  echo "$d"
}

# compute seconds: explicit override, else the yaml value (MLPerf emulation for the accelerator)
ml_compute_override() {
  if [ -n "${AIO_ML_COMPUTE_S:-}" ]; then echo "++workload.train.computation_time=$AIO_ML_COMPUTE_S"; fi
}

# Create/stripe AIO_DATADIR and export the DM env once, before any dataset path under it is used
aio_setup
