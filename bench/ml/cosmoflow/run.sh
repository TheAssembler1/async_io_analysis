#!/usr/bin/env bash
# CosmoFlow (MLPerf Storage v2.0 training) on HDF5: ~2.7 MiB single-sample files, batch 1 per
# rank, emulated A100/MI300A compute (5.51 ms / 3.50 ms); AIO_MODE=async prefetches through vol-async.
#   AIO_DIRECTION=read   training reads only (the only mode; matrix rows are read-only)
# Per-rank read per step = 1 x ~2.7 MiB (fixed by the workload; AIO_MIB_PER_RANK is ignored,
# set AIO_ML_RECORD_BYTES to shrink samples). Dataset: RANKS*AIO_STEPS files (one epoch).
ML_WORKLOAD=cosmoflow
# The matrix labels these rows "Write", but the workload only reads (before common.sh: it picks the DM settings).
if [ "${AIO_DIRECTION:-read}" = write ]; then
  echo "cosmoflow: running the training reads (AIO_DIRECTION=write requested, but the workload is read-only)" >&2
fi
export AIO_DIRECTION=read
# shellcheck source=../common.sh
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
WL=cosmoflow_hdf5_$AIO_ML_ACCEL; [ "$AIO_ML_ACCEL" = smoke ] && WL=cosmoflow_hdf5_a100  # samples are already small
BATCH=1
NFILES=$(( RANKS * BATCH * AIO_STEPS ))
REC=()
TAG=cosmoflow_hdf5
if [ -n "${AIO_ML_RECORD_BYTES:-}" ]; then
  REC=("++workload.dataset.record_length_bytes=$AIO_ML_RECORD_BYTES"
       "++workload.dataset.record_length_bytes_stdev=$(( AIO_ML_RECORD_BYTES * 466 / 1000 ))")
  TAG+=_$AIO_ML_RECORD_BYTES
fi
DATA=$(ml_dataset_dir "$TAG")
PHASE=${AIO_ML_PHASE:-all}
[ "$PHASE" = run ] || ml_datagen "$WL" "$DATA" "$NFILES" "${REC[@]}"
[ "$PHASE" = datagen ] && exit 0
ARGS=("++workload.dataset.data_folder=$DATA" "++workload.dataset.num_files_train=$NFILES"
      "++workload.train.epochs=1" "++workload.train.total_training_steps=$AIO_STEPS" "${REC[@]}")
ARGS+=($(ml_compute_override))
case $AIO_DIRECTION in
  read) ;;
  *) echo "cosmoflow: AIO_DIRECTION=$AIO_DIRECTION not supported (read only)" >&2; exit 2 ;;
esac
aio_drop_cache "$DATA"
ml_run "$WL" "${ARGS[@]}"
