#!/usr/bin/env python3
"""Record the run environment once per config: $AIO_OUTDIR/<config>.env.json (stdlib only).

  envsnap.py snapshot --out <config>.env.json [--exe <workload exe>] [--modules <file>]
  envsnap.py bind --out <config>.env.json --bind-log <config>.bind.csv [--sampler-json glob]

`snapshot` (called by launch.sh aio_setup on the batch node) records: hostnames of the job,
kernel, /proc/cmdline (isolcpus/nohz_full), perf_event_paranoid, vm.dirty_* (page-cache writeback
thresholds), THP, cpufreq governor, lscpu -p, numactl -H, hwloc lstopo XML, module list, DM-related
environment variables (HDF5_*, ABT_*, ADIOS2 params, PDC_*, HG_*, FI_*, MPICH_*, ...), the pins
of the built stack ($AIO_PREFIX/.ready-*), the shared libraries the workload exe resolves (ldd),
MPI version, `lfs getstripe` of AIO_DATADIR and `lfs df` of its file system.
`bind` (called by aio_finalize) adds the binding each process actually got (aio_bind.sh lines)
and the per-node sampler summaries (overhead).
"""
import argparse
import glob
import json
import os
import re
import socket
import subprocess
import sys
import time

ENV_RE = re.compile(r"^(AIO_|HDF5_|H5_|ABT_|ADIOS2_|PDC_|HG_|NA_|FI_|MPICH_|ROMIO_|OMPI_|PMIX_|CXI_|SLINGSHOT_|"
                    r"SLURM_JOB|SLURM_NNODES|SLURM_CPUS|SLURM_NTASKS|FLUX_JOB|OMP_|OPENBLAS_|CUDA_|ROCR_|HIP_|HSA_|"
                    r"DARSHAN|DXT_|LD_LIBRARY_PATH$|LD_PRELOAD$|PATH$|LOADEDMODULES$)")


# Sites put node boot tokens and internal URLs on the kernel command line: keep only the options
# that change performance.
CMDLINE_KEEP = ("isolcpus", "nohz", "rcu_nocb", "hugepage", "default_hugepagesz", "transparent_hugepage",
                "intel_pstate", "amd_pstate", "intel_idle", "processor.", "cpuidle", "idle", "iommu",
                "intel_iommu", "amd_iommu", "mitigations", "nosmt", "numa", "init_on_", "irqaffinity",
                "pageblock_order", "preempt", "systemd.unified_cgroup", "turbo", "skew_tick", "tsc")


def perf_cmdline(text):
    return " ".join(w for w in (text or "").split() if w.startswith(CMDLINE_KEEP) and "://" not in w)


def run(cmd, timeout=20, shell=False):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout, shell=shell)
        return (p.stdout + (p.stderr if p.returncode else "")).strip()
    except Exception as e:  # missing tool, timeout
        return None


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def which(c):
    for d in os.environ.get("PATH", "").split(":"):
        if d and os.access(os.path.join(d, c), os.X_OK):
            return os.path.join(d, c)
    return None


def hostnames():
    if os.environ.get("SLURM_JOB_NODELIST") and which("scontrol"):
        out = run(["scontrol", "show", "hostnames", os.environ["SLURM_JOB_NODELIST"]])
        if out:
            return out.split()
    if os.environ.get("FLUX_URI") and which("flux"):
        out = run(["flux", "hostlist", "--expand", "--delimiter=,", "instance"])  # CONFIRM: flux hostlist syntax
        if out:
            return out.split(",")
    return [socket.gethostname()]


def snapshot(a):
    env = dict(os.environ)
    d = {"time": time.time(), "config": env.get("AIO_CONFIG_ID"), "batch_host": socket.gethostname(),
         "hostnames": hostnames(), "kernel": os.uname().release, "uname": " ".join(os.uname()),
         "cmdline": perf_cmdline(read("/proc/cmdline")),
         "perf_event_paranoid": read("/proc/sys/kernel/perf_event_paranoid"),
         "vm": {k: read(f"/proc/sys/vm/{k}") for k in
                ("dirty_ratio", "dirty_background_ratio", "dirty_bytes", "dirty_background_bytes",
                 "dirty_expire_centisecs", "dirty_writeback_centisecs", "swappiness")},
         "thp": read("/sys/kernel/mm/transparent_hugepage/enabled"),
         "cpufreq_governor": read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
         "schedstats": read("/proc/sys/kernel/sched_schedstats"),
         "nproc": os.cpu_count(),
         "cpus_allowed": next((l.split()[1] for l in open("/proc/self/status") if l.startswith("Cpus_allowed_list")), None),
         "lscpu": run(["lscpu"]), "lscpu_p": run(["lscpu", "-p=CPU,CORE,SOCKET,NODE,CACHE"]),
         "numactl_H": run(["numactl", "-H"]),
         "env": {k: v for k, v in sorted(env.items()) if ENV_RE.match(k)}}
    if which("lstopo"):
        out = os.path.splitext(a.out)[0] + ".topo.xml"
        if run(["lstopo", "--of", "xml", "-f", out]) is not None and os.path.exists(out):
            d["lstopo_xml"] = os.path.basename(out)
    if a.modules and os.path.exists(a.modules):
        d["module_list"] = read(a.modules)
    prefix = env.get("AIO_PREFIX")
    if prefix:
        d["stack_pins"] = {os.path.basename(p)[len(".ready-"):]: read(p) for p in sorted(glob.glob(f"{prefix}/.ready-*"))}
    if a.exe:
        exe = a.exe if os.path.sep in a.exe else (which(a.exe) or a.exe)
        d["exe"] = exe
        d["ldd"] = run(["ldd", exe])
    for c, args in (("mpichversion", []), ("ompi_info", ["--version"]), ("mpiexec", ["--version"]),
                    ("h5cc", ["-showconfig"]), ("adios2-config", ["-v"]), ("fi_info", ["--version"])):
        if which(c):
            out = run([c] + args)
            d.setdefault("versions", {})[c] = out[:4000] if out else out
    datadir = env.get("AIO_DATADIR")
    if datadir and which("lfs"):
        probe = datadir if os.path.exists(datadir) else os.path.dirname(datadir)
        d["lfs_getstripe"] = run(["lfs", "getstripe", "-d", probe])
        d["lfs_df"] = run(["lfs", "df", probe], timeout=60)
    if datadir:
        d["df_datadir"] = run(["df", "-PT", datadir if os.path.exists(datadir) else os.path.dirname(datadir)])
    if which("nvidia-smi"):
        d["gpu"] = {"query": run(["nvidia-smi", "-q", "-d", "CLOCK,PCIE"]), "topo": run(["nvidia-smi", "topo", "-m"])}
    elif which("amd-smi"):
        d["gpu"] = run(["amd-smi", "static"])  # CONFIRM: amd-smi subcommand on Tuolumne
    with open(a.out, "w") as f:
        json.dump(d, f, indent=1)


def bind(a):
    d = {}
    if os.path.exists(a.out):
        with open(a.out) as f:
            d = json.load(f)
    rows = []
    if a.bind_log and os.path.exists(a.bind_log):
        import csv
        for r in csv.reader(open(a.bind_log)):
            if len(r) >= 10:
                rows.append(dict(zip(["host", "role", "rank", "local_rank", "placement", "main_cpu", "async_cpu",
                                      "mask", "usable_cores", "abt_set_affinity"], r)))
    if rows:
        d["binding"] = rows
    s = []
    for p in sorted(glob.glob(a.sampler_json or "")):
        for line in open(p):
            try:
                s.append(json.loads(line))
            except ValueError:
                pass
    if s:
        d["sampler"] = s
    with open(a.out, "w") as f:
        json.dump(d, f, indent=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["snapshot", "bind"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--exe")
    ap.add_argument("--modules")
    ap.add_argument("--bind-log")
    ap.add_argument("--sampler-json")
    a = ap.parse_args()
    (snapshot if a.what == "snapshot" else bind)(a)


if __name__ == "__main__":
    sys.exit(main())
