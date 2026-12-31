import pandas as pd, numpy as np
pd.set_option('display.width',300); pd.set_option('display.max_columns',60); pd.set_option('display.max_rows',500)
D='/home/ta1/src/async_io_analysis-bench/results/p1/perlmutter-10step/'
s=pd.read_csv(D+'p1_perlmutter_10step.summary.csv')
m=pd.read_csv(D+'p1_perlmutter_10step.csv',low_memory=False).set_index('Config ID')
x=s[(s.nodes==16)&(s.workload.str.contains('VPIC-IO'))&(s.planned_ratio=='2:1')&~s.workload.str.contains('BD-CATS')]
cols=['rank_max_compute_s','compute_alone_s','io_issue_s','io_wait_s','main_cpu_s_compute','bg_cpu_s_compute','bg_cpu_s_io','main_cpu_s_io','ivcsw_compute','vcsw_io','adios_begin_step_s','adios_puts_s','adios_end_step_s','io_memcpy_bytes','kernel_bw_node_gbs','kernel_bw_alone_node_gbs','ipc_compute','llc_miss_per_kinst_compute']
rows=[]
for _,r in x.iterrows():
    out={'workload':r.workload.split(' +')[0],'ppn':r.ranks_per_node,'mib_per_rank':r.mib_per_rank,'dm':r.data_manager}
    for mode,cid in (('sync',r.sync_id),('async',r.async_id)):
        st=pd.read_csv(D+'runs/%s.steps.csv'%cid).iloc[1:-1]
        for c in cols:
            if c in st and st[c].notna().any(): out[f'{mode}_{c}']=st[c].mean()
        out[f'{mode}_id']=cid
        out[f'{mode}_wall_s']=m.loc[cid,'job_wall_s']
    out['raw_compute']=r.raw_compute_s; out['sync_step']=r.sync_steady_mean_s; out['async_step']=r.async_steady_mean_s; out['speedup']=r.speedup_steady
    out['sync_io']=r.sync_steady_mean_s-r.raw_compute_s
    rows.append(out)
t=pd.DataFrame(rows)
t.to_pickle('/tmp/claude-1000/-home-ta1-src-async-io-analysis/bb9d6498-c0a7-5b9f-818f-12794dafca1e/scratchpad/t.pkl')
for w in ['DGEMM','STREAM','Halo']:
  print(w)
  print(t[t.workload==w].sort_values(['dm','ppn'])[['dm','ppn','sync_io','sync_io_issue_s','sync_io_wait_s','async_io_issue_s','async_io_wait_s','async_rank_max_compute_s','raw_compute','async_bg_cpu_s_compute','async_bg_cpu_s_io','async_main_cpu_s_compute','async_ivcsw_compute','sync_bg_cpu_s_compute','async_adios_puts_s','async_adios_end_step_s','async_adios_begin_step_s','sync_adios_end_step_s','speedup']].round(3).to_string())
