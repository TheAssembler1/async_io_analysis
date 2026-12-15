#!/bin/bash
# stacks.sh: what every thread of the benchmark processes on this node is doing,
# for a run that hung.  launch.run() starts it on every node before killing the run.
# Per thread: state (R running, S sleeping), CPU ticks used during 5 s, the CPU it
# last ran on and where it sleeps in the kernel; this tells a spin from a wait and
# needs no ptrace.  Then gdb backtraces, where ptrace is allowed.
host=$(hostname)
pids=$(pgrep -u "$(id -u)" -x 'aio_bench|kprofile|kprofile_gpu|pdc_server|close_server|sw4' | head -48)
snap() { for t in $(for p in $pids; do echo /proc/$p/task/*; done); do
  read -r -a a < <(sed 's/^.*) //' "$t/stat" 2> /dev/null) || continue
  echo "${t#/proc/} $((a[11] + a[12])) state=${a[0]} cpu=${a[36]} comm=$(cat "$t/comm") wchan=$(cat "$t/wchan" 2> /dev/null)"
done; }
declare -A t0
while read -r k ticks rest; do t0[$k]=$ticks; done < <(snap)
sleep 5
echo "=== $host: threads (pid/task/tid, CPU ticks in 5 s of 500 possible)"
snap | while read -r k ticks rest; do echo "$k ticks_5s=$((ticks - ${t0[$k]:-$ticks})) $rest"; done
for pid in $pids; do
  echo "=== $host pid $pid $(tr '\0' ' ' < /proc/$pid/cmdline | cut -c1-120)"
  timeout 60 gdb -p "$pid" -batch -nx -ex 'set pagination off' -ex 'thread apply all bt 25' 2>&1 |
    grep -E '^Thread|^#|ptrace|denied' | sed -E 's/ 0x[0-9a-f]+ in / /' | head -400
done
