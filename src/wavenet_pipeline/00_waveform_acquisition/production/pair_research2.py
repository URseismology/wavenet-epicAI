#!/usr/bin/env python
"""Follow-up research, answering the PI's four points (2026-12-07).

  1. STACK-AND-SAVE PER PAIR under day-major iteration -- what does it actually cost, and
     can a day-partitioned run avoid a global merge?
  2. A 7-DAY FLOOR instead of 90, if the new correlation algorithm allows it.
  3. 4 WINDOWS PER DAY rather than one.
  4. Z-ONLY as a proxy: how wrong is it, i.e. how many days have a vertical but NOT all
     three components?

Measures only. Writes no job index.
"""
import json
import os
import time

import numpy as np
import pandas as pd

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
OUT = "/scratch/tolugboj_lab/wavenet_ncf/run/pair_research"
os.makedirs(OUT, exist_ok=True)

# Correlation output geometry. 4 windows/day => 6 h windows; a +/-3000 s lag is ~14% of a
# window, comfortably inside the range where the stationary-phase argument holds.
MAXLAG_S = 3000
SPS = 1.0
STACK_SAMPLES = int(2 * MAXLAG_S * SPS + 1)
STACK_BYTES = STACK_SAMPLES * 4          # float32
WINDOWS_PER_DAY = 4


def log(m):
    print("[pair2] {}".format(m), flush=True)


t0 = time.time()
st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
st = st[st.present_in_corpus].copy()
dy = pd.read_parquet(os.path.join(S6, "station_days.parquet"),
                     columns=["station", "slot", "day_index", "admitted"])
dy = dy[(dy.admitted) & (dy.day_index >= 0) & dy.station.isin(set(st.station))]

res = {"stack_geometry": {"maxlag_s": MAXLAG_S, "samples": STACK_SAMPLES,
                          "bytes_per_pair_stack": STACK_BYTES,
                          "windows_per_day": WINDOWS_PER_DAY}}

# ---- build presence matrices for Z and for 3-COMPONENT -------------------------------
def matrix(sub):
    sd = sub[["station", "day_index"]].drop_duplicates()
    stations = np.array(sorted(sd.station.unique()))
    sidx = {s: i for i, s in enumerate(stations)}
    D = int(dy.day_index.max()) + 1
    B = np.zeros((len(stations), D), dtype=np.float32)
    B[sd.station.map(sidx).values, sd.day_index.values] = 1.0
    return stations, B

zs, BZ = matrix(dy[dy.slot == "Z"])
log("Z matrix {} x {}".format(*BZ.shape))

# 3-component = a day where Z AND H1 AND H2 are all admitted for that station
piv = (dy[dy.slot.isin(["Z", "H1", "H2"])]
       .drop_duplicates(["station", "day_index", "slot"])
       .groupby(["station", "day_index"]).size())
three = piv[piv >= 3].reset_index()[["station", "day_index"]]
ts, B3 = matrix(three)
log("3C matrix {} x {}".format(*B3.shape))

res["day_counts"] = {
    "station_days_Z": int(BZ.sum()),
    "station_days_3C": int(B3.sum()),
    "Z_without_3C": int(BZ.sum() - B3.sum()),
    "pct_of_Z_that_is_3C": float(100.0 * B3.sum() / max(BZ.sum(), 1)),
}


def pair_stats(B, stations, label):
    C = B @ B.T
    iu = np.triu_indices(len(stations), k=1)
    shared = C[iu].astype(np.int32)
    del C
    out = {"stations": int(len(stations)), "possible_pairs": int(shared.size)}
    for thr in (1, 7, 14, 30, 90, 365):
        n = int((shared >= thr).sum())
        out["ge_{}d".format(thr)] = n
        out["stack_RAM_GB_ge_{}d".format(thr)] = round(n * STACK_BYTES / 2 ** 30, 2)
    # correlation segments actually computed, at 4 windows/day
    for thr in (7, 90):
        m = shared >= thr
        out["segments_ge_{}d_billions".format(thr)] = round(
            float(shared[m].sum()) * WINDOWS_PER_DAY / 1e9, 3)
    log("{}: {}".format(label, json.dumps({k: out[k] for k in list(out)[:8]})))
    return out, shared, iu


res["Z"], sharedZ, iuZ = pair_stats(BZ, zs, "Z")
res["threeC"], shared3, iu3 = pair_stats(B3, ts, "3C")

# ---- 1. CAN A DAY-PARTITIONED RUN AVOID A GLOBAL MERGE? -------------------------------
# A pair whose shared days all fall inside ONE task's contiguous day range is finished by
# that task -- no partial stack, no merge. Measure that fraction for several task counts.
log("measuring era-locality of pairs...")
i, j = iuZ
viable = sharedZ >= 7
# first and last shared day per viable pair, via masked cumulative presence
first_day = np.full(sharedZ.size, -1, dtype=np.int32)
last_day = np.full(sharedZ.size, -1, dtype=np.int32)
# compute only for viable pairs, in chunks, to stay in memory
vi = np.flatnonzero(viable)
CH = 200000
for s in range(0, vi.size, CH):
    sel = vi[s:s + CH]
    both = BZ[i[sel]] * BZ[j[sel]]          # (chunk, D) co-presence
    has = both.any(axis=1)
    idx = np.argmax(both > 0, axis=1)
    rev = np.argmax(both[:, ::-1] > 0, axis=1)
    first_day[sel] = np.where(has, idx, -1)
    last_day[sel] = np.where(has, both.shape[1] - 1 - rev, -1)
    del both
log("spans computed for {:,} viable pairs".format(int(vi.size)))

D = BZ.shape[1]
loc = {}
for T in (12, 24, 48, 96, 192):
    edges = np.linspace(0, D, T + 1).astype(int)
    fb = np.searchsorted(edges, first_day[vi], side="right") - 1
    lb = np.searchsorted(edges, last_day[vi], side="right") - 1
    same = int((fb == lb).sum())
    loc["T{}".format(T)] = {
        "tasks": T, "days_per_task": int(D / T),
        "pairs_finished_by_one_task": same,
        "pct": round(100.0 * same / max(vi.size, 1), 1),
        "pairs_needing_merge": int(vi.size - same),
        "merge_partials_GB": round((vi.size - same) * STACK_BYTES * 2 / 2 ** 30, 2),
    }
res["era_locality_ge7d"] = loc

res["elapsed_s"] = round(time.time() - t0, 1)
with open(os.path.join(OUT, "pair_research2.json"), "w") as f:
    json.dump(res, f, indent=2, sort_keys=True, default=str)
print(json.dumps(res, indent=2, sort_keys=True, default=str))
