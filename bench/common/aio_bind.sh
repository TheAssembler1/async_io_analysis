#!/usr/bin/env bash
# Per-process binding wrapper used by aio_launch:  aio_bind.sh client|server <exe> [args...]
# Runs under srun/flux/mpiexec with launcher binding OFF; derives the node's usable cores from
# the inherited CPU mask (so OS-reserved cores on Tuolumne are excluded automatically), carves
# them into per-rank groups and pins this process according to AIO_PLACEMENT:
#
#   group g(r) = AIO_GROUP_CORES consecutive physical cores for local rank r (set by aio_launch)
#   compute cores = first AIO_RANK_CORES cores of the group (main CPU = first hw thread)
#   shared   : async thread (Argobots ES / BP5 writer) on the main CPU
#   smt      : async thread on the SMT sibling of the main CPU
#   reserved : async thread (also PDC's client progress thread) on the next (idle) core of the group
#   PDC servers (role=server), 4/node, server s sits with client rank r = s*PPN/S:
#     shared -> that rank's main CPU; smt -> its sibling; reserved -> an idle core that is not the
#     client progress thread's (see below);
#     server-node -> dedicated node, cores split evenly between servers.
#
# Exports AIO_MAIN_CPU, AIO_ASYNC_CPU, AIO_BIND_CPUS for the workload and, for HDF5 async,
# ABT_SET_AFFINITY="{<main idx>},{<async idx>}" so the async VOL's ES lands on the async CPU
# (Argobots binds the primary ES = calling thread to the first entry; needs Argobots built with
# --enable-affinity, see build_deps.sh). ADIOS2's BP5 writer thread inherits the rank mask
# (main + async CPU); a workload can pin it exactly using AIO_ASYNC_CPU.
# AIO_BIND=off disables pinning; AIO_BIND_VERBOSE=1 prints the decision per process.
set -uo pipefail
role=$1; shift

lr=${SLURM_LOCALID:-${FLUX_TASK_LOCAL_ID:-${OMPI_COMM_WORLD_LOCAL_RANK:-${MPI_LOCALRANKID:-${PALS_LOCAL_RANKID:-${PMI_LOCAL_RANK:-0}}}}}}
gr=${SLURM_PROCID:-${FLUX_TASK_RANK:-${OMPI_COMM_WORLD_RANK:-${PMI_RANK:-${PALS_RANKID:-0}}}}}

host=$(hostname -s 2>/dev/null || hostname)

# Root-cause data (see DESIGN.md "Root-cause data"), applied right before exec:
#  - GPU monitor (sampler.py --gpu-only) on local rank 0 of the client step: it sees the step's GPUs
#  - AIO_TRACE wrappers: LD_PRELOAD (darshan), nsys / rocprofv3 on local rank 0 of each node,
#    async VOL debug trace (stderr of global rank 0 -> trace dir)
wrap=()
if [ "$role" = client ] && [ "$lr" = 0 ] && [ "${AIO_SAMPLE:-0}" = 1 ] && [ "${AIO_GPUS_PER_NODE:-0}" -gt 0 ] \
   && [ -n "${AIO_SAMPLE_PREFIX:-}" ]; then
  python3 "$(dirname "${BASH_SOURCE[0]}")/sampler.py" --gpu-only --prefix "$AIO_SAMPLE_PREFIX.node$host" \
    ${AIO_SAMPLE_STOP:+--stop-file "$AIO_SAMPLE_STOP"} </dev/null >/dev/null 2>&1 &
fi
if [ -n "${AIO_TRACE_DIR:-}" ]; then
  [ -n "${AIO_TRACE_PRELOAD:-}" ] && wrap+=(env "LD_PRELOAD=$AIO_TRACE_PRELOAD${LD_PRELOAD:+:$LD_PRELOAD}")
  if [ "$role" = client ] && [ "$lr" = 0 ] && [ -n "${AIO_TRACE_GPU:-}" ]; then
    case $AIO_TRACE_GPU in
      nsys)  wrap+=(nsys profile --trace=cuda,nvtx,osrt --sample=none --cpuctxsw=none --force-overwrite=true
                    -o "$AIO_TRACE_DIR/nsys.$host.r$gr") ;;
      rocprofv3) wrap+=(rocprofv3 --kernel-trace --memory-copy-trace --output-format csv
                    -d "$AIO_TRACE_DIR/rocprof.$host.r$gr" -o "r$gr" --) ;;  # CONFIRM: rocprofv3 flags on Tuolumne's ROCm
    esac
  fi
  if [ "$role" = client ] && [ "$gr" = 0 ] && [ "${AIO_TRACE_ASYNCVOL:-0}" = 1 ]; then
    # vol-async built with ENABLE_DBG_MSG prints "[ABT DBG] <sec.usec>: entering/leaving [task_fn]" on rank 0
    exec 2> >(tee -a "$AIO_TRACE_DIR/asyncvol.rank0.log" >&2)
  fi
fi

# Slurm gives a multi-node step its own VNI and lists the job VNI second (SLINGSHOT_VNIS=<step>,<job>);
# libfabric's cxi provider uses the first, so PDC servers and clients (two steps) would sit on
# different VNIs and never reach each other. Put the job VNI first.
if [ "${AIO_DM:-}" = pdc ] && [[ ${SLINGSHOT_VNIS:-} =~ ^([0-9]+),([0-9]+)(.*)$ ]]; then
  export SLINGSHOT_VNIS="${BASH_REMATCH[2]},${BASH_REMATCH[1]}${BASH_REMATCH[3]}"
fi

# Marker for bench/common/sampler.py: processes carrying AIO_BIND_ROLE are workload processes
# (exported only right before exec, so helper commands of this script do not carry it).
if [ "${AIO_BIND:-on}" = off ]; then export AIO_BIND_ROLE=$role; exec "${wrap[@]}" "$@"; fi

expand() {  # "0-3,8,10-11" -> "0 1 2 3 8 10 11" (one line, space-separated)
  local IFS=, part out=()
  for part in $1; do
    if [[ $part == *-* ]]; then out+=("$(seq -s ' ' "${part%-*}" "${part#*-}")"); else out+=("$part"); fi
  done
  local IFS=' '; echo "${out[*]}"
}
allowed=$(expand "$(awk '/^Cpus_allowed_list/{print $2}' /proc/self/status)")
declare -A seen=()
cores=()      # representative (lowest) hw thread of each usable physical core, sorted
declare -A sib=()
for c in $allowed; do
  f=/sys/devices/system/cpu/cpu$c/topology/thread_siblings_list
  if [ -r "$f" ]; then sl=$(expand "$(cat "$f")"); else sl=$c; fi
  first=${sl%% *}
  [ -n "${seen[$first]:-}" ] && continue
  seen[$first]=1
  cores+=("$first")
  # sibling thread that is also in our allowed set
  s2=; for t in $sl; do [ "$t" != "$first" ] && [[ " $allowed " == *" $t "* ]] && { s2=$t; break; }; done
  sib[$first]=$s2
done
IFS=$'\n' cores=($(printf '%s\n' "${cores[@]}" | sort -n)); unset IFS
# Drop the cores the machine profile reserves for system daemons (AIO_SYS_CORES, Tuolumne)
if [ -n "${AIO_SYS_CORES:-}" ]; then
  keep=(); for c in "${cores[@]}"; do [[ ",$AIO_SYS_CORES," == *",$c,"* ]] || keep+=("$c"); done
  [ ${#keep[@]} -gt 0 ] && cores=("${keep[@]}")
fi
ncores=${#cores[@]}

ppn=${AIO_PPN:-1}
G=${AIO_GROUP_CORES:-$(( ncores / ppn > 0 ? ncores / ppn : 1 ))}
K=${AIO_RANK_CORES:-1}
pl=${AIO_PLACEMENT:-shared}
warn() { echo "aio_bind[$gr@$(hostname -s)]: $*" >&2; }

core_at() { local i=$1; [ "$i" -lt "$ncores" ] || { warn "core index $i >= $ncores usable cores"; i=$((i % ncores)); }; echo "${cores[$i]}"; }

# Index of the first core of local rank r's group. With AIO_SOCKETS=D > 1, ranks and groups are
# split evenly over the D equal blocks of cores, so groups do not straddle or skip sockets.
D=${AIO_SOCKETS:-1}; { [ $((ppn % D)) = 0 ] && [ $((ncores % D)) = 0 ] && [ $((ppn / D * G)) -le $((ncores / D)) ]; } || D=1
rps=$(( ppn / D ))
base_of() { echo $(( $1 / rps * (ncores / D) + $1 % rps * G )); }
# k-th core of rank r's socket that no client group uses ("" if there is none; the node's last core
# is the sampler's)
spare_of() { local i=$(( $1 / rps * (ncores / D) + rps * G + $2 )); [ $i -lt $(( ($1 / rps + 1) * (ncores / D) )) ] && [ $i -lt $((ncores - 1)) ] && echo $i; }

if [ "$role" = client ]; then
  base=$(base_of "$lr")
  main=$(core_at "$base")
  mask=$main
  for ((k = 1; k < K; k++)); do mask+=",$(core_at $((base + k)))"; done
  async=$main
  # PDC too: its client library starts a progress thread per transfer that busy-polls the NIC until
  # the transfer ends. On the rank's own core it takes half of the CPU (Halo compute 4.4x).
  if [ "${AIO_MODE:-async}" = async ]; then
    case $pl in
      smt)      if [ -n "${sib[$main]}" ]; then async=${sib[$main]}; mask+=",$async"; else warn "no SMT sibling for cpu $main; async thread shares the core"; fi ;;
      reserved) if [ "$G" -gt "$K" ]; then async=$(core_at $((base + K))); mask+=",$async"; else warn "group of $G cores has no idle core for reserved placement"; fi ;;
    esac
  fi
else  # PDC server
  S=${AIO_PDC_SERVERS_PER_NODE:-4}
  if [ "$pl" = server-node ]; then
    Gs=$(( ncores / S > 0 ? ncores / S : 1 ))
    main=$(core_at $(( lr * Gs )))
  else
    r=$(( lr * ppn / S )); base=$(base_of "$r"); sp=$(spare_of "$r" "$(( lr % (S > D ? (S + D - 1) / D : 1) ))"); cm=$(core_at "$base")
    case $pl in
      shared)   main=$cm ;;
      smt)      main=${sib[$cm]:-$cm}; [ -n "${sib[$cm]}" ] || warn "no SMT sibling for cpu $cm" ;;
      # base+K belongs to the client's progress thread: take the next core of the group, or, when
      # groups are too small (Tuolumne: 2 cores), a spare core of the same socket.
      *)        if [ "$G" -gt $((K + 1)) ]; then main=$(core_at $((base + K + 1)))
                elif [ -n "$sp" ]; then main=$(core_at "$sp")
                elif [ "$G" -gt "$K" ]; then warn "PDC server shares the core of a client progress thread"; main=$(core_at $((base + K))); else warn "no idle core in group for PDC server"; main=$cm; fi ;;
    esac
  fi
  mask=$main async=$main
fi

export AIO_MAIN_CPU=$main AIO_ASYNC_CPU=$async AIO_BIND_CPUS=$mask
# The node sampler (sampler.py) pins itself to AIO_SAMPLE_CPU or the last usable physical core;
# no workload thread should share it (profiling overhead must stay off the measured cores).
if [ "${AIO_SAMPLE:-0}" = 1 ]; then
  hk=${AIO_SAMPLE_CPU:-${cores[$((ncores - 1))]}}
  [[ ",$mask," == *",$hk,"* ]] && warn "binding $mask includes the sampler's cpu $hk (set AIO_SAMPLE_CPU or AIO_SAMPLE=0)"
fi
if [ "$role" = client ] && [ "${AIO_DM:-}" = hdf5 ] && [ "${AIO_MODE:-}" = async ]; then
  # Argobots ids are indices into the process's initial cpuset (sorted mask), not CPU numbers.
  # Primary ES (main thread) -> the compute cores; ES 1 (async VOL progress) -> async CPU.
  sorted=($(tr , '\n' <<< "$mask" | sort -n | uniq))
  idx() { local i; for i in "${!sorted[@]}"; do [ "${sorted[$i]}" = "$1" ] && { echo "$i"; return; }; done; echo 0; }
  prim=$(idx "$main")
  for ((k = 1; k < K; k++)); do prim+=",$(idx "$(core_at $((base + k)))")"; done
  export ABT_SET_AFFINITY="{$prim},{$(idx "$async")}"
fi
# GPU selection when the launcher did not already restrict visibility (one GPU per rank).
# CONFIRM: GPU<->NUMA/core affinity (rank r's core group vs GPU r) on Perlmutter GPU and Tuolumne nodes.
if [ "${AIO_GPUS_PER_NODE:-0}" -gt 0 ] && [ "$role" = client ] && [ "${AIO_GPU_BIND:-1}" = 1 ]; then
  d=$(( lr % AIO_GPUS_PER_NODE ))
  case ${AIO_GPU_RUNTIME:-} in
    cuda) # unset, or the whole list of the node (srun --gpu-bind=none): take one
          [ "${AIO_GPU_REVERSE:-0}" = 1 ] && d=$(( AIO_GPUS_PER_NODE - 1 - d ))
          case ${CUDA_VISIBLE_DEVICES:-,} in
            *,*) IFS=, read -r -a gpus <<< "${CUDA_VISIBLE_DEVICES:-}"; export CUDA_VISIBLE_DEVICES=${gpus[$d]:-$d} ;;
          esac ;;
    hip)  [ -n "${ROCR_VISIBLE_DEVICES:-}${HIP_VISIBLE_DEVICES:-}" ] || export ROCR_VISIBLE_DEVICES=$d ;;
  esac
fi
[ "${AIO_BIND_VERBOSE:-0}" = 1 ] && warn "role=$role local=$lr placement=$pl group=$G usable_cores=$ncores mask=$mask main=$main async=$async${ABT_SET_AFFINITY:+ ABT_SET_AFFINITY=$ABT_SET_AFFINITY}"
# Binding actually applied, one line per process (folded into <config>.env.json by launch.sh)
if [ -n "${AIO_BIND_LOG:-}" ]; then
  printf '%s,%s,%s,%s,%s,%s,"%s","%s",%s,"%s"\n' "$host" "$role" "$gr" "$lr" "$pl" "$main" "$async" "$mask" \
    "$ncores" "${ABT_SET_AFFINITY:-}" >> "$AIO_BIND_LOG" 2>/dev/null || true
fi
export AIO_BIND_ROLE=$role
exec taskset -c "$mask" "${wrap[@]}" "$@"
