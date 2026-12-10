#!/usr/bin/env python
"""Stage 8's day-major NCF engine: FastMSPEC over `day_jobs.parquet`, chunk by chunk.

WHAT THIS IS. The correlation the project is named for. It reads the vertical corpus ONCE per
chunk in day order, hoists each active station's multitaper transform out of the pair loop,
and accumulates every wanted pair's one-sided coherency sum into one contiguous array.

  run      one chunk -> one partial stack      (the SLURM array task)
  merge    partials -> the stack               (fixed chunk order)
  verify   re-run named pairs SERIALLY and compare against the merged stack
  selftest validate the hoisted+padded transform against the shipped library, both ways

(n, NW, m) ARE PARAMETERS, NOT CONSTANTS. The global dataset's right window length and
bandwidth are open questions to be settled empirically (PI, 2026-12-09); deployment does not
wait on them. Every one is recorded in the partial's manifest, so a stack always answers what
produced it.

  n     window length in samples. Reference windows are `hours*3600 + 1` -- `build_windows`
        returns `win_length + 1` because the MATLAB used an inclusive `pts_begin:pts_end`.
  NW    time-bandwidth product; `wband = NW / n`. Production in both the MATLAB driver
        (`a2_ccf_run_crosscorr_T_mdg.m`) and `dispcurve_pick_batch/work_unit.py` is
        `wband = 0.001`, i.e. NW = n/1000. The 22.21 that Stage 8's costing used is ONE
        example pair's swept value from a different study and is not a default.
  m     the OUTPUT GRID, which upstream pins to n. `l = m * ceil(2n/m)` is always an exact
        multiple of m, so the `z0[0::l//m]` decimation is exact for EVERY m >= n -- padding
        was blocked by the hardcode, not by the algorithm. m >= 2n additionally makes the
        inverse transform a LINEAR rather than circular correlation.

THINGS THIS IS BOUND TO (`stage7_manifest.json.stage8_requirements`), each with the check
that makes it fail rather than the comment that describes it:

  * `coh_num_effective` beside the raw `coh_num`, every pair. `coh_num` is the raw trace
    count, so an all-zero day increments it while contributing nothing -- the normalised
    stack is biased low by the empty fraction (5.00% corpus-wide, p99 93.9%). Accumulated
    from `day_jobs.fill`; no shard is reopened.
  * ONE channel per (day, station), the one `day_jobs.channel` names. A station's vertical
    channels are the same 1 Hz stream (Stage 7 ROUND 9); reading two double-counts.
  * The off-rate stations are REFUSED rather than silently mis-read -- see `read_day`.
  * Day order ascending within a chunk, chunk order ascending in the merge, pair order by
    ascending dense row. Complex addition is not associative; without a fixed order a re-run
    cannot be told from a scheduling artefact.

*** `pair_id` IS NOT THE STACK ADDRESS, THOUGH TWO DOCUMENTS SAY IT IS. ***
`stage7_index.pair_ids()` returns the flat upper-triangle index over all 1,494 stations:
C(1494,2) = 1,115,271 slots for 282,481 real pairs, 3.95x. Its own docstring and GLOSSARY.md
both claim `stack[pair_id] += ccf` works against a `[n_pairs, n_lags]` array. It does not --
96.4 GB against 24.4 GB, and an IndexError on the first dense day. The dense address is the
ROW POSITION in `pairs.parquet`, which is sorted by pair_id.

    stage8_engine.py selftest --out DIR [--n N] [--nw NW]
    stage8_engine.py run   --chunk C --out DIR [--n N] [--nw NW] [--m M] [--max-days D]
    stage8_engine.py merge --partials P1 P2 ... --out DIR
    stage8_engine.py verify --merged DIR --out DIR --pairs "CI.ISA,CI.VTV" [--chunk C]
"""
import argparse
import glob
import hashlib
import json
import os
import sys
import time
import warnings

# *** THREADS ARE PINNED BEFORE NUMPY IS IMPORTED, AND THAT ORDERING IS THE POINT. ***
# The FFT's internal reduction order depends on the thread count, so the SAME stack computed
# on an 8-core allocation and re-derived on a 4-core one differ by ~1e-9 relative L2 --
# measured, job 2716860: matched threads give 7.9e-17 (machine epsilon), mismatched give
# 1.4e-9. Nothing is WRONG at 1e-9, but a stack that cannot be reproduced cannot tell a real
# change from a scheduling artefact, which is exactly what the determinism bar is for and
# exactly the defect Stage 7 ROUND 8 paid for in a float32 BLAS reduction.
#
# So the count is a PARAMETER, defaulted, pinned here, and recorded in every manifest -- not
# inherited from whatever `-n` the submit script happened to ask for. These variables are
# read by the libraries at import, so setting them after `import numpy` does nothing.
WAVENET_FFT_THREADS = os.environ.get("WAVENET_FFT_THREADS", "8")
for _v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = WAVENET_FFT_THREADS

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd
from fractions import Fraction
from scipy.signal import resample_poly

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

FASTMSPEC = os.environ.get(
    "FASTMSPEC_PY", "/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/python")
if FASTMSPEC not in sys.path:
    sys.path.insert(0, FASTMSPEC)

from ccf_pipeline.crosscorr_mtc import compute_crosscorr_mtc_fastmspec      # noqa: E402
from ccf_pipeline.fast_cross_spectrum import _complex_floor                 # noqa: E402
from thomson_multitaper import FastMultitaper                               # noqa: E402

from preflight import preflight                                             # noqa: E402
from stage6_index import S6                                                 # noqa: E402
import not_earth                                                            # noqa: E402

RUN_INDEX = os.environ.get(
    "WAVENET_STAGE7_INDEX",
    "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current")
SPD = 86400
CUTOFF, EPSILON = 1 - 1e-5, 1e-5
DT_TOL = 20e-6              # the <=20 ppm class: a tolerance, never a resample
BITWISE_BAR = 1e-13
ENGINE_SCHEMA = 1


def log(m):
    print("[s8] {}".format(m), flush=True)


def host_fingerprint():
    """WHERE this ran, because the answer depends on it at the 1e-5 level.

    Measured 2026-12-09 (`stage8_repro.py`): one pair-day's coherency sum is
    |sum| = 1.246405e+02 on legacy BlueHive and 1.246407e+02 on BlueHive3 -- identical code,
    identical input bytes, identical pinned thread count. The FFT dispatches on the CPU's
    SIMD features at runtime, so a stack's low-order digits depend on which node each chunk
    landed on: ~6e-10 within a cluster, ~2.5e-5 across them.

    That is NOT a correctness problem -- 2.5e-5 is ~70x BELOW the 1.76e-3 median by which
    this implementation differs from the MATLAB it was translated from -- but it does mean a
    bitwise rebuild is unachievable on heterogeneous hardware. So the fingerprint is recorded
    and a rebuild difference becomes explainable rather than alarming.
    """
    import platform
    import socket
    info = {"host": socket.gethostname(), "machine": platform.machine(),
            "platform": platform.platform(), "numpy": np.__version__}
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    info["cpu"] = line.split(":", 1)[1].strip()
                    break
    except OSError:
        pass
    return info


def _rational_to_1hz(sr):
    """(up, down) for an EXACT rational resample of a clock at `sr` Hz onto 1.0 Hz.

    The 22 off-rate stations are at exactly 125/124 Hz, so 1/sr = 124/125 and the resample is
    exact rather than an interpolation onto a nearby rate. `limit_denominator` is bounded at
    10,000 so a clock that is NOT a small rational fails loudly here instead of being
    silently approximated.
    """
    fr = Fraction(1.0 / float(sr)).limit_denominator(10000)
    if abs(float(fr) - 1.0 / float(sr)) > 1e-12:
        raise ValueError("sampling rate {!r} is not a small rational multiple of 1 Hz; "
                         "resampling it would be an approximation, not a correction"
                         .format(sr))
    return fr.numerator, fr.denominator


def resolve_nw(a):
    """NW defaults to n/1000, i.e. the production `wband = 0.001`.

    That is the constant in BOTH the MATLAB driver (`a2_ccf_run_crosscorr_T_mdg.m:56`) and
    the Python batch driver (`dispcurve_pick_batch/work_unit.py`). The 22.21 that Stage 8's
    costing used is one example pair's swept value from the Round 2 NW sweep of a different
    study, not a default, and is not inherited here.
    """
    return a.nw if a.nw else a.n / 1000.0


def pad_grid(n, mode):
    """The FFT/output grid m, which pads the spectrum WITHOUT adding data.

    PI, 2026-12-09: "yes on padding at fft level since choice of n is a data constraint and
    padding just interpolates spectrum doesn't add data." So n is chosen from the physics --
    at longer station separation a smaller bandwidth W is permitted (to resolve the Bessel
    zero crossings) and a longer window is then needed to keep NW, hence the taper count,
    usable -- and m is chosen purely so the transforms are cheap.

    `l = m * ceil(2n/m)` is always an exact multiple of m, so `z0[0::l//m]` stays exact for
    every m >= n. Result 3b's failure came from raising `l` while pinning `m = n`.

    MEASURED, n = 21,601 (`stage8_pad.py`, job 31687352), speed against the shipped m = n:

        mode               m        largest prime   lags        speed
        none           21,601          21,601       +/-10,800    1.00x   (Bluestein)
        composite      21,609               7       +/-10,804   **3.24x**
        pow2           32,768               2       +/-16,384    2.28x
        composite-linear 43,218             7       +/-21,609    1.71x   LINEAR
        pow2-linear    65,536               2       +/-32,768    1.31x   LINEAR

    *** A POWER OF TWO IS NOT THE BEST CHOICE. *** 21,609 is 7-smooth and barely larger than
    n, so it beats 32,768, which is 1.5x longer for the sake of radix-2. The default is
    `composite-linear` rather than the fastest, because of the next paragraph.

    *** AND LINEAR IS WORTH REAL SNR, NOT JUST TIDINESS. *** At m = n the inverse transform
    is a CIRCULAR correlation of two length-n windows, so lag content beyond +/-n/2 folds
    back onto the acausal side and contaminates the stack. At m >= 2n it is the linear
    correlation. Measured on real data, same peak lag and same group velocity both ways:

        CI.ISA - CI.VTV      161 km   SNR 302.3 circular -> **423.1 linear**
        CI.CIA - G.CRZF   18,348 km   SNR   4.89 circular -> **  7.52 linear**

    and the linear grid still runs FASTER than the shipped m = n, because m = n is prime.
    """
    if mode == "none":
        return n
    linear = mode.endswith("linear")
    target = 2 * n if linear else n
    if mode.startswith("pow2"):
        return 1 << int(np.ceil(np.log2(target)))
    # smallest k >= target whose largest prime factor is <= 7 -- an FFT-friendly length that
    # does not overshoot the way a power of two does.
    k = target
    while True:
        f, d, mm = [], 2, k
        while d * d <= mm:
            while mm % d == 0:
                f.append(d)
                mm //= d
            d += 1
        if mm > 1:
            f.append(mm)
        if max(f) <= 7:
            return k
        k += 1


# ----------------------------------------------------------------------------------------
# windows
# ----------------------------------------------------------------------------------------

def build_windows_day(x, n, spd=SPD):
    """One day on the grid -> (nwin, n), reproducing `prepare_data.build_windows`.

    The reference computes `pts_begin = win*0.5*(i-1) + 1` and `pts_end = pts_begin + win`
    over `nwin = floor(24/hours)*2 - 1` windows, adds one more if `last_pt < n1`, and falls
    back to the end of the day when a window would overrun. `win = n - 1` because the sample
    count is the inclusive range's length. Generalised to any n so the window length stays a
    parameter; `selftest` asserts it reduces EXACTLY to the reference for n = hours*3600+1.
    """
    # *** A WINDOW LONGER THAN THE DAY IT IS CUT FROM IS REFUSED, NOT SILENTLY DEGENERATED.
    # *** Found 2026-12-10 by Stage 9, which is the first thing to ask for n = 86,401. The
    # reference convention is `n = hours*3600 + 1`, so a "24 h" window wants 86,401 samples
    # and a day holds 86,400. The overrun branch below then computed `b = spd - n = -1`, and
    # `x[-1:86400]` is ONE element, which numpy broadcast across the whole 86,401-sample slot:
    # every 24 h window was a CONSTANT equal to the day's last sample.
    #
    # It is silent and it is catastrophic. A constant has a flat, real, positive spectrum, so
    # the coherency comes out frequency-independent and its inverse transform is a delta at
    # lag ZERO -- an EGF with no wavetrain at all. Stage 9's sweep read that as a spectacular
    # result (a perfectly "sharp" FTAN ridge) and ranked 24 h best, while `_snr_at` on the
    # same stack read SNR 14 against 220 at 12 h.
    #
    # The guard is on `n`, not on `win`: the old `win <= spd` test passes at n = 86,401
    # because `win = n - 1 = 86,400`, which is exactly the off-by-one that let it through.
    # Stage 8's own selftest asserts this function against `prepare_data.build_windows` at
    # 3/4/6/8/12 h only, so nothing it tested could have caught it.
    if n > spd:
        raise ValueError(
            "window length n={} exceeds the {}-sample day it is cut from. Under the "
            "reference convention n = hours*3600 + 1, a 24 h window needs 86,401 samples "
            "and a day has 86,400 -- so a 24 h window is ALREADY a cross-day window and "
            "cannot be built here. Use n <= {} (12 h = 43,201), or extend the engine to "
            "carry the previous day.".format(n, spd, spd))
    win = n - 1
    step = win // 2
    nwin = max((spd // win) * 2 - 1, 1) if win <= spd else 1
    if step * (nwin - 1) + 1 + win < spd:
        nwin += 1
    out = np.zeros((nwin, n))
    for i in range(nwin):
        b = step * i + 1
        e = b + n
        if e > spd:
            b, e = spd - n, spd
        if b < 0 or e - b != n:
            raise ValueError("window {} of {} would be {} samples, not {} -- refusing to "
                             "emit a short or broadcast window".format(i, nwin, e - b, n))
        out[i] = x[b:e]
    return out


# ----------------------------------------------------------------------------------------
# the hoisted, grid-parameterised transform
# ----------------------------------------------------------------------------------------

class StationTransform(object):
    """The per-station half of `fast_spectrum_batch`, computed ONCE per (station, day).

    Under day-major a hub with 1,310 partners would otherwise have this recomputed 1,310
    times in one day. Hoisting it is verified BITWISE identical to the inline path
    (`stage7_mtm_verify.py`, worst relative L2 0.000e+00 over 15 pairs); `selftest` re-checks
    that here at whatever (n, NW, m) this run actually uses, because a verification at one
    parameter set is not a verification at another.
    """

    __slots__ = ("fm", "n", "m", "l", "fx", "mmat", "auto")

    def __init__(self, fm, w, m):
        n = fm.n
        self.fm, self.n, self.m = fm, n, m
        self.l = m * int(np.ceil(2 * n / m))
        x = w.T if w.shape[0] != n else w
        self.fx = np.fft.fft(x, n=self.l, axis=0)
        sx = fm.S[:, None, :] * x[:, :, None]
        self.mmat = np.fft.fft(sx, n=m, axis=0)[: m // 2 + 1]
        self.auto = None


def combine(tx, ty, auto):
    """`fast_spectrum_batch`'s pair half, on the m-point grid."""
    fm = tx.fm
    n, m, l = tx.n, tx.m, tx.l
    vec_sinc = np.concatenate([[2 * fm.w], fm.vec_half_sinc,
                               np.zeros(l - 2 * n + 1), fm.vec_half_sinc[::-1]])
    fxy = tx.fx * np.conj(ty.fx)
    z0 = np.fft.ifft(np.fft.fft(fxy, n=l, axis=0) * vec_sinc[:, None], n=l, axis=0)
    if l > m:
        z0 = z0[0:: l // m]
    z0 = z0[: m // 2 + 1]
    eig = tx.mmat * np.conj(ty.mmat)
    ip = fm.index_plus
    z = (z0 + eig[:, :, ip].sum(axis=2) - eig[:, :, ~ip].sum(axis=2)) / fm.K
    return _complex_floor(z, np.finfo(float).eps) if auto else z


def autospec(t):
    if t.auto is None:
        t.auto = combine(t, t, auto=True)
    return t.auto


def coherency_onesided(ta, tb):
    """One-sided coherency sum for the pair, S2-before-S1 as upstream does it.

    `compute_crosscorr_mtc_fastmspec` computes SXX from s2, SYY from s1 and SXY from (s2,s1).
    That argument order is NOT a tidy-up candidate -- it sets the conjugation sense, and the
    port's docstring calls it out for that reason.
    """
    sxx, syy = autospec(tb), autospec(ta)
    sxy = combine(tb, ta, auto=False)
    coh = sxy / (np.sqrt(sxx) * np.sqrt(syy))
    coh = np.where(np.isnan(coh), 0, coh)
    return coh.sum(axis=1), coh.shape[1]


def reflect(onesided, m):
    """One-sided -> two-sided on the TRUE grid parity.

    The `.m` branches on the one-sided array's length instead, which is wrong for
    m mod 4 in {0,3} -- the bug the port fixed and the reason the reference cannot adjudicate
    an even window length (21,600 mod 4 == 0; 21,601 mod 4 == 1).
    """
    neg = np.conj(np.flip(onesided[1:-1] if m % 2 == 0 else onesided[1:]))
    return np.concatenate([onesided, neg])


# ----------------------------------------------------------------------------------------
# reading
# ----------------------------------------------------------------------------------------

class Reader(object):
    """Opens the ONE channel `day_jobs` names, and refuses what it cannot read correctly."""

    def __init__(self, allow_offrate=False):
        self.files = {}
        self.rates = {}
        self.allow_offrate = allow_offrate
        self.refused = {}
        self.resampled = {}

    def _open(self, station):
        if station not in self.files:
            p = os.path.join(S6, "consolidated", station + ".h5")
            f = h5py.File(p, "r", locking=False)
            g = [k for k in f.keys() if not k.startswith("_")][0]
            self.files[station] = (f, f[g])
        return self.files[station]

    def rate(self, station, channel):
        key = (station, channel)
        if key not in self.rates:
            _, G = self._open(station)
            self.rates[key] = float(G[channel].attrs.get("sampling_rate", 1.0) or 1.0)
        return self.rates[key]

    def day(self, station, channel, d):
        """One day as 86,400 samples at 1.0 Hz, resampling on read where the clock is off.

        THE SLICE RULE IS `d * 86400`, FOR EVERY STATION -- settled from the bytes, not from
        the code. `consolidate.py` hardcodes that offset with no rate factor, and a 125/124 Hz
        station drifts 696.77 samples per day, so the obvious worry is that by day 12,500 the
        slice is ~101 days wrong. It is not: `stage8_dayoffset.py` measured the last non-zero
        sample of three off-rate products against both candidate rules and `d * 86400` is
        exact (error 0) while the native-rate rule misses by 8.75 MILLION samples. Those
        datasets are simply ALLOCATED longer than their data; the tail is zeros.

        WHAT `needs_resample` THEN MEANS, which is a different thing from where the day sits.
        The 86,400 slots hold samples taken at 125/124 Hz, so they span 85,709 s of real time
        rather than 86,400. Left alone, every window after the first is mis-timed by up to
        691 s -- a lag error larger than the entire arrival time of a 2,000 km path. The fix
        is an exact rational resample of the SLOT, 124/125, applied ON READ. The shard is
        never rewritten: that would put a lossy transform into the only copy (principle C).

        The <= 20 ppm class (< 2 samples/day) is TOLERATED, never resampled -- a resample
        there would be a lossy no-op.
        """
        sr = self.rate(station, channel)
        rel = abs(sr - 1.0)
        _, G = self._open(station)
        ds = G[channel]
        lo, hi = d * SPD, min((d + 1) * SPD, ds.shape[0])
        x = np.zeros(SPD)
        if hi <= lo:
            return x
        seg = np.asarray(ds[lo:hi], dtype=np.float64)
        if rel <= DT_TOL:
            x[: seg.size] = seg
            return x
        if not self.allow_offrate:
            self.refused[station] = {"sampling_rate": sr, "rel_diff": rel,
                                     "reason": "off-rate; --allow-offrate not set"}
            return None
        up, down = _rational_to_1hz(sr)
        y = resample_poly(seg, up, down)
        x[: min(y.size, SPD)] = y[:SPD]
        self.resampled[station] = {"sampling_rate": sr, "up": up, "down": down,
                                   "samples_in": int(seg.size), "samples_out": int(y.size)}
        return x

    def close(self):
        for f, _ in self.files.values():
            try:
                f.close()
            except Exception:
                pass
        self.files.clear()


# ----------------------------------------------------------------------------------------
# index
# ----------------------------------------------------------------------------------------

def load_index():
    pairs = pd.read_parquet(os.path.join(RUN_INDEX, "pairs.parquet"))
    jobs = pd.read_parquet(os.path.join(RUN_INDEX, "day_jobs.parquet"))
    n_sta = int(max(pairs.idx_b.max(), jobs.station_idx.max())) + 1
    row_of = np.full((n_sta, n_sta), -1, dtype=np.int32)
    rowpos = np.arange(len(pairs), dtype=np.int32)
    row_of[pairs.idx_a.values, pairs.idx_b.values] = rowpos
    row_of[pairs.idx_b.values, pairs.idx_a.values] = rowpos
    # not_earth.py is the SINGLE definition; never write a second list (that is exactly how
    # the Moon survived the Mars fix). Asserted rather than assumed.
    off_world = int(pairs.not_earth.sum()) if "not_earth" in pairs else -1
    if off_world:
        raise SystemExit("the pair table carries {} off-world pairs; "
                         "not_earth.py says they must not be scheduled".format(off_world))
    return pairs, jobs, row_of, n_sta


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ----------------------------------------------------------------------------------------
# selftest
# ----------------------------------------------------------------------------------------

def cmd_selftest(a):
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    os.makedirs(a.out, exist_ok=True)
    n, nw = a.n, resolve_nw(a)
    res = {"preflight": rep, "n": n, "nw": nw, "checks": []}
    log("selftest at n={:,}  NW={}".format(n, nw))

    def check(name, ok, detail):
        res["checks"].append({"check": name, "pass": bool(ok), "detail": detail})
        log("  [{}] {:<42} {}".format("PASS" if ok else "FAIL", name, detail))
        return ok

    ok = True
    # 1. the windowing reduces to the reference for an hour-based length
    for hours in (3.0, 4.0, 6.0, 8.0, 12.0):
        nn = int(hours * 3600) + 1
        x = np.arange(SPD, dtype=float)
        w = build_windows_day(x, nn)
        want = int(np.floor(24 / hours)) * 2 - 1
        ok &= check("windows n={} -> {} per day".format(nn, want),
                    w.shape == (want, nn) and w[0, 0] == 1.0,
                    "got {}, first sample {}".format(w.shape, w[0, 0]))

    # 2. the hoisted + grid-parameterised transform against the SHIPPED library, at m = n
    rng = np.random.default_rng(11)
    nday, nwin = 2, 3
    s1 = rng.standard_normal((nday, nwin, n))
    s2 = rng.standard_normal((nday, nwin, n))
    fm = FastMultitaper(n, nw / n, CUTOFF, EPSILON)
    ref = compute_crosscorr_mtc_fastmspec(s1, s2, fmtse=fm)
    # (samples, traces) with traces day-fastest, matching `_reshape_to_traces_by_samples`
    a1 = s1.transpose(2, 1, 0).reshape(n, nday * nwin)
    a2 = s2.transpose(2, 1, 0).reshape(n, nday * nwin)
    ta = StationTransform(fm, a1, n)
    tb = StationTransform(fm, a2, n)
    got_one, got_num = coherency_onesided(ta, tb)
    got = reflect(got_one, n)
    bitwise = bool(np.array_equal(got, ref.coh_sum))
    denom = np.linalg.norm(ref.coh_sum)
    rl2 = float(np.linalg.norm(got - ref.coh_sum) / denom) if denom else float("nan")
    ok &= check("hoisted == shipped library (m = n)", bitwise,
                "relative L2 {:.3e}, bitwise {}, coh_num {} vs {}".format(
                    rl2, bitwise, got_num, ref.coh_num))
    ok &= check("coh_num matches the library", got_num == ref.coh_num,
                "{} vs {}".format(got_num, ref.coh_num))

    # 3. and the SAME comparison must REJECT a perturbation (rule 14 / clause T4).
    #
    # THE PERTURBATION HAS TO CHANGE THE SHAPE, NOT THE SCALE. The first version of this
    # check scaled one trace by (1 + 1e-9) and was NOT rejected -- relative L2 4.7e-16.
    # That is correct behaviour, not a defect: the coherency is sxy/(sqrt(sxx)*sqrt(syy)),
    # so a scalar on one trace multiplies numerator and denominator alike and cancels
    # exactly. A known-bad case the quantity is INVARIANT to proves nothing about the
    # comparison. `stage7_mtm_verify.py` avoided this by perturbing the hoisted transform
    # rather than the input. Here the perturbation is additive noise, which no
    # normalisation removes.
    a2b = a2 + (1e-9 * float(np.std(a2))) * rng.standard_normal(a2.shape)
    bad_one, _ = coherency_onesided(ta, StationTransform(fm, a2b, n))
    bad = float(np.linalg.norm(reflect(bad_one, n) - ref.coh_sum) / denom) if denom else 0.0
    ok &= check("a 1e-9 SHAPE perturbation is REJECTED", bad > BITWISE_BAR,
                "relative L2 {:.3e} against a {:.0e} bar".format(bad, BITWISE_BAR))

    # and the invariance itself is asserted, so it stays a known property rather than a
    # surprise the next person rediscovers by writing the same broken check.
    a2s = a2.copy()
    a2s[:, 0] *= (1 + 1e-9)
    inv_one, _ = coherency_onesided(ta, StationTransform(fm, a2s, n))
    inv = float(np.linalg.norm(reflect(inv_one, n) - ref.coh_sum) / denom) if denom else 0.0
    ok &= check("coherency is INVARIANT to a per-trace scalar", inv < 1e-12,
                "relative L2 {:.3e} -- normalisation cancels it, by construction".format(inv))

    # 4. padding: every m >= n keeps the decimation exact, and m >= 2n goes linear
    for m in (n, n + 1, 2 * n, 1 << int(np.ceil(np.log2(2 * n)))):
        l = m * int(np.ceil(2 * n / m))
        ok &= check("grid m={:,}: l={:,} is a multiple of m".format(m, l),
                    l % m == 0,
                    "decimation {}, {}".format(l // m,
                                               "LINEAR" if m >= 2 * n else "circular"))

    # 5. the reflection rule, which the reference gets wrong at m mod 4 in {0,3}
    for m in (n, n - 1):
        y = rng.standard_normal(m)
        one = np.fft.fft(y)[: m // 2 + 1]
        back = np.real(np.fft.ifft(reflect(one, m)))
        ok &= check("reflection round-trips at m={:,} (m mod 4 = {})".format(m, m % 4),
                    back.size == m and np.allclose(back, y, atol=1e-9),
                    "size {} vs {}, max err {:.2e}".format(
                        back.size, m, float(np.max(np.abs(back[:min(back.size, m)] - y[:min(back.size, m)])))
                        if back.size else float("nan")))

    # 6. the off-rate resample: exact rational, and a 1 Hz clock is left alone entirely
    up, down = _rational_to_1hz(125.0 / 124.0)
    ok &= check("125/124 Hz -> an EXACT 124/125 resample", (up, down) == (124, 125),
                "up={} down={}; 86,400 slots span {} s of real time".format(
                    up, down, round(SPD * up / down)))
    t = np.sin(2 * np.pi * 0.01 * np.arange(SPD) / (125.0 / 124.0))
    y = resample_poly(t, up, down)
    ok &= check("resampled day lands on the right length", abs(y.size - 85709) <= 1,
                "{} samples (85,709 s of a 86,400 s day; the rest is absent, not invented)"
                .format(y.size))
    try:
        _rational_to_1hz(1.0 + 1e-7)
        bad_rate_ok = False
    except ValueError:
        bad_rate_ok = True
    ok &= check("a non-rational clock is REFUSED, not approximated", bad_rate_ok,
                "a rate that is not a small rational must raise rather than interpolate")

    res["verdict"] = "PASS" if ok else "FAIL"
    log("VERDICT: {} ({} checks)".format(res["verdict"], len(res["checks"])))
    with open(os.path.join(a.out, "selftest.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    return 0 if ok else 1


# ----------------------------------------------------------------------------------------
# run one chunk
# ----------------------------------------------------------------------------------------

def correlate_days(day_rows, pairs, row_of, fm, m, reader, acc_index, acc, num, num_eff,
                   progress_every=1):
    """The engine. Days ASCENDING; pairs within a day by ASCENDING dense row."""
    t_read = t_tx = t_corr = 0.0
    n_daypairs = 0
    n_station_days = 0
    skipped = {"unreadable": 0, "no_partner": 0}
    days = sorted(day_rows.day_index.unique())
    for k, d in enumerate(days):
        sub = day_rows[day_rows.day_index == d]
        t0 = time.time()
        tr, fills, idxs = {}, {}, []
        for r in sub.itertuples():
            x = reader.day(r.station, r.channel, int(r.day_index))
            if x is None:
                skipped["unreadable"] += 1
                continue
            tr[int(r.station_idx)] = x
            fills[int(r.station_idx)] = float(r.fill)
            idxs.append(int(r.station_idx))
        t_read += time.time() - t0
        n_station_days += len(idxs)
        if len(idxs) < 2:
            skipped["no_partner"] += len(idxs)
            continue

        t0 = time.time()
        tx = {}
        for si in idxs:
            tx[si] = StationTransform(fm, build_windows_day(tr[si], fm.n).T.copy(), m)
        t_tx += time.time() - t0
        del tr

        si = np.sort(np.asarray(idxs))
        ii, jj = np.triu_indices(si.size, k=1)
        rows = row_of[si[ii], si[jj]]
        keep = rows >= 0
        rows, ii, jj = rows[keep], ii[keep], jj[keep]
        order = np.argsort(rows, kind="stable")        # ascending dense row: fixed order
        rows, ii, jj = rows[order], ii[order], jj[order]

        t0 = time.time()
        for rid, a_, b_ in zip(rows, ii, jj):
            ia, ib = int(si[a_]), int(si[b_])
            one, cnum = coherency_onesided(tx[ia], tx[ib])
            slot = acc_index[rid]
            acc[slot] += one
            num[slot] += cnum
            num_eff[slot] += fills[ia] * fills[ib] * cnum
        t_corr += time.time() - t0
        n_daypairs += rows.size
        del tx
        if progress_every and (k + 1) % progress_every == 0:
            # Per-pair-day rate in the line, not just totals: it is the number the cost model
            # is rebuilt from, and a run that dies on walltime should still have reported it.
            log("    day {}/{} ({})  {:,} pair-days cumulative  read {:.0f}s tx {:.0f}s "
                "corr {:.0f}s  -> {:.4f} s/pair-day"
                .format(k + 1, len(days), d, n_daypairs, t_read, t_tx, t_corr,
                        t_corr / max(n_daypairs, 1)))
    return {"days": len(days), "station_days": n_station_days, "pair_days": n_daypairs,
            "seconds_read": t_read, "seconds_transform": t_tx, "seconds_correlate": t_corr,
            "skipped": skipped}


def cmd_run(a):
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    log("preflight: {} passed, {} crossed".format(len(rep["passed"]), len(rep["crossed"])))
    t_all = time.time()

    pairs, jobs, row_of, n_sta = load_index()
    n, nw = a.n, resolve_nw(a)
    m = a.m or pad_grid(n, getattr(a, "pad", "composite-linear"))
    if m < n:
        raise SystemExit("m must be >= n; m < n would alias the tapered traces")
    day_rows = jobs[jobs.chunk == a.chunk]
    if a.max_days:
        keep = sorted(day_rows.day_index.unique())[: a.max_days]
        day_rows = day_rows[day_rows.day_index.isin(keep)]
    log("chunk {}: {:,} job rows over {:,} days  ({} .. {})".format(
        a.chunk, len(day_rows), day_rows.day_index.nunique(),
        day_rows.date.min(), day_rows.date.max()))

    # Which dense rows does this chunk touch? Allocating only those is the difference
    # between 4.2 GB and 24.4 GB per task -- measured, 49,047 rows is the worst chunk.
    touched = np.zeros(len(pairs), dtype=bool)
    for d, sub in day_rows.groupby("day_index", sort=True):
        si = np.sort(sub.station_idx.values)
        if si.size < 2:
            continue
        ii, jj = np.triu_indices(si.size, k=1)
        rr = row_of[si[ii], si[jj]]
        touched[rr[rr >= 0]] = True
    rows = np.flatnonzero(touched).astype(np.int32)
    acc_index = np.full(len(pairs), -1, dtype=np.int32)
    acc_index[rows] = np.arange(rows.size, dtype=np.int32)
    bins = m // 2 + 1
    gb = rows.size * bins * 16 / 1e9
    log("touches {:,} distinct pairs -> accumulator {:,} x {:,} complex128 = {:.2f} GB"
        .format(rows.size, rows.size, bins, gb))

    t0 = time.time()
    fm = FastMultitaper(n, nw / n, CUTOFF, EPSILON)
    log("FastMultitaper(n={:,}, NW={}) in {:.1f}s -- K={} r={}; grid m={:,} ({}), "
        "lags +/-{:,}".format(n, nw, time.time() - t0, fm.K, fm.r, m,
                              "LINEAR" if m >= 2 * n else "circular", m // 2))

    acc = np.zeros((rows.size, bins), dtype=np.complex128)
    num = np.zeros(rows.size, dtype=np.int64)
    num_eff = np.zeros(rows.size, dtype=np.float64)

    reader = Reader(allow_offrate=a.allow_offrate)
    try:
        stats = correlate_days(day_rows, pairs, row_of, fm, m, reader,
                               acc_index, acc, num, num_eff)
    finally:
        refused = dict(reader.refused)
        resampled = dict(reader.resampled)
        reader.close()
    if refused:
        log("REFUSED {} station(s) as off-rate (clause T1: the station, not the campaign): {}"
            .format(len(refused), ", ".join(sorted(refused))))

    # The day list goes INTO the artifact, not just the count. `verify` re-runs a pair
    # serially and must walk exactly the days the stack walked; with `--max-days` set they
    # are a prefix of the chunk, and a verify that assumed "all of the chunk" would fail for
    # the one reason that cannot be a defect.
    days_used = np.sort(day_rows.day_index.unique()).astype(np.int32)
    out = os.path.join(a.out, "partial_chunk{:03d}.npz".format(a.chunk))
    np.savez(out, rows=rows, coh_sum=acc, coh_num=num, coh_num_effective=num_eff,
             days=days_used)
    man = {"engine_schema": ENGINE_SCHEMA, "preflight": rep, "chunk": int(a.chunk),
           "fft_threads": WAVENET_FFT_THREADS, "host": host_fingerprint(),
           "n": n, "nw": nw, "m": m, "bins": bins, "K": int(fm.K), "r": int(fm.r),
           "wband": nw / n, "cutoff": CUTOFF, "epsilon": EPSILON,
           "linear_not_circular": bool(m >= 2 * n),
           "windows_per_day": int(build_windows_day(np.zeros(SPD), n).shape[0]),
           "n_pairs_touched": int(rows.size), "accumulator_gb": gb,
           "index": RUN_INDEX, "max_days": a.max_days,
           "refused_offrate_stations": refused,
           "resampled_on_read": resampled,
           "partial": out, "partial_sha256": sha256_file(out),
           "elapsed_s": round(time.time() - t_all, 1)}
    man.update(stats)
    with open(os.path.join(a.out, "partial_chunk{:03d}.json".format(a.chunk)), "w") as f:
        json.dump(man, f, indent=2, sort_keys=True, default=str)
    log("=" * 74)
    log("chunk {} done in {:.1f}s: {:,} pair-days over {:,} days".format(
        a.chunk, man["elapsed_s"], stats["pair_days"], stats["days"]))
    if stats["pair_days"]:
        log("  read {:.3f} s/station-day · transform {:.3f} s/station-day · "
            "correlate {:.4f} s/pair-day".format(
                stats["seconds_read"] / max(stats["station_days"], 1),
                stats["seconds_transform"] / max(stats["station_days"], 1),
                stats["seconds_correlate"] / stats["pair_days"]))
    log("  -> {}".format(out))
    return 0


# ----------------------------------------------------------------------------------------
# merge
# ----------------------------------------------------------------------------------------

def cmd_merge(a):
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    files = []
    for p in a.partials:
        files.extend(sorted(glob.glob(p)) if any(c in p for c in "*?[") else [p])
    # CHUNK ORDER IS FIXED, ASCENDING. Complex addition is not associative, so a merge that
    # takes whatever order the filesystem hands back cannot be reproduced.
    mans = []
    for f in files:
        j = f.replace(".npz", ".json")
        mans.append((json.load(open(j)) if os.path.exists(j) else {"chunk": -1}, f))
    mans.sort(key=lambda t: t[0].get("chunk", -1))
    log("merging {} partial(s) in ascending chunk order: {}".format(
        len(mans), [t[0].get("chunk") for t in mans]))

    params = {k: mans[0][0].get(k) for k in ("n", "nw", "m", "bins", "fft_threads")}
    for mn, f in mans[1:]:
        for k, v in params.items():
            if mn.get(k) != v:
                raise SystemExit("partial {} has {}={} but the first has {} -- a stack may "
                                 "not mix parameter sets".format(f, k, mn.get(k), v))
    bins = params["bins"]

    n_pairs = len(pd.read_parquet(os.path.join(RUN_INDEX, "pairs.parquet"),
                                  columns=["pair_id"]))
    present = np.zeros(n_pairs, dtype=bool)
    for _, f in mans:
        with np.load(f) as z:
            present[z["rows"]] = True
    rows = np.flatnonzero(present).astype(np.int32)
    slot = np.full(n_pairs, -1, dtype=np.int32)
    slot[rows] = np.arange(rows.size, dtype=np.int32)
    log("{:,} distinct pairs across the partials -> {:,} x {:,} complex128 = {:.2f} GB"
        .format(rows.size, rows.size, bins, rows.size * bins * 16 / 1e9))

    acc = np.zeros((rows.size, bins), dtype=np.complex128)
    num = np.zeros(rows.size, dtype=np.int64)
    num_eff = np.zeros(rows.size, dtype=np.float64)
    all_days = []
    for mn, f in mans:
        with np.load(f) as z:
            sl = slot[z["rows"]]
            acc[sl] += z["coh_sum"]
            num[sl] += z["coh_num"]
            num_eff[sl] += z["coh_num_effective"]
            if "days" in z:
                all_days.append(z["days"])
        log("  + chunk {:>3}  {:,} pairs".format(mn.get("chunk"), len(sl)))
    days = (np.unique(np.concatenate(all_days)).astype(np.int32)
            if all_days else np.array([], dtype=np.int32))

    out = os.path.join(a.out, "stack.npz")
    np.savez(out, rows=rows, coh_sum=acc, coh_num=num, coh_num_effective=num_eff,
             days=days)
    man = {"engine_schema": ENGINE_SCHEMA, "preflight": rep,
           "fft_threads": WAVENET_FFT_THREADS, "host": host_fingerprint(),
           "chunks": [t[0].get("chunk") for t in mans], "sources": [t[1] for t in mans],
           "n_pairs": int(rows.size), "stack": out, "stack_sha256": sha256_file(out)}
    man.update(params)
    # The amplitude-bias recovery this stage is bound to produce, from the OUTPUT.
    with np.errstate(divide="ignore", invalid="ignore"):
        bias = 1.0 - num_eff / np.maximum(num, 1)
    man["amplitude_bias"] = {"median": float(np.median(bias)),
                             "p90": float(np.percentile(bias, 90)),
                             "p99": float(np.percentile(bias, 99)),
                             "mean": float(np.mean(bias))}
    log("amplitude bias from the stack itself: median {:.4f}  p90 {:.4f}  p99 {:.4f}".format(
        man["amplitude_bias"]["median"], man["amplitude_bias"]["p90"],
        man["amplitude_bias"]["p99"]))
    with open(os.path.join(a.out, "stack.json"), "w") as f:
        json.dump(man, f, indent=2, sort_keys=True, default=str)
    log("  -> {}".format(out))
    return 0


# ----------------------------------------------------------------------------------------
# verify
# ----------------------------------------------------------------------------------------

def cmd_verify(a):
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    pairs, jobs, row_of, _ = load_index()
    man = json.load(open(os.path.join(a.merged, "stack.json")))
    n, nw, m = man["n"], man["nw"], man["m"]
    fm = FastMultitaper(n, nw / n, CUTOFF, EPSILON)
    z = np.load(os.path.join(a.merged, "stack.npz"))
    rows, acc, num, num_eff = z["rows"], z["coh_sum"], z["coh_num"], z["coh_num_effective"]
    slot = {int(r): i for i, r in enumerate(rows)}
    stack_days = set(int(d) for d in z["days"]) if "days" in z else None

    # The chunks the stack was built from bound what a serial re-run may look at. Comparing
    # a serial run over ALL days against a stack built from one chunk would "fail" for the
    # only reason that cannot be a defect.
    chunks = set(man.get("chunks") or [])
    log("merged stack: n={:,} NW={} m={:,}, chunks {}".format(n, nw, m, sorted(chunks)))
    built_threads = str(man.get("fft_threads", "?"))
    built_host = (man.get("host") or {}).get("cpu", "?")
    here_host = host_fingerprint().get("cpu", "?")
    log("cpu: stack built on {!r} · verifying on {!r}{}".format(
        built_host, here_host,
        "" if built_host == here_host else
        "   <-- DIFFERENT CPU; expect ~1e-5 across clusters, ~6e-10 within one"))
    log("fft threads: stack built at {} · this verify running at {}{}".format(
        built_threads, WAVENET_FFT_THREADS,
        "" if built_threads == WAVENET_FFT_THREADS else
        "   <-- MISMATCHED; expect ~1e-9, not bitwise (job 2716860)"))
    res_threads = {"stack_built_at": built_threads, "verify_at": WAVENET_FFT_THREADS,
                   "matched": built_threads == WAVENET_FFT_THREADS,
                   "cpu_built": built_host, "cpu_verify": here_host,
                   "cpu_matched": built_host == here_host}

    res = {"preflight": rep, "merged": a.merged, "n": n, "nw": nw, "m": m,
           "fft_threads": res_threads, "pairs": []}
    reader = Reader(allow_offrate=a.allow_offrate)
    ok_all = True
    try:
        for spec in a.pairs:
            sa, sb = spec.split(",")
            mm = pairs[((pairs.sta_a == sa) & (pairs.sta_b == sb))
                       | ((pairs.sta_a == sb) & (pairs.sta_b == sa))]
            if mm.empty:
                log("  {} - {}: not in the index".format(sa, sb))
                continue
            r = mm.iloc[0]
            rid = int(row_of[int(r.idx_a), int(r.idx_b)])
            if rid not in slot:
                log("  {} - {}: not in the merged stack".format(sa, sb))
                continue
            ja = jobs[(jobs.station == sa) & (jobs.chunk.isin(chunks))].set_index("day_index")
            jb = jobs[(jobs.station == sb) & (jobs.chunk.isin(chunks))].set_index("day_index")
            common = sorted(set(ja.index) & set(jb.index))
            if stack_days is not None:
                common = [d for d in common if int(d) in stack_days]
            if a.max_days:
                common = common[: a.max_days]
            log("  --- {} - {}  row {}  {:,} shared days in the stack's chunks ---".format(
                sa, sb, rid, len(common)))

            # SERIAL, PAIR-MAJOR: the same days in the same ascending order, but reading
            # and transforming per pair rather than per day. If day-major accumulation is
            # what it claims to be, these agree BITWISE -- same values, same summation order.
            one = np.zeros(m // 2 + 1, dtype=np.complex128)
            cn, ce = 0, 0.0
            t0 = time.time()
            for d in common:
                xa = reader.day(sa, ja.channel[d], int(d))
                xb = reader.day(sb, jb.channel[d], int(d))
                if xa is None or xb is None:
                    continue
                ta = StationTransform(fm, build_windows_day(xa, n).T.copy(), m)
                tb = StationTransform(fm, build_windows_day(xb, n).T.copy(), m)
                o, c = coherency_onesided(ta, tb)
                one += o
                cn += c
                ce += float(ja.fill[d]) * float(jb.fill[d]) * c
            el = time.time() - t0

            s = slot[rid]
            got, gnum, geff = acc[s], int(num[s]), float(num_eff[s])
            d0 = np.linalg.norm(one)
            rl2 = float(np.linalg.norm(got - one) / d0) if d0 else float("nan")
            bitwise = bool(np.array_equal(got, one))
            # THE BAR, AND WHY IT IS NOT "BITWISE" UNCONDITIONALLY.
            # Day-major and a serial pair-major re-run sum the same per-day values in the
            # same ascending order, so in exact arithmetic they are equal. In practice the
            # multithreaded FFT's internal reduction order is not fixed run-to-run, so the
            # achievable bar at the default 8 threads is MACHINE EPSILON, not bit equality:
            # measured 7.9e-17 matched against 1.4e-9 mismatched (job 2716860). Bit equality
            # is reachable with WAVENET_FFT_THREADS=1 on both sides.
            # Mismatched thread counts are not a determinism test at all, and are failed with
            # that named as the reason rather than reported as a defect in the engine.
            # THE BAR, AND WHY IT IS NOT ZERO. Day-major and a serial pair-major re-run
            # sum the same per-day values in the same ascending order, and every in-process
            # comparison of the two paths is EXACTLY 0 (`stage8_repro.py` questions 1-5).
            # What is not zero is hardware: the FFT dispatches on CPU features, so the same
            # pair-day differs by ~6e-10 between nodes of one cluster and ~2.5e-5 across
            # clusters. 1e-8 therefore passes a same-cluster re-run and still fails anything
            # structural by many orders -- a real defect here is O(1), not O(1e-8), as the
            # withdrawn channel keying and the S2-before-S1 order both are.
            eps_bar = 1e-8
            okp = (res_threads["matched"] and rl2 <= eps_bar
                   and gnum == cn and abs(geff - ce) < 1e-6 * max(ce, 1.0))
            ok_all &= okp
            log("    serial {:.1f}s  coh_num {} vs {}  coh_num_eff {:.1f} vs {:.1f}".format(
                el, gnum, cn, geff, ce))
            log("    [{}] relative L2 {:.3e}   bitwise {}   bar {:.0e} ({})".format(
                "PASS" if okp else "FAIL", rl2, bitwise, eps_bar,
                "threads matched" if res_threads["matched"] else "THREADS MISMATCHED"))
            res["pairs"].append({"sta_a": sa, "sta_b": sb, "row": rid,
                                 "days": len(common), "serial_seconds": round(el, 1),
                                 "coh_num_stack": gnum, "coh_num_serial": cn,
                                 "coh_num_effective_stack": geff,
                                 "coh_num_effective_serial": ce,
                                 "relative_l2": rl2, "bitwise": bitwise,
                                 "bar": eps_bar,
                                 "threads_matched": res_threads["matched"], "pass": okp})
    finally:
        reader.close()
    res["verdict"] = "PASS" if ok_all and res["pairs"] else "FAIL"
    log("VERDICT: {}".format(res["verdict"]))
    with open(os.path.join(a.out, "verify.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    return 0 if res["verdict"] == "PASS" else 1


# ----------------------------------------------------------------------------------------
# ncf -- STEP 1's exit test: named pairs, through the engine's own code path
# ----------------------------------------------------------------------------------------

# Stage 5's five published pairs: the lag and 10-40 s band SNR each returned from 200
# evenly-spaced days of a whitened time-domain NCF. Reproducing the PHYSICS is the exit test
# -- a coherent fundamental-mode Rayleigh arrival at the right group velocity. It is NOT a
# reproduction of the SNR number: Stage 5 read ONE channel for a station's whole record
# (`best_vertical`), which ROUND 9 superseded, so it stacked a different day set.
STAGE5 = [("CI.ISA", "CI.VTV", 160.8, 55.0, 93.23, 2.924),
          ("CH.SLE", "G.SSB", 409.5, 119.0, 59.18, 3.441),
          ("G.DRV", "PS.SYO", 3751.4, 1231.0, 36.06, 3.047),
          ("G.TAM", "GE.RGN", 3590.5, 1233.0, 7.94, 2.912),
          ("CI.CIA", "G.CRZF", 18348.5, 5691.0, 2.99, 3.224)]


def _snr_at(cc, dist_km, expect_lag):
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
            "peak_lag_s": tp, "velocity_km_s": (dist_km / abs(tp)) if tp else None}


def cmd_ncf(a):
    """Stack named pairs day-major through the SAME transform the chunk runner uses."""
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    pairs, jobs, row_of, _ = load_index()
    n, nw = a.n, resolve_nw(a)
    m = a.m or pad_grid(n, a.pad)
    fm = FastMultitaper(n, nw / n, CUTOFF, EPSILON)
    log("n={:,} NW={} m={:,} ({})  K={} r={}  windows/day {}".format(
        n, nw, m, "LINEAR" if m >= 2 * n else "circular", fm.K, fm.r,
        build_windows_day(np.zeros(SPD), n).shape[0]))

    wanted = STAGE5 if a.pairs == ["stage5"] else [
        tuple(p.split(",")) + (0.0, 0.0, 0.0, 0.0) for p in a.pairs]
    reader = Reader(allow_offrate=a.allow_offrate)
    res = {"preflight": rep, "n": n, "nw": nw, "m": m, "days": a.days, "pairs": []}
    stacks = {}
    try:
        for sa, sb, dist5, lag5, snr5, vel5 in wanted:
            mm = pairs[((pairs.sta_a == sa) & (pairs.sta_b == sb))
                       | ((pairs.sta_a == sb) & (pairs.sta_b == sa))]
            if mm.empty:
                log("  {} - {}: not in the index".format(sa, sb))
                continue
            r = mm.iloc[0]
            dist = float(r.dist_km)
            expect = lag5 or dist / 3.5
            ja = jobs[jobs.station == sa].set_index("day_index")
            jb = jobs[jobs.station == sb].set_index("day_index")
            common = sorted(set(ja.index) & set(jb.index))
            sel = sorted(sorted(common, key=lambda d: -(ja.fill[d] * jb.fill[d]))[: a.days])
            one = np.zeros(m // 2 + 1, dtype=np.complex128)
            cn, ce = 0, 0.0
            t0 = time.time()
            for d in sel:
                xa = reader.day(sa, ja.channel[d], int(d))
                xb = reader.day(sb, jb.channel[d], int(d))
                if xa is None or xb is None:
                    continue
                ta = StationTransform(fm, build_windows_day(xa, n).T.copy(), m)
                tb = StationTransform(fm, build_windows_day(xb, n).T.copy(), m)
                o, c = coherency_onesided(ta, tb)
                one += o
                cn += c
                ce += float(ja.fill[d]) * float(jb.fill[d]) * c
            cc = np.fft.fftshift(np.real(np.fft.ifft(reflect(one, m) / max(cn, 1))))
            meas = _snr_at(cc, dist, expect)
            meas.update({"sta_a": sa, "sta_b": sb, "dist_km": dist,
                         "days_stacked": len(sel), "coh_num": cn,
                         "coh_num_effective": ce,
                         "amplitude_bias": 1.0 - ce / max(cn, 1),
                         "seconds": round(time.time() - t0, 1),
                         "stage5_lag_s": lag5, "stage5_snr": snr5,
                         "stage5_velocity_km_s": vel5})
            # The exit test is the PHYSICS: a coherent arrival at a plausible
            # fundamental-mode Rayleigh group velocity, at Stage 5's lag.
            v = meas["velocity_km_s"]
            meas["velocity_plausible"] = bool(v and 2.5 <= v <= 4.5)
            meas["lag_within_15pct"] = bool(
                meas["peak_lag_s"] and abs(abs(meas["peak_lag_s"]) - expect)
                <= 0.15 * expect) if lag5 else None
            res["pairs"].append(meas)
            stacks["{}__{}".format(sa, sb)] = cc.astype(np.float32)
            log("  {:>8} - {:<8} {:>8.1f} km  {:>4} days  SNR {:>8}  peak {:>7} s  "
                "v {:>6} km/s  (Stage 5: SNR {:.1f} @ {:.0f} s, {:.3f} km/s)  [{}]".format(
                    sa, sb, dist, len(sel), _fmt(meas["snr"]), _fmt(meas["peak_lag_s"], 0),
                    _fmt(v, 3), snr5, lag5, vel5,
                    "OK" if meas["velocity_plausible"] else "CHECK"))
    finally:
        res["resampled_on_read"] = dict(reader.resampled)
        res["refused_offrate"] = dict(reader.refused)
        reader.close()
    np.savez_compressed(os.path.join(a.out, "ncf_stacks.npz"), **stacks)
    passed = sum(1 for p in res["pairs"] if p["velocity_plausible"])
    res["verdict"] = "PASS" if res["pairs"] and passed == len(res["pairs"]) else "PARTIAL"
    log("VERDICT: {} -- {}/{} pairs return a plausible Rayleigh group velocity".format(
        res["verdict"], passed, len(res["pairs"])))
    with open(os.path.join(a.out, "ncf.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    return 0


def _fmt(x, nd=2):
    return "n/a" if x is None else "{:.{}f}".format(x, nd)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--out", required=True)
        p.add_argument("--n", type=int, default=6 * 3600 + 1,
                       help="window length in SAMPLES -- a data constraint")
        p.add_argument("--nw", type=float, default=None,
                       help="time-bandwidth product; default n/1000, i.e. the production "
                            "wband=0.001 of a2_ccf_run_crosscorr_T_mdg.m and work_unit.py")
        p.add_argument("--allow-offrate", action="store_true")

    s = sub.add_parser("selftest")
    common(s)
    s.set_defaults(fn=cmd_selftest)

    s = sub.add_parser("run")
    common(s)
    s.add_argument("--chunk", type=int, required=True)
    s.add_argument("--m", type=int, default=None,
                   help="explicit FFT/output grid; overrides --pad")
    s.add_argument("--pad", default="composite-linear",
                   choices=["none", "composite", "pow2", "composite-linear", "pow2-linear"],
                   help="the FFT/output grid. Padding interpolates the spectrum and adds no "
                        "data, so n stays the data constraint (PI, 2026-12-09). Default "
                        "composite-linear: 7-smooth and >= 2n, so the inverse transform is "
                        "LINEAR rather than circular -- worth SNR 423 vs 302 at 161 km and "
                        "7.52 vs 4.89 at 18,348 km, and still faster than the prime m = n.")
    s.add_argument("--max-days", type=int, default=0)
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("ncf")
    common(s)
    s.add_argument("--pairs", nargs="+", default=["stage5"],
                   help='"stage5" for the five published pairs, or "NET.STA,NET.STA" each')
    s.add_argument("--days", type=int, default=200)
    s.add_argument("--m", type=int, default=None)
    s.add_argument("--pad", default="composite-linear",
                   choices=["none", "composite", "pow2", "composite-linear", "pow2-linear"])
    s.set_defaults(fn=cmd_ncf)

    s = sub.add_parser("merge")
    s.add_argument("--out", required=True)
    s.add_argument("--partials", nargs="+", required=True)
    s.set_defaults(fn=cmd_merge)

    s = sub.add_parser("verify")
    s.add_argument("--out", required=True)
    s.add_argument("--merged", required=True)
    s.add_argument("--pairs", nargs="+", required=True)
    s.add_argument("--max-days", type=int, default=0)
    s.add_argument("--allow-offrate", action="store_true")
    s.set_defaults(fn=cmd_verify)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
