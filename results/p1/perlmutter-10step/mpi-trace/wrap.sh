#!/bin/bash
# AIO_BENCH_EXE wrapper: traces ranks 0 (writer) and 8 (non-writer) of a T2-0073 -trace run.
REAL=$HOME/async_io_analysis/src/aio_bench
r=${SLURM_PROCID:-0}; TD=$TRACE_DIR/$AIO_CONFIG_ID; mkdir -p "$TD"
ev=cycles; [ "$(cat /proc/sys/kernel/perf_event_paranoid)" -gt 1 ] && ev=cycles:u
case "$TRACE_KIND:$r" in
  perf:0|perf:8) exec perf record -F 499 -g -e $ev -o "$TD/perf.r$r.data" -- "$REAL" "$@" 2> >(cat > "$TD/perf.r$r.stderr" >&2) ;;
  strace:8)      exec strace -f -c -o "$TD/strace_c.r8.txt" "$REAL" "$@" ;;
  stracett:8)    exec strace -f -tt -T -e trace=sched_yield,ioctl,futex,poll,ppoll,nanosleep,clock_nanosleep,process_vm_readv,process_vm_writev,epoll_wait,epoll_pwait,read,write,pwrite64,pread64,openat,close,fsync -o "$TD/strace_tt.r8.txt" "$REAL" "$@" ;;
esac
exec "$REAL" "$@"
