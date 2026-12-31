#!/usr/bin/env python3
"""PDC whole-run speedup with close_server (PDC's final flush) in both runs.
total_s = sum of the 10 step times (steps.csv); close_s = pdc_close_server_s (bench/common/collect.py rule: slowest
rank of the last close_server call; for reads that is the run's own call, not the staging one), from
pdc_close_raw.csv (made on Perlmutter from each run's <config>.pdc_server.log). Twins (DGEMM, Halo) take close_s from
../p1_perlmutter_10step.csv and steps from ../runs.  Usage: python3 pdc_close.py > pdc_close.csv"""
import csv, sys
close = {r["config"]: r["pdc_close_server_s"] for r in csv.DictReader(open("pdc_close_raw.csv"))}
for r in csv.DictReader(open("../p1_perlmutter_10step.csv")):
    if r.get("pdc_close_server_s"): close.setdefault(r["config"], r["pdc_close_server_s"])
for r in csv.DictReader(open("../w32/pdc_close.csv")): close.setdefault(r["config"], r["close_s"])
def total(d, c):
    S = list(csv.DictReader(open(f"{d}/{c}.steps.csv")))
    return sum(float(s["t_step_end"]) - float(s["t_step_start"]) for s in S)
W = csv.writer(sys.stdout, lineterminator="\n")
W.writerow(["label", "config", "mode", "total_s", "close_s", "total_plus_close_s", "speedup_run", "speedup_run_plus_close",
            "twin", "twin_speedup_run", "twin_speedup_run_plus_close"])
for f in ("pairs.csv", "pairs_weak.csv", "pairs_strong.csv", "pairs_reads16.csv"):
    for p in csv.DictReader(open(f)):
        if "PDC" not in p["label"]: continue
        ta, tb = total(p["dir"], p["cfg"]), total(p["dir"], p["base"])
        ca, cb = float(close.get(p["cfg"], "nan")), float(close.get(p["base"], "nan"))
        tw = tw1 = tw2 = ""
        if p["twin"]:
            xa, xb = total(p["twindir"], p["twin"]), total(p["twindir"], p["twinbase"])
            ya, yb = float(close.get(p["twin"], "nan")), float(close.get(p["twinbase"], "nan"))
            tw, tw1, tw2 = p["twin"], f"{xb/xa:.3f}", f"{(xb+yb)/(xa+ya):.3f}"
        W.writerow([p["label"], p["base"], "sync", f"{tb:.2f}", f"{cb:.3f}", f"{tb+cb:.2f}", "", "", p["twinbase"], "", ""])
        W.writerow([p["label"], p["cfg"], "async", f"{ta:.2f}", f"{ca:.3f}", f"{ta+ca:.2f}", f"{tb/ta:.3f}", f"{(tb+cb)/(ta+ca):.3f}", tw, tw1, tw2])
