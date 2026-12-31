#!/usr/bin/env python3
"""HDF5 step-7 NUMA test: per step, sync I/O time, compute, and NUMA node 0 page cache / free memory at the end of
the step's I/O (from the 1 s meminfo sampler). Run from this folder: python3 analyze.py > steps_numa.csv"""
import pandas as pd, sys
rows = []
for v in ["a-default", "b-stride16", "c-interleave", "d-evict", "f-reorder", "g-default2", "h-reorder-numa1"]:
    s = pd.read_csv(f"runs/NU-{v}.steps.csv"); n = pd.read_csv(f"runs/NU-{v}.numa.csv")
    for r in s.itertuples():
        w = n[(n.t > r.t_io_end - 1.5) & (n.t <= r.t_io_end + 0.5)].groupby("node").last()
        rows.append(dict(variant=v, step=r.step, io_s=r.io_issue_s + r.io_wait_s, compute_s=r.rank_max_compute_s,
                         node0_file_gib=w.loc[0, "file_kb"] / 2**20, node0_free_gib=w.loc[0, "free_kb"] / 2**20,
                         all_nodes_file_gib=w.file_kb.sum() / 2**20, node0_dirty_gib=w.loc[0, "dirty_kb"] / 2**20))
pd.DataFrame(rows).to_csv(sys.stdout, index=False, float_format="%.2f")
