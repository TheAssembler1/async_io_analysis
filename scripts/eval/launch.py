"""Start MPI programs and PDC servers the same way on every machine.

Needs the environment of scripts/eval/env.sh.  Processes are never placed by
the launcher: it gives them the whole node (or its allocation) and aio_bench
and kprofile pin themselves from AIO_CPUMAP, which is checked afterwards.
Python 3.6, standard library only: it runs on the systems' own Python.
"""
import json
import os
import shlex
import subprocess
import sys
import time

ENV = os.environ
LAUNCHER = ENV.get("EVAL_LAUNCHER", "mpirun")
SRUN_OPTS = shlex.split(ENV.get("SRUN_OPTS", ""))
WRAP = shlex.split(ENV.get("EVAL_WRAP", ""))


def parse_list(text):
    """'0-3,8' -> [0, 1, 2, 3, 8]"""
    out = []
    for part in text.strip().split(","):
        if part:
            a, _, b = part.partition("-")
            out += range(int(a), int(b or a) + 1)
    return out


_cores = None


def cores():
    """Usable cores of a compute node, see local_cores().  Asked once, from inside a
    job step: the batch script itself may be confined to fewer cores."""
    global _cores
    if _cores is None:
        if LAUNCHER == "mpirun":
            _cores = local_cores()
        else:
            out = subprocess.check_output(mpi(1, 1, [sys.executable, os.path.abspath(__file__), "cores"], wrap=False))
            _cores = json.loads(out.decode().strip().splitlines()[-1])
    return _cores


def local_cores():
    """Cores this process may use: one list per NUMA domain of (cpu, smt sibling or None).

    Read from /sys on the node itself, because numbering differs between the
    machines and a scheduler may keep some cores back."""
    allowed = os.sched_getaffinity(0)
    node = {}
    base = "/sys/devices/system/node"
    for d in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if d.startswith("node") and d[4:].isdigit():
            for c in parse_list(open("%s/%s/cpulist" % (base, d)).read()):
                node[c] = int(d[4:])
    domains, seen = {}, set()
    for c in sorted(allowed):
        if c in seen:
            continue
        sib = parse_list(open("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list" % c).read())
        sib = [s for s in sib if s in allowed]
        seen.update(sib)
        domains.setdefault(node.get(c, 0), []).append((c, sib[1] if len(sib) > 1 else None))
    return [domains[k] for k in sorted(domains)]


def one_per_core(ranks):
    """CPU for each local rank: one per core, spread over the NUMA domains in rank order."""
    doms = cores()
    if ranks > sum(map(len, doms)):
        raise SystemExit("%d ranks per node, but only %d cores" % (ranks, sum(map(len, doms))))
    take = [0] * len(doms)
    i = 0
    while sum(take) < ranks:
        if take[i % len(doms)] < len(doms[i % len(doms)]):
            take[i % len(doms)] += 1
        i += 1
    return [d[j][0] for d, n in zip(doms, take) for j in range(n)]


def mpi(nodes, per_node, argv, cores_per_rank=None, share=False, wrap=True, first=0):
    """Command line for nodes x per_node processes that pin themselves.

    share=True: PDC servers run on the same nodes at the same time.
    first: index in the allocation of the first node to use."""
    argv = (WRAP if wrap else []) + argv
    if LAUNCHER == "srun":
        c = cores_per_rank or max(1, int(ENV.get("SLURM_CPUS_ON_NODE", 256)) // per_node)
        return ["srun", "--overlap", "-N", str(nodes), "-r", str(first), "--ntasks-per-node=%d" % per_node, "-c", str(c),
                "--cpu-bind=none"] + SRUN_OPTS + argv
    if LAUNCHER == "flux":
        cmd = ["flux", "run", "-N", str(nodes), "-n", str(nodes * per_node), "-o", "cpu-affinity=off"]
        if first or ENV.get("EVAL_NODES_TOTAL"):
            cmd.append("--requires=rank:%d-%d" % (first, first + nodes - 1))
        return cmd + (["-c", str(cores_per_rank)] if cores_per_rank else [] if share else ["--exclusive"]) + argv
    if nodes != 1:
        raise SystemExit("%s: one node only" % LAUNCHER)
    return ["mpirun", "-n", str(per_node), "-bind-to", "none"] + argv


def run(cmd, log, env=None, timeout=1200):
    """Run to completion with output in `log`; returns the exit code (124 on timeout)."""
    with open(log, "ab") as f:
        f.write(("$ " + " ".join(map(shlex.quote, cmd)) + "\n").encode())
        f.flush()
        p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, env=dict(ENV, **(env or {})))
        try:
            return p.wait(timeout)
        except subprocess.TimeoutExpired:
            stacks(log)
            stop(p)
            return 124


def stacks(log):
    """Backtraces of the hung processes on every node of the allocation, into log.stacks."""
    if LAUNCHER == "srun":
        nodes = int(ENV.get("SLURM_NNODES", 1))
    elif LAUNCHER == "flux":
        nodes = int(subprocess.check_output(["flux", "getattr", "size"]).decode() or 1)
    else:
        nodes = 1
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stacks.sh")
    cmd = [script] if LAUNCHER == "mpirun" else mpi(nodes, 1, [script], cores_per_rank=1, share=True, wrap=False)
    if LAUNCHER == "flux":
        cmd = [c for c in cmd if not c.startswith("--requires")]
    try:
        with open(log + ".stacks", "ab") as f:
            subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT, timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        print("note: no stacks for %s: %s" % (log, e), flush=True)


def stop(p):
    for sig in (p.terminate, p.kill):
        if p.poll() is None:
            sig()
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                pass


def tail(path, n=15):
    with open(path, errors="replace") as f:
        return "".join(f.readlines()[-n:])


class PdcServers:
    """PDC servers for one run directory.  restart() brings them back with the
    saved metadata and an empty cache, so that reads come from storage."""

    def __init__(self, rundir, nodes, per_node, env=None, cpus=None, first=0):
        self.dir, self.nodes, self.per_node, self.cpus = rundir, nodes, per_node, cpus
        self.env = dict(env or {}, PDC_TMPDIR=rundir + "/pdc_tmp", PDC_DATA_LOC=rundir + "/pdc_data")
        self.proc, self.first = None, first
        for d in ("/pdc_tmp", "/pdc_data"):
            os.makedirs(rundir + d, exist_ok=True)

    def start(self, again=False):
        cfg = self.env["PDC_TMPDIR"] + "/server.cfg"
        if os.path.exists(cfg):
            os.remove(cfg)
        argv = ["stdbuf", "-oL", ENV["PDC_DIR"] + "/bin/pdc_server"] + (["restart"] if again else [])
        if self.cpus:
            argv = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "pin_server.sh"), ",".join(map(str, self.cpus))] + argv
        # Under Slurm a step may only use the CPUs it was given, so give the servers the
        # whole node (shared with the clients through --overlap): pin_server.sh then
        # pins each to its planned CPU.  2 CPUs each left CPU 64 and 96 outside the step.
        cmd = mpi(self.nodes, self.per_node, argv, cores_per_rank=None if LAUNCHER == "srun" else 2, share=True, first=self.first)
        if LAUNCHER == "srun":
            # Slingshot reserves NIC resources per CPU of a step (depth = CPUs per task),
            # so a whole-node server step left none for the application's step on the
            # same node ("Error configuring interconnect").  depth=1 fixes that
            # (scripts/perlmutter/probe_steps.sh); job_vni keeps servers and clients on one VNI.
            cmd.insert(1, "--network=job_vni,depth=1")
        self.log = self.dir + "/server.log"
        with open(self.log, "ab") as f:
            self.proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, env=dict(ENV, **self.env))
        for _ in range(360):  # server.cfg appears once rank 0 has found every server
            if os.path.exists(cfg) and os.path.getsize(cfg):
                time.sleep(1)
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.5)
        stop(self.proc)
        self.proc = None  # nothing to close: close_server would wait for servers that are gone
        raise RuntimeError("PDC servers did not start, see %s\n%s" % (self.log, tail(self.log)))

    def close(self):
        if not self.proc:
            return
        # One close_server rank per server, laid out like the servers: each server is told
        # at once, instead of one after another from a single process on the first node,
        # which failed at 16 nodes on Perlmutter.  Servers write their cache out before
        # they exit, so allow time for that.
        rc = run(mpi(self.nodes, self.per_node, [ENV["PDC_DIR"] + "/bin/close_server"], cores_per_rank=1, share=True,
                     first=self.first), self.dir + "/close.log", self.env, 900)
        try:
            self.proc.wait(600)
        except subprocess.TimeoutExpired:
            rc = rc or 124
        stop(self.proc)
        self.proc = None
        if rc:
            raise RuntimeError("close_server failed (%d), see %s/close.log" % (rc, self.dir))

    def restart(self):
        self.close()
        self.start(again=True)


if __name__ == "__main__" and sys.argv[1:] == ["cores"]:
    print(json.dumps(local_cores()))
