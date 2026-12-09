#!/usr/bin/env python
"""Does FastMSPEC's smoothing bandwidth reach our arrival lags? Measured, not argued.

THE QUESTION, AND WHY IT IS NEW. Stage 8's costing fixed `NW = 22.21` and called it "ADAMA's
TARGET_NW". It is not ADAMA's production value: `dispcurve_pick_batch/work_unit.py` sets
`WBAND, CUTOFF, EPSILON = 0.001, 1-1e-5, 1e-5`, "matching
legacy/matlab_source/entry_points/a2_ccf_run_crosscorr_T_mdg.m", and 22.21 appears only as ONE
example pair's swept bandwidth (XV.BITY-XV.MAGY, quartile 1) in the Round 2 NW sweep. So the
constant Stage 8 costed against came from a different study's single pair.

That matters because NW is not only a cost knob. A multitaper estimate smooths the spectrum
with a kernel of half-bandwidth W, and smoothing the CROSS-spectrum over a band averages phase
that rotates at 2*pi*tau per Hz. Coherent averaging therefore needs tau * 2W << 1:

    tau_max ~ 1/(2W) = N / (2 * NW)      seconds

At N = 21,601 and NW = 22.21 that is 486 s, about 1,700 km at 3.5 km/s. Three of the five
Stage 5 pairs arrive LATER than that -- 1,231 s, 1,233 s and 5,691 s. If the relation holds,
the configuration Stage 8 costed cannot see the arrivals Stage 5 published.

AND THERE IS A HARD FLOOR UNDERNEATH IT. FastMSPEC's own guard
(`thomson_multitaper/fast_multitaper.py`, added 2026-09-04 after 65/300 sweep points failed)
raises at K = 0, which this project's `cutoff = 1-1e-5` hits at NW < ~3. At a 6 h window that
bounds tau_max at 3,600 s ~ 12,600 km, so the 18,348 km pair needs NW <= 1.90 and is not
computable at ANY valid bandwidth with a 6 h window.

*** NONE OF THAT IS MEASURED YET. It is a derivation plus two numbers read out of the repo. ***
This script measures it, on real corpus bytes, against a reference that is not FastMSPEC:

  REFERENCE   the "5% Cosine Single-Taper" path -- detrend + 5% cosine taper + plain-FFT
              coherency. It is the pipeline's OWN independently-verified branch (matches real
              MATLAB to 4.8e-9, verification/skrh_band_real_data/README.md) and it applies no
              spectral smoothing at all, so it has no bandwidth-limited lag reach. That makes
              it the right oracle for "is the arrival there", and a far better one than ADAMA's
              Python-vs-MATLAB distribution, whose p90/max tail is the intentional
              complex-floor divergence rather than noise.
  UNDER TEST  `compute_crosscorr_mtc_fastmspec` at several NW, same windows, same days.

The test can fail in both directions (rule 14 / clause T4): a short pair should survive every
NW, and a long pair should fail the wide ones. If the long pair's arrival survives NW = 22.21,
the derivation above is wrong and should be struck.

    stage8_bandwidth.py --out DIR [--days 40] [--hours 6 12]
"""
import argparse
import json
import os
import sys
import time
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

FASTMSPEC = os.environ.get(
    "FASTMSPEC_PY", "/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/python")
if FASTMSPEC not in sys.path:
    sys.path.insert(0, FASTMSPEC)

from ccf_pipeline import preprocessing as pp                              # noqa: E402
from ccf_pipeline.crosscorr_mtc import compute_crosscorr_mtc_fastmspec    # noqa: E402
from thomson_multitaper import FastMultitaper                             # noqa: E402

from preflight import preflight                                           # noqa: E402
from stage6_index import S6                                               # noqa: E402

RUN = "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current"
CUTOFF, EPSILON = 1 - 1e-5, 1e-5
SPD = 86400
NOMINAL_V = 3.5

# Stage 5's published pairs, with the lag each returned. Deliberately spanning the regime where
# the derivation says the answer changes: two inside 486 s, three outside.
PAIRS = [("CI.ISA", "CI.VTV", 55.0), ("CH.SLE", "G.SSB", 119.0),
         ("G.TAM", "GE.RGN", 1233.0), ("CI.CIA", "G.CRZF", 5691.0)]
NW_GRID = (22.21, 10.8, 5.0, 3.5)


def log(m):
    print("[bw] {}".format(m), flush=True)


def read_day(station, channel, d):
    p = os.path.join(S6, "consolidated", station + ".h5")
    with h5py.File(p, "r", locking=False) as f:
        g = [k for k in f.keys() if not k.startswith("_")][0]
        ds = f[g][channel]
        lo, hi = d * SPD, min((d + 1) * SPD, ds.shape[0])
        x = np.zeros(SPD)
        if hi > lo:
            seg = ds[lo:hi]
            x[: seg.size] = seg
    return x


def windows(x, hours, inclusive=True):
    """`prepare_data.build_windows` for one full day already on the day grid.

    Reproduces the .m source's 1-based `pts_begin:pts_end` arithmetic, including the
    end-of-day fallback, so the sample count is `win + 1` unless `inclusive` is False.
    """
    win = int(hours * 3600)
    nwin = int(np.floor(24 / hours)) * 2 - 1
    n = win + 1 if inclusive else win
    out = np.zeros((nwin, n))
    for i in range(1, nwin + 1):
        b = int(win * 0.5 * (i - 1))
        e = b + n
        if e > x.size:
            b, e = x.size - n, x.size
        out[i - 1] = x[b:e]
    return out


def ncf(coh_sum, coh_num, n):
    """Two-sided coherency sum -> zero-lag-centred time-domain NCF."""
    cc = np.real(np.fft.ifft(coh_sum / max(coh_num, 1)))
    return np.fft.fftshift(cc)


def measure(cc, dist_km, expect_lag, dt=1.0):
    """Peak inside a window around the EXPECTED arrival, against a late-coda RMS.

    The window is anchored on Stage 5's own measured lag rather than on a velocity band, so a
    peak that moves is reported as moved rather than quietly re-found somewhere else.
    """
    n = cc.size
    lags = (np.arange(n) - n // 2) * dt
    half = max(0.15 * expect_lag, 40.0)
    sig = (np.abs(np.abs(lags) - expect_lag) <= half)
    noi = np.abs(lags) >= min(expect_lag * 2.0 + 500.0, 0.45 * n)
    if sig.sum() == 0 or noi.sum() < 50:
        return {"snr": None, "peak_lag_s": None, "velocity_km_s": None,
                "note": "window unavailable"}
    rms = float(np.sqrt(np.mean(cc[noi] ** 2)))
    k = int(np.argmax(np.abs(cc[sig])))
    pk = float(np.abs(cc[sig])[k])
    tp = float(lags[sig][k])
    return {"snr": (pk / rms if rms > 0 else None),
            "peak_lag_s": tp,
            "velocity_km_s": (dist_km / abs(tp)) if tp else None,
            "noise_rms": rms, "peak": pk}


def single_taper(A, B):
    """The pipeline's own '5% Cosine Single-Taper': detrend + 5% cosine taper + plain-FFT
    coherency, exactly as `dispcurve_pick_batch/work_unit._coherency` does it. No spectral
    smoothing, so no bandwidth-limited lag reach -- which is the whole point of using it here.
    """
    a = pp.ccf_cos_taper_3dim(pp.ccf_detrend_3dim(A))
    b = pp.ccf_cos_taper_3dim(pp.ccf_detrend_3dim(B))
    fa, fb = np.fft.fft(a, axis=2), np.fft.fft(b, axis=2)
    coh = fb * np.conj(fa)
    num = coh.shape[0] * coh.shape[1]
    coh = coh / np.abs(fa) / np.abs(fb)
    coh = np.where(np.isnan(coh), 0, coh)
    return coh.sum(axis=(0, 1)), num


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=40)
    ap.add_argument("--hours", type=float, nargs="+", default=[6.0])
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    log("preflight: {} passed, {} crossed".format(len(rep["passed"]), len(rep["crossed"])))

    pairs = pd.read_parquet(os.path.join(RUN, "pairs.parquet"))
    jobs = pd.read_parquet(os.path.join(RUN, "day_jobs.parquet"),
                           columns=["day_index", "station", "channel", "fill"])

    res = {"preflight": rep, "nominal_velocity_km_s": NOMINAL_V,
           "nw_grid": list(NW_GRID), "days_per_pair": a.days, "results": []}

    # ---- the taper structure, which is the cost side of the same knob ----------------------
    log("=" * 74)
    log("0. r AND K AGAINST NW -- r is what the correlate term pays for")
    tap = []
    for hours in a.hours:
        n = int(hours * 3600) + 1
        for nw in NW_GRID:
            t0 = time.time()
            try:
                fm = FastMultitaper(n, nw / n, CUTOFF, EPSILON)
                row = {"hours": hours, "n": n, "nw": nw, "K": int(fm.K), "r": int(fm.r),
                       "build_s": round(time.time() - t0, 1),
                       "tau_max_s": n / (2.0 * nw),
                       "reach_km": n / (2.0 * nw) * NOMINAL_V}
            except Exception as e:
                row = {"hours": hours, "n": n, "nw": nw,
                       "error": "{}: {}".format(type(e).__name__, e)}
            tap.append(row)
            detail = ("K={K:<4} r={r:<4} build {build_s}s  tau_max {tau_max_s:.0f}s "
                      "= {reach_km:.0f} km".format(**row) if "K" in row
                      else "REFUSED: " + row["error"])
            log("  {}h N={:,}  NW={:<7} {}".format(hours, n, nw, detail))
    res["taper_structure"] = tap

    # ---- the real-data test ------------------------------------------------------------------
    for hours in a.hours:
        n_incl = int(hours * 3600) + 1
        log("=" * 74)
        log("WINDOW {} h  ->  N = {:,} samples, {} windows/day".format(
            hours, n_incl, int(np.floor(24 / hours)) * 2 - 1))
        fmcache = {}
        for sa, sb, expect in PAIRS:
            m = pairs[((pairs.sta_a == sa) & (pairs.sta_b == sb))
                      | ((pairs.sta_a == sb) & (pairs.sta_b == sa))]
            if m.empty:
                log("  {} - {} not in index".format(sa, sb))
                continue
            row = m.iloc[0]
            dist = float(row.dist_km)
            ja = jobs[jobs.station == sa].set_index("day_index")
            jb = jobs[jobs.station == sb].set_index("day_index")
            common = sorted(set(ja.index) & set(jb.index))
            sel = sorted(sorted(common, key=lambda d: -(ja.fill[d] * jb.fill[d]))[: a.days])
            da = np.stack([windows(read_day(sa, ja.channel[d], d), hours) for d in sel])
            db = np.stack([windows(read_day(sb, jb.channel[d], d), hours) for d in sel])
            log("  --- {} - {}  {:.1f} km, Stage 5 lag {:.0f} s, {} days ---".format(
                sa, sb, dist, expect, len(sel)))

            entry = {"hours": hours, "n": n_incl, "sta_a": sa, "sta_b": sb,
                     "dist_km": dist, "stage5_lag_s": expect, "n_days": len(sel),
                     "variants": {}}

            t0 = time.time()
            cs, cn = single_taper(da, db)
            ref = ncf(cs, cn, n_incl)
            mr = measure(ref, dist, expect)
            mr["seconds"] = round(time.time() - t0, 1)
            mr["coh_num"] = int(cn)
            entry["variants"]["single_taper"] = mr
            log("    single-taper   SNR {}  peak {} s  v {} km/s".format(
                _f(mr["snr"]), _f(mr["peak_lag_s"], 0), _f(mr["velocity_km_s"], 3)))

            for nw in NW_GRID:
                key = (n_incl, nw)
                if key not in fmcache:
                    try:
                        fmcache[key] = FastMultitaper(n_incl, nw / n_incl, CUTOFF, EPSILON)
                    except Exception as e:
                        fmcache[key] = e
                fm = fmcache[key]
                if isinstance(fm, Exception):
                    entry["variants"]["fastmspec_nw{}".format(nw)] = {
                        "error": "{}: {}".format(type(fm).__name__, fm)}
                    log("    FastMspec NW={:<6} REFUSED: {}".format(nw, fm))
                    continue
                t0 = time.time()
                r = compute_crosscorr_mtc_fastmspec(da, db, fmtse=fm)
                cc = ncf(r.coh_sum, r.coh_num, n_incl)
                mm = measure(cc, dist, expect)
                mm.update({"seconds": round(time.time() - t0, 1), "coh_num": int(r.coh_num),
                           "K": int(fm.K), "r": int(fm.r), "nw": nw,
                           "tau_max_s": n_incl / (2.0 * nw)})
                # the comparison that decides it: does the reference's arrival survive?
                mm["lag_shift_vs_reference_s"] = (
                    abs(mm["peak_lag_s"] - mr["peak_lag_s"])
                    if mm["peak_lag_s"] is not None and mr["peak_lag_s"] is not None else None)
                mm["snr_ratio_vs_reference"] = (
                    mm["snr"] / mr["snr"] if mm["snr"] and mr["snr"] else None)
                entry["variants"]["fastmspec_nw{}".format(nw)] = mm
                log("    FastMspec NW={:<6} K={:<4} r={:<3} tau_max {:>6.0f}s  "
                    "SNR {}  peak {} s  v {} km/s  (dSNR x{})".format(
                        nw, fm.K, fm.r, mm["tau_max_s"], _f(mm["snr"]),
                        _f(mm["peak_lag_s"], 0), _f(mm["velocity_km_s"], 3),
                        _f(mm["snr_ratio_vs_reference"], 2)))
            res["results"].append(entry)

    with open(os.path.join(a.out, "stage8_bandwidth.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    log("=" * 74)
    log("written to {}".format(os.path.join(a.out, "stage8_bandwidth.json")))
    return 0


def _f(x, nd=2):
    return "n/a" if x is None else "{:.{}f}".format(x, nd)


if __name__ == "__main__":
    raise SystemExit(main())
