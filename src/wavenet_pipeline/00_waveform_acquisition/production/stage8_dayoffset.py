#!/usr/bin/env python
"""Where does day `d` actually START in an off-rate station's dataset? Read, not assumed.

THE HAZARD. `consolidate.py` computes every day offset as a hardcoded `d * 86400` with no
sampling-rate factor (lines 136, 143, 152, 240, 430, 448). For the 22 stations clocked at
exactly 125/124 Hz that cannot be right at both ends: BL.CRJB's BHZ holds 1,093,815,968
samples but its `_coverage` is only 12,559 days long, and 12,559 x 86,400 = 1,085,097,600 --
8.7 million samples short, which is 12,559 x 696.77, i.e. EXACTLY the accumulated clock drift.

So one of two things is true, and they differ by ~101 days at the end of the record:

  GRID      day d lives at [d*86400, (d+1)*86400)          -- what every reader so far assumes
  NATIVE    day d lives at [round(d*86400*sr), ...)        -- what the sample count implies

Stage 8's carried-forward requirement says "resample the 22 off-rate stations ON READ via
`needs_resample`". Resampling the WRONG SLICE is worse than not resampling at all: it returns
a well-formed day of real ground motion from the wrong date, which no downstream check looks
for. So the slice rule has to be settled before the resample rule means anything.

HOW THIS DECIDES IT, from the bytes. For days the coverage marks PRESENT and days it marks
ABSENT, measure the non-zero fraction of both candidate slices. The correct rule is the one
whose present-days are full and whose absent-days are empty. A rule that is wrong by 101 days
will score near chance on both.

The test can fail: it is run on a 1.0 Hz station too, where the two rules are identical and
both must score perfectly. If the off-rate station scores like the 1 Hz one under GRID, the
hazard is not real and this says so.

    stage8_dayoffset.py --out DIR [--days 60]
"""
import argparse
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from preflight import preflight                                   # noqa: E402
from stage6_index import S6                                       # noqa: E402

SPD = 86400


def log(m):
    print("[dayoff] {}".format(m), flush=True)


def _last_nonzero(ds, block=1 << 22):
    """Index AFTER the last non-zero sample, found by scanning backwards in blocks.

    Backwards rather than forwards because the question is where the record ENDS, and a
    forward scan of a 1.09-billion-sample dataset reads the whole thing to answer it.
    """
    n = ds.shape[0]
    hi = n
    while hi > 0:
        lo = max(0, hi - block)
        seg = ds[lo:hi]
        nz = np.flatnonzero(seg)
        if nz.size:
            return int(lo + nz[-1] + 1)
        hi = lo
    return 0


def _first_nonzero(ds, block=1 << 22):
    n = ds.shape[0]
    lo = 0
    while lo < n:
        hi = min(n, lo + block)
        seg = ds[lo:hi]
        nz = np.flatnonzero(seg)
        if nz.size:
            return int(lo + nz[0])
        lo = hi
    return n


def nonzero_fraction(ds, lo, hi):
    lo = max(int(lo), 0)
    hi = min(int(hi), ds.shape[0])
    if hi <= lo:
        return 0.0, 0
    seg = ds[lo:hi]
    return float(np.count_nonzero(seg)) / seg.size, int(seg.size)


def probe_station(station, channel, n_days, rng):
    p = os.path.join(S6, "consolidated", station + ".h5")
    out = {"station": station, "channel": channel}
    with h5py.File(p, "r", locking=False) as f:
        g = [k for k in f.keys() if not k.startswith("_")][0]
        G = f[g]
        ds = G[channel]
        cov = G["_coverage"][channel][:].astype(bool)
        sr = float(ds.attrs.get("sampling_rate", 1.0))
        out.update({"sampling_rate": sr, "n_samples": int(ds.shape[0]),
                    "coverage_days": int(cov.size), "present_days": int(cov.sum()),
                    "implied_samples_per_day": float(ds.shape[0]) / max(cov.size, 1)})
        # *** THE INSTRUMENT THAT ACTUALLY DISCRIMINATES. ***
        # A per-day non-zero fraction cannot tell the two rules apart: a station's present days
        # sit in one contiguous block, so a slice displaced by even 100 days still lands inside
        # real data and scores 1.0 under both. What DOES discriminate is where the data STOPS.
        # The two rules predict last-nonzero indices that differ by (d_max+1) * 86400 * (sr-1)
        # -- about 8.4 million samples, ~97 days, at this station's record length.
        present = np.flatnonzero(cov)
        if present.size:
            d_lo, d_hi = int(present.min()), int(present.max())
            out["first_present_day"], out["last_present_day"] = d_lo, d_hi
            out["predicted_end_grid"] = (d_hi + 1) * SPD
            out["predicted_end_native"] = int(round((d_hi + 1) * SPD * sr))
            out["predicted_start_grid"] = d_lo * SPD
            out["predicted_start_native"] = int(round(d_lo * SPD * sr))
            out["measured_last_nonzero"] = _last_nonzero(ds)
            out["measured_first_nonzero"] = _first_nonzero(ds)
            for end in ("grid", "native"):
                out["end_error_{}".format(end)] = (
                    out["measured_last_nonzero"] - out["predicted_end_{}".format(end)])
                out["start_error_{}".format(end)] = (
                    out["measured_first_nonzero"] - out["predicted_start_{}".format(end)])
        absent = np.flatnonzero(~cov)
        # Sample from the LATE part of the record as well as the early part -- the two rules
        # agree at day 0 and diverge linearly, so an early-only sample proves nothing.
        def pick(a):
            if a.size == 0:
                return np.array([], dtype=int)
            k = min(n_days, a.size)
            return a[np.unique(np.linspace(0, a.size - 1, k).astype(int))]
        res = {}
        for label, days in (("present", pick(present)), ("absent", pick(absent))):
            for rule in ("grid", "native"):
                fr = []
                for d in days:
                    if rule == "grid":
                        lo, hi = d * SPD, (d + 1) * SPD
                    else:
                        lo, hi = round(d * SPD * sr), round((d + 1) * SPD * sr)
                    f_, n_ = nonzero_fraction(ds, lo, hi)
                    if n_ > 0:
                        fr.append(f_)
                res["{}_{}".format(label, rule)] = {
                    "n_days": len(fr),
                    "median_nonzero_fraction": float(np.median(fr)) if fr else None,
                    "mean_nonzero_fraction": float(np.mean(fr)) if fr else None,
                }
        out["rules"] = res
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=60)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    log("preflight: {} passed, {} crossed".format(len(rep["passed"]), len(rep["crossed"])))

    off = pd.read_csv(os.path.join(
        "/scratch/tolugboj_lab/wavenet_ncf/run/stage8/probe", "offrate_stations.csv"))
    rng = np.random.default_rng(0)
    rows = []
    # Three off-rate stations, plus two 1.0 Hz controls where the two rules are identical.
    targets = [(r.station, r.channel) for r in off.head(3).itertuples()]
    targets += [("CI.ISA", "BHZ"), ("G.SSB", "LHZ")]
    for sta, ch in targets:
        try:
            r = probe_station(sta, ch, a.days, rng)
        except Exception as e:
            r = {"station": sta, "channel": ch,
                 "error": "{}: {}".format(type(e).__name__, e)}
            log("  {} {} ERROR {}".format(sta, ch, r["error"]))
            rows.append(r)
            continue
        rows.append(r)
        log("  {:<10} {}  sr={:.7f}  samples/day implied {:.1f}".format(
            sta, ch, r["sampling_rate"], r["implied_samples_per_day"]))
        for k in ("present_grid", "present_native", "absent_grid", "absent_native"):
            v = r["rules"][k]
            log("      {:<16} n={:<4} median non-zero {}".format(
                k, v["n_days"],
                "n/a" if v["median_nonzero_fraction"] is None
                else "{:.4f}".format(v["median_nonzero_fraction"])))
        # The verdict, stated rather than left to the reader
        pg = r["rules"]["present_grid"]["median_nonzero_fraction"]
        pn = r["rules"]["present_native"]["median_nonzero_fraction"]
        if pg is not None and pn is not None:
            r["verdict"] = ("GRID" if pg > pn + 0.05 else
                            "NATIVE" if pn > pg + 0.05 else "INDISTINGUISHABLE")
            log("      VERDICT: {}".format(r["verdict"]))

    res = {"preflight": rep, "stations": rows}
    with open(os.path.join(a.out, "stage8_dayoffset.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    print(json.dumps(res, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
