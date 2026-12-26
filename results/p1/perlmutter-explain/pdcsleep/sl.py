#!/usr/bin/env python3
"""pdc-sleep per-run metrics. Usage: sl.py results_dir cfg... > sl_runs.csv
step = mean steady step (steps 2-9); first/last step; exposed I/O = mean io_issue+io_wait (steps 2-9);
t_final = server close (close_server, the final flush); srv_* from sampler: pdc_server wchar and CPU, all nodes."""
import csv, glob, gzip, sys, statistics as st, collections
R = sys.argv[1]
w = csv.writer(sys.stdout)
w.writerow(["config","mode","prog","rep","step_s","first_s","last_s","compute_s","exposed_io_s","close_s","t_total_s",
            "srv_gb_node","srv_write_span_s","srv_gbs_node","srv_cpu_s_node_per_step","srv_cpu_cores_node","main_cpu_compute_s"])
for cfg in sys.argv[2:]:
    s = list(csv.DictReader(open(f"{R}/{cfg}.steps.csv"))); c = list(csv.DictReader(open(f"{R}/{cfg}.csv")))[-1]
    step = [float(x["t_step_end"]) - float(x["t_step_start"]) for x in s]
    io = [float(x["io_issue_s"]) + float(x["io_wait_s"]) for x in s]
    comp = [float(x["rank_max_compute_s"]) for x in s]
    t0 = float(s[0]["t_step_start"]); tend = float(s[-1]["t_step_end"])
    gb = []; span = []; cpu = []; wall = []
    for tf in glob.glob(f"{R}/{cfg}.node*.threads.csv"):
        srv = {r["tid"] for r in csv.DictReader(open(tf)) if r["proc_comm"] == "pdc_server"}
        spid = {r["pid"] for r in csv.DictReader(open(tf)) if r["proc_comm"] == "pdc_server"}
        wch = collections.defaultdict(int); tw = []; cp = 0.0; last = {}; tmin = tmax = None
        for r in csv.DictReader(gzip.open(tf.replace(".threads.csv", ".samples.csv.gz"), "rt")):
            if r["tid"] not in srv: continue
            t = float(r["t"]); tmin = t if tmin is None else min(tmin, t); tmax = t if tmax is None else max(tmax, t)
            cp += float(r["run_s"] or 0)
            if r["wchar"]: wch[round(t, 1)] += float(r["wchar"])
        tw = [t for t, v in wch.items() if v > 1e6]
        gb.append(sum(wch.values()) / 1e9); span.append((max(tw) - min(tw) + 0.1) if tw else 0.0)
        cpu.append(cp); wall.append((tmax - tmin) if tmax else 1)
    n = len(s); close = ""
    for line in open(f"{R}/{cfg}.pdc_server.log", errors="replace"):
        if "total close time" in line: close = line.split("=")[-1].strip()
    w.writerow([cfg, c["mode"], "sleep" if "-sleep-" in cfg else "busy", cfg[-2:], "%.3f" % st.mean(step[1:9]),
                "%.3f" % step[0], "%.3f" % step[-1], "%.3f" % st.mean(comp[1:9]), "%.3f" % st.mean(io[1:9]),
                close, c["t_total"], "%.2f" % st.mean(gb), "%.2f" % st.mean(span),
                "%.3f" % (st.mean(gb) / st.mean(span) if st.mean(span) else 0), "%.2f" % (st.mean(cpu) / n),
                "%.2f" % st.mean(cp_ / wl for cp_, wl in zip(cpu, wall)), c["main_cpu_s_compute"]])
