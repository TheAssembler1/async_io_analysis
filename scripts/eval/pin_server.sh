#!/bin/sh
# pin_server.sh CPU,CPU,... command: run one task per entry, each on its CPU.
i=${SLURM_LOCALID:-${FLUX_TASK_LOCAL_ID:-${MPI_LOCALRANKID:?no local rank}}}
cpu=$(echo "$1" | cut -d, -f$((i + 1)))
shift
[ -n "$cpu" ] || { echo "no CPU for local server $i"; exit 1; }
echo "server task $i on $(hostname) CPU $cpu"
exec taskset -c "$cpu" "$@"
