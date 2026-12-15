#!/usr/bin/env python3
"""Check that each client workload stresses the resource it stands for.

Every kernel runs alone (kprofile, no I/O); every read workload runs with no
compute.  Writes profile.csv, reads.csv and table.md with a verdict per row.

    source scripts/eval/env.sh
    scripts/eval/characterize.py                      # inside a job on Perlmutter / Tuolumne
    scripts/eval/characterize.py --sweep              # also vary each kernel's size
    scripts/eval/characterize.py --nodes 2            # needed to see halo/allreduce on the network

Sizes: AIO_GEMM_N, AIO_STREAM_MB, AIO_HALO_KB, AIO_RED_BYTES, AIO_GPU_XFER_MB.
Verdicts: pass, FAIL, or "not shown" when this machine or node count cannot
show it (no counters, one node, no GPU).
"""
import argparse
import csv
import os
import shutil
import subprocess
import sys
import time

import launch

SWEEP = {"dgemm": ("AIO_GEMM_N", [64, 256, 512]), "stream": ("AIO_STREAM_MB", [1, 8, 128]),
         "halo": ("AIO_HALO_KB", [8, 64, 2048]), "allreduce": ("AIO_RED_BYTES", [1024, 1048576])}
TARGET = {"spin": "core only (control)", "dgemm": "CPU", "stream": "memory bandwidth", "halo": "point-to-point MPI",
          "allreduce": "collective MPI", "heat": "stencil: memory + MPI", "net": "network bandwidth", "gpu-spin": "GPU", "gpu-block": "GPU"}


READS = [("BD-CATS-IO layout", "hdf5", "vpic"), ("BD-CATS-IO layout", "pdc", "vpic"),
         ("halo restart", "hdf5", "flat"), ("halo restart", "adios2", "flat"), ("halo restart", "pdc", "flat")]


def load(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return list(csv.DictReader(f))


def read_stats(r):
    """(I/O share of run time, GB/s, share of the data in the nodes' page cache beforehand, share read from local disks)"""
    t = float(r["t_io_step"]) * int(r["steps"])
    gb = float(r["gb"])
    return t / float(r["t_total"]), gb / t, float(r["cached_gb"]) / gb, float(r["storage_read_gb"]) / gb


def judge_read(r, local_fs):
    io, rate, cached, disk = read_stats(r)
    ok = io >= 0.9 and cached <= 0.05 and (disk >= 0.9 or not local_fs)
    return "pass" if ok else "FAIL", "%.0f%% of time in reads, %.2f GB/s, %.0f%% of the data cached on the nodes beforehand, contents checked" % (
        100 * io, rate, 100 * cached)


def num(r, k):
    return float(r[k]) if r.get(k) not in (None, "") else None


def judge(r):
    """(verdict, evidence) for one kernel row."""
    peak = num(r, "peak_mem_gbs_node")
    mem = num(r, "mem_gbs_node")
    used = num(r, "mem_gbs_node_expected") / peak
    crowd, mpi, off, nic = num(r, "crowding"), num(r, "mpi_frac"), num(r, "offnode_frac"), num(r, "nic_tx_gbs_node")
    fpc = num(r, "flop_per_cycle")
    if fpc is None:  # no counters: FLOPs from the source, clock from the spin kernel
        fpc = num(r, "gflops_rank_expected") / num(r, "clock_ghz")
    multi = int(r["nodes"]) > 1
    tests, say, unseen = [], [], []
    k = r["kernel"]
    if k in ("spin", "dgemm"):
        if mem is None:
            unseen.append("memory traffic")
        else:
            tests.append(mem / peak < 0.10)
            say.append("%.1f%% of peak memory bandwidth" % (100 * mem / peak))
        if crowd is not None:
            tests.append(crowd < 1.15)
            say.append("%.2fx slower with all cores busy" % crowd)
        if k == "dgemm":
            tests.append(fpc >= 8)  # half of 2 x 4-wide FMA per cycle
            say.append("%.1f FLOP/cycle" % fpc)
            say.append("%.0f GFLOP/s per core" % num(r, "gflops_rank_expected"))
    elif k == "stream":
        tests.append(0.75 <= used <= 1.15)  # more than the peak means it runs in cache
        say.append("%.1f of %.1f GB/s peak (%.0f%%)" % (used * peak, peak, 100 * used))
        if crowd is not None:
            say.append("%.1fx slower with all cores busy" % crowd)
        if num(r, "mem_stall_frac") is not None:
            say.append("%.0f%% of cycles stalled on memory" % (100 * num(r, "mem_stall_frac")))
    elif k in ("halo", "allreduce", "net"):
        tests.append(mpi >= 0.9)
        say.append("%.0f%% of time in MPI" % (100 * mpi))
        if k != "allreduce":
            say.append("%.1f GB/s sent per node, %.0f%% of it off-node" % (num(r, "mpi_gbs_node"), 100 * (off or 0)))
        if multi and nic is not None:
            say.append("%.1f GB/s leaving the node's NICs" % nic)
        if not multi:
            unseen.append("network (one node: messages go through shared memory)")
            if mem is not None and k != "allreduce":
                say.append("%.0f%% of peak memory bandwidth" % (100 * mem / peak))
        say.append("%.0f%% CPU busy" % (100 * num(r, "cpu_util")))
    elif k.startswith("gpu"):
        g = num(r, "gpu_kernel_frac")
        tests.append(g >= 0.8)
        say.append("%.0f%% of time in GPU kernels, %.1f GB/s to and %.1f GB/s from the device per rank" %
                   (100 * g, num(r, "gpu_h2d_gbs"), num(r, "gpu_d2h_gbs")))
        if not num(r, "gpu_h2d_gbs"):
            unseen.append("host-to-device traffic (AIO_GPU_XFER_MB is 0)")
    else:
        say.append("%.0f%% MPI, %.0f%% of peak memory bandwidth" % (100 * mpi, 100 * used))
        unseen.append("no single target")
    verdict = "FAIL" if not all(tests) else "pass" if not unseen else "pass, but not shown: " + "; ".join(unseen)
    return verdict if tests else "not judged", ", ".join(say)


def profile(a, kernels, tag="", env=None):
    e = dict(env or {}, AIO_EXPECT_RANKS=str(a.nodes * a.ranks), AIO_CPUMAP=",".join("%d:%d" % (c, c) for c in launch.one_per_core(a.ranks)))
    cmd = launch.mpi(a.nodes, a.ranks, [os.environ["EVAL_PREFIX"] + "/bin/" + a.binary, "--kernels", kernels, "--seconds", str(a.seconds),
                                        "--csv", a.out + "/profile.csv", "--tag", tag])
    log = a.out + "/profile.log"
    if launch.run(cmd, log, e, 900):
        print("kprofile %s failed:\n%s" % (kernels, launch.tail(log)), file=sys.stderr)
        return False
    return True


def reads(a):
    """Write a small run with each data manager, then read it back cold, sync and alone."""
    for name, io, layout in READS:
        d = os.path.join(a.rundir, "read_%s_%s" % (io, layout))
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        if io == "hdf5" and not a.local_fs and shutil.which("lfs"):  # one shared file: stripe it, as in the run matrix
            subprocess.call(["lfs", "setstripe", "-c", str(min(a.nodes, 32)), "-S", "16M", d])
        ranks = a.ranks
        env = {"AIO_CPUMAP": ",".join("%d:%d" % (c, c) for c in launch.one_per_core(ranks)), "AIO_HDF5_ALIGN": "1048576,16777216",
               "AIO_EXPECT_RANKS": str(a.nodes * ranks)}
        srv = None
        log = a.out + "/reads.log"
        try:
            if io == "pdc":
                srv = launch.PdcServers(d, a.nodes, a.servers, {"PDC_SERVER_FSYNC": "1"})
                srv.start()
                env.update(srv.env, AIO_DROP_DIR=srv.env["PDC_DATA_LOC"])
            base = [os.environ["EVAL_BENCH"], "--io", io, "--mode", "sync", "--layout", layout, "--mb", str(a.mb),
                    "--steps", str(a.steps), "--dir", d, "--fsync-end", "--tag", name]
            for op in ("write", "read"):
                if op == "read" and srv:
                    t = time.time()
                    srv.restart()
                    print("%s: PDC servers restarted in %.0f s" % (name, time.time() - t), file=sys.stderr)
                cmd = launch.mpi(a.nodes, ranks, base + ["--op", op, "--kernel", "none", "--csv", a.out + "/reads.csv"],
                                 share=bool(srv))
                rc = launch.run(cmd, log, env, 420)
                if rc:
                    raise RuntimeError("%s %s: exit %d\n%s" % (io, op, rc, launch.tail(log)))
        except RuntimeError as e:
            print(e, file=sys.stderr)
        finally:
            if srv:
                try:
                    srv.close()
                except RuntimeError as e:
                    print(e, file=sys.stderr)
                for f in ("server.log", "close.log"):  # the run directory is deleted next
                    if os.path.exists(os.path.join(d, f)):
                        shutil.copy(os.path.join(d, f), "%s/reads_%s_%s.%s" % (a.out, io, layout, f))
            shutil.rmtree(d, ignore_errors=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--nodes", type=int, default=int(os.environ.get("SLURM_JOB_NUM_NODES", 1)))
    p.add_argument("--ranks", type=int, default=0, help="per node (default 32, or the cores there are; 4 with --gpu)")
    p.add_argument("--servers", type=int, default=1 if launch.LAUNCHER == "mpirun" else 4, help="PDC servers per node")
    p.add_argument("--kernels", default="spin,dgemm,stream,halo,allreduce")
    p.add_argument("--seconds", type=float, default=5, help="length of each burst")
    p.add_argument("--mb", type=float, default=64 if launch.LAUNCHER == "mpirun" else 256, help="MiB per rank per step (reads)")
    p.add_argument("--steps", type=int, default=5 if launch.LAUNCHER == "mpirun" else 2)
    p.add_argument("--sweep", action="store_true")
    p.add_argument("--no-reads", action="store_true")
    p.add_argument("--reads-only", action="store_true", help="keep the kernel results of an earlier run")
    p.add_argument("--gpu", action="store_true", help="profile the GPU kernel instead, with kprofile_gpu")
    p.add_argument("--out", default=None)
    a = p.parse_args()
    machine = os.environ["EVAL_MACHINE"]
    a.binary = "kprofile_gpu" if a.gpu else "kprofile"
    if a.gpu:
        a.kernels, a.no_reads, a.sweep = "gpu-block", True, False
        os.environ.setdefault("AIO_GPU_XFER_MB", "2")  # 64 spent 78% of the time copying on Perlmutter
    a.ranks = a.ranks or (4 if a.gpu else min(32, sum(map(len, launch.cores()))))
    a.local_fs = launch.LAUNCHER == "mpirun"
    a.out = os.path.abspath(a.out or "%s/results/eval/characterize/%s%s_n%d" % (os.environ["AIO_ROOT"], machine, "_gpu" if a.gpu else "", a.nodes))
    a.rundir = os.environ["EVAL_RUNDIR"] + "/characterize"
    os.makedirs(a.out, exist_ok=True)
    os.makedirs(a.rundir, exist_ok=True)
    for f in ([] if a.reads_only else ["profile.csv", "profile.log"]) + ([] if a.no_reads else ["reads.csv", "reads.log"]):
        if os.path.exists(a.out + "/" + f):
            os.remove(a.out + "/" + f)

    ok = True
    if not a.reads_only:
        ok = profile(a, a.kernels)
        for k in a.kernels.split(",") if a.sweep else []:
            var, sizes = SWEEP.get(k, (None, []))
            for s in sizes:
                ok &= profile(a, k, "%s=%d" % (var, s), {var: str(s)})
        write_table(a, machine)  # now, in case the reads outlive the job
    if not a.no_reads:
        if os.path.exists(os.environ["EVAL_BENCH"]):
            reads(a)
        else:
            print("aio_bench is not built, so the reads are skipped", file=sys.stderr)
            a.no_reads, ok = True, False
    text, failed = write_table(a, machine)
    print(text)
    return 1 if failed or not ok else 0


def write_table(a, machine):
    rows = load(a.out + "/profile.csv")
    lines = ["# Workload characterization: %s%s, %d node(s), %d ranks per node" % (machine, " GPU" if a.gpu else "", a.nodes, a.ranks), "",
             "| Workload | Should stress | Verdict | Evidence |", "|---|---|---|---|"]
    failed = False
    for r in (r for r in rows if not r["tag"]):
        v, e = judge(r)
        failed |= v == "FAIL"
        lines.append("| %s | %s | %s | %s |" % (r["kernel"], TARGET[r["kernel"]], v, e))
    done = {(r["tag"], r["io"]): r for r in load(a.out + "/reads.csv") if r["op"] == "read"}
    for name, io, _ in READS if done or not a.no_reads else []:
        r = done.get((name, io))
        v, e = judge_read(r, a.local_fs) if r else ("FAIL", "did not run, see reads.log")
        failed |= v == "FAIL"
        lines.append("| %s read, %s | storage | %s | %s |" % (name, io, v, e))
    sweep = [r for r in rows if r["tag"]]
    if sweep:
        lines += ["", "## Size sweep", "", "| Kernel | Size | Memory per rank (MiB) | Verdict | Evidence |", "|---|---|---|---|---|"]
        for r in sweep:
            v, e = judge(r)
            lines.append("| %s | %s | %s | %s | %s |" % (r["kernel"], r["tag"], r["footprint_mib"], v, e))
    text = "\n".join(lines) + "\n"
    with open(a.out + "/table.md", "w") as f:
        f.write(text)
    return text, failed


if __name__ == "__main__":
    sys.exit(main())
