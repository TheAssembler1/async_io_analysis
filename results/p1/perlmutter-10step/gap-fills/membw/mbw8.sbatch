#!/bin/bash -l
#SBATCH -J mbw-n8 -N 8 -C cpu -q debug -t 00:15:00 -A m2621 --exclusive -o %x-%j.out
# Memory traffic of each kernel alone, 8 nodes x 32 ranks, perf stat (core events; DF uncore is not allowed)
export OMP_NUM_THREADS=1
B=$HOME/async_io_analysis; W=$PSCRATCH/aio_p1/mbw/build/bench/synthetic/waitloop/waitloop; O=$PSCRATCH/aio_p1/mbw/n8; mkdir -p $O
EV=ls_any_fills_from_sys.mem_io_local,ls_dmnd_fills_from_sys.mem_io_local,l2_pf_miss_l2_l3,l2_pf_miss_l2_hit_l3,ls_any_fills_from_sys.mem_io_remote,cycles,instructions,task-clock
for k in stream dgemm halo; do
 srun -N8 -n256 --ntasks-per-node=32 -c8 --cpu-bind=none env AIO_PPN=32 AIO_PLACEMENT=shared AIO_MODE=sync PERF_EV="$EV" OUT=$O/$k \
   $B/bench/common/aio_bind.sh client $PSCRATCH/aio_p1/mbw/pw.sh $W --kernel $k --steps 3 --tsteps 1 --comp-s 20 --active-s 0 --configs base --out $O/$k --tag $k > $O/$k.log 2>&1
done
