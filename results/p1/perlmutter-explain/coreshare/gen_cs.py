# Core-sharing test (coordinator, Dec 25 16:41Z; Noah chose it instead of the strong-sweep repeat).
#  A: launcher default binding (AIO_LAUNCH_BIND=launcher: srun -c 8 --cpu-bind=cores, no aio_bind), 32 ranks/node,
#     same configs and s10 8-node calibration as T1-0008..11-N8 (DGEMM) and T1-0058..61-N8 (Halo).
#  B: full node. B-sh: 128 ranks/node, 64 MiB/rank, async thread on its rank's core (aio_bind shared);
#     B-rs: 64 ranks/node, 128 MiB/rank, async thread on the rank's second core (aio_bind reserved), same total work
#     (DGEMM units x2 per rank; Halo: the same units, each on a 2x larger grid). B-sh units calibrated in the job.
#  check: 1 node, 3 steps, one run per layout, AIO_BIND_VERBOSE=1.
import re,os,random
S="../../s10/jobs"; B=os.path.dirname(os.path.abspath(__file__))
def lines(f): return open(f).read().split("\n")
def split(src):
    hdr=[];body=[];tail=[]
    for l in lines(src):
        if l.startswith("( export"): body.append(l)
        elif body: tail.append(l)
        else: hdr.append(l)
    return hdr,body,tail
H,DG,T=split(S+"/w-dgemm-n8.sbatch"); _,HA,_=split(S+"/w-halo-n8.sbatch")
tmpl={}
for l in DG+HA:
    c=re.search(r"AIO_CONFIG_ID=(\S+)",l)[1]
    m={"T1-0008-N8":("dg","h5","sync"),"T1-0009-N8":("dg","h5","async"),"T1-0010-N8":("dg","ad","sync"),"T1-0011-N8":("dg","ad","async"),
       "T1-0058-N8":("ha","h5","sync"),"T1-0059-N8":("ha","h5","async"),"T1-0060-N8":("ha","ad","sync"),"T1-0061-N8":("ha","ad","async")}.get(c)
    if m: tmpl[m]=l
assert len(tmpl)==8
CAL="$AIO_OUTDIR/calib"
def mk(k,dm,mode,lay,rep,nodes=8,steps=10,units=None,extra=""):
    l=tmpl[(k,dm,mode)]; cid="CS%s-%s-%s-%s-%s"%(lay,k,dm,mode,rep)
    base="CS%s-%s-%s-sync-%s"%(lay,k,dm,rep) if mode=="async" else ""
    l=re.sub(r"AIO_CONFIG_ID=\S+","AIO_CONFIG_ID="+cid,l)
    l=re.sub(r"AIO_BASELINE_ID=\S+","AIO_BASELINE_ID="+(base or "''"),l)
    l=l.replace("AIO_NODES=8 ","AIO_NODES=%d "%nodes).replace("AIO_STEPS=10 ","AIO_STEPS=%d "%steps)
    if lay=="A": extra+=" AIO_LAUNCH_BIND=launcher"
    if lay=="Bsh": l=l.replace("AIO_PPN=32 ","AIO_PPN=128 ").replace("AIO_MIB_PER_RANK=256 ","AIO_MIB_PER_RANK=64 ")
    if lay=="Brs": l=l.replace("AIO_PPN=32 ","AIO_PPN=64 ").replace("AIO_MIB_PER_RANK=256 ","AIO_MIB_PER_RANK=128 ")
    if lay=="Brs" and mode=="async": l=l.replace("AIO_PLACEMENT=shared ","AIO_PLACEMENT=reserved ")
    if units: extra+=" AIO_UNITS_FILE="+units
    # B and X use root-cs (sampler: no rejection cache, found at 128 ranks/node in cs-check; X: srun --whole)
    if lay in ("Bsh","Brs") and "AIO_ROOT=" not in extra: extra+=" AIO_ROOT=$PSCRATCH/aio_p1/root-cs"
    return l.replace("; run_config"," AIO_BIND_VERBOSE=1"+extra+"; run_config")
def hdr(name,nodes,wall,note):
    h="\n".join(H)
    h=re.sub(r"#SBATCH -J \S+","#SBATCH -J "+name,h); h=re.sub(r"#SBATCH -N \d+","#SBATCH -N %d"%nodes,h)
    h=re.sub(r"#SBATCH -t \S+","#SBATCH -t "+wall,h); h=re.sub(r"#SBATCH -A \S+","#SBATCH -A m1248",h)
    h=re.sub(r"STATUS=\"\$AIO_OUTDIR/[^\"]+\"","STATUS=\"$AIO_OUTDIR/%s.status\""%name,h)
    return re.sub(r"# selected configs:.*","# core-sharing test: "+note,h)
def write(name,h,body):
    os.makedirs(B+"/jobs",exist_ok=True)
    open(B+"/jobs/"+name+".sbatch","w").write(h+"\n"+"\n".join(body)+"\n"+"\n".join(T)); print(name,len(body))
U32="%s/perlmutter-%%s-vpic-N8xP32-256m-r2to1.units.csv"%CAL
# units for B-rs: the B-sh calibration with DGEMM units x2 (Halo: unchanged, the grid is 2x larger)
def derive(k):
    src="%s/perlmutter-%s-vpic-N8xP128-64m-r2to1.units.csv"%(CAL,{"dg":"dgemm","ha":"halo"}[k]); dst="%s/brs-%s.units.csv"%(CAL,k)
    f=2 if k=="dg" else 1
    return ("[ -s %s ] || awk -F, -v OFS=, 'NR==1{for(i=1;i<=NF;i++) if($i==\"units\") u=i; print; next} {$u=$u*%d; print}' %s > %s"%(dst,f,src,dst),dst)
# check (1 node, 3 steps)
chk=[mk("dg","h5","async","A","chk",1,3,U32%"dgemm"),mk("ha","ad","async","A","chk",1,3,U32%"halo"),
     mk("dg","h5","async","Bsh","chk",1,3,U32%"dgemm"),mk("dg","h5","async","Brs","chk",1,3,U32%"dgemm"),
     mk("ha","ad","async","Bsh","chk",1,3,U32%"halo"),mk("ha","h5","async","Brs","chk",1,3,U32%"halo")]
write("cs-check",hdr("cs-check",1,"00:40:00","1-node binding check"),chk)
for rep in (1,2,3):
    random.seed(4000+rep); body=[]
    pairs=[(k,dm) for k in ("dg","ha") for dm in ("h5","ad")]; random.shuffle(pairs)
    for k,dm in pairs: body+= [mk(k,dm,"sync","A","r%d"%rep),mk(k,dm,"async","A","r%d"%rep)]
    write("csA-r%d"%rep,hdr("csA-r%d"%rep,8,"01:15:00","A, launcher binding, repeat %d"%rep),body)
    # B (built, not submitted unless approved): B-sh sync HDF5 first per kernel (calibrates), then the rest
    body=[]
    for k in ("dg","ha"):
        body+=[mk(k,"h5","sync","Bsh","r%d"%rep),mk(k,"h5","async","Bsh","r%d"%rep),mk(k,"ad","sync","Bsh","r%d"%rep),mk(k,"ad","async","Bsh","r%d"%rep)]
        cmd,dst=derive(k); body.append(cmd)
        body+=[mk(k,dm,mode,"Brs","r%d"%rep,units=dst) for dm in ("h5","ad") for mode in ("sync","async")]
    write("csB-r%d"%rep,hdr("csB-r%d"%rep,8,"02:30:00","B, full node, repeat %d"%rep),body)
# X ("few cores given up", coordinator 16:47Z): DGEMM, 120 ranks/node, 68 MiB/rank (8160 vs 8192 MiB/node),
# each rank's main thread on its own core, all threads it starts on the spare core of its NUMA domain (8 spare
# cores, one per domain; root-cs aio_bind placement "spare" + libspare_affinity.so). Units = B-sh units x 128/120.
RCS="$PSCRATCH/aio_p1/root-cs"
def mkx(dm,mode,rep,nodes=8,steps=10,units=None):
    l=mk("dg",dm,mode,"X",rep,nodes,steps,units,extra=" AIO_ROOT="+RCS)
    return l.replace("AIO_PPN=32 ","AIO_PPN=120 ").replace("AIO_MIB_PER_RANK=256 ","AIO_MIB_PER_RANK=68 ").replace("AIO_PLACEMENT=shared ","AIO_PLACEMENT=spare ")
write("cs-check2",hdr("cs-check2",1,"00:30:00","1-node binding check, layout X"),
      [mkx("h5","async","chk",1,3,U32%"dgemm"),mkx("ad","async","chk",1,3,U32%"dgemm"),mkx("h5","sync","chk",1,3,U32%"dgemm")])
xs="%s/perlmutter-dgemm-vpic-N8xP128-64m-r2to1.units.csv"%CAL; xd="%s/x-dg.units.csv"%CAL
body=["[ -s %s ] || awk -F, -v OFS=, 'NR==1{for(i=1;i<=NF;i++) if($i==\"units\") u=i; print; next} {$u=$u*128/120; print}' %s > %s"%(xd,xs,xd)]
for rep in (1,2):
    for dm in ("h5","ad"): body+=[mkx(dm,"sync","r%d"%rep,units=xd),mkx(dm,"async","r%d"%rep,units=xd)]
write("csX",hdr("csX",8,"01:30:00","X, few cores given up, 2 repeats"),body)
write("cs-check3",hdr("cs-check3",1,"00:30:00","1-node re-check: B-sh sampler coverage, X whole-node binding"),
      [mk("dg","h5","async","Bsh","chk3",1,3,U32%"dgemm"),mkx("h5","async","chk3",1,3,U32%"dgemm"),mkx("ad","async","chk3",1,3,U32%"dgemm")])
