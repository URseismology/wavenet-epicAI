#!/usr/bin/env python
"""Move a station's result AND its existing shard aside, so a re-run rebuilds from scratch.

WHY BOTH, AND WHY THIS IS NOT OPTIONAL FOR R-22.

Moving only the RESULT clears `orchestrator.py`'s idempotent-resume check (it skips any
station whose prior result carries `package_ok: true`, which is why a 23-station download
ran for 44 s and fetched nothing). But the SHARD would still be there, and
`write_channel_day` appends into existing datasets. For an R-22 station that means the
newly-selected single location is written into a dataset that already holds the collided
mixture of several instruments -- the contamination stays, now with correct data layered on
top of it. The station would look repaired and would not be.

So a true re-package needs the shard gone too. This is the pattern R-22's own entry used
for its six stations: *"shards/results were moved aside (not deleted) and resubmitted for a
full reprocess under the fix"*.

MOVED, NEVER DELETED. Everything lands under a dated quarantine directory with a manifest,
so a re-run that goes wrong is recoverable by moving it back. The existing shard may be the
only artifact for a station whose raw is gone, which is exactly the population this is used
on -- deleting it would be irreversible in the strongest sense.

    stage_aside.py --root ROOT --list stations.txt --quarantine DIR [--execute]
"""
import argparse
import csv
import glob
import json
import os
import shutil
import sys
import time

CAMPAIGN_ROOTS = [
    "/scratch/tolugboj_lab/wavenet_ncf_production",
    "/scratch/tolugboj_lab/wavenet_ncf_production_v2",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="campaign root holding results/")
    ap.add_argument("--list", required=True)
    ap.add_argument("--quarantine", required=True)
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()

    stations = [l.strip() for l in open(a.list) if l.strip()]
    moves = []
    for sta in stations:
        net, s = sta.split(".", 1)
        # the result JSON is named <idx>_<net>_<sta>.json -- idx is not known here, so glob
        for p in glob.glob(os.path.join(a.root, "results",
                                        "*_{}_{}.json".format(net, s))):
            moves.append((sta, "result", p))
        for croot in CAMPAIGN_ROOTS:
            for p in (os.path.join(croot, "packaged_h5", sta + ".h5"),
                      os.path.join(croot, "packaged_h5", sta + ".h5.qc.json")):
                if os.path.exists(p):
                    moves.append((sta, "shard", p))

    by_kind = {}
    for _s, k, _p in moves:
        by_kind[k] = by_kind.get(k, 0) + 1
    print("[aside] stations           {:>5}".format(len(stations)))
    print("[aside] artifacts to move  {:>5}  ({})".format(
        len(moves), ", ".join("{} {}".format(v, k) for k, v in sorted(by_kind.items()))))
    print("[aside] mode               {}".format("EXECUTE" if a.execute else "DRY-RUN"))

    if not a.execute:
        for s, k, p in moves[:10]:
            print("    would move {:<6} {}".format(k, p))
        if len(moves) > 10:
            print("    ... and {} more".format(len(moves) - 10))
        return 0

    os.makedirs(a.quarantine, exist_ok=True)
    man = os.path.join(a.quarantine, "MANIFEST.csv")
    n = 0
    with open(man, "a", newline="") as f:
        w = csv.writer(f)
        if os.path.getsize(man) == 0:
            w.writerow(["station", "kind", "original_path", "moved_to", "bytes", "when"])
        for sta, kind, p in moves:
            dest = os.path.join(a.quarantine, kind, os.path.basename(p))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            try:
                b = os.path.getsize(p)
            except OSError:
                b = 0
            # Record BEFORE moving, so an interrupted run leaves a trail rather than a gap.
            w.writerow([sta, kind, p, dest, b,
                        time.strftime("%Y-%m-%dT%H:%M:%S")])
            f.flush()
            shutil.move(p, dest)
            n += 1
    print("[aside] moved              {:>5}".format(n))
    print("[aside] quarantine         {}".format(a.quarantine))
    print("[aside] manifest           {}".format(man))
    print("[aside] TO UNDO: move each row's moved_to back to its original_path.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
