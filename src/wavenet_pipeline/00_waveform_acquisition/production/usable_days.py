#!/usr/bin/env python
"""How many days are actually USABLE, as opposed to present somewhere in the shard?

Every day count reported for this campaign so far -- including "1,299,727 station-days" --
is a per-shard MAXIMUM over channels. That is the right number for "did this station
record anything", and the wrong number for every scientific use, because an NCF needs the
SAME day on BOTH stations on the SAME component.

The imbalance is not hypothetical. AF.GRM holds BHE 1,456 days, BHN 218, BHZ 41; II.FFC
holds BH1 527, BH2 394, BHZ 6. Reporting 1,456 and 527 for those stations describes a
dataset nobody can cross-correlate.

So this reports, per station, three honest numbers computed by AND-ing the `_coverage`
bitmaps:

    days_any    at least one component            (the old, generous number)
    days_Z      vertical present                  (Z-Z is the primary NCF measurement)
    days_3c     all three component slots present (what anisotropy work needs)

Naming-agnostic: N/E and 1/2 both map to the horizontal slots, because treating BH1 as a
different thing from BHN already produced one false completeness number on this project.

Read-only: coverage bitmaps and attrs only, never a channel dataset.
"""
import csv
import glob
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np


def slot(ch):
    c = ch[-1].upper()
    return "Z" if c == "Z" else ("H1" if c in ("N", "1") else ("H2" if c in ("E", "2") else None))


def main():
    out = sys.argv[1]
    roots = sys.argv[2:]
    rows = []
    for root in roots:
        camp = os.path.basename(os.path.dirname(root.rstrip("/"))) or root
        for p in sorted(glob.glob(os.path.join(root, "*.h5"))):
            if "_quarantine" in p:
                continue
            r = {"campaign": camp, "station": os.path.basename(p)[:-3],
                 "days_any": 0, "days_Z": 0, "days_3c": 0, "bands": "", "error": ""}
            try:
                with h5py.File(p, "r", locking=False) as f:
                    g = f[list(f.keys())[0]]
                    if "_coverage" not in g:
                        r["error"] = "no _coverage"
                        rows.append(r)
                        continue
                    cov = g["_coverage"]
                    chans = [c for c in cov]
                    if not chans:
                        rows.append(r)
                        continue
                    # one shared length so bitmaps can be combined; they are ragged by design
                    L = max(cov[c].shape[0] for c in chans)
                    by_slot = {}
                    bands = set()
                    for c in chans:
                        s = slot(c)
                        if s is None:
                            continue
                        bands.add(c[:2].upper())
                        v = np.zeros(L, dtype=bool)
                        a = cov[c][:].astype(bool)
                        v[:a.size] = a
                        by_slot[s] = v | by_slot.get(s, np.zeros(L, dtype=bool))
                    if not by_slot:
                        rows.append(r)
                        continue
                    anyc = np.zeros(L, dtype=bool)
                    for v in by_slot.values():
                        anyc |= v
                    r["days_any"] = int(anyc.sum())
                    r["days_Z"] = int(by_slot.get("Z", np.zeros(L, dtype=bool)).sum())
                    if {"Z", "H1", "H2"} <= set(by_slot):
                        r["days_3c"] = int((by_slot["Z"] & by_slot["H1"] & by_slot["H2"]).sum())
                    r["bands"] = ";".join(sorted(bands))
            except Exception as e:
                r["error"] = "{}: {}".format(type(e).__name__, str(e)[:60])
            rows.append(r)

    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["campaign", "station", "days_any", "days_Z",
                                          "days_3c", "bands", "error"])
        w.writeheader()
        for r in rows:
            w.writerow(r)

    A = sum(r["days_any"] for r in rows)
    Z = sum(r["days_Z"] for r in rows)
    T = sum(r["days_3c"] for r in rows)
    nz = sum(1 for r in rows if r["days_Z"] == 0 and not r["error"])
    print("shards                 {:>7,}".format(len(rows)))
    print("days_any  (generous)   {:>12,}".format(A))
    print("days_Z    (Z-Z NCF)    {:>12,}   {:.1f}% of days_any".format(Z, 100.0 * Z / max(A, 1)))
    print("days_3c   (3-component){:>12,}   {:.1f}% of days_any".format(T, 100.0 * T / max(A, 1)))
    print("shards with ZERO vertical days: {:,}".format(nz))
    print("wrote " + out)


if __name__ == "__main__":
    main()
