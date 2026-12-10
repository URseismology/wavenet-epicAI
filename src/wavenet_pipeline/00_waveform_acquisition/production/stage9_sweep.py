#!/usr/bin/env python
"""Stage 9's experiments: the stratified sample, the window-length test, and the (n, NW) sweep.

    stage9_sweep.py sample --out DIR [--per-decile 2] [--min-days 300] [--max-bias 0.10]
    stage9_sweep.py winlen --out DIR --sample F.json [--days 200] [--only IDX]
    stage9_sweep.py sweep  --out DIR --sample F.json [--days 200] [--only IDX]

EVERY CORRELATION HERE IS COMPUTED BY `stage8_engine`'s OWN FUNCTIONS -- `build_windows_day`,
`StationTransform`, `coherency_onesided`, `pad_grid`, `Reader`. Not a copy of them. A
parameter study that measured a reimplementation would be choosing (n, NW) for a transform
that production does not run, and the engine's 18-check selftest would not cover it.

WHAT IS SWEPT, AND WHY NOT BELOW NW_high
  n     3 h / 6 h / 12 h / 24 h, i.e. 10,801 / 21,601 / 43,201 / 86,401 samples. The reference
        convention is `hours*3600 + 1`. 24 h is the ceiling a within-day window can reach;
        anything beyond is a cross-day change to the engine, not a parameter.
  NW    AS A MULTIPLE OF THAT PAIR'S OWN `NW_high(r) = N*c_min/(4r)`, because Round 2 showed
        the normalised variable is the one that behaves consistently across distance (H1).
        The grid runs 0.7x to 3.0x. *** IT DELIBERATELY EXTENDS ABOVE 1.0x AND NOT FAR BELOW.
        *** Round 2 found convergence and both quality scalars still improving monotonically
        at 1.5x the resolution ceiling with no turnover, and recommended 2.0-3.0x; the
        bias-variance framework's predicted interior optimum was NOT found. Sweeping below
        would re-measure the part that is already settled.
  floor EVERY grid point is floored at NW >= 3.5 BY CONSTRUCTION. `FastMultitaper` RAISES at
        K = 0 below NW ~ 3, and Round 2 lost 65 of 300 sweep points -- 51% of its farthest
        quartile -- to exactly that. Their standing instruction was to floor the grid rather
        than rediscover the floor, so the floor is in the grid builder and the number of
        points it lifted is reported.

WHAT IS MEASURED: the full `stage9_quality.assess` record for EVERY unit, converged or not.
Round 2's own caveat is that its quality scalars were averaged over converged units only, so
as convergence fell the average was taken over a shrinking, selected subset -- as few as 3.
Nothing here is conditioned on convergence.

THE OBJECTIVE IS `group.usable_rows`: the longest run of adjacent periods over which the FTAN
ridge is measured and smooth. A count, reference-free, and no invented weights between
incommensurable quantities.

SAMPLE CONSTRUCTION -- the constraints are the ones that have already cost this project.
  * Stratified by DISTANCE DECILE, so the answer is a function of regime rather than an
    average over one.
  * NO STATION APPEARS TWICE IN THE WHOLE SAMPLE. Stage 5 put G.DRV in three of five pairs and
    tested one station's data three times.
  * Every floor is a QUERY FILTER on a column (`shared_days_effective`, `amplitude_bias`),
    never a hand-pick -- Stage 7's rule.
  * `needs_resample` pairs are excluded. The on-read 124/125 resample is correct and is
    exercised by the engine's own selftest; carrying it into a parameter study would add a
    variable to an experiment whose point is to isolate two.
  * FIXED ACROSS THE SWEEP, so every (n, NW) comparison is within-pair.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import stage8_engine as E                                                   # noqa: E402
import stage9_ftan as S9F                                                   # noqa: E402
import stage9_quality as S9Q                                                # noqa: E402
import stage9_reference as S9R                                              # noqa: E402
from preflight import preflight                                             # noqa: E402

SPD = 86400
WINDOWS = [3, 6, 12]
# *** 24 h IS GONE, AND NOT BY CHOICE. *** Under the reference convention n = hours*3600 + 1,
# a 24 h window needs 86,401 samples and a day holds 86,400, so it is ALREADY a cross-day
# window. `stage8_engine.build_windows_day` used to emit a CONSTANT there (a one-element
# slice broadcast across the window) and now refuses. Every 24 h number in the 2026-12-09
# sweep was that artefact. See the stage doc, R6.

ALPHAS = [5.0, 10.0, 20.0, 50.0]
# *** alpha IS SWEPT FOR ALMOST NOTHING, WHICH IS WHY IT IS SWEPT AT EVERY POINT. *** It is a
# property of the FTAN band-pass applied to the finished stack, not of the correlation, so a
# whole alpha ladder nests inside one (n, NW) stack and costs a few seconds of filtering
# against ~60 s of stacking. Measured on real pairs: alpha moves the velocity-lobe width
# 27% -> 71% (resolution) while leaving |dU|/U at 4.3-7.4% (accuracy) and band SNR within
# 2.6x (detection). Those are three different things and the sweep records all three.
NW_FRACTIONS = [0.7, 1.0, 1.5, 2.0, 3.0]       # of this pair's own NW_high(r)
NW_ABSOLUTE = [3.5, 6.0, 11.0, 20.0, 40.0, 80.0]
# *** THE FRACTION GRID DEGENERATES WHERE IT MATTERS MOST, SO AN ABSOLUTE LADDER RUNS BESIDE
# IT. *** `NW_high` falls below the NW ~ 3 taper floor for most of this corpus at 3 h and 6 h
# -- 0.6 at 17,462 km -- so every fraction from 0.7x to 3.0x lifts to the same floored point
# and the NW axis collapses to ONE value for exactly the pairs the stage exists for. The
# 2026-12-09 probe showed NW is not a minor axis there: at a 12 h window on that pair,
# NW = 3.5 gave 23 usable rows and the production NW = 43.2 gave 9. Round 2's normalised
# variable (H1) is still the right one where a viable window exists; this ladder is what
# probes the regime where it does not.
NW_FLOOR = 3.5                                 # hard: FastMultitaper RAISES at K = 0 near 3
NW_MAX = 90.0                                  # a COST bound, not a physics one -- see below
# *** THE CEILING IS AS REAL AS THE FLOOR AND IS REPORTED THE SAME WAY. *** `NW_high(r)` grows
# with N and shrinks with r, so a 24 h window on a 500 km path gives NW_high ~ 155 and the
# recommended 3x lands at ~465. K grows roughly as 2*NW, and the hoisted transform is
# (m/2+1, nwin, K) complex128 with a length-m FFT per taper -- at K ~ 930 that is GB of memory
# and seconds per station-day, for a regime where the resolution ceiling is nowhere near the
# binding constraint anyway. 90 is chosen to sit just above the production default at the
# longest window (wband = 0.001 -> NW = 86.4 at n = 86,401) so that default is always IN the
# grid rather than clipped out of it. Every point the cap lowered is counted and reported.


def log(m):
    print("[s9] {}".format(m), flush=True)


def nw_high(n, dist_km, ref, band=S9R.BAND_MEASURE):
    """Thin wrapper on `stage9_reference.nw_high` -- the BAND is now explicit and required.

    Both ceilings live in `stage9_reference` so they sit beside each other: the resolution
    ceiling this computes, and `nw_lag_reach_max`, which is the one the GROUP axis actually
    obeys (R19). Keeping them in two modules is how they got conflated in the first place.
    """
    return S9R.nw_high(n, dist_km, ref, band=band)


def nw_grid(n, dist_km, ref, fractions=NW_FRACTIONS, floor=NW_FLOOR, cap=NW_MAX,
            band=S9R.BAND_MEASURE):
    """The NW points for this (n, r), floored AND capped.

    Returns (list of (nw, fraction, bound), n_lifted, n_capped) where `bound` is
    "" / "floor" / "cap", so every row of the sweep says whether its NW was the one the
    fraction asked for or the one a bound allowed. The production default NW = n/1000 is
    always appended, because the table this feeds has to be able to say what the setting
    already in the code would have given.
    """
    nwh, _ = nw_high(n, dist_km, ref, band=band)
    out, lifted, capped = [], 0, 0
    for fr in fractions:
        nw, bound = nwh * fr, ""
        if nw < floor:
            nw, bound, lifted = floor, "floor", lifted + 1
        elif nw > cap:
            nw, bound, capped = cap, "cap", capped + 1
        out.append((float(nw), float(fr), bound))
    for nw in NW_ABSOLUTE:
        if floor <= nw <= cap:
            out.append((float(nw), float(nw) / nwh, "absolute"))
    out.append((float(n) / 1000.0, float(n) / 1000.0 / nwh, "production_wband_0.001"))
    # Deduplicate the points a bound collapsed onto each other, keeping the first.
    seen, uniq = set(), []
    for nw, fr, bound in out:
        key = round(nw, 6)
        if key in seen:
            continue
        seen.add(key)
        uniq.append((nw, fr, bound))
    return uniq, lifted, capped


# ----------------------------------------------------------------------------------------
# the sample
# ----------------------------------------------------------------------------------------

def cmd_sample(a):
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    pairs, jobs, _, _ = E.load_index()
    n_all = len(pairs)

    q = pairs[(pairs.shared_days_effective >= a.min_days)
              & (pairs.amplitude_bias <= a.max_bias)
              & (~pairs.needs_resample)
              & (~pairs.not_earth)]
    log("query filter: {:,} of {:,} pairs survive "
        "(shared_days_effective >= {}, amplitude_bias <= {}, not needs_resample)"
        .format(len(q), n_all, a.min_days, a.max_bias))

    # Deciles of the FULL corpus, not of the filtered subset: the strata have to describe the
    # population the answer will be applied to, not the population that happened to survive.
    edges = np.percentile(pairs.dist_km.values, np.arange(0, 101, 10))
    chosen, used = [], set()
    for d in range(10):
        lo, hi = edges[d], edges[d + 1]
        band = q[(q.dist_km >= lo) & (q.dist_km <= hi if d == 9 else q.dist_km < hi)]
        band = band.sort_values(["shared_days_effective", "pair_id"],
                                ascending=[False, True])
        took = 0
        for _, r in band.iterrows():
            if took >= a.per_decile:
                break
            if r.sta_a in used or r.sta_b in used:
                continue           # NO STATION TWICE -- the G.DRV lesson, enforced not advised
            used.add(r.sta_a)
            used.add(r.sta_b)
            chosen.append({"decile": d, "dist_lo_km": float(lo), "dist_hi_km": float(hi),
                           "pair_id": int(r.pair_id), "sta_a": r.sta_a, "sta_b": r.sta_b,
                           "dist_km": float(r.dist_km),
                           "shared_days_effective": float(r.shared_days_effective),
                           "shared_days_Z": int(r.shared_days_Z),
                           "amplitude_bias": float(r.amplitude_bias),
                           "record_class": str(r.record_class)})
            took += 1
        if took < a.per_decile:
            log("  decile {}: only {} of {} requested -- the no-reuse constraint or the "
                "filter bound it".format(d, took, a.per_decile))

    refs = S9R.load_references()
    cont = refs["continental"]
    for c in chosen:
        lo, hi = S9R.usable_period_window(c["dist_km"], cont, refs=refs)
        c["phase_admissible"] = bool(np.isfinite(lo))
        c["phase_T_lo_s"], c["phase_T_hi_s"] = lo, hi
        for h in WINDOWS:
            nwh, cmin = nw_high(h * 3600 + 1, c["dist_km"], cont)
            c["nw_high_{}h".format(h)] = round(nwh, 3)
        c["c_min_kms"] = round(cmin, 4)

    res = {"preflight": rep, "n_pairs_corpus": int(n_all), "n_pairs_filtered": int(len(q)),
           "per_decile": a.per_decile, "min_days": a.min_days, "max_bias": a.max_bias,
           "decile_edges_km": [float(x) for x in edges],
           "n_stations_used": len(used), "sample": chosen,
           "host": E.host_fingerprint()}
    p = os.path.join(a.out, "sample.json")
    with open(p, "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    log("{} pairs, {} distinct stations -> {}".format(len(chosen), len(used), p))
    log("")
    log("  dec        dist_km   eff.days  bias   NW_high 3h/6h/12h/24h    phase")
    for c in chosen:
        log("  {:>3}  {:>12,.0f}   {:>8,.0f}  {:>4.1%}   {:>5.1f} {:>5.1f} {:>5.1f} {:>5.1f}"
            "    {}".format(c["decile"], c["dist_km"], c["shared_days_effective"],
                            c["amplitude_bias"], c["nw_high_3h"], c["nw_high_6h"],
                            c["nw_high_12h"], c["nw_high_24h"],
                            "yes" if c["phase_admissible"] else "declined"))
    return 0


# ----------------------------------------------------------------------------------------
# stacking one pair at one (n, NW), through the ENGINE
# ----------------------------------------------------------------------------------------

class PairDays(object):
    """A pair's chosen days, read ONCE and held, so an (n, NW) grid costs transforms only.

    Reading dominates an isolated pair -- 0.115 s per station-day against 0.063 s for the
    transform -- and a 20-point grid would otherwise pay it twenty times. The day ARRAYS are
    what is cached, never a transform: `StationTransform` depends on (n, NW, m) and caching
    one across grid points is exactly how a sweep ends up measuring the wrong thing.
    """

    def __init__(self, sa, sb, jobs, days, allow_offrate=False):
        self.sa, self.sb = sa, sb
        ja = jobs[jobs.station == sa].set_index("day_index")
        jb = jobs[jobs.station == sb].set_index("day_index")
        common = sorted(set(ja.index) & set(jb.index))
        sel = sorted(sorted(common, key=lambda d: -(ja.fill[d] * jb.fill[d]))[:days])
        reader = E.Reader(allow_offrate=allow_offrate)
        self.xa, self.xb, self.fill = [], [], []
        try:
            for d in sel:
                u = reader.day(sa, ja.channel[d], int(d))
                v = reader.day(sb, jb.channel[d], int(d))
                if u is None or v is None:
                    continue
                self.xa.append(u)
                self.xb.append(v)
                self.fill.append(float(ja.fill[d]) * float(jb.fill[d]))
        finally:
            reader.close()
        self.n_days = len(self.xa)
        self.days_available = len(common)


def stack(pd_, n, nw, pad="composite-linear"):
    """One pair at one (n, NW) -> (gamma_onesided, m, coh_num, coh_num_effective, K, r, secs).

    `FastMultitaper` raises below the K = 0 floor; that is caught and returned as a reason
    rather than killing the sweep, because the whole point of flooring the grid is to know
    when the floor was still hit.
    """
    t0 = time.time()
    m = E.pad_grid(n, pad)
    try:
        fm = E.FastMultitaper(n, nw / n, E.CUTOFF, E.EPSILON)
    except Exception as e:
        return None, m, 0, 0.0, None, None, 0.0, "{}: {}".format(type(e).__name__, e)
    one = np.zeros(m // 2 + 1, dtype=np.complex128)
    cn, ce = 0, 0.0
    # `build_windows_day` RAISES for n > 86,400 since R-31 -- a window longer than the day it
    # is cut from is refused rather than silently returned as a constant. That refusal is the
    # right answer, but it must arrive as a REASON on the row, not as a crash that loses the
    # whole task's output just before it writes. A sweep that dies on an impossible parameter
    # reports nothing about the possible ones.
    try:
        for u, v, fl in zip(pd_.xa, pd_.xb, pd_.fill):
            ta = E.StationTransform(fm, E.build_windows_day(u, n).T.copy(), m)
            tb = E.StationTransform(fm, E.build_windows_day(v, n).T.copy(), m)
            o, c = E.coherency_onesided(ta, tb)
            one += o
            cn += c
            ce += fl * c
    except ValueError as e:
        return (None, m, 0, 0.0, int(fm.K), int(fm.r), round(time.time() - t0, 1),
                "{}: {}".format(type(e).__name__, e))
    gamma = one / max(cn, 1)
    return (gamma, m, cn, ce, int(fm.K), int(fm.r), round(time.time() - t0, 1), None)


_STACK_CACHE = {}


def _unit(pd_, c, n, nw, frac, refs, grid, days_requested, bound="", alpha=None,
          pad="composite-linear"):
    # One stack per (n, NW); every alpha reads it. Keyed on the parameters that change the
    # CORRELATION, never on alpha -- caching across alpha would be fine, caching across
    # (n, NW) would be the sweep measuring the wrong thing.
    key = (id(pd_), n, round(float(nw), 6), pad)
    if key not in _STACK_CACHE:
        _STACK_CACHE.clear()
        _STACK_CACHE[key] = stack(pd_, n, nw, pad)
    gamma, m, cn, ce, K, r, secs, err = _STACK_CACHE[key]
    nwh, _ = nw_high(n, c["dist_km"], refs["continental"])
    rec = {"pair_id": c["pair_id"], "sta_a": c["sta_a"], "sta_b": c["sta_b"],
           "decile": c["decile"], "dist_km": c["dist_km"],
           "n": int(n), "hours": round((n - 1) / 3600.0, 3), "nw": round(float(nw), 4),
           "nw_high": round(nwh, 4), "nw_bound": bound,
           "nw_fraction_of_high": round(float(frac), 3), "m": int(m),
           "windows_per_day": int(E.build_windows_day(np.zeros(SPD), n).shape[0]),
           "days_stacked": pd_.n_days, "days_requested": days_requested,
           "coh_num": int(cn), "coh_num_effective": round(float(ce), 2),
           "K": K, "r_tapers": r, "seconds": secs,
           "alpha": float(alpha) if alpha is not None else S9F.ALPHA_DEFAULT}
    # *** THE SPECTRAL-SMOOTHING LAG REACH, RECORDED SO THE SWEEP CAN TEST IT RATHER THAN
    # ASSUME IT. *** Smoothing a cross-spectrum over bandwidth W = NW/n averages phase
    # rotating at 2*pi*tau per Hz, so lag content beyond tau_max ~ n/(2*NW) samples is
    # attenuated. Stage 8 RESULT 9 refuted this as a HARD CUTOFF -- a 3,590 km arrival
    # survived at 2.7x tau_max -- and that stands. What the 2026-12-09 probe suggests is a
    # smooth DECLINE rather than a cliff: at 12 h on a 17,462 km path (arrival ~4,700 s),
    # NW = 3.5 gives tau_max = 6,171 s and 23 usable rows, while the production NW = 43.2
    # gives tau_max = 500 s and 9. Both numbers go in every row so the relationship is a
    # measurement across the whole sample, not an anecdote from one pair.
    U_ref = float(refs["continental"].U_of_T(50.0))
    rec["tau_max_s"] = round(float(n) / (2.0 * float(nw)), 1)
    rec["expected_lag_s"] = round(float(c["dist_km"]) / U_ref, 1)
    rec["lag_reach_ratio"] = round(rec["tau_max_s"] / max(rec["expected_lag_s"], 1e-9), 3)
    if err:
        rec["taper_error"] = err
        rec["verdict"] = "taper_floor"
        return rec
    # *** THE VERIFIED INSTRUMENT'S READING, ON EVERY ROW. *** `stage8_engine._snr_at` passed
    # Stage 8's 5/5 exit test against Stage 5's published SNR, lag and velocity, so it is the
    # external standard rule 19 demands. Recording it beside `band_snr` makes the correlation
    # between the new statistic and the trusted one a property OF THE ARTIFACT rather than a
    # separate study -- which is exactly what was missing when two previous objective
    # functions were optimised while anti-correlated with it. One extra inverse transform.
    ncf_u = S9Q.ncf_from_coherency(gamma, m)
    U_ref = float(refs["continental"].U_of_T(50.0))
    eng = E._snr_at(ncf_u, c["dist_km"], c["dist_km"] / U_ref)
    rec["engine_snr"] = eng["snr"]
    rec["engine_peak_lag_s"] = eng["peak_lag_s"]
    rec["engine_velocity_km_s"] = eng["velocity_km_s"]
    q = S9Q.assess(gamma, m, c["dist_km"], refs=refs, grid=grid, coh_num=cn,
                   coh_num_effective=ce,
                   alpha=float(alpha) if alpha is not None else S9F.ALPHA_DEFAULT)
    rec["verdict"] = q["verdict"]
    rec["declined"] = q.get("declined", [])
    rec["phase_admissible"] = q["admissibility"]["phase_admissible"]
    rec["amplitude_bias"] = q.get("amplitude_bias")
    # `.get(k)` on a block that may be absent -- every unit carries the same fields or an
    # explicit None, never a missing key, so the table builder never has to special-case.
    for k in ("n_measured", "n_admissible", "usable_rows", "median_prominence",
              "ridge_continuity", "T_measured_lo_s", "T_measured_hi_s", "min_prominence",
              "median_lobe_width", "band_snr_median", "band_snr_median_compare",
              "n_rows_band_snr_ge_5", "dU_over_U_median_compare", "n_compare_rows"):
        rec["group_" + k] = q.get("group", {}).get(k)
    # Every row's velocity and prominence, so the prominence bar stays a question that can be
    # re-asked in analysis rather than a decision frozen into the correlation.
    rec["group_all_U_kms"] = q.get("group", {}).get("all_U_kms")
    rec["group_all_prominence"] = q.get("group", {}).get("all_prominence")
    rec["group_all_periods_s"] = q.get("group", {}).get("all_periods_s")
    rec["group_all_band_snr"] = q.get("group", {}).get("all_band_snr")
    for k in ("converged", "n_crossings", "c1_fraction", "c2_fraction", "c3_fraction",
              "bad_fraction", "picker_freq_coverage_fraction", "picker_n_accepted_picks",
              "picker_bad_quality_fraction"):
        rec["phase_" + k] = q.get("phase", {}).get(k)
    for k in ("computable", "consistent", "median_rel_diff", "max_rel_diff", "n_common"):
        rec["cross_" + k] = q.get("cross", {}).get(k)
    return rec


def _run(a, windows, fractions, tag):
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    sample = json.load(open(a.sample))["sample"]
    if a.only is not None:
        sample = [c for c in sample if c["decile"] in a.only]
    if a.index is not None:
        # One sample row per SLURM array task. The sweep is embarrassingly parallel across
        # pairs and serial within one, so this is where the concurrency belongs.
        sample = [sample[a.index]] if a.index < len(sample) else []
        tag = "{}_{}".format(tag, a.index)
    refs = S9R.load_references()
    cont = refs["continental"]
    grid = S9F.corpus_grid()
    _, jobs, _, _ = E.load_index()          # once, not once per pair
    rows, lifted_total, capped_total = [], 0, 0
    for c in sample:
        log("pair {} - {}  {:,.0f} km  decile {}".format(
            c["sta_a"], c["sta_b"], c["dist_km"], c["decile"]))
        pd_ = PairDays(c["sta_a"], c["sta_b"], jobs, a.days)
        log("  {} days read of {} shared".format(pd_.n_days, pd_.days_available))
        if pd_.n_days == 0:
            continue
        for h in windows:
            n = h * 3600 + 1
            pts, lifted, capped = nw_grid(n, c["dist_km"], cont, fractions)
            lifted_total += lifted
            capped_total += capped
            for nw, frac, bound in pts:
                for al in (a.alphas or [S9F.ALPHA_DEFAULT]):
                    rec = _unit(pd_, c, n, nw, frac, refs, grid, a.days, bound=bound,
                                alpha=al)
                    rows.append(rec)
                log("   {:>2} h  NW {:>8.2f} ({:>5.2f}x {:<22}) K={:<4} coh_num {:>6}  "
                    "usable {:>3}  cont {:<5}  phase {:<6} {:>6.0f}s -> {}".format(
                        h, nw, frac, bound or "-", str(rec.get("K")), rec["coh_num"],
                        str(rec.get("group_usable_rows")),
                        _f(rec.get("group_ridge_continuity")),
                        str(rec.get("phase_converged")), rec.get("seconds") or 0,
                        rec["verdict"]))
        del pd_
    out = {"preflight": rep, "tag": tag, "days_requested": a.days,
           "windows_hours": windows, "nw_fractions": fractions,
           "nw_absolute": NW_ABSOLUTE, "nw_floor": NW_FLOOR, "nw_max": NW_MAX,
           "alphas": list(a.alphas or [S9F.ALPHA_DEFAULT]),
           "velocity_window_kms": [grid.vel_min, grid.vel_max],
           "n_points_lifted_to_floor": lifted_total,
           "n_points_lowered_to_cap": capped_total,
           "grid": grid.describe(), "host": E.host_fingerprint(),
           "fft_threads": E.WAVENET_FFT_THREADS, "rows": rows}
    p = os.path.join(a.out, "{}.json".format(tag))
    with open(p, "w") as f:
        json.dump(out, f, indent=2, sort_keys=True, default=str)
    log("{} units -> {}  ({} points lifted to the NW >= {} floor, {} lowered to the <= {} "
        "cap)".format(len(rows), p, lifted_total, NW_FLOOR, capped_total, NW_MAX))
    return 0


def _f(x, nd=2):
    return "n/a" if x is None or (isinstance(x, float) and x != x) else "{:.{}f}".format(x, nd)


def cmd_winlen(a):
    """STEP 3: the window-length experiment Round 2 named and could not afford.

    They spliced ONE quartile-4 pair's 3 h windows into ~24 h and `coh_num` collapsed from
    1,605 to 107 -- a ~15x loss of multi-record averaging bought an 8x gain in N, only one
    bandwidth was tested at the new N, and the result was negative and confounded. Their own
    verdict: "repeat this test across several quartile-4 pairs, with a small NW sweep at the
    new N each time."

    Here nothing is spliced: a 24 h window is ONE day, built by the engine's own
    `build_windows_day`, so `coh_num` falls only by the windows-per-day factor
    (15 / 7 / 3 / 1) and not by a splicing penalty on top. `coh_num` is reported at every
    point so the remaining confound stays visible rather than being argued away.
    """
    return _run(a, WINDOWS, NW_FRACTIONS, "winlen")


def cmd_sweep(a):
    """STEP 4: the stratified sample across the full (n, NW) grid."""
    return _run(a, WINDOWS, NW_FRACTIONS, "sweep")


def cmd_phase(a):
    """The phase axis, measured against the GDM52 PER-PATH reference, and against the 1-D one.

    *** TWO REFERENCES, SAME DATA, SAME PICKER. *** This is Round 2's reference-contamination
    isolation (B5) run on real corpus data instead of a synthetic: the same stacked coherency
    is judged twice, changing ONLY the reference curve. C1 (the reference-free peak-ratio
    criterion) must not move; C2/C3 and convergence may. Round 2 could only show the mechanism
    on 376 synthetic crossings; this shows what it is worth on real paths from 826 to
    17,462 km.

    It exists as a separate pass because the (n, NW) sweep was run while STEP A still used the
    1-D end-member contrast as its reference error and therefore DECLINED the phase axis
    beyond 6,600 km -- 71.8% of its units. Rather than recompute 800 correlations to fix a
    reference, this re-stacks only the (n, NW) points the table selected.
    """
    import stage9_gdm52 as G
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    sample = json.load(open(a.sample))["sample"]
    if a.index is not None:
        sample = [sample[a.index]] if a.index < len(sample) else []
    paths = {int(p["pair_id"]): p for p in json.load(open(a.gdm52))["paths"]}
    refs = S9R.load_references()
    grid = S9F.corpus_grid()
    _, jobs, _, _ = E.load_index()
    rows = []
    for c in sample:
        p = paths.get(int(c["pair_id"]))
        if p is None:
            log("no GDM52 path for {} - {}; skipped".format(c["sta_a"], c["sta_b"]))
            continue
        blk = G.path_curves([(p["lat1"], p["lon1"], p["lat2"], p["lon2"])])[0]
        pref = G.PathReference(blk)
        log("pair {} - {}  {:,.0f} km  decile {}  (GDM52 per-path reference)".format(
            c["sta_a"], c["sta_b"], c["dist_km"], c["decile"]))
        pd_ = PairDays(c["sta_a"], c["sta_b"], jobs, a.days)
        log("  {} days read of {} shared".format(pd_.n_days, pd_.days_available))
        if pd_.n_days == 0:
            continue
        for h in a.hours:
            n = h * 3600 + 1
            # The picker WALKS across frequency, so its ceiling is taken over the walked
            # band (20-200 s) and against THIS PATH's own curve -- not over the measurement
            # band and not against a 1-D model (PI, 2026-12-10).
            for nw, frac, bound in nw_grid(n, c["dist_km"], pref,
                                           band=S9R.BAND_WALK)[0]:
                gamma, m, cn, ce, K, r, secs, err = stack(pd_, n, nw)
                if err:
                    continue
                nwh_walk, cmin_walk = S9R.nw_high(n, c["dist_km"], pref,
                                                  band=S9R.BAND_WALK)
                nwh_meas, cmin_meas = S9R.nw_high(n, c["dist_km"], pref,
                                                  band=S9R.BAND_MEASURE)
                base = {"pair_id": c["pair_id"], "sta_a": c["sta_a"], "sta_b": c["sta_b"],
                        "decile": c["decile"], "dist_km": c["dist_km"], "n": n, "hours": h,
                        "nw": round(float(nw), 4), "nw_bound": bound, "m": m,
                        "coh_num": cn, "K": K, "days_stacked": pd_.n_days,
                        # BOTH ceilings, per path, so the two-ceiling question (R19) can be
                        # answered on the phase axis with the same rigour as the group axis.
                        "nw_high_walk": round(nwh_walk, 4), "c_min_walk": round(cmin_walk, 4),
                        "nw_high_measure": round(nwh_meas, 4),
                        "c_min_measure": round(cmin_meas, 4),
                        "nw_lag": round(S9R.nw_lag_reach_max(
                            n, c["dist_km"], float(pref.U_of_T(60.0))), 4),
                        "short_period_violation_20s": round(float(
                            S9R.short_period_violation(pref, cmin_meas, 20.0)), 4)}
                for tag, kw in (("gdm52", {"path_ref": pref}),
                                ("1d_continental", {"ref_model": "continental"})):
                    q = S9Q.assess(gamma, m, c["dist_km"], refs=refs, grid=grid,
                                   coh_num=cn, coh_num_effective=ce, **kw)
                    rec = dict(base, reference=tag, verdict=q["verdict"],
                               phase_admissible=q["admissibility"]["phase_admissible"])
                    # `error` and `criteria_error` are carried too. Without them a raised
                    # picker is indistinguishable from a picker that found nothing, and at
                    # 24 h that difference turned out to be the whole story: zero crossings
                    # at 826 km is not a measurement, it is an exception wearing one.
                    for k in ("converged", "n_crossings", "c1_fraction", "c2_fraction",
                              "c3_fraction", "bad_fraction", "f_lo_hz", "f_hi_hz",
                              "picker_freq_coverage_fraction", "picker_n_accepted_picks",
                              "error", "criteria_error"):
                        rec["phase_" + k] = q.get("phase", {}).get(k)
                    for k in ("computable", "consistent", "median_rel_diff", "max_rel_diff"):
                        rec["cross_" + k] = q.get("cross", {}).get(k)
                    rec["group_usable_rows"] = q.get("group", {}).get("usable_rows")
                    rows.append(rec)
                g1 = [r for r in rows[-2:] if r["reference"] == "gdm52"][0]
                log("   {:>2} h NW {:>7.2f}  GDM52: adm={} conv={} C1={} bad={}   "
                    "1-D: adm={} conv={}".format(
                        h, nw, g1["phase_admissible"], g1["phase_converged"],
                        _f(g1.get("phase_c1_fraction")), _f(g1.get("phase_bad_fraction")),
                        rows[-1]["phase_admissible"], rows[-1]["phase_converged"]))
        del pd_
    out = {"preflight": rep, "tag": "phase", "days_requested": a.days,
           "hours": a.hours, "host": E.host_fingerprint(), "rows": rows}
    tag = "phase" if a.index is None else "phase_{}".format(a.index)
    p_out = os.path.join(a.out, "{}.json".format(tag))
    with open(p_out, "w") as f:
        json.dump(out, f, indent=2, sort_keys=True, default=str)
    log("{} units -> {}".format(len(rows), p_out))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sample")
    s.add_argument("--out", required=True)
    s.add_argument("--per-decile", type=int, default=2)
    s.add_argument("--min-days", type=float, default=300.0)
    s.add_argument("--max-bias", type=float, default=0.10)
    s.set_defaults(fn=cmd_sample)

    s = sub.add_parser("phase")
    s.add_argument("--out", required=True)
    s.add_argument("--sample", required=True)
    s.add_argument("--gdm52", required=True, help="gdm52_paths.json from stage9_gdm52 build")
    s.add_argument("--days", type=int, default=150)
    s.add_argument("--hours", type=int, nargs="+", default=[12, 24])
    s.add_argument("--index", type=int, default=None)
    s.set_defaults(fn=cmd_phase)

    for name, fn in (("winlen", cmd_winlen), ("sweep", cmd_sweep)):
        s = sub.add_parser(name)
        s.add_argument("--out", required=True)
        s.add_argument("--sample", required=True)
        s.add_argument("--days", type=int, default=200)
        s.add_argument("--only", type=int, nargs="+", default=None,
                       help="restrict to these distance deciles")
        s.add_argument("--index", type=int, default=None,
                       help="run ONE sample row, by position -- the SLURM array task id")
        s.add_argument("--alphas", type=float, nargs="+", default=ALPHAS,
                       help="FTAN Gaussian resolution parameter; nests inside each stack")
        s.set_defaults(fn=fn)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
