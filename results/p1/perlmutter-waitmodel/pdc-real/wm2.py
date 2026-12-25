#!/usr/bin/env python3
"""Real-system polling sweep analysis (pdc-real/, ../hdf5-real/).

  wm2.py <results dir> <config prefix> [--predict-only] [--out file.csv]

Per config (steady steps 1..N-2 of steps.csv, first node of the sampler data):
  step_s, compute_s, compute_alone_s, io_issue_s, io_wait_s
  cpu_bg_s    CPU of the ranks' background threads (vol-async / PDC client progress) during the compute phases,
              per rank per step (sampler run_s, 100 ms buckets)
  cpu_srv_s   CPU of the PDC server processes during the compute phases, summed over servers, per step
  cpu_main_s  CPU of the ranks' main threads during the compute phases, per rank per step
  share_bg    cpu_bg_s / compute phase length: the waiter's CPU share during the overlap
  stolen_*_s  CPU taken on each rank's core during compute (its background threads + PDC servers bound to the same
              CPU), per step; mean and max over ranks
  pred_infl_s formula's predicted inflation of the rank-max compute: stolen_max_s (CFS gives the waiting threads
              the CPU they ask for up to half the core, and the compute loses exactly that; ../README.md P2 / CPU share)
              (reserved placement: the waiting threads are on other cores, so the predicted wait cost is 0, and
              stolen_* counts only threads that share a rank's CPU)
  done_s      write completion after issue: time by which 99% of the step's bytes went through write(), for
              HDF5 sync the main threads, HDF5 async the background threads, PDC the servers
  tput_gbs    step bytes / done_s (issue -> completion)
  write_span_s, tput_write_gbs  first 100 ms bucket with > 1 MB written by that class -> the 99% bucket (leaves out an
              idle-flush wait before the servers start writing); step bytes / span
  handoff_s   PDC only: first rank's issue -> last rank's transfer_wait done (AIO_PDC_XFER_LOG)
  tput_handoff_gbs  step bytes / handoff_s
  handoff_rank_max_s, tput_handoff_rank_gbs  max over ranks of (start_all returned -> transfer done), and step bytes
              over it: free of the ranks' issue skew (issue_skew_s), which the first-issue-based numbers include
  handoff_from_start_s, tput_handoff_from_start_gbs  first rank's start_all returned -> last rank's transfer done
  ys_*        HDF5 shim log: yields seen on background threads and sleeps per rank per step
Measured inflation (compute_s - compute_alone_s) is added unless --predict-only, and infl_clean_s = compute_s -
alone_ref_s, against a compute-alone reference that no busy PDC server could slow (see main()).
"""
import collections, csv, glob, gzip, os, statistics as st, sys


def rows(p):
    with open(p) as f:
        return list(csv.DictReader(f))


def analyse(R, cfg, predict_only):
    S = rows(f'{R}/{cfg}.steps.csv')
    n = len(S)
    steady = [s for s in S if 1 <= int(s['step']) <= n - 2]
    m = lambda k: st.mean(float(s[k]) for s in steady)
    nbytes = float(S[0]['bytes'])
    env = {}
    ej = f'{R}/{cfg}.env'
    if os.path.exists(ej):
        for line in open(ej):
            if '=' in line:
                k, v = line.rstrip('\n').split('=', 1)
                env[k] = v
    pl = env.get('AIO_PLACEMENT', 'shared')
    rec = dict(config=cfg, dm=env.get('AIO_DM', ''), mode=env.get('AIO_MODE', ''), placement=pl,
               kernel=env.get('AIO_KERNEL_FORCE') or 'dgemm',
               client_loop=env.get('AIO_PDC_CLIENT_PROGRESS', ''), server_loop=env.get('AIO_PDC_SERVER_PROGRESS', ''),
               ys_sleep_ns=env.get('AIO_YS_SLEEP_NS', ''), ys_every=env.get('AIO_YS_EVERY', ''),
               steps=n, step_s=round(st.mean(float(s['t_step_end']) - float(s['t_step_start']) for s in steady), 3),
               compute_alone_s=round(m('compute_alone_s'), 3), io_issue_s=round(m('io_issue_s'), 3),
               io_wait_s=round(m('io_wait_s'), 3), gib_per_step=round(nbytes / 2**30, 2))
    # sampler
    th = {}
    for f in glob.glob(f'{R}/{cfg}.node*.threads.csv'):
        for r in rows(f):
            th[(r['pid'], r['tid'])] = r
    fs = sorted(glob.glob(f'{R}/{cfg}.node*.samples.csv.gz'))
    nranks = len({r['pid'] for r in th.values() if r['role'] == 'client' and r['proc_comm'] == 'aio_bench'}) or 32
    if fs:
        wb = collections.defaultdict(float)
        cpu = collections.defaultdict(float)
        cpu_pid = collections.defaultdict(float)   # (class, pid) -> CPU during compute
        win = [(float(s['t_compute_start']), float(s['t_compute_end'])) for s in steady]
        for line in gzip.open(fs[0], 'rt'):
            if line.startswith('t,'):
                hdr = line.strip().split(',')
                continue
            v = dict(zip(hdr, line.strip().split(',')))
            if v['tid'] == '0':
                continue
            t = th.get((v['pid'], v['tid']))
            if not t or t['proc_comm'] not in ('aio_bench', 'pdc_server'):
                continue
            k = 'srv' if t['role'] == 'server' else ('main' if v['tid'] == v['pid'] else 'bg')
            tb = round(float(v['t']), 1)
            wb[(k, tb)] += float(v['wchar'] or 0)
            rs = float(v['run_s'] or 0)
            dt = float(v['dt'] or 0.1)
            for a, b in win:  # bucket (tb - dt, tb]; count the overlap with the compute phase
                o = min(tb, b) - max(tb - dt, a)
                if o > 0 and dt > 0:
                    cpu[k] += rs * o / dt
                    cpu_pid[(k, v['pid'])] += rs * o / dt
        ns = len(steady)
        comp = st.mean(b - a for a, b in win)
        rec['cpu_main_s'] = round(cpu['main'] / ns / nranks, 3)
        rec['cpu_bg_s'] = round(cpu['bg'] / ns / nranks, 3)
        rec['cpu_srv_s'] = round(cpu['srv'] / ns, 3)
        rec['share_bg'] = round(cpu['bg'] / ns / nranks / comp, 4)
        # CPU taken on each rank's core during compute: its own background thread(s), plus any PDC server
        # bound to the same CPU (shared placement). The step's compute is the slowest rank's (rank max).
        rank_cpu = {r['pid']: r['main_cpu'] for r in th.values() if r['role'] == 'client'
                    and r['proc_comm'] == 'aio_bench' and r['pid'] == r['tid']}
        srv_cpu = {r['pid']: r['main_cpu'] for r in th.values() if r['role'] == 'server' and r['pid'] == r['tid']}
        stolen = {}
        for pid, c in rank_cpu.items():
            x = (cpu_pid[('bg', pid)] if pl != 'reserved' else 0.0) + sum(cpu_pid[('srv', sp)] for sp, sc in srv_cpu.items() if sc == c)
            stolen[pid] = x / ns
        rec['n_servers'] = len(srv_cpu)
        rec['servers_on_rank_cores'] = sum(1 for c in srv_cpu.values() if c in set(rank_cpu.values()))
        if stolen:
            rec['stolen_mean_s'] = round(st.mean(stolen.values()), 3)
            rec['stolen_max_s'] = round(max(stolen.values()), 3)
        rec['pred_infl_s'] = rec.get('stolen_max_s', 0.0) if rec['kernel'] != 'sleep' else ''  # sleep: nothing to slow
        cls = 'srv' if rec['dm'] == 'pdc' else ('bg' if rec['mode'] == 'async' else 'main')
        iss = [float(s['t_compute_end']) for s in S]
        done, span = [], []
        for s in steady:
            i = int(s['step'])
            lo, hi = iss[i], iss[i + 1]
            B = sorted((b, x) for (kk, b), x in wb.items() if kk == cls and lo <= b < hi + 0.05)
            tot = sum(x for _, x in B)
            act = [b for b, x in B if x > 1e6]
            acc = 0
            for b, x in B:
                acc += x
                if acc >= 0.99 * tot:
                    done.append(b - lo)
                    if act:  # first 100 ms bucket with > 1 MB written -> the 99% bucket (+ one bucket)
                        span.append(b - min(act) + 0.1)
                    break
            if tot < 0.5 * nbytes / (int(env.get('AIO_NODES', 1)) or 1):
                rec['done_note'] = f'step {i}: only {tot/2**30:.2f} GiB in window'
        if done:
            rec['done_s'] = round(st.mean(done), 2)
            rec['done_range'] = f'{min(done):.1f}-{max(done):.1f}'
            rec['tput_gbs'] = round(nbytes / 1e9 / st.mean(done), 3)
        if span:
            rec['write_span_s'] = round(st.mean(span), 2)
            rec['tput_write_gbs'] = round(nbytes / 1e9 / st.mean(span), 3)
    xp = f'{R}/{cfg}.xfer.csv'
    if os.path.exists(xp):
        X = rows(xp)
        by = collections.defaultdict(list)
        for r in X:
            by[int(r['step'])].append(r)
        h = [max(float(r['done_t']) for r in by[s]) - min(float(r['issue_t']) for r in by[s])
             for s in sorted(by) if 1 <= s <= n - 2]
        sa = [st.mean(float(r['done_t']) - float(r['started_t']) for r in by[s]) for s in sorted(by) if 1 <= s <= n - 2]
        h2 = [max(float(r['done_t']) for r in by[s]) - min(float(r['started_t']) for r in by[s])
              for s in sorted(by) if 1 <= s <= n - 2]
        rec['handoff_s'] = round(st.mean(h), 3)
        rec['handoff_from_start_s'] = round(st.mean(h2), 3)
        rec['tput_handoff_from_start_gbs'] = round(nbytes / 1e9 / st.mean(h2), 2)
        rec['handoff_after_start_mean_s'] = round(st.mean(sa), 3)
        # per rank: start_all returned -> transfer done; the max over ranks is free of the ranks' issue skew
        # (ranks sharing a core with a server finish compute, and so issue, later)
        sm = [max(float(r['done_t']) - float(r['started_t']) for r in by[s]) for s in sorted(by) if 1 <= s <= n - 2]
        rec['handoff_rank_max_s'] = round(st.mean(sm), 3)
        rec['tput_handoff_rank_gbs'] = round(nbytes / 1e9 / st.mean(sm), 2)
        rec['issue_skew_s'] = round(st.mean(max(float(r['issue_t']) for r in by[s]) - min(float(r['issue_t']) for r in by[s])
                                            for s in sorted(by) if 1 <= s <= n - 2), 3)
        rec['tput_handoff_gbs'] = round(nbytes / 1e9 / st.mean(h), 2)
    yp = f'{R}/{cfg}.ys.csv'
    if os.path.exists(yp):
        Y = [l.strip().split(',') for l in open(yp) if l.strip()]
        Y = [y for y in Y if y[1] != '']  # ranks only (srun etc. have no SLURM_PROCID... or are not preloaded)
        if Y:
            rec['ys_procs'] = len(Y)
            rec['ys_bg_yields_per_rank_step'] = round(st.mean(int(y[2]) for y in Y) / n, 0)
            rec['ys_main_yields_per_rank_step'] = round(st.mean(int(y[3]) for y in Y) / n, 0)
            rec['ys_sleeps_per_rank_step'] = round(st.mean(int(y[4]) for y in Y) / n, 0)
            rec['ys_sleep_s_per_rank_step'] = round(st.mean(float(y[6]) for y in Y) / n, 3)
    if not predict_only:
        rec['compute_s'] = round(m('rank_max_compute_s'), 3)
        rec['infl_s'] = round(rec['compute_s'] - rec['compute_alone_s'], 3)
    return rec


def main():
    a = sys.argv[1:]
    R, pre = a[0], a[1]
    po = '--predict-only' in a
    out = a[a.index('--out') + 1] if '--out' in a else None
    cfgs = sorted(os.path.basename(p)[:-len('.steps.csv')] for p in glob.glob(f'{R}/{pre}*.steps.csv'))
    res = [analyse(R, c, po) for c in cfgs]
    # Clean compute-alone reference. aio_bench measures compute alone in the same launch, but with PDC the servers
    # are already running then: in shared placement a busy server loop slows that measurement too (pilot: 143 s
    # instead of 13.4 s with spinning servers). The reference is the mean compute alone of the DGEMM runs whose
    # servers have their own cores (reserved) or that have no servers (HDF5), from the same repeat (ID prefix).
    if not po:
        grp = lambda c: c.split('-')[0] if c[:1] == 'r' and c[1:2].isdigit() else ''
        ref = collections.defaultdict(list)
        for r in res:
            if r['kernel'] == 'dgemm' and (r['dm'] == 'hdf5' or r['placement'] == 'reserved'):
                ref[grp(r['config'])].append(r['compute_alone_s'])
        for r in res:
            g = ref.get(grp(r['config']))
            if g and r['kernel'] == 'dgemm':
                r['alone_ref_s'] = round(st.mean(g), 3)
                r['infl_clean_s'] = round(r['compute_s'] - st.mean(g), 3)
    keys = []
    for r in res:
        keys += [k for k in r if k not in keys]
    w = csv.DictWriter(open(out, 'w', newline='') if out else sys.stdout, fieldnames=keys)
    w.writeheader()
    w.writerows(res)


if __name__ == '__main__':
    main()
