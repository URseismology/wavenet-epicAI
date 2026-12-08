"""XA.S14 and XA.S16: are these Earth stations at all?

Four independent facts in the index, none of which was put there by me:
  rate 53/56 Hz exactly   = 6.625 Hz / 7.  6.625 sps is the Apollo PSE long-period rate.
  date_first              1971-02-05 and 1972-04-21
  lat/lon                 (-3.644, -17.478) and (-8.976, 15.496)
  date_last               1977

Apollo 14 landed 1971-02-05 and its ALSEP sat at 3.6445 S, 17.4777 W.
Apollo 16 landed 1972-04-21 and its ALSEP sat at 8.9759 S, 15.4986 E.
ALSEP was commanded off on 1977-09-30.

If those line up, these are LUNAR seismometers and no amount of resampling makes them
correlate with a station on Earth. Check the whole XA network and the manifest too.
"""
import numpy as np
import pandas as pd

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
O = "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_fill"
st = pd.read_parquet(S6 + "/stations.parquet")

APOLLO = {  # mission: (landing date, ALSEP lat, ALSEP lon)
    "S11": ("1969-07-20", 0.6740, 23.4730),
    "S12": ("1969-11-19", -3.0094, -23.4246),
    "S14": ("1971-02-05", -3.6445, -17.4777),
    "S15": ("1971-07-30", 26.1322, 3.6339),
    "S16": ("1972-04-21", -8.9759, 15.4986),
    "S17": ("1972-12-11", 20.1908, 30.7717),
}

xa = st[st.network == "XA"]
print("XA network rows in the index: {}".format(len(xa)))
cols = ["station", "status", "present_in_corpus", "latitude", "longitude",
        "date_first", "date_last", "days_Z", "days_3c"]
print(xa[cols].to_string(index=False))

print("\nCHECK AGAINST THE APOLLO ALSEP DEPLOYMENTS")
print("{:<10} {:>12} {:>12} {:>10} {:>10} {:>9} {:>9} {:>7}".format(
    "station", "index_first", "landing", "idx_lat", "ALSEP_lat", "idx_lon",
    "ALSEP_lon", "match"))
hits = []
for _, r in xa.iterrows():
    sta = r.sta
    if sta not in APOLLO:
        continue
    land, alat, alon = APOLLO[sta]
    dlat = abs(float(r.latitude) - alat)
    dlon = abs(float(r.longitude) - alon)
    ok = (str(r.date_first)[:10] == land) and dlat < 0.01 and dlon < 0.01
    hits.append((r.station, ok, dlat, dlon))
    print("{:<10} {:>12} {:>12} {:>10.4f} {:>10.4f} {:>9.4f} {:>9.4f} {:>7}".format(
        r.station, str(r.date_first)[:10], land, float(r.latitude), alat,
        float(r.longitude), alon, "YES" if ok else "no"))

print("\nexact matches on BOTH landing date AND ALSEP coordinates: {} of {}".format(
    sum(1 for _, ok, _, _ in hits if ok), len(hits)))

# What do they cost if they stay, and what do they cost if they go?
pr = pd.read_parquet(O + "/pairs_effective.parquet",
                     columns=["sta_a", "sta_b", "shared_days_Z", "dist_km"])
lunar = [h[0] for h in hits if h[1]]
m = pr.sta_a.isin(lunar) | pr.sta_b.isin(lunar)
print("\nIF THESE ARE LUNAR, THE CORPUS CURRENTLY CONTAINS:")
print("  lunar stations held as products   : {}".format(
    int(st[st.station.isin(lunar)].present_in_corpus.sum())))
print("  their vertical days               : {:,}".format(
    int(st[st.station.isin(lunar)].days_Z.sum())))
print("  SPURIOUS pairs (lunar x anything) : {:,}".format(int(m.sum())))
print("  spurious shared days              : {:,}".format(int(pr.shared_days_Z[m].sum())))
print("  'great-circle distances' assigned : median {:,.0f} km, max {:,.0f} km".format(
    float(pr.dist_km[m].median()), float(pr.dist_km[m].max())))
print("\n  (those distances are Earth-surface distances computed from selenographic")
print("   coordinates read as terrestrial ones -- they are not a distance between")
print("   anything. Every one of these pairs is a job the index would have scheduled.)")
