#!/usr/bin/env bash
# RetinaNet (MLPerf Storage v3.0 training) on HDF5: ~315 KiB samples packed 256 per file,
# shuffled single-sample hyperslab reads, batch 24 per rank (small-I/O / IOPS-bound case).
ML_WORKLOAD=retinanet
# shellcheck source=../common.sh
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
ACC=$AIO_ML_ACCEL; [ "$ACC" = smoke ] && ACC=a100
WL=retinanet_hdf5_$ACC
BATCH=24 SPF=256
NFILES=$(( (RANKS * BATCH * AIO_STEPS + SPF - 1) / SPF ))
DATA=$(ml_dataset_dir retinanet_hdf5)
PHASE=${AIO_ML_PHASE:-all}
[ "$PHASE" = run ] || ml_datagen "$WL" "$DATA" "$NFILES"
[ "$PHASE" = datagen ] && exit 0
[ "$AIO_DIRECTION" = read ] || { echo "retinanet: AIO_DIRECTION must be read" >&2; exit 2; }
ARGS=("++workload.dataset.data_folder=$DATA" "++workload.dataset.num_files_train=$NFILES"
      "++workload.train.epochs=1" "++workload.train.total_training_steps=$AIO_STEPS")
ARGS+=($(ml_compute_override))
ml_run "$WL" "${ARGS[@]}"
