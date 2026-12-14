"""Where ranks, their background threads and the PDC servers run on a node.

Every NUMA domain uses its cores in this order:
    core 0       a PDC server, with reserved placement
    core 1 + 2i  rank i of the domain (the same core in every placement)
    core 2 + 2i  that rank's background threads, with reserved placement
Background threads are the async VOL's execution stream, BP5's writer and
PDC's client progress thread.

placement   background threads          PDC servers
none        rank's hardware thread      reserved (sync baselines)
shared      rank's hardware thread      on the core of a rank
smt         its SMT sibling             on the SMT sibling of a rank
reserved    the idle core next to it    on the idle core 0
server      rank's hardware thread      on nodes of their own
"""
import launch

PLACEMENTS = ["none", "shared", "smt", "reserved", "server"]


def plan(placement, ranks, servers=0, domains=None):
    """{"main": [cpu per local rank], "bg": [...], "servers": [cpu per local server]}"""
    doms = domains or launch.cores()
    n = len(doms)
    per = [ranks // n + (d < ranks % n) for d in range(n)]
    main, bg, first = [], [], {}
    for d, cores in enumerate(doms):
        if 1 + 2 * per[d] > len(cores):
            raise SystemExit("NUMA domain %d has %d cores, %d ranks need %d" % (d, len(cores), per[d], 1 + 2 * per[d]))
        for i in range(per[d]):
            cpu, sib = cores[1 + 2 * i]
            first.setdefault(d, (cpu, sib))
            main.append(cpu)
            if placement == "smt" and sib is None:
                raise SystemExit("no SMT sibling for CPU %d: is SMT on, and is the job allowed to use it?" % cpu)
            bg.append({"smt": sib, "reserved": cores[2 + 2 * i][0]}.get(placement, cpu))
    srv = []
    for j in range(servers):
        d = j * n // servers if servers <= n else j % n  # spread over the domains
        if servers > n and placement != "server":
            raise SystemExit("more servers per node than NUMA domains")
        if placement in ("shared", "smt"):
            srv.append(first[d][placement == "smt"])
        else:
            srv.append(doms[d][j // n if servers > n else 0][0])
    return {"main": main, "bg": bg, "servers": srv}


def cpumap(p):
    return ",".join("%d:%d" % mb for mb in zip(p["main"], p["bg"]))


def check(report, p):
    """Compare AIO_PIN_REPORT with the plan; returns a list of problems."""
    bad = []
    for line in open(report).read().splitlines()[1:]:
        rank, host, local, started, threads = line.split(",", 4)
        m, b = str(p["main"][int(local)]), str(p["bg"][int(local)])
        for t in threads.split():
            kind, cpus = t.split("=")
            if cpus != (m if kind == "main" else b):
                bad.append("rank %s on %s: %s thread on CPU %s, planned %s" % (rank, host, kind, cpus, m if kind == "main" else b))
    return bad


if __name__ == "__main__":
    import sys
    for name in PLACEMENTS:
        try:
            print(name, plan(name, int(sys.argv[1]), int(sys.argv[2])))
        except SystemExit as e:
            print(name, e)
