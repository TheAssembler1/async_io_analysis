#!/usr/bin/env python3
"""Steady-step (output steps 2-9) means of the WarpX per-step CSVs (sync vs async per DM).
Run from results/p1:  python3 perlmutter-explain/warpx/warpx_steady.py > perlmutter-explain/warpx/warpx_steady.csv"""
import pandas as pd
runs = {"perlmutter-10step/runs": [f"T3-00{i}" for i in range(33, 49)] +
        [f"T3-00{i}-N16" for i in range(45, 49)],
        "perlmutter-32node/runs": [f"T3-00{i}-N32" for i in range(45, 49)]}
rows = []
for d, ids in runs.items():
    for c in ids:
        s = pd.read_csv(f"{d}/{c}.steps.csv"); r = pd.read_csv(f"{d}/{c}.csv").iloc[0]
        st = s[(s.step >= 2) & (s.step <= 9)].mean(numeric_only=True)
        step = st.rank_max_compute_s + st.io_issue_s + st.io_wait_s + st.datamove_s
        rows.append(dict(config=c, dm=r.dm, mode=r["mode"], nodes=r.nodes, ppn=r.ppn,
                         compute_s=st.rank_max_compute_s, io_issue_s=st.io_issue_s,
                         io_wait_s=st.io_wait_s, datamove_s=st.datamove_s, step_s=step,
                         final_wait_s=r.final_wait_s, total_s=r.total_s, src=f"{d}/{c}.steps.csv"))
df = pd.DataFrame(rows)
sync = df[df["mode"] == "sync"].set_index(["dm", "nodes"])
df["steady_speedup"] = [sync.loc[(r.dm, r.nodes), "step_s"] / r.step_s for r in df.itertuples()]
df["total_speedup"] = [sync.loc[(r.dm, r.nodes), "total_s"] / r.total_s for r in df.itertuples()]
df.sort_values(["dm", "nodes", "mode"], ascending=[True, True, False]).to_csv(
    __import__("sys").stdout, index=False, float_format="%.3f")
