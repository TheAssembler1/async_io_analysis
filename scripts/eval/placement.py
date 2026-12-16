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


def plan(placement, ranks, servers=0, domains=None, helpers=False):
    """{"main": [cpu per local rank], "bg": [...], "servers": [cpu per local server]}

    helpers=True, for applications: threads that do no I/O, such as CUDA's, get up
    to four of the domain's unused cores in every placement ("other")."""
    doms = domains or launch.cores()
    n = len(doms)
    per = [ranks // n + (d < ranks % n) for d in range(n)]
    main, bg, other, first = [], [], [], {}
    for d, cores in enumerate(doms):
        if 1 + 2 * per[d] > len(cores):
            raise SystemExit("NUMA domain %d has %d cores, %d ranks need %d" % (d, len(cores), per[d], 1 + 2 * per[d]))
        spare = [c[0] for c in cores[1 + 2 * per[d]:]][:4]
        for i in range(per[d]):
            cpu, sib = cores[1 + 2 * i]
            first.setdefault(d, (cpu, sib))
            main.append(cpu)
            if placement == "smt" and sib is None:
                raise SystemExit("no SMT sibling for CPU %d: is SMT on, and is the job allowed to use it?" % cpu)
            other.append(spare or [cpu])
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
    p = {"main": main, "bg": bg, "servers": srv}
    if helpers:
        p["other"] = other
    return p


def cpumap(p):
    other = p.get("other")
    return ",".join("%d:%d%s" % (m, b, ":" + "+".join(map(str, other[i])) if other else "") for i, (m, b) in enumerate(zip(p["main"], p["bg"])))


def check(report, p):
    """Compare AIO_PIN_REPORT with the plan; returns a list of problems."""
    bad = []
    for line in open(report).read().splitlines()[1:]:
        rank, host, local, started, threads = line.split(",", 4)
        want = {"main": str(p["main"][int(local)]), "bg": str(p["bg"][int(local)])}
        if "other" in p:
            want["other"] = "+".join(map(str, sorted(p["other"][int(local)])))
        for t in threads.split():
            kind, cpus = t.split("=")
            if not cpus:  # the thread exited while the snapshot was taken (older pin.c)
                continue
            if cpus != want.get(kind):
                bad.append("rank %s on %s: %s thread on CPU %s, planned %s" % (rank, host, kind, cpus, want.get(kind)))
    return bad


if __name__ == "__main__":
    import sys
    for name in PLACEMENTS:
        try:
            print(name, plan(name, int(sys.argv[1]), int(sys.argv[2])))
        except SystemExit as e:
            print(name, e)
