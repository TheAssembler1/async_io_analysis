#!/usr/bin/env bash
# GPU checkpoint copy test (bench/gpu/gpu_ckpt): training steps (cuBLAS DGEMM + an H2D batch copy from
# pinned host memory + barrier) with one large model checkpoint per window, HDF5 or PDC, sync or async.
#
#   AIO_MACHINE=perlmutter AIO_DM=hdf5 AIO_MODE=sync AIO_NODES=2 AIO_PPN=4 bench/gpu/ckpt_run.sh
#
# Environment: the bench/DESIGN.md contract (AIO_DM, AIO_MODE, AIO_PLACEMENT, AIO_NODES, AIO_PPN,
# AIO_CONFIG_ID, AIO_OUTDIR, ...) plus
#   AIO_GCK_CKPT_MIB    checkpoint MiB per rank (default 12517: Llama 3 8B, ~105 GB over 8 ranks)
#   AIO_GCK_BATCH_MIB   H2D batch MiB per step (default 280: 2 x 140 MiB unet3d samples)
#   AIO_GCK_STEP_S      DGEMM seconds per step when calibrating (default 0.1)
#   AIO_GCK_TAIL        no-checkpoint steps after each window (default 100)
#   AIO_GCK_NCKPT       checkpoints (windows) per run (default 2)
#   AIO_GCK_PARAMS      params file (units, window K, checkpoint time alone): read if it exists,
#                       otherwise the run (must be sync) sizes K from one untimed checkpoint and writes it
#   AIO_NO_FSYNC=1      non-durable checkpoints
# Output: $AIO_OUTDIR/$AIO_CONFIG_ID.csv (summary), .copies.csv (one row per step and rank),
#         .ckpt.csv (one row per checkpoint and rank), plus the usual launch.sh files (sampler, env).
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export AIO_ROOT=${AIO_ROOT:-$(cd "$here/../.." && pwd)}
export AIO_MACHINE=${AIO_MACHINE:-local}
[ "$AIO_MACHINE" = perlmutter ] && export AIO_NODE_TYPE=gpu
export AIO_PPN=${AIO_PPN:-4}
export AIO_DIRECTION=write
export AIO_HDF5_EXE_DCLOSE=${AIO_GPU_EXE_DCLOSE:-0}
# shellcheck source=../common/launch.sh
source "$AIO_ROOT/bench/common/launch.sh"
case $AIO_DM in hdf5|pdc) ;; *) echo "ckpt_run.sh: hdf5 and pdc only" >&2; exit 3 ;; esac
exe=${AIO_GCK_EXE:-$here/build/$AIO_MACHINE/gpu_ckpt}
[ -x "$exe" ] || { echo "ckpt_run.sh: $exe missing (bench/gpu/build.sh)" >&2; exit 2; }
export OMP_NUM_THREADS=1
cfg=$AIO_CONFIG_ID
params=${AIO_GCK_PARAMS:-$AIO_OUTDIR/gck-$AIO_DM-N${AIO_NODES}xP${AIO_PPN}.params.csv}
args=(--io "$AIO_DM" --mode "$AIO_MODE" --dir "$AIO_DATADIR" --ckpt-mib "${AIO_GCK_CKPT_MIB:-12517}"
      --batch-mib "${AIO_GCK_BATCH_MIB:-280}" --step-s "${AIO_GCK_STEP_S:-0.1}" --tail "${AIO_GCK_TAIL:-100}"
      --nckpt "${AIO_GCK_NCKPT:-2}" --config-id "$cfg" --csv "$AIO_OUTDIR/$cfg.csv"
      --copies-csv "$AIO_OUTDIR/$cfg.copies.csv" --ckpt-csv "$AIO_OUTDIR/$cfg.ckpt.csv")
[ "${AIO_NO_FSYNC:-0}" = 1 ] && args+=(--no-fsync)
if [ -s "$params" ]; then
  args+=(--params-in "$params")
elif [ "$AIO_MODE" = sync ]; then
  args+=(--window 0 --params-out "$params")
else
  echo "ckpt_run.sh: $params missing; run the sync configuration of $AIO_DM first" >&2; exit 4
fi
rm -f "$AIO_OUTDIR/$cfg.csv" "$AIO_OUTDIR/$cfg.copies.csv" "$AIO_OUTDIR/$cfg.ckpt.csv"
aio_launch "$exe" "${args[@]}"
