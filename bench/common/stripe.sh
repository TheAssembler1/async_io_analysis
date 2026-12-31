#!/usr/bin/env bash
# Apply the fixed Lustre layout to an output directory (I-O Config sheet).
#   stripe.sh <dir> <stripe_count> [stripe_size=16M]
# Skips quietly (exit 0) when the directory is not on Lustre or `lfs` is missing.
# Records the resulting layout in <dir>/.stripe.
set -euo pipefail
dir=$1 count=$2 size=${3:-16M}
mkdir -p "$dir"
fstype=$(stat -f -c %T "$dir" 2>/dev/null || echo unknown)
if ! command -v lfs >/dev/null 2>&1 || [ "$fstype" != lustre ]; then
  echo "stripe.sh: $dir is on '$fstype' (not Lustre or no lfs): striping skipped" | tee "$dir/.stripe" >&2
  exit 0
fi
lfs setstripe -c "$count" -S "$size" "$dir"
lfs getstripe -d "$dir" > "$dir/.stripe" 2>&1 || true
echo "stripe.sh: $dir -> count=$count size=$size" >&2
