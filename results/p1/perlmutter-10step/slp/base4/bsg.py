import csv,statistics as st,sys,os
sys.path.insert(0,os.path.expandvars("$PSCRATCH/aio_p1/build-slp/bench/common"))
from collect import pdc_shutdown
for dm in ("adios2","pdc"):
    r=list(csv.DictReader(open(f"BSG-IO-{dm}-N4.csv")))[-1]; print(f"base {dm}: t_io_step {float(r['t_io_step']):.3f}")
def L(c):
    S=list(csv.DictReader(open(c+".steps.csv"))); d=[float(s["t_step_end"])-float(s["t_step_start"]) for s in S]
    return sum(d), st.mean(d[1:-1]), float(list(csv.DictReader(open(c+".csv")))[-1]["t_alone"])
for b,B in (("hdf5","H"),("adios2","A"),("pdc","P")):
    for r in ("2","0.5","0.1"):
        s=f"BSG{B}-GD-r{r}-{b}-s-N4"; a=f"BSG{B}-GD-r{r}-{b}-a-N4"
        (ts,ss,al),(ta,sa,_)=L(s),L(a)
        cs=float(pdc_shutdown(".",s).get("pdc_close_server_s") or 0); ca=float(pdc_shutdown(".",a).get("pdc_close_server_s") or 0)
        extra=f" | +close {cs:.1f}/{ca:.1f} -> {(ts+cs)/(ta+ca):.2f}" if b=="pdc" else ""
        print(f"base {b} r{r}: compute {al:.2f}  run {ts:.1f}/{ta:.1f} = {ts/ta:.2f}  steady {ss/sa:.2f}{extra}")
