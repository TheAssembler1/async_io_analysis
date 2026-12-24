#!/usr/bin/env python3
"""Read-only: per-config, per-node thread / GPU breakdown of WarpX runs from the sampler files
(<cfg>.node<nid>.threads.csv, .samples.csv.gz, .gpu.csv) in a Perlmutter results dir.
Usage (on Perlmutter): module load python; python3 warpx_threads.py <results_dir> <cfg> [<cfg>...]
Prints one CSV row per config (averaged over the nodes and ranks).

Per rank: main = thread with tid == pid; bg = other threads with > 1 CPU-s (vol-async Argobots
execution stream / ADIOS2 BP5 async-write threads); small helper threads are ignored.
run_s / wait_s in samples = schedstat run time / run-queue delay per 100 ms tick.
bg episode = contiguous ticks in which any bg thread of the rank was runnable
(run+wait > 20 % of the tick); for sync runs the episode is the main thread's write
(wchar > 0 ticks)."""
import glob, sys, os
import numpy as np, pandas as pd

def episodes(mask, t, dt):
    out, start = [], None
    for i, m in enumerate(mask):
        if m and start is None: start = i
        if (not m or i == len(mask) - 1) and start is not None:
            end = i if m else i - 1
            if end - start >= 2:  # >= 3 ticks (0.3 s)
                out.append((start, end))
            start = None
    return out

def node_stats(prefix):
    th = pd.read_csv(prefix + ".threads.csv")
    th = th[th.role == "client"]
    s = pd.read_csv(prefix + ".samples.csv.gz")
    s = s[s.tid != 0]
    for c in ("run_s", "wait_s", "wchar"):
        s[c] = pd.to_numeric(s[c], errors="coerce").fillna(0)
    res = []
    for pid, g in th.groupby("pid"):
        main = g[g.tid == pid]
        bg = g[(g.tid != pid) & (g.cpu_s > 1.0)]
        ss = s[s.pid == pid]
        m = ss[ss.tid == pid].set_index("t").sort_index()
        b = ss[ss.tid.isin(bg.tid)].groupby("t")[["run_s", "wait_s", "wchar"]].sum()
        b = b.reindex(m.index).fillna(0)
        dt = m.dt.astype(float).values
        t = m.index.values
        r = {"main_cpu_s": float(main.cpu_s.sum()), "bg_cpu_s": float(bg.cpu_s.sum()),
             "n_bg_threads": len(bg),
             "main_run_s": m.run_s.sum(), "main_rqwait_s": m.wait_s.sum(),
             "bg_run_s": b.run_s.sum(), "bg_rqwait_s": b.wait_s.sum(),
             "main_wchar_gib": m.wchar.sum() / 2**30, "bg_wchar_gib": b.wchar.sum() / 2**30,
             "wall_s": float(t[-1] - t[0]) if len(t) else np.nan,
             "main_runnable_frac": ((m.run_s + m.wait_s) / np.maximum(dt, 1e-9)).clip(0, 1).mean()}
        if len(bg):
            mask = ((b.run_s + b.wait_s).values > 0.2 * dt)
        else:
            mask = (m.wchar.values > 0)
        eps = episodes(mask, t, dt)
        if eps:
            dur = [dt[a:e + 1].sum() for a, e in eps]
            sel = np.zeros(len(t), bool)
            for a, e in eps: sel[a:e + 1] = True
            writer_run = (b.run_s.values if len(bg) else m.run_s.values)[sel].sum()
            wbytes = (b.wchar.values if len(bg) else m.wchar.values)[sel].sum()
            r.update({"n_episodes": len(eps), "episode_wall_s_mean": float(np.mean(dur)),
                      "episode_writer_cpu_s_mean": writer_run / len(eps),
                      "episode_writer_cpu_share": writer_run / sum(dur),
                      "episode_main_run_share": m.run_s.values[sel].sum() / sum(dur) if len(bg) else np.nan,
                      "episode_main_rqwait_share": m.wait_s.values[sel].sum() / sum(dur),
                      "episode_write_mibs": wbytes / 2**20 / sum(dur)})
        res.append(r)
    out = pd.DataFrame(res).mean(numeric_only=True).to_dict()
    try:
        gp = pd.read_csv(prefix + ".gpu.csv")
        busy = []
        for _, gg in gp.groupby("gpu"):
            gg = gg.sort_values("t")
            d = np.diff(gg.t.values, append=gg.t.values[-1])
            busy.append((gg.sm.values / 100.0 * d).sum())
        act = gp[gp.sm > 0]
        out["gpu_busy_s_mean"] = float(np.mean(busy))
        out["gpu_active_span_s"] = float(act.t.max() - act.t.min()) if len(act) else np.nan
        out["gpu_sm_mean_when_active"] = float(act.sm.mean()) if len(act) else np.nan
    except Exception as e:
        out["gpu_err"] = str(e)
    return out

def main():
    d = sys.argv[1]
    rows = []
    for cfg in sys.argv[2:]:
        nodes = sorted(glob.glob(os.path.join(d, cfg + ".node*.threads.csv")))
        per = [node_stats(p[:-len(".threads.csv")]) for p in nodes]
        if not per: continue
        row = pd.DataFrame(per).mean(numeric_only=True).to_dict()
        row = {"config": cfg, "nodes_sampled": len(per), **row}
        rows.append(row)
    pd.DataFrame(rows).to_csv(sys.stdout, index=False, float_format="%.3f")

if __name__ == "__main__":
    main()
