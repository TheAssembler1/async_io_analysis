# Source with EVAL_MACHINE=wsl|perlmutter|tuolumne (detected if unset) before
# building or running the evaluation harness.
AIO_ROOT=${AIO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
export AIO_ROOT
if [ -z "${EVAL_MACHINE:-}" ]; then
  if [ "${NERSC_HOST:-}" = perlmutter ]; then EVAL_MACHINE=perlmutter
  elif [ "${LCSCHEDCLUSTER:-}" = tuolumne ] || [[ $(hostname) == tuolumne* ]]; then EVAL_MACHINE=tuolumne
  else EVAL_MACHINE=wsl; fi
fi
export EVAL_MACHINE
source "$AIO_ROOT/scripts/eval/machines/$EVAL_MACHINE.sh"
export EVAL_BENCH=$EVAL_PREFIX/bin/aio_bench PDC_DIR=$EVAL_PREFIX MERCURY_DIR=$EVAL_PREFIX
export PATH=$EVAL_PREFIX/bin:$PATH
export LD_LIBRARY_PATH=$EVAL_PREFIX/lib:$EVAL_PREFIX/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
export HDF5_PLUGIN_PATH=$EVAL_PREFIX/lib
export OMP_NUM_THREADS=1
