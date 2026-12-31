# per step, I/O window of a sync write: node page cache and NIC counters (all nodes: min..max)
import csv,gzip,glob,sys
c=sys.argv[1]
S=list(csv.DictReader(open(c+".steps.csv")))
N={}
for f in sorted(glob.glob(c+".nodenid*.node.csv.gz")):
    N[f.split("nodenid")[1][:6]]=list(csv.DictReader(gzip.open(f,"rt")))
g=lambda r,k: float(r[k] or 0)
print(c, "step io_s | Cached GB (max over window) | Dirty GB max | Writeback GB max | MemFree GB min | tx_paused delta | tx GB | rx GB  [min-max over nodes]")
for s in S:
    a,b=float(s["t_compute_end"]),float(s["t_io_end"])
    out={k:[] for k in ("cached","dirty","wb","free","pause","tx","rx")}
    for rows in N.values():
        w=[r for r in rows if a<=float(r["t"])<=b]
        if not w: continue
        out["cached"].append(max(g(r,"mem_Cached_kB") for r in w)/2**20)
        out["dirty"].append(max(g(r,"mem_Dirty_kB") for r in w)/2**20)
        out["wb"].append(max(g(r,"mem_Writeback_kB") for r in w)/2**20)
        out["free"].append(min(g(r,"mem_MemFree_kB") for r in w)/2**20)
        out["pause"].append(sum(g(r,"cxi_hni_tx_paused_0")+g(r,"cxi_hni_tx_paused_1") for r in w))
        out["tx"].append(sum(g(r,"cxi_hni_sts_tx_ok_octets") for r in w)/1e9)
        out["rx"].append(sum(g(r,"cxi_hni_sts_rx_ok_octets") for r in w)/1e9)
    fm=lambda v:"%.1f-%.1f"%(min(v),max(v)) if v else "-"
    print(s["step"],"%.2f"%(b-a),"|",*[fm(out[k]) for k in ("cached","dirty","wb","free")],"|","%d-%d"%(min(out["pause"]),max(out["pause"])),"|",fm(out["tx"]),fm(out["rx"]))
