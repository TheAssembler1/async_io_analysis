#!/usr/bin/env python3
"""Copy-time run: per case (DM, mode, copy fraction) the extra H2D+D2H copy per step, steady steps 1-8
(step 0 and the last step apart), mean over repeats. python3 analyze.py runs/ > copytime.csv"""
import csv, glob, os, re, statistics as st, sys
d = sys.argv[1] if len(sys.argv) > 1 else "runs"
rows = {}
for f in sorted(glob.glob(os.path.join(d, "CT-*-r[1-9].steps.csv"))):
    m = re.search(r"CT-(\w+)-(sync|async)-x(\d+)-r(\d+)\.steps\.csv", f)
    dm, mode, x, rep = m.groups()
    S = list(csv.DictReader(open(f)))
    steady = S[1:-1]
    g = lambda k, rr=steady: st.mean(float(r[k]) for r in rr)
    rows.setdefault((dm, int(x), mode), []).append(dict(
        xcopy=g("xcopy_s"), alone=g("xcopy_alone_s"), h2d=g("xcopy_h2d_s"), d2h=g("xcopy_d2h_s"),
        comp=g("rank_max_compute_s"), comp_alone=g("compute_alone_s"), step=g("step_s"),
        x0=float(S[0]["xcopy_s"]), xl=float(S[-1]["xcopy_s"])))
w = csv.writer(sys.stdout)
w.writerow(["dm", "copy_pct", "mode", "reps", "copy_s", "copy_sd_s", "copy_alone_s", "copy_vs_alone",
            "copy_vs_sync", "h2d_s", "d2h_s", "copy_step1_s", "copy_last_s", "copy_share_of_compute",
            "compute_s", "compute_alone_s", "step_s"])
for (dm, x, mode), R in sorted(rows.items()):
    c = [r["xcopy"] for r in R]
    sync = rows.get((dm, x, "sync"))
    cs = st.mean(r["xcopy"] for r in sync) if sync else float("nan")
    m = lambda k: st.mean(r[k] for r in R)
    w.writerow([dm, x, mode, len(R), "%.5f" % st.mean(c), "%.5f" % (st.stdev(c) if len(c) > 1 else 0),
                "%.5f" % m("alone"), "%.4f" % (st.mean(c) / m("alone")), "%.4f" % (st.mean(c) / cs),
                "%.5f" % m("h2d"), "%.5f" % m("d2h"), "%.5f" % m("x0"), "%.5f" % m("xl"),
                "%.4f" % (m("alone") / m("comp_alone")), "%.4f" % m("comp"), "%.4f" % m("comp_alone"), "%.4f" % m("step")])
