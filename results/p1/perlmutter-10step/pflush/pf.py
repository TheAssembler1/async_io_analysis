#!/usr/bin/env python3
"""PDC with a per-step durable flush (AIO_PDC_STEP_FLUSH=1): per run, steady-step (2-9) compute, issue, wait, step;
whole-run time (sum of 10 steps); speedup sync/async with and without close_server (pdc_close.csv).
Usage: python3 pf.py > summary.md"""
import csv, statistics as st
close = {r["config"]: float(r["pdc_close_server_s"]) for r in csv.DictReader(open("pdc_close.csv"))}
def L(c):
    S = list(csv.DictReader(open(f"runs/{c}.steps.csv"))); T = S[1:-1]
    g = lambda k: st.mean(float(s[k]) for s in T); d = [float(s["t_step_end"]) - float(s["t_step_start"]) for s in S]
    return dict(comp=g("rank_max_compute_s"), issue=g("io_issue_s"), wait=g("io_wait_s"), step=st.mean(d[1:-1]),
                first=d[0], last=d[-1], run=sum(d), close=close.get(c, float("nan")))
print("| run | nodes | MiB/rank | steady compute s | issue s | wait s | steady step s | step 1 s | last step s | run s | close s |")
print("|---|---|---|---|---|---|---|---|---|---|---|")
P = [("PF-IO-512m-N1", None), ("PF-IO-640m-N1", None), ("PF-IO-768m-N1", None), ("PF-IO-640m-N32", None)]
pairs = [("PF-SL-512m-s-N1", "PF-SL-512m-a-N1"), ("PF-SL-640m-s-N1", "PF-SL-640m-a-N1"), ("PF-SL-768m-s-N1", "PF-SL-768m-a-N1"),
         ("PF-DG-640m-s-N32", "PF-DG-640m-a-N32"), ("PF-SL-640m-s-N32", "PF-SL-640m-a-N32")]
for c in [p[0] for p in P] + [x for p in pairs for x in p]:
    r = L(c); n = c.split("-N")[1]; m = c.split("-")[2]
    print(f"| {c} | {n} | {m[:-1]} | {r['comp']:.2f} | {r['issue']:.2f} | {r['wait']:.2f} | {r['step']:.2f} | {r['first']:.2f} | {r['last']:.2f} | {r['run']:.1f} | {r['close']:.2f} |")
print("\n| pair | speedup run | speedup steady | speedup run+close | ideal (sync steady step / compute) |")
print("|---|---|---|---|---|")
for s, a in pairs:
    x, y = L(s), L(a)
    print(f"| {a} vs {s} | {x['run']/y['run']:.2f} | {x['step']/y['step']:.2f} | {(x['run']+x['close'])/(y['run']+y['close']):.2f} | {x['step']/x['comp']:.2f} |")
