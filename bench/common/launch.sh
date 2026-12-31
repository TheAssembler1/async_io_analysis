# Launch helpers shared by every workload run.sh. Source it:
#   source "$AIO_ROOT/bench/common/launch.sh"
#   aio_launch <exe> [args...]            # AIO_NODES x AIO_PPN ranks, placement-aware binding
#   aio_launch -n <ranks> <exe> [args]    # override total ranks (e.g. 1 for a staging tool)
# On the first aio_launch (or an explicit aio_setup) it:
#   - creates $AIO_DATADIR and $AIO_OUTDIR, applies the fixed Lustre striping (stripe.sh):
#       HDF5 shared file: 2 x nodes stripes of 16M; ADIOS2 / PDC: 1 x 16M (skipped off Lustre)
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
#   Tuolumne, 32 ppn: flux --cores-per-task=2 (84 cores/node without the 12 system cores).
# AIO_DRYRUN=1 prints the launcher commands without running anything (test generated jobs).
# AIO_LAUNCH_BIND=launcher keeps the launcher's own binding instead (srun --cpu-bind=cores,
# flux default mpibind, mpiexec --bind-to core) and disables aio_bind.sh.
#
# Root-cause data (DESIGN.md "Root-cause data"):
#   AIO_SAMPLE=1 (default) runs bench/common/sampler.py on every node of the allocation for the
#     whole config (started at the first aio_launch, stopped in aio_finalize; 100 ms,
#     AIO_SAMPLE_MS) -> $AIO_OUTDIR/<config>.node<host>.{samples,node,cpu}.csv.gz, .threads.csv,
#     .gpu.csv, .sampler.json. Launched with `srun --overlap` (Slurm), `flux exec -r all` (Flux:
#     outside the scheduler, so it cannot block --exclusive steps) or in the background (local).
#   $AIO_OUTDIR/<config>.env.json: hosts, topology, binding applied per process, DM env, modules,
#     library versions, Lustre striping / lfs df, kernel, perf_event_paranoid (envsnap.py).
#   AIO_TRACE=none|darshan|adios2|asyncvol|pdc|gpu|all (comma list; default none): traces into
#     $AIO_OUTDIR/trace/<config>/. darshan: LD_PRELOAD libdarshan + DXT; adios2: Profile=On
#     (profiling.json); asyncvol: vol-async ENABLE_DBG_MSG build (task timeline, rank 0);
#     pdc: PDC_TIMING build of PDC (server/client timestamp logs); gpu: nsys (CUDA) / rocprofv3
#     (HIP) on local rank 0 of each node. The trace builds come from build_deps.sh components
#     darshan, vol-async-trace, pdc-timing.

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
      local c=$(( g * ${AIO_SMT:-1} ))
      # A step can only pin to CPUs it was given. Co-located servers are pinned by aio_bind.sh to
      # cores inside the clients' groups, so give their step the whole node (shared, --overlap).
      [ "$role" = server ] && [ "$coloc" = 1 ] && c=$(( AIO_CORES_PER_NODE * ${AIO_SMT:-1} / ppn ))
      AIO_CMD=(srun -N "$nodes" -n "$ntasks" --ntasks-per-node="$ppn" -c "$c")
      # job_vni: servers and clients (different steps) need a common Slingshot VNI. depth=1: the NIC
      # resources a step reserves scale with CPUs per task; a whole-node server step otherwise
      # leaves none for the client step ("Error configuring interconnect").
      if [ "$AIO_DM" = pdc ]; then
        # Clients (2 threads that communicate: main + PDC progress): depth=2. The previous step's
        # share is released some seconds after it ends, so two full shares must not be needed.
        # A one-node step gets no Slingshot key at all unless it asks with single_node_vni, so a
        # server node and the clients could not reach each other (a one-node job refuses the option).
        local net=job_vni
        [ "$nodes" = 1 ] && [ "${SLURM_JOB_NUM_NODES:-1}" -gt 1 ] && net+=,single_node_vni
        case $role in
          server) AIO_CMD+=(--network=$net,depth=1 --kill-on-bad-exit=1 -J pdc_server) ;;
          util)   AIO_CMD+=(--network=$net,depth=1) ;;
          *)      AIO_CMD+=(--network=$net,depth=2) ;;
        esac
      fi
      if [ $own_bind = 1 ]; then AIO_CMD+=(--cpu-bind=cores); else AIO_CMD+=(--cpu-bind=none); fi
      # PDC: name the nodes. In an allocation with spare nodes srun may otherwise start the servers
      # and the clients on different nodes, and a co-located placement silently becomes a remote one
      # (--relative=0 does not prevent that: srun ignores it).
      if [ "$AIO_DM" = pdc ] && [ "${SLURM_JOB_NUM_NODES:-1}" -gt 1 ]; then
        AIO_CMD+=(--nodelist="$(_aio_hosts "$rel" "$nodes")")
      elif [ "$rel" -gt 0 ]; then AIO_CMD+=(--relative="$rel"); fi
      # servers and clients share nodes/cores within the allocation
      [ "$coloc" = 1 ] && AIO_CMD+=(--overlap)
      # gpu-bind=none: aio_bind.sh picks the GPU. A rank that sees only its own GPU cannot map its
      # neighbours' memory, and Cray MPICH aborts (cuIpcOpenMemHandle, WarpX)
      [ "$gpu" = 1 ] && AIO_CMD+=(--gpus-per-task=1 --gpu-bind=none)
      ;;
    flux)
      # Co-located PDC servers hold one core each: leave those free, or Flux queues the client step
      # behind the servers forever. Binding still uses the full groups (AIO_GROUP_CORES).
      local fc=$g
      [ "$role" = client ] && [ "$coloc" = 1 ] && fc=$(( (${AIO_CORES_PHYS:-$AIO_CORES_PER_NODE} - AIO_PDC_SERVERS_PER_NODE) / ppn ))
      [ "$fc" -le "$g" ] || fc=$g
      [ "$fc" -ge 1 ] || fc=1
      # -n, not --tasks-per-node: Flux refuses per-resource options next to --cores-per-task
      AIO_CMD=(flux run -N "$nodes" -n "$ntasks" --cores-per-task="$fc")
      if [ $own_bind = 0 ]; then AIO_CMD+=(-o cpu-affinity=off -o gpu-affinity=off -o mpibind=off); fi  # aio_bind.sh picks CPU and GPU
      # --exclusive (LLNL recommendation) would serialize co-located pdc_server/client jobs
      [ "$coloc" = 1 ] || AIO_CMD+=(--exclusive)
      [ "$gpu" = 1 ] && AIO_CMD+=(--gpus-per-task=1)
      # PDC: name the nodes, so that an allocation with spare nodes cannot split servers and clients
      if [ "$AIO_DM" = pdc ]; then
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
_aio_hosts() {  # <first node index> <count>: those nodes of the allocation, comma separated
  # CONFIRM: flux hostlist syntax on Tuolumne's flux-core
  if [ "$AIO_LAUNCHER" = srun ]; then scontrol show hostnames "$SLURM_JOB_NODELIST"
  else flux hostlist --expand --delimiter=' ' instance | tr ' ' '\n'; fi | sed -n "$(( $1 + 1 )),$(( $1 + $2 ))p" | paste -sd, -
}

# Writers (Noah, Dec 19): HDF5 2 stripes and 2 MPI-IO aggregators per node, ADIOS2 4 aggregators per
# node (never more than ranks). One per node, the rule before, limited the write speed of both.
_aio_per_node() { echo $(( AIO_NODES * ($1 < AIO_PPN ? $1 : AIO_PPN) )); }  # <max writers per node>
_aio_stripe_count() {  # AIO_STRIPE_COUNT overrides the fixed layout (writer/stripe tests only)
  if [ -n "${AIO_STRIPE_COUNT:-}" ]; then echo "$AIO_STRIPE_COUNT"
  elif [ "$AIO_DM" = hdf5 ]; then echo $(( 2 * AIO_NODES )); else echo 1; fi
}

_aio_adios2_write_params() {  # <AsyncWrite value>
  echo "AsyncWrite=$1;NumAggregators=$(_aio_per_node 4);BufferChunkSize=128Mb;AggregationType=TwoLevelShm"
}

aio_dm_env() {
  local sc cb; sc=$(_aio_stripe_count); cb=${AIO_STRIPE_COUNT:-$(_aio_per_node 2)}
  local su=$(( 16 * 1024 * 1024 ))
  case $AIO_DM in
    hdf5)
      # MPI-IO hints (Cray MPICH on both machines): collective buffering, cb_nodes = stripe count (fewer
      # with 1 rank per node). Reads: every rank reads its own data (Noah, Dec 19)
      export MPICH_MPIIO_HINTS="*:romio_cb_write=enable:romio_cb_read=disable:cb_nodes=$cb:striping_factor=$sc:striping_unit=$su${AIO_MPIIO_HINTS_EXTRA:+:$AIO_MPIIO_HINTS_EXTRA}"
      export MPICH_MPIIO_HINTS_DISPLAY=${MPICH_MPIIO_HINTS_DISPLAY:-1}
      printf 'romio_cb_write enable\nromio_cb_read disable\ncb_nodes %s\nstriping_factor %s\nstriping_unit %s\n' "$cb" "$sc" "$su" \
        > "$AIO_DATADIR/.romio_hints" && export ROMIO_HINTS=$AIO_DATADIR/.romio_hints  # non-Cray MPICH
      if [ "$AIO_MODE" = async ]; then
        export HDF5_VOL_CONNECTOR="async under_vol=0;under_info={}"
        export HDF5_PLUGIN_PATH=${AIO_HDF5_PLUGIN_DIR:-$AIO_PREFIX/lib/hdf5_plugin}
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
          AIO_ADIOS2_PARAMS=$(_aio_adios2_write_params "$aw")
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
  # AIO_PDC_RESTART=1: restart from the metadata checkpoint close_server wrote (empty region cache)
  local extra=()
  [ "${AIO_PDC_RESTART:-0}" = 1 ] && extra=(restart)
  _aio_build_cmd server "$nodes" "$S" "$rel" "" -- "${AIO_PDC_BIN:-$AIO_PREFIX/bin}/pdc_server" "${extra[@]}"
  _aio_log "starting $n pdc_server: ${AIO_CMD[*]}"
  if [ "${AIO_DRYRUN:-0}" = 1 ]; then AIO_PDC_PID=dryrun; return 0; fi
  if [ ${#extra[@]} -gt 0 ]; then
    (cd "$AIO_DATADIR" && exec "${AIO_CMD[@]}") >> "$AIO_DATADIR/pdc_server.log" 2>&1 &
  else
    # truncate, then append (O_APPEND): the close_server markers and output appended later must not be
    # overwritten by the servers' own writes at their file offset
    : > "$AIO_DATADIR/pdc_server.log"
    (cd "$AIO_DATADIR" && exec "${AIO_CMD[@]}") >> "$AIO_DATADIR/pdc_server.log" 2>&1 &
  fi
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
  # One close_server rank per server, on the server's node: a single rank closes them one by one,
  # and one lost message then leaves the others waiting in their final collective forever.
  local S=$AIO_PDC_SERVERS_PER_NODE nodes=$AIO_NODES rel=0 ppn
  ppn=$S
  if [ "$AIO_PLACEMENT" = server-node ] && [ "${AIO_PDC_SERVER_NODES:-0}" -gt 0 ]; then
    if [ "$AIO_LAUNCHER" = flux ]; then nodes=1 ppn=$(( S * AIO_PDC_SERVER_NODES ))  # server nodes are exclusive
    else nodes=$AIO_PDC_SERVER_NODES rel=$AIO_NODES; fi
  fi
  _aio_build_cmd util "$nodes" "$ppn" "$rel" "" -- "${AIO_PDC_BIN:-$AIO_PREFIX/bin}/close_server"
  _aio_log "stopping pdc servers: ${AIO_CMD[*]}"
  if [ "$AIO_PDC_PID" = dryrun ]; then AIO_PDC_PID=; return 0; fi
  # marker: collect.py reads each close_server call's "total close time" (= PDC's final write) per call
  echo "aio: close_server call${AIO_PDC_CLOSE_TAG:+ $AIO_PDC_CLOSE_TAG}" >> "$AIO_DATADIR/pdc_server.log"
  (cd "$AIO_DATADIR" && timeout "${AIO_PDC_CLOSE_TIMEOUT:-1200}" "${AIO_CMD[@]}") >> "$AIO_DATADIR/pdc_server.log" 2>&1 || _aio_log "close_server failed"
  local t=0
  # close_server is PDC's final flush (+ fsync): never kill servers that may still be writing
  while kill -0 "$AIO_PDC_PID" 2>/dev/null && [ $t -lt "${AIO_PDC_EXIT_WAIT:-900}" ]; do sleep 1; t=$((t + 1)); done
  kill -0 "$AIO_PDC_PID" 2>/dev/null && { _aio_log "killing pdc_server launcher"; kill "$AIO_PDC_PID"; sleep 2; kill -9 "$AIO_PDC_PID" 2>/dev/null
    # killing srun can leave the step running, holding NIC resources that later steps need
    if [ "$AIO_LAUNCHER" = srun ]; then
      squeue -h -s -j "$SLURM_JOB_ID" -o '%i %j' | awk '$2 == "pdc_server" { print $1 }' | xargs -r scancel -s KILL
    fi; }
  wait "$AIO_PDC_PID" 2>/dev/null || true
  [ -d "$AIO_OUTDIR" ] && cp "$AIO_DATADIR/pdc_server.log" "$AIO_OUTDIR/$AIO_CONFIG_ID.pdc_server.log" 2>/dev/null
  _aio_pdc_backtrace
  AIO_PDC_PID=
}

# A crashed server leaves a core in $AIO_DATADIR, which is deleted with the data: keep its backtrace
# (complete only if the job raised `ulimit -c`).
_aio_pdc_backtrace() {
  local c; c=$(find "$AIO_DATADIR" -maxdepth 1 \( -name '*.core' -o -name 'core*' \) -type f 2>/dev/null | head -1)
  [ -n "$c" ] && command -v gdb > /dev/null || return 0
  timeout 60 gdb -batch -ex bt -ex 'info registers' -ex 'x/6i $rip' "${AIO_PDC_BIN:-$AIO_PREFIX/bin}/pdc_server" "$c" \
    > "$AIO_OUTDIR/$AIO_CONFIG_ID.pdc_server.bt.txt" 2>&1 || true
  _aio_log "pdc_server dumped core; backtrace in $AIO_OUTDIR/$AIO_CONFIG_ID.pdc_server.bt.txt"
}

# ---------------------------------------------------------------- root-cause data
_aio_has_trace() {  # <kind>: is it in AIO_TRACE (comma list, or all)?
  local t=",${AIO_TRACE:-none},"
  [[ $t == *",all,"* || $t == *",$1,"* ]]
}

# Trace mode: export what the workload / aio_bind.sh need. Kinds that do not apply to this
# config (adios2 for hdf5, gpu without GPUs, ...) are skipped silently.
aio_trace_env() {
  unset AIO_TRACE_DIR AIO_TRACE_PRELOAD AIO_TRACE_GPU AIO_TRACE_ASYNCVOL
  [ "${AIO_TRACE:-none}" != none ] || return 0
  export AIO_TRACE_DIR=$AIO_OUTDIR/trace/$AIO_CONFIG_ID
  mkdir -p "$AIO_TRACE_DIR"
  if _aio_has_trace darshan; then
    # Darshan DXT: per-operation POSIX / MPI-IO (and HDF5 module) trace with timestamps. Our own
    # HDF5 needs a darshan-runtime built against it (build_deps.sh darshan); the system darshan
    # module (Perlmutter) only covers POSIX/MPI-IO of our HDF5 build.
    local lib=${AIO_DARSHAN_LIB:-$AIO_PREFIX/darshan/lib/libdarshan.so}
    if [ -e "$lib" ] || [ "${AIO_DRYRUN:-0}" = 1 ]; then
      export AIO_TRACE_PRELOAD=$lib DXT_ENABLE_IO_TRACE=1 DARSHAN_LOGPATH=$AIO_TRACE_DIR/darshan
      export DARSHAN_MODMEM=${DARSHAN_MODMEM:-64}   # MiB per module; DXT records fill the default 2 MiB fast
      mkdir -p "$DARSHAN_LOGPATH"
    else
      _aio_log "AIO_TRACE darshan: $lib missing (bench/deps/build_deps.sh darshan); skipped"
    fi
  fi
  if _aio_has_trace adios2 && [ "$AIO_DM" = adios2 ]; then
    # BP5 writes <name>.bp/profiling.json (per-rank transport / aggregation timings); copied at the end
    AIO_ADIOS2_PARAMS="${AIO_ADIOS2_PARAMS:+$AIO_ADIOS2_PARAMS;}Profile=On;ProfileUnits=Microseconds"
    export AIO_ADIOS2_PARAMS
  fi
  if _aio_has_trace asyncvol && [ "$AIO_DM" = hdf5 ] && [ "$AIO_MODE" = async ]; then
    # vol-async has no runtime trace switch (v1.9: only compile-time ENABLE_DBG_MSG, which logs
    # every VOL call and background task_fn entry/exit with gettimeofday() on rank 0).
    if [ -d "$AIO_PREFIX/lib/hdf5_plugin_trace" ] || [ "${AIO_DRYRUN:-0}" = 1 ]; then
      export HDF5_PLUGIN_PATH=$AIO_PREFIX/lib/hdf5_plugin_trace AIO_TRACE_ASYNCVOL=1
    else
      _aio_log "AIO_TRACE asyncvol: $AIO_PREFIX/lib/hdf5_plugin_trace missing (build_deps.sh vol-async-trace); skipped"
    fi
  fi
  if _aio_has_trace pdc && [ "$AIO_DM" = pdc ]; then
    # PDC has no runtime timing switch either (PDC_TIMING is a CMake option): use the pdc-timing
    # build (server + client library); servers write pdc_server_{log_rank,timings}_<r>.csv into
    # their cwd ($AIO_DATADIR), clients pdc_client_log_rank_<r>.csv into theirs.
    if [ -x "$AIO_PREFIX/pdc-timing/bin/pdc_server" ] || [ "${AIO_DRYRUN:-0}" = 1 ]; then
      export AIO_PDC_BIN=$AIO_PREFIX/pdc-timing/bin
      export LD_LIBRARY_PATH=$AIO_PREFIX/pdc-timing/lib:$LD_LIBRARY_PATH  # CONFIRM: exe linked with RUNPATH (not RPATH) so this wins
    else
      _aio_log "AIO_TRACE pdc: $AIO_PREFIX/pdc-timing missing (build_deps.sh pdc-timing); skipped"
    fi
  fi
  if _aio_has_trace gpu && [ "${AIO_GPUS_PER_NODE:-0}" -gt 0 ]; then
    case ${AIO_GPU_RUNTIME:-} in
      cuda) export AIO_TRACE_GPU=nsys ;;
      hip)  export AIO_TRACE_GPU=rocprofv3 ;;
    esac
  fi
  _aio_log "AIO_TRACE=$AIO_TRACE -> $AIO_TRACE_DIR"
}

# Copy trace artifacts that tools write next to the data / into cwd.
aio_trace_collect() {
  [ -n "${AIO_TRACE_DIR:-}" ] && [ -d "$AIO_TRACE_DIR" ] || return 0
  local f
  if [ -d "$AIO_DATADIR" ]; then
    while IFS= read -r f; do
      cp "$f" "$AIO_TRACE_DIR/$(basename "$(dirname "$f")").profiling.json" 2>/dev/null
    done < <(find "$AIO_DATADIR" -name profiling.json 2>/dev/null)
    for f in "$AIO_DATADIR"/pdc_server_*.csv; do [ -e "$f" ] && cp "$f" "$AIO_TRACE_DIR/"; done
  fi
  for f in pdc_client_log_rank_*.csv pdc_client_timings_*.csv; do [ -e "$f" ] && mv "$f" "$AIO_TRACE_DIR/"; done
  return 0
}

# Per-node sampler for this config: one process per node of the allocation.
aio_sampler_start() {  # [exe]
  [ "${AIO_SAMPLE:-1}" = 1 ] || return 0
  [ "${_AIO_SAMPLER_CFG:-}" != "$AIO_CONFIG_ID" ] || return 0
  local comm=aio_bench,pdc_server,python,python3
  if [ -n "${1:-}" ] && [[ ",$comm," != *",$(basename "$1"),"* ]]; then comm="$(basename "$1"),$comm"; fi
  export AIO_SAMPLE=1 AIO_SAMPLE_PREFIX=$AIO_OUTDIR/$AIO_CONFIG_ID
  export AIO_SAMPLE_STOP=$AIO_OUTDIR/.sampler-stop.$AIO_CONFIG_ID.$$
  rm -f "$AIO_SAMPLE_STOP"
  local s=(python3 "$AIO_COMMON/sampler.py" --prefix "$AIO_SAMPLE_PREFIX.node{host}" --config "$AIO_CONFIG_ID"
           --comm "${AIO_SAMPLE_COMM:-$comm}" --stop-file "$AIO_SAMPLE_STOP" --gpu-ms 0)
  local cmd=()
  case $AIO_LAUNCHER in
    srun)
      # --overlap: shares CPUs, memory and GRES with every other step (Slurm >= 20.11; CONFIRM it
      # never delays the client/server steps on Perlmutter). GPUs are sampled from
      # inside the client step (aio_bind.sh), where the step's GPUs are visible.
      # no_vni: the sampler uses no network. On 2-node Perlmutter jobs the NIC took two steps with a
      # Slingshot service and refused a third of any size, and PDC needs two (servers, clients).
      cmd=(srun --overlap -N "${SLURM_JOB_NUM_NODES:-$(( AIO_NODES + ${AIO_PDC_SERVER_NODES:-0} ))}"
           --ntasks-per-node=1 -c $(( AIO_CORES_PER_NODE * ${AIO_SMT:-1} )) --network=no_vni
           --cpu-bind=none --kill-on-bad-exit=0 "${s[@]}") ;;  # all CPUs: the sampler pins itself to the last core
    flux)
      # flux exec runs on every broker (node) without allocating resources, so it never delays a
      # `flux run --exclusive` step. CONFIRM: flux exec allowed for users inside a batch instance.
      cmd=(flux exec -r all "${s[@]}") ;;
    *) cmd=("${s[@]}") ;;
  esac
  _aio_log "sampler: ${cmd[*]}"
  _AIO_SAMPLER_CFG=$AIO_CONFIG_ID
  if [ "${AIO_DRYRUN:-0}" = 1 ]; then AIO_SAMPLER_PID=dryrun; return 0; fi
  "${cmd[@]}" > "$AIO_OUTDIR/$AIO_CONFIG_ID.sampler.log" 2>&1 &
  AIO_SAMPLER_PID=$!
}

aio_sampler_stop() {
  [ -n "${AIO_SAMPLER_PID:-}" ] || return 0
  if [ "$AIO_SAMPLER_PID" != dryrun ]; then
    touch "$AIO_SAMPLE_STOP"
    local t=0
    while kill -0 "$AIO_SAMPLER_PID" 2>/dev/null && [ $t -lt 30 ]; do sleep 0.5; t=$((t + 1)); done
    kill -0 "$AIO_SAMPLER_PID" 2>/dev/null && { _aio_log "sampler did not stop; killing"; kill "$AIO_SAMPLER_PID"; sleep 1; }
    wait "$AIO_SAMPLER_PID" 2>/dev/null || true
    rm -f "$AIO_SAMPLE_STOP"
  fi
  AIO_SAMPLER_PID= _AIO_SAMPLER_CFG=
}

# Static environment of the run -> <config>.env.json (binding / sampler summary added at the end)
aio_env_snapshot() {  # [exe]
  [ "${AIO_ENV_SNAPSHOT:-1}" = 1 ] || return 0
  [ "${AIO_DRYRUN:-0}" = 1 ] && return 0
  local mods=$AIO_OUTDIR/.modules.$AIO_CONFIG_ID.$$
  { command -v module >/dev/null 2>&1 && module list 2>&1 || echo "${LOADEDMODULES:-}"; } > "$mods" 2>&1
  timeout 120 python3 "$AIO_COMMON/envsnap.py" snapshot --out "$AIO_OUTDIR/$AIO_CONFIG_ID.env.json" \
    ${1:+--exe "$1"} --modules "$mods" 2>/dev/null || _aio_log "envsnap failed"
  rm -f "$mods"
}

# Close the PDC servers and start new ones on the same data, so that what an earlier launch wrote is
# read from storage and not from the servers' memory. Follow with aio_drop_cache "$AIO_DATADIR".
aio_pdc_restart() {
  [ "$AIO_DM" = pdc ] || return 0
  aio_pdc_stop && AIO_PDC_RESTART=1 aio_pdc_start
}

aio_setup() {
  [ -z "${_AIO_SETUP_DONE:-}" ] || return 0
  mkdir -p "$AIO_OUTDIR"
  rm -rf "$AIO_DATADIR"
  "$AIO_COMMON/stripe.sh" "$AIO_DATADIR" "$(_aio_stripe_count)" "$AIO_STRIPE_SIZE"
  aio_dm_env
  aio_trace_env
  export AIO_BIND_LOG=$AIO_OUTDIR/$AIO_CONFIG_ID.bind.csv
  rm -f "$AIO_BIND_LOG"
  local prev; prev=$(trap -p EXIT | sed -e "s/^trap -- '//" -e "s/' EXIT\$//")
  # shellcheck disable=SC2064
  trap "aio_finalize; ${prev:-:}" EXIT
  trap 'exit 143' TERM; trap 'exit 130' INT
  _AIO_SETUP_DONE=1
  env | grep -E '^(AIO_|HDF5_|ABT_|ADIOS2_|PDC_|HG_|MPICH_|ROMIO_|FI_|SLURM_JOB_ID|FLUX_JOB_ID)' | sort \
    > "$AIO_OUTDIR/$AIO_CONFIG_ID.env"
  aio_env_snapshot "${1:-}"
  aio_sampler_start "${1:-}"
  if [ "$AIO_DM" = pdc ]; then aio_pdc_start || return 1; fi
}

aio_finalize() {
  aio_pdc_stop
  aio_sampler_stop
  if [ -n "${_AIO_SETUP_DONE:-}" ] && [ "${AIO_DRYRUN:-0}" != 1 ]; then
    aio_trace_collect
    python3 "$AIO_COMMON/envsnap.py" bind --out "$AIO_OUTDIR/$AIO_CONFIG_ID.env.json" \
      --bind-log "$AIO_BIND_LOG" --sampler-json "$AIO_OUTDIR/$AIO_CONFIG_ID.node*.sampler.json" 2>/dev/null || true
  fi
  if [ -n "${_AIO_SETUP_DONE:-}" ] && [ "${AIO_KEEP_DATA:-0}" != 1 ]; then
    cd / && rm -rf "$AIO_DATADIR"
  fi
  _AIO_SETUP_DONE=
}

# Drop the page cache of the files below the given directories on every node of the job, so that a
# timed read does not come from memory. AIO_DROP_CACHE=0 turns it off.
aio_drop_cache() {  # <dir>...
  [ "${AIO_DROP_CACHE:-1}" = 1 ] && [ "${AIO_DRYRUN:-0}" != 1 ] || return 0
  local run
  case $AIO_LAUNCHER in
    srun) run=(srun --overlap -N "$SLURM_JOB_NUM_NODES" --ntasks-per-node=1 -c 16 --network=no_vni --cpu-bind=none) ;;
    # flux exec starts one process per node of this instance and needs no free cores (PDC servers hold some)
    flux) run=(flux exec -r all) ;;
    *) return 0 ;;
  esac
  "${run[@]}" python3 "$AIO_COMMON/drop_cache.py" "$@" >&2 || _aio_log "drop_cache failed; reads may come from the page cache"
}

# Run AIO_CMD. Slurm returns a step's NIC resources some seconds after the step ends, longer if it
# was killed; a step that could not be created for lack of them is tried again.
# The last launch's stderr stays in <config>.srun.err (also copied to this shell's stderr).
_aio_run() (
  set +e
  if [ "$AIO_LAUNCHER" != srun ]; then exec "${AIO_CMD[@]}"; fi
  e=$AIO_OUTDIR/$AIO_CONFIG_ID.srun.err
  : > "$e"  # tail -f below must not copy a previous run's lines
  for t in 1 2 3 4 5; do
    "${AIO_CMD[@]}" 2> "$e" &
    p=$!
    tail -n +1 -f --pid=$p "$e" >&2 &
    trap 'kill $p 2>/dev/null' TERM
    wait $p; rc=$?; wait
    grep -q 'Error configuring interconnect' "$e" && [ $t -lt 5 ] || break
    _aio_log "no NIC resources for this step yet; retry $t in 10 s"; sleep 10
  done
  exit $rc
)

aio_launch() {
  local ntasks=
  if [ "${1:-}" = -n ]; then ntasks=$2; shift 2; fi
  [ $# -ge 1 ] || { _aio_log "usage: aio_launch [-n ranks] <exe> [args...]"; return 2; }
  aio_setup "$1" || return 1
  local nodes=$AIO_NODES ppn=$AIO_PPN
  if [ -n "$ntasks" ] && [ "$ntasks" -lt "$ppn" ]; then nodes=1 ppn=$ntasks; fi
  _aio_build_cmd client "$nodes" "$ppn" 0 "$ntasks" -- "$@"
  _aio_log "${AIO_CMD[*]}"
  [ "${AIO_DRYRUN:-0}" = 1 ] && return 0
  if [ "$AIO_DM" != pdc ]; then _aio_run; return; fi
  # If a PDC server dies, its clients wait for it forever: stop them instead of using up the job.
  _aio_run &
  local c=$!
  while kill -0 "$c" 2>/dev/null; do
    if ! kill -0 "$AIO_PDC_PID" 2>/dev/null; then
      sleep 3; kill -0 "$c" 2>/dev/null || break
      _aio_log "pdc_server exited during the run; stopping the clients. Server log:"
      tail -n 8 "$AIO_DATADIR/pdc_server.log" >&2
      cp "$AIO_DATADIR/pdc_server.log" "$AIO_OUTDIR/$AIO_CONFIG_ID.pdc_server.log" 2>/dev/null
      kill "$c" 2>/dev/null; sleep 5; kill -9 "$c" 2>/dev/null
      wait "$c" 2>/dev/null || true
      _aio_pdc_backtrace
      AIO_PDC_PID=
      return 1
    fi
    sleep 1
  done
  wait "$c"
}
