#!/usr/bin/env python
"""RESEARCH for the NCF pair job index. Measures, decides nothing, writes no job index.

THE QUESTION. The archive will be used for pairwise cross-correlation of stations that
were RECORDING AT THE SAME TIME. Two costs dominate and neither is the correlation
arithmetic: scanning metadata to find out which pairs are even viable, and reading the
same station's waveforms over and over because the iteration order says to.

This answers, from the index alone and WITHOUT OPENING A SINGLE HDF5:

  1. CONCURRENCY. How many stations are recording on a given day, across 1970-2026?
     This sets the natural job unit. If correlation is per-day-then-stack, a DAY is a
     block in which every station is read once and every pair is free.
  2. VIABILITY. Of the ~1.46M possible pairs, how many share enough days to be worth
     scheduling at all?
  3. READ AMPLIFICATION. Pair-major iteration reads each station once per partner.
     Day-major reads it once per active day. Which is cheaper, measured, not assumed.
  4. PROXIMITY and DEGREE -- the two ranking keys the PI named.

METHOD. The pairwise shared-day count for every pair at once is a boolean matrix product:
  C = B @ B.T  where B[s, d] = 1 iff station s holds day d.
With 1,712 stations over ~20,800 days that is a 142 MB float32 matmul -- seconds under
BLAS -- and gives the EXACT shared-day count for all 1,464,616 pairs. No sampling.
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
OUT = "/scratch/tolugboj_lab/wavenet_ncf/run/pair_research"
os.makedirs(OUT, exist_ok=True)
EPOCH = np.datetime64("1970-01-01")


def log(m):
    print("[pair] {}".format(m), flush=True)


t0 = time.time()
st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
st = st[st.present_in_corpus & st.has_vertical].copy()
log("stations with a product AND a vertical day: {:,}".format(len(st)))

# Only VERTICAL days: Z-Z is the correlation that matters first, and a pair with no
# common vertical day is not a job however much horizontal data it holds.
dy = pd.read_parquet(os.path.join(S6, "station_days.parquet"),
                     columns=["station", "slot", "day_index", "admitted"])
dy = dy[(dy.admitted) & (dy.slot == "Z") & (dy.day_index >= 0)]
log("admitted vertical channel-day rows: {:,}".format(len(dy)))

keep = set(st.station)
dy = dy[dy.station.isin(keep)]
sd = dy[["station", "day_index"]].drop_duplicates()
log("unique station-days (vertical): {:,}".format(len(sd)))

stations = np.array(sorted(keep))
sidx = {s: i for i, s in enumerate(stations)}
N = len(stations)
D = int(sd.day_index.max()) + 1
log("matrix {:,} stations x {:,} days".format(N, D))

B = np.zeros((N, D), dtype=np.float32)
B[sd.station.map(sidx).values, sd.day_index.values] = 1.0
log("B built, {:.1f} MB, density {:.4f}".format(B.nbytes / 2 ** 20, B.mean()))

# ---- 1. CONCURRENCY -------------------------------------------------------------------
per_day = B.sum(axis=0)
active_days = np.flatnonzero(per_day > 0)
log("days with ANY station active: {:,}".format(active_days.size))
res = {}
res["concurrency"] = {
    "days_with_any": int(active_days.size),
    "max_stations_on_one_day": int(per_day.max()),
    "mean_active_stations_per_active_day": float(per_day[active_days].mean()),
    "median": float(np.median(per_day[active_days])),
}
for q in (50, 75, 90, 99):
    res["concurrency"]["p{}".format(q)] = float(np.percentile(per_day[active_days], q))

# How concurrency evolves -- the pipeline spans 1970-2026 and the useful era matters.
era = []
for y0 in range(1970, 2030, 5):
    d0 = int((np.datetime64("{}-01-01".format(y0)) - EPOCH) / np.timedelta64(1, "D"))
    d1 = int((np.datetime64("{}-01-01".format(min(y0 + 5, 2027))) - EPOCH)
             / np.timedelta64(1, "D"))
    d1 = min(d1, D)
    if d0 >= D:
        break
    seg = per_day[d0:d1]
    seg_a = seg[seg > 0]
    era.append({"from": y0, "active_days": int((seg > 0).sum()),
                "mean_concurrent": float(seg_a.mean()) if seg_a.size else 0.0,
                "max_concurrent": int(seg.max()) if seg.size else 0,
                "pairs_available": float((seg * (seg - 1) / 2).sum())})
res["by_era"] = era

# ---- 2. SHARED DAYS FOR EVERY PAIR ----------------------------------------------------
log("computing full pairwise shared-day matrix ({:,} pairs)...".format(N * (N - 1) // 2))
t1 = time.time()
C = B @ B.T                       # exact co-occurrence count
log("matmul done in {:.1f}s".format(time.time() - t1))
iu = np.triu_indices(N, k=1)
shared = C[iu].astype(np.int32)
del C
log("pairs total {:,}".format(shared.size))

res["pairs"] = {"total": int(shared.size)}
for thr in (1, 30, 90, 180, 365, 730, 1825):
    res["pairs"]["shared_ge_{}".format(thr)] = int((shared >= thr).sum())

# ---- 3. DISTANCE ----------------------------------------------------------------------
lat = np.radians(st.set_index("station").loc[stations, "latitude"].values.astype(float))
lon = np.radians(st.set_index("station").loc[stations, "longitude"].values.astype(float))
i, j = iu
dlat = lat[i] - lat[j]
dlon = lon[i] - lon[j]
a = np.sin(dlat / 2) ** 2 + np.cos(lat[i]) * np.cos(lat[j]) * np.sin(dlon / 2) ** 2
dist_km = 6371.0 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))
log("distances computed")

viable = shared >= 90           # a working floor to describe the population
res["viable_90d"] = {
    "n": int(viable.sum()),
    "median_km": float(np.median(dist_km[viable])) if viable.any() else 0.0,
    "median_shared_days": float(np.median(shared[viable])) if viable.any() else 0.0,
}
for lo, hi in ((0, 100), (100, 500), (500, 1000), (1000, 3000), (3000, 10000),
               (10000, 20100)):
    m = viable & (dist_km >= lo) & (dist_km < hi)
    res["viable_90d"]["km_{}_{}".format(lo, hi)] = int(m.sum())

# ---- 4. DEGREE: "number of other connections" -----------------------------------------
deg = np.zeros(N, dtype=np.int64)
np.add.at(deg, i[viable], 1)
np.add.at(deg, j[viable], 1)
res["degree"] = {"mean": float(deg.mean()), "median": float(np.median(deg)),
                 "max": int(deg.max()), "zero": int((deg == 0).sum())}
top = np.argsort(-deg)[:15]
res["top_hubs"] = [{"station": stations[k], "degree": int(deg[k]),
                    "days_Z": int(st.set_index("station").loc[stations[k], "days_Z"])}
                   for k in top]

# ---- 5. READ AMPLIFICATION: the actual scheduling question ----------------------------
# Bytes per vertical day, per station, from the index (product bytes spread over its days).
sti = st.set_index("station").loc[stations]
bytes_per_day = (sti.product_bytes.values.astype(float)
                 / np.maximum(sti.channel_days.values.astype(float), 1))
days_z = sti.days_Z.values.astype(float)
station_bytes_z = bytes_per_day * days_z

# PAIR-MAJOR: every viable pair reads BOTH stations' shared days.
pair_major_bytes = float((bytes_per_day[i[viable]] + bytes_per_day[j[viable]])
                         * shared[viable]).__float__() if viable.any() else 0.0
pair_major_bytes = float(np.sum((bytes_per_day[i[viable]] + bytes_per_day[j[viable]])
                                * shared[viable]))
# DAY-MAJOR: each station-day is read ONCE, and every pair active that day is free.
day_major_bytes = float(np.sum(station_bytes_z))
res["io"] = {
    "pair_major_bytes": pair_major_bytes,
    "day_major_bytes": day_major_bytes,
    "amplification_x": pair_major_bytes / max(day_major_bytes, 1),
    "corpus_vertical_bytes": day_major_bytes,
}

res["elapsed_s"] = round(time.time() - t0, 1)
with open(os.path.join(OUT, "pair_research.json"), "w") as f:
    json.dump(res, f, indent=2, sort_keys=True, default=str)

# A sample of the top-ranked pairs, to show what an index row would look like.
score = np.where(viable, shared.astype(float) / np.maximum(dist_km, 1.0), 0.0)
best = np.argsort(-score)[:20]
sample = pd.DataFrame({
    "sta_a": stations[i[best]], "sta_b": stations[j[best]],
    "shared_days": shared[best], "dist_km": np.round(dist_km[best], 1),
    "deg_a": deg[i[best]], "deg_b": deg[j[best]]})
sample.to_csv(os.path.join(OUT, "top_pairs_sample.csv"), index=False)

print(json.dumps(res, indent=2, sort_keys=True, default=str))
print("\nsample of highest shared-days-per-km pairs:")
print(sample.to_string(index=False))
