import csv,sys,glob,os
def dims(n):
    best=None
    for a in range(1,n+1):
        if n%a: continue
        for b in range(1,n//a+1):
            if (n//a)%b: continue
            c=n//a//b; d=sorted([a,b,c],reverse=True); k=(d[0]-d[2],d)
            if best is None or k<best: best=k
    return best[1]
def nbrs(p,X,Y,Z):
    xy=p%(X*Y); y=xy//X; x=xy%X; z=p//(X*Y); o=[]
    if y: o.append(p-X)
    if y<Y-1: o.append(p+X)
    if x: o.append(p-1)
    if x<X-1: o.append(p+1)
    if z: o.append(p-X*Y)
    if z<Z-1: o.append(p+X*Y)
    return o
def mapping(bind):
    host={}
    for r in csv.reader(open(bind)):
        if len(r)>3 and r[1]=='client': host[int(r[2])]=r[0]
    return host
def stats(bind):
    h=mapping(bind); n=len(h)
    if n<2: return None
    X,Y,Z=dims(n); pairs=[(p,q) for p in range(n) for q in nbrs(p,X,Y,Z) if q>p]
    off=sum(h[p]!=h[q] for p,q in pairs)/len(pairs)
    hosts=sorted(set(h.values())); block=all(h[p]==h[p - p%(n//len(hosts))] for p in range(n))
    return n,off,block
if __name__=='__main__':
    for b in sys.argv[1:]:
        print(os.path.basename(b),stats(b))
