#!/usr/bin/env python3
"""WarpX reserved-core test: steady output steps 2-9, same split as ../warpx_steady.py.
Originals (T3-0033..0040) from ../warpx_steady.csv. Run from this folder."""
import pandas as pd, glob, os
rows = []
for f in sorted(glob.glob("runs/WX-*.steps.csv")):
    c = os.path.basename(f)[:-10]
    s = pd.read_csv(f); r = pd.read_csv(f"runs/{c}.csv").iloc[0]
    st = s[(s.step >= 2) & (s.step <= 9)].mean(numeric_only=True)
    step = st.rank_max_compute_s + st.io_issue_s + st.io_wait_s + st.datamove_s
    rows.append(dict(config=c, dm=r.dm, mode=r["mode"], nodes=r.nodes,
                     compute_s=st.rank_max_compute_s, io_issue_s=st.io_issue_s, io_wait_s=st.io_wait_s,
                     datamove_s=st.datamove_s, step_s=step, final_wait_s=r.final_wait_s, total_s=r.total_s))
df = pd.DataFrame(rows)
o = pd.read_csv("../warpx_steady.csv")
base = {("hdf5", 1): df[df.config == "WX-sync-n1"].step_s.iloc[0],
        ("hdf5", 2): o[(o.config == "T3-0039")].step_s.iloc[0],
        ("adios2", 1): o[(o.config == "T3-0033")].step_s.iloc[0]}
df["sync_step_s"] = [base.get((r.dm, r.nodes)) for r in df.itertuples()]
df["steady_speedup"] = df.sync_step_s / df.step_s
df["sync_ref"] = ["WX-sync-n1 (this job)" if (r.dm, r.nodes) == ("hdf5", 1) else
                  ("T3-0039 (original)" if r.dm == "hdf5" else "T3-0033 (original)") for r in df.itertuples()]
df.to_csv("wtest.csv", index=False, float_format="%.3f")
print(df.drop(columns=["final_wait_s"]).to_string(index=False, float_format=lambda x: f"{x:.2f}"))
