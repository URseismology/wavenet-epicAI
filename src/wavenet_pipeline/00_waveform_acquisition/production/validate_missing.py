#!/usr/bin/env python
"""Validate the "526 shards missing components" finding before anyone believes it.

The first audit compared bare channel CODES from each shard's StationXML against the codes
packaged. That check has three known ways to be wrong, and this project has already been
burned by all three:

  EPOCH     StationXML lists every channel the station EVER had. A BHZ that ran 1990-1995
            is not missing from a shard covering 2010-2020.
  LOCATION  components can sit at different location codes (00 vs 10). Comparing bare codes
            conflates them -- and that conflation is R-22 itself.
  NAMING    horizontals appear as N/E or as 1/2. "Missing BH2" when BHN was packaged is a
            naming difference, not a gap. This exact mistake produced a false 86.71% vs
            81.41% completeness split earlier in this project.

So: classify every flagged station instead of counting it. And run UNFLAGGED controls
through the same path -- a validator that cannot produce a clean result on a known-good
station is not measuring anything (§14).

Read-only. Attrs, _coverage and _stationxml_raw only; never slices a channel dataset.
"""
import csv
import glob
import io
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd
from obspy import UTCDateTime, read_inventory

INV = sys.argv[1]
OUT = sys.argv[2]
N_FLAGGED = int(sys.argv[3]) if len(sys.argv) > 3 else 60
N_CONTROL = int(sys.argv[4]) if len(sys.argv) > 4 else 30

EPOCH0 = UTCDateTime("1970-01-01")


def slot(ch):
    """Component slot, naming-agnostic: Z, or one of the two horizontals."""
    c = ch[-1].upper()
    if c == "Z":
        return "Z"
    if c in ("N", "1"):
        return "H1"
    if c in ("E", "2"):
        return "H2"
    return c


def packaged_day_range(g):
    lo, hi = None, None
    if "_coverage" in g:
        for c in g["_coverage"]:
            nz = np.nonzero(g["_coverage"][c][:])[0]
            if nz.size:
                lo = int(nz[0]) if lo is None else min(lo, int(nz[0]))
                hi = int(nz[-1]) if hi is None else max(hi, int(nz[-1]))
    return lo, hi


def main():
    d = pd.read_csv(INV)
    flagged = d[~d.missing_wanted.isin(
        ["", "UNKNOWN_NO_XML", "NOTHING_PACKAGED", "NONE_AVAILABLE"])
        & d.missing_wanted.notna()]
    control = d[d.missing_wanted.fillna("") == ""]
    sample = pd.concat([flagged.head(N_FLAGGED).assign(_grp="flagged"),
                        control.head(N_CONTROL).assign(_grp="control")])
    print("[validate] {} flagged + {} control".format(
        (sample._grp == "flagged").sum(), (sample._grp == "control").sum()), flush=True)

    rows = []
    for _, r in sample.iterrows():
        out = {"campaign": r.campaign, "station": r.station, "grp": r._grp,
               "packaged": r.channels, "first_claim": r.missing_wanted, "verdict": "", "note": ""}
        try:
            with h5py.File(r.path, "r", locking=False) as f:
                g = f[list(f.keys())[0]]
                got = [c for c in g if not c.startswith("_")]
                lo, hi = packaged_day_range(g)
                raw = g["_stationxml_raw"][()]
                if isinstance(raw, np.ndarray):
                    raw = raw.tobytes()
                if isinstance(raw, str):
                    raw = raw.encode()
                inv = read_inventory(io.BytesIO(raw))
        except Exception as e:
            out["verdict"] = "UNREADABLE"
            out["note"] = "{}: {}".format(type(e).__name__, str(e)[:60])
            rows.append(out)
            continue

        if lo is None:
            out["verdict"] = "NO_DAYS"
            rows.append(out)
            continue
        t0, t1 = EPOCH0 + lo * 86400, EPOCH0 + (hi + 1) * 86400
        out["packaged_window"] = "{}..{}".format(str(t0)[:10], str(t1)[:10])

        # what the packaged data actually is: which (location, band) slots we kept
        got_lb = {(c[:2].upper()) for c in got}
        got_slots = {slot(c) for c in got}

        # channels whose EPOCH overlaps the window we packaged
        live = []
        for net in inv:
            for sta in net:
                for cha in sta:
                    s = cha.start_date or EPOCH0
                    e = cha.end_date or UTCDateTime("2599-12-31")
                    if e > t0 and s < t1:
                        live.append((cha.location_code or "", cha.code))
        live_same_band = [(l, c) for (l, c) in live if c[:2].upper() in got_lb]
        live_slots = {slot(c) for (l, c) in live_same_band}

        truly_missing = sorted(live_slots - got_slots)
        if not live_same_band:
            out["verdict"] = "EPOCH"
            out["note"] = "no channel of the kept band was live in the packaged window"
        elif not truly_missing:
            # resolve WHY the first audit flagged it
            locs = {l for (l, c) in live_same_band}
            names = {c[-1].upper() for (l, c) in live_same_band}
            got_names = {c[-1].upper() for c in got}
            if names != got_names:
                out["verdict"] = "NAMING"
                out["note"] = "xml has {} / packaged has {}".format(
                    ",".join(sorted(names)), ",".join(sorted(got_names)))
            elif len(locs) > 1:
                out["verdict"] = "LOCATION"
                out["note"] = "components split across locations {}".format(
                    ",".join(sorted(x or "''" for x in locs)))
            else:
                out["verdict"] = "EPOCH"
                out["note"] = "all slots present once epochs are honoured"
        else:
            out["verdict"] = "TRUE_MISSING"
            out["note"] = "slots absent in window: " + ",".join(truly_missing)
        rows.append(out)

    cols = ["campaign", "station", "grp", "verdict", "packaged", "first_claim",
            "packaged_window", "note"]
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)

    df = pd.DataFrame(rows)
    print("\n=== FLAGGED stations, what the claim really was ===")
    print(df[df.grp == "flagged"].verdict.value_counts().to_string())
    print("\n=== CONTROL stations (must be clean, else the validator is broken) ===")
    print(df[df.grp == "control"].verdict.value_counts().to_string())
    print("\n=== examples ===")
    for v in ["TRUE_MISSING", "NAMING", "LOCATION", "EPOCH"]:
        s = df[(df.grp == "flagged") & (df.verdict == v)].head(3)
        for _, x in s.iterrows():
            print("  {:<13} {:<14} got[{}] -> {}".format(
                v, x.station, x.packaged, x.note))
    print("\nwrote " + OUT)


if __name__ == "__main__":
    main()
