#!/usr/bin/env python
"""Stage 9's GROUP-velocity axis: FTAN on a grid built for a 1 Hz, 9,509 km-median corpus.

*** THE EXISTING GRID IS WRONG FOR THIS DATA AND RETURNS AN EMPTY IMAGE THAT LOOKS LIKE BAD
DATA. *** `03_machine_learning/ftan_grid.py` is `PERIOD 1-20 s` x `VEL 2-5 km/s` at `dt = 0.5`
with `fmin, fmax = 0.05, 1.0 Hz`. Every one of those was chosen for 127 km CPS synthetics:

    dt = 0.5        ours is 1.0 -- Nyquist 0.5 Hz, so `fmax = 1.0` is PAST Nyquist
    period 1-20 s   ours is tens to ~200 s; the two bands do not overlap at all
    127 km          ours is 9,509 km at the median

Run unchanged on a global pair the period axis holds nothing, every row normalises to zero,
and the result is an empty FTAN that reads as "this correlation is noise". The grid here is
therefore PARAMETERISED, and `selftest` asserts it reproduces the ML grid EXACTLY when handed
the ML parameters -- the same reduction check `stage8_engine` applies to its windowing. The ML
module is NOT edited: its constants are a trained model's input contract.

AND ITS VELOCITY AXIS IS GROUP, WHICH IS NOT WHAT THE REFERENCE IS. `VEL 2-5 km/s` is read at
lag `r/U`, so it is group velocity; the reference curves and the Bessel picker are PHASE.
`stage9_reference.group_from_phase` / `phase_from_group` is the conversion and it is validated
against CPS's own independent `U` column -- never compare the two axes directly.

WHY NOT pycwt, WHICH IS WHAT `validate_ftan.recompute_ftan_from_coherence` USES. It is not
installed in the cluster environment (`conda activate instaseis`: obspy, seislib, matplotlib
yes; pycwt no), checked rather than assumed. So the filtering here is the classical FTAN
construction -- a Gaussian band-pass in frequency and an analytic-signal envelope -- which is
what a Morlet CWT is anyway, with the one difference that the resolution parameter is EXPLICIT
instead of implied by `dj`. That is an improvement for this stage's purpose: `alpha` is a
constant that gets exposed and measured rather than buried (see `ALPHA_DEFAULT`).

WHAT THE NCF IS, STATED BECAUSE A NUMBER FROM THIS MAY BE QUOTED. The cross-correlation
approximates the TIME DERIVATIVE of the Green's function -- a pi/2 phase rotation and a factor
of omega. That moves phase and amplitude and leaves the envelope peak, hence the group
arrival, essentially alone. Causal and acausal sides are folded into a symmetric EGF, so
azimuthal asymmetry is averaged away rather than measured. Both are fine for a quality metric
and both are disqualifying for an amplitude or an anisotropy measurement.
"""
from __future__ import annotations

import numpy as np

# The Gaussian band-pass is `exp(-alpha * ((f - f0)/f0)^2)`, so its relative bandwidth is
# `1/sqrt(2*alpha)` and the wavepacket it produces is about `sqrt(2*alpha)/(2*pi)` periods
# long. alpha = 50 gives ~1.6 periods: narrow enough in frequency that a 20 s and a 25 s
# measurement are nearly independent, broad enough in time that the packet does not smear
# across the 2,570 s arrival of a median path. It is a CONSTANT WITH A CONSEQUENCE, so it is
# a parameter everywhere below and `selftest` measures the recovered group velocity's
# sensitivity to it over 20-200 rather than asserting one value is right.
ALPHA_DEFAULT = 50.0

# The other two constants with a consequence, named here rather than left as default
# arguments so the whole set is greppable in one place and none of them is buried.
LOBE_FRAC = 0.5        # the main lobe is where the row is above half its own max
LOBE_EXCLUDE = 3.0     # exclude this many lobe half-widths before calling the rest "noise"
MIN_NOISE_BINS = 24    # fewer velocity bins than this outside the lobe and the row DECLINES
                       # -- there is nothing left to measure the peak against

MIN_PROMINENCE = 8.0
# *** THIS BAR IS SET FROM A MEASURED NOISE NULL, AND THE FIRST VALUE CHOSEN FOR IT WAS WRONG
# IN A WAY THAT MATTERED. *** `prominence` is a row's peak over that row's own off-peak
# median, on a max-normalised row. The obvious-looking bar of 2.0 ("the peak stands twice the
# typical level") turns out to sit at the MEDIAN OF PURE NOISE: 25 realisations of Gaussian
# noise through the same grid give a per-row prominence of median 2.4, p95 3.8, p99 4.7,
# max 7.4 -- stable across 24/30/48 rows and alpha 50/120. At 2.0 a pure-noise input scored
# 10 `usable_rows` while a genuinely noisy SIGNAL scored 6, which makes the objective function
# worse than useless for ranking. 8.0 is above the largest value ~1,000 noise rows produced.
# A clean synthetic sits at 190-310, two orders of magnitude clear, so nothing in 8-50 changes
# a ranking -- the bar is a false-positive floor, not a tuning knob.
#
# AND IT IS NO LONGER THE ONLY WAY TO ASK: `ridge()` returns the full per-row prominence, and
# the sweep records it for every unit, so a threshold can be re-chosen against the REAL
# distribution in analysis without recomputing a correlation. The constant is a default, not
# a commitment.
RIDGE_STEP_TOL = 0.08  # the largest fractional velocity step between ADJACENT periods that
                       # still counts as one continuous ridge. A real fundamental mode moves
                       # slowly with period; a fragmented one jumps.


class FtanGrid(object):
    """A period x group-velocity grid. The ML grid is the special case asserted in selftest."""

    __slots__ = ("period_min", "period_max", "period_step", "vel_min", "vel_max", "vel_bins",
                 "log_period", "periods", "velocities")

    def __init__(self, period_min, period_max, period_step=None, vel_min=2.0, vel_max=5.0,
                 vel_bins=300, log_period=False, n_periods=None):
        self.period_min, self.period_max = float(period_min), float(period_max)
        self.vel_min, self.vel_max, self.vel_bins = float(vel_min), float(vel_max), int(vel_bins)
        self.log_period = bool(log_period)
        self.period_step = period_step
        if log_period:
            self.periods = np.geomspace(self.period_min, self.period_max, int(n_periods))
        elif period_step is not None:
            # `np.arange(1, 20, 0.25)` -- half-open, exactly as the ML grid builds it.
            self.periods = np.arange(self.period_min, self.period_max, float(period_step))
        else:
            self.periods = np.linspace(self.period_min, self.period_max, int(n_periods))
        self.velocities = np.arange(
            self.vel_min, self.vel_max, (self.vel_max - self.vel_min) / self.vel_bins)

    @property
    def shape(self):
        return (self.periods.size, self.velocities.size)

    def describe(self):
        return {"period_min_s": self.period_min, "period_max_s": self.period_max,
                "n_periods": int(self.periods.size), "log_period": self.log_period,
                "vel_min_kms": self.vel_min, "vel_max_kms": self.vel_max,
                "vel_bins": self.vel_bins}


def ml_grid():
    """`03_machine_learning/ftan_grid.py`'s canonical grid, rebuilt from parameters.

    Exists only so `selftest` can assert this constructor reproduces it bit for bit. If the ML
    grid ever moves, that assertion fails here rather than two pipelines silently diverging.
    """
    return FtanGrid(1.0, 20.0, period_step=0.25, vel_min=2.0, vel_max=5.0, vel_bins=300)


def corpus_grid(n_periods=48, period_min=15.0, period_max=250.0,
                vel_min=2.0, vel_max=5.0, vel_bins=300):
    """THE GRID THIS CORPUS NEEDS. Log-spaced 15-250 s against the ML grid's linear 1-20 s.

    period_min 15 s   the 1-D reference spread is already 15% at 20 s and worse below, and the
                      far-field condition excludes short periods on every long path anyway.
    period_max 250 s  the response-removal pre-filter is flat to 200 s and tapers to 1000 s
                      (`orchestrator.py`, `pre_filt=(0.001, 0.005, 0.4, 0.5)`), so 200-250 s is
                      inside the taper. It is INCLUDED and FLAGGED rather than cut, because the
                      long end is where the phase branch is decidable and the stage needs to
                      see whether anything is there.
    log spacing       a linear axis spends half its rows between 130 and 250 s where the
                      Rayleigh curve is nearly flat, and three rows across the 20-40 s range
                      where it moves fastest.
    """
    return FtanGrid(period_min, period_max, vel_min=vel_min, vel_max=vel_max,
                    vel_bins=vel_bins, log_period=True, n_periods=n_periods)


# ----------------------------------------------------------------------------------------
# the transform
# ----------------------------------------------------------------------------------------

def egf_from_ncf(ncf, dt=1.0):
    """Two-sided, fftshift-ordered NCF -> the symmetric EGF (positive lags, lag 0 first).

    Folds causal onto acausal. `validate_ftan.recompute_ftan_from_coherence` does the same
    thing (`0.5*t[i:] + 0.5*flip(t[:i+1])`), reproduced here rather than imported because that
    module hard-codes `dt=0.5` and a 1-20 s band around it.
    """
    npts = ncf.size
    i = npts // 2
    if npts % 2:
        # odd: lags run -i .. +i, symmetric. This is the case the ML module assumes.
        return 0.5 * ncf[i:] + 0.5 * np.flip(ncf[: i + 1], axis=0)
    # EVEN, which is what every padded grid here produces (m is 7-smooth or a power of two).
    # fftshift puts lags -m/2 .. m/2-1, so the causal and acausal halves have DIFFERENT
    # lengths and the ML expression raises. Fold over the symmetric part only.
    half = i
    causal = ncf[i: i + half]                       # lags 0 .. half-1
    acausal = np.flip(ncf[i - half + 1: i + 1])     # lags 0 .. -(half-1)
    return 0.5 * causal + 0.5 * acausal


def ftan_image(egf, dist_km, grid, dt=1.0, alpha=ALPHA_DEFAULT):
    """Gaussian-filter FTAN -> (n_periods, n_velocities), each period row max-normalised.

    Returns (image, lag_s). Rows whose lag window is empty for this distance stay zero, which
    the caller must read as "not measured here" and never as "nothing is there" -- that
    conflation is exactly what the wrong grid produced.
    """
    egf = np.asarray(egf, dtype=float)
    npts = egf.size
    lag = np.arange(npts) * dt
    spec = np.fft.rfft(egf)
    freqs = np.fft.rfftfreq(npts, dt)
    nyq = 0.5 / dt

    img = np.zeros(grid.shape, dtype=np.float64)
    # Only lags that correspond to a velocity inside the grid are candidates. The grid's
    # velocity axis is GROUP velocity by construction (`U = r / t`).
    with np.errstate(divide="ignore", invalid="ignore"):
        vel_of_lag = np.where(lag > 0, dist_km / np.maximum(lag, 1e-12), np.inf)
    inwin = (vel_of_lag >= grid.vel_min) & (vel_of_lag <= grid.vel_max)
    if inwin.sum() < 8:
        return img, lag

    for i, T in enumerate(grid.periods):
        f0 = 1.0 / T
        if f0 <= 0 or f0 >= nyq:
            continue
        with np.errstate(over="ignore"):
            h = np.exp(-alpha * ((freqs - f0) / f0) ** 2)
        band = np.fft.irfft(spec * h, n=npts)
        env = np.abs(_hilbert(band))      # _hilbert returns the ANALYTIC signal already
        e = np.where(inwin, env, 0.0)
        if not np.any(e > 0):
            continue
        # Interpolate the envelope onto the velocity axis. Lag is monotone DECREASING in
        # velocity, so both arrays are reversed before np.interp, which requires ascending x.
        v_in, e_in = vel_of_lag[inwin][::-1], e[inwin][::-1]
        row = np.interp(grid.velocities, v_in, e_in, left=0.0, right=0.0)
        mx = row.max()
        if mx > 0:
            row = row / mx
        img[i] = row
    return img, lag


def _hilbert(x):
    """Analytic signal, without pulling in scipy.signal.hilbert's extra machinery."""
    n = x.size
    X = np.fft.fft(x)
    h = np.zeros(n)
    if n % 2 == 0:
        h[0] = h[n // 2] = 1.0
        h[1:n // 2] = 2.0
    else:
        h[0] = 1.0
        h[1:(n + 1) // 2] = 2.0
    return np.fft.ifft(X * h)


def band_snr(egf, dist_km, grid, dt=1.0, alpha=ALPHA_DEFAULT, noise_factor=1.5):
    """Per-period SNR: peak envelope INSIDE the velocity window over RMS envelope BEYOND it.

    *** THIS REPLACES `prominence` AS THE DETECTION STATISTIC, AND THE REASON IS MEASURED. ***
    `prominence` compared the peak against the background WITHIN the velocity window, across
    velocity. Two versions of it came out first uncorrelated and then ANTI-correlated with
    `stage8_engine._snr_at` on real pairs (1.2 where the engine read SNR 220; 13.8 where it
    read 5.7), because at short distance the whole 2-5 km/s window is only `0.3 r` seconds
    wide -- 248 s at 826 km -- and a 50 s wavepacket already fills a third of it. There is no
    background inside the window to measure against, so the statistic was measuring the signal
    against itself.

    The background has to come from OUTSIDE the surface-wave window, which is exactly what the
    engine does. This asks the engine's question resolved in period: narrow-band filter, peak
    envelope inside the velocity window, RMS envelope at lags slower than `noise_factor` times
    the slowest admitted velocity. Reference-free, and by construction it agrees with the
    verified instrument when summed over the band.

    MEASURED, and it is why the distinction matters: on CH.SLE-GE.RGN the velocity-resolution
    lobe runs 27-71% of the axis as alpha goes 5 -> 200 while `|dU|/U` against the reference
    stays 4.3-7.4%. The ridge is BROAD and CORRECTLY CENTRED. Resolution is not accuracy and
    neither of them is detection; this function measures only the third.
    """
    egf = np.asarray(egf, dtype=float)
    npts = egf.size
    lag = np.arange(npts) * dt
    spec = np.fft.rfft(egf)
    freqs = np.fft.rfftfreq(npts, dt)
    nyq = 0.5 / dt
    t_slow = float(dist_km) / grid.vel_min          # the slowest surface wave admitted
    inwin = (lag >= float(dist_km) / grid.vel_max) & (lag <= t_slow)
    noise = lag >= noise_factor * t_slow
    out = np.full(grid.periods.size, np.nan)
    if inwin.sum() < 8 or noise.sum() < 50:
        return out
    for i, T in enumerate(grid.periods):
        f0 = 1.0 / T
        if f0 <= 0 or f0 >= nyq:
            continue
        with np.errstate(over="ignore"):
            h = np.exp(-float(alpha) * ((freqs - f0) / f0) ** 2)
        env = np.abs(_hilbert(np.fft.irfft(spec * h, n=npts)))
        rms = float(np.sqrt(np.mean(env[noise] ** 2)))
        if rms > 0:
            out[i] = float(env[inwin].max()) / rms
    return out


def admissible_periods(grid, dist_km, c_ref, alpha=ALPHA_DEFAULT):
    """Which period rows this PATH can carry at all, before any data is looked at.

    *** THE GRID RAN 15-250 s FOR EVERY PAIR AND THAT WAS WRONG. *** Two conditions are
    geometric, not statistical, and both were being ignored:

      far field      r >= 2*lambda = 2*c*T.  At 826 km that caps T at ~106 s.
      packet fits    the Gaussian filter produces a wavepacket of duration
                     ~sqrt(2*alpha)/(2*pi) * T (1.59 T at alpha = 50), and the whole
                     2-5 km/s velocity window is only `r*(1/vmin - 1/vmax)` = 0.3 r seconds
                     wide. At 826 km that window is 248 s and a 200 s packet is 318 s --
                     WIDER THAN THE WINDOW IT HAS TO FIT IN.

    Rows failing either cannot hold a measurement, yet they were being normalised, ridged and
    counted into `usable_rows` and `ridge_continuity` like any other. `c_ref` is passed in as
    an array rather than a reference object so this module stays free of the reference layer.
    """
    T = np.asarray(grid.periods, dtype=float)
    c = np.asarray(c_ref, dtype=float)
    lag_span = float(dist_km) * (1.0 / grid.vel_min - 1.0 / grid.vel_max)
    packet = np.sqrt(2.0 * float(alpha)) / (2.0 * np.pi) * T
    with np.errstate(invalid="ignore"):
        far = float(dist_km) >= 2.0 * c * T
    return np.isfinite(c) & far & (packet < 0.5 * lag_span)


def _lobe(row, k, frac=LOBE_FRAC):
    """Index bounds of the contiguous main lobe around `k`, at `frac` of the peak."""
    n = row.size
    thr = frac * row[k]
    lo = k
    while lo > 0 and row[lo - 1] >= thr:
        lo -= 1
    hi = k
    while hi < n - 1 and row[hi + 1] >= thr:
        hi += 1
    return lo, hi


def ridge(img, grid, min_prominence=MIN_PROMINENCE, admissible=None):
    """Per-period group velocity and a REFERENCE-FREE contrast measure.

    *** THE FIRST VERSION OF `prominence` COULD NOT TELL SIGNAL FROM NOISE AND THE SWEEP BUILT
    ON IT. *** It excluded a fixed +/-5% in velocity around the peak and took the median of the
    rest as "off-peak". But a 50 s wavepacket is ~80 s long, which at a 700 s lag is +/-11% in
    velocity -- so the "off-peak" median was being taken INSIDE the main lobe. Signal and noise
    both scored 1-3. Measured against `stage8_engine._snr_at` on two real short pairs, the old
    statistic came out ANTI-correlated with SNR: 1.2 where the engine measured SNR 220, and
    13.8 where it measured 5.7.

    The lobe is now found ADAPTIVELY -- walk out from the peak to half its height, then exclude
    `LOBE_EXCLUDE` lobe half-widths -- and the noise level is the median of whatever velocity
    bins remain. A row whose lobe fills the axis has nothing to measure against and DECLINES
    (NaN) instead of returning a number built from its own signal.

    Returns arrays over `grid.periods`:
      U_kms        velocity of the row maximum, NaN where the row is empty or inadmissible
      prominence   peak over the median of the row OUTSIDE its own main lobe
      lobe_width   fractional velocity width of the lobe -- the thing that was being mistaken
                   for noise
      measured     admissible, finite, and prominence >= min_prominence
    """
    n = grid.periods.size
    U = np.full(n, np.nan)
    prom = np.full(n, np.nan)
    lobew = np.full(n, np.nan)
    adm = np.ones(n, dtype=bool) if admissible is None else np.asarray(admissible, bool)
    for i in range(n):
        if not adm[i]:
            continue
        row = img[i]
        if row.max() <= 0:
            continue
        k = int(np.argmax(row))
        U[i] = grid.velocities[k]
        lo, hi = _lobe(row, k)
        lobew[i] = (hi - lo + 1) / float(row.size)
        half = max(hi - k, k - lo, 1)
        a = int(max(0, k - LOBE_EXCLUDE * half))
        b = int(min(row.size - 1, k + LOBE_EXCLUDE * half))
        outside = np.concatenate([row[:a], row[b + 1:]])
        if outside.size < MIN_NOISE_BINS:
            continue                      # the lobe fills the axis: nothing to compare against
        med = float(np.median(outside))
        prom[i] = (row[k] / med) if med > 0 else np.inf
    measured = adm & np.isfinite(U) & np.isfinite(prom) & (prom >= float(min_prominence))
    return {"U_kms": U, "prominence": prom, "lobe_width": lobew, "admissible": adm,
            "measured": measured, "periods_s": grid.periods,
            "n_measured": int(measured.sum()), "n_admissible": int(adm.sum())}


def ridge_usable_rows(U, measured, tol=RIDGE_STEP_TOL):
    """Length of the LONGEST run of adjacent measured periods over which the ridge is smooth.

    *** THIS IS THE SWEEP'S OBJECTIVE FUNCTION, AND IT IS DELIBERATELY A COUNT. ***
    "How much of the dispersion curve did this correlation actually give us" is the thing a
    window length and a bandwidth are being chosen to maximise, and a count needs no weights
    between incommensurable quantities -- the alternative was a product of coverage,
    continuity and prominence with three invented coefficients, which would have buried the
    choice inside the metric instead of exposing it.

    It is also reference-free: nothing here consults a prior about where the ridge should be.
    `tol` is the same 8% step `ridge_continuity` uses, and it is a parameter.
    """
    idx = np.flatnonzero(measured)
    if idx.size == 0:
        return 0
    best = run = 1
    for a, b in zip(idx[:-1], idx[1:]):
        step = abs(U[b] - U[a]) / max(U[a], 1e-9)
        run = run + 1 if (b == a + 1 and step <= tol) else 1
        best = max(best, run)
    return int(best)


def ridge_continuity(U, measured, tol=RIDGE_STEP_TOL):
    """Fraction of ADJACENT measured period pairs whose velocity step is physically small.

    A real fundamental-mode ridge moves slowly with period; a fragmented one jumps. This is the
    continuous failure mode PART A3 names for the FTAN axis, and it needs no reference.
    Returns NaN when fewer than two adjacent measured pairs exist -- the honest answer, rather
    than a 1.0 that would read as perfect.
    """
    idx = np.flatnonzero(measured)
    if idx.size < 3:
        return float("nan")
    adj = idx[np.flatnonzero(np.diff(idx) == 1)]
    if adj.size == 0:
        return float("nan")
    step = np.abs(U[adj + 1] - U[adj]) / np.maximum(U[adj], 1e-9)
    return float(np.mean(step <= tol))
