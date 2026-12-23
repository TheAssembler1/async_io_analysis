#!/usr/bin/env bash
# Smoke test of the whole suite on 1 or 2 nodes: every workload x data manager x sync/async once, small.
# Run inside an allocation (nothing here submits jobs); checks that things run, not how fast.
#
#   AIO_MACHINE=perlmutter|tuolumne AIO_SCRATCH=<dir> bench/smoke.sh [-l] <group>...
#
# Groups (configs):  write   {DGEMM,STREAM,Halo} + VPIC-IO x hdf5,adios2,pdc
#                    place   STREAM + VPIC-IO, the non-default placements (server-node: +1 node)
#                    read    {DGEMM,STREAM,Halo} + BD-CATS-IO x hdf5,pdc; Halo + restart read x all
#                    mixed   VPIC-IO + BD-CATS-IO x hdf5,pdc
#                    gpu     GPU kernel + DLIO x hdf5,pdc (Tuolumne: explicit and unified memory)
#                    ml      CosmoFlow reads, Llama 3 checkpoint (DLIO) x hdf5
#                    sw4     write and restart read x hdf5,pdc    warpx  hdf5,adios2    nyx  hdf5
#   -l                  only list the selected configs
#   AIO_SMOKE_NODES     compute nodes, a list (default 2; "1 2" runs everything at both)
#   AIO_SMOKE_ONLY=<re> AIO_SMOKE_SKIP=<re>   select by config id (S-<workload>-<dm>-<mode>-<placement>-N<nodes>)
#   AIO_SMOKE_FORCE=1   rerun configs that already passed (default: skipped, so a job can resume)
#   AIO_SMOKE_TIMEOUT   seconds per config (default 300)
#
# Perlmutter (debug: 30 min limit; CPU and GPU deps live in different prefixes):
#   sbatch -q debug -C cpu -N3 -t 30 --exclusive --network=job_vni -A <acct> --wrap "bash -l $AIO_ROOT/bench/smoke.sh write place"
#   ... likewise "read mixed" on 2 nodes; -C gpu -N2 --gpus-per-node=4 with AIO_NODE_TYPE=gpu: gpu ml sw4 warpx nyx
# Tuolumne (must be `flux batch`, not `flux submit`: launches need the nested instance):
#   flux batch -q pdebug -N3 -t 60m --exclusive --bank=<bank> <script that calls this>
# Output in $AIO_OUTDIR (default $AIO_SCRATCH/results): <id>.*, <id>.log and one row per run in
# smoke.csv: machine,nodes,workload,dm,mode,placement,config,result,seconds,error
set -uo pipefail
export AIO_ROOT=${AIO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}
LIST=0; [ "${1:-}" = -l ] && { LIST=1; shift; }
: "${AIO_MACHINE:?}"; [ "$LIST" = 1 ] || : "${AIO_SCRATCH:?}"
export AIO_OUTDIR=${AIO_OUTDIR:-${AIO_SCRATCH:-}/results} AIO_TIER=S
export AIO_SAMPLE=1 AIO_COUNTERS=1 AIO_PDC_CLOSE_TIMEOUT=${AIO_PDC_CLOSE_TIMEOUT:-45}
CSV=$AIO_OUTDIR/smoke.csv
if [ "$LIST" = 0 ]; then
  mkdir -p "$AIO_OUTDIR"
  [ -s "$CSV" ] || echo "machine,nodes,workload,dm,mode,placement,config,result,seconds,error" > "$CSV"
fi

run1() {  # <id> <run.sh> <workload> <dm> <mode> <placement|-> [VAR=value...]
  local id=S-$1-$4-$5 script=$2 wl=$3 dm=$4 mode=$5 pl=$6 t0 rc res err=; shift 6
  # default placement, as bench/common/defaults.sh
  [ "$pl" != - ] || { pl=shared; [ "$dm" = pdc ] && pl=reserved; }
  id+=-$pl-N$AIO_NODES
  [[ $id =~ ${AIO_SMOKE_ONLY:-.} ]] || return 0
  [ -z "${AIO_SMOKE_SKIP:-}" ] || ! [[ $id =~ $AIO_SMOKE_SKIP ]] || return 0
  [ "$LIST" = 0 ] || { echo "$id"; return 0; }
  [ "${AIO_SMOKE_FORCE:-0}" = 1 ] || ! grep -q ",$id,pass," "$CSV" || return 0
  local e=(AIO_CONFIG_ID="$id" AIO_WORKLOAD="$wl" AIO_DM="$dm" AIO_MODE="$mode" AIO_PLACEMENT="$pl" "$@")
  rm -f "$AIO_OUTDIR/$id.csv" "$AIO_OUTDIR/$id"-[WR].csv
  t0=$(date +%s)
  env "${e[@]}" timeout -k 30 "${AIO_SMOKE_TIMEOUT:-300}" bash "$AIO_ROOT/$script" > "$AIO_OUTDIR/$id.log" 2>&1
  rc=$?
  # VPIC-IO + BD-CATS-IO writes one summary per half (<id>-W, <id>-R)
  if [ $rc = 0 ] && { [ -s "$AIO_OUTDIR/$id.csv" ] || { [ -s "$AIO_OUTDIR/$id-W.csv" ] && [ -s "$AIO_OUTDIR/$id-R.csv" ]; }; }; then res=pass
  else
    res=fail; [ $rc = 124 ] && err="timeout; "; [ $rc = 0 ] && err="no summary csv; "
    err+="rc=$rc $(cat "$AIO_OUTDIR/$id.log" "$AIO_OUTDIR/$id".*/stderr.txt "$AIO_OUTDIR/$id".*/*/sw4.log 2>/dev/null |
      grep -aiE 'error|fatal|segmentation|abort|cannot|missing|not found|not supported' | tail -1 | tr ',"\n' ';  ' | cut -c1-200)"
  fi
  echo "$AIO_MACHINE,$AIO_NODES,$wl,$dm,$mode,$pl,$id,$res,$(( $(date +%s) - t0 )),$err" | tee -a "$CSV"
}

SYN=bench/synthetic/run.sh
syn() { run1 "$1" $SYN "$2" "$3" "$4" "$5" AIO_PPN=32 AIO_MIB_PER_RANK=32 AIO_STEPS=3 "${@:6}"; }

for n in ${AIO_SMOKE_NODES:-2}; do export AIO_NODES=$n
for g in "$@"; do
  case $g in
    write) for k in DGEMM STREAM Halo; do for dm in hdf5 adios2 pdc; do for m in sync async; do
             syn "${k,,}-vpic" "$k + VPIC-IO" $dm $m -; done; done; done ;;
    place) for dm in hdf5 adios2; do for p in smt reserved; do syn stream-vpic 'STREAM + VPIC-IO' $dm async $p; done; done
           for p in shared smt; do syn stream-vpic 'STREAM + VPIC-IO' pdc async $p; done
           syn stream-vpic 'STREAM + VPIC-IO' pdc async server-node AIO_PDC_SERVER_NODES=1 ;;
    read) for k in DGEMM STREAM Halo; do for dm in hdf5 pdc; do for m in sync async; do
            syn "${k,,}-bdcats" "$k + BD-CATS-IO" $dm $m -; done; done; done
          for dm in hdf5 adios2 pdc; do for m in sync async; do syn halo-restart 'Halo + restart read' $dm $m -; done; done ;;
    mixed) for dm in hdf5 pdc; do for m in sync async; do syn vpic-bdcats 'VPIC-IO + BD-CATS-IO' $dm $m -; done; done ;;
    gpu) mems=explicit; [ "$AIO_MACHINE" = tuolumne ] && mems='explicit unified'
         for mem in $mems; do for dm in hdf5 pdc; do for m in sync async; do
           run1 "gpu-$mem" bench/gpu/run.sh 'GPU kernel + DLIO' $dm $m - AIO_PPN=4 AIO_STEPS=4 AIO_MIB_PER_RANK=64 \
             AIO_GPU_MEM=$mem AIO_GPU_SAMPLE_BYTES=16777216 AIO_GPU_BATCH=2
         done; done; done ;;
    ml) for m in sync async; do
          run1 cosmoflow bench/ml/run.sh 'MLPerf CosmoFlow (DLIO)' hdf5 $m - AIO_PPN=4 AIO_STEPS=5 AIO_DIRECTION=read
          run1 llama3ckpt bench/ml/run.sh 'MLPerf Llama 3 8B checkpoint (DLIO)' hdf5 $m - AIO_PPN=4 AIO_STEPS=2 \
            AIO_DIRECTION=mixed AIO_ML_ACCEL=smoke   # small model, same code path
        done ;;
    sw4) for dm in hdf5 pdc; do for m in sync async; do
           run1 sw4-write bench/apps/sw4/run.sh 'EQSIM (SW4)' $dm $m - AIO_PPN=4 AIO_STEPS=2 AIO_MIB_PER_RANK=256 \
             AIO_DIRECTION=write AIO_SW4_STEPS_PER_OUTPUT=10
           run1 sw4-restart bench/apps/sw4/run.sh 'EQSIM restart read' $dm $m - AIO_PPN=4 AIO_STEPS=2 AIO_MIB_PER_RANK=256 \
             AIO_DIRECTION=read AIO_SW4_STEPS_PER_OUTPUT=10 AIO_SW4_RESTART_STEPS=5
         done; done ;;
    warpx) for dm in hdf5 adios2; do for m in sync async; do
             run1 warpx bench/apps/warpx/run.sh WarpX $dm $m - AIO_PPN=4 AIO_STEPS=3 AIO_MIB_PER_RANK=256 \
               AIO_DIRECTION=write AIO_APP_STEPS_PER_OUTPUT=5; done; done ;;
    nyx) for m in sync async; do
           run1 nyx bench/apps/nyx/run.sh Nyx hdf5 $m - AIO_PPN=4 AIO_STEPS=3 AIO_MIB_PER_RANK=256 \
             AIO_DIRECTION=write AIO_APP_STEPS_PER_OUTPUT=2; done ;;
    *) echo "smoke.sh: unknown group $g" >&2; exit 2 ;;
  esac
done; done
[ "$LIST" = 1 ] || { echo "smoke.sh: $* done in ${SECONDS}s"; ! grep -q ',fail,' "$CSV"; }
