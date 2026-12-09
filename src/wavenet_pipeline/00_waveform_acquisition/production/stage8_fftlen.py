#!/usr/bin/env python
"""Can the cross-spectrum pad to a power of two? (PI question, 2026-12-08.)

THE SHORT ANSWER IS NO, AND THE REASON IS STRUCTURAL RATHER THAN AN OVERSIGHT.
This script proves it rather than asserting it, because "we could just pad" is exactly the
kind of claim that looks obviously true and silently returns the wrong spectrum.

WHAT `fast_spectrum_batch` ACTUALLY DOES (ccf_pipeline/fast_cross_spectrum.py:52-65):

    m = n
    l = m * ceil(2n/m)              -> 2n, always, since m == n
    fx = fft(x, n=l); fy = fft(y, n=l)
    z0 = ifft( fft(fx*conj(fy), n=l) * vec_sinc , n=l)
    if l > m: z0 = z0[0 :: l//m]    <-- THE CONSTRAINT
    z0 = z0[: n//2+1]

  * `l >= 2n` is the ordinary linear-convolution requirement: X*conj(Y) is the transform of
    a cross-correlation of support 2n-1, so anything shorter wraps around.
  * `z0[0 :: l//m]` is a DECIMATION IN FREQUENCY. Taking every (l/m)-th bin of an l-point
    grid yields the m-point grid **only when l is an exact multiple of m**. At l = 65,536
    and m = 21,601, `l//m` is 3, and bins 0, 3, 6 ... of a 65,536-point grid are the
    frequencies 0, 3/65536, 6/65536 ..., which are not k/21,601 for any k. The output is
    then not the spectrum of anything.
  * The taper term `fft(sx, n=n)` is a length-n DFT by definition and cannot be padded at
    all without moving the frequency grid.

  So EVERY FFT length in this path is n or a multiple of n. With n = 21,601 PRIME, every
  one of them carries 21,601 as a prime factor, and Bluestein's algorithm is unavoidable.
  **Padding is not a lever here. The window length is the only lever.**

This script: (1) prints the actual l the code computes, (2) demonstrates the known-bad case
numerically, (3) factors the candidate window lengths, (4) measures the END-TO-END per-pair
cost at each -- the earlier 31% figure was propagated analytically and is checked here.

    stage8_fftlen.py --out DIR
"""
import argparse
import json
import os
import sys
import time

import numpy as np

FASTMSPEC = os.environ.get(
    "FASTMSPEC_PY", "/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/python")
if FASTMSPEC not in sys.path:
    sys.path.insert(0, FASTMSPEC)

from ccf_pipeline.crosscorr_mtc import _coherency_stack          # noqa: E402
from ccf_pipeline.fast_cross_spectrum import (                   # noqa: E402
    fast_spectrum_batch, _complex_floor)
from thomson_multitaper import FastMultitaper                    # noqa: E402

NW = 22.21
CUTOFF, EPSILON = 1 - 1e-5, 1e-5
NWIN = 7


def log(m):
    print("[fftlen] {}".format(m), flush=True)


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


def fmt_factors(n):
    f = factor(n)
    if len(f) == 1:
        return "PRIME"
    from collections import Counter
    c = Counter(f)
    return " x ".join("{}^{}".format(p, e) if e > 1 else str(p)
                      for p, e in sorted(c.items()))


def spectrum_with_l(fmtse, x, y, l, auto=False):
    """`fast_spectrum_batch` with the FFT length forced, to show what padding would do."""
    n = fmtse.n
    eps = np.finfo(float).eps
    m = n
    vec_sinc = np.concatenate([[2 * fmtse.w], fmtse.vec_half_sinc,
                               np.zeros(l - 2 * n + 1), fmtse.vec_half_sinc[::-1]])
    if vec_sinc.size != l:                      # the kernel no longer tiles the grid
        vec_sinc = np.resize(vec_sinc, l)
    fx = np.fft.fft(x, n=l, axis=0)
    fy = np.fft.fft(y, n=l, axis=0)
    z0 = np.fft.ifft(np.fft.fft(fx * np.conj(fy), n=l, axis=0) * vec_sinc[:, None],
                     n=l, axis=0)
    if l > m:
        z0 = z0[0:: l // m]
    z0 = z0[: n // 2 + 1]
    sx = fmtse.S[:, None, :] * x[:, :, None]
    sy = fmtse.S[:, None, :] * y[:, :, None]
    mx = np.fft.fft(sx, n=n, axis=0)[: n // 2 + 1]
    my = np.fft.fft(sy, n=n, axis=0)[: n // 2 + 1]
    eig = mx * np.conj(my)
    ip = fmtse.index_plus
    z = (z0 + eig[:, :, ip].sum(axis=2) - eig[:, :, ~ip].sum(axis=2)) / fmtse.K
    return _complex_floor(z, eps) if auto else z


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    res = {}
    rng = np.random.default_rng(20261208)

    # ---- 1. what l the code computes, and whether a power of two is reachable -----------
    log("=" * 74)
    log("1. THE FFT LENGTHS THIS CODE USES, and whether padding is available")
    rows = []
    for hours in (3, 4, 6, 8, 12):
        win = hours * 3600
        for n in (win + 1, win):
            l = n * int(np.ceil(2 * n / n))
            pow2 = 1 << int(np.ceil(np.log2(2 * n)))
            rows.append({
                "window_hours": hours, "n": n, "inclusive": n == win + 1,
                "n_factors": fmt_factors(n), "l": l, "l_factors": fmt_factors(l),
                "next_pow2_ge_2n": pow2,
                "pow2_is_multiple_of_n": pow2 % n == 0,
            })
            log("  {:>2} h  n={:<7,} {:<22}  l=2n={:<8,} {:<24} pow2={:<8,} multiple of n? {}"
                .format(hours, n, fmt_factors(n), l, fmt_factors(l), pow2,
                        "YES" if pow2 % n == 0 else "no"))
    res["lengths"] = rows
    log("  -> a power of two is a multiple of n only when n is itself a power of two.")
    log("     n = hours*3600 (+1) never is. So `z0[0::l//m]` can never land on the")
    log("     n-point frequency grid with a power-of-two FFT.")

    # ---- 2. the known-bad demonstration --------------------------------------------------
    log("=" * 74)
    log("2. KNOWN-BAD: force l to the next power of two and compare")
    n = 6 * 3600 + 1
    t0 = time.time()
    fm = FastMultitaper(n, NW / n, CUTOFF, EPSILON)
    log("  FastMultitaper(N={:,}) built in {:.1f}s -- K={}, r={}".format(
        n, time.time() - t0, fm.K, fm.r))
    x = rng.standard_normal((n, NWIN))
    y = rng.standard_normal((n, NWIN))
    ref = fast_spectrum_batch(fm, x, y)
    good = spectrum_with_l(fm, x, y, 2 * n)
    bad_l = 1 << int(np.ceil(np.log2(2 * n)))
    bad = spectrum_with_l(fm, x, y, bad_l)

    def rel(u, v):
        return float(np.linalg.norm(u - v) / np.linalg.norm(u))
    r_good, r_bad = rel(ref, good), rel(ref, bad)
    log("  l = 2n   = {:>7,}  -> rel L2 vs the shipped function  {:.3e}".format(
        2 * n, r_good))
    log("  l = pow2 = {:>7,}  -> rel L2 vs the shipped function  {:.3e}  <-- WRONG".format(
        bad_l, r_bad))
    res["known_bad"] = {"n": n, "l_correct": 2 * n, "l_pow2": bad_l,
                        "rel_l2_correct": r_good, "rel_l2_pow2": r_bad}
    if not (r_good < 1e-12 < r_bad):
        log("  !! the demonstration did not separate the two cases; treat it as inconclusive")

    # ---- 3. end-to-end cost at the two candidate window lengths -------------------------
    log("=" * 74)
    log("3. END-TO-END PER-PAIR COST -- measured, not propagated")
    out = {}
    for n in (6 * 3600 + 1, 6 * 3600):
        t0 = time.time()
        fmt = FastMultitaper(n, NW / n, CUTOFF, EPSILON)
        t_build = time.time() - t0
        xx = rng.standard_normal((n, NWIN))
        yy = rng.standard_normal((n, NWIN))

        # hoisted per-station halves, so this times the PER-PAIR work only
        l = 2 * n
        fxx = np.fft.fft(xx, n=l, axis=0)
        fyy = np.fft.fft(yy, n=l, axis=0)
        sxx_ = fmt.S[:, None, :] * xx[:, :, None]
        syy_ = fmt.S[:, None, :] * yy[:, :, None]
        mx = np.fft.fft(sxx_, n=n, axis=0)[: n // 2 + 1]
        my = np.fft.fft(syy_, n=n, axis=0)[: n // 2 + 1]
        vec_sinc = np.concatenate([[2 * fmt.w], fmt.vec_half_sinc,
                                   np.zeros(l - 2 * n + 1), fmt.vec_half_sinc[::-1]])
        ip = fmt.index_plus

        def one_pair():
            fxy = fxx * np.conj(fyy)
            z0 = np.fft.ifft(np.fft.fft(fxy, n=l, axis=0) * vec_sinc[:, None],
                             n=l, axis=0)[0::2][: n // 2 + 1]
            eig = mx * np.conj(my)
            z = (z0 + eig[:, :, ip].sum(axis=2) - eig[:, :, ~ip].sum(axis=2)) / fmt.K
            return z

        one_pair()                                   # warm
        t0 = time.time()
        reps = 10
        for _ in range(reps):
            z = one_pair()
            _coherency_stack(z, z, z, n)
        per = (time.time() - t0) / reps
        out[n] = {"n": n, "factors": fmt_factors(n), "K": int(fmt.K), "r": int(fmt.r),
                  "build_s": t_build, "seconds_per_pair_day": per}
        log("  n={:<7,} {:<22} K={:<4} r={:<4} build {:>5.1f}s   "
            "**{:.4f}s per pair-day**".format(
                n, fmt_factors(n), fmt.K, fmt.r, t_build, per))

    a1, a0 = out[6 * 3600 + 1], out[6 * 3600]
    ratio = a1["seconds_per_pair_day"] / a0["seconds_per_pair_day"]
    log("  -> dropping the inclusive sample is {:.2f}x on the FULL per-pair cost".format(
        ratio))
    PAIR_DAYS = 151456025
    STATION_DAYS = 1782295
    OVERHEAD_H = (112 + 128)
    for k, v in (("21601", a1), ("21600", a0)):
        h = PAIR_DAYS * v["seconds_per_pair_day"] / 3600 + OVERHEAD_H
        v["whole_corpus_cpu_hours"] = round(h, 0)
        log("     n={}: whole corpus {:>8,.0f} CPU-hours".format(k, h))
    res["cost"] = out
    res["speedup_dropping_inclusive_sample"] = ratio
    res["pair_days"] = PAIR_DAYS
    res["station_days"] = STATION_DAYS

    with open(os.path.join(a.out, "fftlen.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True)
    log("=" * 74)
    log("CONCLUSION: padding to a power of two is not available -- the decimation")
    log("`z0[0::l//m]` requires l to be an exact multiple of the window length n.")
    log("The window length is the only lever, and it is a correctness decision.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
