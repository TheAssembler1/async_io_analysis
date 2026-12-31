#!/usr/bin/env python3
"""Generate batch scripts from the evaluation run matrix (eval_run_matrix.xlsx, "Run Matrix").

One script per batch job (rows grouped by the "Starts new batch job" column: one allocation
runs all DMs / placements / sync baselines of a workload at one scale on one machine), or one
per config with --per-config. Perlmutter -> sbatch, Tuolumne -> flux batch. Nothing is submitted.

  bench/common/matrix.py --out /tmp/jobs --machine perlmutter --priority P1
  bench/common/matrix.py --out jobs --tier 1,2 --workload 'Halo + VPIC-IO' --per-config
  bench/common/matrix.py --out jobs --max-nodes 8 --write-matrix m8.csv.gz   # <= 8 nodes, strong study at 16

Each config inside a job runs `bash $AIO_ROOT/<workload run.sh>` with the DESIGN.md
environment contract exported (AIO_CONFIG_ID, AIO_DM, AIO_MODE, ...), logs to
$AIO_OUTDIR/<config>.log and appends "<config>,<rc>,<start>,<end>" to $AIO_OUTDIR/<job>.status.
The account comes from --account or $AIO_ACCOUNT at generation time; if neither is set, the
-A / --bank line is left out and must be given at submission (sbatch -A ... / flux batch --bank=...).
"""
import argparse
import math
import os
import re
import shlex
import sys
from collections import Counter, OrderedDict

try:
    import openpyxl
except ImportError:  # pragma: no cover  (a CSV export of the sheet works without it)
    openpyxl = None

DEFAULT_XLSX = os.environ.get("AIO_MATRIX", "/mnt/project-files/eval-plan/eval_run_matrix.xlsx")
OVERHEAD = 0.15        # Assumptions sheet: overhead factor
MARGIN_MIN = 10        # extra minutes per job (module load, PDC start, cleanup)
MAX_MIN = {"perlmutter": 48 * 60, "tuolumne": 24 * 60}   # CONFIRM: Perlmutter regular QOS max walltime (48 h assumed); pbatch 24 h per LLNL docs

PRIORITY_COL = "Run priority (P1 must / P2 should / P3 nice)"

# Workload name -> run.sh (relative to AIO_ROOT). Synthetic harness covers kernel + I/O pairs.
WORKLOAD_RUNSH = [
    (r"^(DGEMM|STREAM|Halo|Allreduce) \+ (VPIC-IO|BD-CATS-IO|restart read)$", "bench/synthetic/run.sh"),
    (r"^VPIC-IO \+ BD-CATS-IO$", "bench/synthetic/run.sh"),
    (r"^GPU kernel \+ DLIO$", "bench/gpu/run.sh"),
    (r"\(DLIO\)$", "bench/ml/run.sh"),          # BERT / CosmoFlow / Llama 3 8B checkpoint
    (r"^EQSIM( \(SW4\)| restart read)$", "bench/apps/sw4/run.sh"),
    (r"^WarpX$", "bench/apps/warpx/run.sh"),
    (r"^Nyx$", "bench/apps/nyx/run.sh"),
    (r"^DeepCAM", "bench/ml/run.sh"),
]
PLACEMENT = {"Shared core": "shared", "SMT sibling": "smt", "Reserved core": "reserved",
             "Server node": "server-node"}
PDC_PLACEMENT = {"Co-located, shared core": "shared", "Co-located, SMT sibling": "smt",
                 "Co-located, reserved core": "reserved", "Dedicated server nodes": "server-node"}


def runsh_for(workload):
    for pat, path in WORKLOAD_RUNSH:
        if re.search(pat, workload):
            return path
    raise KeyError(f"no run.sh mapping for workload {workload!r}")


def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(s)).strip("_").lower()


def kernel_pattern(workload):
    """Split 'DGEMM + VPIC-IO' -> ('dgemm', 'vpic'); apps -> (slug, 'app')."""
    m = re.match(r"^(.+?) \+ (.+)$", workload)
    if not m:
        return slug(workload), "app"
    pat = {"VPIC-IO": "vpic", "BD-CATS-IO": "bdcats", "restart read": "restart", "DLIO": "dlio"}
    return slug(m.group(1)), pat.get(m.group(2), slug(m.group(2)))


def direction(label):
    l = str(label).lower()
    if l.startswith("mixed") or l == "write + read":
        return "mixed"
    if l.startswith("read"):
        return "read"
    return "write"


def node_type(label):
    l = str(label).lower()
    return "gpu" if l.startswith("gpu") else "apu" if l.startswith("apu") else "cpu"


def _num(v):
    """CSV cells are strings: give back int / float where the xlsx would have had a number."""
    if not isinstance(v, str) or v == "":
        return None if v == "" else v
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


def matrix_rows(path):
    """(header, row iterator) of the "Run Matrix" sheet, from the xlsx or from a CSV export of
    it (header on the first line; .csv or .csv.gz), e.g. the column subset matrix.py needs."""
    if path.endswith((".csv", ".csv.gz")):
        import csv
        import gzip
        f = gzip.open(path, "rt", newline="") if path.endswith(".gz") else open(path, newline="")
        rd = csv.reader(f)
        header = [h.strip() for h in next(rd)]
        return header, ([_num(c) for c in r] for r in rd)
    if openpyxl is None:
        sys.exit("openpyxl missing: pip install openpyxl, or pass a CSV export with --xlsx")
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    rows = wb["Run Matrix"].iter_rows(min_row=2, values_only=True)   # row 1 = column groups, row 2 = header
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    return header, rows


def load(xlsx, with_header=False):
    header, rows = matrix_rows(xlsx)
    out, job = [], 0
    for r in rows:
        if not r or not r[0]:
            continue
        d = dict(zip(header, r))
        if str(d.get("Starts new batch job", 0)).strip() in ("1", "1.0", "True") or job == 0:
            job += 1
        d["_job"] = job
        out.append(d)
    return (out, header) if with_header else out


# Columns that make two rows the same run (everything but bookkeeping, cost and pairing).
_NOT_KEY = {"Config ID", "Tier", "Tier name", PRIORITY_COL, "Tier order", "RQs", "Status", "Is sync baseline",
            "Paired sync baseline ID", "Varied in this tier", "Est. runtime per run (min)", "Runs (1 per config)",
            "Starts new batch job", "Est. node-hours (all reps)", "Needs confirm", "Notes / what to confirm",
            "Scaling", "Class", "_job", "_moved"}
_PAIR_KEY = ("Machine", "Workload", "Data manager", "I/O direction", "Node type", "Compute nodes",
             "Ranks per node", "Data per rank per timestep (MiB)", "Timesteps per run", "Compute:I/O ratio",
             "Compute:I/O regime", "Runtime multiplier")


def _int(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _rescale(d, nodes):
    """Copy of row d at `nodes` compute nodes (per-rank sizes kept, i.e. the weak-scaling point)."""
    e = dict(d)
    old = _int(d["Compute nodes"], 1)
    extra = _int(d.get("Extra PDC server nodes"))
    e["Compute nodes"] = nodes
    e["Extra PDC server nodes"] = max(1, round(extra * nodes / old)) if extra else 0   # 1 server node per 8
    old_total = _int(d.get("Total nodes"), old + extra) or old + extra
    e["Total nodes"] = nodes + e["Extra PDC server nodes"]
    e["Total ranks"] = nodes * _int(d["Ranks per node"], 1)
    for c in ("Data moved per run (GiB)",):
        if isinstance(d.get(c), (int, float)):
            e[c] = d[c] * nodes / old
    if isinstance(d.get("Est. node-hours (all reps)"), (int, float)):
        e["Est. node-hours (all reps)"] = d["Est. node-hours (all reps)"] * e["Total nodes"] / old_total
    e["_moved"] = True
    return e


def cap_nodes(rows, max_nodes, strong_nodes=16):
    """Every experiment at <= max_nodes compute nodes, except the strong-scaling (ranks-per-node) study,
    which stays at strong_nodes (Noah, Dec 18: "all results up to 8 nodes, and the 16 for the strong
    scaling").

    - Strong-scaling rows at strong_nodes with the Full overlap (2:1) regime stay. Tier 1 ones (the
      heatmap base points, also the strong study's 32 ranks/node point) also get a copy at max_nodes,
      ID "<id>-N<max_nodes>", for the heatmap and the weak sweep.
    - Other rows above max_nodes: those at strong_nodes (single points, heatmap regimes, placement,
      weak points) move to max_nodes, keeping their ID; larger ones are dropped.
    - A moved or copied row that duplicates another row is merged: the lower tier's row is kept (Tier 1
      IDs stay the heatmap's), else the one that was not moved; it gets the best priority of the two.
    - Dedicated PDC server nodes scale with the compute nodes (1 per 8, at least 1).
    - Paired sync baseline IDs are re-pointed to the sync row of the same node count.
    - Jobs are regrouped: one per machine, tier, workload, node count, ranks per node and total nodes.
    """
    out = []
    for d in rows:
        n = _int(d["Compute nodes"], 1)
        strong = "strong" in str(d.get("Scaling", "")).lower()
        full = str(d.get("Compute:I/O regime", "")).strip().lower() in ("full overlap", "")
        if n <= max_nodes:
            out.append(d)
        elif strong and n == strong_nodes and full:
            out.append(d)
            if str(d["Tier"]) in ("1", "1.0"):
                c = _rescale(d, max_nodes)
                c["Config ID"] = f"{d['Config ID']}-N{max_nodes}"
                out.append(c)
        elif n == strong_nodes:
            out.append(_rescale(d, max_nodes))
        # else: above strong_nodes, dropped
    # merge duplicates created by moving/copying
    def key(d):
        return tuple((k, str(v)) for k, v in sorted(d.items()) if k not in _NOT_KEY and not k.startswith("_")
                     and k not in ("Total ranks", "Data moved per run (GiB)"))
    def rank(d):
        return (_int(d["Tier"], 99), 1 if d.get("_moved") else 0, str(d["Config ID"]))
    best, order = {}, []
    for d in out:
        k = key(d)
        if k not in best:
            best[k] = d
            order.append(k)
            continue
        a, b = best[k], d
        if not (a.get("_moved") or b.get("_moved")):      # duplicates already in the matrix: keep both
            k2 = k + (("_id", str(b["Config ID"])),)
            best[k2] = b
            order.append(k2)
            continue
        keep, other = (a, b) if rank(a) <= rank(b) else (b, a)
        keep = dict(keep)
        keep[PRIORITY_COL] = min(str(a[PRIORITY_COL]), str(b[PRIORITY_COL]))
        keep["_merged"] = str(other["Config ID"])
        best[k] = keep
    out = [best[k] for k in order]
    # re-point sync baselines to the same node count
    syncs = {}
    for d in out:
        if str(d.get("Mode", "")).lower() == "sync":
            syncs.setdefault(tuple(str(d.get(c)) for c in _PAIR_KEY), []).append(d)
    for d in out:
        if str(d.get("Mode", "")).lower() == "sync" or not d.get("Paired sync baseline ID"):
            continue
        cands = syncs.get(tuple(str(d.get(c)) for c in _PAIR_KEY), [])
        same_tier = [c for c in cands if str(c["Tier"]) == str(d["Tier"])]
        pick = (same_tier or cands or [None])[0]
        if pick is not None:
            d["Paired sync baseline ID"] = pick["Config ID"]
    # regroup jobs
    jobs = OrderedDict()
    for d in out:
        # Total nodes too: a dedicated-server-node config gets its own job instead of holding the extra
        # node idle through every other config of the group
        jobs.setdefault((str(d["Machine"]), str(d["Tier"]), str(d["Workload"]), _int(d["Compute nodes"]),
                         _int(d["Ranks per node"]), _int(d.get("Total nodes"))), []).append(d)
    res = []
    for j, grp in enumerate(jobs.values(), 1):
        for i, d in enumerate(grp):
            d = dict(d)
            d["_job"] = j
            d["Starts new batch job"] = 1 if i == 0 else 0
            res.append(d)
    return res


def write_matrix(path, rows, header):
    """The (transformed) rows as a CSV with the sheet's header, readable by --xlsx / AIO_MATRIX."""
    import csv
    import gzip
    f = gzip.open(path, "wt", newline="") if path.endswith(".gz") else open(path, "w", newline="")
    with f:
        w = csv.writer(f)
        w.writerow(header)
        for d in rows:
            w.writerow(["" if d.get(h) is None else d.get(h) for h in header])


def config_env(d):
    dm = str(d["Data manager"]).strip().lower()
    mode = str(d["Mode"]).strip().lower()
    if dm == "pdc":
        placement = PDC_PLACEMENT.get(str(d.get("PDC server placement")), "reserved")
    else:
        placement = PLACEMENT.get(str(d["Placement"]), "shared")
    kernel, pattern = kernel_pattern(str(d["Workload"]))
    spn = d.get("PDC servers per node")
    try:
        spn = int(spn)
    except (TypeError, ValueError):
        spn = 4
    tier = f"T{d['Tier']}"
    env = OrderedDict([
        ("AIO_CONFIG_ID", d["Config ID"]),
        ("AIO_TIER", tier),
        ("AIO_WORKLOAD", d["Workload"]),
        ("AIO_KERNEL", kernel),
        ("AIO_PATTERN", pattern),
        ("AIO_DM", dm),
        ("AIO_MODE", mode),
        ("AIO_DIRECTION", direction(d["I/O direction"])),
        ("AIO_DIRECTION_LABEL", d["I/O direction"]),
        ("AIO_PLACEMENT", placement),
        ("AIO_NODE_TYPE", node_type(d["Node type"])),
        ("AIO_NODES", int(d["Compute nodes"])),
        ("AIO_PDC_SERVER_NODES", int(d.get("Extra PDC server nodes") or 0)),
        ("AIO_PDC_SERVERS_PER_NODE", spn),
        ("AIO_PPN", int(d["Ranks per node"])),
        ("AIO_MIB_PER_RANK", d["Data per rank per timestep (MiB)"]),
        ("AIO_STEPS", int(d["Timesteps per run"])),
        ("AIO_RATIO", d["Compute:I/O ratio"]),
        ("AIO_REGIME", d.get("Compute:I/O regime", "")),
        ("AIO_SCALING", d.get("Scaling", "")),
        ("AIO_BASELINE_ID", d.get("Paired sync baseline ID") or ""),
        ("AIO_IS_BASELINE", 1 if str(d.get("Is sync baseline")).lower() == "yes" else 0),
        ("AIO_PRIORITY", d[PRIORITY_COL]),
    ])
    return env


def fmt_time(minutes):
    minutes = int(math.ceil(minutes))
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def header_lines(machine, name, nodes, minutes, ntype, account, outdir):
    if machine == "perlmutter":
        h = ["#!/bin/bash",
             f"#SBATCH -J aio-{name}",
             f"#SBATCH -N {nodes}",
             # GPU: 40 GB A100 nodes only; mixing in the 80 GB nodes changed GPU kernel times ~18% (Dec 19)
             f"#SBATCH -C {os.environ.get('AIO_SLURM_GPU_CONSTRAINT', 'gpu&hbm40g') if ntype == 'gpu' else 'cpu'}",
             f"#SBATCH -q {os.environ.get('AIO_SLURM_QOS', 'regular')}",
             f"#SBATCH -t {fmt_time(minutes)}",
             "#SBATCH --exclusive",
             "#SBATCH --network=job_vni",  # PDC servers and clients are separate steps
             f"#SBATCH -o {outdir}/%x-%j.out"]
        if ntype == "gpu":
            h.append("#SBATCH --gpus-per-node=4")
        h.append(f"#SBATCH -A {account}" if account else
                 "# account: submit with  sbatch -A $AIO_ACCOUNT <this file>")
        return h
    h = ["#!/bin/bash -l",   # login shell: Flux jobs do not get the module command otherwise
         f"#flux: --job-name=aio-{name}",
         f"#flux: -N {nodes}",
         f"#flux: -t {int(math.ceil(minutes))}m",
         f"#flux: -q {os.environ.get('AIO_FLUX_QUEUE', 'pbatch')}",
         "#flux: --exclusive",
         f"#flux: --output={outdir}/{{{{name}}}}-{{{{id}}}}.out"]
    h.append(f"#flux: --bank={account}" if account else
             "# bank: submit with  flux batch --bank=$AIO_ACCOUNT <this file>")
    return h


def write_job(path, machine, name, rows, account, aio_root, outdir_expr, profiling="on"):
    total_nodes = max(int(r["Total nodes"] or r["Compute nodes"]) for r in rows)
    reps = 2 if profiling == "both" else 1
    minutes = sum(float(r["Est. runtime per run (min)"] or 0) for r in rows) * reps * (1 + OVERHEAD) + MARGIN_MIN
    if minutes > MAX_MIN[machine]:
        print(f"warning: {name}: {minutes:.0f} min exceeds the {machine} limit; split with --per-config",
              file=sys.stderr)
        minutes = MAX_MIN[machine]
    ntypes = {node_type(r["Node type"]) for r in rows}
    ntype = ntypes.pop() if len(ntypes) == 1 else "cpu"
    lines = header_lines(machine, name, total_nodes, minutes, ntype, account, ".")
    lines += [
        f"# Generated by bench/common/matrix.py: {len(rows)} config(s), {total_nodes} node(s), "
        f"est. {minutes:.0f} min",
        "set -uo pipefail",
        f"export AIO_MACHINE={machine} AIO_NODE_TYPE={ntype}",
        f"export AIO_ROOT=${{AIO_ROOT:-{aio_root}}}",
        'source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh" && export AIO_MACHINE_LOADED=$AIO_MACHINE',
        f"export AIO_OUTDIR={outdir_expr}",
        'mkdir -p "$AIO_OUTDIR"',
        f'STATUS="$AIO_OUTDIR/{name}.status"',
        "# record the default Lustre layout once per job (I-O Config sheet)",
        '{ command -v lfs >/dev/null && lfs getstripe -d "$AIO_SCRATCH"; } > "$AIO_OUTDIR/' + name +
        '.lustre_default" 2>&1 || true',
        "",
        "run_config() {  # runs in a subshell with the config's env",
        '  local runsh=$1 start rc',
        '  start=$(date +%s)',
        '  echo "=== $AIO_CONFIG_ID ($AIO_WORKLOAD $AIO_DM $AIO_MODE $AIO_PLACEMENT N=$AIO_NODES ppn=$AIO_PPN)"',
        '  bash "$AIO_ROOT/$runsh" > "$AIO_OUTDIR/$AIO_CONFIG_ID.log" 2>&1',
        '  rc=$?',
        '  echo "$AIO_CONFIG_ID,$rc,$start,$(date +%s)" >> "$STATUS"',
        '  echo "=== $AIO_CONFIG_ID rc=$rc"',
        "}",
        "",
    ]
    for r in rows:
        env = config_env(r)
        runsh = runsh_for(str(r["Workload"]))
        exports = " ".join(f"{k}={shlex.quote(str(v))}" for k, v in env.items())
        if profiling in ("on", "both"):
            lines.append(f"( export {exports} AIO_SAMPLE=1 AIO_COUNTERS=1; run_config {runsh} )")
        if profiling in ("off", "both"):
            # overhead control: same config, sampler + counters + per-rank rows off. Compare
            # <id>.csv with <id>-noprof.csv (collect.py --overhead); differences must stay within
            # the per-step spread or the profiled results are not used.
            cid = shlex.quote(str(env["AIO_CONFIG_ID"]) + "-noprof")
            lines.append(f"( export {exports} AIO_SAMPLE=0 AIO_COUNTERS=0 AIO_RANKS_CSV=0 "
                         f"AIO_CONFIG_ID={cid} AIO_BASE_CONFIG_ID={shlex.quote(str(env['AIO_CONFIG_ID']))}; "
                         f"run_config {runsh} )")
    lines.append("")
    with open(path, "w") as f:
        f.write("\n".join(lines))
    os.chmod(path, 0o755)
    return total_nodes, minutes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xlsx", default=DEFAULT_XLSX)
    ap.add_argument("--out", required=True, help="output directory for job scripts")
    ap.add_argument("--machine", help="perlmutter,tuolumne (comma list)")
    ap.add_argument("--priority", help="P1,P2,P3 (comma list)")
    ap.add_argument("--tier", help="tier numbers, comma list (e.g. 1,5)")
    ap.add_argument("--workload", help="workload names, comma list (exact, or substring with ~ prefix)")
    ap.add_argument("--config", help="config IDs, comma list")
    ap.add_argument("--nodes", help="compute node counts, comma list (e.g. 1,2,4,8)")
    ap.add_argument("--steps", type=int, default=0,
                    help="override Timesteps per run of every selected row (Noah, Dec 18: every run uses 3 "
                         "steps, all node counts, both machines); runtime and node-hour estimates scale "
                         "as 20%% fixed + 80%% per step")
    ap.add_argument("--per-config", action="store_true", help="one script per config instead of per batch job")
    ap.add_argument("--account", default=os.environ.get("AIO_ACCOUNT", ""))
    ap.add_argument("--aio-root", default="$HOME/async_io_analysis",
                    help="AIO_ROOT default written into scripts (overridable at run time)")
    ap.add_argument("--outdir-expr", default="${AIO_RESULTS:-$AIO_SCRATCH/results}",
                    help="shell expression for AIO_OUTDIR inside the job")
    ap.add_argument("--profiling", choices=["on", "off", "both"], default="on",
                    help="on: sampler + in-process counters (default); off: neither; both: each config "
                         "twice (on, then off as <id>-noprof) to measure profiling overhead")
    ap.add_argument("--trace", default="",
                    help="AIO_TRACE for every config (darshan,adios2,asyncvol,pdc,gpu|all). Heavy: use only "
                         "for separate root-cause runs; traced results are never used for timing figures")
    ap.add_argument("--max-nodes", type=int, default=0,
                    help="cap every experiment at this many compute nodes, except the strong-scaling study "
                         "(see cap_nodes); 0 = the matrix as is")
    ap.add_argument("--strong-nodes", type=int, default=16, help="node count of the strong-scaling study")
    ap.add_argument("--write-matrix", default="",
                    help="also write the selected (and capped) rows as a CSV (.csv or .csv.gz) usable as "
                         "--xlsx / AIO_MATRIX by matrix.py and collect.py; keep it out of the repo")
    a = ap.parse_args()

    def csv(s):
        return [x.strip() for x in s.split(",")] if s else None

    rows, header = load(a.xlsx, with_header=True)
    if a.max_nodes:
        rows = cap_nodes(rows, a.max_nodes, a.strong_nodes)
    machines = [m.lower() for m in csv(a.machine)] if a.machine else None
    pri, tiers, wls, cfgs = csv(a.priority), csv(a.tier), csv(a.workload), csv(a.config)
    nodes = [int(x) for x in csv(a.nodes)] if a.nodes else None

    def keep(d):
        if machines and str(d["Machine"]).lower() not in machines:
            return False
        if pri and str(d[PRIORITY_COL]) not in pri:
            return False
        if tiers and str(d["Tier"]) not in tiers:
            return False
        if cfgs and d["Config ID"] not in cfgs:
            return False
        if nodes and _int(d["Compute nodes"]) not in nodes:
            return False
        if wls:
            w = str(d["Workload"])
            if not any((x[1:].lower() in w.lower()) if x.startswith("~") else x == w for x in wls):
                return False
        return True

    sel = [d for d in rows if keep(d)]
    if a.steps:
        for d in sel:
            old_steps = _int(d["Timesteps per run"], a.steps) or a.steps
            f = 0.2 + 0.8 * a.steps / old_steps
            d["Timesteps per run"] = a.steps
            for c in ("Est. runtime per run (min)", "Est. node-hours (all reps)"):
                if isinstance(d.get(c), (int, float)):
                    d[c] = d[c] * f
    unmapped = sorted({str(d["Workload"]) for d in sel if not any(re.search(p, str(d["Workload"])) for p, _ in WORKLOAD_RUNSH)})
    if unmapped:
        sys.exit(f"unmapped workloads: {unmapped}")
    os.makedirs(a.out, exist_ok=True)
    if a.write_matrix:
        write_matrix(a.write_matrix, sel, header)
    groups = OrderedDict()
    for d in sel:
        key = d["Config ID"] if a.per_config else d["_job"]
        groups.setdefault((str(d["Machine"]).lower(), key), []).append(d)

    index = ["job,machine,configs,nodes,est_minutes,node_hours,first_config,workload,priority"]
    per_machine = Counter()
    nh = Counter()
    for (machine, _), grp in groups.items():
        first = grp[0]
        name = (first["Config ID"] if a.per_config else
                f"{first['Config ID']}_{slug(first['Workload'])}_n{first['Compute nodes']}")
        ext = "sbatch" if machine == "perlmutter" else "flux"
        path = os.path.join(a.out, machine, f"{name}.{ext}")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if a.trace:
            name += "-trace"
            path = path.replace(f".{ext}", f"-trace.{ext}")
        nodes, minutes = write_job(path, machine, name, grp, a.account, a.aio_root, a.outdir_expr, a.profiling)
        if a.trace:
            with open(path) as f:
                txt = f.read()
            txt = txt.replace("( export ", f"( export AIO_TRACE={shlex.quote(a.trace)} ")
            # separate IDs so traced runs never overwrite / mix with timed results
            txt = txt.replace("; run_config ", '; export AIO_CONFIG_ID="$AIO_CONFIG_ID-trace"; run_config ')
            with open(path, "w") as f:
                f.write(txt)
        per_machine[machine] += 1
        nh[machine] += nodes * minutes / 60
        index.append(f"{os.path.relpath(path, a.out)},{machine},{len(grp)},{nodes},{minutes:.0f},"
                     f"{nodes * minutes / 60:.1f},{first['Config ID']},\"{first['Workload']}\",{first[PRIORITY_COL]}")
    with open(os.path.join(a.out, "index.csv"), "w") as f:
        f.write("\n".join(index) + "\n")
    cfg_count = Counter(str(d["Machine"]).lower() for d in sel)
    for m in sorted(per_machine):
        print(f"{m}: {cfg_count[m]} configs -> {per_machine[m]} job scripts, ~{nh[m]:.0f} node-hours (incl. overhead)")
    print(f"wrote {sum(per_machine.values())} scripts + index.csv under {a.out}")


if __name__ == "__main__":
    main()
