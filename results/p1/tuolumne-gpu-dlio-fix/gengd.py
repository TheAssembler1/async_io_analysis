#!/usr/bin/env python3
"""GPU kernel + DLIO HDF5 reruns with the checkpoint flush fix: gengd.py"""
import re, os
R = os.path.expandvars('/p/lustre5/$USER/aio_p1'); S = f'{R}/s10/gdfix'
for d in ('jobs', 'results', 'scratch'): os.makedirs(f'{S}/{d}', exist_ok=True)
CLEAN = '    rm -rf "$AIO_SCRATCH/$AIO_TIER/$AIO_CONFIG_ID" "$AIO_SCRATCH/$AIO_TIER/$AIO_CONFIG_ID-calib"\n'
J, J16 = f'{R}/s10/jobs/tuolumne', f'{R}/s10/jobs-n16/tuolumne'
src = {'n1': (f'{J}/T2-0385_gpu_kernel_dlio_n1.flux', 'GF1-', 1), 'n2': (f'{J}/T2-0389_gpu_kernel_dlio_n2.flux', 'GF1-', 1),
       'n4': (f'{J}/T2-0393_gpu_kernel_dlio_n4.flux', 'GF1-', 1), 'n8': (f'{J}/T1-0187_gpu_kernel_dlio_n8.flux', 'GF', 3),
       'n16': (f'{J16}/T1-0163_gpu_kernel_dlio_n16.flux', 'GF1-N16-', 1)}
def job(name, hdr, out, q='pbatch', tl=None):
    tot = sum(int(re.search(r'AIO_LIMIT_MIN=(\d+)', l).group(1)) for l in out)
    h = re.sub(r'job-name=\S+', f'job-name=aio-gdfix-{name}', hdr)
    h = re.sub(r'#flux: -t \S+', f'#flux: -t {tl or min(tot, 60)}m', h); h = re.sub(r'#flux: -q \S+', f'#flux: -q {q}', h)
    h = re.sub(r'STATUS=.*', f'STATUS="$AIO_OUTDIR/gdfix-{name}.status"', h)
    if 'rm -rf "$AIO_SCRATCH' not in h: assert '  done\n}' in h; h = h.replace('  done\n}', '  done\n' + CLEAN + '}', 1)
    assert 'SPINDLE_FLUXOPT=disable' in h
    open(f'{S}/jobs/{name}.flux', 'w').write(h + '\n' + '\n'.join(out) + '\n')
    print(name, re.search(r'#flux: -N \d+', h).group(0), re.search(r'#flux: -t \S+', h).group(0), [re.search(r'AIO_CONFIG_ID=(\S+)', l).group(1) for l in out])
for k, (f, pre, n) in src.items():
    L = open(f).read().split('\n'); first = next(i for i, l in enumerate(L) if l.startswith('( export'))
    hdr = '\n'.join(L[:first]); cfg = [l for l in L[first:] if l.startswith('( export') and 'AIO_DM=hdf5' in l]
    for r in range(1, n + 1):
        p = pre if n == 1 else f'{pre}{r}-'
        out = [re.sub(r'AIO_BASELINE_ID=(T\S+)', lambda m: f'AIO_BASELINE_ID={p}{m.group(1)}', re.sub(r'AIO_CONFIG_ID=(\S+)', lambda m: f'AIO_CONFIG_ID={p}{m.group(1)}', l)) for l in cfg]
        job(k + (f'_{r}' if n > 1 else ''), hdr, out)
    if k == 'n1': job('test', hdr, [l.replace('=GF1-', '=GFtest-') for l in out], 'pdebug', 30)
