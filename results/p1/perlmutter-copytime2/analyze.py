#!/usr/bin/env python3
"""Copy-time run 2: per case, the extra copies (one before each of the 8 kernel parts per step) split by whether
background I/O was in flight across the copy (busy before AND after: the next batch's read or a checkpoint), using
steady steps 1..N-2. Slowdown = copy time / copy-alone time of the same run.
  python3 analyze.py runs/ > copytime2.csv          (one row per DM, copy %, mode)
  python3 analyze.py runs/ --per-run > per_run.csv"""
import csv, glob, os, re, statistics as st, sys
d = sys.argv[1] if len(sys.argv) > 1 else "runs"
per_run = "--per-run" in sys.argv
rows = {}
for f in sorted(glob.glob(os.path.join(d, "CT2-*.copies.csv"))):
    m = re.search(r"CT2-(\w+)-(sync|async)-x(\d+)-r(\d+)\.copies\.csv", f)
    dm, mode, x, rep = m.groups()
    C = list(csv.DictReader(open(f)))
    nst = max(int(r["step"]) for r in C) + 1
    C = [r for r in C if 1 <= int(r["step"]) <= nst - 2]
    alone = float(C[0]["copy_alone_s"])
    ov = [r for r in C if int(r["busy_before"]) and int(r["busy_after"])]
    part = [r for r in C if (int(r["busy_before"]) or int(r["busy_after"])) and r not in ov]
    no = [r for r in C if not int(r["busy_before"]) and not int(r["busy_after"])]
    rd = [r for r in C if int(r["busy_before"]) & 1 and int(r["busy_after"]) & 1]
    s = lambda R: st.mean(float(r["copy_s"]) for r in R) / alone if R else float("nan")
    rows.setdefault((dm, int(x), mode), []).append(dict(
        rep=rep, n=len(C), alone=alone, all=s(C), ov=s(ov), part=s(part), no=s(no), rd=s(rd),
        f_ov=len(ov) / len(C), f_rd=len(rd) / len(C), poll=st.mean(float(r["poll_s"]) for r in C),
        h2d=st.mean(float(r["h2d_s"]) for r in C), d2h=st.mean(float(r["d2h_s"]) for r in C)))
w = csv.writer(sys.stdout)
cols = ["alone", "all", "ov", "rd", "part", "no", "f_ov", "f_rd", "poll", "h2d", "d2h"]
names = ["copy_alone_s", "slowdown_all", "slowdown_io_in_flight", "slowdown_read_in_flight", "slowdown_partial",
         "slowdown_no_io", "frac_copies_io_in_flight", "frac_copies_read_in_flight", "poll_s", "h2d_s", "d2h_s"]
w.writerow(["dm", "copy_pct", "mode"] + (["rep", "copies"] if per_run else ["reps"]) + names)
nanmean = lambda v: (lambda u: st.mean(u) if u else float("nan"))([a for a in v if a == a])
for (dm, x, mode), R in sorted(rows.items()):
    if per_run:
        for r in R: w.writerow([dm, x, mode, r["rep"], r["n"]] + ["%.5f" % r[c] for c in cols])
    else:
        w.writerow([dm, x, mode, len(R)] + ["%.5f" % nanmean([r[c] for r in R]) for c in cols])
