#!/usr/bin/env python3
"""Core-sharing test: one row per run. Steady steps 2-9 (0-based 1..N-2).
  step_s           mean step time (t_step_end - t_step_start), absolute
  first_s, last_s  step 1 and the last step (incl. final drain)
  compute_s        rank-max compute (steps.csv)
  exposed_io_s     io_issue_s + io_wait_s (steps.csv)
  infl_s           compute_s - compute_s of the same layout/repeat sync baseline
  bg_cpu_slow_s    background-thread CPU during compute of the slowest rank (ranks.csv bg_cpu_s_compute at slowest_rank)
  bg_cpu_mean_s    the same, mean over ranks
  bg_on_main_core  share of all background-thread run time (sampler, every rank) on the physical core its main thread
                   ran on most; procs_sampled = ranks the sampler saw on all nodes
Usage: cs.py results_dir cfg... > cs_runs.csv"""
import csv, gzip, glob, sys, collections, statistics as st
R = sys.argv[1]
def rows(f, op=open):
    hdr = None
    for line in op(f, "rt"):
        line = line.rstrip("\n")
        if line.startswith(("t,", "host,", "step,")): hdr = line.split(","); continue
        if hdr: yield dict(zip(hdr, next(csv.reader([line]))))
def sampler(cfg):
    thr = {}
    for f in glob.glob(f"{R}/{cfg}.node*.threads.csv"):
        for r in rows(f): thr[(f, r["pid"], r["tid"])] = r
    cpu = collections.defaultdict(collections.Counter)
    for f in glob.glob(f"{R}/{cfg}.node*.samples.csv.gz"):
        tf = f.replace(".samples.csv.gz", ".threads.csv")
        try:
            for r in rows(f, gzip.open):
                if r["tid"] == "0" or r["cpu"] == "": continue
                cpu[(tf, r["pid"], r["tid"])][int(r["cpu"]) % 128] += float(r["run_s"] or 0)
        except EOFError: pass
    procs = {(k[0], k[1]) for k, t in thr.items() if "aio_bench" in t.get("proc_comm", "")}
    on = tot = 0.0
    for (tf, pid) in procs:
        mc = cpu[(tf, pid, pid)].most_common(1)
        if not mc: continue
        core = mc[0][0]
        for k, c in cpu.items():
            if k[0] == tf and k[1] == pid and k[2] != pid:
                s = sum(c.values()); tot += s; on += c.get(core, 0.0)
    return len(procs), (on / tot if tot > 0 else float("nan"))
W = csv.writer(sys.stdout, lineterminator="\n")
W.writerow(["config", "layout", "kernel", "dm", "mode", "rep", "steps", "step_s", "first_s", "last_s", "compute_s", "exposed_io_s",
            "infl_s", "baseline", "bg_cpu_slow_s", "bg_cpu_mean_s", "bg_on_main_core", "procs_sampled"])
res = {}
for cfg in sys.argv[2:]:
    try: S = list(rows(f"{R}/{cfg}.steps.csv"))
    except FileNotFoundError: continue
    n = len(S); st_ = [s for s in S if 0 < int(s["step"]) < n - 1]
    rk = collections.defaultdict(dict)
    for r in rows(f"{R}/{cfg}.ranks.csv"): rk[int(r["step"])][r["rank"]] = r
    slow = [float(rk[int(s["step"])].get(s["slowest_rank"], {}).get("bg_cpu_s_compute") or 0) for s in st_]
    mean = [st.mean(float(x["bg_cpu_s_compute"] or 0) for x in rk[int(s["step"])].values()) for s in st_]
    step = lambda s: float(s["t_step_end"]) - float(s["t_step_start"])
    lay, k, dm, mode, rep = cfg[2:].split("-")
    np_, share = sampler(cfg)
    res[cfg] = dict(layout=lay, kernel=k, dm=dm, mode=mode, rep=rep, steps=n, step_s=st.mean(map(step, st_)), first_s=step(S[0]), last_s=step(S[-1]),
                    compute_s=st.mean(float(s["rank_max_compute_s"]) for s in st_),
                    exposed_io_s=st.mean(float(s["io_issue_s"]) + float(s["io_wait_s"]) for s in st_),
                    bg_cpu_slow_s=st.mean(slow), bg_cpu_mean_s=st.mean(mean), bg_on_main_core=share, procs_sampled=np_)
for cfg, r in res.items():
    b = f"CS{r['layout']}-{r['kernel']}-{r['dm']}-sync-{r['rep']}"
    r["baseline"] = b if r["mode"] == "async" else ""
    r["infl_s"] = r["compute_s"] - res[b]["compute_s"] if r["mode"] == "async" and b in res else float("nan")
    f = lambda v: f"{v:.3f}" if isinstance(v, float) else v
    W.writerow([cfg] + [f(r[c]) for c in ["layout", "kernel", "dm", "mode", "rep", "steps", "step_s", "first_s", "last_s", "compute_s", "exposed_io_s",
                                          "infl_s", "baseline", "bg_cpu_slow_s", "bg_cpu_mean_s", "bg_on_main_core", "procs_sampled"]])
