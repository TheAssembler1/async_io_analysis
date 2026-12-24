import csv,sys,glob,collections
for cid in sys.argv[1:]:
    fs=sorted(glob.glob(cid+'.nodenid*.threads.csv'))
    tot=collections.Counter(); cnt=collections.Counter(); tmin=1e30;tmax=0
    for f in fs:
        for r in csv.DictReader(open(f)):
            k=(r['role'],r['comm'])
            tot[k]+=float(r['cpu_s'] or 0); cnt[k]+=1
            tmin=min(tmin,float(r['first_t'])); tmax=max(tmax,float(r['last_t']))
    n=len(fs)
    print(cid,'nodes_sampled',n,'span %.0f s'%(tmax-tmin))
    for k,v in sorted(tot.items(),key=lambda x:-x[1])[:8]:
        print('   %-30s threads/node %6.1f cpu_s/node %8.1f'%(k,cnt[k]/n,v/n))
