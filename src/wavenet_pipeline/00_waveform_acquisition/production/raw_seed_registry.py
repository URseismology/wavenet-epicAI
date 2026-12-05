#!/usr/bin/env python
"""Inventory every copy of raw SEED we hold, so nothing is ever re-downloaded needlessly.

WHY THIS EXISTS. Raw SEED is the input to every repair the project still owes -- R-19's
response fix and R-22's location re-keying both need it, and the 2026-10-06 measurement
showed re-downloading recovers only ~0.70x of what we already hold, because daily windows
draw throttling and MassDownloader drops the throttled intervals silently. So a copy on
disk is worth more than the provider's copy, and losing track of one is equivalent to
losing the data.

The holdings are spread across hosts with no single record: scratch on the BlueHive
clusters, several archive trees on terravibranium, and the Brazil and South America
campaigns which were acquired separately. This produces ONE csv listing every station
directory, where it is, how big it is, and when it was last written.

Deliberately cheap: `find -printf` in a single pass per root, not `du` per station.
Read-only. It never opens a SEED file and never deletes anything.

    raw_seed_registry.py --host <label> --out <csv> ROOT [ROOT...]
"""
import argparse
import csv
import os
import subprocess
import sys
import time


def scan(root):
    """(station_dir, n_files, bytes, newest_mtime) for each immediate child holding files.

    One `find` per root. Station layout varies between campaigns -- some put SEED under
    <STA>/mseed, some directly under <STA> -- so this keys on the directory that actually
    contains files and records its full path rather than assuming a shape.
    """
    out = {}
    try:
        p = subprocess.run(
            ["find", root, "-mindepth", "1", "-type", "f",
             "-printf", "%h\t%s\t%T@\n"],
            capture_output=True, text=True, timeout=7200)
    except Exception as e:
        print("[registry] {}: {}".format(root, e), file=sys.stderr)
        return out
    for line in p.stdout.splitlines():
        try:
            d, size, mt = line.split("\t")
        except ValueError:
            continue
        # fold <STA>/mseed/2011 and <STA>/mseed up to the station directory
        rel = os.path.relpath(d, root)
        sta = rel.split(os.sep)[0] if rel != "." else os.path.basename(root)
        e = out.setdefault(sta, [0, 0, 0.0, d])
        e[0] += 1
        e[1] += int(size)
        e[2] = max(e[2], float(mt))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True, help="label for where this is, e.g. bluehive3")
    ap.add_argument("--out", required=True)
    ap.add_argument("roots", nargs="+")
    a = ap.parse_args()

    rows = []
    for root in a.roots:
        if not os.path.isdir(root):
            print("[registry] absent: {}".format(root), flush=True)
            continue
        t0 = time.time()
        found = scan(root)
        tot_b = sum(v[1] for v in found.values())
        print("[registry] {:<58} {:>6,} stations {:>9,.1f} GB  ({:.0f}s)".format(
            root, len(found), tot_b / 2 ** 30, time.time() - t0), flush=True)
        for sta, (n, b, mt, sample) in sorted(found.items()):
            rows.append({
                "station": sta.replace("_", ".", 1),
                "host": a.host,
                "root": root,
                "path": os.path.join(root, sta),
                "n_files": n,
                "bytes": b,
                "gb": round(b / 2 ** 30, 4),
                "newest_mtime": time.strftime("%Y-%m-%d", time.localtime(mt)) if mt else "",
            })

    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["station", "host", "root", "path", "n_files",
                                          "bytes", "gb", "newest_mtime"])
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print("[registry] wrote {} ({:,} rows, {:,.1f} GB)".format(
        a.out, len(rows), sum(r["bytes"] for r in rows) / 2 ** 30))


if __name__ == "__main__":
    main()
