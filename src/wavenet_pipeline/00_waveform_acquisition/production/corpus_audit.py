#!/usr/bin/env python
"""Read-only inventory + completeness audit of every packaged shard, across all campaigns.

TWO JOBS IN ONE PASS, because they need the same traversal:

 1. COMPLETENESS. For each station, compare the channels we actually packaged against the
    channels its OWN StationXML (stored in the shard as `_stationxml_raw`) says existed.
    This answers the question gating Stage 6: is the corpus short of channels it should
    have? It needs no provider traffic and no re-download -- the evidence is already inside
    the shards.

 2. INVENTORY. The per-shard facts Stage 6's merge needs anyway: campaign, channels, units,
    patch_level, day count and span from `_coverage`, bytes. This IS the precursor of the
    master index, so the audit is not throwaway work.

STRICTLY READ-ONLY. Opens every file with mode 'r' and locking=False so it can never block
a live writer, and writes only its own CSV in the output directory given.

NEVER SLICES A CHANNEL DATASET. One channel can exceed a billion samples; this reads only
attrs, shapes, and `_coverage` bitmaps.
"""
import csv
import glob
import os
import re
import sys
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np

# What the acquisition actually asks the provider for. Both CHANNELS and CHANNEL_PRIORITIES
# are this same list, so a channel outside it was never requested and its absence from a
# shard is BY DESIGN, not a defect. Judging completeness against everything a station ever
# recorded would manufacture findings (PIPELINE_PRINCIPLES §14).
WANTED_BANDS = ("LH", "MH", "BH", "SH", "HH", "EH")

CAMPAIGNS = [
    ("v1",    "/scratch/tolugboj_lab/wavenet_ncf_production/packaged_h5"),
    ("v2",    "/scratch/tolugboj_lab/wavenet_ncf_production_v2/packaged_h5"),
    ("samer", "/RAID6/lab_archive/packaged_v2"),          # mirrored copy if present locally
]

CHAN_RE = re.compile(rb'<Channel[^>]*\bcode="([^"]+)"', re.I)
LOC_RE = re.compile(rb'<Channel[^>]*\blocationCode="([^"]*)"', re.I)


def xml_channels(grp):
    """Channel codes this station's own metadata declares. Regex, not obspy: we need codes
    only, and parsing thousands of full inventories costs minutes for nothing."""
    if "_stationxml_raw" not in grp:
        return None
    try:
        raw = grp["_stationxml_raw"][()]
        if isinstance(raw, np.ndarray):
            raw = raw.tobytes()
        if isinstance(raw, str):
            raw = raw.encode()
        return sorted({c.decode(errors="replace") for c in CHAN_RE.findall(raw)})
    except Exception:
        return None


def main():
    out_dir = sys.argv[1]
    rows = []
    for camp, root in CAMPAIGNS:
        if not os.path.isdir(root):
            print("[audit] skip {} -- not present here ({})".format(camp, root), flush=True)
            continue
        shards = sorted(glob.glob(os.path.join(root, "*.h5")))
        print("[audit] {}: {:,} shards".format(camp, len(shards)), flush=True)
        for i, p in enumerate(shards):
            if "_quarantine" in p:
                continue
            key = os.path.basename(p)[:-3]
            r = {"campaign": camp, "station": key, "path": p,
                 "bytes": os.path.getsize(p) if os.path.exists(p) else 0}
            try:
                with h5py.File(p, "r", locking=False) as f:
                    g = f[list(f.keys())[0]]
                    ch = sorted(c for c in g if not c.startswith("_"))
                    r["channels"] = ";".join(ch)
                    r["n_channels"] = len(ch)
                    r["patch_level"] = int(g.attrs.get("patch_level", 0))
                    r["latitude"] = float(g.attrs.get("latitude", np.nan))
                    r["longitude"] = float(g.attrs.get("longitude", np.nan))
                    units = set()
                    for c in ch:
                        u = g[c].attrs.get("units", b"")
                        units.add(u.decode() if isinstance(u, bytes) else str(u))
                    r["units"] = ";".join(sorted(units))
                    # days from the coverage bitmap -- cheap, and the only honest day count
                    nday = 0
                    first = last = -1
                    if "_coverage" in g:
                        for c in g["_coverage"]:
                            v = g["_coverage"][c][:]
                            nz = np.nonzero(v)[0]
                            nday = max(nday, int(nz.size))
                            if nz.size:
                                first = int(nz[0]) if first < 0 else min(first, int(nz[0]))
                                last = max(last, int(nz[-1]))
                    r["days"] = nday
                    r["day_first"] = first
                    r["day_last"] = last
                    xc = xml_channels(g)
                    if xc is None:
                        r["xml_channels"] = ""
                        r["missing_wanted"] = "UNKNOWN_NO_XML"
                    else:
                        r["xml_channels"] = ";".join(xc)
                        # Only bands we actually request count as "should have had".
                        want = {c for c in xc if c[:2].upper() in WANTED_BANDS}
                        got_bands = {c[:2].upper() for c in ch}
                        # our rule keeps ONE band per station, so completeness means:
                        # did we keep a band, and all of that band's components?
                        if not ch:
                            r["missing_wanted"] = "NOTHING_PACKAGED" if want else "NONE_AVAILABLE"
                        else:
                            kept = {c for c in want if c[:2].upper() in got_bands}
                            r["missing_wanted"] = ";".join(sorted(kept - set(ch))) or ""
                    r["error"] = ""
            except Exception as e:
                r["error"] = "{}: {}".format(type(e).__name__, str(e)[:80])
            rows.append(r)
            if (i + 1) % 250 == 0:
                print("[audit]   {} {:,}/{:,}".format(camp, i + 1, len(shards)), flush=True)

    cols = ["campaign", "station", "n_channels", "channels", "units", "patch_level",
            "days", "day_first", "day_last", "bytes", "latitude", "longitude",
            "xml_channels", "missing_wanted", "error", "path"]
    op = os.path.join(out_dir, "corpus_inventory.csv")
    with open(op + ".tmp", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    os.replace(op + ".tmp", op)

    print("\n[audit] wrote {} ({:,} rows)".format(op, len(rows)))
    bad = [r for r in rows if r.get("error")]
    nox = [r for r in rows if r.get("missing_wanted") == "UNKNOWN_NO_XML"]
    nothing = [r for r in rows if r.get("missing_wanted") == "NOTHING_PACKAGED"]
    miss = [r for r in rows if r.get("missing_wanted") not in
            ("", "UNKNOWN_NO_XML", "NOTHING_PACKAGED", "NONE_AVAILABLE", None)]
    notm = [r for r in rows if r.get("units") not in ("m", "", None)]
    print("  unreadable shards            : {:,}".format(len(bad)))
    print("  no StationXML in shard       : {:,}".format(len(nox)))
    print("  packaged NOTHING but XML has wanted channels: {:,}".format(len(nothing)))
    print("  kept a band but MISSING components of it   : {:,}".format(len(miss)))
    print("  units not 'm'                : {:,}".format(len(notm)))
    for r in miss[:10]:
        print("     {:<6} {:<14} got[{}] missing[{}]".format(
            r["campaign"], r["station"], r["channels"], r["missing_wanted"]))


if __name__ == "__main__":
    main()
