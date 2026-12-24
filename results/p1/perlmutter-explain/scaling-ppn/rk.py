import csv,sys,statistics as st,collections
for cid in sys.argv[1:]:
    rows=list(csv.DictReader(open(cid+'.ranks.csv')))
    steps=sorted({int(r['step']) for r in rows}); ss=set(steps[1:-1])
    per=collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows:
        if int(r['step']) in ss:
            for k in ('bg_cpu_s_compute','rank_max_compute_s','compute_s','io_issue_s','io_wait_s','adios_puts_s','adios_begin_step_s','adios_end_step_s','main_cpu_s_compute','wchar'):
                if k in r and r[k]!='': per[int(r['rank'])][k].append(float(r[k]))
    keys=[k for k in ('bg_cpu_s_compute','compute_s','rank_max_compute_s','io_issue_s','io_wait_s','adios_puts_s','adios_begin_step_s','main_cpu_s_compute') if any(k in per[0] for _ in [0])]
    m={rk:{k:st.mean(v) for k,v in d.items()} for rk,d in per.items()}
    n=len(m)
    print(cid,'ranks',n,'cols',list(rows[0].keys())[:12] if cid==sys.argv[1] else '')
    for k in keys:
        vals=sorted(((m[r].get(k,0),r) for r in m),reverse=True)
        print('  %-20s max %.3f (rank %d) top8 %s median %.3f min %.3f'%(k,vals[0][0],vals[0][1],[r for _,r in vals[:8]],st.median([v for v,_ in vals]),vals[-1][0]))
