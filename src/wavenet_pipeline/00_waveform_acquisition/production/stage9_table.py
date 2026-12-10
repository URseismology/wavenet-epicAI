#!/usr/bin/env python
"""Stage 9's deliverable: the (distance regime, n, NW) table, FILLED FROM THE MEASUREMENTS.

    stage9_table.py --out DIR --sweep DIR_OR_FILE [DIR_OR_FILE ...]

THE SELECTION RULE IS LEXICOGRAPHIC AND STATED, NOT A WEIGHTED SCORE. Within a distance
regime, over every (n, NW) unit measured for every pair in that regime:

    1. maximise   group.usable_rows     the longest run of adjacent periods over which the
                                        FTAN ridge is measured AND smooth. A count. This is
                                        "how much of the dispersion curve did we get".
    2. tie-break  group.ridge_continuity
    3. tie-break  the SMALLER n          a shorter window is strictly cheaper in days-lost
                                         (a 24 h window needs a whole clean day) and in the
                                         cross-day question it avoids entirely.

A weighted score over coverage, continuity and prominence would have needed three invented
coefficients and would have hidden the choice inside the metric. Rule: expose the constant,
do not bury it.

EVERY UNIT COUNTS, CONVERGED OR NOT. Round 2's own caveat is that its quality scalars were
averaged over converged units only, so as convergence fell the mean was taken over a
shrinking, selected subset -- as few as 3. Nothing here is conditioned on an outcome.

The table also reports, per regime: whether the phase axis was admissible at all, what the
production default (`wband = 0.001`) would have given at the chosen n, and how many grid
points a bound (the NW >= 3.5 taper floor or the NW <= 90 cost cap) moved.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def load_rows(paths):
    rows, meta = [], []
    files = []
    for p in paths:
        if os.path.isdir(p):
            files.extend(sorted(glob.glob(os.path.join(p, "*.json"))))
        else:
            files.append(p)
    for f in files:
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if "rows" not in d:
            continue
        rows.extend(d["rows"])
        meta.append({k: d.get(k) for k in
                     ("tag", "days_requested", "windows_hours", "nw_fractions", "nw_floor",
                      "nw_max", "n_points_lifted_to_floor", "n_points_lowered_to_cap",
                      "host", "fft_threads")})
    return rows, meta, files


def _g(r, k, default=None):
    v = r.get(k, default)
    if isinstance(v, float) and v != v:
        return default
    return v


def rethreshold(rows, bar):
    """Recompute `group_usable_rows` / `n_measured` / `continuity` at a different prominence bar.

    *** THIS IS WHY EVERY ROW'S PROMINENCE IS RECORDED, AND IT SAVED A RERUN. *** The bar is a
    false-positive floor set against a measured noise null, and the first value chosen for it
    (2.0) turned out to sit at the null's MEDIAN. Because `group_all_prominence` and
    `group_all_U_kms` are stored per unit, the objective can be recomputed at any bar from the
    artifact -- no correlation is recalculated, and the choice of bar becomes an analysis
    parameter that can be justified against both the null and the real distribution rather
    than a decision frozen into a 2-hour sweep.

    Units written before the per-row arrays existed are left exactly as they are.
    """
    import stage9_ftan as S9F
    n_done = 0
    for r in rows:
        prom = r.get("group_all_prominence")
        U = r.get("group_all_U_kms")
        if not prom or not U:
            continue
        p = np.array([np.nan if x is None else float(x) for x in prom])
        u = np.array([np.nan if x is None else float(x) for x in U])
        meas = np.isfinite(u) & np.isfinite(p) & (p >= float(bar))
        r["group_n_measured"] = int(meas.sum())
        r["group_usable_rows"] = S9F.ridge_usable_rows(u, meas)
        r["group_ridge_continuity"] = S9F.ridge_continuity(u, meas)
        r["group_median_prominence"] = (float(np.median(p[meas])) if meas.any()
                                        else float("nan"))
        r["group_min_prominence"] = float(bar)
        n_done += 1
    return n_done


def per_pair_vs_per_regime(rows, stat="group_band_snr_median_compare"):
    """Does a SHARED per-regime setting cost anything against tuning each pair separately?

    *** THIS IS THE NUMBER THAT DECIDES WHETHER A FULL-CORPUS SWEEP IS WORTH 33x A PRODUCTION
    RUN. *** (PI, 2026-12-10: "I tilt towards running the sweep on the whole corpus anyway if
    it's not too costly".) A full sweep buys a PER-PAIR optimum; a sample buys a PER-REGIME
    one. They differ only if the optimum varies WITHIN a regime -- and the stratified sample
    already contains two independent pairs per decile, so it can answer that directly without
    spending the 49,005 CPU-h to find out.

    For each decile: find the setting that maximises the median objective across its pairs,
    then measure, per pair, how much that shared setting loses against that pair's OWN best.
    A loss near zero means per-pair tuning buys nothing and the sample is sufficient.
    """
    out = []
    for d in sorted({int(r["decile"]) for r in rows}):
        sub = [r for r in rows if int(r["decile"]) == d and _g(r, stat) is not None
               and r.get("verdict") != "taper_floor"]
        if not sub:
            continue
        pairs = sorted({r["pair_id"] for r in sub})
        if len(pairs) < 2:
            continue
        key = lambda r: (r["n"], round(float(r["nw"]), 4), float(r.get("alpha", 0)))
        settings = sorted({key(r) for r in sub})
        # the shared setting: best median across the decile's pairs
        best_shared, best_med = None, -np.inf
        for st in settings:
            vals = [float(_g(r, stat)) for r in sub if key(r) == st]
            if len(vals) < len(pairs):
                continue                       # not measured on every pair -- not comparable
            med = float(np.median(vals))
            if med > best_med:
                best_shared, best_med = st, med
        if best_shared is None:
            continue
        losses = []
        for pid in pairs:
            mine = [r for r in sub if r["pair_id"] == pid]
            own = max(float(_g(r, stat)) for r in mine)
            sh = [float(_g(r, stat)) for r in mine if key(r) == best_shared]
            if sh and own > 0:
                losses.append(1.0 - sh[0] / own)
        out.append({"decile": d, "n_pairs": len(pairs), "shared_setting": best_shared,
                    "shared_median_objective": best_med,
                    "max_loss_vs_own_best": float(max(losses)) if losses else float("nan"),
                    "mean_loss_vs_own_best": float(np.mean(losses)) if losses else float("nan")})
    return out


def validate_against_engine(rows, stat="group_band_snr_median_compare"):
    """RULE 19, COMPILED INTO TOOLING: the objective must track the verified instrument.

    `stage8_engine._snr_at` passed Stage 8's 5/5 exit test against Stage 5's published SNR,
    lag and velocity. It is the external standard. Two previous Stage 9 objective functions
    were optimised while ANTI-correlated with it -- 1.2 where it read SNR 220, 13.8 where it
    read 5.7 -- and neither was caught by review.

    So the correlation is now computed from the artifact every time a table is built, by rank
    (Spearman) because both quantities are heavy-tailed, and the caller REFUSES on a
    non-positive correlation. A document is not a forcing function; this is.

    Returns (rho_overall, per_band_rows, n).
    """
    from scipy.stats import spearmanr
    live = [r for r in rows if r.get("engine_snr") is not None
            and _g(r, stat) is not None and r.get("verdict") != "taper_floor"]
    live = [r for r in live if np.isfinite(float(r["engine_snr"]))
            and np.isfinite(float(r[stat]))]
    if len(live) < 20:
        return float("nan"), [], len(live)
    x = np.array([float(r["engine_snr"]) for r in live])
    y = np.array([float(r[stat]) for r in live])
    rho = float(spearmanr(x, y).correlation)
    bands = [(0, 3000), (3000, 6600), (6600, 10000), (10000, 25000)]
    per = []
    for lo, hi in bands:
        sel = [i for i, r in enumerate(live) if lo <= float(r["dist_km"]) < hi]
        if len(sel) >= 12:
            per.append({"band_km": [lo, hi], "n": len(sel),
                        "spearman": float(spearmanr(x[sel], y[sel]).correlation)})
    return rho, per, len(live)


ACCURACY_BAR = 0.10      # |dU|/U in the 20-40 s comparison band; a CONSTRAINT, not a score


def best_in(rows, accuracy_bar=ACCURACY_BAR):
    """The winner: maximise DETECTION subject to ACCURACY, then prefer the shorter window.

    *** THE SELECTION RULE NOW USES THE VALIDATED OBJECTIVE. *** It used to maximise
    `usable_rows`, which was built on the `prominence` statistic that came out ANTI-correlated
    with `stage8_engine._snr_at` (rule 19). `band_snr_median_compare` is correlated with it at
    Spearman +0.859 over 2,176 units, positive in every distance band, and that correlation is
    re-checked from the artifact on every table build.

    Accuracy enters as a CONSTRAINT and never as a score. Mixing "is there an arrival" and "is
    it in the right place" into one number is exactly the conflation that produced three wrong
    objectives; a correlation that is strong but 30% off in velocity is not a better
    measurement than a weaker one that is 4% off, and no weighting between them is defensible.
    Units with no accuracy number (nothing measured in 20-40 s) are NOT silently admitted.
    """
    live = [r for r in rows if _g(r, "group_band_snr_median_compare") is not None
            and r.get("verdict") != "taper_floor"]
    if not live:
        return None
    ok = [r for r in live
          if _g(r, "group_dU_over_U_median_compare") is not None
          and float(_g(r, "group_dU_over_U_median_compare")) <= accuracy_bar]
    cands = ok or live                      # fall back, and the caller can see it did
    return sorted(cands, key=lambda r: (-float(_g(r, "group_band_snr_median_compare", 0.0)),
                                        int(r["n"])))[0], bool(ok)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--sweep", nargs="+", required=True)
    ap.add_argument("--bar", type=float, default=None,
                    help="recompute the objective at this ridge-prominence bar, from the "
                         "per-row arrays each unit records. Omit to use whatever bar the "
                         "sweep itself applied.")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    rows, meta, files = load_rows(a.sweep)
    if not rows:
        print("no sweep rows found in {}".format(a.sweep), file=sys.stderr)
        return 1
    print("{:,} units from {} file(s)".format(len(rows), len(files)))

    # The REAL per-row prominence distribution, beside the noise null the bar was set from.
    # Printed before any thresholding so the choice of bar is visible rather than implied.
    allp = np.concatenate([np.array([x for x in (r.get("group_all_prominence") or [])
                                     if x is not None], dtype=float)
                           for r in rows]) if rows else np.array([])
    allp = allp[np.isfinite(allp)]
    if allp.size:
        print("\nper-row prominence over ALL {:,} measured rows in the sweep:".format(allp.size))
        print("   median {:.2f}   p75 {:.2f}   p90 {:.2f}   p95 {:.2f}   p99 {:.2f}   max {:.1f}"
              .format(*[float(np.percentile(allp, q)) for q in (50, 75, 90, 95, 99)],
                      float(allp.max())))
        print("   measured noise null for the same grid: median 2.4, p99 4.7, max 7.4")
        for b in (2.0, 5.0, 8.0, 12.0, 20.0):
            print("   bar {:>5.1f}  keeps {:>6.2f}% of rows".format(
                b, 100.0 * float((allp >= b).mean())))
    if a.bar is not None:
        n = rethreshold(rows, a.bar)
        print("\nrecomputed the objective at prominence bar {:.1f} for {:,} units "
              "(from the recorded per-row arrays; no correlation recomputed)"
              .format(a.bar, n))

    # ---- rule 19: the objective must track the verified instrument, or this refuses ----
    rho, per_band, n_val = validate_against_engine(rows)
    if n_val >= 20:
        print("\n=== RULE 19: objective vs the VERIFIED instrument (stage8 _snr_at) ===")
        print("   Spearman rho = {:+.3f} over {:,} units".format(rho, n_val))
        for b in per_band:
            print("   {:>6,}-{:<6,} km   n {:>4}   rho {:+.3f}".format(
                b["band_km"][0], b["band_km"][1], b["n"], b["spearman"]))
        if not (rho > 0.3):
            print("\n   *** REFUSING. The objective does not track the instrument that is "
                  "already verified.\n   Two previous Stage 9 objectives were ANTI-correlated "
                  "with it and were optimised anyway.\n   Fix the statistic, not the "
                  "threshold (rule 19).", file=sys.stderr)
            return 2
    else:
        print("\n=== RULE 19: NOT CHECKED -- no `engine_snr` on these rows ({} usable). "
              "Re-run the sweep with a version that records it.".format(n_val))

    deciles = sorted({int(r["decile"]) for r in rows})
    table = []
    for d in deciles:
        sub = [r for r in rows if int(r["decile"]) == d]
        b_res = best_in(sub)
        b, b_met_accuracy = (b_res if b_res else (None, False))
        dists = [float(r["dist_km"]) for r in sub]
        adm = [bool(r.get("phase_admissible")) for r in sub]
        prod = [r for r in sub if r.get("nw_bound") == "production_wband_0.001"]
        ent = {"decile": d, "n_units": len(sub),
               "dist_min_km": min(dists), "dist_max_km": max(dists),
               "n_pairs": len({r["pair_id"] for r in sub}),
               "phase_admissible_any": any(adm),
               "n_taper_floor_failures": sum(1 for r in sub
                                             if r.get("verdict") == "taper_floor")}
        if b is None:
            ent["chosen"] = None
            table.append(ent)
            continue
        ent["accuracy_bar_met"] = b_met_accuracy
        ent["chosen"] = {
            "hours": b["hours"], "alpha": _g(b, "alpha"),
            "band_snr": _g(b, "group_band_snr_median_compare"),
            "dU_over_U": _g(b, "group_dU_over_U_median_compare"), "n": b["n"], "nw": b["nw"], "nw_high": _g(b, "nw_high"),
            "nw_fraction_of_high": _g(b, "nw_fraction_of_high"),
            "nw_bound": b.get("nw_bound", ""), "m": b["m"], "K": _g(b, "K"),
            "windows_per_day": _g(b, "windows_per_day"), "coh_num": _g(b, "coh_num"),
            "usable_rows": _g(b, "group_usable_rows"),
            "n_measured": _g(b, "group_n_measured"),
            "ridge_continuity": _g(b, "group_ridge_continuity"),
            "median_prominence": _g(b, "group_median_prominence"),
            "T_lo_s": _g(b, "group_T_measured_lo_s"), "T_hi_s": _g(b, "group_T_measured_hi_s"),
            "phase_converged": _g(b, "phase_converged"),
            "phase_c1_fraction": _g(b, "phase_c1_fraction"),
            "cross_consistent": _g(b, "cross_consistent"),
            "pair": "{} - {}".format(b["sta_a"], b["sta_b"]), "seconds": _g(b, "seconds"),
        }
        # What the setting already in the code would have given, at the chosen window.
        pm = [r for r in prod if r["n"] == b["n"]]
        if pm:
            ent["production_default_at_chosen_n"] = {
                "nw": pm[0]["nw"], "usable_rows": _g(pm[0], "group_usable_rows"),
                "ridge_continuity": _g(pm[0], "group_ridge_continuity")}
        table.append(ent)

    # Marginals: what each axis does on its own, so the choice is readable rather than
    # asserted. Reported for ALL units.
    by_window, by_frac = {}, {}
    for r in rows:
        if r.get("verdict") == "taper_floor":
            continue
        u = _g(r, "group_usable_rows")
        if u is None:
            continue
        by_window.setdefault(r["hours"], []).append(int(u))
        key = r.get("nw_bound") or "{:.2f}x".format(float(_g(r, "nw_fraction_of_high", 0)))
        by_frac.setdefault(key, []).append(int(u))

    print("\n=== THE TABLE: distance regime -> (n, NW), chosen by measured usable_rows ===")
    hdr = ("  dec        distance range      pairs  units   chosen n   NW      x NW_high  "
           "alpha  band SNR   |dU|/U")
    print(hdr)
    for e in table:
        c = e["chosen"]
        if c is None:
            print("  {:>3}  {:>8,.0f}-{:<8,.0f} km  {:>5}  {:>5}   -- no unit produced a "
                  "ridge --".format(e["decile"], e["dist_min_km"], e["dist_max_km"],
                                    e["n_pairs"], e["n_units"]))
            continue
        print("  {:>3}  {:>8,.0f}-{:<8,.0f} km  {:>5}  {:>5}   {:>5.0f} h   {:>7.2f} "
              "{:>8.2f}  {:>4.0f} {:>9.1f}  {:>8}  {}".format(
                  e["decile"], e["dist_min_km"], e["dist_max_km"], e["n_pairs"],
                  e["n_units"], c["hours"], c["nw"], (c["nw_fraction_of_high"] or 0),
                  c.get("alpha") or 0, c.get("band_snr") or float("nan"),
                  "{:.1%}".format(c["dU_over_U"]) if c.get("dU_over_U") is not None
                  else "n/a",
                  "" if e.get("accuracy_bar_met") else "<- accuracy bar NOT met"))

    # Why a unit was not "good", from the RAW fields rather than the coarse label. `_verdict`
    # folds "the phase axis was declined by STEP A" and "the two axes shared no period range"
    # into one `group-only`, which is accurate and too coarse to act on. The distinction is
    # recovered here instead of changing the label after the data was produced -- a verdict
    # string and the rows that produced it have to stay consistent.
    reasons = {}
    for r in rows:
        if r.get("verdict") == "taper_floor":
            k = "taper floor (K = 0)"
        elif not r.get("phase_admissible"):
            k = "STEP A declined the phase axis (distance)"
        elif r.get("phase_converged") is False:
            k = "phase axis admissible but the picker did not converge"
        elif not r.get("cross_computable"):
            k = "both axes ran; no shared period range for the cross-check"
        elif r.get("cross_consistent"):
            k = "good -- both axes, cross-consistent"
        else:
            k = "both axes; cross-check INCONSISTENT"
        reasons[k] = reasons.get(k, 0) + 1
    print("\n=== OUTCOME BREAKDOWN, all {:,} units ===".format(len(rows)))
    for k in sorted(reasons, key=lambda s: -reasons[s]):
        print("   {:>6}  ({:>5.1f}%)  {}".format(reasons[k], 100.0 * reasons[k] / len(rows), k))

    print("\n=== MARGINAL: window length, over ALL units in every regime ===")
    print("   hours   units   median usable_rows   mean   max")
    for h in sorted(by_window):
        v = np.array(by_window[h])
        print("   {:>5.0f}   {:>5}   {:>18.1f}   {:>4.1f}   {:>3}".format(
            h, v.size, float(np.median(v)), float(v.mean()), int(v.max())))

    print("\n=== MARGINAL: NW as a fraction of NW_high, over ALL units ===")
    print("   setting                  units   median usable_rows   mean")
    for k in sorted(by_frac, key=lambda s: (s[0].isalpha(), s)):
        v = np.array(by_frac[k])
        print("   {:<22}   {:>5}   {:>18.1f}   {:>4.1f}".format(
            k, v.size, float(np.median(v)), float(v.mean())))

    # *** THE TWO VIEWS THAT ACTUALLY DRIVE THE CHOICE. *** The marginals above average over
    # distance, and the whole premise of the stage is that the answer is a function of
    # distance -- so a marginal that hides it can only mislead. These two do not.
    bands = [(0, 3000), (3000, 6600), (6600, 10000), (10000, 14000), (14000, 25000)]

    def band_of(r):
        for i, (lo, hi) in enumerate(bands):
            if lo <= float(r) < hi:
                return i
        return len(bands) - 1

    live = [r for r in rows if r.get("verdict") != "taper_floor"
            and _g(r, "group_usable_rows") is not None]
    print("\n=== WINDOW x DISTANCE: median usable_rows (the (regime, n) half of the table) ===")
    print("   distance band        " + "".join("{:>9.0f} h".format(h)
                                               for h in sorted({r["hours"] for r in live})))
    hours = sorted({r["hours"] for r in live})
    for i, (lo, hi) in enumerate(bands):
        cells = []
        for h in hours:
            v = [int(_g(r, "group_usable_rows", 0)) for r in live
                 if band_of(r["dist_km"]) == i and r["hours"] == h]
            cells.append("{:>11}".format("{:.0f} ({})".format(np.median(v), len(v))
                                         if v else "-"))
        print("   {:>6,.0f}-{:<8,.0f} km {}".format(lo, hi, "".join(cells)))

    print("\n=== NW x DISTANCE: median usable_rows (the (regime, NW) half) ===")
    nwb = [(0, 5), (5, 9), (9, 16), (16, 30), (30, 60), (60, 1e9)]
    print("   distance band       " + "".join(
        "{:>11}".format("NW {:.0f}-{:.0f}".format(lo_, hi_) if hi_ < 1e9 else "NW 60+")
        for lo_, hi_ in nwb))
    for i, (lo, hi) in enumerate(bands):
        cells = []
        for lo_, hi_ in nwb:
            v = [int(_g(r, "group_usable_rows", 0)) for r in live
                 if band_of(r["dist_km"]) == i and lo_ <= float(r["nw"]) < hi_]
            cells.append("{:>11}".format("{:.0f} ({})".format(np.median(v), len(v))
                                         if v else "-"))
        print("   {:>6,.0f}-{:<8,.0f} km{}".format(lo, hi, "".join(cells)))

    # The lag-reach prediction, tested rather than asserted: `tau_max = n/(2 NW)` against the
    # path's own group arrival `r/U`. Stage 8 RESULT 9 refuted a HARD cutoff here; what this
    # asks is whether there is a smooth decline.
    print("\n=== LAG REACH: tau_max / (r/U) against usable_rows, ALL units ===")
    print("   tau_max / arrival      units   median usable_rows   mean")
    bins = [(0.0, 0.5), (0.5, 1.0), (1.0, 2.0), (2.0, 5.0), (5.0, 1e9)]
    for lo, hi in bins:
        v = [int(_g(r, "group_usable_rows", 0)) for r in rows
             if r.get("lag_reach_ratio") is not None and r.get("verdict") != "taper_floor"
             and lo <= float(r["lag_reach_ratio"]) < hi
             and _g(r, "group_usable_rows") is not None]
        if not v:
            continue
        v = np.array(v)
        label = "{:>5.1f} - {:<5.1f}".format(lo, hi) if hi < 1e9 else ">= 5.0      "
        print("   {:<18}   {:>5}   {:>18.1f}   {:>4.1f}".format(
            label, v.size, float(np.median(v)), float(v.mean())))

    pr = per_pair_vs_per_regime(rows)
    if pr:
        print("\n=== PER-PAIR vs PER-REGIME: what a full-corpus sweep would buy ===")
        print("   dec  pairs       shared (n, NW, alpha)      objective   worst pair's loss")
        for e in pr:
            n_, nw_, al_ = e["shared_setting"]
            print("   {:>3}  {:>5}   {:>6.0f} h  NW {:>6.2f}  a {:>4.0f}   {:>9.1f}   "
                  "{:>8.1%}".format(e["decile"], e["n_pairs"], (n_ - 1) / 3600.0, nw_, al_,
                                    e["shared_median_objective"], e["max_loss_vs_own_best"]))
        worst = max(e["max_loss_vs_own_best"] for e in pr
                    if e["max_loss_vs_own_best"] == e["max_loss_vs_own_best"])
        print("   -> worst loss from sharing a setting within a regime: {:.1%}".format(worst))
        print("      (a small loss means per-pair tuning buys little and the 33x full-corpus")
        print("       sweep is not justified; a large one means it is)")

    out = {"n_units": len(rows), "files": files, "meta": meta, "table": table,
           "rule19_spearman_vs_engine": rho, "rule19_per_band": per_band,
           "per_pair_vs_per_regime": pr,
           "marginal_by_window_hours": {str(k): {"n": len(v), "median": float(np.median(v)),
                                                 "mean": float(np.mean(v))}
                                        for k, v in by_window.items()},
           "marginal_by_nw_setting": {k: {"n": len(v), "median": float(np.median(v)),
                                          "mean": float(np.mean(v))}
                                      for k, v in by_frac.items()}}
    p = os.path.join(a.out, "nw_table.json")
    with open(p, "w") as f:
        json.dump(out, f, indent=2, sort_keys=True, default=str)
    print("\n-> {}".format(p))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
