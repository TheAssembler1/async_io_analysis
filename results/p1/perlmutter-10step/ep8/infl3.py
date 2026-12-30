#!/usr/bin/env python3
"""EP inflation three ways vs O_a, steps 2..10 (1-based), per async config.
(a) paper: mean over steps of rank-max compute (async) minus t_alone of the same launch (rank max, summary csv);
(b) mean rank-max compute (async) minus mean rank-max compute (sync twin);
(c) per step, slowest async rank's compute minus the same rank's compute in the sync twin, mean over steps;
O_a = mean over steps of max over ranks of bg_cpu_s_compute; O_slow = bg CPU of the slowest async rank.
Usage: infl3.py <runs dir> async:sync ..."""
import csv, sys, statistics as st, collections
def rows(f):
    hdr=None
    for l in open(f):
        l=l.rstrip("\n")
        if l.startswith("step,"): hdr=l.split(","); continue
        if hdr and l: yield dict(zip(hdr,next(csv.reader([l]))))
D=sys.argv[1]
def per(c):
    P=collections.defaultdict(dict)
    for r in rows(f"{D}/{c}.ranks.csv"):
        if int(r["step"])==0: continue
        P[int(r["step"])][int(r["rank"])]=(float(r["compute_s"]),float(r["bg_cpu_s_compute"] or 0))
    return P
print("| async cfg | DM | ratio | placement | t_alone s | (a) async max - alone | (b) async max - sync max | (c) slowest rank vs own sync | O_a max bg CPU | bg CPU slowest rank |")
print("|---|---|---|---|---|---|---|---|---|---|")
for p in sys.argv[2:]:
    a,s=p.split(":"); A,B=per(a),per(s)
    sm=list(csv.DictReader(open(f"{D}/{a}.csv")))[-1]
    import json; E=json.load(open(f"{D}/{a}.env.json")); E=E.get("env",E)
    amax=[max(v[0] for v in A[k].values()) for k in A]; smax=[max(v[0] for v in B[k].values()) for k in A]
    c=[];oa=[];ob=[]
    for k in A:
        rk,(cc,bg)=max(A[k].items(),key=lambda x:x[1][0]); c.append(cc-B[k][rk][0]); ob.append(bg)
        oa.append(max(v[1] for v in A[k].values()))
    al=float(sm["t_alone"])
    print(f"| {a} | {sm['io']} | {sm['ratio']} | {E.get('AIO_PLACEMENT')} | {al:.2f} | {st.mean(amax)-al:.2f} | {st.mean(amax)-st.mean(smax):.2f} | {st.mean(c):.2f} | {st.mean(oa):.2f} | {st.mean(ob):.2f} |")
