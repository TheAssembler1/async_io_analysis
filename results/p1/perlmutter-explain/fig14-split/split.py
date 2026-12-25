#!/usr/bin/env python3
"""Fig 14 (Halo + VPIC-IO: weak 1-32 nodes at 32 ppn, strong 16 nodes at 1-64 ppn): per point and DM,
compute alone (standalone reps before the timed loop, no I/O), sync in-loop compute, async in-loop compute, sync I/O,
with the halo MPI / Allreduce split where recorded. Steady steps 2-9; in-loop values are max over ranks per step.
Run from this folder: python3 split.py > fig14_split.csv"""
import csv, sys, os
import pandas as pd
P = "../.."
rows = []
for summ, rd in [(f"{P}/perlmutter-10step/p1_perlmutter_10step.summary.csv", f"{P}/perlmutter-10step/runs"),
                 (f"{P}/perlmutter-32node/p1_perlmutter_32node.summary.csv", f"{P}/perlmutter-32node/runs")]:
    for r in csv.DictReader(open(summ)):
        if not r["workload"].startswith("Halo + VPIC") or r["planned_ratio"] != "2:1" or r["mib_per_rank"] == "":
            continue
        n, p, m = int(r["nodes"]), int(r["ranks_per_node"]), float(r["mib_per_rank"])
        default = r["placement"] == ("Reserved core" if r["data_manager"] == "PDC" else "Shared core")
        weak = p == 32 and m == 256
        strong = n == 16
        if not default or not (weak or strong) or r["phase"] not in ("", "write"):
            continue
        def st(cid):
            s = pd.read_csv(f"{rd}/{cid}.steps.csv"); s = s[(s.step >= 2) & (s.step <= 9)]
            g = lambda c: s[c].mean() if c in s else float("nan")
            return dict(comp=g("rank_max_compute_s"), mpi=g("halo_mpi_s"), allr=g("halo_allreduce_s"),
                        sten=g("halo_stencil_s"), io=g("io_issue_s") + g("io_wait_s"))
        S, A = st(r["sync_id"]), st(r["async_id"])
        c = next(csv.DictReader(open(f"{rd}/{r['sync_id']}.csv")))
        f = lambda k: float(c[k]) if c.get(k) not in (None, "") else float("nan")
        rows.append(dict(series="weak" if weak and not (strong and p != 32) else "strong", nodes=n, ppn=p,
                         dm=r["data_manager"], compute_alone_s=f("t_alone"), halo_mpi_alone_s=f("halo_mpi_alone_s"),
                         halo_allreduce_alone_s=f("halo_allreduce_alone_s"),
                         sync_compute_s=S["comp"], sync_halo_mpi_s=S["mpi"], sync_allreduce_s=S["allr"],
                         async_compute_s=A["comp"], async_halo_mpi_s=A["mpi"], async_allreduce_s=A["allr"],
                         sync_io_s=S["io"], async_exposed_io_s=A["io"],
                         interference_s=S["comp"] - f("t_alone"), async_added_s=A["comp"] - S["comp"],
                         speedup_steady=r["speedup_steady"], sync_id=r["sync_id"], async_id=r["async_id"]))
df = pd.DataFrame(rows).sort_values(["series", "dm", "nodes", "ppn"])
df.to_csv(sys.stdout, index=False, float_format="%.3f")
