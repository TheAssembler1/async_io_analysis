#!/bin/bash
# perf stat (own process, user+kernel not needed) around one rank
exec perf stat -x, -e "$PERF_EV" -o "$OUT.r${SLURM_PROCID}.perf" -- "$@"
