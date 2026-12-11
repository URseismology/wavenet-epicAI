#!/usr/bin/env python
"""Stage 9's reference layer: per-path `c(T)` and `U(T)`, and the coupling between them.

WHY THIS IS A SEPARATE MODULE. Round 2 of the dispersion-picking branch established that the
picker's own quality scalar is *contaminated by the reference curve* -- two of seislib's three
`bad_quality` criteria compute `expected_fstep = c_ref(f)/(2r)` from the REFERENCE velocity,
and the same 376 crossings through the same unmodified picker moved from 119 to 210 flags when
only the reference changed (`round2_hypothesis_evaluation.tex` Sec. 5.1). So the reference is
not a detail of the protocol -- it is one of the two things the protocol is measuring, and it
has to be a named, versioned object with a stated error, not an argument default.

THE THREE JOBS A REFERENCE DOES HERE, which are different and fail differently:

  1. RESOLVE THE 2*pi CYCLE AMBIGUITY and seed the walk. This is the one that sets the
     admissible distance range -- see `branch_spacing` and `seed_admissible` below. It needs
     ACCURACY, at one frequency.
  2. DEFINE `expected_fstep` for two of the three bad_quality criteria. This needs accuracy
     across the band and is the contamination route above.
  3. DEFINE the band `freq_coverage_fraction` is measured against (`f_min`, `f_max` come from
     `min/max(ref_curve[:,0])`). This needs only EXTENT.

WHAT THE REFERENCE IS, HERE. `stage9_data/rayleigh_1d_reference.csv`: fundamental-mode
Rayleigh phase AND group velocity, 8-400 s, computed with Computer Programs in Seismology
(`sprep96 -R -NMOD 1 -PARR` / `sdisp96` / `sregn96 -NOQ` / `sdpegn96 -R -U -ASC`) on
terravibranium 2026-12-09, for TWO 1-D models:

    continental   ak135, 35 km crust, layered to 810 km then halfspace
    oceanic       1 km sediment + 6 km crust + fast lid, ak135 mantle below

The spread between those two is still computed (`ref_err_of_T(..., source="1d_endmember")`),
but **it is NOT the reference error and an earlier version of this module wrongly used it as
one** -- see the GDM52_PATH_SPREAD block below. It answers "how far apart are the end
members", not "how uncertain is the average along this path".

*** THE REFERENCE THE PROTOCOL ACTUALLY USES IS GDM52, PER PATH. *** `stage9_gdm52.py` drives
Ekstrom's own distributed FORTRAN (`GDM52_dispersion`, option 6, "dispersion for a path"),
which integrates the model along the great circle and returns **both phase and group
velocity** at 100 frequencies from 4 to 40 mHz (250-25 s), with azimuthal anisotropy for
Rayleigh. It reproduces the author's own distributed sample output EXACTLY on the `c` and `U`
columns (max |dc| = max |dU| = 0.000e+00 over 100 rows), which is this instrument's
known-good. The 1-D CPS curves remain as the fallback and as the thing the coupling below was
validated against.

THE COUPLING, AND WHY ITS DIRECTION MATTERS. With `k = omega/c` and `U = d(omega)/dk`:

    forward   U(T) = c(T) / [1 + (T/c) dc/dT]          differentiate phase -> group
    inverse   k(omega) = k0 + INT d(omega')/U(omega')  integrate group -> phase, up to k0

VALIDATED AGAINST CPS's OWN INDEPENDENTLY COMPUTED COLUMNS (the `C` and `U` columns of
`SREGN.ASC` come from the eigenfunction solution, not from each other), 15-330 s:

    c -> U   max relative error 1.1e-03   median 2.9e-04
    U -> c   max relative error 2.0e-04   median 6.0e-05

The inverse direction is 5x the more accurate, and that is not an accident: integration
smooths and differentiation amplifies. It is the quantitative version of PART A3's "group
velocity is a derivative of phase velocity, so it is the noisier of the two", and it is the
reason the protocol builds a path's reference SHAPE from the FTAN group curve by integration
rather than predicting group by differentiating a noisy picked phase curve.
"""
from __future__ import annotations

import csv
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REF_CSV = os.path.join(HERE, "stage9_data", "rayleigh_1d_reference.csv")

# ════════════════════════════════════════════════════════════════════════════════════════
# THE REFERENCE ERROR, CORRECTED 2026-12-09 AFTER IT WAS MEASURED THE RIGHT WAY
# ════════════════════════════════════════════════════════════════════════════════════════
#
# *** THE FIRST VERSION OF THIS MODULE USED AN END-MEMBER CONTRAST AS IF IT WERE A PATH
# UNCERTAINTY, AND THAT WAS THE WRONG QUANTITY. *** `REF_ERR_PHASE = 0.035` came from the
# continental-vs-oceanic spread of two 1-D models: a real number, honestly measured, and an
# answer to "how far apart are the two end members", not to "how uncertain is the average
# along THIS path". A 9,509 km global path crosses both and averages them; it does not sit at
# either end. Taking the contrast as the uncertainty made the phase axis look inadmissible
# beyond 6,600 km -- 72.69% of the corpus written off by a category error.
#
# MEASURED PROPERLY (`stage9_gdm52.py build`, BH3 job 2722505, the 20 real sample pairs,
# 826-17,462 km): the GDM52 path-integrated curves for those paths agree with each other to
#
#       T        50 s    75 s   100 s   150 s   200 s
#       spread   1.20%   1.12%   0.92%   0.54%   0.37%
#
# Long paths average over so much structure that they converge. **That spread is what a
# single global-average curve costs** -- and it is 10x smaller at 200 s than the end-member
# contrast suggested. Using the GDM52 curve for the ACTUAL path removes even that, leaving
# only GDM52's own model error.
GDM52_PATH_SPREAD = {50.0: 0.0120, 75.0: 0.0112, 100.0: 0.0092, 150.0: 0.0054, 200.0: 0.0037}

# The 1-D end-member contrast is KEPT, because it is still the right answer to a different
# question (how much does the choice of 1-D model move a curve) and because the correction
# above is only legible beside the thing it corrects.
REF_ERR_PHASE = 0.035
REF_ERR_PHASE_SHORT = 0.16        # T ~ 20 s, end-member contrast
REF_SHORT_PERIOD_S = 30.0

# The response-removal pre-filter is (0.001, 0.005, 0.4, 0.5) Hz and the anti-alias lowpass is
# 0.4 Hz (`orchestrator.py`), so the corpus is FULL-FIDELITY between 2.5 s and 200 s and merely
# TAPERED out to 1000 s. Read from the code that wrote the data, not assumed from the 1 Hz
# sample rate -- a 1 Hz Nyquist would have suggested 2 s to "whatever", which is wrong at both
# ends. Anything the protocol reports beyond PASSBAND_LONG_S is inside the taper and is
# labelled as such rather than silently used.
PASSBAND_SHORT_S = 2.5
PASSBAND_LONG_S = 200.0
TAPER_LONG_S = 1000.0


class Reference(object):
    """One model's fundamental-mode Rayleigh dispersion, interpolable in period or frequency."""

    __slots__ = ("model", "T", "c", "U")

    def __init__(self, model, T, c, U):
        o = np.argsort(T)
        self.model, self.T, self.c, self.U = model, T[o], c[o], U[o]

    def c_of_T(self, T):
        return np.interp(T, self.T, self.c, left=np.nan, right=np.nan)

    def U_of_T(self, T):
        return np.interp(T, self.T, self.U, left=np.nan, right=np.nan)

    def c_of_f(self, f):
        f = np.asarray(f, dtype=float)
        out = np.full(f.shape, np.nan)
        ok = f > 0
        out[ok] = self.c_of_T(1.0 / f[ok])
        return out

    def seislib_ref_curve(self, fmin, fmax, n=200):
        """`[[freq, c], ...]` ascending in FREQUENCY, which is the layout seislib expects.

        `extract_dispcurve` takes `min/max(ref_curve[:,0])` as the band `freq_coverage_fraction`
        is measured against, so the extent of what is passed here is itself a protocol
        parameter and is never left to whatever the file happened to contain.
        """
        f = np.linspace(fmin, fmax, n)
        return np.column_stack([f, self.c_of_f(f)])


def load_references(path=REF_CSV):
    by = {}
    with open(path) as fh:
        for row in csv.DictReader(fh):
            by.setdefault(row["model"], []).append(
                (float(row["period_s"]), float(row["phase_kms"]), float(row["group_kms"])))
    out = {}
    for model, rows in by.items():
        a = np.array(rows)
        out[model] = Reference(model, a[:, 0], a[:, 1], a[:, 2])
    return out


# ----------------------------------------------------------------------------------------
# the coupling, both directions
# ----------------------------------------------------------------------------------------

def group_from_phase(T, c):
    """U(T) = c / [1 + (T/c) dc/dT]. Differentiates, so it amplifies noise -- see module doc."""
    T = np.asarray(T, dtype=float)
    c = np.asarray(c, dtype=float)
    o = np.argsort(T)
    Ts, cs = T[o], c[o]
    dcdT = np.gradient(cs, Ts)
    U = cs / (1.0 + (Ts / cs) * dcdT)
    out = np.empty_like(U)
    out[o] = U
    return out


def phase_from_group(T, U, anchor_T, anchor_c):
    """Integrate dk/d(omega) = 1/U from a single anchor, and return c(T) = omega/k.

    THE ONE UNKNOWN IS `anchor_c`, AND THAT IS THE WHOLE DESIGN. A measured group curve fixes
    the SHAPE of k(omega) exactly; what it cannot fix is the constant of integration, which is
    precisely the 2*pi cycle count. So the protocol's reference problem reduces from "know
    c(T) across the band to better than the branch spacing" to "pick one integer at one
    frequency" -- and `seed_admissible` below says where that integer is decidable.

    Anchoring at the LONGEST period is deliberate: `branch_spacing` is widest there.
    """
    T = np.asarray(T, dtype=float)
    U = np.asarray(U, dtype=float)
    ok = np.isfinite(T) & np.isfinite(U) & (T > 0) & (U > 0)
    if ok.sum() < 3:
        return np.full(T.shape, np.nan)
    w = 2.0 * np.pi / T[ok]
    Uu = U[ok]
    o = np.argsort(w)
    ws, Us = w[o], Uu[o]
    k = np.concatenate([[0.0], np.cumsum(np.diff(ws) * 0.5 * (1.0 / Us[1:] + 1.0 / Us[:-1]))])
    # Shift so that c(anchor_T) == anchor_c exactly.
    w_a = 2.0 * np.pi / float(anchor_T)
    k_a_rel = np.interp(w_a, ws, k)
    k0 = w_a / float(anchor_c) - k_a_rel
    c_ok = ws / (k0 + k)
    out = np.full(T.shape, np.nan)
    inv = np.empty(ws.size, dtype=int)
    idx = np.flatnonzero(ok)[o]
    inv[:] = idx
    out[inv] = c_ok
    return out


# ----------------------------------------------------------------------------------------
# the cycle ambiguity, quantified -- this is what bounds the phase axis
# ----------------------------------------------------------------------------------------

def ref_err_of_T(T_s, refs=None, source="gdm52"):
    """The fractional phase-velocity uncertainty of the reference at period T.

    source="gdm52"  (DEFAULT, and the right one) -- the measured path-to-path spread of
        GDM52's own path-integrated curves over 20 real corpus paths, interpolated in log T
        and held flat outside 50-200 s. This is what a single global-average curve costs on
        a path like ours; using the per-path GDM52 curve costs less still.
    source="1d_endmember" -- the continental-vs-oceanic contrast of the two CPS 1-D models.
        **Not a path uncertainty**, and treating it as one is the error this default exists
        to stop repeating. Kept because it answers "how much does the 1-D model choice move
        a curve", which is a real question.
    """
    T = np.asarray(T_s, dtype=float)
    if source == "gdm52":
        xs = np.array(sorted(GDM52_PATH_SPREAD))
        ys = np.array([GDM52_PATH_SPREAD[x] for x in xs])
        # Flat extrapolation, deliberately: np.interp already clamps at the ends, and
        # pretending to know the spread at 20 s or 400 s from five points would be inventing
        # precision. Outside 50-200 s the protocol says so rather than guessing.
        return np.interp(np.log(np.maximum(T, 1e-9)), np.log(xs), ys)
    if refs is None:
        refs = load_references()
    cc = refs["continental"].c_of_T(T)
    co = refs["oceanic"].c_of_T(T)
    with np.errstate(invalid="ignore"):
        return np.abs(co - cc) / cc


def tilt_signature(r_km, T_lo, T_hi, ref):
    """How much ONE branch error tilts the inferred c(T) across [T_lo, T_hi].

    *** THIS IS THE CHECK THE GROUP AXIS MAKES POSSIBLE, AND IT IS WHY `phase_from_group`
    EXISTS. *** A measured FTAN curve fixes the SHAPE of k(omega) exactly; the only unknown
    left is the constant of integration, which IS the cycle count. Each candidate constant
    produces a different c(T), and because

        c' = omega/(k + dk)   =>   ln c' - ln c  ~  -dk*c*T/(2*pi)   with dk = pi/r

    the displacement GROWS LINEARLY WITH PERIOD. So a branch error is a TILT, not an offset:

        signature = [c(T_hi)*T_hi - c(T_lo)*T_lo] / (2 r)

    and the quantity it has to beat is the uncertainty in the reference's SHAPE, not in its
    level. Those are very different numbers -- measured over the 20 sample paths, the 1-D
    model's level error against GDM52 is 1.54% median while its TILT error is 1.06%, and the
    tilt signature of one branch is 5.31% at 6,600 km, 3.73% at 9,509 km and 1.80% at
    19,989 km. Margins of 5.0x / 3.5x / 1.7x, at every distance in the corpus.

    This is a SECOND, independent handle on the cycle count, and it does not replace the
    level test -- it is weakest exactly where the level test is strongest (short paths) and
    survives where a naive level test on a poor reference would not.
    """
    c_lo, c_hi = float(ref.c_of_T(T_lo)), float(ref.c_of_T(T_hi))
    return abs(c_hi * T_hi - c_lo * T_lo) / (2.0 * float(r_km))


def n_cycles(r_km, T_s, c_kms):
    """r / lambda: how many wavelengths of the path. The ambiguity scales with this."""
    return np.asarray(r_km, float) / (np.asarray(c_kms, float) * np.asarray(T_s, float))


def branch_spacing(r_km, T_s, c_kms):
    """Fractional velocity gap between ADJACENT Bessel branches: `dc/c = 1/(2 N_cycles)`.

    DERIVATION, because it is short and it decides the stage. `get_zero_crossings` turns one
    observed crossing at frequency f into one candidate velocity per Bessel zero,
    `c = 2*pi*f*r / j_{0,k}`. Consecutive zeros of J_0 are separated by ~pi, so

        |dc|/c = dj/j = pi / j   with   j = 2*pi*f*r/c = 2*pi*N_cycles
        =>  |dc|/c = 1 / (2 * N_cycles)              N_cycles = r/lambda = r/(c*T)

    Long paths and short periods pack the branches together. At 9,509 km (our MEDIAN path)
    and 20 s the spacing is 0.4%; at 200 s it is 4.2%. The reference does not have to be good
    in the abstract -- it has to be good COMPARED TO THIS NUMBER.
    """
    return 1.0 / (2.0 * n_cycles(r_km, T_s, c_kms))


def seed_admissible(r_km, T_s, c_kms, ref_err=None):
    """Can the cycle count be decided at this (r, T) from a reference of this accuracy?

    The nearest candidate branch is the right one only if the reference's error is smaller
    than half the branch spacing; requiring a factor of two of margin on top of that gives

        1/(2 N) > 2 * ref_err      <=>      N < 1/(4 * ref_err)      <=>  T > r / (c/(4*ref_err))

    Returns (bool, margin) where margin = branch_spacing / (2*ref_err); > 1 is admissible.

    *** WHAT THIS SAYS ABOUT OUR CORPUS, ONCE eps IS THE RIGHT NUMBER. *** With the measured
    GDM52 path spread the maximum seedable distance is 4,166 km at 50 s, 11,350 km at 100 s
    and **62,853 km at 200 s** -- so seeding at the long-period end makes the ENTIRE corpus
    decidable, and the binding constraint moves off the reference entirely and onto the
    resolution ceiling `NW_high >= 3`, which is a window-length question.

    An earlier version of this docstring said the limit was ~6,700 km and that 70% of the
    corpus could not be seeded. That followed from using the continental-vs-oceanic 1-D
    END-MEMBER contrast (3.5%) as if it were a path uncertainty; the measured path spread is
    0.37% at 200 s. The conclusion was an artefact of the wrong input, not of the arithmetic.

    *** IT STILL RETRODICTS THE PICKING BRANCH'S CLIFF, and now more pointedly. *** Round 2
    found convergence 80/53/13/0% across distance quartiles and tested two mechanisms that
    both came back NEGATIVE. At their diagnostic band's low edge (~25 s) this arithmetic gives
    branch spacings of 21.6 / 10.8 / 7.0 / 4.3% -- monotone in the same order. Their reference
    was a single generic curve whose mismatch they documented as large and
    dataset-wide, and at 25 s even a good reference is only ~1.2%. The lesson their data
    supports is not "far pairs cannot be picked"; it is "seed at long period against a
    path-specific reference", which is what this module now does.
    """
    if ref_err is None:
        ref_err = float(np.max(ref_err_of_T(T_s)))
    sp = branch_spacing(r_km, T_s, c_kms)
    margin = sp / (2.0 * float(ref_err))
    return bool(np.all(margin > 1.0)), float(np.min(margin))


def max_seed_distance_km(T_s, c_kms, ref_err=None):
    """The largest r at which `seed_admissible` holds at this period. r = c*T/(4*ref_err).

    `ref_err=None` takes the measured GDM52 path spread at that period, which is the default
    everywhere now. Passing `REF_ERR_PHASE` reproduces the superseded end-member answer.
    """
    if ref_err is None:
        ref_err = float(ref_err_of_T(T_s))
    return float(c_kms) * float(T_s) / (4.0 * float(ref_err))


# The two bands an axis can mean, kept apart because `c_min` is taken over whichever one is
# meant and the answer differs (PI, 2026-12-10).
BAND_MEASURE = (40.0, 80.0)     # where the FTAN/group measurement is scored
BAND_WALK = (20.0, 200.0)       # the full range the phase picker walks across


def nw_high(n, r_km, ref, band=BAND_MEASURE, n_samples=200):
    """The RESOLUTION ceiling, `NW_high = n * c_min / (4 r)`, with the band made EXPLICIT.

    *** `c_min` IS A PROPERTY OF THE BAND, AND AN EARLIER VERSION TOOK IT OVER THE WRONG ONE.
    *** (PI, 2026-12-10: *"nwhigh assumes we have cmin and are using it at short period, but
    then we are estimating quality at earthquake bands?"*) It was computed over 20-200 s --
    giving `c_min = c(20 s) = 3.574` -- while quality was scored at 40-80 s, where the correct
    `c_min = c(40 s) = 3.942`. The ceiling enforced was therefore **10.3% tighter** than the
    evaluation band required.

    Measured, so the size of the correction is on the record rather than implied:

        band        20-200 s   20-40 s   40-80 s   80-150 s
        c_min          3.574     3.574     3.942      4.108
        NW_high x      1.000     1.000     1.103      1.149

    It is a real inconsistency and a SMALL one: 10% against the 73% by which the group axis
    exceeds this ceiling anyway (R19). It does not explain that overshoot, and was never going
    to -- the two axes obey different ceilings, which is a separate fact.

    `ref` should be the PER-PATH curve where one exists. Measured over the 20 sample paths,
    `c_min(40-80 s)` from GDM52 per path against the 1-D model: median ratio **1.003**, range
    0.982-1.024, spread 4.2%. Per-path is more correct and moves the ceiling by ~2% -- for the
    same reason R1 found: at 40-80 s a long global path averages over enough structure that
    paths converge.

    Returns (NW_high, c_min).
    """
    T = np.geomspace(float(band[0]), float(band[1]), int(n_samples))
    c = ref.c_of_T(T)
    c_min = float(np.nanmin(c))
    return float(n) * c_min / (4.0 * float(r_km)), c_min


def short_period_violation(ref, c_min_band, T_s):
    """How far `2W` overruns `Delta_f_zero` at period `T`, when NW was set from another band.

    *** THE COST OF TUNING FOR THE EARTHQUAKE BAND, MADE VISIBLE. *** `Delta_f_zero = c(f)/(2r)`
    and `c(f)` RISES with period, so the crossings are packed tightest at SHORT period and the
    resolution criterion binds hardest there. Setting NW from 40-80 s therefore over-smooths
    below 40 s by exactly `c_min(40-80) / c(T)`:

        T            20 s   25 s   30 s   40 s   80 s
        violation   x1.10  x1.06  x1.03  x1.00  x0.96

    **This matters far more to the PHASE axis than to the group axis.** The FTAN at 60 s uses
    only frequencies near 1/60 and never sees the short-period blurring. The picker WALKS
    across frequency -- it seeds long and tracks short -- so a 10% over-smoothing at 20 s
    degrades the very crossings the walk has to follow. That is a second, independent reason
    the two axes want different NW, on top of their two different ceilings.
    """
    cT = ref.c_of_T(np.asarray(T_s, float))
    with np.errstate(invalid="ignore", divide="ignore"):
        return float(c_min_band) / cT


def nw_lag_reach_max(n, r_km, U_kms):
    """The LARGEST NW whose spectral smoothing still reaches this path's group arrival.

    Smoothing a cross-spectrum over bandwidth `W = NW/n` averages a phase rotating at
    `2*pi*tau` per Hz, so lag content beyond `tau_max ~ n/(2*NW)` samples is attenuated.
    Requiring `tau_max >= r/U` gives

        **NW <= n * U / (2 r)**

    Stage 8 RESULT 9 refuted this as a HARD CUTOFF and that stands -- a 3,590 km arrival
    survived at 2.7x `tau_max`. What it is instead is a smooth decline, and Stage 9's probe
    measured it: a 17,462 km path at a 12 h window gave **23** usable FTAN rows at NW = 3.5
    (`tau_max` 6,171 s against a ~4,700 s arrival) and **9** at the production NW = 43.2
    (`tau_max` 500 s).

    *** THIS IS THE GROUP AXIS'S CEILING, AND IT IS ~2.15x LOOSER THAN THE PHASE AXIS'S. ***
    The resolution ceiling is `NW_high = n*c_min/(4r)`; this one is `n*U/(2r)`, so their
    ratio is `2U/c_min` ~ 2.15 for Rayleigh over 20-200 s. Combined with the hard `NW >= 3`
    taper floor, a usable bandwidth exists at all only when

        phase (resolution)   n >= 12 r / c_min
        group (lag reach)    n >=  6 r / U

    which is where the window-length requirement actually comes from. At our longest path
    (19,989 km) the group condition needs n >= 8.8 h and the phase condition 18.6 h; at the
    median (9,509 km), 4.2 h and 8.9 h.
    """
    return float(n) * float(U_kms) / (2.0 * float(r_km))


def max_distance_for_window_km(n, U_or_cmin_kms, nw_floor=3.0, axis="group"):
    """Largest r at which a usable NW still exists at this window length.

    group: r <= n*U/(2*nw_floor)      phase: r <= n*c_min/(4*nw_floor)

    Computed with c_min = 3.574 km/s (the continental reference's minimum phase velocity over
    20-200 s) and U = 3.781 km/s (its group velocity at 50 s):

        window     group axis      phase axis (resolution)
         3 h        6,807 km         3,217 km
         6 h       13,614 km         6,434 km
        12 h       27,226 km        12,867 km
        24 h       54,452 km        25,734 km

    So **12 h clears the entire corpus on the group axis** (max path 19,989 km), 6 h clears
    ~80% of it, and 3 h clears only ~28%. The phase axis is capped at 6,600 km by cycle
    decidability (`seed_admissible`) whatever the window, so its own 12 h reach of 12,900 km
    is never the binding constraint. **Neither axis needs a window longer than 24 h, which is
    what a within-day window can build.**
    """
    k = 2.0 if axis == "group" else 4.0
    return float(n) * float(U_or_cmin_kms) / (k * float(nw_floor))


def far_field_min_distance_km(T_s, c_kms, n_wavelengths=2.0):
    """`r >~ 2 lambda`: below this the Aki/Bessel far-field picture does not apply at all.

    The OTHER end of the same squeeze. At our minimum separation of 127 km even a 20 s wave
    needs ~154 km, so the shortest pairs are outside the far field for the entire band a 1 Hz
    global corpus can carry.
    """
    return float(n_wavelengths) * np.asarray(c_kms, float) * np.asarray(T_s, float)


ANALYSIS_T_LO_S = 20.0            # short end of the analysis band -- see `usable_period_window`


def trackable_period_min(r_km, c_kms, scatter_rel):
    """The SHORT-period end of the phase band: where branches stop being distinguishable.

    *** `usable_period_window` BOUNDS THE SEED AND THEN SETS `T_lo = t_lo` UNCONDITIONALLY.
    R23 is what fills that hole. *** Seeding and tracking fail for different reasons and at
    opposite ends of the band:

        SEED, at long period      decidable iff `branch_spacing > 2*eps(T)`, `eps` the
                                  reference's own path spread. Holds across the corpus --
                                  3.5x margin even at 17,462 km, which is R1 and it stands.
        TRACK, toward short period  a step onto the WRONG branch displaces the curve by
                                  `branch_spacing = c*T/(2r)`, which SHRINKS with period. Once
                                  it falls under the step-to-step scatter of a correct track,
                                  no criterion built on steps can separate the two -- which is
                                  R23, and is why the drift gate accepted a phase-scrambled
                                  null at the same 17/20 rate as the data.

    Setting `c*T/(2r) = scatter` gives the shortest trackable period

        T_min = 2 * r * scatter / c

    *** `scatter_rel` IS NOT PINNED, AND DO NOT TAKE IT FROM A TRACKED CURVE. ***
    `stage9_anchortrack.stats` records `median_excess` per track, and the obvious move is to
    feed it here. It is wrong: a nearest-neighbour tracker SELECTS the closest rung, so its
    step size is bounded by half a branch spacing by construction and comes out at a near
    constant fraction of the gap (0.19-0.49) at every distance -- the selector's own bound
    rescaled, not a property of the data. Normalising it by the gap (`D = excess/half-gap`,
    chance value 0.5) looked like the fix and was withdrawn the same day: the phase-scrambled
    null scored BETTER than the data on 19 of 20 pairs, because a scramble delivers ~4,094
    crossings at any distance and densely-packed crossings make every nearest rung close.

    So pass a scatter estimated WITHOUT a tracker in the loop -- e.g. the residual of observed
    crossing frequencies against the reference's predicted Bessel zeros, which selects nothing
    -- or treat the result as a bracket. 0.2% and 2% bracket what has been seen here.

    This is a resolution statement, not a data-quality one: a path can have an excellent
    correlation and still be untrackable below `T_min`, and the remedy is a method with no
    discrete walk (AkiEstimate's continuous Bessel fit, see R22), not a longer window.
    """
    r = np.asarray(r_km, dtype=float)
    c = np.asarray(c_kms, dtype=float)
    s = np.asarray(scatter_rel, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return 2.0 * r * s / c


def usable_period_window(r_km, ref, ref_err=None, refs=None,
                         t_lo=ANALYSIS_T_LO_S, t_hi=PASSBAND_LONG_S, n=400):
    """The analysis band for the phase axis, and whether it can be SEEDED at all.

    *** THE SEED IS WHAT HAS TO BE DECIDABLE, NOT EVERY POINT IN THE BAND. *** seislib's walk
    starts at `freqmin` -- the LONGEST period -- and tracks branch continuity upward in
    frequency from there; Round 2 verified directly that the tracked branch index then rises
    smoothly and monotonically across the whole band, with no fragmentation. So the cycle count
    is chosen ONCE, at the long-period end where `branch_spacing` is widest, and the dense
    short-period crossings are what the walk then measures. An earlier version of this function
    required decidability at every period and returned a 123-200 s band at 4,000 km -- seven
    crossings, far too few for the picker to do anything with, and a bound on the wrong
    quantity.

    So:
        T_hi = min(t_hi, far-field limit r/(2c))      where the walk is SEEDED
        seedable iff branch_spacing(r, T_hi) > 2*eps(T_hi)
        T_lo = t_lo                                   far field always holds at short period

    `t_lo` defaults to 20 s rather than the 2.5 s the response pre-filter allows: below ~20 s a
    global path is attenuated to nothing and the 1-D reference spread is already 15%. It is a
    parameter, so a regime that wants more can ask for it.

    Returns (T_min, T_max), or (nan, nan) when the seed is not decidable -- the protocol's
    "declines to judge the phase axis" case, which for this corpus is the majority.
    """
    T = np.geomspace(max(1e-3, min(t_lo, t_hi)), t_hi, n)
    c = ref.c_of_T(T)
    ok = np.isfinite(c)
    T, c = T[ok], c[ok]
    if T.size == 0:
        return float("nan"), float("nan")
    far_ok = r_km >= far_field_min_distance_km(T, c)
    if not far_ok.any():
        return float("nan"), float("nan")
    i_hi = int(np.flatnonzero(far_ok)[-1])
    T_hi, c_hi = float(T[i_hi]), float(c[i_hi])
    err = float(ref_err) if ref_err is not None else float(ref_err_of_T(T_hi, refs))
    if not np.isfinite(err) or branch_spacing(r_km, T_hi, c_hi) <= 2 * err:
        return float("nan"), float("nan")
    T_lo = float(T[0])
    if T_lo >= T_hi:
        return float("nan"), float("nan")
    return T_lo, T_hi


if __name__ == "__main__":
    refs = load_references()
    cont = refs["continental"]
    print("models:", ", ".join(sorted(refs)))
    print("\nreference error eps(T) -- measured GDM52 path-to-path spread")
    for T in (20, 30, 50, 75, 100, 150, 200):
        print("   T = {:>3} s   {:>6.2%}".format(T, float(ref_err_of_T(T, refs))))
    c200, err200 = float(cont.c_of_T(200.0)), float(ref_err_of_T(200.0, refs))
    print("\n  r (km)   branch spacing @200s   max seed r @200s   usable T window (s)")
    for r in (127, 3183, 6206, 9509, 12992, 15569, 19989):
        lo, hi = usable_period_window(r, cont, refs=refs)
        print("  {:>7,}      {:>8.2%}            {:>10,.0f}        {}".format(
            r, float(branch_spacing(r, 200.0, c200)),
            max_seed_distance_km(200.0, c200, err200),
            "none" if not np.isfinite(lo) else "{:.0f} - {:.0f}".format(lo, hi)))
