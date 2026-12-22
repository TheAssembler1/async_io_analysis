#!/usr/bin/env python3
"""PDC client progress-loop sweep (DGEMM / STREAM + VPIC-IO, PDC async, shared core, 1 node x 32 ranks, 2:1, 6 steps).

usage: pdc_table.py pdc/ -o waitmodel_pdc.csv
Per config: compute alone (t_alone) and with I/O in flight (t_comp), the CPU time of the rank's non-main threads
during compute (bg_cpu_s_compute: PDC client progress thread, per rank and step), and the compute loss relative
to compute alone and to PDC sync (same co-located servers, no client progress thread during compute).
"""
import argparse, csv, glob, os, re
ap = argparse.ArgumentParser(); ap.add_argument("dir"); ap.add_argument("-o", default="waitmodel_pdc.csv"); a = ap.parse_args()
rows = {}
for f in glob.glob(os.path.join(a.dir, "WM-*.csv")):
    if re.search(r"\.(bind|ranks|steps|threads)\.csv$", f): continue
    r = list(csv.DictReader(open(f)))[-1]; rows[r["config"]] = r
out = []
for cid, r in sorted(rows.items()):
    m = re.match(r"WM-(\w+)-(h5sync|pdc-sync|pdc-c(\d+)_(\d+))$", cid)
    if not m: continue
    k = m.group(1); sync = rows.get(f"WM-{k}-pdc-sync")
    f_ = lambda x: float(r[x])
    o = dict(config=cid, kernel=k, dm=r["io"], mode=r["mode"],
             client_timeout_ms=m.group(3) or "", client_sleep_us=m.group(4) or "",
             compute_alone_s=f_("t_alone"), compute_s=f_("t_comp"), loss_vs_alone_s=f_("t_comp") - f_("t_alone"),
             loss_vs_pdc_sync_s=(f_("t_comp") - float(sync["t_comp"])) if sync and r["mode"] == "async" else "",
             progress_thread_cpu_s=f_("bg_cpu_s_compute"), progress_cpu_share=f_("bg_cpu_s_compute") / f_("t_comp"),
             main_cpu_s=f_("main_cpu_s_compute"), invol_ctx_sw=f_("ivcsw_compute"),
             io_wait_s=f_("t_io_wait"), io_issue_s=f_("t_io_issue"), step_total_s=f_("t_total"))
    out.append(o)
with open(a.o, "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0])); w.writeheader()
    for o in out: w.writerow({k: ("%.4f" % v) if isinstance(v, float) else v for k, v in o.items()})
for o in out: print(o["config"], "loss %.2f" % o["loss_vs_alone_s"], "thread cpu %.2f" % o["progress_thread_cpu_s"])
