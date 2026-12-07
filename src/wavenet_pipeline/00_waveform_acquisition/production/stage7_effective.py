#!/usr/bin/env python
"""Fill-weighted shared days for every pair -- `shared_days_effective`.

Stage 7 Round 4 found that `consolidate.derive_coverage` marks a day present on ONE nonzero
sample, so a "shared day" can be two stations that between them recorded a few minutes. The
raw count is therefore an upper bound on what a correlation can use, and `coh_num` in
FastMSPEC counts the raw traces either way -- so the normalised stack is diluted by exactly
the gap between these two numbers.

THE WHOLE THING IS STILL ONE MATRIX PRODUCT. `pair_research.py` got the exact raw count for
all 1,119,756 pairs from `C = B @ B.T` with `B[s,d] = 1`. Replace the 1 with the day's FILL
and the SAME product gives the fill-weighted count:

    C_eff[a,b] = sum_d  fill_a(d) * fill_b(d)

WHAT THAT NUMBER MEANS, AND WHAT IT DOES NOT. `fill_a*fill_b` is the expected overlapping
valid fraction IF the two stations' gaps are independent. It is not a bound:
  * the true usable overlap can be as high as `min(fill_a, fill_b)` (gaps aligned) and as
    low as `max(0, fill_a + fill_b - 1)` (gaps disjoint);
  * resolving it exactly would mean comparing the two stations' gap positions sample by
    sample, i.e. reading both stations for every pair -- the pair-major read order Stage 7
    measured at 167x and rejected.
So all three are reported. `shared_days_effective` is the product form; `*_min` is the
optimistic bound. They bracket the answer, and the bracket is narrow precisely because
most days are full.

ALSO REPORTED: the count at a hard fill floor, `shared_days_ge_<theta>`, for theta on a
ladder. That is the number the PI's open question ("what fill fraction makes a day usable")
actually turns into, and it is the one a QUERY filter can apply without a rebuild.

Research output. Writes no job index; the Stage 7 index build is blocked on PI answers.

    stage7_effective.py --fill DIR/station_day_fill.parquet --out DIR
"""
import argparse
import json
import os
import time

import numpy as np
import pandas as pd

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
THETAS = (0.01, 0.10, 0.25, 0.50, 0.75, 0.90, 0.99)


def log(m):
    print("[eff] {}".format(m), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fill", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()

    st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
    st = st[st.present_in_corpus & st.has_vertical].copy()
    stations = np.array(sorted(st.station))
    sidx = {s: i for i, s in enumerate(stations)}
    N = len(stations)
    log("stations with a product AND a vertical day: {:,}".format(N))

    # ---- presence, from the index (the same source pair_research used) -------------------
    dy = pd.read_parquet(os.path.join(S6, "station_days.parquet"),
                         columns=["station", "slot", "day_index", "admitted"])
    dy = dy[(dy.admitted) & (dy.day_index >= 0) & (dy.station.isin(set(stations)))]
    D = int(dy.day_index.max()) + 1
    log("matrix {:,} stations x {:,} days".format(N, D))

    z = dy[dy.slot == "Z"][["station", "day_index"]].drop_duplicates()
    B = np.zeros((N, D), dtype=np.float32)
    B[z.station.map(sidx).values, z.day_index.values] = 1.0

    # 3-component presence: a day counts only if all three slots are there.
    S3 = {}
    for s in ("Z", "H1", "H2"):
        m = np.zeros((N, D), dtype=bool)
        sub = dy[dy.slot == s][["station", "day_index"]].drop_duplicates()
        m[sub.station.map(sidx).values, sub.day_index.values] = True
        S3[s] = m
    B3 = (S3["Z"] & S3["H1"] & S3["H2"]).astype(np.float32)
    del S3

    # ---- fill, from the corpus-wide scan -------------------------------------------------
    fl = pd.read_parquet(a.fill, columns=["station", "slot", "day_index", "fill"])
    fl = fl[(fl.slot == "Z") & (fl.station.isin(set(stations)))]
    # A station can hold more than one vertical channel (BHZ and HHZ). The day's usable
    # fill is the BEST of them -- a correlation reads one channel, not their union.
    fl = fl.groupby(["station", "day_index"], observed=True, as_index=False).fill.max()
    F = np.zeros((N, D), dtype=np.float32)
    F[fl.station.map(sidx).values, fl.day_index.values.astype(int)] = fl.fill.values
    log("fill matrix built: {:,} station-days carry a fill, mean {:.4f}".format(
        int((F > 0).sum()), float(F[F > 0].mean())))

    # Any day present in the index but absent from the fill scan would silently become
    # fill=0 and vanish from every effective count. Say so rather than let it pass.
    missing = int(((B > 0) & (F == 0)).sum())
    log("index-present vertical days with NO fill row: {:,}".format(missing))

    iu = np.triu_indices(N, k=1)
    i, j = iu

    def pairwise(M):
        C = M @ M.T
        v = C[iu].copy()
        del C
        return v

    log("matmul: raw shared days ...")
    raw = pairwise(B).astype(np.int32)
    log("matmul: fill-weighted (product) ...")
    eff = pairwise(F)
    log("matmul: 3-component shared days ...")
    s3 = pairwise(B3).astype(np.int32)

    # min(fill_a, fill_b) is NOT a matrix product. It is bounded above by the product-form
    # answer's partner and computed here exactly, day-block by day-block, which costs more
    # than the matmul but is still seconds and removes the need to assume anything.
    log("exact sum of min(fill_a, fill_b) ...")
    mn = np.zeros(i.size, dtype=np.float32)
    # Day-block width. `Fb[i]` is a fancy-index COPY of shape (n_pairs, CH), so the
    # transient is 1.1M x CH x 4 B per operand -- 2.3 GB at CH=512. 128 keeps the peak
    # near 2 GB total so this runs on a 63 GB legacy-BlueHive `debug` node rather than
    # needing a 192 GB standard node. It changes iteration count, not the result.
    CH = 128
    for d0 in range(0, D, CH):
        Fb = F[:, d0:d0 + CH]
        act = np.flatnonzero(Fb.any(axis=0))
        if act.size == 0:
            continue
        Fb = np.ascontiguousarray(Fb[:, act])
        mn += np.minimum(Fb[i], Fb[j]).sum(axis=1)

    thr = {}
    for th in THETAS:
        log("matmul: shared days with fill >= {:.2f} ...".format(th))
        thr[th] = pairwise((F >= th).astype(np.float32)).astype(np.int32)

    ever = raw >= 1
    log("pairs ever concurrent: {:,} of {:,}".format(int(ever.sum()), raw.size))

    # ---- distance, for the Stage 5 ray-path binning that consumes this -------------------
    sti = st.set_index("station").loc[stations]
    lat = np.radians(sti.latitude.values.astype(float))
    lon = np.radians(sti.longitude.values.astype(float))
    dlat, dlon = lat[i] - lat[j], lon[i] - lon[j]
    h = np.sin(dlat / 2) ** 2 + np.cos(lat[i]) * np.cos(lat[j]) * np.sin(dlon / 2) ** 2
    dist_km = 6371.0 * 2 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))

    out = pd.DataFrame({
        "sta_a": stations[i[ever]], "sta_b": stations[j[ever]],
        "idx_a": i[ever].astype(np.int32), "idx_b": j[ever].astype(np.int32),
        "shared_days_Z": raw[ever],
        "shared_days_3C": s3[ever],
        "shared_days_effective": eff[ever].astype(np.float32),
        "shared_days_effective_min": mn[ever],
        "dist_km": dist_km[ever].astype(np.float32),
    })
    # *** PI 2026-12-07: dispersion is the use case, so TRACK the bias and provide a way to
    # FILTER -- do not gate on fill at build time. `amplitude_bias` is that tracking, as a
    # COLUMN rather than a sentence in a document: the fraction by which a stack normalised
    # on the raw trace count sits low, per pair. Dispersion picking can ignore it (SNR is a
    # ratio, so it cancels); anything reading coherency amplitude multiplies it back.
    # The per-theta columns below are the filter.
    with np.errstate(invalid="ignore", divide="ignore"):
        out["amplitude_bias"] = (1.0 - out.shared_days_effective
                                 / np.maximum(out.shared_days_Z, 1)).astype(np.float32)
        out["amplitude_bias_min"] = (1.0 - out.shared_days_effective_min
                                     / np.maximum(out.shared_days_Z, 1)).astype(np.float32)
    for th in THETAS:
        out["shared_days_ge_%g" % th] = thr[th][ever]
    out = out.sort_values(["sta_a", "sta_b"], kind="mergesort").reset_index(drop=True)
    pp = os.path.join(a.out, "pairs_effective.parquet")
    out.to_parquet(pp, index=False)

    def floor_table(col, floors=(1, 7, 30, 90, 180, 365, 730, 1825)):
        return {str(f): int((out[col] >= f).sum()) for f in floors}

    res = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "stations": N, "days": D,
        "pairs_possible": int(raw.size),
        "pairs_ever_concurrent": int(ever.sum()),
        "index_present_days_without_fill_row": missing,
        "station_days_Z_present": int((B > 0).sum()),
        "station_days_Z_fill_sum": float(F.sum()),
        "corpus_fill_ratio": float(F.sum() / max((B > 0).sum(), 1)),
        "totals": {
            "shared_days_Z": int(out.shared_days_Z.sum()),
            "shared_days_effective": float(out.shared_days_effective.sum()),
            "shared_days_effective_min": float(out.shared_days_effective_min.sum()),
            "dilution_vs_raw_pct": round(
                100.0 * (1 - out.shared_days_effective.sum() / out.shared_days_Z.sum()), 4),
            "dilution_min_vs_raw_pct": round(
                100.0 * (1 - out.shared_days_effective_min.sum()
                         / out.shared_days_Z.sum()), 4),
        },
        "floors": {
            "shared_days_Z": floor_table("shared_days_Z"),
            "shared_days_3C": floor_table("shared_days_3C"),
            "shared_days_effective": floor_table("shared_days_effective"),
            "shared_days_effective_min": floor_table("shared_days_effective_min"),
        },
        "fill_floor_theta": {
            "%g" % th: floor_table("shared_days_ge_%g" % th) for th in THETAS
        },
        "amplitude_bias": {
            "mean": float(out.amplitude_bias.mean()),
            "median": float(out.amplitude_bias.median()),
            "p90": float(np.percentile(out.amplitude_bias, 90)),
            "p99": float(np.percentile(out.amplitude_bias, 99)),
            "max": float(out.amplitude_bias.max()),
            "pairs_above_10pct": int((out.amplitude_bias > 0.10).sum()),
            "pairs_above_25pct": int((out.amplitude_bias > 0.25).sum()),
            "shared_day_weighted": round(
                100.0 * (1 - out.shared_days_effective.sum()
                         / out.shared_days_Z.sum()), 4),
        },
        "pairs_file": pp,
        "elapsed_s": round(time.time() - t0, 1),
    }
    with open(os.path.join(a.out, "effective_summary.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True)
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
