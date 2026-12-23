#!/usr/bin/env bash
# UNet3D (MLPerf Storage v2/v3 training) on HDF5: large-sample (~140 MiB) shuffled reads,
# batch 7 per rank, emulated A100/MI300A compute; AIO_MODE=async prefetches through vol-async.
#   AIO_DIRECTION=read   training reads only (default)
#   AIO_DIRECTION=mixed  + 500 MB model checkpoint every AIO_ML_CKPT_EVERY (10) steps
# Per-rank read per step = 7 x ~140 MiB (fixed by the workload; AIO_MIB_PER_RANK is ignored,
# set AIO_ML_RECORD_BYTES to shrink samples). Dataset: RANKS*7*AIO_STEPS files (one epoch).
ML_WORKLOAD=unet3d
# shellcheck source=../common.sh
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
WL=unet3d_hdf5_$AIO_ML_ACCEL
BATCH=7
NFILES=$(( RANKS * BATCH * AIO_STEPS ))
REC=()
TAG=unet3d_hdf5; [ "$AIO_ML_ACCEL" = smoke ] && TAG=unet3d_smoke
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
  mixed) ARGS+=(++workload.workflow.checkpoint=True "++workload.checkpoint.checkpoint_folder=$AIO_DATADIR/checkpoints"
                "++workload.checkpoint.steps_between_checkpoints=${AIO_ML_CKPT_EVERY:-10}") ;;
  *) echo "unet3d: AIO_DIRECTION=$AIO_DIRECTION not meaningful (read|mixed)" >&2; exit 2 ;;
esac
ml_run "$WL" "${ARGS[@]}"
