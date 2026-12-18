# Launch helpers shared by every workload run.sh. Source it:
#   source "$AIO_ROOT/bench/common/launch.sh"
#   aio_launch <exe> [args...]            # AIO_NODES x AIO_PPN ranks, placement-aware binding
#   aio_launch -n <ranks> <exe> [args]    # override total ranks (e.g. 1 for a staging tool)
# On the first aio_launch (or an explicit aio_setup) it:
#   - creates $AIO_DATADIR and $AIO_OUTDIR, applies the fixed Lustre striping (stripe.sh):
#       HDF5 shared file: min(nodes,32) x 16M; ADIOS2 / PDC: 1 x 16M (skipped off Lustre)
#   - exports the DM environment (async VOL, MPI-IO hints, ADIOS2 params, PDC dirs/transport)
#   - for AIO_DM=pdc starts AIO_PDC_SERVERS_PER_NODE pdc_server per node in this allocation
#     (co-located per placement, or on the AIO_PDC_SERVER_NODES extra nodes for server-node)
#     and waits for $PDC_TMPDIR/server.cfg
# and registers aio_finalize on EXIT: close_server, then rm -rf $AIO_DATADIR (AIO_KEEP_DATA=1 keeps).
#
# Binding: launcher binding is turned off and bench/common/aio_bind.sh pins each process
# explicitly (placement is the independent variable; this works identically under srun, flux and
# mpiexec, and lets PDC servers be put on exactly the idle / sibling / shared core of a rank).
# Resources are still requested with -c / --cores-per-task = AIO_GROUP_CORES cores per rank:
#   Perlmutter CPU, 32 ppn: srun -c 8 (4 physical cores, SMT2) as in the I-O Config sheet.
#   Tuolumne, 32 ppn: flux --cores-per-task=2 (84 user cores/node; the sheet's 3 does not fit,
#   32 x 3 = 96 > 84).
# CONFIRM: Tuolumne cores-per-task=2 instead of the I-O Config sheet's 3.
# AIO_DRYRUN=1 prints the launcher commands without running anything (test generated jobs).
# AIO_LAUNCH_BIND=launcher keeps the launcher's own binding instead (srun --cpu-bind=cores,
# flux default mpibind, mpiexec --bind-to core) and disables aio_bind.sh.

# shellcheck source=defaults.sh
source "$(dirname "${BASH_SOURCE[0]}")/defaults.sh"
AIO_COMMON=$AIO_ROOT/bench/common

_aio_log() { echo "[aio $(date +%H:%M:%S)] $*" >&2; }

# Group of physical cores per rank on a node: floor(cores / ppn), at least 1.
_aio_group_cores() {
  local ppn=$1 g
  g=$(( AIO_CORES_PER_NODE / ppn )); [ "$g" -ge 1 ] || g=1
  echo "$g"
}

# Build the launcher command into the array AIO_CMD.
#   _aio_build_cmd <role client|server|util> <nodes> <ppn> <first_node_index> <ntasks|""> -- exe args
_aio_build_cmd() {
  local role=$1 nodes=$2 ppn=$3 rel=$4 ntasks=$5; shift 6
  local g; g=$(_aio_group_cores "$ppn")
  [ -n "$ntasks" ] || ntasks=$(( nodes * ppn ))
  local own_bind=0; [ "${AIO_LAUNCH_BIND:-aio}" = launcher ] && own_bind=1
  local coloc=0; [ "$AIO_DM" = pdc ] && [ "$AIO_PLACEMENT" != server-node ] && coloc=1
  # co-located servers only book 1 core each so clients still fit (binding is explicit anyway)
  [ "$role" = server ] && [ "$coloc" = 1 ] && g=1
  # util: a small helper step (close_server) that must fit next to running servers
  if [ "$role" = util ]; then g=1 coloc=1; fi
  local gpu=0
  [ "$role" = client ] && [ "${AIO_GPUS_PER_NODE:-0}" -gt 0 ] && [ "${AIO_USE_GPU:-1}" = 1 ] && [ "$ppn" -le "$AIO_GPUS_PER_NODE" ] && gpu=1
  AIO_CMD=()
  case $AIO_LAUNCHER in
    srun)
      AIO_CMD=(srun -N "$nodes" -n "$ntasks" --ntasks-per-node="$ppn" -c $(( g * ${AIO_SMT:-1} )))
      if [ $own_bind = 1 ]; then AIO_CMD+=(--cpu-bind=cores); else AIO_CMD+=(--cpu-bind=none); fi
      [ "$rel" -gt 0 ] || [ "${AIO_PDC_SERVER_NODES:-0}" -gt 0 ] && AIO_CMD+=(--relative="$rel")
      # servers and clients share nodes/cores within the allocation
      [ "$coloc" = 1 ] && AIO_CMD+=(--overlap)
      [ "$gpu" = 1 ] && AIO_CMD+=(--gpus-per-task=1)
      ;;
    flux)
      AIO_CMD=(flux run -N "$nodes" --cores-per-task="$g")
      if [ "$ntasks" = $(( nodes * ppn )) ]; then AIO_CMD+=(--tasks-per-node="$ppn"); else AIO_CMD+=(-n "$ntasks"); fi
      if [ $own_bind = 0 ]; then AIO_CMD+=(-o cpu-affinity=off -o mpibind=off); fi  # CONFIRM: flux shell option names (cpu-affinity, mpibind) on Tuolumne
      # --exclusive (LLNL recommendation) would serialize co-located pdc_server/client jobs
      [ "$coloc" = 1 ] || AIO_CMD+=(--exclusive)
      [ "$gpu" = 1 ] && AIO_CMD+=(--gpus-per-task=1)
      if [ "${AIO_PDC_SERVER_NODES:-0}" -gt 0 ]; then
        local hosts; hosts=$(_aio_hosts "$rel" "$nodes")
        AIO_CMD+=(--requires="host:$hosts")
      fi
      ;;
    mpiexec)
      AIO_CMD=(mpiexec -n "$ntasks")
      if [ "${AIO_MPI_FLAVOR:-}" = openmpi ]; then
        if [ $own_bind = 1 ]; then AIO_CMD+=(--bind-to core); else AIO_CMD+=(--bind-to none); fi
      else
        AIO_CMD+=(-ppn "$ppn"); if [ $own_bind = 1 ]; then AIO_CMD+=(-bind-to core); else AIO_CMD+=(-bind-to none); fi
      fi
      ;;
    *) _aio_log "unknown AIO_LAUNCHER=$AIO_LAUNCHER"; return 1 ;;
  esac
  if [ $own_bind = 1 ]; then AIO_CMD+=("$@")
  else
    # servers are placed relative to the client layout (client ppn / client core groups)
    local bppn=$ppn bg=$g
    if [ "$role" = server ]; then bppn=$AIO_PPN; bg=$(_aio_group_cores "$AIO_PPN"); fi
    local brole=$role; [ "$role" = util ] && brole=client
    AIO_CMD+=(env AIO_GROUP_CORES="$bg" AIO_PPN="$bppn" "$AIO_COMMON/aio_bind.sh" "$brole" "$@")
  fi
}

# Hostlist (comma-separated) of nodes [first, first+count) of this Flux job.
_aio_hosts() {  # CONFIRM: flux hostlist syntax on Tuolumne's flux-core
  flux hostlist --expand --delimiter=' ' instance | tr ' ' '\n' | sed -n "$(( $1 + 1 )),$(( $1 + $2 ))p" | paste -sd, -
}

_aio_stripe_count() {
  if [ "$AIO_DM" = hdf5 ]; then echo $(( AIO_NODES < 32 ? AIO_NODES : 32 )); else echo 1; fi
}

aio_dm_env() {
  local sc; sc=$(_aio_stripe_count)
  local su=$(( 16 * 1024 * 1024 ))
  case $AIO_DM in
    hdf5)
      # MPI-IO hints (Cray MPICH on both machines): collective buffering, cb_nodes = stripe count
      export MPICH_MPIIO_HINTS="*:romio_cb_write=enable:cb_nodes=$sc:striping_factor=$sc:striping_unit=$su"
      export MPICH_MPIIO_HINTS_DISPLAY=${MPICH_MPIIO_HINTS_DISPLAY:-1}
      printf 'romio_cb_write enable\ncb_nodes %s\nstriping_factor %s\nstriping_unit %s\n' "$sc" "$sc" "$su" \
        > "$AIO_DATADIR/.romio_hints" && export ROMIO_HINTS=$AIO_DATADIR/.romio_hints  # non-Cray MPICH
      if [ "$AIO_MODE" = async ]; then
        export HDF5_VOL_CONNECTOR="async under_vol=0;under_info={}"
        export HDF5_PLUGIN_PATH=$AIO_PREFIX/lib/hdf5_plugin
        export HDF5_ASYNC_EXE_DCLOSE=$AIO_HDF5_EXE_DCLOSE
      else
        unset HDF5_VOL_CONNECTOR HDF5_ASYNC_EXE_DCLOSE
      fi
      ;;
    adios2)
      if [ -z "${AIO_ADIOS2_PARAMS:-}" ]; then
        if [ "$AIO_DIRECTION" = read ]; then
          if [ "$AIO_MODE" = async ]; then AIO_ADIOS2_PARAMS="Threads=4;MaxOpenFilesAtOnce=512"
          else AIO_ADIOS2_PARAMS="Threads=1"; fi
        else
          local aw=false; [ "$AIO_MODE" = async ] && aw=Guided
          AIO_ADIOS2_PARAMS="AsyncWrite=$aw;NumAggregators=$AIO_NODES;BufferChunkSize=128Mb;AggregationType=TwoLevelShm"
        fi
      fi
      export AIO_ADIOS2_PARAMS
      ;;
    pdc)
      export PDC_TMPDIR=$AIO_DATADIR/pdc_tmp PDC_DATA_LOC=$AIO_DATADIR/pdc_data
      export HG_TRANSPORT=${HG_TRANSPORT:-$AIO_MERCURY_TRANSPORT}
      mkdir -p "$PDC_TMPDIR" "$PDC_DATA_LOC"
      ;;
  esac
}

aio_pdc_start() {
  [ -z "${AIO_PDC_PID:-}" ] || return 0
  local S=$AIO_PDC_SERVERS_PER_NODE nodes=$AIO_NODES rel=0
  if [ "$AIO_PLACEMENT" = server-node ]; then
    nodes=${AIO_PDC_SERVER_NODES:-0}; rel=$AIO_NODES
    [ "$nodes" -gt 0 ] || { [ "$AIO_LAUNCHER" = mpiexec ] && nodes=1 rel=0; } \
      || { _aio_log "server-node placement needs AIO_PDC_SERVER_NODES>0"; return 1; }
  fi
  local n=$(( nodes * S ))
  rm -f "$PDC_TMPDIR/server.cfg"
  _aio_build_cmd server "$nodes" "$S" "$rel" "" -- "$AIO_PREFIX/bin/pdc_server"
  _aio_log "starting $n pdc_server: ${AIO_CMD[*]}"
  if [ "${AIO_DRYRUN:-0}" = 1 ]; then AIO_PDC_PID=dryrun; return 0; fi
  (cd "$AIO_DATADIR" && exec "${AIO_CMD[@]}") > "$AIO_DATADIR/pdc_server.log" 2>&1 &
  AIO_PDC_PID=$!
  local t=0 tmax=${AIO_PDC_TIMEOUT:-300}
  while :; do
    if [ -s "$PDC_TMPDIR/server.cfg" ] && [ "$(head -1 "$PDC_TMPDIR/server.cfg")" = "$n" ]; then break; fi
    if ! kill -0 "$AIO_PDC_PID" 2>/dev/null; then
      _aio_log "pdc_server exited early; log:"; tail -20 "$AIO_DATADIR/pdc_server.log" >&2; AIO_PDC_PID=; return 1
    fi
    [ $t -lt $(( tmax * 2 )) ] || { _aio_log "timeout waiting for $PDC_TMPDIR/server.cfg"; aio_pdc_stop; return 1; }
    sleep 0.5; t=$(( t + 1 ))
  done
  _aio_log "pdc servers ready ($n) after ~$(( t / 2 ))s"
  export AIO_PDC_PID
}

aio_pdc_stop() {
  [ -n "${AIO_PDC_PID:-}" ] || return 0
  _aio_build_cmd util 1 1 0 1 -- "$AIO_PREFIX/bin/close_server"
  _aio_log "stopping pdc servers: ${AIO_CMD[*]}"
  if [ "$AIO_PDC_PID" = dryrun ]; then AIO_PDC_PID=; return 0; fi
  (cd "$AIO_DATADIR" && timeout 120 "${AIO_CMD[@]}") >> "$AIO_DATADIR/pdc_server.log" 2>&1 || _aio_log "close_server failed"
  local t=0
  while kill -0 "$AIO_PDC_PID" 2>/dev/null && [ $t -lt 60 ]; do sleep 1; t=$((t + 1)); done
  kill -0 "$AIO_PDC_PID" 2>/dev/null && { _aio_log "killing pdc_server launcher"; kill "$AIO_PDC_PID"; sleep 2; kill -9 "$AIO_PDC_PID" 2>/dev/null; }
  wait "$AIO_PDC_PID" 2>/dev/null || true
  [ -d "$AIO_OUTDIR" ] && cp "$AIO_DATADIR/pdc_server.log" "$AIO_OUTDIR/$AIO_CONFIG_ID.pdc_server.log" 2>/dev/null
  AIO_PDC_PID=
}

aio_setup() {
  [ -z "${_AIO_SETUP_DONE:-}" ] || return 0
  mkdir -p "$AIO_OUTDIR"
  rm -rf "$AIO_DATADIR"
  "$AIO_COMMON/stripe.sh" "$AIO_DATADIR" "$(_aio_stripe_count)" "$AIO_STRIPE_SIZE"
  aio_dm_env
  local prev; prev=$(trap -p EXIT | sed -e "s/^trap -- '//" -e "s/' EXIT\$//")
  # shellcheck disable=SC2064
  trap "aio_finalize; ${prev:-:}" EXIT
  trap 'exit 143' TERM; trap 'exit 130' INT
  _AIO_SETUP_DONE=1
  env | grep -E '^(AIO_|HDF5_|ABT_|ADIOS2_|PDC_|HG_|MPICH_|ROMIO_|FI_|SLURM_JOB_ID|FLUX_JOB_ID)' | sort \
    > "$AIO_OUTDIR/$AIO_CONFIG_ID.env"
  if [ "$AIO_DM" = pdc ]; then aio_pdc_start || return 1; fi
}

aio_finalize() {
  aio_pdc_stop
  if [ -n "${_AIO_SETUP_DONE:-}" ] && [ "${AIO_KEEP_DATA:-0}" != 1 ]; then
    cd / && rm -rf "$AIO_DATADIR"
  fi
  _AIO_SETUP_DONE=
}

aio_launch() {
  local ntasks=
  if [ "${1:-}" = -n ]; then ntasks=$2; shift 2; fi
  [ $# -ge 1 ] || { _aio_log "usage: aio_launch [-n ranks] <exe> [args...]"; return 2; }
  aio_setup || return 1
  local nodes=$AIO_NODES ppn=$AIO_PPN
  if [ -n "$ntasks" ] && [ "$ntasks" -lt "$ppn" ]; then nodes=1 ppn=$ntasks; fi
  _aio_build_cmd client "$nodes" "$ppn" 0 "$ntasks" -- "$@"
  _aio_log "${AIO_CMD[*]}"
  [ "${AIO_DRYRUN:-0}" = 1 ] && return 0
  "${AIO_CMD[@]}"
}
