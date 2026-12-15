#!/bin/bash
# Check on one machine that each workload stresses the resource it stands for.
# Builds what is needed, then submits the jobs.  Run on a login node:
#   ./run_characterization.sh perlmutter
#   ./run_characterization.sh tuolumne
#   ./run_characterization.sh wsl              small test, runs right here
#   ./run_characterization.sh table            rebuild the LaTeX table from the results
# Optional: NODES="1 16"  ACCOUNT=m2621  QOS=...  QUEUE=pdebug  GPU=0  READS=0|only  SKIP_BUILD=1
# GITHUB_TOKEN=... lets the build fetch the PDC patches from the private repository.
# Results: results/eval/characterize/<machine>_n<nodes>/table.md
set -uo pipefail
export AIO_ROOT=$(cd "$(dirname "$0")" && pwd)
cd "$AIO_ROOT" || exit 1
case ${1:-} in
  perlmutter | tuolumne | wsl) export EVAL_MACHINE=$1 ;;
  table) exec python3 scripts/eval/paper_table.py ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
source scripts/eval/env.sh
NODES=${NODES:-1 16}
OUT=$AIO_ROOT/results/eval/characterize
LOGS=$OUT/logs
mkdir -p "$LOGS"

# The kernels need only MPI and OpenBLAS; a problem in the I/O stack or the GPU
# build must not keep them from running.
have() { [ "${SKIP_BUILD:-0}" = 1 ] && [ -x "$EVAL_PREFIX/bin/$1" ]; }
kernels=${EVAL_COMPONENTS%%kprofile*}
stack=${EVAL_COMPONENTS#*kprofile}
if [ "$EVAL_MACHINE" = wsl ]; then kernels=${EVAL_COMPONENTS% bench} stack=bench; fi
[ -s "$EVAL_PREFIX/lib/libopenblas.a" ] && kernels=${kernels/openblas/}
have kprofile || scripts/eval/build.sh $kernels kprofile || { echo "the kernels did not build; nothing submitted"; exit 1; }
reads=()
if [ "${READS:-1}" = 0 ]; then
  reads=(--no-reads)
elif ! have aio_bench; then
  scripts/eval/build.sh $stack || { echo "NOTE: the I/O stack did not build (see above), so the jobs skip the reads"; reads=(--no-reads); }
fi
gpu=${GPU:-1}
[ "$EVAL_MACHINE" = wsl ] && gpu=0
if [ "$gpu" = 1 ] && ! have kprofile_gpu; then
  scripts/eval/build.sh gpu || { echo "NOTE: the GPU kernel did not build (see above), so there is no GPU job"; gpu=0; }
fi

unset GITHUB_TOKEN   # only the build needs it; schedulers copy the environment into the job

submit() { # submit NAME NODES cpu|gpu characterize.py-args...
  local name=$1 n=$2 kind=$3; shift 3
  case $EVAL_MACHINE in
    perlmutter)
      local qos=debug extra=() t=30
      [ "$n" -gt 8 ] && qos=regular t=60   # 16 nodes: Lustre was slow enough once for 30 minutes to run out
      [ "$kind" = gpu ] && extra=(--gpus-per-node=4)
      sbatch -J "$name" -A "${ACCOUNT:-m2621}" -C "$kind" -q "${QOS:-$qos}" -N "$n" -t "$t" --exclusive --network=job_vni \
        "${extra[@]}" -o "$LOGS/$name.%j.out" scripts/eval/job.sh characterize.py --nodes "$n" "$@" ;;
    tuolumne)
      flux batch --job-name="$name" ${ACCOUNT:+-B "$ACCOUNT"} -q "${QUEUE:-pdebug}" -N "$n" -t "$([ "$n" -gt 8 ] && echo 60 || echo 30)m" --exclusive \
        --output="$LOGS/$name.{{id}}.out" scripts/eval/job.sh characterize.py --nodes "$n" "$@" ;;
  esac || echo "submitting $name failed"
}

if [ "$EVAL_MACHINE" = wsl ]; then exec scripts/eval/job.sh characterize.py --sweep "${reads[@]}"; fi
[ "${READS:-1}" = only ] && [ ${#reads[@]} = 0 ] && reads=(--reads-only)
for n in $NODES; do
  sweep=(); [ "$n" = 1 ] && [ "${READS:-1}" != only ] && sweep=(--sweep)
  submit "char_n$n" "$n" cpu "${sweep[@]}" "${reads[@]}"
done
[ "$gpu" = 1 ] && submit char_gpu 1 gpu --gpu
echo "Submitted. Each job writes a table.md below $OUT when it finishes; job output is in $LOGS."
