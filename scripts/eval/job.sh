#!/bin/bash
# Batch script for both schedulers: job.sh <script in scripts/eval> [args].
# AIO_ROOT comes from the submitting shell, since schedulers run a copy of this file.
source "${AIO_ROOT:?}/scripts/eval/env.sh"
cd "$AIO_ROOT" || exit 1
echo "$(date) $(hostname) $EVAL_MACHINE: $*"
python3 -u "scripts/eval/$@"   # -u: a job killed at its time limit still shows what failed
rc=$?
case $1 in characterize.py) python3 scripts/eval/paper_table.py ;; run_p1.py) python3 scripts/eval/breakdown.py > /dev/null ;; esac
echo "exit code $rc"
exit $rc
