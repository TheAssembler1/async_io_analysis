#!/usr/bin/env python3
"""Wait-model test: per-config table + model fits (+ plot if matplotlib is available).

usage: analyze.py <dir with <kernel>-<placement>-r<rep>.csv from waitloop> [-o prefix]
Slowdown = steady (steps 2..N-1) compute time with the waiter - steady compute alone (mean of the
"base" runs of the same job).  Wait loss L = (slowdown - slowdown of 'none') / W, i.e. the share of
W the compute lost to the wait part.  Models for L (x = d measured with the waiter alone):
  P1 (= H0, Eq. 2)  L = s_a * d                           s_a fitted per (kernel, placement)
  P2 (= H1)         L = min(d, 0.5)                        no free parameter
  P3                L = s_a * d', d' = t_p/(t_p+(1-s_a)t_z) s_a fitted (t_p, t_z per loop, alone)
  CPU               L = waiter CPU share during the overlap (w_cpu / W, combined phase)
"""
import argparse, csv, glob, math, os, re, statistics as st
from collections import defaultdict

ap = argparse.ArgumentParser(); ap.add_argument("dir"); ap.add_argument("-o", default="waitmodel")
a = ap.parse_args()

def steady(rows):
    n = max(int(r["step"]) for r in rows)
    s = [r for r in rows if 1 < int(r["step"]) < n]
    return s or rows

def mean(rows, k): return st.mean(float(r[k]) for r in rows)

per = defaultdict(list)   # (kernel, placement, config) -> list of per-rep dicts
meta = {}
for f in sorted(glob.glob(os.path.join(a.dir, "*-r[0-9].csv"))):
    m = re.match(r"(\w+)-(\w+)-r(\d+)\.csv", os.path.basename(f))
    if not m: continue
    k, pl, rep = m.groups()
    rows = list(csv.DictReader(open(f)))
    # base instances: consecutive runs of config 'base'
    inst, cur, prev = [], [], None
    for r in rows:
        if r["config"] == "base":
            if prev != "base": cur = []; inst.append(cur)
            cur.append(r)
        prev = r["config"]
    base_each = [mean(steady(i), "comp_mean_s") for i in inst]
    base = st.mean(base_each)
    groups = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r["config"] != "base": groups[r["config"]][r["phase"]].append(r)
    for c, ph in groups.items():
        if c.startswith("csleep"):
            al = steady(ph["alone"])
            per[(k, pl, c)].append(dict(rep=int(rep), base=base, base_spread=0, comp=mean(al, "comp_mean_s"), mode="csleep",
                period=float(al[0]["period_us"]), dreq=float(al[0]["duty_req"]), W=0.0, a_cpu_alone=0, d_alone=0, dcpu_alone=0,
                tp_us=0, tz_us=1e3 * float(al[0]["duty_req"]), loops_alone=0, loops_comb=mean(al, "loops"), a_cpu=0, a_wall=0,
                w_cpu=0, share=0, thread_cpu=0, slow=mean(al, "comp_mean_s") - base, sleep_total=mean(al, "sleep_s")))
            continue
        cb, th = steady(ph["combined"]), ph["thread"]
        loops_a = mean(th, "loops")
        d = dict(rep=int(rep), base=base, base_spread=max(base_each) - min(base_each),
                 comp=mean(cb, "comp_mean_s"), mode=th[0]["mode"], period=float(th[0]["period_us"]),
                 dreq=float(th[0]["duty_req"]), W=float(th[0]["wait_req_s"]),
                 a_cpu_alone=mean(th, "a_cpu_s"), d_alone=mean(th, "d_meas"), dcpu_alone=mean(th, "d_cpu"),
                 tp_us=1e6 * mean(th, "poll_s") / loops_a if loops_a else 0,
                 tz_us=1e6 * mean(th, "sleep_s") / loops_a if loops_a else 0,
                 loops_alone=loops_a, loops_comb=mean(cb, "loops"),
                 a_cpu=mean(cb, "a_cpu_s"), a_wall=mean(cb, "a_wall_s"), w_cpu=mean(cb, "w_cpu_s"),
                 share=(mean(cb, "w_cpu_s") / mean(cb, "w_wall_s")) if mean(cb, "w_wall_s") > 1e-3 else 0.0, thread_cpu=mean(cb, "thread_cpu_s"))
        d["slow"] = d["comp"] - base
        per[(k, pl, c)].append(d)

def agg(lst, key): v = [x[key] for x in lst]; return st.mean(v), (st.stdev(v) if len(v) > 1 else 0.0)

rows = []
for (k, pl, c), lst in sorted(per.items()):
    r = dict(kernel=k, placement=pl, config=c, reps=len(lst))
    for key in ("base", "comp", "slow", "period", "dreq", "W", "a_cpu_alone", "d_alone", "dcpu_alone", "tp_us", "tz_us",
                "loops_alone", "loops_comb", "a_cpu", "a_wall", "w_cpu", "share", "thread_cpu"):
        r[key], r[key + "_sd"] = agg(lst, key)
    r["mode"] = lst[0]["mode"]
    m = re.match(r"poll:([\d.]+):", c); m2 = re.match(r"pl:([\d.]+):", c)
    r["family"] = (f"period {float(m.group(1)):g} us" if m else f"t_p {float(m2.group(1)):g} us" if m2 else r["mode"])
    rows.append(r)

# wait loss relative to 'none' of the same (kernel, placement)
none = {(r["kernel"], r["placement"]): r for r in rows if r["config"] == "none"}
for r in rows:
    n = none.get((r["kernel"], r["placement"]))
    if n is None: r["L"] = r["L_sd"] = float("nan"); continue
    r["L"] = (r["slow"] - n["slow"]) / r["W"] if r["W"] > 0 else 0.0
    r["L_sd"] = math.hypot(r["slow_sd"], n["slow_sd"]) / r["W"] if r["W"] > 0 else 0.0

def p3(s, tp, tz): return s * tp / (tp + (1 - s) * tz) if tp > 0 else 0.0

fits = []
for (k, pl) in sorted(none):
    pts = [r for r in rows if r["kernel"] == k and r["placement"] == pl and r["mode"] in ("poll", "block")]
    if not pts: continue
    num = sum(r["L"] * r["d_alone"] for r in pts); den = sum(r["d_alone"] ** 2 for r in pts)
    s1 = num / den if den else 0.0
    best = None
    for i in range(0, 1001):
        s = i / 1000
        e = sum((r["L"] - p3(s, r["tp_us"], r["tz_us"])) ** 2 for r in pts)
        if best is None or e < best[1]: best = (s, e)
    s3 = best[0]
    # H0 in full: slowdown = s_a (A + d W), A = active CPU alone
    allp = [r for r in rows if r["kernel"] == k and r["placement"] == pl and r["mode"] in ("poll", "block", "none")]
    x = [r["a_cpu_alone"] + r["d_alone"] * r["W"] for r in allp]
    s0 = sum(r["slow"] * xi for r, xi in zip(allp, x)) / sum(xi * xi for xi in x)
    for r, xi in zip(allp, x):
        r["H0_pred_s"] = s0 * xi
        r["s_a_implied"] = r["slow"] / xi if xi > 0.05 else float("nan")
    rm = lambda f: math.sqrt(st.mean((r["L"] - f(r)) ** 2 for r in pts))
    for r in pts:
        r["P1"] = s1 * r["d_alone"]; r["P2"] = min(r["d_alone"], 0.5); r["P3"] = p3(s3, r["tp_us"], r["tz_us"])
    fits.append(dict(kernel=k, placement=pl, n=len(pts), s_a_H0_full=s0, s_a_P1=s1, rmse_P1=rm(lambda r: r["P1"]),
                     rmse_P2=rm(lambda r: r["P2"]), s_a_P3=s3, rmse_P3=rm(lambda r: r["P3"]),
                     rmse_CPU=rm(lambda r: r["share"]),
                     rmse_P1_1ms=math.sqrt(st.mean((r["L"] - r["P1"]) ** 2 for r in pts if r["period"] == 1000) or 0)
                     if any(r["period"] == 1000 for r in pts) else float("nan"),
                     rmse_P1_100us=math.sqrt(st.mean((r["L"] - r["P1"]) ** 2 for r in pts if r["period"] == 100))
                     if any(r["period"] == 100 for r in pts) else float("nan"),
                     slow_none_s=none[(k, pl)]["slow"], a_cpu_alone_s=none[(k, pl)]["a_cpu_alone"]))

fam = []
for x in fits:
    for f_ in sorted({r["family"] for r in rows if r["kernel"] == x["kernel"] and r["placement"] == x["placement"] and r["mode"] == "poll"}):
        q = [r for r in rows if r["kernel"] == x["kernel"] and r["placement"] == x["placement"] and r["family"] == f_]
        e = lambda key: math.sqrt(st.mean((r["L"] - r[key]) ** 2 for r in q))
        fam.append(dict(kernel=x["kernel"], placement=x["placement"], family=f_, n=len(q), rmse_P1=e("P1"), rmse_P2=e("P2"),
                        rmse_P3=e("P3"), rmse_CPU=e("share"), mean_L=st.mean(r["L"] for r in q),
                        mean_d=st.mean(r["d_alone"] for r in q), mean_share=st.mean(r["share"] for r in q)))
if fam:
    with open(a.o + ".fits_by_poll.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(fam[0])); w.writeheader()
        for x in fam: w.writerow({k: ("%.4f" % v) if isinstance(v, float) else v for k, v in x.items()})
cols = ["placement", "kernel", "config", "family", "mode", "period", "dreq", "d_alone", "dcpu_alone", "share", "tp_us", "tz_us",
        "loops_alone", "loops_comb", "a_cpu_alone", "a_cpu", "w_cpu", "thread_cpu", "base", "comp", "slow", "slow_sd",
        "L", "L_sd", "P1", "P2", "P3", "H0_pred_s", "s_a_implied", "reps"]
names = {"period": "period_us", "dreq": "d_requested", "d_alone": "d_measured_alone", "dcpu_alone": "d_cpu_alone",
         "share": "waiter_cpu_share_overlap", "tp_us": "t_poll_per_loop_us", "tz_us": "t_sleep_per_loop_us",
         "a_cpu_alone": "active_cpu_alone_s", "a_cpu": "active_cpu_s", "w_cpu": "wait_cpu_s", "thread_cpu": "thread_cpu_s",
         "base": "compute_alone_s", "comp": "compute_with_waiter_s", "slow": "compute_slowdown_s", "slow_sd": "compute_slowdown_sd_s",
         "L": "wait_loss_frac_of_W", "L_sd": "wait_loss_sd", "P1": "pred_P1", "P2": "pred_P2", "P3": "pred_P3",
         "H0_pred_s": "pred_H0_slowdown_s"}
with open(a.o + ".csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow([names.get(c, c) for c in cols])
    for r in sorted(rows, key=lambda r: (r["placement"], r["kernel"], r["mode"], r["period"], r["dreq"])):
        w.writerow([("%.4f" % r[c]) if isinstance(r.get(c), float) else r.get(c, "") for c in cols])
with open(a.o + ".fits.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(fits[0])); w.writeheader()
    for x in fits: w.writerow({k: ("%.4f" % v) if isinstance(v, float) else v for k, v in x.items()})
for x in fits: print(" ".join(f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k, v in x.items()))

try:
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
except ImportError:
    raise SystemExit
ks = sorted({r["kernel"] for r in rows}); pls = [p for p in ("shared", "smt", "reserved") if any(r["placement"] == p for r in rows)]
fig, axs = plt.subplots(len(ks), len(pls), figsize=(4.2 * len(pls), 3.4 * len(ks)), squeeze=False, sharex=True, sharey=True)
_mk_unused = {100: ("o", "#1f77b4"), 1000: ("s", "#d62728"), 20: ("^", "#2ca02c"), 2000: ("D", "#9467bd"), 10000: ("v", "#8c564b")}
for i, k in enumerate(ks):
    for j, pl in enumerate(pls):
        ax = axs[i][j]; fx = next(x for x in fits if x["kernel"] == k and x["placement"] == pl)
        pts = [r for r in rows if r["kernel"] == k and r["placement"] == pl and r["mode"] in ("poll", "block")]
        fams = sorted({r["family"] for r in pts}, key=lambda s_: (s_.split()[0], float(s_.split()[1]) if " " in s_ else 0))
        for fi, fname in enumerate(fams):
            q = sorted([r for r in pts if r["family"] == fname], key=lambda r: r["d_alone"])
            m, c = "osD^v<>p*h"[fi % 10], plt.cm.tab10(fi % 10)
            lab = fname.replace(" us", " µs")
            ax.errorbar([r["d_alone"] for r in q], [r["L"] for r in q], yerr=[r["L_sd"] for r in q], fmt=m, color=c,
                        ms=5, capsize=2, label=lab, ls="none")
            ax.plot([r["d_alone"] for r in q], [r["share"] for r in q], ls=":", color=c, lw=1)
        xs = [i_ / 100 for i_ in range(101)]
        ax.plot(xs, [fx["s_a_P1"] * x for x in xs], "k-", lw=1, label=f"P1/H0: s_a d (s_a={fx['s_a_P1']:.2f})")
        ax.plot(xs, [min(x, 0.5) for x in xs], "k--", lw=1, label="P2/H1: min(d, 0.5)")
        ys = [r for r in rows if r["kernel"] == k and r["placement"] == pl and r["mode"] == "yield"]
        if ys: ax.plot([1.0], [ys[0]["L"]], "k*", ms=9, label="spin + sched_yield")
        ax.set_title(f"{k.upper()}, {pl}", fontsize=10); ax.grid(alpha=.3)
        if i == len(ks) - 1: ax.set_xlabel("measured d (waiter alone)")
        if j == 0: ax.set_ylabel("compute loss / W")
for ax_ in axs.flat: ax_.legend(fontsize=6, loc="upper left")
fig.text(0.5, 0.005, "dotted: waiter's CPU share during overlap.  loss = (slowdown - slowdown with A only) / W", ha="center", fontsize=8)
fig.tight_layout(rect=(0, 0.02, 1, 1)); fig.savefig(a.o + ".png", dpi=150); fig.savefig(a.o + ".pdf")
