#!/usr/bin/env python3
"""PDC hand-off log, weak scaling (Halo + VPIC-IO, 2:1, 32 ppn, 256 MiB/rank, PDC async, servers on reserved cores).
Per node count, means over the steady steps 2-9 (0-based 1..8):
  handoff_mean_s / handoff_max_s : done_t - started_t per rank (transfer to the servers after start_all), mean / max over ranks
  last_done_from_issue_s         : last rank's done_t - first rank's issue_t
  issue_mean_s / issue_max_s     : started_t - issue_t per rank (object create + start_all)
  handoff_gbs                    : step bytes / (last done_t - first started_t)
  srv_first_s / srv_t99_s        : server write() on the first node: first bucket > 1 MB and 99% of bytes, after issue
                                   (t_compute_end of the step; xlw_bgspan_steps.csv from fig14-split/bgspan.py)
  srv_gbs                        : that node's bytes / (t99 - first)
  step_s, compute_s, wait_s      : from steps.csv; step_orig_s = the original 10-step run (Fig 14) of the same config
Usage: weak.py  (run in this folder) -> weak.csv"""
import csv, statistics as st, collections
CFG = [(1, "T2-0078"), (2, "T2-0084"), (4, "T2-0090"), (8, "T1-0063-N8"), (16, "T1-0063"), (32, "T1-0063-N32")]
ORIG = {}
for f in ("../../../perlmutter-10step/p1_perlmutter_10step.steps.csv", "../../../perlmutter-32node/p1_perlmutter_32node.steps.csv"):
    for r in csv.DictReader(open(f)):
        try: ORIG.setdefault(r["config"], {})[int(r["step"])] = float(r["t_step_end"]) - float(r["t_step_start"])
        except ValueError: pass
srv = collections.defaultdict(dict)
for r in csv.DictReader(open("xlw_bgspan_steps.csv")):
    if r["cls"] == "srv": srv[r["config"]][int(r["step"])] = r
m = lambda xs: st.mean(xs) if xs else float("nan")
out = []
for n, c in CFG:
    cfg = "XLW-" + c
    S = {int(r["step"]): r for r in csv.DictReader(open(f"runs/{cfg}.steps.csv"))}
    X = collections.defaultdict(list)
    for r in csv.DictReader(open(f"runs/{cfg}.xfer.csv")): X[int(r["step"])].append({k: float(r[k]) for k in ("issue_t", "started_t", "done_t")})
    steady = [s for s in sorted(S) if 0 < s < max(S)]
    hm, hx, ld, im, ix, gbs, sf, s99, sg = ([] for _ in range(9))
    for s in steady:
        R = X[s]; ho = [r["done_t"] - r["started_t"] for r in R]; iss = [r["started_t"] - r["issue_t"] for r in R]
        hm.append(m(ho)); hx.append(max(ho)); im.append(m(iss)); ix.append(max(iss))
        ld.append(max(r["done_t"] for r in R) - min(r["issue_t"] for r in R))
        gbs.append(float(S[s]["bytes"]) / 1e9 / (max(r["done_t"] for r in R) - min(r["started_t"] for r in R)))
        v = srv[cfg].get(s)
        if v:
            f, t99, gb = float(v["first_s"]), float(v["t99_s"]), float(v["gb"])
            sf.append(f); s99.append(t99); sg.append(gb / (t99 - f) if t99 > f else float("nan"))
    step = [float(S[s]["t_step_end"]) - float(S[s]["t_step_start"]) for s in steady]
    o = ORIG.get(c, {}); so = [o[s] for s in steady if s in o]
    out.append(dict(nodes=n, config=cfg, orig_config=c, ranks=len(X[steady[0]]), gib_per_step=round(float(S[steady[0]]["bytes"]) / 2**30, 1),
                    handoff_mean_s=m(hm), handoff_max_s=m(hx), last_done_from_issue_s=m(ld), issue_mean_s=m(im), issue_max_s=m(ix),
                    handoff_gbs=m(gbs), srv_first_s=m(sf), srv_t99_s=m(s99), srv_gbs=m(sg),
                    compute_s=m([float(S[s]["rank_max_compute_s"]) for s in steady]), wait_s=m([float(S[s]["io_wait_s"]) for s in steady]),
                    step_s=m(step), step_orig_s=m(so)))
with open("weak.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0])); w.writeheader()
    for r in out: w.writerow({k: (f"{v:.3f}" if isinstance(v, float) else v) for k, v in r.items()})
for r in out: print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})
