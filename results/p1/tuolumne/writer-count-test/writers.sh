#!/bin/bash -l
# raw sync write time per step vs writers per node (8 nodes, 256 MiB/rank, 3 steps, Halo + VPIC-IO at 0.1:1)
B=/p/lustre5/$USER/aio_p1
export AIO_ROOT=$B/rtest AIO_MACHINE=tuolumne AIO_SCRATCH=$B/scratch-writers AIO_OUTDIR=$B/results-writers
export AIO_BENCH_EXE=$B/code/src/aio_bench AIO_TIER=S AIO_SAMPLE=0 AIO_COUNTERS=0
export AIO_WORKLOAD='Halo + VPIC-IO' AIO_MODE=sync AIO_NODES=8 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS=3 AIO_RATIO=0.1:1
mkdir -p $AIO_OUTDIR
run() { # dm writers rep
  local pl=shared e=(); [ $1 = pdc ] && pl=reserved
  [ $1 = hdf5 ] && e=(AIO_STRIPE_COUNT=$((8*$2)))
  [ $1 = adios2 ] && e=("AIO_ADIOS2_PARAMS=AsyncWrite=false;NumAggregators=$((8*$2));BufferChunkSize=128Mb;AggregationType=TwoLevelShm")
  [ -s $B/results-writers/units ] && e+=(AIO_UNITS_FILE=$B/results-writers/units)
  local id=W-$1-$2-r$3; s=$(date +%s)
  env "${e[@]}" AIO_CONFIG_ID=$id AIO_DM=$1 AIO_PLACEMENT=$pl timeout 400 bash $AIO_ROOT/bench/synthetic/run.sh > $AIO_OUTDIR/$id.log 2>&1
  echo "$id rc=$? $(( $(date +%s)-s ))s"
  [ -s $B/results-writers/units ] || cp $(ls $AIO_OUTDIR/calib/*.units.csv | head -1) $B/results-writers/units
}
for c in "hdf5 1" "hdf5 2" "hdf5 4" "adios2 1" "adios2 2" "adios2 4" "pdc 4"; do run $c 1; done
for c in "pdc 4" "adios2 4" "adios2 2" "adios2 1" "hdf5 4" "hdf5 2" "hdf5 1"; do run $c 2; done
echo ALL_DONE
