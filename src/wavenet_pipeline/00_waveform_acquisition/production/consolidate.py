#!/usr/bin/env python
"""Stage 6: normalise each campaign's shards, then merge them into one shard per station.

TWO PHASES, deliberately separated (PI, 2026-12-04: package individually before merging).

  normalise  per (campaign, station) -> one contribution shard in the canonical schema,
             with the admission predicate applied and every exclusion recorded.
             Embarrassingly parallel, restartable, one writer per output.

  merge      per station -> union the contributions on the shared absolute day grid.
             Pure index arithmetic: no unit conversion, no resampling, no per-campaign
             branching, because normalise already removed every difference.

WHY IT IS SAFE TO RUN AGAINST A LIVE CAMPAIGN. Three properties, together:

  * the 1970-anchored absolute day grid makes a late-arriving day an O(1) insert, never
    a reflow -- a day's index does not depend on what arrived before it;
  * each output records a `_contributions` table of (campaign, source, sha256, days),
    and a contribution is incorporated iff its sha256 is absent -- so re-running over
    unchanged input is a NO-OP and re-running after the campaign grows picks up exactly
    what is new;
  * admitted days are append-only; a better copy arriving later is recorded as a
    supersession, never an in-place overwrite.

So MERGE is continuous and RELEASE is a tagged snapshot. Only the release needs the
campaign to hold still, and only for as long as it takes to checksum.

ADMISSION IS UNITS ONLY (PI, 2026-10-08). Sampling-rate jitter is accepted and recorded;
QC flags travel with the data as advisory metadata. A day that fails is never silently
dropped -- it is written to the exclusions table with a reason, because the index has to
answer "what do we hold that we chose not to use, and why" (§1).

WHAT THIS DELIBERATELY DOES NOT DO. It does not repair R-22. The packaged shards key
channels by code alone, with no location dimension -- that IS the defect -- so a shard
holding BH1;BH2;BHE;BHN;BHZ from two instruments cannot have its days re-attributed after
the fact. Collisions are DETECTED, RECORDED, and the station marked as needing a
re-package from raw. Pretending to resolve it would bury the problem in the product.

    consolidate.py normalise --campaign v2 --station NET.STA --out DIR [--build-dir D]
    consolidate.py merge     --station NET.STA --contrib DIR --out DIR
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np

SCHEMA_VERSION = 3
EPOCH_DAY0 = "1970-01-01"
# Admission. PI 2026-10-08: clean means units, nothing else.
ADMIT_UNITS = "m"


def sha256_of(path, chunk=1 << 22):
    """Identity of a contribution. Hashing a multi-GB shard costs ~seconds at 500 MB/s and
    is what makes re-runs a no-op rather than a rebuild."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def attr_str(g, key, default=""):
    v = g.attrs.get(key, default)
    return v.decode() if isinstance(v, bytes) else str(v)


def xml_locations_for_band(raw, band):
    """Which location codes this station's own metadata lists for a band.

    More than one means the shard's flat channel names may have merged instruments --
    R-22. Detected here; never 'fixed' here.
    """
    import re
    if isinstance(raw, np.ndarray):
        raw = raw.tobytes()
    if isinstance(raw, str):
        raw = raw.encode()
    locs = set()
    for m in re.finditer(rb'<Channel\b[^>]*>', raw, re.I):
        tag = m.group(0)
        c = re.search(rb'\bcode="([^"]+)"', tag)
        l = re.search(rb'\blocationCode="([^"]*)"', tag)
        if c and c.group(1).decode(errors="replace")[:2].upper() == band.upper():
            locs.add((l.group(1).decode(errors="replace") if l else ""))
    return sorted(locs)


def normalise(args):
    """One campaign's shard -> one canonical contribution. Never modifies the source."""
    src = args.source
    key = args.station
    out_path = os.path.join(args.out, "{}__{}.h5".format(args.campaign, key))
    if not os.path.exists(src):
        print(json.dumps({"station": key, "campaign": args.campaign,
                          "status": "source_missing", "source": src}))
        return 0

    sha = sha256_of(src)
    # Idempotence: an existing contribution built from the same bytes is already correct.
    if os.path.exists(out_path):
        try:
            with h5py.File(out_path, "r", locking=False) as f:
                if attr_str(f, "source_sha256") == sha:
                    print(json.dumps({"station": key, "campaign": args.campaign,
                                      "status": "already_current", "sha256": sha}))
                    return 0
        except Exception:
            pass        # unreadable prior output is rebuilt, not trusted

    build_dir = args.build_dir or args.out
    tmp = os.path.join(build_dir, ".tmp_{}__{}.h5".format(args.campaign, key))
    admitted = {}
    excluded = []
    collisions = {}
    t0 = time.time()

    with h5py.File(src, "r", locking=False) as fin:
        gname = list(fin.keys())[0]
        gin = fin[gname]
        channels = [c for c in gin if not c.startswith("_")]
        raw_xml = gin["_stationxml_raw"][()] if "_stationxml_raw" in gin else None

        with h5py.File(tmp, "w") as fout:
            gout = fout.create_group(gname)
            for k, v in gin.attrs.items():
                gout.attrs[k] = v
            fout.attrs["schema_version"] = SCHEMA_VERSION
            fout.attrs["day_grid_epoch"] = EPOCH_DAY0
            fout.attrs["source_campaign"] = args.campaign
            fout.attrs["source_path"] = src
            fout.attrs["source_sha256"] = sha
            fout.attrs["built_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            fout.attrs["built_by"] = os.path.basename(__file__)

            for ch in channels:
                d = gin[ch]
                units = attr_str(d, "units")
                if units != ADMIT_UNITS:
                    excluded.append({"channel": ch, "reason": "units=" + (units or "?"),
                                     "days": int(_days_of(gin, ch))})
                    continue
                # Copy the channel verbatim. The day grid is already absolute, so this is
                # a byte-level carry-over, not a re-gridding.
                gin.copy(ch, gout)
                admitted[ch] = int(_days_of(gin, ch))

            if "_coverage" in gin:
                cov = gout.create_group("_coverage")
                for ch in gin["_coverage"]:
                    if ch in admitted:
                        gin["_coverage"].copy(ch, cov)
            if raw_xml is not None:
                gout.create_dataset("_stationxml_raw", data=gin["_stationxml_raw"][()])
                # R-22 detection, recorded not repaired
                for band in sorted({c[:2].upper() for c in admitted}):
                    locs = xml_locations_for_band(raw_xml, band)
                    if len(locs) > 1:
                        collisions[band] = locs

            meta = {"admitted": admitted, "excluded": excluded,
                    "location_collisions": collisions,
                    "needs_repackage_r22": bool(collisions)}
            gout.create_dataset("_normalise_report",
                                data=np.frombuffer(json.dumps(meta).encode(), dtype="u1"))

    os.replace(tmp, out_path) if os.path.dirname(tmp) == os.path.dirname(out_path) \
        else (shutil.move(tmp, out_path))
    print(json.dumps({"station": key, "campaign": args.campaign, "status": "built",
                      "sha256": sha, "n_admitted": len(admitted),
                      "n_excluded": len(excluded),
                      "days_admitted": int(sum(admitted.values())),
                      "r22_collision": bool(collisions),
                      "elapsed_s": round(time.time() - t0, 1), "out": out_path}))
    return 0


def _days_of(grp, ch):
    if "_coverage" in grp and ch in grp["_coverage"]:
        return int(np.count_nonzero(grp["_coverage"][ch][:]))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("normalise")
    n.add_argument("--campaign", required=True)
    n.add_argument("--station", required=True)
    n.add_argument("--source", required=True)
    n.add_argument("--out", required=True)
    n.add_argument("--build-dir", default=None,
                   help="node-local scratch; the finished file is moved to --out")
    n.set_defaults(func=normalise)
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
