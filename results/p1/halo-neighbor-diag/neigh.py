import csv,sys,math,statistics as st
def dims(n):
    # MPI_Dims_create(n,3): balanced, non-increasing
    best=None
    for a in range(1,n+1):
        if n%a: continue
        for b in range(1,n//a+1):
            if (n//a)%b: continue
            c=n//a//b; d=sorted([a,b,c],reverse=True)
            k=(d[0]-d[2],d)
            if best is None or k<best: best=k
    return best[1]
def corr(x,y):
    mx,my=st.mean(x),st.mean(y); sx=math.sqrt(sum((a-mx)**2 for a in x)); sy=math.sqrt(sum((b-my)**2 for b in y))
    return sum((a-mx)*(b-my) for a,b in zip(x,y))/(sx*sy) if sx and sy else float('nan')
def load(f):
    R={}
    for r in csv.DictReader(open(f)):
        R[(int(r['step']),int(r['rank']))]=r
    return R
def neighbors(p,NPX,NPY,NPZ):
    xy=p%(NPX*NPY); y=xy//NPX; x=xy%NPX; z=p//(NPX*NPY); o=[]
    if y: o.append(p-NPX)
    if y<NPY-1: o.append(p+NPX)
    if x: o.append(p-1)
    if x<NPX-1: o.append(p+1)
    if z: o.append(p-NPX*NPY)
    if z<NPZ-1: o.append(p+NPX*NPY)
    return o
out=csv.writer(open(sys.argv[1],'w'))
out.writerow(['run','config','mode','ratio','step','rank','host','stencil_s','exchange_s','bg_cpu_s','compute_s','own_load_s','max_neighbor_load_s','neighbor_excess_s'])
summ=[]
for tag,cfg,mode,ratio,f in [x.split(':') for x in sys.argv[2:]]:
    R=load(f); steps=sorted({s for s,_ in R}); n=len({p for _,p in R}); NPX,NPY,NPZ=dims(n)
    rows=[]
    for s in steps:
        if s in (steps[0],steps[-1]): continue  # steady steps only
        for p in range(n):
            r=R[(s,p)]; st_=float(r['halo_stencil_s']); ex=float(r['halo_mpi_s']); bg=float(r['bg_cpu_s_compute']); cp=float(r['compute_s'])
            # "load" = time a rank is busy before it can send: stencil wall (includes CPU stolen by its own bg thread on a shared core)
            rows.append([tag,cfg,mode,ratio,s,p,r['host'],st_,ex,bg,cp])
    load_={(r[4],r[5]):r[7] for r in rows}
    for r in rows:
        nb=[load_[(r[4],q)] for q in neighbors(r[5],NPX,NPY,NPZ)]
        m=max(nb); r+= [r[7],m,max(0,m-r[7])]
        out.writerow([f'{v:.6f}' if isinstance(v,float) else v for v in r])
    ex=[r[8] for r in rows]; stn=[r[7] for r in rows]; bg=[r[9] for r in rows]; exc=[r[13] for r in rows]
    summ.append((tag,cfg,mode,ratio,f'{NPX}x{NPY}x{NPZ}',len(rows),st.mean(stn),st.mean(ex),st.mean(bg),corr(ex,stn),corr(ex,bg),corr(ex,exc)))
print('run,config,mode,ratio,grid,n,mean_stencil_s,mean_exchange_s,mean_bg_cpu_s,r(exchange,own_stencil),r(exchange,own_bg_cpu),r(exchange,neighbor_excess)')
for s in summ: print(','.join(x if isinstance(x,str) else (str(x) if isinstance(x,int) else f'{x:.3f}') for x in s))
