"""One row per figure point from the per-node steps. python3 bgtab.py bg_steps.csv.gz points.csv > bg_write_span.csv"""
import csv,gzip,sys,collections,statistics as st
P={(r['run'],r['config']):r for r in csv.DictReader(open(sys.argv[2]))}
D=collections.defaultdict(lambda:collections.defaultdict(list))   # (run,cfg) -> (step) -> nodes
for r in csv.DictReader(gzip.open(sys.argv[1],'rt')):
    p=P[(r['run'],r['config'])]
    if r['cls']==('main' if p['mode']=='sync' else 'bg'): D[(r['run'],r['config'])][int(r['step'])].append(r)
G=collections.defaultdict(dict)
for k,s in D.items():
    p=P[k]; q=[s[i] for i in range(1,9) if i in s]   # steady steps 2-9
    G[(p['kernel'],p['series'],int(p['nodes']),int(p['ppn']),p['dm'])][(k[0],p['mode'])]=dict(
        first=st.mean(float(min(n,key=lambda x:x['node'])['t99_s']) for n in q),
        last=st.mean(max(float(x['t99_s']) for x in n) for n in q), lo=min(max(float(x['t99_s']) for x in n) for n in q), hi=max(max(float(x['t99_s']) for x in n) for n in q),
        gb=st.mean(sum(float(x['gb']) for x in n) for n in q), nn=min(len(n) for n in q), ns=len(q),
        io=st.mean(float(n[0]['io_issue_s'])+float(n[0]['io_wait_s']) for n in q), iss=st.mean(float(n[0]['io_issue_s']) for n in q), comp=st.mean(float(n[0]['compute_s']) for n in q))
w=csv.writer(sys.stdout,lineterminator='\n')
w.writerow('kernel series nodes ppn dm runs sync_io_s sync_write_done_s async_write_done_s async_done_run_min_s async_done_run_max_s async_done_step_min_s async_done_step_max_s async_done_first_node_s async_issue_s async_compute_s async_step_gb nodes_with_data steady_steps'.split())
f=lambda v:'%.2f'%v
for k in sorted(G):
    a=[v for (r,m),v in sorted(G[k].items()) if m=='async']; s=[v for (r,m),v in sorted(G[k].items()) if m=='sync']
    if not a: print('no async',k,file=sys.stderr); continue
    m=lambda l,c:f(st.mean(x[c] for x in l)) if l else ''
    w.writerow([*k,len(a),m(s,'io'),m(s,'last'),m(a,'last'),f(min(x['last'] for x in a)),f(max(x['last'] for x in a)),f(min(x['lo'] for x in a)),f(max(x['hi'] for x in a)),m(a,'first'),m(a,'iss'),m(a,'comp'),m(a,'gb'),min(x['nn'] for x in a),min(x['ns'] for x in a)])
