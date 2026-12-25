"""Per write step: when the data actually went out through write() after issue, from the sampler's per-thread
wchar (100 ms). For each config and step s: window [issue_s, issue_{s+1}); for each thread class (main = rank main
thread, bg = rank background threads, srv = PDC server threads) the first and last 100 ms bucket with > 1 MB written
on the first node, relative to issue, the times by which 95% and 99% of the window's bytes were written, and the bytes. Usage: bgspan.py results_dir cfg... > csv"""
import gzip, csv, sys, glob, collections
R = sys.argv[1]; W = csv.writer(sys.stdout, lineterminator="\n")
W.writerow(["config", "node", "step", "cls", "first_s", "t95_s", "t99_s", "last_s", "gb", "window_s", "compute_s"])
for cfg in sys.argv[2:]:
    th = {}
    for f in glob.glob(f"{R}/{cfg}.node*.threads.csv"):
        for r in csv.DictReader(open(f)): th[(r["pid"], r["tid"])] = r
    fs = sorted(glob.glob(f"{R}/{cfg}.node*.samples.csv.gz"))
    if not fs: continue
    f = fs[0]; node = f.split(".node")[1].split(".")[0]
    steps = list(csv.DictReader(open(f"{R}/{cfg}.steps.csv")))
    w = collections.defaultdict(float)
    for line in gzip.open(f, "rt"):
        if line.startswith("t,"): hdr = line.strip().split(","); continue
        v = dict(zip(hdr, line.strip().split(",")))
        if v["tid"] == "0": continue
        t = th.get((v["pid"], v["tid"]))
        if not t: continue
        k = "srv" if t["role"] == "server" else ("main" if v["tid"] == v["pid"] else "bg")
        w[(k, round(float(v["t"]), 1))] += float(v["wchar"] or 0)
    iss = [float(s["t_compute_end"]) for s in steps]; end = float(steps[-1]["t_step_end"])
    for i, s in enumerate(steps):
        lo = iss[i]; hi = iss[i + 1] if i + 1 < len(steps) else end + 60
        for k in ("main", "bg", "srv"):
            ts = [b for (kk, b), x in w.items() if kk == k and lo <= b < hi + 0.05 and x > 1e6]
            if ts:
                B = sorted((b, x) for (kk, b), x in w.items() if kk == k and lo <= b < hi + 0.05)
                tot = sum(x for _, x in B); gb = tot / 1e9; acc = 0; t95 = t99 = None
                for b, x in B:
                    acc += x
                    if t95 is None and acc >= 0.95 * tot: t95 = b
                    if t99 is None and acc >= 0.99 * tot: t99 = b
                W.writerow([cfg, node, s["step"], k, f"{min(ts)-lo:.2f}", f"{t95-lo:.2f}", f"{t99-lo:.2f}", f"{max(ts)-lo:.2f}", f"{gb:.2f}",
                            f"{hi-lo:.2f}", f"{float(s['rank_max_compute_s']):.2f}"])
