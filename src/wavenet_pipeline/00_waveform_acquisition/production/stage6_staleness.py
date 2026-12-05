#!/usr/bin/env python
"""Which consolidated products no longer reflect their sources, and which stations the
corpus does not cover at all.

WHY THIS EXISTS. `consolidate.py merge` is designed to be continuous: a contribution is
incorporated iff its sha256 is absent, so re-running over unchanged input is a no-op and
re-running after the campaign grows picks up exactly what is new. That makes re-merging
SAFE but nothing makes it HAPPEN -- and a fix that nothing forces to run is not deployed
(PIPELINE_PRINCIPLES 4). Stage 6's build ran 2026-12-04 13:52-15:02 while the packaging
campaign on legacy BlueHive was still writing; 33 shards across 24 stations changed
afterwards and no mechanism existed to notice. This is that mechanism.

CHEAP DETECTOR, EXACT RESOLVER. Hashing 3.15 TB to answer "did anything change" costs
about two hours. Comparing mtimes costs a stat. So this flags a station when any source is
NEWER than its product, and leaves the exact decision to the merge, which hashes that one
station and no-ops if the bytes are in fact identical. False positives are therefore cheap
and false negatives need a source rewritten with an older mtime, which the packager does
not do.

It answers three questions, and a release needs all three to be empty:

  stale     the product predates one of its sources        -> re-merge these
  missing   a worklist station has no product and no       -> these are the real gaps
            recorded exclusion
  uncovered a shard exists that the worklist never knew    -> the corpus grew underneath
            about                                             us; rebuild the worklist

    stage6_staleness.py --root ROOT [--write-list FILE] [--quiet]
"""
import argparse
import json
import os
import sys
import time


def newest_source(spec):
    """(path, mtime) of the most recently written source in a worklist spec."""
    best = (None, 0.0)
    for item in spec.split(","):
        camp, path = item.split(":", 1)
        try:
            m = os.path.getmtime(path)
        except OSError:
            continue
        if m > best[1]:
            best = (path, m)
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--write-list", default=None,
                    help="write the stale stations as a worklist the repair job can take")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    s6 = os.path.join(a.root, "stage6")
    prod_dir = os.path.join(s6, "consolidated")
    res_dir = os.path.join(s6, "results")
    worklist = os.path.join(s6, "worklist.txt")

    stale, missing, lines = [], [], {}
    for line in open(worklist):
        line = line.strip()
        if not line:
            continue
        key, spec = line.split(None, 1)
        lines[key] = line
        prod = os.path.join(prod_dir, key + ".h5")
        res = os.path.join(res_dir, key + ".json")
        src_path, src_m = newest_source(spec)
        if not os.path.exists(prod):
            # No product is legitimate ONLY if a result records why.
            if os.path.exists(res):
                try:
                    r = json.load(open(res))
                except Exception:
                    r = {}
                if r.get("status") == "excluded_no_admissible_channels":
                    continue
            missing.append((key, "no product and no recorded exclusion"))
            continue
        pm = os.path.getmtime(prod)
        if src_m > pm:
            stale.append((key, src_path, src_m, pm))

    # Shards the worklist has never seen. The campaign writes into the same directories
    # Stage 6 reads, so the corpus can grow without the worklist knowing.
    uncovered = []
    for camp, sub in (("v1", "wavenet_ncf_production"),
                      ("v2", "wavenet_ncf_production_v2")):
        d = os.path.join(os.path.dirname(a.root.rstrip("/")), sub, "packaged_h5")
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if not f.endswith(".h5"):
                continue
            k = f[:-3]
            if k not in lines:
                uncovered.append((k, camp))

    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    if not a.quiet:
        print("[staleness] {}  worklist={} products={}".format(
            ts, len(lines), len(os.listdir(prod_dir)) if os.path.isdir(prod_dir) else 0))
        print("[staleness] stale     {:>4}  (source newer than product)".format(len(stale)))
        print("[staleness] missing   {:>4}  (no product, no recorded exclusion)"
              .format(len(missing)))
        print("[staleness] uncovered {:>4}  (shard the worklist never saw)"
              .format(len(uncovered)))
        for k, p, sm, pm in sorted(stale, key=lambda x: -x[2])[:12]:
            print("    stale     {:<12} src {}  product {}".format(
                k, time.strftime("%Y-%m-%d %H:%M", time.localtime(sm)),
                time.strftime("%Y-%m-%d %H:%M", time.localtime(pm))))
        for k, why in missing[:12]:
            print("    missing   {:<12} {}".format(k, why))
        for k, c in uncovered[:12]:
            print("    uncovered {:<12} {}".format(k, c))

    if a.write_list:
        with open(a.write_list, "w") as f:
            for k, _, _, _ in stale:
                f.write(lines[k] + "\n")
            for k, _ in missing:
                if k in lines:
                    f.write(lines[k] + "\n")
        if not a.quiet:
            print("[staleness] wrote {} station(s) to {}".format(
                len(stale) + len([k for k, _ in missing if k in lines]), a.write_list))

    # Non-zero when the corpus is not in a releasable state, so a release script can gate
    # on this directly rather than a human reading the output.
    return 0 if not (stale or missing or uncovered) else 1


if __name__ == "__main__":
    sys.exit(main())
