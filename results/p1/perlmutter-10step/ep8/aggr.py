import csv,sys,statistics as st,collections
def rows(f):
    hdr=None
    for l in open(f):
        l=l.rstrip("\n")
        if l.startswith("step,"): hdr=l.split(","); continue
        if hdr and l: yield dict(zip(hdr,next(csv.reader([l]))))
D=sys.argv[1]
for sync,asy in zip(sys.argv[2::2],sys.argv[3::2]):
    def per(c):
        P=collections.defaultdict(lambda: collections.defaultdict(list))
        for r in rows(f"{D}/{c}.ranks.csv"):
            if int(r["step"])==0: continue
            P[int(r["step"])][int(r["rank"])]=(float(r["compute_s"]),float(r["bg_cpu_s_compute"] or 0))
        return P
    A,B=per(asy),per(sync)
    hot=[];cold=[];mx=[];mxs=[];slowbg=[]
    for s in A:
        for rk,(c,bg) in A[s].items():
            (hot if bg>0.5 else cold).append((c-B[s][rk][0],bg))
        m=max(A[s].items(),key=lambda x:x[1][0]); mx.append(m[1][0]); slowbg.append(m[1][1]); mxs.append(max(v[0] for v in B[s].values()))
    f=lambda L:(len(L)/len(A), st.mean(x for x,_ in L) if L else 0, st.mean(y for _,y in L) if L else 0)
    print(asy,"ranks/step with bg>0.5s: n=%.0f infl=%.2f bg=%.2f"%f(hot),"| others n=%.0f infl=%.2f bg=%.2f"%f(cold),
          "| rank-max compute async %.2f sync %.2f diff %.2f, bg on slowest rank %.2f"%(st.mean(mx),st.mean(mxs),st.mean(mx)-st.mean(mxs),st.mean(slowbg)))
