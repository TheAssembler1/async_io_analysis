import glob,sys,collections,re,os
d=sys.argv[1]; nodes=int(sys.argv[2])
print("kernel,ranks,task_clock_s_mean,l2_pf_miss_l2_l3_GBs_node,any_fills_mem_io_local_GBs_node,dmnd_fills_mem_io_local_GBs_node,remote_fills_GBs_node,dram_read_est_GBs_node,ipc")
for k in ("stream","dgemm","halo"):
    tot=collections.Counter(); tc=[]; n=0
    for f in glob.glob(os.path.join(d,k+".r*.perf")):
        n+=1
        for line in open(f):
            p=line.strip().split(",")
            if len(p)<3 or not p[0].replace(".","").isdigit(): continue
            ev=p[2].replace(":u","")
            if ev.startswith("task-clock"): tc.append(float(p[0])/1e3)
            else: tot[ev]+=float(p[0])
    T=sum(tc)/len(tc)
    g=lambda e: tot[e]*64/T/nodes/1e9
    est=g("l2_pf_miss_l2_l3")+g("ls_any_fills_from_sys.mem_io_local")
    print("%s,%d,%.2f,%.1f,%.1f,%.1f,%.2f,%.1f,%.2f"%(k,n,T,g("l2_pf_miss_l2_l3"),g("ls_any_fills_from_sys.mem_io_local"),g("ls_dmnd_fills_from_sys.mem_io_local"),g("ls_any_fills_from_sys.mem_io_remote"),est,tot["instructions"]/tot["cycles"]))
