#!/usr/bin/env python3
"""WarpX reserved-core runs (wxr): steady output steps 2-9 and step 1, async on a reserved core (-RES) vs the
same-job sync, next to the original shared-placement async (perlmutter-explain/warpx/warpx_steady.csv).
Run from results/p1:  python3 perlmutter-10step/wxr/wxr_steady.py > perlmutter-10step/wxr/wxr_steady.csv"""
import pandas as pd, glob, os
rows = []
for f in sorted(glob.glob("perlmutter-10step/wxr/runs/*.steps.csv")):
    c = os.path.basename(f)[:-10]
    s = pd.read_csv(f); r = pd.read_csv(f[:-10] + ".csv").iloc[0]
    tot = s.rank_max_compute_s + s.io_issue_s + s.io_wait_s + s.datamove_s
    st = s[(s.step >= 2) & (s.step <= 9)]
    rows.append(dict(config=c, dm=r.dm, mode=r["mode"], nodes=r.nodes, ppn=r.ppn,
                     compute_s=st.rank_max_compute_s.mean(), io_issue_s=st.io_issue_s.mean(), io_wait_s=st.io_wait_s.mean(),
                     datamove_s=st.datamove_s.mean(), step_s=tot[(s.step >= 2) & (s.step <= 9)].mean(),
                     step1_s=float(tot[s.step == 1].iloc[0]), final_wait_s=r.final_wait_s, total_s=r.total_s))
df = pd.DataFrame(rows)
sync = df[df["mode"] == "sync"].set_index(["dm", "nodes"])
df["steady_speedup"] = [sync.loc[(x.dm, x.nodes), "step_s"] / x.step_s for x in df.itertuples()]
df["step1_speedup"] = [sync.loc[(x.dm, x.nodes), "step1_s"] / x.step1_s for x in df.itertuples()]
df["total_speedup"] = [sync.loc[(x.dm, x.nodes), "total_s"] / x.total_s for x in df.itertuples()]
o = pd.read_csv("perlmutter-explain/warpx/warpx_steady.csv")
osp = o[o["mode"] == "async"].set_index(["dm", "nodes"])
df["orig_shared_steady_speedup"] = [osp.loc[(x.dm, x.nodes), "steady_speedup"] if x.mode == "async" else float("nan") for x in df.itertuples()]
df["orig_shared_total_speedup"] = [osp.loc[(x.dm, x.nodes), "total_speedup"] if x.mode == "async" else float("nan") for x in df.itertuples()]
df.sort_values(["dm", "nodes", "mode"], ascending=[True, True, False]).to_csv(__import__("sys").stdout, index=False, float_format="%.3f")
