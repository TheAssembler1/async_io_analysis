#!/usr/bin/env python3
"""PDC Halo restart read, AIO_ISSUE_BARRIER on/off: steady steps 2-9 means. Run here: python3 analyze.py > barrier.csv"""
import pandas as pd, glob, os, sys
cols = ["rank_max_compute_s", "io_issue_s", "io_wait_s", "halo_mpi_s", "halo_stencil_s", "halo_allreduce_s"]
rows = []
for f in sorted(glob.glob("runs/BR-*.steps.csv")):
    c = os.path.basename(f)[:-10]; s = pd.read_csv(f)
    st = s[(s.step >= 2) & (s.step <= 9)]
    m = st[[x for x in cols if x in s]].mean()
    step = (st.t_step_end - st.t_step_start).mean()
    rows.append(dict(config=c, step_s=step, **m.to_dict()))
pd.DataFrame(rows).to_csv(sys.stdout, index=False, float_format="%.3f")
