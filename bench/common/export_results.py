#!/usr/bin/env python3
"""Copy the small result files of one or more output folders into the repository, for publication.

  bench/common/export_results.py --dest results/smoke/<machine> [--xlsx run_matrix.csv] <outdir>...

Later folders win when a config was run twice. Runs collect.py (--steps --why --overhead) on the
merged set, then copies its tables and every <id>.csv, <id>.steps.csv, <id>.bind.csv and
<id>.env.json. Not copied: raw sampler files (.csv.gz), logs, anything over --max-mb.
The repository is public: kernel command lines are cut to performance options, user names become
$USER, and nothing is written if a token, key, e-mail or IPv4 address is still found.
"""
import argparse
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from envsnap import perf_cmdline  # noqa: E402

BAD = re.compile(r"(?i)(token|secret|passw(or)?d|api_?key|credential|private key)[\w-]*\W{0,3}[=:]"
                 r"|[\w.+-]+@[\w-]+\.(com|edu|gov|org)\b|(?<![\w./-])\d{1,3}(\.\d{1,3}){3}(?=[:/@])|://")


def scrub(text, name, user):
    if name.endswith(".env.json"):
        d = json.loads(text)
        d["cmdline"] = perf_cmdline(d.get("cmdline"))
        d.pop("df_datadir", None)   # file-server addresses; lfs_df has the same numbers
        text = json.dumps(d, indent=1)
    return re.sub(r"\b%s\b" % re.escape(user), "$USER", text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outdirs", nargs="+")
    ap.add_argument("--dest", required=True)
    ap.add_argument("--name", help="prefix of the collected tables (default: smoke_<last part of dest>)")
    ap.add_argument("--xlsx", default=os.environ.get("AIO_MATRIX", ""))
    ap.add_argument("--max-mb", type=float, default=5)
    ap.add_argument("--no-why", action="store_true", help="skip the per-thread/per-node CPU tables (slow for big runs)")
    a = ap.parse_args()
    name = a.name or "smoke_" + os.path.basename(os.path.normpath(a.dest))
    user = os.environ.get("USER") or "nobody"
    with tempfile.TemporaryDirectory() as tmp:
        merged, smoke, head = os.path.join(tmp, "merged"), {}, None
        os.mkdir(merged)
        for o in a.outdirs:
            rows = []
            if os.path.exists(os.path.join(o, "smoke.csv")):
                with open(os.path.join(o, "smoke.csv"), newline="") as f:
                    r = csv.reader(f)
                    head = next(r)
                    rows = [x for x in r if x]
            for x in rows:
                # a later failure does not replace a pass of the same config
                if smoke.get(x[6], [""] * 8)[7] != "pass" or x[7] == "pass":
                    smoke[x[6]] = x
            ids = {x[6] for x in rows if x[7] == "pass"}
            for f in glob.glob(os.path.join(os.path.abspath(o), "*")):
                b = os.path.basename(f)
                cid = re.split(r"\.", b)[0]
                if rows and (cid[:-6] if cid.endswith("-calib") else cid) not in ids:
                    continue   # only the files of runs that passed
                # directories too: collect.py reads SW4's logs in <id>.sw4
                if (os.path.isfile(f) or b.endswith(".sw4")) and b != "smoke.csv":
                    link = os.path.join(merged, b)
                    if os.path.lexists(link):
                        os.unlink(link)
                    os.symlink(f, link)
            # logs of separate staging jobs (AIO_STAGE_ONLY=1), kept next to the results directory
            for f in glob.glob(os.path.join(os.path.dirname(os.path.abspath(o)), "stage-logs", "*.log")):
                cid = os.path.basename(f)[:-4]
                link = os.path.join(merged, cid + ".stage.log")
                if "." not in cid and not os.path.lexists(link):
                    os.symlink(f, link)
        table = os.path.join(tmp, name + ".csv")
        cmd = [sys.executable, os.path.join(HERE, "collect.py"), "--outdir", merged, "--steps"] + ([] if a.no_why else ["--why"]) + [
               "--overhead", "--quiet", "-o", table]
        subprocess.run(cmd + (["--xlsx", a.xlsx] if a.xlsx else []), check=True)
        out = {}
        for f in sorted(glob.glob(os.path.join(tmp, name + "*.csv"))):
            out[os.path.basename(f)] = f
        for f in sorted(glob.glob(os.path.join(merged, "*"))):
            b = os.path.basename(f)
            if re.fullmatch(r"[^.]+(\.steps|\.bind)?\.csv|[^.]+\.env\.json", b) and "-calib." not in b:
                out[os.path.join("runs", b)] = f
        texts, bad = {}, []
        for rel, f in out.items():
            if os.path.getsize(f) > a.max_mb * 1e6:
                print(f"skipped, over {a.max_mb:g} MB: {rel}", file=sys.stderr)
                continue
            texts[rel] = scrub(open(f, errors="replace").read(), rel, user)
        if smoke:
            texts["smoke.csv"] = "\n".join([",".join(head)] + [scrub(",".join(x), "", user) for x in smoke.values()]) + "\n"
        for rel, t in texts.items():
            m = BAD.search(t)
            if m:
                bad.append(f"{rel}: ...{t[max(0, m.start() - 30):m.end() + 10]!r}")
        if bad:
            sys.exit("nothing exported, private-looking text in:\n  " + "\n  ".join(bad[:20]))
        for rel, t in texts.items():
            p = os.path.join(a.dest, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(t)
        n = sum(x[7] == "pass" for x in smoke.values())
        print(f"{len(texts)} files, {sum(map(len, texts.values())) / 1e6:.1f} MB in {a.dest}; "
              f"smoke: {n} pass, {len(smoke) - n} fail")


if __name__ == "__main__":
    main()
