#!/bin/bash
# Submit the synthetic P1 runs: one job per workload and node count.
#   ./run_p1.sh perlmutter [workload:nodes ...]
#   ./run_p1.sh tuolumne   [workload:nodes ...]
#   ./run_p1.sh wsl halo            small test, runs right here
#   ./run_p1.sh table               time breakdown of everything measured so far
# Without a list: all of P1 for that machine.  DRY=1 only prints the commands.
# Optional: ACCOUNT, QOS / QUEUE, TIME (minutes), ARGS (extra run_p1.py arguments).
# A job that ran out of time continues where it stopped when submitted again.
# Build first with ./run_characterization.sh <machine>.
set -uo pipefail
export AIO_ROOT=$(cd "$(dirname "$0")" && pwd)
cd "$AIO_ROOT" || exit 1
m=${1:-}
[ $# -gt 0 ] && shift
heat="dgemm:16 stream:16 halo:16 vpic:16"
case $m in
  perlmutter) list=${*:-$heat bdcats:16 restart:16 halo:1 halo:4 halo:64 allreduce:1 allreduce:4 allreduce:16 allreduce:64} ;;
  tuolumne) list=${*:-$heat} ;;
  wsl) list=${*:-halo} ;;
  table) exec python3 scripts/eval/breakdown.py ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
export EVAL_MACHINE=$m
source scripts/eval/env.sh
[ "${DRY:-0}" = 1 ] || [ -x "$EVAL_BENCH" ] || { echo "$EVAL_BENCH is missing: run ./run_characterization.sh $m first"; exit 1; }
LOGS=$AIO_ROOT/results/eval/p1/$m/logs
[ "${DRY:-0}" = 1 ] || mkdir -p "$LOGS"
for item in $list; do
  w=${item%%:*} n=${item##*:}
  [ "$n" = "$w" ] && n=1
  # The 1 to 64 node scaling runs use two placements; 16 nodes has them all.
  place=()
  [ "$w" = halo ] && [ "$n" != 16 ] && [ "$m" != wsl ] && place=(--placements shared,reserved)
  # --dms and --placements in ARGS decide whether PDC servers need nodes of their own.
  total=$(cd scripts/eval && python3 -c '
import sys, run_p1
w, n, place, args = sys.argv[1], int(sys.argv[2]), sys.argv[3] or None, sys.argv[4].split()
opt = lambda k: args[args.index(k) + 1] if k in args[:-1] else None
print(run_p1.total_nodes(w, n, opt("--placements") or place, opt("--dms")))' "$w" "$n" "${place[1]:-}" "${ARGS:-}") || exit 1
  args=(run_p1.py --workload "$w" --nodes "$n" "${place[@]}" ${ARGS:-})
  case $m in
    perlmutter) cmd=(sbatch -J "p1_${w}_n$n" -A "${ACCOUNT:-m2621}" -C cpu -q "${QOS:-regular}" -N "$total" -t "${TIME:-300}" --exclusive
      --network=job_vni -o "$LOGS/${w}_n$n.%j.out" scripts/eval/job.sh "${args[@]}") ;;
    tuolumne) cmd=(flux batch --job-name="p1_${w}_n$n" ${ACCOUNT:+-B "$ACCOUNT"} -q "${QUEUE:-pbatch}" -N "$total" -t "${TIME:-300}m" --exclusive
      --output="$LOGS/${w}_n$n.{{id}}.out" scripts/eval/job.sh "${args[@]}") ;;
    wsl) cmd=(scripts/eval/job.sh "${args[@]}") ;;
  esac
  if [ "${DRY:-0}" = 1 ]; then echo "${cmd[*]}"; else "${cmd[@]}"; fi
done
