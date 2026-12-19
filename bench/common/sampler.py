#!/usr/bin/env python3
"""Per-node /proc sampler for the async I/O study (stdlib only, one instance per node).

  sampler.py --prefix $AIO_OUTDIR/<config>.node<host> [--interval-ms 100] [--slow-ms 1000]
             [--comm aio_bench,pdc_server,python3] [--config <id>] [--stop-file F] [--max-s S]

Started by bench/common/launch.sh (AIO_SAMPLE=1) before the workload and stopped after it by
creating --stop-file (or SIGTERM/SIGINT). Every --interval-ms it writes deltas over the last
interval; every timestamp `t` is CLOCK_REALTIME seconds (time.time()) at the END of the interval
and `dt` its length, so a row covers [t-dt, t] and joins with the steps CSV phase timestamps
(t_compute_start / t_compute_end / t_io_end, also CLOCK_REALTIME).

Files (appended: several launches of one config land in the same files, each launch starts with
its own header line; readers split on lines that start with "t," / "host,"):
  <prefix>.samples.csv.gz  one row per active thread per interval (idle threads are skipped;
      a non-main thread that used < --hot-cpu-ms of CPU in the last --slow-ms period is read only
      every --slow-ms, and its dt is the time since its previous read):
      t,dt,pid,tid,cpu,utime_s,stime_s,run_s,wait_s,slices,vcsw,nvcsw,minflt,majflt,rchar,wchar,syscr,syscw
      cpu      = CPU the thread last ran on (/proc/<pid>/task/<tid>/stat field 39; for a thread
                 pinned to one CPU, fast ticks read only schedstat and report that CPU, and
                 utime/stime/minflt/majflt then accumulate into the next slow-tick row)
      run_s    = schedstat field 1 (time on CPU, ns precision); wait_s = schedstat field 2
                 (time runnable but waiting for a CPU = core contention); slices = field 3
      vcsw/nvcsw = voluntary / involuntary context switches (status): slow ticks only (--slow-ms,
                 delta since the previous slow read), empty otherwise
      rchar/wchar/syscr/syscw = bytes / syscalls through read()/write() of THIS thread (io)
      tid=0 rows: whole-process utime/stime/minflt/majflt deltas (include threads that exited
      between two scans; why.py turns the difference into class "short_lived")
  <prefix>.threads.csv     one row per thread when first seen and again at exit (last row wins):
      host,pid,tid,rank,role,proc_comm,comm,affinity,main_cpu,async_cpu,bind_cpus,first_t,last_t,cpu_s,aff_changes
      (rank, role client|server and main/async CPU come from the environment set by aio_bind.sh;
      affinity = Cpus_allowed_list, refreshed with every status read: MPI_Init (hwloc) and ABT_init
      re-pin the main thread transiently, so the first row can show a probe CPU; the exit row
      holds the final one, aff_changes counts changes seen)
  <prefix>.node.csv.gz     node counters: vmstat deltas (pgpgin/out, pgfault, pgmajfault,
      nr_dirtied, nr_written) and gauges (nr_dirty, nr_writeback), meminfo Dirty/Writeback/Cached,
      procs_running/procs_blocked, PSI cpu/memory/io stall deltas, Lustre llite (client syscall
      side) and osc (RPCs to OSTs, slow rate) bytes/ops, network bytes, Slingshot CXI counters
  <prefix>.cpu.csv.gz      per-CPU time deltas (s) for the CPUs the workload processes may run on
                           (cpu=-1 = sum of all other CPUs of the node)
  <prefix>.gpu.csv         nvidia-smi dmon / amd-smi monitor output at 1 s (if a GPU tool exists)
  <prefix>.sampler.json    sources found, ticks, the sampler's own CPU time (overhead)
"""
import argparse
import gzip
import glob
import json
import os
import resource
import signal
import socket
import subprocess
import sys
import threading
import time

CLK = os.sysconf("SC_CLK_TCK")
UID = os.getuid()
RANK_VARS = ("SLURM_PROCID", "FLUX_TASK_RANK", "OMPI_COMM_WORLD_RANK", "PMI_RANK", "PALS_RANKID", "PMIX_RANK")
VMSTAT_DELTA = ("pgpgin", "pgpgout", "pgfault", "pgmajfault", "nr_dirtied", "nr_written")
VMSTAT_GAUGE = ("nr_dirty", "nr_writeback")
MEMINFO = ("Dirty", "Writeback", "Cached", "MemFree")
# Slingshot-11 Cassini NIC counters, /sys/class/cxi/cxi<N>/device/telemetry/<name>, file content
# "<value>@<sec>.<nsec>". Names from the HPE Cassini performance counter guide
# https://cpe.ext.hpe.com/docs/24.11/getting_started/HPE-Cassini-Performance-Counters.html
# (lower-cased sysfs names). CONFIRM on a compute node: ls /sys/class/cxi/cxi0/device/telemetry
# (hni_*_ok_octets are not in that guide; they are read only if present). AIO_SAMPLE_CXI overrides.
CXI_DEFAULT = ("hni_sts_tx_ok_octets,hni_sts_rx_ok_octets,"
               "hni_pkts_sent_by_tc_0,hni_pkts_sent_by_tc_1,hni_pkts_recv_by_tc_0,hni_pkts_recv_by_tc_1,"
               "hni_tx_paused_0,hni_tx_paused_1,hni_rx_paused_0,hni_rx_paused_1,"
               "pct_no_tct_nacks,pct_trs_rsp_nack_drops,"
               "parbs_tarb_pi_posted_blocked_cnt,parbs_tarb_pi_non_posted_blocked_cnt")
LUSTRE_KEYS = ("read_bytes", "write_bytes")
# launcher / wrapper processes that inherit the job environment but are not the workload
NOT_WORKLOAD = {"bash", "sh", "dash", "srun", "flux", "flux-shell", "flux-broker", "mpiexec", "mpirun",
                "prterun", "prted", "orted", "hydra_pmi_proxy", "hydra_pmi_proxy", "taskset", "env", "sleep",
                "tee", "timeout", "cat", "sed", "awk", "grep", "head", "tail", "slurmstepd", "nvidia-smi",
                "amd-smi", "rocm-smi", "lctl", "lfs", "time", "nsys"}


def expand(s):
    out = set()
    for part in s.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    return out


class Reader:
    """Keeps /proc and /sys files open and re-reads them with pread (no open/close per sample)."""

    def __init__(self):
        self.fds = {}

    def read(self, path):
        fd = self.fds.get(path)
        try:
            if fd is None:
                fd = os.open(path, os.O_RDONLY)
                self.fds[path] = fd
            return os.pread(fd, 65536, 0).decode("ascii", "replace")
        except OSError:
            self.drop(path)
            return None

    def fd(self, path):
        fd = self.fds.get(path)
        if fd is None:
            fd = self.fds[path] = os.open(path, os.O_RDONLY)
        return fd

    def drop(self, path):
        fd = self.fds.pop(path, None)
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def drop_prefix(self, prefix):
        for p in [p for p in self.fds if p.startswith(prefix)]:
            self.drop(p)


class CsvOut:
    def __init__(self, path, header, gz=True):
        self.path = path
        self.f = gzip.open(path, "at", compresslevel=1) if gz else open(path, "a")
        self.f.write(",".join(header) + "\n")
        self.n = 0

    def row(self, vals):
        self.f.write(",".join(vals) + "\n")
        self.n += 1

    def flush(self):
        self.f.flush()

    def close(self):
        self.f.close()


def fmt(x):
    if isinstance(x, float):
        return f"{x:.6g}"
    return str(x)


class Sampler:
    def __init__(self, a):
        self.a = a
        self.host = socket.gethostname().split(".")[0]
        self.r = Reader()
        self.me = os.getpid()
        self.comms = {c[:15] for c in a.comm.split(",") if c}
        self.cpu_slow = max(1, round(a.slow_ms / a.interval_ms))
        self.rescan_every = max(1, round(a.rescan_ms / a.interval_ms))
        self.task_scan_every = max(1, round(a.task_scan_ms / a.interval_ms))
        self.seen_pids = {}       # pid -> (tracked comm | None, rejected comm | None)
        self.procs = {}           # pid -> dict(env info, comm, threads)
        self.threads = {}         # (pid, tid) -> dict(prev counters, meta)
        self.job_cpus = set()
        self.sources = {}
        self.overrun = 0
        self.n_threads_total = self.n_procs_total = 0
        self.ticks = 0
        self.stop = False
        self._setup_node_sources()
        p = a.prefix
        self.t_out = CsvOut(p + ".samples.csv.gz",
                            "t,dt,pid,tid,cpu,utime_s,stime_s,run_s,wait_s,slices,vcsw,nvcsw,"
                            "minflt,majflt,rchar,wchar,syscr,syscw".split(","))
        self.th_path = p + ".threads.csv"
        self.th_f = open(self.th_path, "a")
        self.th_f.write("host,pid,tid,rank,role,proc_comm,comm,affinity,main_cpu,async_cpu,bind_cpus,first_t,last_t,cpu_s,aff_changes\n")
        self.n_out = CsvOut(p + ".node.csv.gz", ["t", "dt"] + self.node_cols)
        self.c_out = CsvOut(p + ".cpu.csv.gz", "t,dt,cpu,user_s,system_s,irq_s,iowait_s,idle_s,busy_s".split(","))
        self.gpu = None

    # ------------------------------------------------------------------ node sources
    def _setup_node_sources(self):
        cols = []
        self.has_vm = self.r.read("/proc/vmstat") is not None
        if self.has_vm:
            cols += [f"vm_{k}" for k in VMSTAT_DELTA] + [f"vm_{k}" for k in VMSTAT_GAUGE]
        self.has_mem = self.r.read("/proc/meminfo") is not None
        if self.has_mem:
            cols += [f"mem_{k}_kB" for k in MEMINFO]
        cols += ["procs_running", "procs_blocked", "ctxt"]
        self.psi = [r for r in ("cpu", "memory", "io") if self.r.read(f"/proc/pressure/{r}") is not None]
        for r in self.psi:
            cols += [f"psi_{r}_some_s"] + ([f"psi_{r}_full_s"] if r != "cpu" else [])
        # Lustre: llite = client VFS side (bytes the application handed to Lustre, incl. page-cache
        # hits), osc = per-OST RPC side (bytes actually sent to / fetched from OSTs).
        self.llite = sorted(glob.glob("/proc/fs/lustre/llite/*/stats") + glob.glob("/sys/kernel/debug/lustre/llite/*/stats"))
        self.llite = [p for p in self.llite if self.r.read(p) is not None]
        self.osc = sorted(glob.glob("/proc/fs/lustre/osc/*/stats") + glob.glob("/sys/kernel/debug/lustre/osc/*/stats"))
        self.osc = [p for p in self.osc if os.access(p, os.R_OK)]
        self.lctl = None
        if not self.llite and (os.path.isdir("/proc/fs/lustre") or os.path.isdir("/sys/fs/lustre")):
            for c in ("lctl", "/usr/sbin/lctl", "/sbin/lctl"):
                if subprocess.call(["sh", "-c", f"command -v {c} >/dev/null"]) == 0:
                    self.lctl = c
                    break
            # stats live in debugfs, which many systems (Perlmutter, Tuolumne) keep root-only: then
            # lctl exists but returns nothing, so record "none" instead of empty columns.
            if self.lctl and not self._lctl("llite.*.stats").strip():
                self.lctl = None
        if self.llite or self.lctl:
            cols += ["llite_read_bytes", "llite_write_bytes", "llite_read_ops", "llite_write_ops"]
        if self.osc or self.lctl:
            cols += ["osc_read_bytes", "osc_write_bytes", "osc_read_ops", "osc_write_ops"]
        self.sources["lustre"] = ("proc" if self.llite else ("lctl" if self.lctl else "none"))
        self.sources["lustre_llite_files"] = len(self.llite)
        self.sources["lustre_osc_files"] = len(self.osc)
        # Slingshot CXI
        names = [n for n in os.environ.get("AIO_SAMPLE_CXI", CXI_DEFAULT).split(",") if n]
        self.cxi = {}
        for dev in sorted(glob.glob("/sys/class/cxi/cxi*/device/telemetry")):
            for n in names:
                p = f"{dev}/{n}"
                if self.r.read(p) is not None:
                    self.cxi.setdefault(n, []).append(p)
        cols += [f"cxi_{n}" for n in names if n in self.cxi]
        self.sources["cxi_counters"] = sorted(self.cxi)
        # plain netdev counters (NB: Slingshot RDMA via libfabric CXI bypasses hsn* netdev counters)
        self.nets = [d for d in sorted(glob.glob("/sys/class/net/*")) if os.path.basename(d) != "lo"]
        if self.nets:
            cols += ["net_rx_bytes", "net_tx_bytes"]
        self.sources["net_ifaces"] = [os.path.basename(d) for d in self.nets]
        self.node_cols = cols
        # counters read only on slow ticks: delta against the previous slow read
        self.slow_cols = {c for c in cols if c.startswith("osc_") or (self.lctl and c.startswith("llite_"))}
        self.prev_node = None
        self.prev_slow = None

    def _lustre_sum(self, paths, text=None):
        rb = wb = ro = wo = 0
        chunks = [text] if text is not None else [self.r.read(p) or "" for p in paths]
        for txt in chunks:
            for line in txt.splitlines():
                f = line.split()
                if len(f) >= 7 and f[0] in LUSTRE_KEYS:
                    # "<name> <count> samples [bytes] <min> <max> <sum> [<sumsq>]"
                    if f[0] == "read_bytes":
                        ro += int(f[1]); rb += int(f[6])
                    else:
                        wo += int(f[1]); wb += int(f[6])
        return rb, wb, ro, wo

    def _lctl(self, what):
        try:
            return subprocess.run([self.lctl, "get_param", "-n", what], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
                                  timeout=5).stdout
        except Exception:
            return ""

    def _read_node(self, slow):
        v = {}
        if self.has_vm:
            txt = self.r.read("/proc/vmstat") or ""
            for line in txt.splitlines():
                k, _, val = line.partition(" ")
                if k in VMSTAT_DELTA or k in VMSTAT_GAUGE:
                    v[f"vm_{k}"] = int(val)
        if self.has_mem:
            for line in (self.r.read("/proc/meminfo") or "").splitlines():
                k, _, rest = line.partition(":")
                if k in MEMINFO:
                    v[f"mem_{k}_kB"] = int(rest.split()[0])
        cpus = {}
        for line in (self.r.read("/proc/stat") or "").splitlines():
            if line.startswith("cpu") and line[3:4].isdigit():
                f = line.split()
                cpus[int(f[0][3:])] = [int(x) for x in f[1:9]]
            elif line.startswith(("procs_running", "procs_blocked", "ctxt")):
                k, val = line.split()
                v[k] = int(val)
        for r in self.psi:
            for line in (self.r.read(f"/proc/pressure/{r}") or "").splitlines():
                kind = line.split()[0]
                tot = int(line.rsplit("total=", 1)[1])
                v[f"psi_{r}_{kind}_s"] = tot / 1e6
        if self.llite:
            v["llite_read_bytes"], v["llite_write_bytes"], v["llite_read_ops"], v["llite_write_ops"] = \
                self._lustre_sum(self.llite)
        if slow:
            if self.osc:
                v["osc_read_bytes"], v["osc_write_bytes"], v["osc_read_ops"], v["osc_write_ops"] = \
                    self._lustre_sum(self.osc)
            elif self.lctl:
                v["llite_read_bytes"], v["llite_write_bytes"], v["llite_read_ops"], v["llite_write_ops"] = \
                    self._lustre_sum(None, self._lctl("llite.*.stats"))
                v["osc_read_bytes"], v["osc_write_bytes"], v["osc_read_ops"], v["osc_write_ops"] = \
                    self._lustre_sum(None, self._lctl("osc.*.stats"))
        for n, paths in self.cxi.items():
            s = 0
            for p in paths:
                txt = self.r.read(p)
                if txt:
                    s += int(txt.split("@")[0])
            v[f"cxi_{n}"] = s
        if self.nets:
            rx = tx = 0
            for d in self.nets:
                rx += int(self.r.read(f"{d}/statistics/rx_bytes") or 0)
                tx += int(self.r.read(f"{d}/statistics/tx_bytes") or 0)
            v["net_rx_bytes"], v["net_tx_bytes"] = rx, tx
        return v, cpus

    def _node_row(self, t, dt, slow):
        v, cpus = self._read_node(slow)
        prev = self.prev_node
        self.prev_node = (v, cpus)
        if prev is None:
            return
        pv, pc = prev
        out = []
        gauges = {f"vm_{k}" for k in VMSTAT_GAUGE} | {f"mem_{k}_kB" for k in MEMINFO} | {"procs_running", "procs_blocked"}
        for c in self.node_cols:
            if c not in v:
                out.append("")
            elif c in gauges:
                out.append(fmt(v[c]))
            elif c in self.slow_cols:
                # slow-rate counter: delta vs the last slow read (row of a slow tick only)
                if self.prev_slow is not None and c in self.prev_slow:
                    out.append(fmt(v[c] - self.prev_slow[c]))
                else:
                    out.append("")
            elif c in pv:
                d = v[c] - pv[c]
                out.append(fmt(round(d, 6) if isinstance(d, float) else d))
            else:
                out.append("")
        if slow and self.slow_cols:
            self.prev_slow = {k: v[k] for k in self.slow_cols if k in v}
        self.n_out.row([f"{t:.6f}", f"{dt:.4f}"] + out)
        # per-CPU: job CPUs individually, the rest summed as cpu=-1
        rest = [0] * 8
        have_rest = False
        for c, vals in cpus.items():
            p = pc.get(c)
            if p is None:
                continue
            d = [x - y for x, y in zip(vals, p)]
            if c in self.job_cpus:
                self._cpu_row(t, dt, c, d)
            else:
                rest = [x + y for x, y in zip(rest, d)]
                have_rest = True
        if have_rest:
            self._cpu_row(t, dt, -1, rest)

    def _cpu_row(self, t, dt, c, d):
        # user nice system idle iowait irq softirq steal (ticks)
        user, nice, system, idle, iowait, irq, softirq, steal = d
        busy = user + nice + system + irq + softirq + steal
        self.c_out.row([f"{t:.6f}", f"{dt:.4f}", str(c), fmt((user + nice) / CLK), fmt(system / CLK),
                        fmt((irq + softirq) / CLK), fmt(iowait / CLK), fmt(idle / CLK), fmt(busy / CLK)])

    # ------------------------------------------------------------------ processes / threads
    def _env(self, pid):
        try:
            with open(f"/proc/{pid}/environ", "rb") as f:
                raw = f.read()
        except OSError:
            return None
        env = {}
        for kv in raw.split(b"\0"):
            k, _, val = kv.partition(b"=")
            if k and (k.startswith(b"AIO_") or k.decode("ascii", "replace") in RANK_VARS):
                env[k.decode()] = val.decode("ascii", "replace")
        return env

    def _rescan(self, t):
        try:
            pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
        except OSError:
            return
        live = set(pids)
        for pid in pids:
            if pid == self.me:
                continue
            seen = self.seen_pids.get(pid)
            if seen is not None and (seen[0] is not None or seen[1] is None):
                # tracked (refresh comm after an exec, e.g. a wrapper) or another user's process
                if seen[0] is not None and self.ticks % (self.rescan_every * 4) == 0:
                    try:
                        with open(f"/proc/{pid}/comm") as f:
                            c = f.read().strip()
                        if pid in self.procs and c != self.procs[pid]["comm"]:
                            self.procs[pid]["comm"] = c
                    except OSError:
                        pass
                continue
            ok = None
            comm = None
            try:
                if os.stat(f"/proc/{pid}").st_uid == UID:
                    with open(f"/proc/{pid}/comm") as f:
                        comm = f.read().strip()
                    if seen is not None and seen[1] == comm:
                        continue              # rejected before and not exec'ed since
                    by_comm = comm in self.comms or ("python" in self.comms and comm.startswith("python"))
                    if by_comm or comm not in NOT_WORKLOAD:
                        env = self._env(pid)
                        cfg = (env or {}).get("AIO_CONFIG_ID")
                        # aio_bind.sh exports AIO_BIND_ROLE right before exec'ing the workload, so
                        # any process of this config carrying it is a workload process (any exe
                        # name); the --comm list catches unbound processes (AIO_BIND=off).
                        bound = env is not None and "AIO_BIND_ROLE" in env
                        same_cfg = env is not None and (not self.a.config or cfg == self.a.config
                                                        or (cfg is None and by_comm and not comm.startswith("python")))
                        if same_cfg and (bound or (by_comm and not comm.startswith("python"))):
                            ok = comm
                            rank = next((env[k] for k in RANK_VARS if k in env), "")
                            self.procs[pid] = {"comm": comm, "rank": rank, "env": env}
                            self.n_procs_total += 1
                            st = self.r.read(f"/proc/{pid}/stat")
                            if st:
                                f = st[st.rfind(")") + 2:].split()
                                self.procs[pid]["prev"] = (int(f[11]), int(f[12]), int(f[7]), int(f[9]))
            except OSError:
                pass
            # (tracked comm | None, comm when rejected | None for other users)
            self.seen_pids[pid] = (ok, comm)
        for pid in [p for p in self.seen_pids if p not in live]:
            del self.seen_pids[pid]
        # threads of tracked processes
        for pid in list(self.procs):
            try:
                tids = [int(x) for x in os.listdir(f"/proc/{pid}/task")]
            except OSError:
                self._proc_gone(pid, t)
                continue
            for tid in tids:
                if (pid, tid) not in self.threads:
                    self._new_thread(pid, tid, t)
            for key in [k for k in self.threads if k[0] == pid and k[1] not in tids]:
                self._thread_gone(key, t)

    def _new_thread(self, pid, tid, t):
        base = f"/proc/{pid}/task/{tid}/"
        try:
            with open(base + "comm") as f:
                comm = f.read().strip()
            aff = ""
            with open(base + "status") as f:
                for line in f:
                    if line.startswith("Cpus_allowed_list"):
                        aff = line.split()[1]
        except OSError:
            return
        pr = self.procs[pid]
        env = pr["env"]
        try:
            self.job_cpus |= expand(aff)
        except ValueError:
            pass
        th = {"base": base, "comm": comm, "aff": aff, "first": t, "last": t, "cpu_s": 0.0, "hot": True, "cpu_s_slow": 0.0,
              "ids": (str(pid), str(tid)), "ss": None, "st": None, "sv": None, "io": None, "t_prev": None,
              "pin": None}
        self.threads[(pid, tid)] = th
        self.n_threads_total += 1
        self._baseline(th, t)
        self._write_thread(pid, tid, th)

    def _write_thread(self, pid, tid, th):
        pr = self.procs.get(pid, {"comm": "", "rank": "", "env": {}})
        env = pr["env"]
        q = lambda s: '"' + s + '"' if "," in s else s
        self.th_f.write(",".join([self.host, str(pid), str(tid), pr["rank"], env.get("AIO_BIND_ROLE", ""), pr["comm"], q(th["comm"]),
                                  q(th["aff"]), env.get("AIO_MAIN_CPU", ""), env.get("AIO_ASYNC_CPU", ""),
                                  q(env.get("AIO_BIND_CPUS", "")), f"{th['first']:.6f}", f"{th['last']:.6f}",
                                  f"{th['cpu_s']:.6f}", str(th.get("aff_changes", 0))]) + "\n")

    def _thread_gone(self, key, t):
        th = self.threads.pop(key)
        th["last"] = t
        self._write_thread(key[0], key[1], th)
        for f in ("stat", "schedstat", "status", "io"):
            self.r.drop(th["base"] + f)
        th["ss_fd"] = None

    def _proc_gone(self, pid, t):
        for key in [k for k in self.threads if k[0] == pid]:
            self._thread_gone(key, t)
        self.procs.pop(pid, None)

    def _read_full(self, th, slow=True):
        """stat + schedstat + status + io of a thread -> (stat tuple, schedstat tuple, slow dict)."""
        b = th["base"]
        st = self.r.read(b + "stat")
        if not st:
            return None
        f = st[st.rfind(")") + 2:].split()
        # fields after "(comm)": idx = field_number - 3 (utime 14, stime 15, minflt 10, majflt 12, processor 39)
        stv = (int(f[11]), int(f[12]), int(f[7]), int(f[9]), int(f[36]))
        ss = self.r.read(b + "schedstat")
        ssv = tuple(int(x) for x in ss.split()[:3]) if ss else (0, 0, 0)
        sv = {}
        txt = self.r.read(b + "status") or ""
        j = txt.find("Cpus_allowed_list:")
        if j >= 0:
            aff = txt[j + 18:txt.find("\n", j)].strip()
            # Trust a single-CPU mask for the schedstat-only fast path only once it is the same on
            # two consecutive slow reads: MPI_Init / ABT_init / hwloc re-pin threads transiently.
            newpin = int(aff) if aff.isdigit() else None
            if slow:
                th["pin"] = newpin if newpin is not None and newpin == th.get("pin_cand") else None
                th["pin_cand"] = newpin
            elif newpin != th.get("pin"):
                th["pin"] = None
            if aff != th["aff"]:
                th["aff"] = aff
                try:
                    self.job_cpus |= expand(aff)
                except ValueError:
                    pass
                th["aff_changes"] = th.get("aff_changes", 0) + 1
        i = txt.find("voluntary_ctxt_switches")
        if i >= 0:
            tail = txt[i:].split()
            sv["vcsw"], sv["nvcsw"] = int(tail[1]), int(tail[3])
        return stv, ssv, sv

    def _io(self, th):
        """(rchar, wchar, syscr, syscw) of the thread, or None."""
        if not self.a.thread_io:
            return None
        txt = self.r.read(th["base"] + "io")
        if not txt:
            return None
        x = txt.split(None, 8)
        return int(x[1]), int(x[3]), int(x[5]), int(x[7])

    def _proc_rows(self, t, dt):
        """tid=0 rows: whole-process utime/stime deltas (/proc/<pid>/stat counts exited threads too),
        so why.py can attribute CPU of threads that lived between two scans (e.g. per-step workers)."""
        for pid, pr in self.procs.items():
            st = self.r.read(f"/proc/{pid}/stat")
            if not st:
                continue
            f = st[st.rfind(")") + 2:].split()
            # utime, stime, minflt, majflt of the process (all threads, live and exited)
            cur = (int(f[11]), int(f[12]), int(f[7]), int(f[9]))
            prev = pr.get("prev")
            pr["prev"] = cur
            if prev is None or cur == prev:
                continue
            self.t_out.row([f"{t:.6f}", f"{dt:.4f}", str(pid), "0", "", fmt((cur[0] - prev[0]) / CLK),
                            fmt((cur[1] - prev[1]) / CLK), "", "", "", "", "", str(cur[2] - prev[2]),
                            str(cur[3] - prev[3]), "", "", "", ""])

    def _task_scan(self, t):
        for pid in list(self.procs):
            try:
                tids = os.listdir(f"/proc/{pid}/task")
            except OSError:
                continue
            for x in tids:
                tid = int(x)
                if (pid, tid) not in self.threads:
                    self._new_thread(pid, tid, t)

    def _baseline(self, th, t):
        full = self._read_full(th)
        if full:
            th["st"], th["ss"], th["sv"] = full
            th["io"] = self._io(th)
            th["t_prev"] = t

    def _thread_rows(self, t, dt, slow):
        """Hot threads (new threads, main threads, threads that used >= --hot-cpu-ms of CPU in the
        last slow period) every tick, idle ones only on slow ticks (dt then covers the period). A hot thread
        pinned to one CPU reads schedstat + io on fast ticks; stat/status are read on slow
        ticks, so utime/stime/minflt/majflt/vcsw/nvcsw are filled on
        slow-tick rows only (delta since the previous slow read) and empty otherwise; io
        (rchar/wchar/syscr/syscw) is read with every row (2 preads per hot pinned thread)."""
        hot_s = self.a.hot_cpu_ms / 1000.0
        read = self.r.read
        row = self.t_out.row
        ts = f"{t:.6f}"
        for (pid, tid), th in list(self.threads.items()):
            if not slow and not th["hot"]:
                continue
            spid, stid = th["ids"]
            if slow or th.get("pin") is None:
                full = self._read_full(th, slow)
                if full is None:
                    continue
                stv, ssv, sv = full
                cpu = stv[4]
            else:
                fd = th.get("ss_fd")
                try:
                    if fd is None:
                        fd = th["ss_fd"] = self.r.fd(th["base"] + "schedstat")
                    x = os.pread(fd, 128, 0).split()
                except OSError:
                    self.r.drop(th["base"] + "schedstat")
                    th["ss_fd"] = None
                    continue
                ssv = (int(x[0]), int(x[1]), int(x[2]))
                stv = sv = None
                cpu = th["pin"]
            if slow or self.a.fast_io:
                iov = self._io(th)
                pio, th["io"] = th["io"], iov
                dio = ("", "", "", "") if iov is None or pio is None else tuple(c - p for c, p in zip(iov, pio))
            else:
                dio = ("", "", "", "")
            pss = th["ss"]
            th["ss"] = ssv
            row_dt = t - th["t_prev"] if th["t_prev"] else dt
            th["t_prev"] = t
            th["last"] = t
            if stv is not None:
                pst, th["st"] = th["st"], stv
                psv, th["sv"] = th["sv"], sv
            if pss is None:
                continue
            drun, dwait = ssv[0] - pss[0], ssv[1] - pss[1]
            if stv is None:
                if not drun and not dwait and not any(dio):
                    continue
                run_s = drun / 1e9
                th["cpu_s"] += run_s
                self.t_out.f.write(f"{ts},{row_dt:.4f},{spid},{stid},{cpu},,,{run_s:.6g},{dwait / 1e9:.6g},"
                                   f"{ssv[2] - pss[2]},,,,,{dio[0]},{dio[1]},{dio[2]},{dio[3]}\n")
                self.t_out.n += 1
                continue
            if slow:
                # keep sampling every tick only threads that used >= --hot-cpu-ms in the last slow
                # period (and main threads); idle helpers drop to the slow rate
                used = th["cpu_s"] + max(0, drun) / 1e9 - th["cpu_s_slow"]
                th["hot"] = tid == pid or used >= hot_s
                th["cpu_s_slow"] = th["cpu_s"] + max(0, drun) / 1e9
            if pst is None:
                continue
            d = [a - b for a, b in zip(stv[:4], pst[:4])]
            dsl = {k: sv[k] - psv.get(k, sv[k]) for k in sv} if psv is not None else {}
            if not (drun or dwait or d[0] or d[1] or any(dsl.values()) or any(dio)):
                continue
            run_s = drun / 1e9
            th["cpu_s"] += run_s
            g = dsl.get
            row([ts, f"{row_dt:.4f}", spid, stid, str(cpu), fmt(d[0] / CLK), fmt(d[1] / CLK), fmt(run_s),
                 fmt(dwait / 1e9), str(ssv[2] - pss[2]), str(g("vcsw", "")), str(g("nvcsw", "")), str(d[2]), str(d[3]),
                 str(dio[0]), str(dio[1]), str(dio[2]), str(dio[3])])

    # ------------------------------------------------------------------ GPU
    def start_gpu(self):
        if self.a.gpu_ms > 0:
            self.gpu, self.sources["gpu"] = start_gpu_monitor(self.a.prefix, self.a.gpu_ms)

    # ------------------------------------------------------------------ main loop
    def run(self):
        a = self.a
        iv = a.interval_ms / 1000.0
        t_start = time.time()
        ru0 = resource.getrusage(resource.RUSAGE_SELF)
        self._rescan(t_start)
        self._node_row(t_start, 0.0, True)
        self._thread_rows(t_start, 0.0, True)        # baseline read of every thread
        self._proc_rows(t_start, 0.0)
        self.start_gpu()
        last = t_start
        nxt = t_start + iv
        cost_max = 0.0
        while not self.stop:
            now = time.time()
            if nxt > now:
                time.sleep(nxt - now)
            t = time.time()
            c0 = time.perf_counter()
            self.ticks += 1
            if self.ticks % (self.rescan_every if self.procs else max(1, self.rescan_every // 4)) == 0:
                self._rescan(t)
            if self.ticks % self.task_scan_every == 0:
                self._task_scan(t)
            slow = self.ticks % self.cpu_slow == 0
            self._thread_rows(t, t - last, slow)
            self._proc_rows(t, t - last)
            self._node_row(t, t - last, slow)
            if self.ticks % max(1, round(10 / iv)) == 0:
                for o in (self.t_out, self.n_out, self.c_out):
                    o.flush()
                self.th_f.flush()
            last = t
            nxt += iv
            if nxt < time.time():
                self.overrun += 1
                nxt = time.time() + iv
            cost_max = max(cost_max, time.perf_counter() - c0)
            if a.stop_file and self.ticks % 5 == 0 and os.path.exists(a.stop_file):
                break
            if a.max_s and t - t_start > a.max_s:
                break
        t_end = time.time()
        n_hot = sum(1 for th in self.threads.values() if th["hot"])
        for key in list(self.threads):
            self._thread_gone(key, t_end)
        for o in (self.t_out, self.n_out, self.c_out):
            o.close()
        self.th_f.close()
        if self.gpu:
            self.gpu.terminate()
            try:
                self.gpu.wait(5)
            except Exception:
                self.gpu.kill()
        ru1 = resource.getrusage(resource.RUSAGE_SELF)   # all threads of the sampler (GPU pump incl.)
        wall = t_end - t_start
        cpu = (ru1.ru_utime - ru0.ru_utime) + (ru1.ru_stime - ru0.ru_stime)
        meta = {"host": self.host, "config": a.config, "t_start": t_start, "t_end": t_end,
                "interval_ms": a.interval_ms, "slow_ms": a.slow_ms, "ticks": self.ticks,
                "overruns": self.overrun, "tick_cost_max_ms": round(cost_max * 1e3, 3),
                "sampler_cpu_s": round(cpu, 4), "hot_threads_end": n_hot, "wall_s": round(wall, 3),
                "overhead_pct_of_one_core": round(100 * cpu / wall, 3) if wall > 0 else None,
                "thread_rows": self.t_out.n, "threads_tracked": self.n_threads_total,
                "procs_tracked": self.n_procs_total,
                "job_cpus": sorted(self.job_cpus), "comm": sorted(self.comms), "sources": self.sources,
                "clk_tck": CLK}
        with open(a.prefix + ".sampler.json", "a") as f:
            f.write(json.dumps(meta) + "\n")


def start_gpu_monitor(prefix, gpu_ms):
    """One long-running GPU monitor process; a reader thread timestamps each line (time.time())."""
    sec = max(1, round(gpu_ms / 1000))

    def have(c):
        return subprocess.call(["sh", "-c", f"command -v {c} >/dev/null 2>&1"]) == 0
    if have("nvidia-smi"):
        # u: sm/mem util %, m: fb/bar1 MB used, t: PCIe rx/tx MB/s, p: power/temp
        cmd = ["nvidia-smi", "dmon", "-s", "umtp", "-d", str(sec)]
    elif have("amd-smi"):
        # CONFIRM: amd-smi monitor flags on Tuolumne's ROCm (-u gfx util, -m mem util, -v vram,
        # -r pcie bw, -p power; -w watch seconds; --csv). MI300A is an APU: PCIe bw is not host<->HBM.
        cmd = ["amd-smi", "monitor", "-u", "-m", "-v", "-r", "-p", "-w", str(sec), "--csv"]
    else:
        return None, "none"
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True, bufsize=1)
    except OSError as e:
        return None, f"failed: {e}"
    out = open(prefix + ".gpu.csv", "a")

    def pump():
        header = None
        for line in proc.stdout:
            t = time.time()
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):          # nvidia-smi dmon header / units lines
                f = line.lstrip("#").split()
                if f and f[0] in ("gpu", "Idx") and header is None:
                    header = f
                    out.write("t," + ",".join(header) + "\n")
                continue
            f = [x.strip() for x in line.split(",")] if "," in line else line.split()
            if header is None:              # amd-smi csv: first line is the header
                header = f
                out.write("t," + ",".join(header) + "\n")
                continue
            if f == header:
                continue
            out.write(f"{t:.3f}," + ",".join(f) + "\n")
            out.flush()
        out.close()

    threading.Thread(target=pump, daemon=True).start()
    return proc, " ".join(cmd)


def gpu_only(a):
    """--gpu-only: just the GPU monitor (started by aio_bind.sh on local rank 0 inside the client
    step, where the step's GPUs are visible); ends with the step or on stop file / signal."""
    proc, src = start_gpu_monitor(a.prefix, a.gpu_ms or 1000)
    if proc is None:
        return 0
    stop = []
    for sg in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sg, lambda *_: stop.append(1))
    t0 = time.time()
    while not stop and proc.poll() is None and time.time() - t0 < a.max_s:
        time.sleep(0.5)
        if a.stop_file and os.path.exists(a.stop_file):
            break
    proc.terminate()
    return 0


def pin_housekeeping():
    """Keep the sampler off the benchmark's cores: pin to AIO_SAMPLE_CPU or, by default, the first
    hardware thread of the highest-numbered usable physical core (never used by aio_bind.sh's
    rank groups for CPU workloads: ranks use the first 1-2 cores of each group), and lower its
    priority. Returns the CPU or None."""
    try:
        sysc = {int(c) for c in os.environ.get("AIO_SYS_CORES", "").split(",") if c}
        allowed = [c for c in sorted(os.sched_getaffinity(0)) if c not in sysc]
        want = os.environ.get("AIO_SAMPLE_CPU")
        if want:
            cpu = int(want)
        else:
            def first_sibling(c):
                try:
                    with open(f"/sys/devices/system/cpu/cpu{c}/topology/thread_siblings_list") as f:
                        part = f.read().strip().split(",")[0]
                    return int(part.split("-")[0])
                except OSError:
                    return c
            cpu = first_sibling(allowed[-1])
            if cpu not in allowed:
                cpu = allowed[-1]
        os.sched_setaffinity(0, {cpu})
        try:
            os.nice(int(os.environ.get("AIO_SAMPLE_NICE", 10)))
        except OSError:
            pass
        return cpu
    except (OSError, ValueError, IndexError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prefix", required=True, help="output prefix; '{host}' is replaced by the short hostname")
    ap.add_argument("--interval-ms", type=float, default=float(os.environ.get("AIO_SAMPLE_MS", 100)))
    ap.add_argument("--slow-ms", type=float, default=float(os.environ.get("AIO_SAMPLE_SLOW_MS", 1000)),
                    help="period of the expensive sources (Lustre osc, lctl)")
    ap.add_argument("--gpu-ms", type=float, default=float(os.environ.get("AIO_SAMPLE_GPU_MS", 1000)))
    ap.add_argument("--rescan-ms", type=float, default=1000, help="period of the /proc scan for new processes")
    ap.add_argument("--task-scan-ms", type=float, default=float(os.environ.get("AIO_SAMPLE_TASK_SCAN_MS", 200)),
                    help="period of the thread list scan of tracked processes (new threads)")
    ap.add_argument("--hot-cpu-ms", type=float, default=10,
                    help="a non-main thread stays sampled every tick while it uses this much CPU per --slow-ms period")
    ap.add_argument("--no-thread-io", dest="thread_io", action="store_false")
    ap.add_argument("--fast-io", type=int, default=int(os.environ.get("AIO_SAMPLE_FAST_IO", 1)),
                    help="1: per-thread io counters on every row (phase-accurate write attribution); "
                         "0: only on slow ticks (~1/3 less sampler CPU)")
    ap.add_argument("--comm", default=os.environ.get("AIO_SAMPLE_COMM", "aio_bench,pdc_server,python,python3"))
    ap.add_argument("--config", default=os.environ.get("AIO_CONFIG_ID", ""))
    ap.add_argument("--stop-file")
    ap.add_argument("--gpu-only", action="store_true", help="run only the GPU monitor")
    ap.add_argument("--max-s", type=float, default=float(os.environ.get("AIO_SAMPLE_MAX_S", 172800)))
    a = ap.parse_args()
    a.prefix = a.prefix.replace("{host}", socket.gethostname().split(".")[0])
    os.makedirs(os.path.dirname(os.path.abspath(a.prefix)), exist_ok=True)
    hk = pin_housekeeping()
    print(f"sampler: pinned to cpu {hk}", file=sys.stderr)
    if a.gpu_only:
        return gpu_only(a)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard == resource.RLIM_INFINITY or hard > soft:
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(hard, 65536) if hard != resource.RLIM_INFINITY else 65536, hard))
    s = Sampler(a)

    def on_sig(*_):
        s.stop = True
    signal.signal(signal.SIGTERM, on_sig)
    signal.signal(signal.SIGINT, on_sig)
    signal.signal(signal.SIGHUP, on_sig)
    s.run()


if __name__ == "__main__":
    sys.exit(main())
