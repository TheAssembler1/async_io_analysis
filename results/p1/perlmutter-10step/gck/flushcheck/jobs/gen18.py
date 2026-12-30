# gpu_dlio HDF5 rerun with AIO_GPU_CKPT_FLUSH_AT_WAIT=1; run on Perlmutter in $PSCRATCH/aio_p1/gflush/jobs
import re, glob, os, sys
P=os.environ['PSCRATCH']+'/aio_p1'
src={}
for f in [f'{P}/s10/jobs/{n}.sbatch' for n in ('g-n1','g-n2','g-n4','g-dlio-n8','g-apps-n16')]+[f'{P}/s32/jobs/g-apps-n32.sbatch']:
    for l in open(f):
        m=re.search(r'AIO_CONFIG_ID=(\S+) ',l)
        if m and l.startswith('( export') and 'bench/gpu/run.sh' in l: src.setdefault(m.group(1),l)
HDR=open(os.path.dirname(os.path.abspath(__file__))+'/hdr.txt').read() if False else None
def hdr(name,N,t,q):
    return f'''#!/bin/bash -l
#SBATCH -J {name}
#SBATCH -N {N}
#SBATCH -C gpu&hbm40g
#SBATCH -q {q}
#SBATCH -t {t}
#SBATCH --exclusive
#SBATCH --network=job_vni
#SBATCH -A m1248_g
#SBATCH -o ./%x-%j.out
#SBATCH --gpus-per-node=4
# gpu_dlio HDF5 rerun: checkpoint flush deferred to ckpt_wait (AIO_GPU_CKPT_FLUSH_AT_WAIT=1), units from the original runs
set -uo pipefail
export AIO_MACHINE=perlmutter AIO_NODE_TYPE=gpu
export AIO_ROOT=$PSCRATCH/aio_p1/build-gflush
export AIO_SCRATCH=$PSCRATCH/aio_p1/gflush
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE
export AIO_OUTDIR=$AIO_SCRATCH/results AIO_CALIB_DIR=$AIO_SCRATCH/calib AIO_GPU_CKPT_FLUSH_AT_WAIT=1
mkdir -p "$AIO_OUTDIR"
STATUS="$AIO_OUTDIR/{name}.status"
run_config() {{
  local runsh=$1 start rc
  start=$(date +%s)
  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"
  bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1
  rc=$?
  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"
  echo "=== $AIO_CONFIG_ID rc=$rc"
}}
'''
def line(cid,rep):
    l=src[cid]
    l=re.sub(r'AIO_CONFIG_ID=(\S+) ',lambda m:f'AIO_CONFIG_ID=F{rep}-{m.group(1)} ',l)
    l=re.sub(r"AIO_BASELINE_ID=(T\S+) ",lambda m:f'AIO_BASELINE_ID=F{rep}-{m.group(1)} ',l)
    return l
def job(name,N,t,q,ids,reps):
    s=hdr(name,N,t,q)
    for r in reps:
        for c in ids: s+=line(c,r)
    open(name+'.sbatch','w').write(s); print(name, N, t, sum(1 for _ in reps)*len(ids),'runs')
if sys.argv[1]=='check':
    job('gf-chk-n1',1,'00:20:00','debug',['T2-0179','T2-0180'],[0])
else:
    job('gf-n8',8,'00:45:00','regular',['T1-0088','T1-0089','T1-0092','T1-0093','T1-0096','T1-0097'],[1,2])
    job('gf-n16',16,'00:30:00','regular',['T1-0088-N16','T1-0089-N16'],[1,2])
    job('gf-n32',32,'00:40:00','regular',['T1-0088-N32','T1-0089-N32'],[1,2])
    job('gf-n4',4,'00:50:00','regular',['T2-0179','T2-0180','T2-0183','T2-0184','T2-0187','T2-0188'],[1,2])
