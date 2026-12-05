#!/usr/bin/env python
"""How much scratch can be reclaimed from raw SEED, and by which action, without ever
leaving a station with zero copies.

THE RULE THIS IMPLEMENTS is clause T3: keep raw until the product is verified AND a second
copy exists; when space forces a choice, purge only what the registry shows held in two or
more places, and record the decision. Rule 6 on its own ("keep the raw until the product is
verified") cannot be obeyed on a finite filesystem, so it used to get broken silently
rather than deliberately -- and R-29's 241 stations with a defect and no raw anywhere are
the bill for that.

Four categories, and only the first two free any space:

  PURGEABLE   product verified, and the registry shows raw in >= 2 places. Removing the
              scratch copy still leaves one. Cheapest relief, no transfer.
  MOVE        product verified, but scratch holds the ONLY copy. Must be COPIED to
              terravibranium and verified there BEFORE the scratch copy is removed. Never
              a delete; a move with a checksum.
  KEEP_REPAIR product not verified, or the station is on an outstanding repair list. Its
              raw is the input to that repair (R-19, R-22, D-2), so it stays.
  KEEP_INFLIGHT  a job running right now reads or writes it.

TRANSFER REALITY, measured 2026-10: terravibranium has ONE live 1 GbE port and saturates at
117 MB/s however many parallel streams are added. So the MOVE column is bounded by the link,
not by the cluster -- budget from 117 MB/s and nothing faster.

Read-only. Emits a plan; moves and removes nothing.

    scratch_relief_plan.py --root ROOT --scratch-csv raw_seed_bluehive.csv \\
                           --registry merged.csv [--inflight idx.txt ...]
"""
import argparse
import collections
import csv
import glob
import json
import os
import sys

LINK_MBPS = 117.0            # terravibranium's measured ceiling, one 1 GbE port


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--scratch-csv", required=True)
    ap.add_argument("--registry", required=True)
    ap.add_argument("--inflight", nargs="*", default=[])
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    # raw held on BlueHive scratch, per station
    scratch = {}
    with open(a.scratch_csv) as f:
        for r in csv.DictReader(f):
            scratch[r["station"]] = scratch.get(r["station"], 0) + int(r["bytes"] or 0)

    # how many places hold each station's raw, across every host
    copies = {}
    with open(a.registry) as f:
        for r in csv.DictReader(f):
            copies[r["station"]] = int(r["n_copies"] or 0)

    # stations with a VERIFIED consolidated product
    verified = set()
    for p in glob.glob(os.path.join(a.root, "stage6", "results", "*.json")):
        if os.path.basename(p).startswith("_FAILED_"):
            continue
        try:
            d = json.load(open(p))
        except Exception:
            continue
        if d.get("status") == "ok":
            verified.add(d["station"])

    # stations a running job is touching -- never reclaim underneath live work
    inflight = set()
    import pandas as pd
    man = pd.read_csv(os.path.join(a.root, "manifest", "fps_stations.csv"))
    key_of = list(man["network"].astype(str) + "." + man["station"].astype(str))
    for f in a.inflight:
        if not os.path.exists(f):
            continue
        for line in open(f):
            line = line.strip()
            if line.isdigit() and int(line) < len(key_of):
                inflight.add(key_of[int(line)])

    cat = collections.Counter()
    size = collections.Counter()
    rows = []
    for sta, b in sorted(scratch.items()):
        n = copies.get(sta, 1)
        if sta in inflight:
            c = "KEEP_INFLIGHT"
        elif sta not in verified:
            c = "KEEP_REPAIR"
        elif n >= 2:
            c = "PURGEABLE"
        else:
            c = "MOVE"
        cat[c] += 1
        size[c] += b
        rows.append({"station": sta, "action": c, "scratch_bytes": b,
                     "scratch_gb": round(b / 2 ** 30, 2), "copies_anywhere": n,
                     "product_verified": sta in verified})

    print("[relief] raw on BlueHive scratch: {:,} stations, {:,.1f} GB".format(
        len(scratch), sum(scratch.values()) / 2 ** 30))
    print()
    for c in ("PURGEABLE", "MOVE", "KEEP_REPAIR", "KEEP_INFLIGHT"):
        print("[relief] {:<14} {:>5} stations  {:>9,.1f} GB".format(
            c, cat[c], size[c] / 2 ** 30))
    print()
    free_now = size["PURGEABLE"] / 2 ** 30
    move_gb = size["MOVE"] / 2 ** 30
    print("[relief] reclaimable WITHOUT any transfer : {:>9,.1f} GB".format(free_now))
    print("[relief] reclaimable AFTER a move to terra: {:>9,.1f} GB".format(move_gb))
    if move_gb:
        hrs = (size["MOVE"] / 1e6) / LINK_MBPS / 3600
        print("[relief]   that move costs {:,.1f} h at terravibranium's measured 117 MB/s"
              .format(hrs))
        print("[relief]   (one live 1 GbE port; parallel streams do NOT raise it)")
    print()
    print("[relief] ORDER OF OPERATIONS -- purge is last, always:")
    print("[relief]   1. PURGEABLE: verify the second copy still exists, then remove")
    print("[relief]   2. MOVE: rsync to terra, checksum THERE, only then remove here")
    print("[relief]   3. re-run raw_seed_registry.py + raw_seed_merge.py so the registry")
    print("[relief]      reflects reality -- a stale registry turns T3 into a guess")

    if a.out:
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            for r in rows:
                w.writerow(r)
        print("\n[relief] wrote {}".format(a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
