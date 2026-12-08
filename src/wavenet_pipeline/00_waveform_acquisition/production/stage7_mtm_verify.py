#!/usr/bin/env python
"""Does hoisting FastMSPEC's per-station multitaper transform change the answer?

THE CHANGE UNDER TEST (Stage 7 ROUND 3). `fast_spectrum_batch` computes, for every call:

    fx     = fft(x, n=2N)                      <- depends on x ALONE
    mmatx  = fft(fmtse.S[:,None,:] * x[:,:,None], n=N)[:N//2+1]    <- x ALONE

and `compute_crosscorr_mtc_fastmspec` calls it three times per pair -- sxx(s2,s2),
syy(s1,s1), sxy(s2,s1). So under DAY-MAJOR iteration a station's transform is recomputed
once for every partner it has that day, and the hub degrees in this corpus reach 1,310.
Hoisting means: transform each active station ONCE per day, then every pair is the cheap
combine `mmatx * conj(mmaty)` summed over tapers. It is the 167x read-amplification
argument applied to COMPUTE rather than I/O, and Round 3 calls it the single
highest-value change to FastMSPEC for this use.

WHY IT IS VERIFIED BEFORE IT IS USED (PI, 2026-12-07). Hoisting is the same arithmetic
computed once instead of n times, so it ought to be bit-for-bit identical -- but "ought to"
is exactly the claim that has to be measured rather than asserted. Floating-point
summation order is not associative, `_complex_floor` depends on a GLOBAL max over the
array it is handed, and the auto-spectrum branch is selected by the `x is y` IDENTITY
check, not by value: three separate ways a reorganisation can quietly change the result.
The bar is the one the repo's own Octave verification already uses, ~1e-15 relative L2.

AND IT IS CHECKED IN BOTH DIRECTIONS (rule 14 / clause T4). A comparison that cannot fail
proves nothing, so the run ends by perturbing one station's hoisted transform by one part
in 1e-9 and requiring the SAME comparison to reject it. A checker earns trust with a
known-good and a known-bad case.

BOUNDED BY CONSTRUCTION (rule 13): a fixed, small number of stations, days and windows at
the real window length. It opens no shard and touches no production path.

    stage7_mtm_verify.py [--stations 6] [--days 2] [--window-hours 6] [--out DIR]
"""
import argparse
import json
import os
import sys
import time

import numpy as np

# The real package, in the real environment -- not a re-implementation of it (principle B).
FASTMSPEC = os.environ.get(
    "FASTMSPEC_PY", "/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/python")
if FASTMSPEC not in sys.path:
    sys.path.insert(0, FASTMSPEC)

from ccf_pipeline.crosscorr_mtc import (                      # noqa: E402
    compute_crosscorr_mtc_fastmspec, _coherency_stack, _reshape_to_traces_by_samples)
from ccf_pipeline.fast_cross_spectrum import (                # noqa: E402
    fast_spectrum_batch, _complex_floor)
from thomson_multitaper import FastMultitaper                 # noqa: E402

# The production constants, taken from the repo's own drivers rather than invented:
# `dispcurve_pick_batch/work_unit.py:45`.
WBAND, CUTOFF, EPSILON = 0.001, 1 - 1e-5, 1e-5
TOL_L2 = 1e-13          # the pass bar; Round 3 asks for ~1e-15 and we report what we get
PERTURB = 1e-9          # the known-bad injection, far above any rounding difference


def log(m):
    print("[mtm] {}".format(m), flush=True)


class StationTransform(object):
    """Everything in `fast_spectrum_batch` that depends on ONE station's windows.

    This is the hoist. `fx` and `mmatx` are computed here once per (station, day) and
    reused by every pair that station takes part in that day. `auto` is the station's own
    one-sided auto-spectrum, which is also per-station -- `sxx` and `syy` in the pair
    function are both auto-spectra and neither of them needs the partner at all.
    """

    def __init__(self, fmtse, x):
        self.fmtse = fmtse
        n = fmtse.n
        self.n = n
        self.l = n * int(np.ceil(2 * n / n))              # = 2n, the call convention
        self.x = x
        self.fx = np.fft.fft(x, n=self.l, axis=0)
        sx = fmtse.S[:, None, :] * x[:, :, None]
        self.mmat = np.fft.fft(sx, n=n, axis=0)[: n // 2 + 1]
        self.auto = None

    def perturb(self, scale):
        """Known-bad injection: a relative nudge the comparison MUST reject."""
        self.mmat = self.mmat * (1.0 + scale)
        self.auto = None


def vec_sinc_for(fmtse, l, n):
    return np.concatenate([[2 * fmtse.w], fmtse.vec_half_sinc,
                           np.zeros(l - 2 * n + 1), fmtse.vec_half_sinc[::-1]])


def combine(tx, ty, auto):
    """The per-PAIR remainder of `fast_spectrum_batch`, given two hoisted transforms.

    Every line below is `fast_spectrum_batch`'s, in its order, with only the two
    station-local transforms lifted out. `auto` reproduces the `x is y` branch by value
    rather than by object identity, because after hoisting the two operands are the same
    transform object and no longer the same array object.
    """
    fmtse = tx.fmtse
    n, l = tx.n, tx.l
    eps = np.finfo(float).eps
    vec_sinc = vec_sinc_for(fmtse, l, n)

    fxy = tx.fx * np.conj(ty.fx)
    z0 = np.fft.ifft(np.fft.fft(fxy, n=l, axis=0) * vec_sinc[:, None], n=l, axis=0)
    if l > n:
        z0 = z0[0:: l // n]
    z0 = z0[: n // 2 + 1]

    eigspec = tx.mmat * np.conj(ty.mmat)
    ip = fmtse.index_plus
    z1 = eigspec[:, :, ip].sum(axis=2) - eigspec[:, :, ~ip].sum(axis=2)
    z = (z0 + z1) / fmtse.K
    return _complex_floor(z, eps) if auto else z


def autospec(t):
    if t.auto is None:
        t.auto = combine(t, t, auto=True)
    return t.auto


def hoisted_pair(ta, tb, n_samples):
    """One pair's `coh_sum` / `coh_num` from two hoisted transforms.

    Argument order follows `compute_crosscorr_mtc_fastmspec` exactly, including its
    deliberate S2-before-S1 swap in the FastMspec branch: sxx = spec(s2,s2),
    syy = spec(s1,s1), sxy = spec(s2,s1), with s1 = a and s2 = b.
    """
    sxx = autospec(tb)
    syy = autospec(ta)
    sxy = combine(tb, ta, auto=False)
    return _coherency_stack(sxx, syy, sxy, n_samples)


def rel_l2(a, b):
    den = np.linalg.norm(a)
    return float(np.linalg.norm(a - b) / den) if den > 0 else float(np.linalg.norm(a - b))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stations", type=int, default=6)
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--window-hours", type=float, default=6.0)
    ap.add_argument("--dt", type=float, default=1.0)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    # The window length and count the PI settled on, derived the way FastMSPEC's own
    # `prepare_data.build_windows` derives them, not hardcoded.
    nwin = 1 if a.window_hours == 24 else int(np.floor(24 / a.window_hours)) * 2 - 1
    win_length = int(a.window_hours * 3600 / a.dt)
    n_samples = win_length + 1
    log("window {} h · {} windows/day · N = {:,} samples".format(
        a.window_hours, nwin, n_samples))

    rng = np.random.default_rng(20261208)
    data = {}
    for s in range(a.stations):
        # Noise-like, which is what an ambient-noise window is; the test is about
        # arithmetic equivalence, so the only requirement on the data is that it be
        # non-degenerate and identical between the two paths.
        data[s] = rng.standard_normal((a.days, nwin, n_samples))

    t0 = time.time()
    fmtse = FastMultitaper(n_samples, WBAND, CUTOFF, EPSILON)
    log("FastMultitaper built: K = {}, r = {} transition tapers, {:.1f}s".format(
        fmtse.K, fmtse.r, time.time() - t0))

    pairs = [(i, j) for i in range(a.stations) for j in range(i + 1, a.stations)]
    log("{} stations -> {} pairs".format(a.stations, len(pairs)))

    # ---- reference: the inline path, exactly as the repo ships it -------------------------
    t0 = time.time()
    ref = {}
    for (i, j) in pairs:
        r = compute_crosscorr_mtc_fastmspec(data[i], data[j], wband=WBAND,
                                            cutoff=CUTOFF, epsilon=EPSILON)
        ref[(i, j)] = (r.coh_sum, r.coh_num, r.taper_size)
    t_inline = time.time() - t0
    log("inline  : {} pairs in {:.1f}s".format(len(pairs), t_inline))

    # ---- hoisted: transform each station ONCE, then combine -------------------------------
    t0 = time.time()
    tr = {s: StationTransform(fmtse, _reshape_to_traces_by_samples(data[s]))
          for s in range(a.stations)}
    t_transform = time.time() - t0
    got = {}
    for (i, j) in pairs:
        got[(i, j)] = hoisted_pair(tr[i], tr[j], n_samples)
    t_hoist = time.time() - t0
    log("hoisted : {} transforms in {:.1f}s, {} pairs in {:.1f}s total".format(
        a.stations, t_transform, len(pairs), t_hoist))

    # ---- the comparison, per pair ---------------------------------------------------------
    worst, worst_pair, bitwise = 0.0, None, 0
    rows = []
    for (i, j) in pairs:
        cs_ref, num_ref, _ = ref[(i, j)]
        cs_got, num_got = got[(i, j)]
        if num_ref != num_got:
            raise SystemExit("coh_num differs for pair {}: {} vs {}".format(
                (i, j), num_ref, num_got))
        e = rel_l2(cs_ref, cs_got)
        if np.array_equal(cs_ref, cs_got):
            bitwise += 1
        rows.append({"pair": [i, j], "rel_l2": e, "coh_num": int(num_ref)})
        if e > worst:
            worst, worst_pair = e, (i, j)
    log("worst relative L2 over {} pairs: {:.3e}  (pair {})".format(
        len(pairs), worst, worst_pair))
    log("bitwise identical: {} of {}".format(bitwise, len(pairs)))

    # ---- KNOWN-BAD: the same comparison must REJECT a perturbed transform -----------------
    # Without this the "pass" above is unfalsifiable. Perturb one station by 1e-9 relative
    # and require every pair that touches it to fail the bar.
    tr[0].perturb(PERTURB)
    caught, touching = 0, 0
    bad_worst = 0.0
    for (i, j) in pairs:
        if 0 not in (i, j):
            continue
        touching += 1
        cs_ref, _, _ = ref[(i, j)]
        cs_bad, _ = hoisted_pair(tr[i], tr[j], n_samples)
        e = rel_l2(cs_ref, cs_bad)
        bad_worst = max(bad_worst, e)
        if e > TOL_L2:
            caught += 1
    log("known-bad: {} of {} perturbed pairs rejected, worst rel L2 {:.3e}".format(
        caught, touching, bad_worst))

    ok = worst <= TOL_L2 and caught == touching and touching > 0
    res = {
        "verdict": "PASS" if ok else "FAIL",
        "tolerance_rel_l2": TOL_L2,
        "worst_rel_l2": worst,
        "worst_pair": list(worst_pair) if worst_pair else None,
        "bitwise_identical_pairs": bitwise,
        "n_pairs": len(pairs),
        "n_stations": a.stations,
        "n_days": a.days,
        "windows_per_day": nwin,
        "window_hours": a.window_hours,
        "n_samples": n_samples,
        "fastmspec_K": int(fmtse.K),
        "fastmspec_r": int(fmtse.r),
        "wband": WBAND, "cutoff": CUTOFF, "epsilon": EPSILON,
        "seconds_inline": round(t_inline, 2),
        "seconds_hoisted_total": round(t_hoist, 2),
        "seconds_hoisted_transforms": round(t_transform, 2),
        "speedup": round(t_inline / t_hoist, 2) if t_hoist > 0 else None,
        "known_bad": {"perturbation": PERTURB, "pairs_touched": touching,
                      "pairs_rejected": caught, "worst_rel_l2": bad_worst},
        "per_pair": rows,
        "fastmspec_path": FASTMSPEC,
    }
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "mtm_hoist_verification.json"), "w") as f:
            json.dump(res, f, indent=2, sort_keys=True)
    print(json.dumps({k: v for k, v in res.items() if k != "per_pair"},
                     indent=2, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
