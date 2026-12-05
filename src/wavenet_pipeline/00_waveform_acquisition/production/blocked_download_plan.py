#!/usr/bin/env python
"""Of the stations no local compute can fix (R-29), which are actually DOWNLOADABLE, and
what would the download cost?

The census says 241 stations have a defect and no raw anywhere, so re-download is the only
route. "Only route" is not the same as "a route" -- a station is downloadable only if some
provider will actually serve it, and this project has a documented population that
discovery routes while the download returns zero bytes (D-6, 85 stations). Asserting the
241 are recoverable without checking would be exactly the kind of claim rule 1 exists to
stop: silence is not success, and neither is a plan.

So each blocked station is classified against the federated discovery manifest:

  ROUTABLE          discovery resolved a dataselect endpoint and >0 channel-epochs in a
                    band we want -- a real download target
  NO_WANTED_BAND    the station exists but carries no band this pipeline uses
  NOT_ROUTED        discovery found no endpoint, or recorded an error
  ABSENT            not in the discovery manifest at all
  KNOWN_ZERO_BYTE   discovery routes it but a previous download returned 0 bytes (D-6)

Cost is projected from the measured compliant rate, not guessed: at %5 concurrency with
WAVENET_DOWNLOAD_THREADS=1 the campaign sustained ~26 station-days per minute per station
with zero throttling (PROVIDER_LIMITS.md). Five concurrent streams is the EarthScope cap
and must not be raised, nor split across clusters to evade it.

    blocked_download_plan.py --census census.csv --discovery discovery.csv --root ROOT
"""
import argparse
import collections
import csv
import glob
import json
import os
import sys

DAYS_PER_MIN_PER_STATION = 26.0
CONCURRENCY = 5
WANTED_BANDS = ("BH", "HH", "LH", "MH", "EH", "SH")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--census", required=True)
    ap.add_argument("--discovery", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    blocked = {}
    with open(a.census) as f:
        for r in csv.DictReader(f):
            if r["route"].startswith("BLOCKED"):
                blocked[r["station"]] = r

    disc = {}
    with open(a.discovery) as f:
        for r in csv.DictReader(f):
            disc[r["key"]] = r

    # D-6: discovery routes it, the download acquired nothing. Already tried, already failed.
    zero = set()
    for p in glob.glob(os.path.join(a.root, "results", "*.json")):
        try:
            d = json.load(open(p))
        except Exception:
            continue
        if d.get("download_ok") is False and (d.get("download_bytes") or 0) == 0:
            zero.add("{}.{}".format(d.get("network"), d.get("station")))

    rows, cls = [], collections.Counter()
    tot_epochs = tot_years = 0
    for k, c in sorted(blocked.items()):
        d = disc.get(k)
        if d is None:
            verdict, note = "ABSENT", "not in the discovery manifest"
        elif k in zero:
            verdict, note = "KNOWN_ZERO_BYTE", "routed, but a download returned 0 bytes (D-6)"
        elif (d.get("status") or "").upper() == "NO_WANTED_BAND":
            verdict, note = "NO_WANTED_BAND", "channels: " + (d.get("channels") or "")[:40]
        elif d.get("dataselect_url") and int(d.get("n_channel_epochs") or 0) > 0:
            verdict, note = "ROUTABLE", d.get("dataselect_url", "")[:46]
        else:
            verdict, note = "NOT_ROUTED", (d.get("error") or d.get("status") or "")[:46]
        yr0, yr1 = d.get("year_min") if d else "", d.get("year_max") if d else ""
        try:
            years = max(int(yr1) - int(yr0) + 1, 1)
        except Exception:
            years = 0
        if verdict == "ROUTABLE":
            tot_epochs += int(d.get("n_channel_epochs") or 0)
            tot_years += years
        cls[verdict] += 1
        rows.append({"station": k, "verdict": verdict, "why_blocked": c["defects"][:48],
                     "n_channel_epochs": (d or {}).get("n_channel_epochs", ""),
                     "year_min": yr0, "year_max": yr1, "years": years, "note": note})

    print("[plan] blocked stations (R-29)            {:>5}".format(len(blocked)))
    for v, n in cls.most_common():
        print("[plan]   {:<22} {:>5}".format(v, n))

    routable = [r for r in rows if r["verdict"] == "ROUTABLE"]
    if routable:
        est_days = sum(r["years"] for r in routable) * 365.0
        mins = est_days / DAYS_PER_MIN_PER_STATION / CONCURRENCY
        print()
        print("[plan] ROUTABLE download projection, at the COMPLIANT rate only:")
        print("[plan]   stations                {:>8}".format(len(routable)))
        print("[plan]   channel-epochs          {:>8}".format(tot_epochs))
        print("[plan]   nominal station-years   {:>8}".format(sum(r["years"] for r in routable)))
        print("[plan]   upper-bound station-days{:>8,.0f}  (full spans, no gaps assumed)"
              .format(est_days))
        print("[plan]   at 26 d/min/station x{} {:>8,.0f} min = {:,.1f} h = {:,.1f} days"
              .format(CONCURRENCY, mins, mins / 60, mins / 1440))
        print("[plan]   NOTE: upper bound. Real coverage is sparser than the full span, so")
        print("[plan]         treat this as the ceiling, not the estimate.")

    if a.out:
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            for r in rows:
                w.writerow(r)
        print("\n[plan] wrote {}".format(a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
