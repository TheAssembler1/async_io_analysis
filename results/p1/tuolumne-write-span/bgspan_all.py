"""When each step's data had gone through write(), measured from the issue (t_compute_end), from the per-thread wchar
samples (100 ms). Same definition as results/p1/perlmutter-explain/fig14-split/bgspan.py, but over every node of the
run. Window [issue_s, issue_s+1); t99 = time by which 99% of the window's bytes on that node were written.
Usage: bgspan_all.py list.txt > steps.csv   (list: run dir config per line)"""
import gzip, csv, sys, glob, bisect, collections, multiprocessing as mp
def one(a):
    run, d, cfg, f = a
    node = f.split(".node")[1].split(".")[0]
    role = {}
    for r in csv.DictReader(open(f.replace(".samples.csv.gz", ".threads.csv"))): role[(r["pid"], r["tid"])] = r["role"]
    st = list(csv.DictReader(open(f"{d}/{cfg}.steps.csv")))
    iss = [float(s["t_compute_end"]) for s in st]; end = float(st[-1]["t_step_end"]) + 60
    w = [{"main": collections.defaultdict(float), "bg": collections.defaultdict(float)} for _ in st]
    hdr = None
    for line in gzip.open(f, "rt"):
        if line.startswith("t,"):
            hdr = line.strip().split(","); it, ip, ii, iw = (hdr.index(x) for x in ("t", "pid", "tid", "wchar")); continue
        v = line.rstrip("\n").split(",")
        if len(v) <= iw or v[iw] in ("", "0") or v[ii] == "0" or role.get((v[ip], v[ii])) != "client": continue
        t = float(v[it])
        if t < iss[0] or t > end: continue
        i = bisect.bisect_right(iss, t) - 1
        w[i]["main" if v[ii] == v[ip] else "bg"][round(t, 1)] += float(v[iw])
    out = []
    for i, s in enumerate(st):
        for k in ("main", "bg"):
            B = sorted(w[i][k].items()); tot = sum(x for _, x in B)
            if tot < 1e8: continue
            acc = 0; first = next(b for b, x in B if x > 1e6)
            for b, x in B:
                acc += x
                if acc >= 0.99 * tot: break
            out.append([run, cfg, node, i, k, f"{first-iss[i]:.2f}", f"{b-iss[i]:.2f}", f"{tot/1e9:.3f}", s["io_issue_s"], s["io_wait_s"], s["rank_max_compute_s"]])
    return out
if __name__ == "__main__":
    jobs = []
    for l in open(sys.argv[1]):
        run, d, cfg = l.split(); fs = sorted(glob.glob(f"{d}/{cfg}.node*.samples.csv.gz"))
        if not fs: print("no samples", l.strip(), file=sys.stderr)
        jobs += [(run, d, cfg, f) for f in fs]
    print(len(jobs), "files", file=sys.stderr)
    W = csv.writer(sys.stdout, lineterminator="\n")
    W.writerow("run config node step cls first_s t99_s gb io_issue_s io_wait_s compute_s".split())
    with mp.Pool(8) as p:
        for o in p.imap(one, jobs, 4): W.writerows(o)
