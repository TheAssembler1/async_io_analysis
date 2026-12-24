import pandas as pd
t=pd.read_pickle('/tmp/claude-1000/-home-ta1-src-async-io-analysis/bb9d6498-c0a7-5b9f-818f-12794dafca1e/scratchpad/t.pkl')
D='/home/ta1/src/async_io_analysis-bench/results/p1/perlmutter-10step/'
s=pd.read_csv(D+'p1_perlmutter_10step.summary.csv').set_index('async_id')
agg={'HDF5':2,'ADIOS2':4,'PDC':4}
o=pd.DataFrame()
o['workload']=t.workload; o['data_manager']=t.dm; o['ranks_per_node']=t.ppn; o['mib_per_rank']=t.mib_per_rank
o['writers_per_node']=[min(p,agg[d]) if d!='PDC' else 4 for d,p in zip(t.dm,t.ppn)]
o['ranks_per_writer']=[p/min(p,agg[d]) if d!='PDC' else p/4 for d,p in zip(t.dm,t.ppn)]
o['gib_per_writer_per_step']=8/o.writers_per_node
import csv,sys,statistics as st
sys.path.insert(0,'/home/ta1/src/async_io_analysis-bench/bench/common')
from figdata import visible_io
def stp(cid):
    r=list(csv.DictReader(open(D+'runs/%s.steps.csv'%cid)))
    v=visible_io(r)[1:-1]; c=[float(x['rank_max_compute_s']) for x in r][1:-1]
    return st.mean(v), st.mean(c)
sv=[stp(i) for i in t.sync_id]
o['raw_compute_alone_s']=t.raw_compute
o['sync_compute_s']=[c for _,c in sv]
o['sync_io_s']=[v for v,_ in sv]
o['compute_to_sync_io']=o.sync_compute_s/o.sync_io_s
o['speedup_ceiling']=(o.sync_compute_s+o.sync_io_s)/o[['sync_compute_s','sync_io_s']].max(axis=1)
o['async_issue_s']=t.async_io_issue_s; o['async_wait_s']=t.async_io_wait_s
o['async_visible_io_s']=[s.loc[i,'async_io_wait_steady_s'] for i in t.async_id]
o['async_compute_s']=t.async_rank_max_compute_s
o['compute_inflation_s']=t.async_rank_max_compute_s-o.sync_compute_s
o['bg_cpu_compute_s']=t.async_bg_cpu_s_compute
o['bg_cpu_io_s']=t.async_bg_cpu_s_io
o['adios_puts_copy_s']=t.async_adios_puts_s
o['adios_begin_step_s']=t.async_adios_begin_step_s
o['async_overhead_s']=t.async_step-o.sync_compute_s
o['sync_step_s']=t.sync_step; o['async_step_s']=t.async_step
o['speedup_steady']=t.speedup
o['sync_id']=t.sync_id; o['async_id']=t.async_id
o=o.sort_values(['workload','data_manager','ranks_per_node'])
o.round(3).to_csv('/home/ta1/src/async_io_analysis-bench/results/p1/perlmutter-explain/scaling-ppn/scaling_ppn_table.csv',index=False)
pd.set_option('display.width',300)
print(o[o.workload.isin(['DGEMM','Halo','STREAM'])].round(2).drop(columns=['raw_compute_alone_s','workload','sync_id','async_id','sync_step_s','async_step_s','bg_cpu_io_s']).to_string(index=False))
