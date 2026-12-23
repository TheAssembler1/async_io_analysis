import csv,math,random,statistics as st,collections,sys
def neighbors(p,NPX,NPY,NPZ):
    xy=p%(NPX*NPY); y=xy//NPX; x=xy%NPX; z=p//(NPX*NPY); o=[]
    if y: o.append(p-NPX)
    if y<NPY-1: o.append(p+NPX)
    if x: o.append(p-1)
    if x<NPX-1: o.append(p+1)
    if z: o.append(p-NPX*NPY)
    if z<NPZ-1: o.append(p+NPX*NPY)
    return o
def corr(x,y):
    mx,my=st.mean(x),st.mean(y); sx=math.sqrt(sum((a-mx)**2 for a in x)); sy=math.sqrt(sum((b-my)**2 for b in y))
    return sum((a-mx)*(b-my) for a,b in zip(x,y))/(sx*sy)
def ols(y,x):
    mx,my=st.mean(x),st.mean(y); b=sum((a-mx)*(c-my) for a,c in zip(x,y))/sum((a-mx)**2 for a in x); return [c-(my+b*(a-mx)) for a,c in zip(x,y)],b
G=collections.defaultdict(list)
for r in csv.DictReader(open('halo_ranks_neighbors.csv')): G[(r['run'],r['config'],r['mode'],r['ratio'])].append(r)
random.seed(1)
print('run,config,ratio,step_wall_mean,exch_mean,bg_mean,slope_exch_on_own_bg,r(resid,mean_nb_bg),r(resid,mean_random_bg),r(resid,same_node_mean_bg),r(stepmean_exch,stepmean_bg)')
for k,rows in G.items():
    if k[2]!='async': continue
    bg={(int(r['step']),int(r['rank'])):float(r['bg_cpu_s']) for r in rows}
    host={int(r['rank']):r['host'] for r in rows}
    n=max(host)+1; byhost=collections.defaultdict(list)
    for p,h in host.items(): byhost[h].append(p)
    ex=[float(r['exchange_s']) for r in rows]; own=[float(r['bg_cpu_s']) for r in rows]
    res,b=ols(ex,own)
    nb=[st.mean(bg[(int(r['step']),q)] for q in neighbors(int(r['rank']),8,8,4)) for r in rows]
    rnd=[st.mean(bg[(int(r['step']),random.randrange(n))] for _ in range(5)) for r in rows]
    sh=[st.mean(bg[(int(r['step']),q)] for q in byhost[r['host']] if q!=int(r['rank'])) for r in rows]
    steps=sorted({int(r['step']) for r in rows})
    se=[st.mean(float(r['exchange_s']) for r in rows if int(r['step'])==s) for s in steps]
    sb=[st.mean(float(r['bg_cpu_s']) for r in rows if int(r['step'])==s) for s in steps]
    print(','.join([k[0],k[1],k[3],f"{st.mean(float(r['compute_s']) for r in rows):.2f}",f'{st.mean(ex):.2f}',f'{st.mean(own):.2f}',f'{b:.2f}',f'{corr(res,nb):.3f}',f'{corr(res,rnd):.3f}',f'{corr(res,sh):.3f}',f'{corr(se,sb):.3f}']))
