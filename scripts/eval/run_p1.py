#!/usr/bin/env python3
"""Run one synthetic workload at one node count: every data manager, its sync
baseline, then async with every placement, all in the same allocation.

    run_p1.py --workload halo --nodes 16
    run_p1.py --workload bdcats --nodes 16 --dms hdf5,pdc

For each data manager:
  1. alone   I/O with no compute; sets the compute length (--ratio x its time per step)
  2. sync    compute and blocking I/O; fixes the amount of work
  3. async   the same work, once per placement
A run whose threads were not where the placement says is recorded as failed.
Finished runs are skipped when the script is started again.
Results: results/eval/p1/<machine>/<workload>_n<nodes>/
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import time

import launch
import placement

#  name: (kernel, layout, op, data managers, steps, placements)
WORKLOADS = {
    "dgemm": ("dgemm", "flat", "write", "hdf5,adios2,pdc", 20, "shared,smt,reserved,server"),
    "stream": ("stream", "flat", "write", "hdf5,adios2,pdc", 20, "shared,smt,reserved,server"),
    "halo": ("halo", "flat", "write", "hdf5,adios2,pdc", 20, "shared,smt,reserved,server"),
    "allreduce": ("allreduce", "flat", "write", "hdf5,adios2,pdc", 20, "shared,reserved"),
    "vpic": ("spin", "vpic", "write", "hdf5,pdc", 20, "shared,smt,reserved,server"),
    "bdcats": ("spin", "vpic", "read", "hdf5,pdc", 20, "shared,smt,reserved,server"),
    "restart": ("halo", "flat", "read", "hdf5,adios2,pdc", 10, "shared,smt,reserved,server"),
}


def server_nodes(nodes):
    return (nodes + 7) // 8


def total_nodes(workload, nodes, placements=None, dms=None):
    """Nodes to allocate: PDC servers on nodes of their own need extra ones."""
    dms, pl = dms or WORKLOADS[workload][3], placements or WORKLOADS[workload][5]
    return nodes + (server_nodes(nodes) if "server" in pl.split(",") and "pdc" in dms.split(",") else 0)


class Runner:
    def __init__(self, a):
        self.a = a
        self.kernel, self.layout, self.op, _, _, _ = WORKLOADS[a.workload]
        self.failed = []
        for d in ("steps", "pins", "logs", "units"):
            os.makedirs(os.path.join(a.out, d), exist_ok=True)

    def path(self, kind, name):
        return os.path.join(self.a.out, kind, name)

    def dm_env(self, dm, mode):
        a, env = self.a, {}
        if dm == "hdf5":
            stripes = min(a.nodes, 32)
            env["AIO_HDF5_ALIGN"] = "1048576,16777216"
            env["MPICH_MPIIO_HINTS"] = "*:romio_cb_write=enable:cb_nodes=%d:striping_factor=%d:striping_unit=16777216" % (stripes, stripes)
            if mode == "async":
                env.update(HDF5_VOL_CONNECTOR="async under_vol=0;under_info={}", AIO_HDF5_START="1",
                           HDF5_ASYNC_MAX_MEM_MB=str(int(4 * a.mb)))
        elif dm == "adios2":
            params = ["NumAggregators=%d" % a.nodes, "BufferChunkSize=134217728", "AggregationType=TwoLevelShm"]
            if self.op == "read":
                params = ["Threads=%d" % (4 if mode == "async" else 1)]
            env["AIO_ADIOS2_PARAMS"] = ";".join(params)
        return env

    def bench(self, dm, mode, place, name, d, op, kernel, steps, env, shared, extra=(), timeout=None):
        """One aio_bench run; returns its summary row or None."""
        a = self.a
        p = placement.plan(place, a.ranks, a.servers if dm == "pdc" else 0)
        pins, stepf, sumf, log = self.path("pins", name + ".csv"), self.path("steps", name + ".csv"), self.path("steps", name + ".summary.csv"), self.path("logs", name + ".log")
        for f in (pins, stepf, sumf):
            if os.path.exists(f):
                os.remove(f)
        env = dict(env, AIO_CPUMAP=placement.cpumap(p), AIO_PIN_REPORT=pins, AIO_EXPECT_RANKS=str(a.nodes * a.ranks))
        cmd = launch.mpi(a.nodes, a.ranks, [os.environ["EVAL_BENCH"], "--io", dm, "--mode", mode, "--kernel", kernel, "--op", op,
                                            "--layout", self.layout, "--mb", str(a.mb), "--steps", str(steps), "--dir", d, "--fsync-end",
                                            "--tag", place, "--csv", sumf, "--steps-csv", stepf] + list(extra), share=shared)
        rc = launch.run(cmd, log, env, timeout or a.timeout)
        bad = placement.check(pins, p) if rc == 0 else\
            ["did not finish in %d s (DNF): threads at the time in %s.stacks" % (timeout or a.timeout, log)] if rc == 124 else ["exit code %d" % rc]
        if bad:
            print("FAIL %s: %s%s\n%s" % (name, "; ".join(bad[:3]), " ..." if len(bad) > 3 else "", launch.tail(log, 8)), flush=True)
            self.failed.append(name)
            for f in (stepf, sumf):
                if os.path.exists(f):
                    os.rename(f, f + ".bad")
            return None
        with open(sumf) as f:
            return list(csv.DictReader(f))[-1]

    def case(self, dm, mode, place, kernel, steps, extra=(), name=None, timeout=None):
        """One run with a fresh directory, fresh servers and, for reads, a staged file."""
        a = self.a
        name = name or "%s.%s.%s" % (dm, mode, place)
        done = self.path("steps", name + ".summary.csv")
        if os.path.exists(done) and not a.rerun:
            print("have %s" % name, flush=True)
            with open(done) as f:
                return list(csv.DictReader(f))[-1]
        d = os.path.join(os.environ["EVAL_RUNDIR"], "p1", "%s_n%d" % (a.workload, a.nodes), name)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        env, srv, row = self.dm_env(dm, mode), None, None
        if shutil.which("lfs") and launch.LAUNCHER != "mpirun":
            subprocess.call(["lfs", "setstripe", "-c", str(min(a.nodes, 32) if dm == "hdf5" else 1), "-S", "16M", d])
        t = time.time()
        try:
            if dm == "pdc":
                own = place == "server"
                srv = launch.PdcServers(d, server_nodes(a.nodes) if own else a.nodes, a.servers,
                                        {"PDC_SERVER_FSYNC": "1", "PDC_SERVER_CACHE_MAX_SIZE": str(a.pdc_cache_gb)},
                                        placement.plan(place, a.ranks, a.servers)["servers"], a.nodes if own else 0)
                srv.start()
                env.update(srv.env, AIO_DROP_DIR=srv.env["PDC_DATA_LOC"])
            if self.op == "read":
                stage = self.bench(dm, "sync", "none" if place != "server" else place, name + ".stage", d, "write", "none", steps,
                                   dict(env, **self.dm_env_stage(dm)), bool(srv))
                if stage is None:
                    raise RuntimeError("staging failed")
                if srv:
                    srv.restart()
            row = self.bench(dm, mode, place, name, d, self.op, kernel, steps, env, bool(srv), extra, timeout)
        except RuntimeError as e:
            print("FAIL %s: %s" % (name, e), flush=True)
            self.failed.append(name)
        finally:
            if srv:
                try:
                    srv.close()
                except RuntimeError as e:
                    print("note: %s: %s" % (name, e), flush=True)
                shutil.copy(srv.log, self.path("logs", name + ".server.log"))
            shutil.rmtree(d, ignore_errors=True)
        if row:
            print("ok   %-22s compute %s s, I/O %s s per step, total %s s (%.0f s with setup)" % (
                name, row["t_comp"], row["t_io_step"], row["t_total"], time.time() - t), flush=True)
        return row

    def dm_env_stage(self, dm):
        """The staged file is written the same way whatever mode reads it."""
        env = {"HDF5_VOL_CONNECTOR": ""} if dm == "hdf5" else {}
        op, self.op = self.op, "write"
        env.update(self.dm_env(dm, "sync"))
        self.op = op
        return env

    def data_manager(self, dm):
        a = self.a
        alone = self.case(dm, "sync", "none", "none", max(2, min(5, a.steps)), name=dm + ".alone")
        if not alone:
            print("FAIL %s: no I/O time to size the compute phase with, skipping this data manager" % dm, flush=True)
            return
        tcomp = max(0.05, a.ratio * float(alone["t_io_obs"]) / int(alone["steps"]))
        units = ["--tcomp", "%.4f" % tcomp, "--units-file", self.path("units", dm)]
        if a.rerun and os.path.exists(units[-1]):
            os.remove(units[-1])
        sync = self.case(dm, "sync", "none", self.kernel, a.steps, units)
        # An async run more than 5x slower than sync is a result in itself (PDC servers
        # that spin on an application's core make halo crawl): stop it there, rather
        # than spend the whole --timeout, and record it as did not finish.
        limit = int(max(300, 5 * float(sync["t_total"]))) if sync else None
        for place in a.placements.split(","):
            if place != "server" or dm == "pdc":
                self.case(dm, "async", place, self.kernel, a.steps, units, timeout=min(limit or a.timeout, a.timeout))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    local = launch.LAUNCHER == "mpirun"
    p.add_argument("--workload", required=True, choices=sorted(WORKLOADS))
    p.add_argument("--nodes", type=int, default=1, help="compute nodes, without PDC server nodes")
    p.add_argument("--ranks", type=int, default=2 if local else 32, help="per node")
    p.add_argument("--servers", type=int, default=1 if local else 4, help="PDC servers per node")
    p.add_argument("--dms")
    p.add_argument("--placements")
    p.add_argument("--steps", type=int)
    p.add_argument("--mb", type=float, default=256, help="MiB per rank per step")
    p.add_argument("--ratio", type=float, default=1.0, help="compute time : I/O time")
    p.add_argument("--pdc-cache-gb", type=int, default=2 if local else 64, help="per server")
    p.add_argument("--timeout", type=int, default=1800, help="seconds per run")
    p.add_argument("--rerun", action="store_true", help="repeat runs that are already done")
    p.add_argument("--out")
    a = p.parse_args()
    w = WORKLOADS[a.workload]
    a.dms, a.steps, a.placements = a.dms or w[3], a.steps or w[4], a.placements or w[5]
    if local:
        a.placements = ",".join(x for x in a.placements.split(",") if x != "server")
    elif "server" in a.placements.split(","):
        os.environ["EVAL_NODES_TOTAL"] = str(total_nodes(a.workload, a.nodes, a.placements, a.dms))
    a.out = os.path.abspath(a.out or os.path.join(os.environ["AIO_ROOT"], "results/eval/p1", os.environ["EVAL_MACHINE"], "%s_n%d" % (a.workload, a.nodes)))
    r = Runner(a)
    versions = os.environ["EVAL_PREFIX"] + "/versions.txt"
    with open(a.out + "/meta.json", "w") as f:
        json.dump({"args": vars(a), "versions": open(versions).read().splitlines() if os.path.exists(versions) else [],
                   "cores": launch.cores(), "tunes": {k: v for k, v in os.environ.items() if k.startswith("AIO_") and k != "AIO_ROOT"}}, f, indent=1)
    for dm in a.dms.split(","):
        r.data_manager(dm)
    print("%d failed%s" % (len(r.failed), ": " + ", ".join(r.failed) if r.failed else ""))
    return 1 if r.failed else 0


if __name__ == "__main__":
    sys.exit(main())
