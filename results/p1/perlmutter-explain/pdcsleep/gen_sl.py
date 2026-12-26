# PDC servers on reserved cores, sleeping loop check (coordinator relay 17:05Z, Noah: "Yes go ahead").
# Each point: sync + async with the busy upstream server loop (as the originals) and with AIO_PDC_SERVER_PROGRESS
# "0 1000" (0 ms timeout + 1 ms sleep), 10 steps, 2 repeats, s10 8-node calibration. One job, 8 nodes.
import re,os
S="../../s10/jobs"; B=os.path.dirname(os.path.abspath(__file__))
def split(src):
    hdr=[];body=[];tail=[]
    for l in open(src).read().split("\n"):
        if l.startswith("( export"): body.append(l)
        elif body: tail.append(l)
        else: hdr.append(l)
    return hdr,body,tail
H,DG,T=split(S+"/w-dgemm-n8.sbatch"); _,HA,_=split(S+"/w-halo-n8.sbatch")
by={re.search(r"AIO_CONFIG_ID=(\S+)",l)[1]:l for l in DG+HA}
points=[("T1-0024","T1-0025"),("T1-0074","T1-0075"),("T1-0018","T1-0019"),("T1-0068","T1-0069"),("T1-0012-N8","T1-0013-N8")]
def mk(orig,loop,rep,base):
    l=by[orig]; cid="SL-%s-%s-r%d"%(orig,loop,rep)
    l=re.sub(r"AIO_CONFIG_ID=\S+","AIO_CONFIG_ID="+cid,l)
    l=re.sub(r"AIO_BASELINE_ID=\S+","AIO_BASELINE_ID="+(("SL-%s-%s-r%d"%(base,loop,rep)) if base else "''"),l)
    assert "AIO_PLACEMENT=reserved " in l
    if loop=="sleep": l=l.replace("; run_config"," AIO_PDC_SERVER_PROGRESS='0 1000'; run_config")
    return l
body=[]
for rep in (1,2):
    for i,(s,a) in enumerate(points):
        loops=("busy","sleep") if (i+rep)%2 else ("sleep","busy")
        for lp in loops: body+=[mk(s,lp,rep,None),mk(a,lp,rep,s)]
h="\n".join(H)
h=re.sub(r"#SBATCH -J \S+","#SBATCH -J pdc-sleep",h); h=re.sub(r"#SBATCH -t \S+","#SBATCH -t 02:15:00",h)
h=re.sub(r"#SBATCH -A \S+","#SBATCH -A m1248",h); h=re.sub(r"STATUS=\"\$AIO_OUTDIR/[^\"]+\"","STATUS=\"$AIO_OUTDIR/pdc-sleep.status\"",h)
h=re.sub(r"# selected configs:.*","# PDC reserved-core servers: busy upstream loop vs 0 ms + 1 ms sleep",h)
os.makedirs(B+"/jobs",exist_ok=True)
open(B+"/jobs/pdc-sleep.sbatch","w").write(h+"\n"+"\n".join(body)+"\n"+"\n".join(T)); print(len(body),"configs")
