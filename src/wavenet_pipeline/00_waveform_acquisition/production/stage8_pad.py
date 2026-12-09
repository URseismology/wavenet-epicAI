#!/usr/bin/env python
"""Padding IS available in FastMSPEC. Result 3b padded the wrong variable.

WHAT RESULT 3b FOUND, AND WHY IT IS NOT THE WHOLE STORY. `stage8_fftlen.py` held `m = n` and
raised the FFT length `l` to a power of two, then found `z0[0::l//m]` returned garbage
(relative L2 1.386). That is correct and it is a statement about `l`, not about padding. In
`fast_spectrum_batch`:

    m = n                                  <-- the OUTPUT GRID, hardcoded to the window length
    l = m * int(np.ceil(2 * n / m))        <-- ALWAYS an exact multiple of m, by construction
    if l > m: z0 = z0[0 :: l // m]         <-- therefore ALWAYS a valid decimation

`l` is derived from `m`; it is not free. Move `m` instead and the decimation stays exact for
EVERY m >= n:

    m >= 2n      ceil(2n/m) = 1   ->  l = m        no decimation at all
    n <= m < 2n  ceil(2n/m) = 2   ->  l = 2m       decimate by exactly 2

So a power-of-two output grid is reachable; it was blocked by the hardcode, not the algorithm.
`FastMultitaper.spectral_estimate` already takes an `M` on the single-signal path, so the
library anticipated this and only the batched cross-spectrum pins it.

AND m >= 2n IS NOT MERELY LEGAL, IT CHANGES WHAT THE NCF MEANS. At m = n the inverse transform
is a CIRCULAR correlation of two 21,601-sample windows: lags beyond +/-N/2 fold back onto the
acausal side. At m >= 2n it is the LINEAR correlation, which is what anyone reading a 5,691 s
arrival against its acausal twin actually wants.

STATISTICALLY THIS IS THE ORDINARY THING. The tapers stay length n and are applied to the n
real samples; only the FFT that follows is zero-padded to m. That is "taper, then pad", the
textbook way to oversample a spectrum -- not "pad, then taper", which would weight the zeros.

THE INSTRUMENT IS VALIDATED BEFORE IT IS USED (rule 14 / clause T4):
  known-good   at m = n the generalised function must be BITWISE identical to the shipped
               `fast_spectrum_batch`. Not "within tolerance" -- the code path is the same.
  known-bad    a 1e-9 perturbation of one input must be REJECTED by the same comparison.
A check that cannot fail proves nothing, and this one is checked both ways before any timing
or any NCF is reported.

    stage8_pad.py --out DIR [--days 15] [--hours 6]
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

from ccf_pipeline.fast_cross_spectrum import fast_spectrum_batch, _complex_floor  # noqa: E402
from ccf_pipeline.crosscorr_mtc import _reshape_to_traces_by_samples              # noqa: E402
from thomson_multitaper import FastMultitaper                                     # noqa: E402

from preflight import preflight                                                   # noqa: E402
from stage6_index import S6                                                       # noqa: E402

RUN = "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current"
CUTOFF, EPSILON = 1 - 1e-5, 1e-5
SPD = 86400
BITWISE_BAR = 1e-13

PAIRS = [("CI.ISA", "CI.VTV", 55.0), ("CI.CIA", "G.CRZF", 5691.0)]


def log(m):
    print("[pad] {}".format(m), flush=True)


def factor(n):
    f, d, m = [], 2, n
    while d * d <= m:
        while m % d == 0:
            f.append(d)
            m //= d
        d += 1
    if m > 1:
        f.append(m)
    return f


def next_composite(n, max_prime=7):
    """Smallest k >= n whose largest prime factor is <= max_prime (an FFT-friendly length)."""
    k = n
    while True:
        if max(factor(k)) <= max_prime:
            return k
        k += 1


def spectrum_batch_m(fmtse, x, y, m=None):
    """`fast_spectrum_batch` with the output grid `m` made a parameter instead of `= n`.

    Every line is the shipped function's, with `n` replaced by `m` in the three places that
    define the grid (the taper FFT length, both one-sided slices) and nowhere else. `l` is
    still derived from `m` exactly as upstream derives it, so the decimation stays exact.
    """
    n = fmtse.n
    if x.shape[0] != n or y.shape[0] != n:
        raise ValueError("x/y must have {} rows".format(n))
    if m is None:
        m = n
    if m < n:
        raise ValueError("m < n would alias the tapered traces; upstream uses datawrap for "
                         "that case and the batched path does not implement it")
    eps = np.finfo(float).eps

    l = m * int(np.ceil(2 * n / m))
    vec_sinc = np.concatenate(
        [[2 * fmtse.w], fmtse.vec_half_sinc, np.zeros(l - 2 * n + 1),
         fmtse.vec_half_sinc[::-1]])

    fx = np.fft.fft(x, n=l, axis=0)
    fy = np.fft.fft(y, n=l, axis=0)
    fxy = fx * np.conj(fy)
    z0 = np.fft.ifft(np.fft.fft(fxy, n=l, axis=0) * vec_sinc[:, None], n=l, axis=0)
    if l > m:
        z0 = z0[0:: l // m]
    z0 = z0[: m // 2 + 1]

    sx = fmtse.S[:, None, :] * x[:, :, None]
    sy = fmtse.S[:, None, :] * y[:, :, None]
    mmatx = np.fft.fft(sx, n=m, axis=0)[: m // 2 + 1]
    mmaty = np.fft.fft(sy, n=m, axis=0)[: m // 2 + 1]
    eigspec = mmatx * np.conj(mmaty)
    z1 = (eigspec[:, :, fmtse.index_plus].sum(axis=2)
          - eigspec[:, :, ~fmtse.index_plus].sum(axis=2))

    z = (z0 + z1) / fmtse.K
    if x is y:
        return _complex_floor(z, eps)
    return z


def reflect(onesided, m):
    """The port's corrected one-sided -> two-sided rule, on the GRID length m."""
    if m % 2 == 0:
        neg = np.conj(np.flip(onesided[1:-1]))
    else:
        neg = np.conj(np.flip(onesided[1:]))
    return np.concatenate([onesided, neg])


def crosscorr_m(fmtse, s1, s2, m):
    """`compute_crosscorr_mtc_fastmspec` on an m-point grid. S2-before-S1, as upstream."""
    a = _reshape_to_traces_by_samples(s1)
    b = _reshape_to_traces_by_samples(s2)
    sxx = spectrum_batch_m(fmtse, b, b, m)
    syy = spectrum_batch_m(fmtse, a, a, m)
    sxy = spectrum_batch_m(fmtse, b, a, m)
    coh = sxy / (np.sqrt(sxx) * np.sqrt(syy))
    coh = np.where(np.isnan(coh), 0, coh)
    return reflect(coh.sum(axis=1), m), coh.shape[1]


def rel_l2(a, b):
    d = np.linalg.norm(b)
    return float(np.linalg.norm(a - b) / d) if d > 0 else float("nan")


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


def windows(x, hours):
    win = int(hours * 3600)
    nwin = int(np.floor(24 / hours)) * 2 - 1
    n = win + 1
    out = np.zeros((nwin, n))
    for i in range(1, nwin + 1):
        b = int(win * 0.5 * (i - 1))
        e = b + n
        if e > x.size:
            b, e = x.size - n, x.size
        out[i - 1] = x[b:e]
    return out


def measure(cc, dist_km, expect_lag):
    n = cc.size
    lags = np.arange(n) - n // 2
    half = max(0.15 * expect_lag, 40.0)
    sig = np.abs(np.abs(lags) - expect_lag) <= half
    noi = np.abs(lags) >= min(expect_lag * 2.0 + 500.0, 0.45 * n)
    if sig.sum() == 0 or noi.sum() < 50:
        return {"snr": None, "peak_lag_s": None, "velocity_km_s": None}
    rms = float(np.sqrt(np.mean(cc[noi] ** 2)))
    k = int(np.argmax(np.abs(cc[sig])))
    tp = float(lags[sig][k])
    return {"snr": (float(np.abs(cc[sig])[k]) / rms if rms > 0 else None),
            "peak_lag_s": tp,
            "velocity_km_s": (dist_km / abs(tp)) if tp else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=15)
    ap.add_argument("--hours", type=float, default=6.0)
    ap.add_argument("--nw", type=float, default=10.8)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    log("preflight: {} passed, {} crossed".format(len(rep["passed"]), len(rep["crossed"])))

    n = int(a.hours * 3600) + 1
    res = {"preflight": rep, "n": n, "hours": a.hours, "nw": a.nw}
    log("N = {:,}  factors {}  NW = {}".format(
        n, "x".join(map(str, factor(n))), a.nw))

    t0 = time.time()
    fm = FastMultitaper(n, a.nw / n, CUTOFF, EPSILON)
    log("FastMultitaper built in {:.1f}s -- K={} r={}".format(time.time() - t0, fm.K, fm.r))

    # ---- 1. VALIDATE THE INSTRUMENT, both directions ---------------------------------------
    log("=" * 74)
    log("1. KNOWN-GOOD AND KNOWN-BAD, before anything is measured with it")
    rng = np.random.default_rng(0)
    xs = rng.standard_normal((n, 4))
    ys = rng.standard_normal((n, 4))
    ref_xy = fast_spectrum_batch(fm, xs, ys)
    got_xy = spectrum_batch_m(fm, xs, ys, m=n)
    ref_xx = fast_spectrum_batch(fm, xs, xs)
    got_xx = spectrum_batch_m(fm, xs, xs, m=n)
    good_xy = rel_l2(got_xy, ref_xy)
    good_xx = rel_l2(got_xx, ref_xx)
    bitwise = bool(np.array_equal(got_xy, ref_xy) and np.array_equal(got_xx, ref_xx))
    ybad = ys.copy()
    ybad[:, 0] *= (1 + 1e-9)
    bad = rel_l2(spectrum_batch_m(fm, xs, ybad, m=n), ref_xy)
    log("  known-good  m=n cross  rel L2 {:.3e}   auto rel L2 {:.3e}   bitwise {}".format(
        good_xy, good_xx, bitwise))
    log("  known-bad   1e-9 perturbation  rel L2 {:.3e}  -> {}".format(
        bad, "REJECTED" if bad > BITWISE_BAR else "*** NOT REJECTED, the check is blind ***"))
    res["instrument"] = {"rel_l2_cross_at_m_eq_n": good_xy,
                         "rel_l2_auto_at_m_eq_n": good_xx,
                         "bitwise_identical": bitwise,
                         "known_bad_rel_l2": bad,
                         "known_bad_rejected": bool(bad > BITWISE_BAR),
                         "bar": BITWISE_BAR}
    if not bitwise or bad <= BITWISE_BAR:
        log("  *** INSTRUMENT NOT VALIDATED -- stopping before it is used. ***")
        with open(os.path.join(a.out, "stage8_pad.json"), "w") as f:
            json.dump(res, f, indent=2, sort_keys=True, default=str)
        return 2

    # ---- 2. the candidate grids -------------------------------------------------------------
    log("=" * 74)
    log("2. CANDIDATE OUTPUT GRIDS -- cost, on 7 traces, measured not reasoned")
    cands = []
    for label, m in (("m = n (shipped)", n),
                     ("m = n-1 (drop the sample)", n - 1),
                     ("m = next composite >= n", next_composite(n)),
                     ("m = next pow2 >= n", 1 << int(np.ceil(np.log2(n)))),
                     ("m = next composite >= 2n", next_composite(2 * n)),
                     ("m = next pow2 >= 2n", 1 << int(np.ceil(np.log2(2 * n))))):
        if m < n:
            continue
        l = m * int(np.ceil(2 * n / m))
        cands.append({"label": label, "m": m, "l": l,
                      "largest_prime_factor_m": max(factor(m)),
                      "largest_prime_factor_l": max(factor(l)),
                      "decimation": l // m,
                      "linear_not_circular": bool(m >= 2 * n),
                      "max_lag_s": m // 2})
    xw = rng.standard_normal((n, 7))
    yw = rng.standard_normal((n, 7))
    seen = set()
    for c in cands:
        if c["m"] in seen:
            c["seconds_per_call"] = None
            continue
        seen.add(c["m"])
        spectrum_batch_m(fm, xw, yw, m=c["m"])          # warm
        t0 = time.time()
        for _ in range(2):
            spectrum_batch_m(fm, xw, yw, m=c["m"])
        c["seconds_per_call"] = (time.time() - t0) / 2
    base = next(c["seconds_per_call"] for c in cands if c["m"] == n)
    for c in cands:
        c["speedup_vs_shipped"] = (base / c["seconds_per_call"]
                                   if c["seconds_per_call"] else None)
        log("  {:<28} m={:<7,} l={:<7,} maxprime {:<6} dec {}  lags +/-{:<6,}  {}  {}".format(
            c["label"], c["m"], c["l"], c["largest_prime_factor_m"], c["decimation"],
            c["max_lag_s"], "LINEAR " if c["linear_not_circular"] else "circular",
            "{:.4f}s  x{:.2f}".format(c["seconds_per_call"], c["speedup_vs_shipped"])
            if c["seconds_per_call"] else "(duplicate m)"))
    res["candidates"] = cands

    # ---- 3. does it change the NCF? ---------------------------------------------------------
    log("=" * 74)
    log("3. THE NCF ON REAL DATA -- shipped grid against a padded one")
    pairs = pd.read_parquet(os.path.join(RUN, "pairs.parquet"))
    jobs = pd.read_parquet(os.path.join(RUN, "day_jobs.parquet"),
                           columns=["day_index", "station", "channel", "fill"])
    out = []
    grids = sorted({n, next_composite(2 * n)})
    for sa, sb, expect in PAIRS:
        m_ = pairs[((pairs.sta_a == sa) & (pairs.sta_b == sb))
                   | ((pairs.sta_a == sb) & (pairs.sta_b == sa))]
        if m_.empty:
            continue
        row = m_.iloc[0]
        dist = float(row.dist_km)
        ja = jobs[jobs.station == sa].set_index("day_index")
        jb = jobs[jobs.station == sb].set_index("day_index")
        common = sorted(set(ja.index) & set(jb.index))
        sel = sorted(sorted(common, key=lambda d: -(ja.fill[d] * jb.fill[d]))[: a.days])
        da = np.stack([windows(read_day(sa, ja.channel[d], d), a.hours) for d in sel])
        db = np.stack([windows(read_day(sb, jb.channel[d], d), a.hours) for d in sel])
        log("  --- {} - {}  {:.1f} km, expect {:.0f} s, {} days ---".format(
            sa, sb, dist, expect, len(sel)))
        e = {"sta_a": sa, "sta_b": sb, "dist_km": dist, "expect_lag_s": expect,
             "n_days": len(sel), "grids": {}}
        for m in grids:
            t0 = time.time()
            cs, cn = crosscorr_m(fm, da, db, m)
            cc = np.fft.fftshift(np.real(np.fft.ifft(cs / max(cn, 1))))
            mm = measure(cc, dist, expect)
            mm.update({"m": m, "seconds": round(time.time() - t0, 1), "coh_num": int(cn),
                       "linear_not_circular": bool(m >= 2 * n), "n_lags": int(cc.size)})
            e["grids"][str(m)] = mm
            log("    m={:<7,} {}  {:>6.1f}s  SNR {}  peak {} s  v {} km/s".format(
                m, "LINEAR " if m >= 2 * n else "circular", mm["seconds"],
                _f(mm["snr"]), _f(mm["peak_lag_s"], 0), _f(mm["velocity_km_s"], 3)))
        out.append(e)
    res["ncf"] = out

    with open(os.path.join(a.out, "stage8_pad.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    log("written to {}".format(os.path.join(a.out, "stage8_pad.json")))
    return 0


def _f(x, nd=2):
    return "n/a" if x is None else "{:.{}f}".format(x, nd)


if __name__ == "__main__":
    raise SystemExit(main())
