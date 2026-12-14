#!/bin/bash
# Batch script for both schedulers: job.sh <script in scripts/eval> [args].
# AIO_ROOT comes from the submitting shell, since schedulers run a copy of this file.
source "${AIO_ROOT:?}/scripts/eval/env.sh"
cd "$AIO_ROOT" || exit 1
echo "$(date) $(hostname) $EVAL_MACHINE: $*"
python3 "scripts/eval/$@"
rc=$?
python3 scripts/eval/paper_table.py
echo "exit code $rc"
exit $rc
