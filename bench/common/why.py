#!/usr/bin/env python3
"""Root-cause join: sampler rows x step phases (used by `collect.py --why`; stdlib only).

  python3 bench/common/why.py --outdir $AIO_OUTDIR [-o results] [--per-step]

For every config with sampler files ($AIO_OUTDIR/<config>.node<host>.*) and a steps CSV that has
the phase timestamps t_compute_start, t_compute_end, t_io_end (absolute CLOCK_REALTIME s,
written by aio_bench), each step is cut into two phases:
  compute = [t_compute_start, t_compute_end]      io = rest of the step: [t_step_start, t_compute_start]
  (reads issued/waited before compute) + [t_compute_end, max(t_io_end, t_step_end)]
(steps CSV = min start / max end over ranks; when <config>.ranks.csv exists, the threads of a
rank's process are attributed with THAT rank's own windows). A sampler row covers [t-dt, t]; its
deltas are split over phases in proportion to the overlap (100 ms rows: phases much shorter than
the interval are smeared, see *_coverage).

Thread classes (per process): main = the main thread (tid == pid) of a client rank;
async = the busiest other thread of a client process (Argobots ES of the async VOL, the BP5
AsyncWrite thread, a PDC client progress thread); helper = remaining client threads (MPI / OFI /
runtime threads); pdc_server = every thread of a pdc_server process; short_lived = CPU of client
threads that lived less than one thread scan (100 ms), from the whole-process rows (tid=0):
process utime+stime minus the seen threads' schedstat CPU time (10 ms tick resolution of
utime/stime: values < 0.02 s are dropped as noise; e.g. per-step worker threads).

<o>.why_threads.csv  config,step,phase,class,n_threads,phase_wall_s,cpu_s,run_delay_s,
    cpu_s_on_own_main_cpu (CPU time on the main CPU of the thread's own process: for a client's
    async thread = time taken from that rank's compute core), cpu_s_on_client_main_cpus (on any
    client rank's main CPU, e.g. a co-located pdc_server),  vcsw,nvcsw,minflt,majflt,write_syscall_bytes,read_syscall_bytes,
    cpus (CPUs the class ran on), cpu_s_per_rank, run_delay_s_per_rank
<o>.why_node.csv     config,step,phase,phase_wall_s,llite_write_bytes,osc_write_bytes,... (Lustre:
    llite = bytes handed to the Lustre client by write()/read(), osc = bytes sent to / read from
    OSTs by RPC), vm_nr_dirtied/_written (pages), mean nr_dirty / nr_writeback (pages),
    mem_Dirty_kB mean, net/cxi deltas, PSI stall seconds, procs_running mean, job_cpus busy s,
    plus <x>_frac_in_phase (share of the config's step-time total of that counter).
"""
import argparse
import csv
import glob
import json
import gzip
import os
import re
import sys
from collections import defaultdict

PHASES = ("compute", "io")
CLASSES = ("main", "async", "helper", "pdc_server")
SUMMARY_CLASSES = CLASSES + ("short_lived",)


def read_multi(path):
    """CSV that may contain several header lines (one per appended launch)."""
    op = gzip.open if path.endswith(".gz") else open
    rows, header = [], None
    try:
        with op(path, "rt", newline="") as f:
            for rec in csv.reader(f):
                if not rec:
                    continue
                if rec[0] in ("t", "host"):
                    header = rec
                    continue
                if header:
                    rows.append(dict(zip(header, rec)))
    except (OSError, EOFError) as e:   # truncated gzip (killed sampler): keep what was read
        print(f"why: {os.path.basename(path)}: {e}", file=sys.stderr)
    return rows


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def expand(s):
    out = set()
    for part in (s or "").replace('"', "").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        elif part.lstrip("-").isdigit():
            out.add(int(part))
    return out


def compact(cpus):
    cpus = sorted(cpus)
    out, i = [], 0
    while i < len(cpus):
        j = i
        while j + 1 < len(cpus) and cpus[j + 1] == cpus[j] + 1:
            j += 1
        out.append(str(cpus[i]) if i == j else f"{cpus[i]}-{cpus[j]}")
        i = j + 1
    return " ".join(out)


def overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


class Windows:
    """Phase windows per step, globally and per (host, pid)."""

    def __init__(self, steps, ranks):
        self.glob = []          # (step, phase, t0, t1)
        for r in steps:
            s, c0, c1, i1 = r.get("step"), fnum(r.get("t_compute_start")), fnum(r.get("t_compute_end")), fnum(r.get("t_io_end"))
            if None in (c0, c1, i1):
                continue
            self.glob += self.phases(r, s, c0, c1, i1)
        self.proc = defaultdict(list)
        for r in ranks:
            s, c0, c1, i1 = r.get("step"), fnum(r.get("t_compute_start")), fnum(r.get("t_compute_end")), fnum(r.get("t_io_end"))
            if None in (c0, c1, i1):
                continue
            key = (r.get("host", "").split(".")[0], r.get("pid", ""))
            self.proc[key] += self.phases(r, s, c0, c1, i1)
        for k in self.proc:
            self.proc[k].sort(key=lambda w: w[2])
        self.glob.sort(key=lambda w: w[2])
        self.t0 = self.glob[0][2] if self.glob else None
        self.t1 = max(w[3] for w in self.glob) if self.glob else None

    @staticmethod
    def phases(r, s, c0, c1, i1):
        """compute = [t_compute_start, t_compute_end]; io = everything else in the step, i.e.
        [t_step_start, t_compute_start] (read issue / wait before compute: BD-CATS-IO, restart)
        plus [t_compute_end, max(t_io_end, t_step_end)] (write issue / wait after compute)."""
        out = [(s, "compute", c0, c1)]
        st0, st1 = fnum(r.get("t_step_start")), fnum(r.get("t_step_end"))
        if st0 is not None and st0 < c0:
            out.append((s, "io", st0, c0))
        out.append((s, "io", c1, max(c1, i1, st1 or c1)))
        return out

    def get(self, host, pid):
        return self.proc.get((host, pid)) or self.glob

    @staticmethod
    def split(wins, t, dt):
        """[(step, phase, fraction of the row)] for a row covering [t-dt, t]."""
        if dt <= 0:
            return []
        a0 = t - dt
        out = []
        for s, ph, w0, w1 in wins:
            if w0 >= t:
                break
            ov = overlap(a0, t, w0, w1)
            if ov > 0:
                out.append((s, ph, ov / dt))
        return out


def classify(threads):
    """(host, pid, tid) -> class; threads = last row per thread from <prefix>.threads.csv."""
    by_proc = defaultdict(list)
    for (h, pid, tid), r in threads.items():
        by_proc[(h, pid)].append((tid, r))
    cls = {}
    for (h, pid), lst in by_proc.items():
        role = lst[0][1].get("role", "")
        pcomm = lst[0][1].get("proc_comm", "")
        if role == "server" or pcomm.startswith("pdc_server"):
            for tid, _ in lst:
                cls[(h, pid, tid)] = "pdc_server"
            continue
        main_cpu = next((fnum(r.get("cpu_s")) or 0 for tid, r in lst if tid == pid), 0)
        others = sorted(((fnum(r.get("cpu_s")) or 0, tid) for tid, r in lst if tid != pid), reverse=True)
        busiest = others[0][1] if others and others[0][0] > max(0.005, 0.01 * main_cpu) else None
        for tid, _ in lst:
            cls[(h, pid, tid)] = "main" if tid == pid else ("async" if tid == busiest else "helper")
    return cls


def config_ids(outdir):
    ids = set()
    for p in glob.glob(os.path.join(outdir, "*.node*.samples.csv.gz")):
        m = re.match(r"(.+)\.node[^.]+\.samples\.csv\.gz$", os.path.basename(p))
        if m:
            ids.add(m.group(1))
    return sorted(ids)


NODE_GAUGES = ("vm_nr_dirty", "vm_nr_writeback", "mem_Dirty_kB", "mem_Writeback_kB", "procs_running", "procs_blocked")


def one_config(outdir, cid, per_step):
    sp = os.path.join(outdir, f"{cid}.steps.csv")
    if not os.path.exists(sp):
        return None, None, f"{cid}: no steps CSV"
    steps = read_multi_plain(sp)
    if not steps or "t_compute_start" not in steps[0]:
        return None, None, f"{cid}: steps CSV has no t_compute_start/t_compute_end/t_io_end columns (old aio_bench?); skipped"
    rp = os.path.join(outdir, f"{cid}.ranks.csv")
    ranks = read_multi_plain(rp) if os.path.exists(rp) else []
    W = Windows(steps, ranks)
    if not W.glob:
        return None, None, f"{cid}: no usable phase timestamps"
    phase_wall = defaultdict(float)
    for s, ph, w0, w1 in W.glob:
        phase_wall[(s, ph)] += w1 - w0
    n_ranks = len({r.get("rank") for r in ranks}) or None

    # ---- threads
    acc = defaultdict(lambda: defaultdict(float))     # (step, phase, class) -> metric -> value
    cpus = defaultdict(set)
    tids = defaultdict(set)
    node_acc = defaultdict(lambda: defaultdict(float))
    cov = defaultdict(float)
    resid = defaultdict(float)                        # (step, phase) -> short-lived thread CPU s
    tps = sorted(glob.glob(os.path.join(outdir, f"{cid}.node*.threads.csv")))
    try:      # a config that ran again on other nodes: leave out the earlier attempt's files
        with open(os.path.join(outdir, f"{cid}.env.json")) as f:
            hosts = set(json.load(f).get("hostnames") or [])
    except (OSError, ValueError):
        hosts = set()
    mine = [p for p in tps if os.path.basename(p).split(".node")[-1].split(".")[0] in hosts]
    for tp in mine or tps:
        host_prefix = tp[:-len(".threads.csv")]
        threads = {}
        for r in read_multi(tp):
            threads[(r["host"], r["pid"], r["tid"])] = r          # last row wins
        cls = classify(threads)
        cls_proc = {(h, pid): ("server" if c == "pdc_server" else "client") for (h, pid, tid), c in cls.items()}
        main_cpus = defaultdict(set)
        for (h, pid, tid), r in threads.items():
            if cls.get((h, pid, tid)) == "main":
                mc = fnum(r.get("main_cpu"))
                if mc is not None:
                    main_cpus[h].add(int(mc))
                else:
                    main_cpus[h] |= expand(r.get("affinity"))
        own_main = {}
        for (h, pid, tid), r in threads.items():
            mc = fnum(r.get("main_cpu"))
            if mc is not None:
                own_main[(h, pid)] = int(mc)
        host = next(iter(threads))[0] if threads else os.path.basename(host_prefix).split(".node")[-1]
        for r in read_multi(host_prefix + ".samples.csv.gz"):
            t, dt = fnum(r["t"]), fnum(r["dt"])
            if t is None or not dt or W.t0 is None or t < W.t0 or t - dt > W.t1:
                continue
            tick_cpu = (fnum(r.get("utime_s")) or 0) + (fnum(r.get("stime_s")) or 0)
            if r["tid"] == "0":
                # whole-process row: CPU of threads the sampler never saw (lived < one scan) =
                # process delta - sum of the seen threads' deltas (same tick units), signed, per phase
                if cls_proc.get((host, r["pid"])) == "client":
                    for s, ph, fr in W.split(W.get(host, r["pid"]), t, dt):
                        for k in (s, "all"):
                            resid[(k, ph)] += fr * tick_cpu
                continue
            if cls_proc.get((host, r["pid"])) == "client":
                rs = fnum(r.get("run_s"))
                for s, ph, fr in W.split(W.get(host, r["pid"]), t, dt):
                    for k in (s, "all"):
                        resid[(k, ph)] -= fr * (rs if rs is not None else tick_cpu)
            key = (host, r["pid"], r["tid"])
            c = cls.get(key, "helper")
            run = fnum(r.get("run_s"))
            if run is None:
                run = (fnum(r.get("utime_s")) or 0) + (fnum(r.get("stime_s")) or 0)
            cpu = int(r["cpu"]) if r.get("cpu", "").lstrip("-").isdigit() else None
            for s, ph, fr in W.split(W.get(host, r["pid"]), t, dt):
                for k in (s, "all"):
                    d = acc[(k, ph, c)]
                    d["cpu_s"] += fr * run
                    d["run_delay_s"] += fr * (fnum(r.get("wait_s")) or 0)
                    if cpu is not None and cpu in main_cpus[host]:
                        d["cpu_s_on_client_main_cpus"] += fr * run
                    if cpu is not None and cpu == own_main.get((host, r["pid"])):
                        d["cpu_s_on_own_main_cpu"] += fr * run
                    for m, col in (("vcsw", "vcsw"), ("nvcsw", "nvcsw"), ("minflt", "minflt"), ("majflt", "majflt"),
                                   ("write_syscall_bytes", "wchar"), ("read_syscall_bytes", "rchar")):
                        d[m] += fr * (fnum(r.get(col)) or 0)
                    if cpu is not None and fr * run > 0:
                        cpus[(k, ph, c)].add(cpu)
                    tids[(k, ph, c)].add(key)
        # ---- node counters (summed over nodes)
        for r in read_multi(host_prefix + ".node.csv.gz"):
            t, dt = fnum(r["t"]), fnum(r["dt"])
            if t is None or not dt or t < W.t0 or t - dt > W.t1:
                continue
            for s, ph, fr in W.split(W.glob, t, dt):
                for k in (s, "all"):
                    d = node_acc[(k, ph)]
                    for col, v in r.items():
                        if col in ("t", "dt") or v in ("", None):
                            continue
                        x = fnum(v)
                        if x is None:
                            continue
                        if col in NODE_GAUGES:
                            d[f"{col}_mean"] += fr * dt * x      # time-weighted; divided below
                        else:
                            d[col] += fr * x
                    d["_covered_s"] += fr * dt
                    cov[(k, ph)] += fr * dt
        for r in read_multi(host_prefix + ".cpu.csv.gz"):
            t, dt = fnum(r["t"]), fnum(r["dt"])
            if t is None or not dt or t < W.t0 or t - dt > W.t1 or r.get("cpu") == "-1":
                continue
            for s, ph, fr in W.split(W.glob, t, dt):
                for k in (s, "all"):
                    node_acc[(k, ph)]["job_cpus_busy_s"] += fr * (fnum(r.get("busy_s")) or 0)
                    node_acc[(k, ph)]["job_cpus_iowait_s"] += fr * (fnum(r.get("iowait_s")) or 0)

    steps_keys = ["all"] + ([s for s in sorted({w[0] for w in W.glob}, key=lambda x: int(x))] if per_step else [])
    trows, nrows = [], []
    for k in steps_keys:
        for ph in PHASES:
            wall = sum(v for (s, p), v in phase_wall.items() if p == ph and (k == "all" or s == k))
            for c in CLASSES:
                d = acc.get((k, ph, c))
                if not d:
                    continue
                row = {"config": cid, "step": k, "phase": ph, "class": c, "n_threads": len(tids[(k, ph, c)]),
                       "phase_wall_s": round(wall, 6)}
                for m in ("cpu_s", "run_delay_s", "cpu_s_on_own_main_cpu", "cpu_s_on_client_main_cpus", "vcsw", "nvcsw", "minflt", "majflt",
                          "write_syscall_bytes", "read_syscall_bytes"):
                    row[m] = round(d.get(m, 0.0), 6)
                row["cpus"] = compact(cpus[(k, ph, c)])
                if n_ranks:
                    row["cpu_s_per_rank"] = round(d.get("cpu_s", 0) / n_ranks, 6)
                    row["run_delay_s_per_rank"] = round(d.get("run_delay_s", 0) / n_ranks, 6)
                trows.append(row)
            rv = resid.get((k, ph))
            if rv is not None and rv > 0.02:          # below that: tick (10 ms) rounding noise
                trows.append({"config": cid, "step": k, "phase": ph, "class": "short_lived", "n_threads": "",
                              "phase_wall_s": round(wall, 6), "cpu_s": round(rv, 6)})
            nd = node_acc.get((k, ph))
            if nd:
                c = nd.pop("_covered_s", 0) or 1e-12
                row = {"config": cid, "step": k, "phase": ph, "phase_wall_s": round(wall, 6),
                       "sample_coverage_s": round(c, 6)}
                for col, v in sorted(nd.items()):
                    row[col] = round(v / c, 3) if col.endswith("_mean") else round(v, 6)
                nrows.append(row)
    # share of each counter that fell into each phase (config total over steps)
    tot = defaultdict(float)
    for r in nrows:
        if r["step"] == "all":
            for col, v in r.items():
                if isinstance(v, float) and not col.endswith("_mean") and col not in ("phase_wall_s", "sample_coverage_s"):
                    tot[col] += v
    for r in nrows:
        if r["step"] == "all":
            for col in ("osc_write_bytes", "llite_write_bytes", "osc_read_bytes", "llite_read_bytes",
                        "vm_nr_written", "net_tx_bytes", "cxi_hni_tx_ok_octets"):
                if tot.get(col):
                    r[f"{col}_frac_in_phase"] = round(r.get(col, 0) / tot[col], 4)
    return trows, nrows, None


def read_multi_plain(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def summary(cid, trows, nrows):
    g = {(r["phase"], r["class"]): r for r in trows if r["step"] == "all"}
    n = {r["phase"]: r for r in nrows if r["step"] == "all"}
    out = [f"== {cid}"]
    for ph in PHASES:
        parts = []
        for c in SUMMARY_CLASSES:
            r = g.get((ph, c))
            if r and c == "short_lived":
                parts.append(f"short-lived threads: cpu {r['cpu_s']:.3g}s")
            elif r:
                parts.append(f"{c}: cpu {r['cpu_s']:.3g}s (on own rank's CPU {r['cpu_s_on_own_main_cpu']:.3g}s, any rank's {r['cpu_s_on_client_main_cpus']:.3g}s) "
                             f"run-delay {r['run_delay_s']:.3g}s nvcsw {r['nvcsw']:.0f} wr {r['write_syscall_bytes'] / 1e6:.3g}MB "
                             f"cpus[{r['cpus']}]")
        wall = next((r["phase_wall_s"] for r in trows if r["step"] == "all" and r["phase"] == ph), 0)
        out.append(f"  {ph:7s} wall {wall:.3g}s | " + " | ".join(parts))
        nr = n.get(ph)
        if nr:
            bits = []
            for col, lab in (("llite_write_bytes", "lustre-client wr"), ("osc_write_bytes", "OST wr"),
                             ("vm_nr_dirtied", "pages dirtied"), ("vm_nr_written", "pages written"),
                             ("vm_nr_dirty_mean", "mean dirty pages"), ("net_tx_bytes", "net tx"),
                             ("cxi_hni_tx_ok_octets", "cxi tx"), ("psi_cpu_some_s", "psi cpu"),
                             ("psi_io_some_s", "psi io"), ("job_cpus_busy_s", "job CPUs busy")):
                if col in nr:
                    v = nr[col]
                    fr = nr.get(col + "_frac_in_phase")
                    bits.append(f"{lab} {v:.4g}" + (f" ({100 * fr:.0f}%)" if fr is not None else ""))
            out.append("          node: " + ", ".join(bits))
    return "\n".join(out)


def write(path, rows):
    cols = []
    for r in rows:
        cols += [k for k in r if k not in cols]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def run(outdir, out_prefix, per_step=False, quiet=False):
    all_t, all_n = [], []
    ids = config_ids(outdir)
    for cid in ids:
        t, n, err = one_config(outdir, cid, per_step)
        if err:
            print(f"why: warning: {err}", file=sys.stderr)
            continue
        all_t += t
        all_n += n
        if not quiet:
            print(summary(cid, t, n))
    write(out_prefix + ".why_threads.csv", all_t)
    write(out_prefix + ".why_node.csv", all_n)
    print(f"why: {len(ids)} configs with sampler data -> {out_prefix}.why_threads.csv ({len(all_t)} rows), "
          f"{out_prefix}.why_node.csv ({len(all_n)} rows)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--outdir", default=os.environ.get("AIO_OUTDIR", "."))
    ap.add_argument("-o", "--output", default="results")
    ap.add_argument("--per-step", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    run(a.outdir, os.path.splitext(a.output)[0], a.per_step, a.quiet)


if __name__ == "__main__":
    main()
