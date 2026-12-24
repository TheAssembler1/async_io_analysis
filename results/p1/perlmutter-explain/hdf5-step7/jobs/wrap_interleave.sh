#!/bin/bash
exec numactl --interleave=all "$HOME/async_io_analysis/src/aio_bench" "$@"
