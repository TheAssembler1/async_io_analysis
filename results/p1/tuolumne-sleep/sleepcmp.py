# sleep against DGEMM (Halo for the 1-8 node reads) at every point: sleepcmp.py <sleep summary> <10-step summary> <scale summary> <fixed-compute summary>
import csv,sys,re
L=lambda f:list(csv.DictReader(open(f)))
sl,ten,sc,fc,raw10,steps10=map(L,sys.argv[1:])
# DGEMM HDF5 reserved at 16 nodes (N16-T1-0089) has no row in the 10-step summary (its baseline is T1-0107): add it
y=next(r for r in ten if r['workload']=='DGEMM + VPIC-IO' and r['sync_id']=='T1-0107' and r['data_manager']=='HDF5')
q=[r for r in steps10 if r['config']=='N16-T1-0089' and 1<=int(r['step'])<=8]
assert len(q)==8
dur=lambda r:float(r['t_step_end'])-float(r['t_step_start'])
m8=lambda f:sum(map(f,q))/8
tot=lambda c:float(next(r for r in raw10 if r['Config ID']==c)['t_total'])
ten.append(dict(y,placement='Reserved core',async_steady_mean_s=m8(dur),async_compute_steady_s=m8(lambda r:float(r['rank_max_compute_s'])),speedup_steady=float(y['sync_steady_mean_s'])/m8(dur),speedup_total=tot('T1-0107')/tot('N16-T1-0089')))
k=lambda r:(r['nodes'],r['ranks_per_node'],r['mib_per_rank'],r['planned_ratio'],r['data_manager'],r['placement'])
def ix(rows,w): 
    d={}
    for r in rows:
        if r['workload']==w: d.setdefault(k(r),[]).append(r)
    return d
D={'w10':ix(ten,'DGEMM + VPIC-IO'),'wsc':ix(sc,'DGEMM + VPIC-IO'),'wfc':ix(fc,'DGEMM + VPIC-IO'),'rd':ix(ten,'DGEMM + BD-CATS-IO'),'rh':ix(ten,'Halo + BD-CATS-IO')}
def figure(i,r):
    if 'BD-CATS' in r['workload']: return 'reads_16n' if r['nodes']=='16' else 'reads_weak'
    if '-F' in i: return 'fixed_compute'
    if '-S0' in i: return 'weak'
    if i.startswith('SLN16'): return 'ratios_16n'
    if '-T2-' in i: return 'strong_16n'
    return 'placement_8n' if re.search(r'T1-010[0-5]$',i) else 'heatmap_8n'
w=csv.writer(sys.stdout,lineterminator='\n')
w.writerow('figure pattern nodes ranks_per_node mib_per_rank ratio data_manager placement sleep_s sleep_async_compute_s sync_io_s sleep_sync_step_s sleep_async_step_s sleep_speedup_steady sleep_speedup_total ref_kernel ref_run ref_runs ref_raw_compute_s ref_async_compute_s ref_sync_step_s ref_async_step_s ref_speedup_steady ref_speedup_total sleep_io_left_s ref_io_left_s ref_compute_growth_s async_id'.split())
for r in sorted(sl,key=lambda r:(figure(r['async_id'],r),int(r['nodes']),int(r['ranks_per_node']),float(r['mib_per_rank']),-float(r['planned_ratio'].split(':')[0]),r['data_manager'],r['placement'])):
    i=r['async_id']; f=figure(i,r); kk=k(r)
    src=[('wfc','DGEMM')] if f=='fixed_compute' else [('rd','DGEMM')] if f=='reads_16n' else [('rh','Halo')] if f=='reads_weak' else [('w10','DGEMM'),('wsc','DGEMM')]
    m=None
    for s,n in src:
        m=D[s].get(kk)
        if m: break
    x='' if not m else m
    g=lambda c:'' if not m else '%.3f'%(sum(float(q[c]) for q in m)/len(m))
    f3=lambda c:'%.3f'%float(r[c])
    io=f3('raw_io_s')
    w.writerow([f,'read' if 'BD-CATS' in r['workload'] else 'write',*kk,f3('raw_compute_s'),f3('async_compute_steady_s'),io,f3('sync_steady_mean_s'),f3('async_steady_mean_s'),f3('speedup_steady'),f3('speedup_total'),n if m else '',s if m else '',len(m) if m else 0,g('raw_compute_s'),g('async_compute_steady_s'),g('sync_steady_mean_s'),g('async_steady_mean_s'),g('speedup_steady'),g('speedup_total'),'%.3f'%(float(r['async_steady_mean_s'])-float(r['async_compute_steady_s'])),'%.3f'%(float(g('async_steady_mean_s'))-float(g('async_compute_steady_s'))) if m else '','%.3f'%(float(g('async_compute_steady_s'))-float(g('raw_compute_s'))) if m else '',i])
