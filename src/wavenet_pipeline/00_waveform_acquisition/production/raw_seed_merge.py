#!/usr/bin/env python
"""Merge the per-host raw-SEED inventories into ONE registry and name the copies that
exist in only one place.

WHY THE SINGLE-COPY FLAG IS THE POINT. Re-downloading recovers only ~0.70x of what we
already hold (measured 2026-10-06: daily windows draw throttling and MassDownloader drops
the throttled intervals silently), so a copy on disk is worth MORE than the provider's
copy. A station held in two places can survive losing one. A station held in exactly one
place is irreplaceable, and until this file existed nobody could say which those were --
which is the same thing as not knowing what a purge would destroy.

A "copy" is one (host, root) holding that station. Two roots on the SAME host still count
as two copies here, because they survive an accidental `rm -rf` of one tree, but they do
NOT survive losing the host -- so the summary reports both.

    raw_seed_merge.py --out merged.csv PART.csv [PART.csv ...]
"""
import argparse
import collections
import csv
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--manifest", default=None,
                    help="fps_stations.csv -- report which manifest stations have NO raw")
    ap.add_argument("parts", nargs="+")
    a = ap.parse_args()

    rows = []
    for p in a.parts:
        with open(p) as f:
            for r in csv.DictReader(f):
                r["bytes"] = int(r["bytes"] or 0)
                r["n_files"] = int(r["n_files"] or 0)
                rows.append(r)
    if not rows:
        print("no rows")
        return 1

    by_sta = collections.defaultdict(list)
    for r in rows:
        by_sta[r["station"]].append(r)

    out_rows = []
    for sta, rs in sorted(by_sta.items()):
        hosts = sorted({r["host"] for r in rs})
        roots = sorted({(r["host"], r["root"]) for r in rs})
        out_rows.append({
            "station": sta,
            "n_copies": len(roots),
            "n_hosts": len(hosts),
            "hosts": ";".join(hosts),
            "roots": ";".join("{}:{}".format(h, rt) for h, rt in roots),
            "total_bytes": sum(r["bytes"] for r in rs),
            "total_gb": round(sum(r["bytes"] for r in rs) / 2 ** 30, 4),
            "n_files": sum(r["n_files"] for r in rs),
            "newest_mtime": max(r["newest_mtime"] for r in rs),
            # The two that matter operationally, precomputed so a purge script does not
            # have to re-derive them and get it wrong.
            "single_copy": len(roots) == 1,
            "single_host": len(hosts) == 1,
        })

    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        for r in out_rows:
            w.writerow(r)

    tot = sum(r["total_bytes"] for r in out_rows)
    one_copy = [r for r in out_rows if r["single_copy"]]
    one_host = [r for r in out_rows if r["single_host"]]
    print("[merge] stations          {:>7,}".format(len(out_rows)))
    print("[merge] total raw         {:>7,.1f} GB  ({:,.1f} TB)".format(
        tot / 2 ** 30, tot / 2 ** 40))
    print("[merge] SINGLE COPY       {:>7,}   ({:,.1f} TB) <- irreplaceable, never purge"
          .format(len(one_copy), sum(r["total_bytes"] for r in one_copy) / 2 ** 40))
    print("[merge] single host       {:>7,}   ({:,.1f} TB) <- lost if that host is lost"
          .format(len(one_host), sum(r["total_bytes"] for r in one_host) / 2 ** 40))
    print("[merge] 2+ copies         {:>7,}".format(len(out_rows) - len(one_copy)))

    byhost = collections.Counter()
    bytes_host = collections.Counter()
    for r in rows:
        byhost[(r["host"], r["root"])] += 1
        bytes_host[(r["host"], r["root"])] += r["bytes"]
    print("\n[merge] by root:")
    for (h, rt), n in sorted(byhost.items(), key=lambda x: -bytes_host[x[0]]):
        print("   {:<16} {:<56} {:>6,} sta {:>9,.1f} GB".format(
            h, rt[-56:], n, bytes_host[(h, rt)] / 2 ** 30))

    if a.manifest:
        want = set()
        with open(a.manifest) as f:
            for r in csv.DictReader(f):
                want.add("{}.{}".format(r.get("network"), r.get("station")))
        have = set(by_sta)
        print("\n[merge] manifest stations      {:>6,}".format(len(want)))
        print("[merge]   with raw somewhere    {:>6,}".format(len(want & have)))
        print("[merge]   with NO raw anywhere  {:>6,}  <- re-download is the only route"
              .format(len(want - have)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
