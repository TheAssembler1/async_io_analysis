#!/usr/bin/env bash
# Llama 3 checkpointing (MLPerf Storage v2/v3) through HDF5, with emulated training compute
# between checkpoints so async writes overlap compute.
#   AIO_ML_MODEL=8b|70b|405b   (MLPerf CLOSED process counts 8 / 64 / 512 = 2 / 16 / 128 nodes x 4;
#                               other rank counts strong-scale the same checkpoint;
#                               70b needs >= 32 ranks, 405b a multiple of 256, for host memory)
#   AIO_STEPS                  number of checkpoints written (each one "step")
#   AIO_DIRECTION=write        writes only; read|mixed = write AIO_STEPS then restart-read AIO_STEPS
#   compute between checkpoints: AIO_ML_COMPUTE_S, else AIO_RATIO (c:i) x AIO_ML_BASE_IO_S
#   (the sync-HDF5 baseline checkpoint time for this model/scale), else 30 s.
ML_WORKLOAD=llama3_ckpt
# shellcheck source=../common.sh
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
MODEL=${AIO_ML_MODEL:-8b}
WL=llama3_${MODEL}_hdf5; [ "$AIO_ML_ACCEL" = smoke ] && WL=llama3_smoke_hdf5
if [ -n "${AIO_ML_COMPUTE_S:-}" ]; then C=$AIO_ML_COMPUTE_S
elif [ -n "${AIO_ML_BASE_IO_S:-}" ]; then C=$(awk -v r="$AIO_RATIO" -v b="$AIO_ML_BASE_IO_S" 'BEGIN{split(r,a,":"); printf "%.3f", a[1]/a[2]*b}')
elif [ "$AIO_ML_ACCEL" = smoke ]; then C=0.2
else C=30; fi
export AIO_ML_COMPUTE_ALONE_S=$C
NR=0; [ "$AIO_DIRECTION" = write ] || NR=$AIO_STEPS
ml_run "$WL" "++workload.checkpoint.checkpoint_folder=$AIO_DATADIR/checkpoints" \
  "++workload.checkpoint.time_between_checkpoints=$C" \
  "++workload.checkpoint.num_checkpoints_write=$AIO_STEPS" "++workload.checkpoint.num_checkpoints_read=$NR"
