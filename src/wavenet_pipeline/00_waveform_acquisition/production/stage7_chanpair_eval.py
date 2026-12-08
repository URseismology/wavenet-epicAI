#!/usr/bin/env python
"""Are a station's two vertical channels the SAME SIGNAL after preprocessing?

THE CLAIM UNDER TEST (PI, 2026-12-08): "lhz and bhz are the same since they've been
resampled to the same frequency."

WHY IT MATTERS, AND WHY IT IS NOT A DETAIL. Stage 7's channel keying (ROUND 8) assumed the
opposite. It treats a station's vertical channels as ALTERNATIVES -- pick one, count only
the days that one holds -- and on that basis removed 3,931,980 pair-days as "days no
correlation could read", 2.60% of the corpus. If BHZ decimated to 1 Hz and LHZ are the same
ground motion, that reasoning is inverted: the channels are not alternatives but
INTERCHANGEABLE SOURCES for one stream, the usable day set is their UNION, and those
3.9M pair-days are real data the index would be throwing away.

  if the channels are the same   -> the union was right; keying LOSES 2.60% of real data
  if they differ                 -> keying was right; the union counts jobs nobody can run

Stage 3 makes the claim plausible: every channel is anti-alias filtered, decimated to 1 Hz
and response-removed, so a 20 Hz BHZ and a 1 Hz LHZ from the same sensor should land on the
same displacement series. "Should" is the part that has to be measured.

WHAT COULD MAKE THEM DIFFER, each of which this measures separately:
  * DIFFERENT SENSORS. A packaged shard has no location dimension (defect R-22/D-4), so
    `BHZ` and `LHZ` in one file can come from two instruments at different location codes.
    123 of the 508 multi-vertical stations are known R-22 collisions. They are sampled as a
    SEPARATE GROUP here, because mixing them into one average would hide both answers.
  * TIMING. Different FIR decimation chains have different group delays. Response removal
    should correct them; a nonzero cross-correlation lag says it did not.
  * GAIN. A response error on one channel shows up as an amplitude ratio away from 1.
  * BAND. The two agree only where both have response. Correlation is reported broadband
    AND in the 20-100 s surface-wave band, which is the band that actually has to agree.

BOUNDED BY CONSTRUCTION (rule 13): a fixed number of stations, a fixed number of days each,
and `_coverage` is read FIRST so only the days asked for are sliced -- never a whole channel
dataset, which can exceed a billion samples.

    stage7_chanpair_eval.py [--stations 40] [--days 8] --out DIR
"""
import argparse
import json
import os
import random
import time
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd

from stage6_index import S6

SPD = 86400
MAXLAG = 30          # seconds; a decimation-chain delay is units of samples, not minutes
BAND = (1.0 / 100.0, 1.0 / 20.0)      # the surface-wave band these data are for
MIN_COMMON = 20000   # samples both channels hold; below this the statistics are noise


def log(m):
    print("[chan] {}".format(m), flush=True)


def bandpass(x, lo, hi):
    """Zero-phase brick-wall band-pass. Zero-phase matters: a filter with its own delay
    would be indistinguishable from the timing difference being measured."""
    n = x.size
    f = np.fft.rfftfreq(n, d=1.0)
    X = np.fft.rfft(x)
    X[(f < lo) | (f > hi)] = 0.0
    return np.fft.irfft(X, n=n)


def lag_of_max(a, b, maxlag=MAXLAG):
    """Integer sample shift maximising correlation, searched over +/- maxlag only.

    Computed directly rather than with a full correlation: 61 dot products over 86,400
    samples is cheaper than an FFT cross-correlation and needs no padding convention.
    """
    best, bl = -2.0, 0
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0:
        return 0, 0.0
    for L in range(-maxlag, maxlag + 1):
        if L < 0:
            x, y = a[-L:], b[:L]
        elif L > 0:
            x, y = a[:-L], b[L:]
        else:
            x, y = a, b
        if x.size < MIN_COMMON:
            continue
        c = float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-300))
        if c > best:
            best, bl = c, L
    return bl, best


def compare_day(A, B):
    """Metrics for one day of two channels, on the support where BOTH are nonzero."""
    n = min(A.size, B.size)
    A, B = A[:n].astype(np.float64), B[:n].astype(np.float64)
    both = (A != 0) & (B != 0)
    n_common = int(both.sum())
    out = {"n": n, "n_nonzero_a": int((A != 0).sum()), "n_nonzero_b": int((B != 0).sum()),
           "n_common": n_common,
           "n_union": int(((A != 0) | (B != 0)).sum())}
    if n_common < MIN_COMMON:
        out["usable"] = False
        return out
    out["usable"] = True
    a, b = A[both], B[both]
    a = a - a.mean()
    b = b - b.mean()
    sa, sb = a.std(), b.std()
    out["amp_ratio"] = float(sa / sb) if sb > 0 else float("nan")
    out["r_broadband"] = float(np.corrcoef(a, b)[0, 1]) if sa > 0 and sb > 0 else float("nan")
    out["rel_l2"] = float(np.linalg.norm(a - b) / (np.linalg.norm(a) + 1e-300))

    # Band-limited on the CONTIGUOUS day (not the gathered support), so the filter sees a
    # real time series; then compared on the common support.
    Ab = bandpass(A - A.mean(), *BAND)
    Bb = bandpass(B - B.mean(), *BAND)
    ab, bb = Ab[both], Bb[both]
    if ab.std() > 0 and bb.std() > 0:
        out["r_band_20_100s"] = float(np.corrcoef(ab, bb)[0, 1])
        out["amp_ratio_band"] = float(ab.std() / bb.std())
        L, c = lag_of_max(ab, bb)
        out["lag_s"] = int(L)
        out["r_at_best_lag"] = float(c)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stations", type=int, default=40)
    ap.add_argument("--days", type=int, default=8)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20261208)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()

    st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
    st = st[st.present_in_corpus & ~st.not_earth & st.has_vertical]
    r22 = set(st[st.r22_collision].station)

    dy = pd.read_parquet(os.path.join(S6, "station_days.parquet"),
                         columns=["station", "channel", "slot", "day_index", "admitted"])
    dy = dy[(dy.admitted) & (dy.day_index >= 0) & (dy.slot == "Z")
            & (dy.station.isin(set(st.station)))]
    nch = dy.groupby("station", observed=True).channel.nunique()
    multi = sorted(nch[nch > 1].index)
    log("stations with >1 vertical channel: {:,}".format(len(multi)))

    # STRATIFIED, and deliberately so. An R-22 station's two vertical channels may be two
    # different instruments; averaging them together with the clean ones would produce one
    # number that describes neither population.
    clean = [s for s in multi if s not in r22]
    dirty = [s for s in multi if s in r22]
    rng = random.Random(a.seed)
    pick_clean = sorted(rng.sample(clean, min(a.stations, len(clean))))
    pick_dirty = sorted(rng.sample(dirty, min(max(a.stations // 3, 1), len(dirty))))
    log("sampling {} clean + {} R-22 stations".format(len(pick_clean), len(pick_dirty)))

    rows = []
    for group, picks in (("clean", pick_clean), ("r22_collision", pick_dirty)):
        for key in picks:
            p = os.path.join(S6, "consolidated", key + ".h5")
            if not os.path.exists(p):
                continue
            try:
                with h5py.File(p, "r", locking=False) as f:
                    g = [x for x in f.keys() if not x.startswith("_")][0]
                    G = f[g]
                    cov = G.get("_coverage")
                    if cov is None:
                        continue
                    vz = sorted(c for c in G if not c.startswith("_")
                                and c[-1:].upper() == "Z" and c in cov)
                    if len(vz) < 2:
                        continue
                    # Each channel's coverage bitmap is as long as ITS OWN dataset, and a
                    # station's channels cover different spans -- which is the whole point
                    # here. Pad to the longest before intersecting, rather than letting
                    # numpy refuse to broadcast two different lifetimes.
                    raw_bits = {c: cov[c][:].astype(bool) for c in vz}
                    nb = max(b.size for b in raw_bits.values())
                    bits = {}
                    for c, b in raw_bits.items():
                        if b.size < nb:
                            b = np.concatenate([b, np.zeros(nb - b.size, dtype=bool)])
                        bits[c] = b
                    rates = {c: float(G[c].attrs.get("sampling_rate", -1)) for c in vz}
                    for i in range(len(vz)):
                        for j in range(i + 1, len(vz)):
                            ca, cb = vz[i], vz[j]
                            common = np.flatnonzero(bits[ca] & bits[cb])
                            if common.size == 0:
                                continue
                            sel = (common if common.size <= a.days
                                   else np.array(sorted(rng.sample(list(common), a.days))))
                            spa = int(round(SPD * rates[ca])) if rates[ca] > 0 else SPD
                            spb = int(round(SPD * rates[cb])) if rates[cb] > 0 else SPD
                            for d in sel:
                                d = int(d)
                                la, ha = d * spa, min((d + 1) * spa, G[ca].shape[0])
                                lb, hb = d * spb, min((d + 1) * spb, G[cb].shape[0])
                                if ha <= la or hb <= lb:
                                    continue
                                try:
                                    A = G[ca][la:ha]
                                    B = G[cb][lb:hb]
                                except Exception:
                                    continue
                                m = compare_day(A, B)
                                m.update({"group": group, "station": key,
                                          "chan_a": ca, "chan_b": cb, "day": d,
                                          "sr_a": rates[ca], "sr_b": rates[cb],
                                          "bands": "".join(sorted({ca[0], cb[0]}))})
                                rows.append(m)
            except Exception as e:
                log("  skip {}: {}: {}".format(key, type(e).__name__, e))

    df = pd.DataFrame(rows)
    dfp = os.path.join(a.out, "chanpair_eval.parquet")
    df.to_parquet(dfp, index=False)
    log("{:,} station-channel-day comparisons in {:.0f}s".format(len(df), time.time() - t0))

    res = {"n_comparisons": int(len(df)), "n_usable": int(df.usable.sum()) if len(df) else 0,
           "min_common_samples": MIN_COMMON, "band_s": [1 / BAND[1], 1 / BAND[0]],
           "stations_sampled": {"clean": len(pick_clean), "r22": len(pick_dirty)},
           "groups": {}}
    u = df[df.usable] if len(df) else df
    for grp, sub in u.groupby("group"):
        def q(col, p):
            v = sub[col].dropna()
            return float(np.percentile(v, p)) if len(v) else None
        res["groups"][grp] = {
            "n": int(len(sub)), "stations": int(sub.station.nunique()),
            "r_broadband": {"p5": q("r_broadband", 5), "median": q("r_broadband", 50),
                            "p95": q("r_broadband", 95)},
            "r_band_20_100s": {"p5": q("r_band_20_100s", 5),
                               "median": q("r_band_20_100s", 50),
                               "p95": q("r_band_20_100s", 95)},
            "amp_ratio_band": {"p5": q("amp_ratio_band", 5),
                               "median": q("amp_ratio_band", 50),
                               "p95": q("amp_ratio_band", 95)},
            "lag_s": {"min": int(sub.lag_s.min()) if "lag_s" in sub else None,
                      "median": q("lag_s", 50),
                      "max": int(sub.lag_s.max()) if "lag_s" in sub else None,
                      "pct_zero": (float((sub.lag_s == 0).mean())
                                   if "lag_s" in sub else None)},
            "frac_r_band_above_0.99": float((sub.r_band_20_100s > 0.99).mean()),
            "frac_r_band_above_0.95": float((sub.r_band_20_100s > 0.95).mean()),
            "frac_r_band_below_0.5": float((sub.r_band_20_100s < 0.5).mean()),
        }
        # Would SPLICING the two channels recover fill a single channel does not have?
        if len(sub):
            best = sub[["n_nonzero_a", "n_nonzero_b"]].max(axis=1)
            res["groups"][grp]["splice_gain"] = {
                "median_best_fill": float((best / sub.n).median()),
                "median_union_fill": float((sub.n_union / sub.n).median()),
                "median_gain_pct": float(((sub.n_union - best) / sub.n).median() * 100),
                "p95_gain_pct": float(np.percentile((sub.n_union - best) / sub.n, 95) * 100),
            }
    with open(os.path.join(a.out, "chanpair_eval.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True)
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
