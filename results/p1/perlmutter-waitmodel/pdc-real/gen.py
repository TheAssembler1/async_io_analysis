#!/usr/bin/env python3
"""Job scripts for the real-system polling sweeps (pdc-real/ and ../hdf5-real/).

1 Perlmutter CPU node, DGEMM + VPIC-IO, 32 ranks, 256 MiB per rank, 2:1, 6 steps, HDF5-sync calibration of
the earlier wait-model PDC sweep (../pdc/, compute alone 13.43 s). Every setting runs twice: beside DGEMM, and
beside a sleep of the same length (AIO_KERNEL_FORCE=sleep: the I/O and its waiting threads have the cores to
themselves, with the same timeline). PDC runs log the client hand-off (AIO_PDC_XFER_LOG). HDF5 async runs
preload the sched_yield shim (bench/common/yield_sleep.c) through the ys_exe.sh wrapper.

  gen.py <outdir> [smoke]          pilot (6 steps, PDC split over 3 jobs) or smoke test
  gen.py <outdir> full <rep>       repeat <rep> of the full sweep: 10 steps, one job per system (all settings of
                                   that system on one node), run order shuffled with seed <rep>; IDs r<rep>-...
"""
import os, random, sys

W = '$PSCRATCH/aio_p1/wm2'
HEAD = """#!/bin/bash -l
#SBATCH -J {name} -N 1 -C cpu -q {q} -t {t} -A m2621 --exclusive --network=job_vni -o ./%x-%j.out
# {desc}
set -uo pipefail
export AIO_STAGE=job AIO_MACHINE=perlmutter AIO_NODE_TYPE=cpu AIO_ROOT=$PSCRATCH/aio_p1/root-wm
export AIO_SCRATCH=$PSCRATCH/aio_p1/wm2/scratch AIO_RESULTS=$PSCRATCH/aio_p1/wm2/{resdir}
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_RESULTS; mkdir -p "$AIO_OUTDIR" "$AIO_SCRATCH"
export AIO_BENCH_EXE=$PSCRATCH/aio_p1/wm2/ys_exe.sh YS_REAL=$PSCRATCH/aio_p1/build-xferlog/src/aio_bench
export YS_LIB=$AIO_ROOT/bench/common/libyieldsleep.so
STATUS=$AIO_OUTDIR/{name}.status
C=$PSCRATCH/aio_p1/wm2/results/calib
run() {{  # <id> <dm> <mode> <placement> <kernel: dgemm|sleep> [VAR=value ...]
  ( id=$1 dm=$2 mode=$3 pl=$4 k=$5; shift 5
    export AIO_CONFIG_ID=$id AIO_TIER=WM2 AIO_WORKLOAD="DGEMM + VPIC-IO" AIO_KERNEL=dgemm AIO_PATTERN=vpic AIO_DM=$dm AIO_MODE=$mode AIO_DIRECTION=write AIO_DIRECTION_LABEL=Write AIO_PLACEMENT=$pl AIO_NODE_TYPE=cpu AIO_NODES=1 AIO_PDC_SERVER_NODES=0 AIO_PDC_SERVERS_PER_NODE=4 AIO_PPN=32 AIO_MIB_PER_RANK=256 AIO_STEPS={steps} AIO_RATIO=2:1 AIO_REGIME="Full overlap" AIO_SCALING=Weak AIO_BASELINE_ID= AIO_IS_BASELINE=0 AIO_PRIORITY=P1 AIO_SAMPLE=1 AIO_COUNTERS=1
    export AIO_UNITS_FILE=$C/perlmutter-dgemm-vpic-N1xP32-256m-r2to1.units.csv
    if [ "$k" = sleep ]; then export AIO_KERNEL_FORCE=sleep AIO_UNITS_FILE=$C/sleep-dgemm-vpic-N1xP32.units.csv; fi
    [ "$dm" = pdc ] && export AIO_PDC_XFER_LOG=$AIO_OUTDIR/$id.xfer.csv
    for kv in "$@"; do export "$kv"; done
    [ "${{AIO_YS_ON:-0}}" = 1 ] && export AIO_YS_LOG=$AIO_OUTDIR/$id.ys.csv && rm -f "$AIO_YS_LOG"
    s=$(date +%s); echo "=== $id ($dm $mode $pl $k $*)"
    bash "$AIO_ROOT/bench/synthetic/run.sh" > "$AIO_OUTDIR/$id.log" 2>&1; rc=$?
    echo "$id,$rc,$s,$(date +%s)" >> "$STATUS"; echo "=== $id rc=$rc" )
}}
"""

# client / server loop settings: (label, "<timeout ms> <sleep us>")
LOOPS = [('spin', '0 0'), ('s10us', '0 10'), ('s100us', '0 100'), ('s1ms', '0 1000'), ('s10ms', '0 10000'),
         ('upstream', 'upstream')]
# HDF5 shim settings: (label, sleep ns per replaced yield, every k-th yield); None = no shim (pure yield)
SHIM = [('spin', None, None), ('y10us', 10000, 1), ('y100us', 100000, 1), ('y1ms', 1000000, 1),
        ('y10ms', 10000000, 1), ('y100us-k10', 100000, 10), ('y1ms-k10', 1000000, 10)]


def job(name, q, t, desc, lines, steps=6, resdir='results'):
    return HEAD.format(name=name, q=q, t=t, desc=desc, steps=steps, resdir=resdir) + '\n'.join(lines) + '\n'


def pdc_lines(p):
    L = both(f'{p}P-sync-sh', 'pdc', 'sync', 'shared') + both(f'{p}P-sync-rs', 'pdc', 'sync', 'reserved')
    for lab, v in LOOPS:
        L += both(f'{p}P-cl-{lab}-sh', 'pdc', 'async', 'shared', f'AIO_PDC_CLIENT_PROGRESS={v}')
    for lab, v in LOOPS:
        if lab != 's1ms':  # = P-cl-s1ms-sh (both loops at the shared default)
            L += both(f'{p}P-sv-{lab}-sh', 'pdc', 'async', 'shared', f'AIO_PDC_SERVER_PROGRESS={v}')
    for lab, v in LOOPS:
        L += both(f'{p}P-sv-{lab}-rs', 'pdc', 'async', 'reserved', f'AIO_PDC_SERVER_PROGRESS={v}')
    return L


def hdf5_lines(p):
    L = both(f'{p}H-sync-sh', 'hdf5', 'sync', 'shared', 'AIO_YS_ON=1', 'AIO_YS_SLEEP_NS=0')
    for lab, ns, k in SHIM:
        if ns is None:
            L += both(f'{p}H-{lab}-sh', 'hdf5', 'async', 'shared', 'AIO_YS_ON=1', 'AIO_YS_SLEEP_NS=0')
        else:
            L += both(f'{p}H-{lab}-sh', 'hdf5', 'async', 'shared', 'AIO_YS_ON=1', f'AIO_YS_SLEEP_NS={ns}',
                      f'AIO_YS_EVERY={k}')
    return L


def both(prefix, dm, mode, pl, *kv):
    kvs = ' '.join(f'"{x}"' for x in kv)
    return [f'run {prefix}-dgemm {dm} {mode} {pl} dgemm {kvs}'.rstrip(),
            f'run {prefix}-sleep {dm} {mode} {pl} sleep {kvs}'.rstrip()]


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    jobs = {}
    if len(sys.argv) > 3 and sys.argv[2] == 'full':
        rep = int(sys.argv[3])
        for sysname, lines, t in (('pdc', pdc_lines(f'r{rep}-'), '06:30:00'), ('hdf5', hdf5_lines(f'r{rep}-'), '03:00:00')):
            random.Random(1000 * rep + len(sysname)).shuffle(lines)
            n = f'wm2f-{sysname}-r{rep}'
            jobs[n] = job(n, 'regular', t, f'full sweep repeat {rep}, {sysname}, 10 steps, shuffled order (seed {rep})',
                          lines, steps=10, resdir='full')
    elif len(sys.argv) > 2 and sys.argv[2] == 'smoke':
        L = []
        L += [f'run S-h5-sync-dgemm hdf5 sync shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=0"']
        L += [f'run S-h5-y100us-dgemm hdf5 async shared dgemm "AIO_YS_ON=1" "AIO_YS_SLEEP_NS=100000"']
        L += [f'run S-pdc-srvspin-sleep pdc async shared sleep "AIO_PDC_SERVER_PROGRESS=0 0"']
        jobs['wm2-smoke'] = job('wm2-smoke', 'debug', '00:25:00', 'smoke: shim count/sleep, sleep kernel, server spin',
                                L, steps=3)
    else:
        # PDC client loop, shared placement (client progress thread and servers on the ranks' cores)
        L = both('P-sync-sh', 'pdc', 'sync', 'shared')
        for lab, v in LOOPS:
            L += both(f'P-cl-{lab}-sh', 'pdc', 'async', 'shared', f'AIO_PDC_CLIENT_PROGRESS={v}')
        jobs['wm2-pdc-client'] = job('wm2-pdc-client', 'regular', '01:15:00',
                                     'PDC client progress loop sweep, shared, server at the shared default (0 ms, 1 ms)', L)
        # PDC server loop, shared (s1ms = the shared default, run in the client job as P-cl-s1ms-sh)
        L = []
        for lab, v in LOOPS:
            if lab == 's1ms':
                continue
            L += both(f'P-sv-{lab}-sh', 'pdc', 'async', 'shared', f'AIO_PDC_SERVER_PROGRESS={v}')
        jobs['wm2-pdc-server-sh'] = job('wm2-pdc-server-sh', 'regular', '01:00:00',
                                        'PDC server progress loop sweep, shared cores, client at default (0 ms, 1 ms)', L)
        # PDC server loop, reserved (servers and client thread on their own cores)
        L = both('P-sync-rs', 'pdc', 'sync', 'reserved')
        for lab, v in LOOPS:
            L += both(f'P-sv-{lab}-rs', 'pdc', 'async', 'reserved', f'AIO_PDC_SERVER_PROGRESS={v}')
        jobs['wm2-pdc-server-rs'] = job('wm2-pdc-server-rs', 'regular', '01:15:00',
                                        'PDC server progress loop sweep, reserved cores, client at default (0 ms, 1 ms)', L)
        # HDF5: vol-async thread waits in Cray MPICH (sched_yield every turn); the shim turns yields into sleeps
        L = both('H-sync-sh', 'hdf5', 'sync', 'shared', 'AIO_YS_ON=1', 'AIO_YS_SLEEP_NS=0')
        for lab, ns, k in SHIM:
            if ns is None:
                L += both(f'H-{lab}-sh', 'hdf5', 'async', 'shared', 'AIO_YS_ON=1', 'AIO_YS_SLEEP_NS=0')
            else:
                L += both(f'H-{lab}-sh', 'hdf5', 'async', 'shared', 'AIO_YS_ON=1', f'AIO_YS_SLEEP_NS={ns}',
                          f'AIO_YS_EVERY={k}')
        jobs['wm2-hdf5'] = job('wm2-hdf5', 'regular', '01:45:00',
                               'HDF5 async, sched_yield shim sweep (vol-async thread), shared core', L)
    for n, s in jobs.items():
        open(os.path.join(out, n + '.sbatch'), 'w').write(s)
        print(n, s.count('\nrun '))


if __name__ == '__main__':
    main()
