# compact per-point table: every run, with mean and min-max. python3 scaletab.py <summary.csv> > weak.csv
import csv,sys,statistics as st,collections
g=collections.defaultdict(list)
for r in csv.DictReader(open(sys.argv[1])): g[(r['workload'],int(r['nodes']),r['data_manager'],r['placement'])].append(r)
w=csv.writer(sys.stdout,lineterminator='\n')
w.writerow('workload nodes data_manager placement run_a_speedup run_b_speedup mean min max sync_steady_s async_steady_s raw_compute_s async_compute_s speedup_total_mean'.split())
f=lambda rs,c:'%.3f'%st.mean(float(r[c]) for r in rs)
for k in sorted(g):
    rs=sorted(g[k],key=lambda r:r['async_id']); v=[float(r['speedup_steady']) for r in rs]
    w.writerow([*k,*['%.3f'%x for x in v],*['']*(2-len(v)),'%.3f'%st.mean(v),'%.3f'%min(v),'%.3f'%max(v),f(rs,'sync_steady_mean_s'),f(rs,'async_steady_mean_s'),f(rs,'raw_compute_s'),f(rs,'async_compute_steady_s'),f(rs,'speedup_total')])
