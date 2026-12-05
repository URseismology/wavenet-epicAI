#!/usr/bin/env python
"""Which stations cannot be repaired from anything we hold, and what route is left.

WHY THIS EXISTS. Every outstanding repair -- R-19's response fix, R-22's location
re-keying, R-27's refused days, D-2's corrupt blocks -- is a RE-PACKAGE, and a re-package
needs raw SEED. Re-downloading recovers only ~0.70x of what we already hold (measured
2026-10-06) and is capped at 5 concurrent connections, so for a station whose raw is gone
the repair is not "slower", it is a different and lossy operation that has to be scheduled
against a provider limit. Until this census existed, "we hold the raw" was an assumption
applied to the whole corpus; it is true for 1,372 of 1,999 manifest stations.

A station is BLOCKED when it has a defect (or no shard at all) AND no raw anywhere. Those
are the ones no amount of local compute will fix. They are recorded here rather than
repaired, so the next campaign can decide what to re-download instead of rediscovering the
problem station by station.

Reads the product's own `_exclusions` rather than a result JSON's counts, because the
reason strings are what classify the defect, and a count cannot (principle 7).

    unrepairable_census.py --root ROOT --registry merged.csv --out census.csv
"""
import argparse
import csv
import glob
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import h5py


def product_defects(path):
    """(defect tags, n_excluded_days) read from the product's exclusions table."""
    tags, days = set(), 0
    try:
        with h5py.File(path, "r", locking=False) as f:
            if "_exclusions" not in f:
                return tags, days
            for e in json.loads(bytes(f["_exclusions"][()]).decode()):
                r = str(e.get("reason", ""))
                n = int(e.get("days") or 0)
                if e.get("campaign") != "*":
                    days += n
                if r.startswith("units="):
                    tags.add("R-19 units=counts" if "counts" in r else "units:" + r[6:])
                elif "beyond the end" in r:
                    tags.add("D-1 out-of-bounds coverage")
                elif "unreadable" in r:
                    tags.add("D-2 unreadable block")
            for c in json.loads(bytes(f["_contributions"][()]).decode()):
                if c.get("r22_collision"):
                    tags.add("R-22 location collision")
    except Exception as e:
        tags.add("UNREADABLE PRODUCT: %s" % type(e).__name__)
    return tags, days


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--registry", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    raw = {}
    with open(a.registry) as f:
        for r in csv.DictReader(f):
            raw[r["station"]] = int(r["n_copies"])

    manifest = []
    with open(a.manifest) as f:
        for r in csv.DictReader(f):
            manifest.append("{}.{}".format(r.get("network"), r.get("station")))

    s6 = os.path.join(a.root, "stage6")
    prod_dir = os.path.join(s6, "consolidated")
    res_dir = os.path.join(s6, "results")

    rows = []
    for key in sorted(set(manifest)):
        prod = os.path.join(prod_dir, key + ".h5")
        res = os.path.join(res_dir, key + ".json")
        n_raw = raw.get(key, 0)
        has_prod = os.path.exists(prod)
        status = ""
        if os.path.exists(res):
            try:
                status = json.load(open(res)).get("status", "")
            except Exception:
                pass
        tags, exdays = (product_defects(prod) if has_prod else (set(), 0))

        if not has_prod and status == "excluded_no_admissible_channels":
            need = True
            why = "every channel failed admission (no metre data)"
        elif not has_prod:
            need = True
            why = "never packaged"
        elif tags:
            need = True
            why = "; ".join(sorted(tags))
        else:
            need = False
            why = ""

        if not need:
            route = "none needed"
        elif n_raw > 0:
            route = "re-package from raw"
        else:
            route = "BLOCKED: re-download only"

        rows.append({"station": key, "has_product": has_prod, "status": status,
                     "raw_copies": n_raw, "defects": why,
                     "excluded_days": exdays, "route": route})

    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)

    blocked = [r for r in rows if r["route"].startswith("BLOCKED")]
    fixable = [r for r in rows if r["route"] == "re-package from raw"]
    clean = [r for r in rows if r["route"] == "none needed"]
    print("[census] manifest stations        {:>6,}".format(len(rows)))
    print("[census]   nothing needed         {:>6,}".format(len(clean)))
    print("[census]   re-package from raw    {:>6,}   local compute only".format(len(fixable)))
    print("[census]   BLOCKED, no raw        {:>6,}   re-download is the ONLY route"
          .format(len(blocked)))
    print()
    import collections
    print("[census] BLOCKED, by what is wrong:")
    for why, n in collections.Counter(r["defects"] for r in blocked).most_common(10):
        print("   {:>5}  {}".format(n, why[:88]))
    print()
    print("[census] repairable-from-raw, by what is wrong:")
    for why, n in collections.Counter(r["defects"] for r in fixable).most_common(10):
        print("   {:>5}  {}".format(n, why[:88]))
    print()
    print("[census] wrote {}".format(a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
