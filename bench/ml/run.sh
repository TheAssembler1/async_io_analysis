#!/usr/bin/env bash
# Entry point used by bench/common/matrix.py for every "(DLIO)" row: picks the workload
# script from AIO_WORKLOAD (exact Run Matrix names), or from AIO_ML_WORKLOAD if set.
#   'MLPerf CosmoFlow (DLIO)'              -> cosmoflow/run.sh   (training reads)
#   'MLPerf Llama 3 8B checkpoint (DLIO)'  -> llama3_ckpt/run.sh (AIO_ML_MODEL=8b; write + restart read)
#   unet3d, retinanet                      -> available via AIO_ML_WORKLOAD, not in the matrix
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
wl=${AIO_ML_WORKLOAD:-}
if [ -z "$wl" ]; then
  case "${AIO_WORKLOAD:-}" in
    *CosmoFlow*) wl=cosmoflow ;;
    *Llama*8B*)  wl=llama3_ckpt; export AIO_ML_MODEL=${AIO_ML_MODEL:-8b}
                 # matrix rows: 10 writes + 10 reads of the checkpoint
                 export AIO_DIRECTION=${AIO_DIRECTION:-mixed} ;;
    *UNet3D*)    wl=unet3d ;;
    *RetinaNet*) wl=retinanet ;;
    *) echo "bench/ml/run.sh: unknown AIO_WORKLOAD='${AIO_WORKLOAD:-}' (set AIO_ML_WORKLOAD)" >&2; exit 2 ;;
  esac
fi
exec "$here/$wl/run.sh" "$@"
