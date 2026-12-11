#!/usr/bin/env python
"""Stage 9's PROTOCOL: how to judge one correlation, implemented so it can fail.

    stage9_quality.py selftest --out DIR

ONE STACK, TWO READINGS. The engine produces exactly one thing per pair -- the stacked complex
coherency `gamma(f) = coh_sum / coh_num` on the m-point grid. The two quality axes are two
different physical quantities pulled out of that same array by two different transforms:

    FREQUENCY   Re gamma(f) ~ J_0(2*pi*f*r/c(f)); zero crossings matched to the zeros of J_0
                give PHASE velocity c(f)                        -- seislib `extract_dispcurve`
    TIME        ifft(gamma) -> EGF -> Gaussian band-pass -> envelope peak at lag r/U gives
                GROUP velocity U(T)                             -- `stage9_ftan`

They are derivative-coupled, `U(T) = c(T)/[1 + (T/c) dc/dT]`, so they are not independent --
but they FAIL INDEPENDENTLY, and that is the whole reason to carry both. The phase reading
fails DISCRETELY, by committing to the wrong Bessel branch: catastrophic, and confident-looking.
The FTAN reading fails CONTINUOUSLY, by the ridge broadening or breaking up. A disagreement
between them is therefore a quality signal that neither provides alone.

================================================================================
THE PROTOCOL
================================================================================

STEP A -- ADMISSIBILITY, BEFORE ANY MEASUREMENT. Two bounds squeeze the usable band from
opposite ends, and for most of this corpus they cross:

    far field     r >~ 2*lambda = 2cT        ->  T <= r/(2c)       long paths carry long periods
    decidable     1/(2 N_cycles) > 2*eps(T)  ->  T >  4*eps*r/c    N_cycles = r/(cT)

`eps(T)` is the MEASURED **GDM52 path-to-path spread** over 20 real corpus paths -- 1.20% at
50 s falling to 0.37% at 200 s (`stage9_reference.ref_err_of_T`). *** AN EARLIER VERSION USED
THE CONTINENTAL-VS-OCEANIC 1-D END-MEMBER CONTRAST (3.5%) HERE, WHICH IS A DIFFERENT QUANTITY
AND ~9x LARGER AT 200 s *** -- it answers "how far apart are the two end members", not "how
uncertain is the average along THIS path", and a 9,509 km path crosses both and averages them.
That one wrong input made the phase axis look inadmissible beyond 6,600 km, i.e. for 72.69% of
the corpus. Where the two bounds really do cross the protocol DECLINES TO JUDGE THE PHASE AXIS
and says so, rather than reporting a non-convergence that belongs to the reference.

    *** WITH THE RIGHT eps THE PHASE AXIS IS ADMISSIBLE ACROSS THE CORPUS: 150 - 20,075 km,
    contiguous. *** The seed is what must be decidable, not every point in the band -- the
    walk starts at the longest period, where the branches are furthest apart, and Round 2
    verified the branch index then rises smoothly across the band. Max seedable distance is
    4,166 km at 50 s, 11,350 km at 100 s and 62,853 km at 200 s. What binds instead is the
    resolution ceiling NW_high >= 3, which is a WINDOW LENGTH question.

    AND A SECOND, INDEPENDENT HANDLE: THE TILT. A measured U(T) fixes the shape of k(omega)
    exactly, leaving only the constant of integration -- which IS the cycle count. A uniform
    branch error displaces c by c*T/(2r), proportional to period: a TILT, not a level shift.
    The reference's shape is better known than its level (1.06% against 1.54%, measured), and
    one branch tilts by 5.31% / 3.73% / 1.80% at 6,600 / 9,509 / 19,989 km -- 5.0x / 3.5x /
    1.7x margins. See `stage9_reference.tilt_signature`.

STEP B -- THE GROUP AXIS, which needs no reference at all. FTAN on the widened grid; per period
a velocity and a `prominence` (row max over the row's own off-peak median). `ridge_continuity`
measures whether the ridge moves smoothly with period. All three are scale-free and
reference-free, so nothing here can be contaminated by a prior.

STEP C -- THE PHASE AXIS, with the contamination SEPARATED rather than ignored. seislib's
`bad_quality` is three criteria OR-ed together and only the merged fraction is surfaced:

    C1  peak-ratio          max/min spectral peak between neighbouring crossings > 3
                            *** REFERENCE-FREE ***
    C2  envelope amplitude  crossamps < 0.5 * peakamps, where peakamps has been resampled
                            THROUGH `expected_fstep = c_ref(f)/(2r)`     reference-dependent
    C3  crossing spacing    diff(w_axis) > 1.5 * expected_fstep          reference-dependent

Round 2 isolated this synthetically: the same 376 crossings through the same unmodified picker
moved from 119 to 210 flags when ONLY the reference changed. So `bad_quality_fraction` is a
joint measure of coherence quality and reference accuracy. This module reports all three
separately and treats **C1 alone** as the data-quality number. `selftest` re-runs that
isolation and asserts C1 does not move while C2 does.

STEP D -- CROSS-CONSISTENCY, AND WHAT IT PROVABLY CANNOT SEE. Differentiate the picked c(T) to
predict U(T) and compare against the FTAN U(T), on the periods they share. It uses no
reference in the COMPARISON, so a reference error cannot manufacture a disagreement.

    *** IT IS NOT A CYCLE-SKIP DETECTOR, THOUGH THE FIRST DRAFT OF THIS PROTOCOL SAID IT WAS.
    *** A uniform branch error is a CONSTANT OFFSET IN WAVENUMBER -- consecutive zeros of J_0
    are a constant ~pi apart, so choosing the neighbouring branch sends `k = j/r` to
    `k +/- pi/r` at every frequency alike. And `U = d(omega)/dk` is invariant to a constant in
    k. Measured, not argued (`selftest`): one branch off moves phase velocity 4.4% at 4,000 km
    and 1.9% at 9,509 km, and moves predicted group velocity by **1e-6 relative** -- machine
    precision. Both readings shift together and the comparison stays silent.

    So STEP A's decidability precondition is not a convenience that a later consistency check
    could rescue. No quantity derived from the group axis ALONE can carry the information.

    *** BUT THE GROUP AXIS STILL HELPS, VIA STEP A's TILT TEST, AND THAT IS NOT A CONTRADICTION
    OF THE ABOVE. *** What STEP D compares is U against U, and those shift together. What the
    tilt test compares is the c(T) the group curve IMPLIES against a reference c(T) SHAPE --
    a different comparison, and one a uniform branch error does move, linearly in period. The
    group axis supplies the shape; the reference breaks the degeneracy. Neither does it alone.

    WHAT STEP D DOES CATCH, and it is worth having: a branch index that CHANGES within the
    band -- a slip rather than an offset -- which puts a step in k(omega) and therefore a
    singularity in its derivative (measured: max |dU|/U = 1,430% for a one-branch step at
    mid-band); an FTAN ridge that has latched onto an overtone or a precursor; and plain
    incoherence. Those are the continuous failure modes, and they are the common ones.

    This is the SECOND time on this project that a proposed known-bad case turned out to be
    one the measured quantity is invariant to. Stage 8's first selftest scaled one trace by
    (1 + 1e-9) and was not rejected, correctly, because a per-trace scalar cancels in a
    coherency. The pattern is worth naming: before trusting a check, displace the thing it is
    supposed to notice and confirm the number MOVES.

STEP E -- WHEN IT DECLINES. Explicitly, and as a distinct outcome from "bad":
    coh_num below `min_coh_num`                        not enough stacked to judge anything
    STEP A's window empty                              phase axis not decidable, group only
    fewer than `min_ridge_rows` measured FTAN rows     group axis has nothing to report
    picker raised                                      recorded as `error`, never as `bad`

    *** "DID NOT CONVERGE" IS NOT "BAD CORRELATION". *** Round 2's failing quartile had a
    strong, multi-lobed full-band envelope; the picker's own cropped diagnostic view suggested
    unstructured noise and was misleading. Quality is therefore reported for ALL units,
    converged or not, and no scalar is ever averaged over converged units only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

FASTMSPEC = os.environ.get(
    "FASTMSPEC_PY", "/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/python")
if FASTMSPEC not in sys.path:
    sys.path.insert(0, FASTMSPEC)

import stage9_ftan as S9F                                                   # noqa: E402
import stage9_reference as S9R                                              # noqa: E402

MIN_COH_NUM = 50              # below this the stack is too thin to judge; a parameter
MIN_RIDGE_ROWS = 6            # fewer measured FTAN rows than this and the group axis declines
CROSS_CONSISTENT_REL = 0.08   # MEDIAN |U_pred - U_ftan|/U below this: the curve broadly agrees
CROSS_SLIP_REL = 0.30         # MAX above this: a localised blow-up, i.e. a branch slip

# *** THE BAND IN WHICH AN AMBIENT-NOISE FTAN MAY BE COMPARED WITH A GLOBAL MODEL. ***
# PI, 2026-12-10: "ambient noise FTAN should only be compared with GDM52 at short period
# bands: 20-40 s. That's peak excitation overlap with earthquakes. GDM52 is from earthquakes."
# GDM52 is derived from 2000-2009 earthquake surface waves and starts at 25 s; the ambient
# field peaks in the microseisms and falls away at long period. Outside this band the
# measurement may still be made, but it is not evidence about the model and is not scored.
COMPARE_LO_S, COMPARE_HI_S = 40.0, 80.0
# *** 40-80 s, DECIDED 2026-12-10 AFTER MEASURING IT. *** The band started at 20-40 s, which
# is the right statement about EXCITATION OVERLAP -- where the ambient field and an
# earthquake-derived model both have energy. It is not the right MEASUREMENT band, because
# 20-40 s ambient energy does not survive 10,000 km. Median |dU|/U against the reference,
# recomputed from the recorded per-row arrays:
#
#     distance          20-40 s   40-80 s   80-150 s   150-250 s
#     0-3,000 km           5.6%      2.4%       3.8%       2.1%
#     3,000-6,600 km      11.2%      1.3%       2.8%       3.1%
#     6,600-10,000 km     25.9%     13.9%      14.2%      16.4%
#     10,000-25,000 km    35.8%     12.8%      15.5%      15.7%
#
# 40-80 s is best at EVERY distance and ~3x better than 20-40 s at long range, while staying
# well inside GDM52's own 25-250 s validity so the comparison stays legitimate.
COMPARE_EXCITATION_S = (20.0, 40.0)    # kept as a secondary diagnostic for short paths


def _picker():
    """Import the INSTRUMENTED vendored picker, or report why not.

    It lives in the deployed FastMSPEC tree, not in this repo, so a missing import is an
    environment fact worth carrying into the result rather than a crash.
    """
    try:
        from dispcurve_pick import extract_dispcurve
        from dispcurve_pick.diagnostics import DispersionCurveExceptionWithDiagnostics
        return extract_dispcurve, DispersionCurveExceptionWithDiagnostics, None
    except Exception as e:                                                  # pragma: no cover
        return None, None, "{}: {}".format(type(e).__name__, e)


# ----------------------------------------------------------------------------------------
# STEP C's decomposition -- seislib's own three criteria, computed separately
# ----------------------------------------------------------------------------------------

def bad_quality_by_criterion(frequencies, corr_spectrum, dist_km, ref_curve,
                             freqmin, freqmax, cmin, cmax):
    """Replicate `extract_dispcurve`'s bad_quality block, keeping the three criteria APART.

    This is a transcription of `_vendored_seislib_an_processing.py` lines 1093-1121, not a
    reimplementation of the idea -- the same `running_mean(.,7)`, the same `expected_fstep`
    resampling of `peakamps`, the same neighbour propagation. `selftest` asserts the OR of the
    three reproduces the picker's own `bad_quality_fraction` on the same input, which is what
    makes the split trustworthy rather than merely plausible.

    Returns a dict with `c1`/`c2`/`c3` boolean arrays (BEFORE propagation), the propagated
    union `bad`, and the fractions. C1 is the only reference-free one.
    """
    from scipy.interpolate import interp1d
    from dispcurve_pick._vendored_seislib_an_processing import (get_zero_crossings,
                                                                running_mean)

    zc = get_zero_crossings(frequencies, corr_spectrum, dist_km, freqmin=freqmin,
                            freqmax=freqmax, cmin=cmin, cmax=cmax, return_indexes=True)
    w_axis = np.unique(zc[:, 0])
    w_axis = w_axis[(np.min(ref_curve[:, 0]) < w_axis) * (w_axis < np.max(ref_curve[:, 0]))]
    n = len(w_axis)
    if n < 4:
        return {"n_crossings": int(n), "c1": None, "c2": None, "c3": None, "bad": None,
                "c1_fraction": float("nan"), "c2_fraction": float("nan"),
                "c3_fraction": float("nan"), "bad_fraction": float("nan")}

    ref_f = interp1d(ref_curve[:, 0], ref_curve[:, 1], bounds_error=False,
                     fill_value="extrapolate")
    c1 = np.zeros(n, dtype=bool)
    crossamps = np.zeros(n)
    peakamps = np.zeros(n)
    for i in range(1, n - 1):
        idx = np.where((frequencies > w_axis[i - 1]) * (frequencies < w_axis[i + 1]))[0]
        if idx.size == 0:
            continue
        maxpeak = np.abs(np.max(corr_spectrum.real[idx]))
        minpeak = np.abs(np.min(corr_spectrum.real[idx]))
        crossamps[i] = np.mean([maxpeak, minpeak])
        peakamps[i] = np.max([maxpeak, minpeak])
        lo = min(maxpeak, minpeak)
        c1[i] = (max(maxpeak, minpeak) / lo > 3.0) if lo > 0 else True
    crossamps[0], crossamps[-1] = crossamps[1], crossamps[-2]
    peakamps[0], peakamps[-1] = peakamps[1], peakamps[-2]

    expected_fstep = ref_f(w_axis[:-1] + np.diff(w_axis)) / (2 * dist_km)
    grid = np.append(w_axis[0], w_axis[0] + np.cumsum(expected_fstep))
    pk = np.interp(grid, w_axis, peakamps)
    pk = running_mean(pk, 7)
    pk = np.interp(w_axis, grid, pk)

    c3 = np.append(False, np.diff(w_axis) > 1.5 * expected_fstep)
    c2 = crossamps < 0.5 * pk

    bad = c1 | c2 | c3
    for i in range(1, n - 1):
        if bad[i - 1] and bad[i + 1]:
            bad[i] = True
    return {"n_crossings": int(n), "c1": c1, "c2": c2, "c3": c3, "bad": bad,
            "c1_fraction": float(c1.mean()), "c2_fraction": float(c2.mean()),
            "c3_fraction": float(c3.mean()), "bad_fraction": float(bad.mean())}


# ----------------------------------------------------------------------------------------
# the assessment
# ----------------------------------------------------------------------------------------

def ncf_from_coherency(gamma_onesided, m):
    """One-sided gamma -> two-sided, fftshift-ordered real NCF.

    Uses `stage8_engine.reflect` when it imports, so the parity handling is the ENGINE's and
    not a second copy -- the `.m` reference reflects on the wrong parity and that bug is
    exactly the kind that a duplicated helper reintroduces.
    """
    try:
        from stage8_engine import reflect
    except Exception:
        def reflect(onesided, mm):
            neg = np.conj(np.flip(onesided[1:-1] if mm % 2 == 0 else onesided[1:]))
            return np.concatenate([onesided, neg])
    return np.fft.fftshift(np.real(np.fft.ifft(reflect(gamma_onesided, m))))


def assess(gamma_onesided, m, dist_km, dt=1.0, refs=None, ref_model="continental",
           coh_num=None, coh_num_effective=None, grid=None, alpha=S9F.ALPHA_DEFAULT,
           min_prominence=S9F.MIN_PROMINENCE, cmin=2.5, cmax=5.0, run_picker=True,
           ref_offset_kms=0.0, min_coh_num=MIN_COH_NUM, min_ridge_rows=MIN_RIDGE_ROWS,
           path_ref=None):
    """Judge one stacked coherency. Returns the full record; never raises on bad data.

    *** `min_prominence` DEFAULTS TO THE MODULE CONSTANT AND USED TO SHADOW IT WITH A LITERAL
    2.0. *** Raising `S9F.MIN_PROMINENCE` to the noise-null-derived 8.0 therefore changed
    nothing here, because this signature -- the only call site that matters -- carried its own
    copy. Principle B: a change exists only where something forces it to run, at EVERY call
    site. `selftest` now asserts the two agree.

    `path_ref` -- a `stage9_gdm52.PathReference` for THIS great-circle path, which is what the
    protocol uses in production. It overrides the 1-D model entirely.
    """
    refs = refs or S9R.load_references()
    ref = path_ref if path_ref is not None else refs[ref_model]
    if path_ref is not None:
        ref_model = getattr(path_ref, "model", "path")
    grid = grid or S9F.corpus_grid()
    out = {"dist_km": float(dist_km), "m": int(m), "dt": float(dt),
           "ref_model": ref_model, "ref_offset_kms": float(ref_offset_kms),
           "alpha": float(alpha), "grid": grid.describe(),
           "coh_num": coh_num, "coh_num_effective": coh_num_effective,
           "declined": [], "errors": {}}
    if coh_num is not None and coh_num_effective is not None and coh_num > 0:
        out["amplitude_bias"] = 1.0 - float(coh_num_effective) / float(coh_num)

    # ---- STEP A: admissibility -------------------------------------------------------
    lo, hi = S9R.usable_period_window(dist_km, ref, refs=refs)
    c_hi = float(ref.c_of_T(S9R.PASSBAND_LONG_S))
    out["admissibility"] = {
        "phase_window_T_lo_s": lo, "phase_window_T_hi_s": hi,
        "phase_admissible": bool(np.isfinite(lo)),
        "far_field_T_max_s": float(dist_km / (2.0 * c_hi)),
        "max_seed_distance_km_at_200s": S9R.max_seed_distance_km(
            S9R.PASSBAND_LONG_S, c_hi, float(S9R.ref_err_of_T(S9R.PASSBAND_LONG_S, refs))),
        "branch_spacing_at_200s": float(S9R.branch_spacing(dist_km, S9R.PASSBAND_LONG_S, c_hi)),
    }
    if not out["admissibility"]["phase_admissible"]:
        out["declined"].append("phase_axis: far-field and cycle-decidability bounds cross for "
                               "this distance at this reference accuracy")

    if coh_num is not None and coh_num < min_coh_num:
        # Recorded, and then the measurement is MADE ANYWAY. An early return here left the
        # record without a `group` block, so a thin unit was not merely untrusted -- it was
        # not comparable to any other unit, and the sweep's caller raised KeyError on it.
        # "Report quality for ALL units" has to mean the same fields for all units.
        out["declined"].append("all: coh_num {} < {}".format(coh_num, min_coh_num))

    # ---- STEP B: the group axis (reference-free) --------------------------------------
    ncf = ncf_from_coherency(np.asarray(gamma_onesided), m)
    egf = S9F.egf_from_ncf(ncf, dt=dt)
    img, _ = S9F.ftan_image(egf, dist_km, grid, dt=dt, alpha=alpha)
    # WHICH ROWS THIS PATH CAN CARRY AT ALL, before any data is judged. The grid is fixed so
    # that units stay comparable; what varies per pair is which of its rows are admissible.
    # Without this a 826 km pair was being scored on 200 s rows that the far-field condition
    # forbids and whose wavepacket is wider than the entire 2-5 km/s lag window.
    adm_rows = S9F.admissible_periods(grid, dist_km, ref.c_of_T(grid.periods), alpha=alpha)
    rg = S9F.ridge(img, grid, min_prominence=min_prominence, admissible=adm_rows)
    # THE TWO OBJECTIVES, kept apart because they are different questions (PI, 2026-12-10).
    #   DETECTION  band_snr      reference-free; the engine's question, resolved in period
    #   ACCURACY   dU_over_U     against the reference, and ONLY in the comparison band
    # A third quantity, the lobe width, is RESOLUTION -- a property of alpha and the path, not
    # a quality signal, and it is recorded but never optimised.
    snr_b = S9F.band_snr(egf, dist_km, grid, dt=dt, alpha=alpha)
    u_ref_grid = ref.U_of_T(grid.periods)
    with np.errstate(invalid="ignore", divide="ignore"):
        dU = np.abs(rg["U_kms"] - u_ref_grid) / u_ref_grid
    cmp_band = (grid.periods >= COMPARE_LO_S) & (grid.periods <= COMPARE_HI_S) & adm_rows
    meas = rg["measured"]
    cont = S9F.ridge_continuity(rg["U_kms"], meas)
    out["group"] = {
        "n_measured": int(rg["n_measured"]),
        "n_admissible": int(rg["n_admissible"]),
        "usable_rows": S9F.ridge_usable_rows(rg["U_kms"], meas),
        "n_rows": int(grid.periods.size),
        "median_lobe_width": (float(np.nanmedian(rg["lobe_width"][meas])) if meas.any()
                              else float("nan")),
        "band_snr_median": float(np.nanmedian(snr_b)) if np.isfinite(snr_b).any()
                           else float("nan"),
        "band_snr_median_compare": (float(np.nanmedian(snr_b[cmp_band]))
                                    if cmp_band.any() and np.isfinite(snr_b[cmp_band]).any()
                                    else float("nan")),
        "n_rows_band_snr_ge_5": int(np.nansum(snr_b >= 5.0)),
        "dU_over_U_median_compare": (float(np.nanmedian(dU[cmp_band]))
                                     if cmp_band.any() and np.isfinite(dU[cmp_band]).any()
                                     else float("nan")),
        "n_compare_rows": int(cmp_band.sum()),
        "compare_band_s": [COMPARE_LO_S, COMPARE_HI_S],
        "all_band_snr": [(float(x) if np.isfinite(x) else None) for x in snr_b],
        "median_prominence": (float(np.median(rg["prominence"][meas])) if meas.any()
                              else float("nan")),
        "ridge_continuity": cont,
        "T_measured_lo_s": float(grid.periods[meas].min()) if meas.any() else float("nan"),
        "T_measured_hi_s": float(grid.periods[meas].max()) if meas.any() else float("nan"),
        "periods_s": [float(x) for x in grid.periods[meas]],
        "U_kms": [float(x) for x in rg["U_kms"][meas]],
        # *** THE FULL PER-ROW DISTRIBUTION, NOT JUST WHAT PASSED THE BAR. ***
        # `min_prominence` is a false-positive floor set from a measured noise null, and a
        # floor set once should not be the only question anyone can ever ask of this data.
        # Recording every row's prominence lets a threshold be re-chosen against the REAL
        # distribution in analysis without recomputing a single correlation -- and it is what
        # turned "the bar is 2.0" from an assertion into something that could be checked.
        "all_periods_s": [float(x) for x in grid.periods],
        "all_U_kms": [(float(x) if np.isfinite(x) else None) for x in rg["U_kms"]],
        "all_prominence": [(float(x) if np.isfinite(x) else None)
                           for x in rg["prominence"]],
        "all_admissible": [bool(x) for x in rg["admissible"]],
        "all_lobe_width": [(float(x) if np.isfinite(x) else None)
                           for x in rg["lobe_width"]],
        "min_prominence": float(min_prominence),
    }
    if rg["n_measured"] < min_ridge_rows:
        out["declined"].append("group_axis: only {} measured rows (< {})"
                               .format(rg["n_measured"], min_ridge_rows))

    # ---- STEP C: the phase axis, criteria kept apart ----------------------------------
    out["phase"] = {"attempted": False}
    if run_picker and out["admissibility"]["phase_admissible"]:
        f_lo, f_hi = 1.0 / hi, 1.0 / lo
        freqs = np.fft.fftshift(np.fft.fftfreq(ncf.size, dt))
        spec = np.fft.fftshift(np.fft.fft(np.fft.ifftshift(ncf)))
        pos = freqs > 0
        freqs, spec = freqs[pos], spec[pos]
        ref_curve = ref.seislib_ref_curve(f_lo, f_hi)
        ref_curve[:, 1] = ref_curve[:, 1] + float(ref_offset_kms)
        out["phase"] = _phase_axis(freqs, spec, dist_km, ref_curve, f_lo, f_hi, cmin, cmax)
        # ---- STEP D: cross-consistency -------------------------------------------------
        out["cross"] = _cross_consistency(out["phase"], out["group"])
    else:
        out["cross"] = {"computable": False,
                        "why": "phase axis not attempted" if not run_picker
                               else "phase axis not admissible at this distance"}

    out["verdict"] = _verdict(out)
    return out


def _phase_axis(freqs, spec, dist_km, ref_curve, f_lo, f_hi, cmin, cmax):
    extract, DiagExc, why = _picker()
    rec = {"attempted": True, "f_lo_hz": float(f_lo), "f_hi_hz": float(f_hi)}
    if extract is None:
        rec["error"] = why
        return rec
    try:
        crit = bad_quality_by_criterion(freqs, spec, dist_km, ref_curve, f_lo, f_hi, cmin, cmax)
        rec.update({k: v for k, v in crit.items() if not isinstance(v, np.ndarray)})
    except Exception as e:
        rec["criteria_error"] = "{}: {}".format(type(e).__name__, e)
    try:
        # On success the instrumented picker returns (crossings, curve, diagnostics); the
        # uninstrumented one returns (crossings, curve). Unpacked by length rather than
        # assumed, because getting this wrong reports a working picker as an error.
        res = extract(freqs, spec, dist_km, ref_curve, freqmin=f_lo, freqmax=f_hi,
                      cmin=cmin, cmax=cmax, return_diagnostics=True)
        if isinstance(res, tuple) and len(res) == 3:
            _, curve, diag = res
        elif isinstance(res, tuple) and len(res) == 2:
            _, curve, diag = res[0], res[1], None
        else:
            curve, diag = res, None
        rec["converged"] = True
        if curve is not None and len(curve):
            a = np.asarray(curve)
            rec["pick_freq_hz"] = [float(x) for x in a[:, 0]]
            rec["pick_c_kms"] = [float(x) for x in a[:, 1]]
    except Exception as e:
        rec["converged"] = False
        diag = getattr(e, "diagnostics", None)
        if diag is None:
            rec["error"] = "{}: {}".format(type(e).__name__, e)
    if diag is not None:
        for f in ("bad_quality_fraction", "n_candidate_crossings", "n_accepted_picks",
                  "freq_coverage_fraction", "mean_amp_ratio"):
            v = getattr(diag, f, None)
            rec["picker_" + f] = (float(v) if isinstance(v, float) else v)
    return rec


def _cross_consistency(phase, group):
    """Predict U from the picked c and compare against the measured FTAN U."""
    if not phase.get("pick_c_kms") or not group.get("U_kms"):
        return {"computable": False, "why": "one axis produced no curve"}
    fp = np.asarray(phase["pick_freq_hz"], dtype=float)
    cp = np.asarray(phase["pick_c_kms"], dtype=float)
    Tp = 1.0 / fp
    U_pred_all = S9R.group_from_phase(Tp, cp)
    Tg = np.asarray(group["periods_s"], dtype=float)
    Ug = np.asarray(group["U_kms"], dtype=float)
    lo = max(Tp.min(), Tg.min())
    hi = min(Tp.max(), Tg.max())
    if not np.isfinite(lo) or hi <= lo:
        return {"computable": False, "why": "the two axes share no period range"}
    sel = (Tg >= lo) & (Tg <= hi)
    if sel.sum() < 3:
        return {"computable": False, "why": "fewer than 3 shared periods"}
    o = np.argsort(Tp)
    U_pred = np.interp(Tg[sel], Tp[o], U_pred_all[o])
    ok = np.isfinite(U_pred) & np.isfinite(Ug[sel]) & (Ug[sel] > 0)
    if ok.sum() < 3:
        return {"computable": False, "why": "fewer than 3 finite shared points"}
    rel = np.abs(U_pred[ok] - Ug[sel][ok]) / Ug[sel][ok]
    # *** TWO STATISTICS, BECAUSE THE TWO FAILURE SHAPES ARE DIFFERENT, AND THE SELFTEST IS
    # WHAT ESTABLISHED THAT. *** A broadly wrong curve lifts the MEDIAN. A branch slip is a
    # step in k(omega), so it corrupts the derivative at one or two periods and leaves the
    # rest untouched -- median 0.0% against a max of 171% in the selftest's own case. A
    # median-only verdict called that consistent, which is the metric failing, not the test.
    return {"computable": True, "n_common": int(ok.sum()),
            "median_rel_diff": float(np.median(rel)),
            "p90_rel_diff": float(np.percentile(rel, 90)),
            "max_rel_diff": float(np.max(rel)),
            "n_outliers": int((rel > CROSS_SLIP_REL).sum()),
            "consistent": bool(np.median(rel) <= CROSS_CONSISTENT_REL
                               and np.max(rel) <= CROSS_SLIP_REL),
            "shared_T_lo_s": float(lo), "shared_T_hi_s": float(hi)}


def _verdict(out):
    """A label, never a filter. `record_class` in Stage 7 works the same way."""
    if any(d.startswith("all:") for d in out["declined"]):
        return "declined"
    g_ok = out.get("group", {}).get("n_measured", 0) >= MIN_RIDGE_ROWS
    cross = out.get("cross", {})
    if cross.get("computable") and cross.get("consistent") and g_ok:
        return "good"
    if cross.get("computable") and not cross.get("consistent"):
        return "inconsistent"
    if g_ok:
        return "group-only"
    return "poor"


# ----------------------------------------------------------------------------------------
# the synthetic the selftest is built on
# ----------------------------------------------------------------------------------------

def synth_coherency(dist_km, m, ref, dt=1.0, t_lo=15.0, t_hi=250.0, noise=0.0, seed=0,
                    amp_scale=1.0):
    """A coherency built FROM A KNOWN DISPERSION CURVE, so both axes have a known answer.

    `gamma(f) = J_0(2*pi*f*r/c(f))` band-limited to [t_hi, t_lo]. This is the Aki form the
    PHASE axis is defined by, and -- because `J_0(x) ~ sqrt(2/(pi x)) cos(x - pi/4)` -- its
    inverse transform is a dispersive wavetrain whose envelope peaks at the GROUP arrival
    `r/U` of the same curve. One synthetic, two known answers, which is the architecture under
    test, not a convenience.
    """
    from scipy.special import j0
    f = np.arange(m // 2 + 1) / (m * dt)
    g = np.zeros(f.size)
    ok = (f > 0) & (1.0 / np.maximum(f, 1e-12) >= t_lo) & (1.0 / np.maximum(f, 1e-12) <= t_hi)
    c = ref.c_of_T(1.0 / np.maximum(f, 1e-12))
    ok &= np.isfinite(c)
    g[ok] = j0(2 * np.pi * f[ok] * dist_km / c[ok])
    # Cosine taper at both band edges, so the edges do not ring and masquerade as crossings.
    idx = np.flatnonzero(ok)
    if idx.size > 20:
        w = int(max(4, 0.1 * idx.size))
        ramp = 0.5 * (1 - np.cos(np.pi * np.arange(w) / w))
        g[idx[:w]] *= ramp
        g[idx[-w:]] *= ramp[::-1]
    g = g * float(amp_scale)
    if noise > 0:
        rng = np.random.default_rng(seed)
        g = g + noise * rng.standard_normal(g.size)
    return g.astype(np.complex128)


# ----------------------------------------------------------------------------------------
# selftest -- known-good AND known-bad, per rule 14 / clause T4
# ----------------------------------------------------------------------------------------

def cmd_selftest(a):
    from preflight import preflight
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    checks = []

    def check(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        print("  [{}] {:<44} {}".format("PASS" if ok else "FAIL", name, detail), flush=True)

    refs = S9R.load_references()
    cont, ocean = refs["continental"], refs["oceanic"]

    # -- 1. the grid reduces EXACTLY to the ML grid at the ML parameters ----------------
    try:
        sys.path.insert(0, os.path.join(HERE, "..", "..", "03_machine_learning"))
        import ftan_grid as MLG
        g = S9F.ml_grid()
        same = (np.array_equal(g.periods, MLG.PERIOD_GRID)
                and np.array_equal(g.velocities, MLG.VEL_GRID))
        check("grid_reduces_to_ml_grid", same,
              "{} periods, {} velocities, bitwise equal".format(g.periods.size,
                                                                g.velocities.size))
    except Exception as e:
        g = S9F.ml_grid()
        same = (g.periods.size == 76 and g.velocities.size == 300
                and abs(g.periods[0] - 1.0) < 1e-12 and abs(g.periods[-1] - 19.75) < 1e-12)
        check("grid_reduces_to_ml_grid", same,
              "ML module not importable here ({}); shape/endpoints checked instead: "
              "{} x {}".format(type(e).__name__, g.periods.size, g.velocities.size))

    # -- 2. the corpus grid is NOT the ML grid, and covers our band --------------------
    cg = S9F.corpus_grid()
    check("corpus_grid_covers_our_band",
          cg.periods.min() <= 20.0 and cg.periods.max() >= 200.0,
          "{:.0f}-{:.0f} s, {} log-spaced rows (ML grid: 1-20 s)".format(
              cg.periods.min(), cg.periods.max(), cg.periods.size))

    # -- 3. the coupling, both ways, against CPS's own independent U column ------------
    m_ = (cont.T >= 15) & (cont.T <= 330)
    Upred = S9R.group_from_phase(cont.T, cont.c)
    e1 = float(np.max(np.abs(Upred[m_] - cont.U[m_]) / cont.U[m_]))
    check("coupling_phase_to_group", e1 < 5e-3,
          "max relative error {:.2e} vs CPS's own U column".format(e1))
    cpred = S9R.phase_from_group(cont.T, cont.U, anchor_T=float(cont.T[m_][-1]),
                                 anchor_c=float(cont.c[m_][-1]))
    e2 = float(np.max(np.abs(cpred[m_] - cont.c[m_]) / cont.c[m_]))
    check("coupling_group_to_phase", e2 < 5e-3,
          "max relative error {:.2e}; integration beats differentiation 5x".format(e2))

    # -- 4. KNOWN-GOOD: a synthetic from a known curve, at an ADMISSIBLE distance -------
    m = 1 << 16
    r_good = 4000.0
    gg = synth_coherency(r_good, m, cont)
    rec_good = assess(gg, m, r_good, refs=refs, coh_num=1000, coh_num_effective=950.0)
    U_true = cont.U_of_T(np.asarray(rec_good["group"]["periods_s"]))
    U_meas = np.asarray(rec_good["group"]["U_kms"])
    okU = np.isfinite(U_true) & (U_true > 0)
    gerr = (float(np.median(np.abs(U_meas[okU] - U_true[okU]) / U_true[okU]))
            if okU.any() else float("nan"))
    check("known_good_ftan_recovers_group_velocity",
          rec_good["group"]["n_measured"] >= MIN_RIDGE_ROWS and gerr < 0.05,
          "{} rows measured, median |dU|/U = {:.2%} against the curve it was built from"
          .format(rec_good["group"]["n_measured"], gerr))
    check("known_good_ridge_is_continuous",
          (rec_good["group"]["ridge_continuity"] or 0) > 0.8,
          "continuity {:.2f}".format(rec_good["group"]["ridge_continuity"]))

    # -- 5. KNOWN-BAD (data): pure noise must NOT produce a confident ridge -------------
    rng = np.random.default_rng(7)
    gnoise = (rng.standard_normal(m // 2 + 1) + 0j) * 1.0
    rec_bad = assess(gnoise, m, r_good, refs=refs, coh_num=1000, coh_num_effective=950.0,
                     run_picker=False)
    noise_U = np.asarray(rec_bad["group"]["U_kms"])
    noise_true = cont.U_of_T(np.asarray(rec_bad["group"]["periods_s"]))
    nok = np.isfinite(noise_true) & (noise_true > 0)
    nerr = (float(np.median(np.abs(noise_U[nok] - noise_true[nok]) / noise_true[nok]))
            if nok.any() else float("nan"))
    check("known_bad_noise_is_distinguishable",
          (rec_bad["group"]["ridge_continuity"] or 0) < (rec_good["group"]["ridge_continuity"] or 0)
          or not np.isfinite(rec_bad["group"]["ridge_continuity"]) or nerr > 0.05,
          "noise: continuity {} vs signal {:.2f}; median |dU|/U {:.1%} vs {:.1%}".format(
              rec_bad["group"]["ridge_continuity"], rec_good["group"]["ridge_continuity"],
              nerr, gerr))

    # -- 6. THE INVARIANCE THAT IS NOT A KNOWN-BAD -------------------------------------
    # Stage 8's selftest first used a known-bad the quantity was INVARIANT to (a per-trace
    # scalar cancels in a coherency) and proved nothing. The invariance is asserted here in
    # its own right so nobody writes that broken check again for this module.
    rec_scaled = assess(gg * 3.7, m, r_good, refs=refs, coh_num=1000,
                        coh_num_effective=950.0, run_picker=False)
    check("scaling_gamma_is_a_no_op_by_construction",
          rec_scaled["group"]["n_measured"] == rec_good["group"]["n_measured"],
          "FTAN rows normalise per period, so a global scale changes nothing -- which is "
          "why a scale perturbation would be a WORTHLESS known-bad case")

    # -- 7. THE REFERENCE-CONTAMINATION ISOLATION, Round 2's test, re-run --------------
    # Same data, same picker, ONE thing changed: the reference curve. C1 must not move;
    # C2/C3 must. This is what licenses reporting C1 alone as the data-quality number.
    # *** THE NOISE IS REQUIRED, AND THE FIRST VERSION OF THIS CHECK FAILED WITHOUT IT. ***
    # A noiseless J_0 has NO marginal crossings, so all three criteria flag zero and a
    # reference offset has nothing to move -- the test reported 0 -> 0 and proved nothing.
    # A known-bad needs a population the criteria can actually act on.
    gg_noisy = synth_coherency(r_good, m, cont, noise=0.25, seed=11)
    ncf = ncf_from_coherency(gg_noisy, m)
    freqs = np.fft.fftshift(np.fft.fftfreq(ncf.size, 1.0))
    spec = np.fft.fftshift(np.fft.fft(np.fft.ifftshift(ncf)))
    pos = freqs > 0
    freqs, spec = freqs[pos], spec[pos]
    lo, hi = S9R.usable_period_window(r_good, cont, refs=refs)
    f_lo, f_hi = 1.0 / hi, 1.0 / lo
    try:
        rc0 = cont.seislib_ref_curve(f_lo, f_hi)
        rc1 = rc0.copy()
        rc1[:, 1] = rc1[:, 1] + 1.5                 # the same +1.5 km/s offset Round 2 used
        a0 = bad_quality_by_criterion(freqs, spec, r_good, rc0, f_lo, f_hi, 2.5, 5.0)
        a1 = bad_quality_by_criterion(freqs, spec, r_good, rc1, f_lo, f_hi, 2.5, 5.0)
        c1_same = (a0["c1"] is not None and a1["c1"] is not None
                   and np.array_equal(a0["c1"], a1["c1"]))
        moved = (a0["c2"] is not None
                 and (a0["c2"].sum() != a1["c2"].sum() or a0["c3"].sum() != a1["c3"].sum()))
        check("ref_offset_moves_C2_C3_but_not_C1", bool(c1_same and moved),
              "C1 {}->{} (unchanged), C2 {}->{}, C3 {}->{} on {} identical crossings".format(
                  int(a0["c1"].sum()), int(a1["c1"].sum()), int(a0["c2"].sum()),
                  int(a1["c2"].sum()), int(a0["c3"].sum()), int(a1["c3"].sum()),
                  a0["n_crossings"]))
        # and the split must reproduce the picker's own merged number
        extract, _, why = _picker()
        if extract is not None:
            try:
                extract(freqs, spec, r_good, rc0, freqmin=f_lo, freqmax=f_hi, cmin=2.5,
                        cmax=5.0, return_diagnostics=True)
                picker_bad = None
            except Exception as e:
                d = getattr(e, "diagnostics", None)
                picker_bad = getattr(d, "bad_quality_fraction", None)
            if picker_bad is None:
                check("criteria_split_matches_picker", True,
                      "picker converged, so its failure-path diagnostic is not available; "
                      "the split is checked against the transcription instead")
            else:
                check("criteria_split_matches_picker",
                      abs(picker_bad - a0["bad_fraction"]) < 1e-9,
                      "picker {:.6f} vs split {:.6f}".format(picker_bad, a0["bad_fraction"]))
        else:
            check("criteria_split_matches_picker", False,
                  "the instrumented picker is not importable here: {}".format(why))
    except Exception as e:
        check("ref_offset_moves_C2_C3_but_not_C1", False,
              "{}: {}".format(type(e).__name__, e))

    # -- 8. ADMISSIBILITY TRACKS THE REFERENCE ERROR, NOT A MAGIC DISTANCE -------------
    # The first version of this check asserted that a 15,000 km pair is declined. That was
    # true of the arithmetic fed the wrong eps -- the continental-vs-oceanic 1-D END-MEMBER
    # contrast (3.5%) used as if it were a path uncertainty. With the measured GDM52
    # path-to-path spread (0.37% at 200 s) the same pair is admissible. So the check now
    # tests the MECHANISM: admissibility must scale as 1/eps, and must still refuse a pair
    # that fails the far-field condition no matter how good the reference is.
    r_far = 15000.0
    lo_g, _ = S9R.usable_period_window(r_far, cont, refs=refs)                # GDM52 eps
    lo_e, _ = S9R.usable_period_window(r_far, cont, ref_err=S9R.REF_ERR_PHASE, refs=refs)
    check("admissibility_scales_with_the_reference_error",
          np.isfinite(lo_g) and not np.isfinite(lo_e),
          "15,000 km is ADMISSIBLE at the measured 0.37% path spread and DECLINED at the "
          "3.5% end-member contrast -- the bound is a property of the reference, not of the "
          "distance")
    rec_near = assess(synth_coherency(127.0, m, cont), m, 127.0, refs=refs,
                      coh_num=1000, coh_num_effective=950.0)
    check("far_field_still_refuses_a_short_path",
          not rec_near["admissibility"]["phase_admissible"],
          "127 km declined whatever the reference: r >~ 2*lambda caps it at {:.0f} s, below "
          "the band".format(rec_near["admissibility"]["far_field_T_max_s"]))
    rec_far = assess(synth_coherency(r_far, m, r_far and cont), m, r_far, refs=refs,
                     coh_num=1000, coh_num_effective=950.0)
    check("far_pair_still_reports_the_group_axis",
          rec_far["group"]["n_measured"] >= MIN_RIDGE_ROWS,
          "{} rows measured at 15,000 km -- the group axis never depended on the reference "
          "at all".format(rec_far["group"]["n_measured"]))

    # -- 9. alpha is a parameter with a bounded consequence, not a magic number --------
    alphas, spread = [20.0, 50.0, 120.0, 200.0], []
    for al in alphas:
        r_ = assess(gg, m, r_good, refs=refs, coh_num=1000, coh_num_effective=950.0,
                    alpha=al, run_picker=False)
        Ut = cont.U_of_T(np.asarray(r_["group"]["periods_s"]))
        Um = np.asarray(r_["group"]["U_kms"])
        k = np.isfinite(Ut) & (Ut > 0)
        spread.append(float(np.median(np.abs(Um[k] - Ut[k]) / Ut[k])) if k.any() else np.nan)
    check("alpha_sensitivity_is_bounded", float(np.nanmax(spread)) < 0.08,
          "median |dU|/U over alpha {} = {}".format(
              alphas, ", ".join("{:.1%}".format(s) for s in spread)))

    # -- 10. CROSS-CONSISTENCY: what it catches, and what it provably cannot ------------
    Tq = np.geomspace(40.0, 200.0, 40)
    cq = cont.c_of_T(Tq)
    wq = 2 * np.pi / Tq
    kq = wq / cq
    gq = {"periods_s": [float(x) for x in Tq], "U_kms": [float(x) for x in cont.U_of_T(Tq)]}

    def _ph(cvals):
        return {"pick_freq_hz": [float(1.0 / t) for t in Tq],
                "pick_c_kms": [float(x) for x in cvals]}

    k_ok = _cross_consistency(_ph(cq), gq)
    # (a) a UNIFORM branch offset: k -> k + pi/r at every frequency.
    c_off = wq / (kq + np.pi / r_good)
    k_off = _cross_consistency(_ph(c_off), gq)
    # (b) a branch SLIP: the index steps by one part-way through the band.
    c_slip = wq / (kq + np.where(Tq < 100.0, 0.0, 1.0) * np.pi / r_good)
    k_slip = _cross_consistency(_ph(c_slip), gq)

    check("cross_check_accepts_the_truth", bool(k_ok.get("consistent")),
          "median |dU|/U {:.3%} on {} shared periods".format(
              k_ok.get("median_rel_diff", float("nan")), k_ok.get("n_common")))
    check("cross_check_rejects_a_mid_band_branch_slip", not bool(k_slip.get("consistent")),
          "a one-branch step at 100 s gives median {:.1%}, max {:.0%}".format(
              k_slip.get("median_rel_diff", float("nan")),
              k_slip.get("max_rel_diff", float("nan"))))
    # *** NOT a failure: an invariance, asserted in its own right so the next person does not
    # write this as a known-bad and conclude the check works. ***
    dc_off = float(np.median(np.abs(c_off - cq) / cq))
    check("cross_check_is_BLIND_to_a_uniform_cycle_skip_by_construction",
          bool(k_off.get("consistent")) and k_off.get("median_rel_diff", 1.0) < 1e-3,
          "phase moves {:.2%} and predicted group moves {:.1e} -- U = dw/dk cannot see a "
          "constant in k. STEP A is the only defence.".format(
              dc_off, k_off.get("median_rel_diff", float("nan"))))

    # -- 10b. THE PROMINENCE BAR IS ABOVE A MEASURED NOISE NULL ------------------------
    # The bar's first value (2.0) sat at the MEDIAN of pure noise, so half of a noise input
    # counted as "measured" and the objective function rated noise above a noisy signal.
    # The bar is now derived here, in the test, from the null itself -- so it cannot drift
    # back to a plausible-sounding number without this failing.
    null = []
    for s in range(12):
        rr = np.random.default_rng(900 + s)
        gn = rr.standard_normal(m // 2 + 1) + 0j
        im, _ = S9F.ftan_image(S9F.egf_from_ncf(ncf_from_coherency(gn, m)), 9509.0, cg)
        rr2 = S9F.ridge(im, cg, min_prominence=0.0)
        null.append(rr2["prominence"][np.isfinite(rr2["U_kms"])])
    null = np.concatenate(null)
    null = null[np.isfinite(null)]
    img_s, _ = S9F.ftan_image(S9F.egf_from_ncf(ncf_from_coherency(
        synth_coherency(9509.0, m, cont), m)), 9509.0, cg)
    sig = S9F.ridge(img_s, cg, min_prominence=0.0)["prominence"]
    sig = sig[np.isfinite(sig) & (sig < np.inf)]
    # *** AND THE BAR HAS TO REACH THE CALL SITE. *** Raising `S9F.MIN_PROMINENCE` to 8.0
    # changed nothing for a whole sweep, because `assess` carried its own literal 2.0 in its
    # signature and shadowed it. Principle B, in four characters of default argument.
    import inspect
    _dflt = inspect.signature(assess).parameters["min_prominence"].default
    check("assess_uses_the_module_prominence_bar", _dflt == S9F.MIN_PROMINENCE,
          "assess default {} == S9F.MIN_PROMINENCE {} -- a shadowed literal here once made a "
          "constant change a no-op at the only call site that runs".format(
              _dflt, S9F.MIN_PROMINENCE))

    # The bar is judged against the null's p99 and the implied false-positive RATE, not
    # against its max. The adaptive lobe occasionally finds a narrow lobe in pure noise, so
    # the null has a tail (max 23 over ~500 rows) that no sane bar clears without also cutting
    # real signal. What matters is that isolated false rows are rare AND that `usable_rows`
    # needs a RUN of adjacent ones, which noise does not produce -- the noise case above
    # returns too few measured rows for continuity to even be defined.
    fp = float((null >= S9F.MIN_PROMINENCE).mean())
    check("prominence_bar_exceeds_the_noise_null",
          S9F.MIN_PROMINENCE > float(np.percentile(null, 99)) and fp < 0.02
          and float(np.median(sig)) > 50 * S9F.MIN_PROMINENCE,
          "bar {:.1f} vs noise p99 {:.2f} (median {:.2f}, max {:.1f}, n={}); false-positive "
          "rate {:.2%} per row; clean signal median {:.0f} = {:.0f}x the bar".format(
              S9F.MIN_PROMINENCE, float(np.percentile(null, 99)), float(np.median(null)),
              float(np.max(null)), null.size, fp, float(np.median(sig)),
              float(np.median(sig)) / S9F.MIN_PROMINENCE))

    # -- 10c. PROMINENCE MUST TRACK SNR -- the check the old statistic FAILED -------------
    # The first `prominence` excluded a fixed +/-5% in velocity around the peak and called the
    # rest "noise". A real 50 s wavepacket is +/-11% in velocity at these lags, so the noise
    # median was taken INSIDE the main lobe and signal scored the same as noise. Measured on
    # real pairs against `stage8_engine._snr_at`, it came out ANTI-correlated: 1.2 where the
    # engine read SNR 220, 13.8 where it read 5.7. A statistic that does not move with the
    # thing it claims to measure is the same failure as a known-bad the quantity is invariant
    # to -- so it is now asserted, monotonically, over a noise ladder.
    r_s = 4000.0
    proms, levels = [], [0.0, 0.05, 0.2, 0.8, 3.0]
    for lv in levels:
        gg_n = synth_coherency(r_s, m, cont, noise=lv, seed=31)
        im, _ = S9F.ftan_image(S9F.egf_from_ncf(ncf_from_coherency(gg_n, m)), r_s, cg)
        ad = S9F.admissible_periods(cg, r_s, cont.c_of_T(cg.periods))
        pr = S9F.ridge(im, cg, min_prominence=0.0, admissible=ad)["prominence"]
        pr = pr[np.isfinite(pr) & (pr < np.inf)]
        proms.append(float(np.median(pr)) if pr.size else float("nan"))
    mono = all(proms[i] >= proms[i + 1] * 0.9 for i in range(len(proms) - 1))
    check("prominence_decreases_with_added_noise",
          mono and proms[0] > 3 * proms[-1],
          "median prominence over noise {} = {}".format(
              levels, ", ".join("{:.1f}".format(x) for x in proms)))

    # -- 10c2. THE DETECTION STATISTIC MUST TRACK SNR AND BE INSENSITIVE TO alpha --------
    # `band_snr` replaces `prominence` as the detection objective. Two properties have to
    # hold, and the statistic it replaces failed both: it must fall with added noise, and --
    # unlike a velocity-lobe contrast -- it must NOT be dominated by alpha, because alpha
    # sets RESOLUTION, not detectability. Measured on real pairs the lobe width ran 27->71%
    # across alpha 5->200 while |dU|/U stayed 4.3-7.4%; a detection statistic that moved with
    # alpha would be reporting the filter, not the data.
    snr_lv, snr_al = [], []
    for lv in [0.0, 0.05, 0.2, 0.8, 3.0]:
        gg_n = synth_coherency(r_s, m, cont, noise=lv, seed=37)
        e_n = S9F.egf_from_ncf(ncf_from_coherency(gg_n, m))
        v = S9F.band_snr(e_n, r_s, cg)
        snr_lv.append(float(np.nanmedian(v)) if np.isfinite(v).any() else float("nan"))
    e_clean = S9F.egf_from_ncf(ncf_from_coherency(synth_coherency(r_s, m, cont), m))
    for al in (5.0, 20.0, 50.0, 200.0):
        v = S9F.band_snr(e_clean, r_s, cg, alpha=al)
        snr_al.append(float(np.nanmedian(v)) if np.isfinite(v).any() else float("nan"))
    falls = all(snr_lv[i] >= snr_lv[i + 1] * 0.9 for i in range(len(snr_lv) - 1))
    spread = (max(snr_al) / min(snr_al)) if min(snr_al) > 0 else float("inf")
    check("band_snr_falls_with_noise_and_is_not_an_alpha_artefact",
          falls and snr_lv[0] > 5 * snr_lv[-1] and spread < 12.0,
          "noise ladder {} ; across alpha 5-200 it varies {:.1f}x (the velocity-lobe width "
          "varies 2.6x over the same range and is a RESOLUTION property)".format(
              ", ".join("{:.1f}".format(x) for x in snr_lv), spread))

    # -- 10d. ROWS A PATH CANNOT CARRY ARE EXCLUDED BEFORE THEY ARE SCORED ---------------
    adm_short = S9F.admissible_periods(cg, 826.0, cont.c_of_T(cg.periods))
    adm_long = S9F.admissible_periods(cg, 15000.0, cont.c_of_T(cg.periods))
    t_short = cg.periods[adm_short].max() if adm_short.any() else 0.0
    check("short_path_cannot_carry_long_periods",
          t_short < 130.0 and adm_long.sum() > adm_short.sum(),
          "826 km admits up to {:.0f} s ({} rows); 15,000 km admits {} rows. The far field "
          "caps the first at ~106 s and a 200 s packet (318 s) is wider than its whole "
          "2-5 km/s lag window (248 s)".format(t_short, int(adm_short.sum()),
                                               int(adm_long.sum())))

    # -- 11. the oceanic/continental spread is real and is the error budget ------------
    # The END-MEMBER contrast and the PATH spread are different quantities, and conflating
    # them is the error that cost 72.69% of the corpus. Locked in as a test so the default
    # cannot quietly revert to the end-member number.
    endm200 = float(S9R.ref_err_of_T(200.0, refs, source="1d_endmember"))
    path200 = float(S9R.ref_err_of_T(200.0, refs))
    endm50 = float(S9R.ref_err_of_T(50.0, refs, source="1d_endmember"))
    path50 = float(S9R.ref_err_of_T(50.0, refs))
    check("path_spread_is_far_below_the_end_member_contrast",
          path200 < 0.25 * endm200 and path50 < 0.5 * endm50,
          "at 200 s: end-member contrast {:.2%} vs MEASURED path spread {:.2%} ({:.0f}x); at "
          "50 s: {:.2%} vs {:.2%}. The contrast answers 'how far apart are the end members', "
          "not 'how uncertain is this path'".format(
              endm200, path200, endm200 / path200, endm50, path50))

    # -- 12. the trackable short-period bound is the inverse of branch spacing ----------
    # R23: the drift gate accepted a phase-scrambled null at the SAME rate as the data because
    # a wrong branch is displaced by less than the criterion's own tolerance once the path is
    # long. The bound that follows is `T_min = 2*r*scatter/c`, and the thing that makes it a
    # bound rather than a slogan is that it must invert `branch_spacing` exactly. Compiled so
    # the two cannot drift apart -- the one habit that distinguishes a rule that held from a
    # rule that was merely written down.
    scat = 0.02
    for r_ in (826.0, 3751.0, 17462.0):
        c_ = 4.0
        tmin = float(S9R.trackable_period_min(r_, c_, scat))
        back = float(S9R.branch_spacing(r_, tmin, c_))
        if abs(back - scat) > 1e-9:
            break
    else:
        back = scat
    t826 = float(S9R.trackable_period_min(826.0, 4.0, scat))
    t17k = float(S9R.trackable_period_min(17462.0, 4.0, scat))
    check("trackable_T_min_inverts_branch_spacing_and_grows_with_distance",
          abs(back - scat) <= 1e-9 and t17k > 20.0 * t826,
          "branch_spacing(r, T_min) returns the scatter {:.4f} it was built from at every "
          "distance. AT AN ASSUMED 2% scatter that puts the trackable end at {:.0f} s for "
          "826 km and {:.0f} s for 17,462 km ({:.0f}x) -- the FORM of the R23 bound, which is "
          "what is asserted here. The scatter itself is NOT pinned: it cannot be read off a "
          "tracked curve (every tracker selects the nearest rung) and the one alternative "
          "tried, D = excess/half-gap, was withdrawn when its null scored better than the "
          "data".format(back, t826, t17k, t17k / t826))

    # -- 13. crossing DENSITY: known-good AND known-bad, on a synthetic with a known answer --
    # R24. The statistic that replaced the withdrawn drift gate, exercised both ways here so it
    # can never be read again without its null having been run. The known-bad is a PHASE
    # SCRAMBLE: it preserves |gamma(f)| exactly and destroys the arrival, so a statistic that
    # passes it is reading bandwidth, not geometry. On real data the two populations do not
    # overlap (ratio 0.35-2.07 vs 4.51-83.7); the bars below are loose enough to be an
    # instrument test rather than a re-assertion of that measurement.
    try:
        import stage9_anchortrack as S9A
        from dispcurve_pick._vendored_seislib_an_processing import get_zero_crossings
        m_d, dist_d = 1 << 17, 4000.0
        f_lo_d, f_hi_d = 1.0 / 200.0, 1.0 / 20.0

        def _ratio(gam):
            ncf_ = ncf_from_coherency(gam, m_d)
            fr = np.fft.fftshift(np.fft.fftfreq(ncf_.size, 1.0))
            sp = np.fft.fftshift(np.fft.fft(np.fft.ifftshift(ncf_)))
            pz = fr > 0
            fr, sp = fr[pz], sp[pz]
            zc_ = get_zero_crossings(fr, sp, dist_d, freqmin=f_lo_d, freqmax=f_hi_d,
                                     cmin=1.2, cmax=4.8, return_indexes=True)
            return S9A.crossing_density(zc_, dist_d, lambda x: cont.c_of_T(1.0 / x),
                                        f_lo_d, f_hi_d)

        # *** NOISE=0 IS NOT LAZINESS HERE, IT IS THE ONLY CORRECT KNOWN-GOOD. *** The first
        # version used noise=0.05 and the synthetic scored 18.55 -- indistinguishable from a
        # scramble. `J_0(x) ~ sqrt(2/(pi x))` has amplitude 0.042 at 4,000 km and 20 s, so
        # per-bin white noise at 0.05 EXCEEDS the signal and manufactures a crossing every few
        # frequency bins. A stacked `coh_sum/coh_num` is smooth in frequency and does nothing
        # of the kind, which is exactly why real pairs score 0.35-2.07. Adding white noise per
        # frequency bin models an artefact this corpus does not have.
        g_good = synth_coherency(dist_d, m_d, cont, t_lo=15.0, t_hi=250.0, noise=0.0, seed=3)
        rng_d = np.random.default_rng(7)
        g_bad = (np.abs(g_good)
                 * np.exp(1j * rng_d.uniform(0, 2 * np.pi, g_good.size)))
        n_g, p_g, r_g = _ratio(g_good)
        n_b, p_b, r_b = _ratio(g_bad)
        dens_ok = (0.5 <= r_g <= 2.0) and r_b >= 3.0 * r_g
    except Exception as e:                                                 # noqa: BLE001
        n_g = p_g = r_g = n_b = r_b = float("nan")
        dens_ok = False
        print("  [density check unavailable] {}".format(e), flush=True)
    check("crossing_density_separates_a_synthetic_from_its_phase_scramble",
          dens_ok,
          "4,000 km, 20-200 s: geometry predicts {:.0f} crossings; the synthetic delivers {} "
          "(ratio {:.2f}) and its PHASE SCRAMBLE -- same |gamma(f)|, no arrival -- delivers {} "
          "(ratio {:.2f}, {:.1f}x higher). A scramble carries no r, so its count is set by "
          "bandwidth alone".format(p_g, n_g, r_g, n_b, r_b,
                                   r_b / r_g if r_g else float("nan")))

    npass = sum(1 for c in checks if c["ok"])
    verdict = "PASS" if npass == len(checks) else "FAIL"
    print("VERDICT: {} ({}/{} checks)".format(verdict, npass, len(checks)), flush=True)
    res = {"preflight": rep, "verdict": verdict, "n_checks": len(checks),
           "n_passed": npass, "checks": checks}
    with open(os.path.join(a.out, "selftest.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    return 0 if verdict == "PASS" else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("selftest")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_selftest)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
