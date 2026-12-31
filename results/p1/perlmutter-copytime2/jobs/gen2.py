# Copy-time run 2 (corrected design, coordinator Dec 24): GPU kernel + DLIO, 2 GPU nodes; compute sized per DM to
# its own steady sync I/O time (HDF5 3.3 s, PDC 2.0 s per step, from copy-time run 1); kernel and extra copy split
# into 8 sub-steps, one copy before each kernel part (gpu_dlio --sub-steps, build-xcopy2).
# Usage: gen2.py NAME QOS WALL SPEC...   SPEC = dm:mode:frac:rep, e.g. pdc:async:0.25:0
import re, sys, os
B = os.path.expandvars("$PSCRATCH/aio_p1"); C = B + "/copytime2"; X = B + "/build-xcopy2"
TCOMP = {"hdf5": "3.3", "pdc": "2.0"}
src = open(B + "/s10/jobs/g-n2.sbatch").read()
hdr = src[:src.index("( export")]
line = [l for l in src.splitlines() if "AIO_CONFIG_ID=T2-0183 " in l][0]
name, qos, wall = sys.argv[1:4]
h = hdr.replace("#SBATCH -J g-n2", "#SBATCH -J " + name).replace("#SBATCH -q regular", "#SBATCH -q " + qos)
h = re.sub(r"#SBATCH -t \S+", "#SBATCH -t " + wall, h)
h = h.replace('STATUS="$AIO_OUTDIR/g-n2.status"', 'STATUS="$AIO_OUTDIR/%s.status"' % name)
h = re.sub(r"# selected configs:.*", "# copy-time run 2: gpu_dlio --xcopy-frac --sub-steps from build-xcopy2", h)
h = h.replace('bash "$AIO_ROOT/$runsh"', 'bash "$runsh"')
h += "export AIO_GPU_EXE=%s/build/gpu_dlio AIO_STAGE_ROOT=%s/copytime/stage AIO_GPU_SUB_STEPS=8\n" % (X, B)
place = {"hdf5": "shared", "pdc": "reserved"}
body = []
for spec in sys.argv[4:]:
    dm, mode, frac, rep = spec.split(":")
    x = round(float(frac) * 100)
    cid = "CT2-%s-%s-x%02d-r%s" % (dm, mode, x, rep)
    base = "CT2-%s-sync-x%02d-r%s" % (dm, x, rep)
    l = line.replace("AIO_CONFIG_ID=T2-0183 ", "AIO_CONFIG_ID=%s " % cid).replace("AIO_DM=hdf5 ", "AIO_DM=%s " % dm)
    l = l.replace("AIO_MODE=sync ", "AIO_MODE=%s " % mode).replace("AIO_PLACEMENT=shared ", "AIO_PLACEMENT=%s " % place[dm])
    l = l.replace("AIO_RATIO=2:1 ", "AIO_RATIO=1:1 ").replace("AIO_TIER=T2 ", "AIO_TIER=CT2 ")
    isb = mode == "sync"
    l = l.replace("AIO_BASELINE_ID='' ", "AIO_BASELINE_ID=%s " % ("''" if isb else base)).replace("AIO_IS_BASELINE=1 ", "AIO_IS_BASELINE=%d " % isb)
    l = l.replace("; run_config bench/gpu/run.sh )", " AIO_GPU_XCOPY_FRAC=%s AIO_GPU_TCOMP=%s; run_config %s/bench/gpu/run.sh )" % (frac, TCOMP[dm], X))
    assert l.count("AIO_GPU_TCOMP") == 1 and "AIO_RATIO=1:1" in l
    body.append(l)
open(C + "/jobs/%s.sbatch" % name, "w").write(h + "\n".join(body) + "\n")
print(name, len(body))
