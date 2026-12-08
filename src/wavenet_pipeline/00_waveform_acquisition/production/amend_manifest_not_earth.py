#!/usr/bin/env python
"""Remove the non-terrestrial stations from the LOCKED MANIFEST. PI-approved, 2026-12-08.

WHAT THIS CHANGES AND WHY IT NEEDED APPROVAL. Stage 0's 2,000-station farthest-point
selection is FIXED by PI instruction -- later stages may relax pair distance or duration,
never the station set. So editing the manifest is not a maintenance action; it is the same
operation the Mars deletion performed on 2026-09-30, and it needs the same explicit
approval. It has it: "make manifest and corpus agree" (PI, 2026-12-08).

THE DISAGREEMENT BEING CLOSED. The index has excluded the Apollo stations since
2026-12-07 -- the three delivered ones are `status = retired_not_earth`, dropped from every
corpus total and from the pair table. The MANIFEST still listed all five, including XA.S11
and XA.S15 which were never delivered at all. So the two documents disagreed about five
rows and nothing in either said why, which is precisely the condition that makes the next
person re-derive the whole question from scratch.

  manifest  1,999 -> 1,994        five removed
  corpus    1,709 products        unchanged by this; nothing is deleted anywhere

WHY THE PRODUCTS DO NOT VANISH FROM THE INDEX, which is the thing to get right. The index
covers the UNION of the manifest, the worklist, the retired register and the census
(`stage6_index.do_part`), so the three held lunar shards keep an index row through the
worklist and S11/S15 keep one through the census. They simply become rows with
`in_fps_manifest = False`. That matters mechanically, not just tidily: a shard on atos with
no index row shows up as permanent drift on every future `stage6_ship.py plan`, which is
the exact reason `present_in_corpus` was left TRUE for them on 2026-12-07.

ONE DEFINITION, IMPORTED (clause T5). The test is `not_earth.is_not_earth`, the same module
`stage6_index.py` and `stage7_effective.py` call. The Mars fix failed to catch the Moon
precisely because it was a hardcoded two-tuple in one audit script's local scope; writing a
second list here would repeat that exact mistake in the exact place it was discovered.

THE SUPERSEDED MANIFEST IS KEPT, NOT OVERWRITTEN (principle C). A locked baseline that
cannot be recovered is not a baseline. Every amended file is copied to
`<name>.pre_not_earth_<date>` first, and the deletions are recorded in a changes CSV using
the SAME schema as the Mars deletion -- `action,rank,old,new,band,dist_deg,note` -- so the
two amendments read as one history rather than as two conventions.

    amend_manifest_not_earth.py --manifest A.csv [--manifest B.csv] --changes OUT.csv
    amend_manifest_not_earth.py ... --apply        # dry-run otherwise
"""
import argparse
import csv
import os
import shutil
import sys
import time

from not_earth import is_not_earth, self_test

CHANGE_COLS = ["action", "rank", "old", "new", "band", "dist_deg", "note"]


def scan(path):
    """(rows, fieldnames, [(row, site)]) -- which rows of this manifest are off-world."""
    with open(path) as f:
        rd = csv.DictReader(f)
        fields = rd.fieldnames
        rows = list(rd)
    hits = []
    for r in rows:
        site = is_not_earth(r.get("lat"), r.get("lon"))
        if site:
            hits.append((r, site))
    return rows, fields, hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", action="append", required=True,
                    help="may be given more than once; every copy must be amended (T5)")
    ap.add_argument("--changes", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    # The checker guards an irreversible edit to a locked baseline, so it is validated
    # before it is used, not trusted because it is imported (clause T4 / rule 14).
    self_test()
    print("not_earth self_test OK")

    stamp = time.strftime("%Y%m%d")
    all_changes = []
    rc = 0
    for path in a.manifest:
        if not os.path.exists(path):
            print("MISSING: {}".format(path), file=sys.stderr)
            rc = 1
            continue
        rows, fields, hits = scan(path)
        print("\n{}\n  {:,} rows, {} off-world".format(path, len(rows), len(hits)))
        for r, site in hits:
            print("    rank {:>5}  {}.{}  {:>10} {:>11}   {}".format(
                r.get("rank", "?"), r["network"], r["station"], r["lat"], r["lon"], site))
            all_changes.append({
                "action": "DELETED", "rank": r.get("rank", ""),
                "old": "{}.{}".format(r["network"], r["station"]),
                "new": "", "band": "", "dist_deg": "",
                "note": site + " (PI 2026-12-08: make manifest and corpus agree)"})
        if not hits:
            print("  nothing to do")
            continue
        keep = [r for r in rows if not is_not_earth(r.get("lat"), r.get("lon"))]
        print("  {:,} -> {:,}".format(len(rows), len(keep)))
        if not a.apply:
            print("  DRY RUN -- not written")
            continue
        bak = "{}.pre_not_earth_{}".format(path, stamp)
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
            print("  superseded copy kept at {}".format(bak))
        tmp = path + ".tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(keep)
        os.replace(tmp, path)
        print("  WROTE {:,} rows".format(len(keep)))

        # Read it back and re-run the test on the artifact, not on the list we intended
        # to write (principle A).
        _, _, again = scan(path)
        if again:
            print("  *** STILL off-world after the rewrite: {}".format(
                [r["station"] for r, _ in again]), file=sys.stderr)
            rc = 1
        else:
            print("  verified: 0 off-world rows remain")

    if all_changes and a.apply:
        new = not os.path.exists(a.changes)
        with open(a.changes, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=CHANGE_COLS)
            if new:
                w.writeheader()
            # One row per deletion, de-duplicated across manifest copies.
            seen = set()
            for c in all_changes:
                if c["old"] in seen:
                    continue
                seen.add(c["old"])
                w.writerow(c)
        print("\nrecorded {} deletion(s) in {}".format(
            len({c["old"] for c in all_changes}), a.changes))
    return rc


if __name__ == "__main__":
    sys.exit(main())
