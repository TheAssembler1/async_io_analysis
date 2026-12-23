#!/bin/bash
# AIO_BENCH_EXE wrapper: samples the call stack of ranks 0 (writer) and 8 (non-writer) with gdb every 0.5 s
REAL=$HOME/async_io_analysis/src/aio_bench
r=${SLURM_PROCID:-0}; TD=$TRACE_DIR/$AIO_CONFIG_ID; mkdir -p "$TD"
case $r in 0|8) ;; *) exec "$REAL" "$@" ;; esac
"$REAL" "$@" & pid=$!
( sleep 3; while kill -0 $pid 2>/dev/null; do
    echo "=== $(date +%s.%N)"; timeout 20 gdb -p $pid -batch -nx -ex "set pagination off" -ex "thread apply all bt 30" 2>/dev/null | grep -E "^#|^Thread"
    sleep 0.5; done ) > "$TD/gdb.r$r.txt" 2>&1 &
wait $pid
