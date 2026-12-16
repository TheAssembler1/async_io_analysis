#!/bin/bash
# probe_steps.sh: inside a 2-node allocation, can two whole-node job steps (the PDC
# servers and the application) run at the same time, and with which options?
#   salloc -N 2 -C cpu -q interactive -t 15 --network=job_vni scripts/perlmutter/probe_steps.sh
try() { # try LABEL SERVER_OPTS...: a server-like step in the background, then an app-like step
  local label=$1; shift
  srun --overlap -N 2 --ntasks-per-node=4 --cpu-bind=none "$@" sleep 40 &
  local bg=$!
  sleep 8
  if timeout 60 srun --overlap -N 2 --ntasks-per-node=32 -c 8 --cpu-bind=none true 2> /tmp/probe.$$; then r=ok; else r="FAIL: $(sort -u /tmp/probe.$$ | head -2 | tr '\n' ' ')"; fi
  kill $bg 2> /dev/null; wait $bg 2> /dev/null
  echo "$label: $r"
}
try "servers -c 2 (before)" -c 2
try "servers -c 64 (now)" -c 64
try "servers -c 64 --network=depth=1" -c 64 --network=job_vni,depth=1
try "servers -c 64 --network=depth=2" -c 64 --network=job_vni,depth=2
rm -f /tmp/probe.$$
