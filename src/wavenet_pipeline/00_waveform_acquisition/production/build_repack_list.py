#!/usr/bin/env python
"""Build the targeted re-package list for the 2026-12-05 tier-1 run.

TWO POPULATIONS, both of which need no new code and no provider contact:

  * R-27 EPSILON stations -- the jitter fix is deployed, so days previously refused on a
    float-epsilon rate difference will now be written. Only stations whose refusals are
    ACTUALLY epsilon are included: XA.S14, XA.S16, BL.TRMB, YS.PL70 and GE.PSZ refuse on
    genuine rate changes (0.946, 1.008, 0.01) and would be re-refused identically, so
    re-packaging them buys nothing and costs a lot -- XA.S14/S16 are giants. That mistake
    has been made once already (R-19: 4 of 4 stations re-packaged end to end came back
    unchanged), so the class is measured per station rather than assumed.

  * NEVER PACKAGED but raw is on scratch -- pure new coverage, no repair logic involved.

Verifies raw is actually present at the path the orchestrator reads before emitting an
index, because queueing a station whose raw is gone buys a guaranteed failure (R-25).

    build_repack_list.py --root ROOT --census census.csv --out idx.txt
"""
import argparse
import csv
import os
import sys

import pandas as pd

# Every station whose refusals the deployed rate-admission policy can now clear. GE.PSZ is
# excluded deliberately: its disagreement is 1.0 vs 0.01, a 100x BAND difference on a single
# day, which stays refused at any sane tolerance and is not a jitter artifact.
JITTER_STATIONS = ["II.KAPI", "II.RAYN", "RM.DLV",
                   "XA.S14", "XA.S16", "BL.TRMB", "YS.PL70"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--census", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    man = pd.read_csv(os.path.join(a.root, "manifest", "fps_stations.csv"))
    key_of = list(man["network"].astype(str) + "." + man["station"].astype(str))
    idx_of = {k: i for i, k in enumerate(key_of)}

    never = []
    with open(a.census) as f:
        for r in csv.DictReader(f):
            if r["route"] == "re-package from raw" and r["defects"] == "never packaged":
                never.append(r["station"])

    picked, skipped = [], []
    for grp, stations in (("rate-jitter", JITTER_STATIONS),
                          ("never packaged", sorted(never))):
        for k in stations:
            if k not in idx_of:
                skipped.append((k, grp, "not in manifest"))
                continue
            raw = os.path.join(a.root, "scratch_work", k.replace(".", "_", 1), "mseed")
            if not os.path.isdir(raw) or not os.listdir(raw):
                skipped.append((k, grp, "no raw at " + raw))
                continue
            picked.append((idx_of[k], k, grp))

    picked.sort()
    with open(a.out, "w") as f:
        for i, _, _ in picked:
            f.write("%d\n" % i)
    with open(a.out + ".stations", "w") as f:
        for i, k, g in picked:
            f.write("%d\t%s\t%s\n" % (i, k, g))

    from collections import Counter
    print("[repack] queued {} station(s) -> {}".format(len(picked), a.out))
    for g, n in Counter(g for _, _, g in picked).most_common():
        print("           {:<18} {}".format(g, n))
    print("[repack] skipped {}".format(len(skipped)))
    for k, g, why in skipped[:10]:
        print("           {:<12} {:<16} {}".format(k, g, why[:70]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
