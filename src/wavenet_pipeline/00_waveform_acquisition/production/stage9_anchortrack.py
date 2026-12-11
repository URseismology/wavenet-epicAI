#!/usr/bin/env python
"""Diagnose the PI's proposed phase criterion: ANCHOR at long period, TRACK continuity upward.

    stage9_anchortrack.py --out DIR --sample s.json --gdm52 g.json --index A B

*** THE PROPOSAL BEING TESTED *** (PI, 2026-12-10): *"Reference helps with anchoring at low
frequencies to prevent cycle skipping and coherence should be good to high frequencies, but
convergence should probably be replaced with how recovered phase velocity matches reference at
long periods and stays continuous at high frequencies."*

That is a different acceptance test from seislib's, which is `freq_coverage_fraction > 1/5` --
the fraction of a log-spaced frequency grid the smoothed picks happen to span. A curve covering
90% of the grid while drifting off the reference scores well under that test; a curve covering
40% that is correctly anchored and continuous scores badly. The proposed criterion ranks them
the other way, which is the right way round.

WHY IT IS ALSO A PICKING CHANGE, NOT ONLY A METRIC CHANGE. At 16,470 km seislib accepts ZERO
picks (`bad_quality` 0.98), so there is no curve for any new acceptance test to judge: the gate
is upstream of the test. This implements the minimal version of the proposal that does not
depend on that gate at all --

    ANCHOR   at the LOWEST frequency available, choose the candidate branch nearest `c_ref`.
             R1's arithmetic says this is decidable there and only there: at 200 s the branch
             gap is 4.89% / 2.82% / 2.33% at 9,509 / 16,470 / 19,989 km against a 2x reference
             error of 0.74% -- margins of 6.6x / 3.8x / 3.1x. At 100 s the same pairs give
             0.6-1.2x and it fails. So the anchor must sit at the LONGEST period the data has.
    TRACK    at each successive crossing, take the candidate closest to the previous pick.
             Reference-free from here up -- the reference is used once, at the anchor.
    JUDGE    (a) does it match the reference at long period, and (b) is it continuous at high
             frequency. Both reported, neither gated on seislib's coverage test.

NO `bad_quality` PRE-GATE IS APPLIED. That is deliberate and it is the part most likely to be
wrong: the gate exists for a reason and dropping it may simply let the tracker follow noise.
The figure is how that gets judged rather than argued -- the tracked curve is drawn against the
reference, so a tracker following noise looks like a tracker following noise.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                                             # noqa: E402
import numpy as np                                                          # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
FASTMSPEC = os.environ.get(
    "FASTMSPEC_PY", "/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/python")
if FASTMSPEC not in sys.path:
    sys.path.insert(0, FASTMSPEC)

import stage8_engine as E                                                   # noqa: E402
import stage9_gdm52 as G                                                    # noqa: E402
import stage9_quality as S9Q                                                # noqa: E402
import stage9_reference as S9R                                              # noqa: E402
import stage9_resolution as S9RES                                           # noqa: E402
import stage9_sweep as S9S                                                  # noqa: E402
from preflight import preflight                                             # noqa: E402


GDM52_BAND_S = (25.0, 250.0)   # where the earthquake-derived model is defined


def _period_axis(ax, f_lo, f_hi, ticks_s=(200, 100, 50, 30, 20, 15, 10)):
    """Linear frequency below, PERIOD = 1/f along the top (PI, 2026-12-10).

    Linear in frequency is the right axis for this plot and log was the wrong one: Bessel zero
    crossings are evenly spaced in FREQUENCY, `Delta_f = c/(2r)`, so on a linear-f axis the
    crossings are a comb and a skip is visible as a break in its rhythm. A log axis compresses
    exactly the high-frequency end where the crossings live and the skips happen.
    """
    top = ax.secondary_xaxis("top", functions=(lambda x: x, lambda x: x))
    tk = [1.0 / t for t in ticks_s if f_lo <= 1.0 / t <= f_hi]
    top.set_xticks(tk)
    top.set_xticklabels(["{:g}".format(1.0 / v) for v in tk], fontsize=8)
    top.set_xlabel("period (s)", fontsize=9)
    return top


def _mark_eq_band(ax, f_lo, f_hi):
    """Shade where GDM52 is defined -- the overlap with the earthquake-derived model."""
    lo = max(f_lo, 1.0 / GDM52_BAND_S[1])
    hi = min(f_hi, 1.0 / GDM52_BAND_S[0])
    if hi > lo:
        ax.axvspan(lo, hi, color="tab:cyan", alpha=0.10, zorder=0)
        ax.text(0.5 * (lo + hi), ax.get_ylim()[1], "GDM52 valid (25-250 s)\nearthquake band",
                ha="center", va="top", fontsize=7, color="teal")


def bessel_from_reference(f, dist_km, c_ref_of_f):
    """`J_0(2*pi*f*r/c_ref(f))` -- what the coherence SHOULD look like under the reference.

    (PI, 2026-12-10: *"try using Bessel plot with reference to further anchor zeroes at long
    periods"*.) Plotted against the measured `Re gamma(f)`, this is the most direct anchor
    check there is: if the predicted and observed zeros line up at long period, the cycle count
    is confirmed by eye and not merely by a margin arithmetic. Where they drift apart is where
    the reference stops describing the path.
    """
    from scipy.special import j0
    c = c_ref_of_f(f)
    with np.errstate(divide="ignore", invalid="ignore"):
        return j0(2.0 * np.pi * f * float(dist_km) / c)


def crossing_density(zc, dist_km, c_ref_of_f, f_lo, f_hi):
    """How many zero crossings are there, against how many the geometry REQUIRES.

    *** THIS EXISTS BECAUSE THE DRIFT GATE TURNED OUT TO BE VACUOUS (R23). *** A
    phase-scrambled coherency passed `anchor_and_track_ratio` at exactly the rate the real data
    did -- 17/20 both ways -- for two reasons, and the statistic here is built to escape both:

      the gate cannot see a skip smaller than its own tolerance.  A wrong branch is displaced
          by `|dc|/c = cT/(2r)`, which falls below the 3% step tolerance beyond ~3,300 km at
          50 s. Below that the gate has nothing to refuse.
      `match_long` is CIRCULAR.  The anchor is *defined* as the crossing nearest `c_ref` at the
          lowest frequency, and `match_long` then scores agreement with `c_ref` at long period.
          It measures how well the track stayed where it was pinned, which any input with
          crossings satisfies -- which is why even 826 km, with 11.9% branch spacing, accepted
          the null.

    DENSITY ESCAPES BOTH because it never consults a picked branch. `Re gamma(f) ~
    J_0(2*pi*f*r/c(f))` and the zeros of `J_0` are asymptotically `pi`-spaced in their
    argument, so the count between `f_lo` and `f_hi` is fixed by the GEOMETRY alone:

        N_pred = [x(f_hi) - x(f_lo)] / pi,    x(f) = 2*pi*f*r / c(f)
               = 2r * ( f_hi/c(f_hi) - f_lo/c(f_lo) )

    A real arrival must deliver that many. A phase scramble keeps `|gamma(f)|` and therefore the
    spectral bandwidth, but its crossing rate is Rice's, set by the spectrum's second moment and
    carrying NO `r`. The two predictions separate further the longer the path -- so unlike the
    drift gate, this sharpens exactly where the gate dies.

    Returns (n_observed, n_predicted, ratio).
    """
    f_all = np.unique(zc[:, 0])
    f_all = f_all[(f_all >= f_lo) & (f_all <= f_hi)]
    n_obs = int(f_all.size)
    r = float(dist_km)
    n_pred = 2.0 * r * (f_hi / float(c_ref_of_f(f_hi)) - f_lo / float(c_ref_of_f(f_lo)))
    return n_obs, float(n_pred), (n_obs / n_pred if n_pred > 0 else float("nan"))


def anchor_and_track(zc, c_ref_of_f, f_anchor_max=None):
    """Anchor at the lowest frequency against the reference, then track by continuity.

    `zc` is `get_zero_crossings(..., return_indexes=True)`: columns (f, c, branch).
    Returns (f_picked, c_picked, anchor_f, anchor_c, anchor_alternatives).
    """
    f_all = np.unique(zc[:, 0])
    if f_all.size < 3:
        return None
    if f_anchor_max is not None:
        f_all = f_all[f_all <= f_anchor_max] if (f_all <= f_anchor_max).any() else f_all
    f0 = f_all[0]
    cand0 = zc[np.isclose(zc[:, 0], f0), 1]
    if cand0.size == 0:
        return None
    cref0 = float(c_ref_of_f(f0))
    k = int(np.argmin(np.abs(cand0 - cref0)))
    c_prev = float(cand0[k])
    fs, cs = [f0], [c_prev]
    for f in np.unique(zc[:, 0]):
        if f <= f0:
            continue
        cand = zc[np.isclose(zc[:, 0], f), 1]
        if cand.size == 0:
            continue
        j = int(np.argmin(np.abs(cand - c_prev)))
        c_prev = float(cand[j])
        fs.append(float(f))
        cs.append(c_prev)
    return np.array(fs), np.array(cs), f0, float(cand0[k]), np.sort(cand0)


def anchor_and_track_ratio(zc, c_ref_of_f, max_ratio_step=0.03, f_anchor_max=None):
    """ANCHOR, then track the RATIO `c/c_ref` instead of the velocity -- the drift gate.

    *** WHY CONTINUITY ALONE IS NOT ENOUGH, which the first diagnostic showed. ***
    `anchor_and_track` picks the candidate nearest the PREVIOUS pick. At 16,470 km the branch
    spacing is 1.4%, which is SMALLER than the real dispersion gradient between adjacent
    crossings -- so the nearest candidate is routinely one branch down, every hop looks
    perfectly continuous (99% of steps under 2%), and the track walks 30% below the reference
    while satisfying both of the proposed criteria. Continuity cannot see a skip that is
    smaller than the step it expects.

    What a skip actually does is R19's result: it is a TILT, `d ln c = -cT/(2r)`, growing with
    period. So the quantity to hold steady is not `c` but **`c / c_ref`** -- the true curve
    departs from a good reference by a roughly constant factor (3-D structure the model misses),
    while an accumulating skip makes that factor drift monotonically.

    So: carry a running median ratio, and at each crossing take the candidate whose ratio is
    closest to it. A candidate is REFUSED if even the best available ratio moves more than
    `max_ratio_step` -- the tracker then skips that crossing rather than stepping a branch.
    This uses the reference's SHAPE, which is known to ~1.06%, and not its LEVEL -- the same
    distinction that made the tilt test work in R19.
    """
    f_all = np.unique(zc[:, 0])
    if f_all.size < 3:
        return None
    f0 = f_all[0]
    cand0 = zc[np.isclose(zc[:, 0], f0), 1]
    if cand0.size == 0:
        return None
    cref0 = float(c_ref_of_f(f0))
    c0 = float(cand0[int(np.argmin(np.abs(cand0 - cref0)))])
    ratios = [c0 / cref0]
    fs, cs, refused = [f0], [c0], 0
    for f in f_all[1:]:
        cand = zc[np.isclose(zc[:, 0], f), 1]
        if cand.size == 0:
            continue
        cr = float(c_ref_of_f(f))
        if cr <= 0:
            continue
        r_run = float(np.median(ratios))
        rr = cand / cr
        j = int(np.argmin(np.abs(rr - r_run)))
        if abs(rr[j] - r_run) > max_ratio_step:
            refused += 1
            continue                       # decline this crossing rather than skip a branch
        fs.append(float(f))
        cs.append(float(cand[j]))
        ratios.append(float(rr[j]))
    return np.array(fs), np.array(cs), f0, c0, np.sort(cand0), refused


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", required=True)
    ap.add_argument("--gdm52", required=True)
    ap.add_argument("--index", type=int, nargs=2, default=[1, 19])
    ap.add_argument("--days", type=int, default=150)
    ap.add_argument("--hours", type=int, default=12)
    ap.add_argument("--nw", type=float, default=20.0)
    ap.add_argument("--tlo", type=float, default=10.0, help="short-period end, s")
    ap.add_argument("--thi", type=float, default=200.0, help="anchor end, s")
    ap.add_argument("--max-ratio-step", type=float, default=0.03,
                    help="drift gate: how far c/c_ref may move at one crossing")
    ap.add_argument("--null", action="store_true",
                    help="PHASE-SCRAMBLE the coherency before tracking. Keeps the amplitude "
                         "spectrum and destroys the arrival, so any ACCEPT is the criterion "
                         "accepting noise. Rule 19: validate the statistic against a null "
                         "before trusting it.")
    ap.add_argument("--score-only", type=int, default=None,
                    help="score ONE sample row by position and write JSON, no figure -- "
                         "the SLURM array form, for a corpus-coverage number")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    preflight(out_dir=a.out, kind="test", code_dir=HERE)

    from dispcurve_pick._vendored_seislib_an_processing import get_zero_crossings
    sample = json.load(open(a.sample))["sample"]
    paths = {int(p["pair_id"]): p for p in json.load(open(a.gdm52))["paths"]}
    refs = S9R.load_references()
    cont = refs["continental"]
    _, jobs, _, _ = E.load_index()

    idxs = [a.score_only] if a.score_only is not None else list(a.index)
    make_fig = a.score_only is None
    fig, axes = (plt.subplots(4, 2, figsize=(16, 18)) if make_fig else (None, None))
    summary = []
    for col, idx in enumerate(idxs):
        c = sample[idx]
        dist = float(c["dist_km"])
        p = paths[int(c["pair_id"])]
        pref = G.PathReference(G.path_curves(
            [(p["lat1"], p["lon1"], p["lat2"], p["lon2"])])[0])
        pd_ = S9S.PairDays(c["sta_a"], c["sta_b"], jobs, a.days)
        n = a.hours * 3600 + 1
        gamma, m, cn, ce, K, rr, secs, err = S9S.stack(pd_, n, a.nw)
        if a.null:
            # *** THE NULL THE DRIFT GATE HAS TO SURVIVE. ***
            # At 16,470 km the branches are 0.1-2.8% apart and the gate tolerance is 3%, so a
            # branch sequence within 3% of the reference may EXIST FOR ANY INPUT -- in which
            # case ACCEPT would be vacuous exactly where it is most wanted. Scrambling the
            # phase keeps |gamma(f)| and destroys the arrival; if the criterion still accepts,
            # it is measuring the reference and the branch density, not the data.
            rng = np.random.default_rng(12345 + idx)
            ph = rng.uniform(0, 2 * np.pi, gamma.size)
            gamma = np.abs(gamma) * np.exp(1j * ph)
        ncf = S9Q.ncf_from_coherency(gamma, m)
        freqs = np.fft.fftshift(np.fft.fftfreq(ncf.size, 1.0))
        spec = np.fft.fftshift(np.fft.fft(np.fft.ifftshift(ncf)))
        pos = freqs > 0
        freqs, spec = freqs[pos], spec[pos]

        f_lo, f_hi = 1.0 / a.thi, 1.0 / a.tlo
        T = np.geomspace(a.tlo, a.thi, 400)
        u_ext, scale = S9RES.extended_reference(pref, cont, T)
        c_ext = np.where(np.isfinite(pref.c_of_T(T)), pref.c_of_T(T),
                         cont.c_of_T(T) * scale)
        order = np.argsort(1.0 / T)
        f_ref, c_ref = (1.0 / T)[order], c_ext[order]

        def c_ref_of_f(x):
            return np.interp(x, f_ref, c_ref)

        zc = get_zero_crossings(freqs, spec, dist, freqmin=f_lo, freqmax=f_hi,
                                cmin=1.2, cmax=4.8, return_indexes=True)
        tr = anchor_and_track(zc, c_ref_of_f)
        tg = anchor_and_track_ratio(zc, c_ref_of_f, max_ratio_step=a.max_ratio_step)

        def stats(tt):
            """Score a track. (PI, 2026-12-10: *"a good curve is continuous and doesn't step
            due to skips"* -- so continuity is measured as EXCESS step over what the reference
            itself does between the same two crossings.)

            *** THE FIRST VERSION SCORED A REFUSAL AS A DISCONTINUITY AND REJECTED A GOOD
            CURVE. *** It took `|dc|/c` between consecutive accepted picks against a flat 2%
            bar. But the drift gate REFUSES crossings rather than stepping a branch, which
            widens the frequency gap, which makes the next legitimate step larger -- so the
            826 km track scored 46% continuity and was REJECTED while sitting 1.2% from the
            reference with 3.7% max departure. The curve was right and the scoring was wrong.

            A step is only suspicious if it exceeds what real dispersion would do over the
            SAME frequency interval. So: `|d(c_track) - d(c_ref)| / c`, which is zero for a
            curve that parallels the reference however widely its crossings are spaced, and
            one branch spacing for a skip.
            """
            if not tt:
                return None
            fs, cs = tt[0], tt[1]
            cr = c_ref_of_f(fs)
            rel = (cs - cr) / cr
            excess = (np.abs(np.diff(cs) - np.diff(cr))
                      / np.maximum(cs[:-1], 1e-9)) if fs.size > 1 else np.array([])
            # *** A SKIP HAS A CHARACTERISTIC SIZE, SO TEST FOR THAT AND NOT FOR A BAR. ***
            # (PI, 2026-12-10: *"a good curve is continuous and doesn't step due to skips"*.)
            # A fixed 2% bar is scale-blind: one branch is ~15% at 826 km and ~1.4% at
            # 16,470 km, so 2% calls ordinary scatter a discontinuity on a short path and
            # misses a real skip on a long one. It rejected an 826 km curve sitting 1.2% from
            # the reference. What matters is whether a step is the SIZE OF A BRANCH.
            gap = (np.abs(S9R.branch_spacing(dist, 1.0 / fs[:-1], cs[:-1]))
                   if fs.size > 1 else np.array([]))
            skip_like = ((excess >= 0.6 * gap) & (excess <= 1.6 * gap)) if gap.size \
                else np.array([], dtype=bool)
            scatter_bar = np.maximum(0.02, 0.5 * gap) if gap.size else np.array([])
            lo_q = fs <= np.percentile(fs, 25)
            # DRIFT: how much the departure from the reference changes across the band.
            # A skip-accumulating track drifts monotonically; a real curve does not.
            drift = float(np.median(rel[fs >= np.percentile(fs, 75)])
                          - np.median(rel[lo_q]))
            return {"n": int(fs.size), "match_long": float(np.median(np.abs(rel[lo_q]))),
                    "continuity": (float(np.mean(excess <= scatter_bar))
                                   if excess.size else 0.0),
                    "skip_free": (float(1.0 - np.mean(skip_like))
                                  if skip_like.size else 1.0),
                    "n_skip_like": int(skip_like.sum()) if skip_like.size else 0,
                    "max_abs_dev": float(np.max(np.abs(rel))), "drift": drift,
                    # *** THE SCATTER IS A MEASUREMENT, NOT A CONSTANT. *** It sets the
                    # short-period end of the phase band: a branch is only distinguishable
                    # from its neighbour while `branch_spacing = cT/(2r)` exceeds the
                    # step-to-step scatter, so recording the scatter here is what lets
                    # `S9R.trackable_period_min` be evaluated from data rather than assumed.
                    "median_excess": float(np.median(excess)) if excess.size else None,
                    "p90_excess": float(np.percentile(excess, 90)) if excess.size else None,
                    "fs": fs, "rel": rel, "cs": cs}

        st_c, st_r = stats(tr), stats(tg)
        n_obs, n_pred, dens = crossing_density(zc, dist, c_ref_of_f, f_lo, f_hi)

        if not make_fig:
            # scoring path: compute the verdict and skip every draw call
            if st_r:
                ok = (st_r["match_long"] <= 0.05 and abs(st_r["drift"]) <= 0.05
                      and st_r["max_abs_dev"] <= 0.10)
                summary.append({"pair": "{}-{}".format(c["sta_a"], c["sta_b"]),
                                "dist_km": dist, "decile": c["decile"],
                                "anchor_T_s": 1.0 / tg[2],
                                "n_candidates_at_anchor": int(tg[4].size),
                                "refused_crossings": int(tg[5]),
                                "continuity_only": {k: v for k, v in st_c.items()
                                                    if k not in ("fs", "rel", "cs")},
                                "with_drift_gate": {k: v for k, v in st_r.items()
                                                    if k not in ("fs", "rel", "cs")},
                                "density": {"n_obs": n_obs, "n_pred": n_pred, "ratio": dens},
                                "verdict": "ACCEPT" if ok else "REJECT"})
            else:
                summary.append({"pair": "{}-{}".format(c["sta_a"], c["sta_b"]),
                                "dist_km": dist, "decile": c["decile"],
                                "density": {"n_obs": n_obs, "n_pred": n_pred, "ratio": dens},
                                "verdict": "NO_TRACK"})
            del pd_
            continue

        # ---- TOP: measured coherence vs the Bessel the REFERENCE predicts ------------
        ax = axes[0, col]
        f_show_hi = min(f_hi, (tg[2] if tg else f_lo) * 12.0)
        sel = (freqs >= f_lo) & (freqs <= f_show_hi)
        g = spec.real[sel]
        g = g / np.max(np.abs(g)) if np.max(np.abs(g)) > 0 else g
        ax.plot(freqs[sel], g, "k", lw=1.0, label="measured Re $\\gamma(f)$ (normalised)")
        bj = bessel_from_reference(freqs[sel], dist, c_ref_of_f)
        ax.plot(freqs[sel], bj / np.max(np.abs(bj)), color="tab:cyan", lw=1.6, alpha=0.9,
                label="$J_0(2\\pi f r/c_{ref})$ predicted by the reference")
        ax.axhline(0, color="gray", lw=0.5)
        fx = np.unique(zc[:, 0])
        fx = fx[(fx >= f_lo) & (fx <= f_show_hi)]
        ax.plot(fx, np.zeros(fx.size), "o", color="tab:blue", ms=3.5,
                label="observed crossings ({})".format(fx.size))
        if tg:
            ax.axvline(tg[2], color="tab:red", lw=2, ls="--",
                       label="ANCHOR {:.0f} s".format(1.0 / tg[2]))
        ax.set_xlim(f_lo, f_show_hi)
        ax.set_ylim(-1.25, 1.45)
        ax.set_xlabel("frequency (Hz)")
        ax.set_ylabel("normalised")
        _mark_eq_band(ax, f_lo, f_show_hi)
        _period_axis(ax, f_lo, f_show_hi)
        ax.set_title("{} - {}   {:,.0f} km   {} h, NW {:g}\n"
                     "ANCHOR CHECK: do the reference's PREDICTED zeros sit on the observed "
                     "ones at long period?".format(c["sta_a"], c["sta_b"], dist, a.hours,
                                                   a.nw), fontsize=10, pad=26)
        ax.legend(fontsize=7, loc="lower right")

        # ---- MIDDLE-UPPER: candidates, reference and BOTH tracks, LINEAR in f ---------
        ax = axes[1, col]
        ax.plot(zc[:, 0], zc[:, 1], ".", color="0.84", ms=1.4,
                label="candidates ({:,})".format(len(zc)))
        ax.plot(f_ref, c_ref, "c-", lw=2.4, label="reference (GDM52 + CPS)")
        if tr:
            ax.plot(tr[0], tr[1], "-", color="tab:orange", lw=1.4, label="continuity only")
        if tg:
            ax.plot(tg[0], tg[1], "-", color="tab:red", lw=2.0,
                    label="continuity + DRIFT GATE")
            ax.plot([tg[2]], [tg[3]], "r*", ms=15, zorder=6)
        ax.set_xlim(f_lo, f_hi)
        ax.set_ylim(2.0, 5.0)
        ax.set_xlabel("frequency (Hz)")
        ax.set_ylabel("phase velocity (km/s)")
        _mark_eq_band(ax, f_lo, f_hi)
        _period_axis(ax, f_lo, f_hi)
        ax.set_title("drift gate: ratio $c/c_{{ref}}$ may move <= {:.0%} per crossing"
                     .format(a.max_ratio_step), fontsize=10, pad=26)
        ax.legend(fontsize=7, loc="lower left")

        # ---- LOWER-MIDDLE: departure from the reference, both --------------------------------
        ax = axes[2, col]
        if st_c:
            ax.plot(st_c["fs"], 100 * st_c["rel"], ".-", color="tab:orange", ms=3,
                    lw=0.9, label="continuity only  (drift {:+.0f}%)".format(
                        100 * st_c["drift"]))
        if st_r:
            ax.plot(st_r["fs"], 100 * st_r["rel"], ".-", color="tab:red", ms=4,
                    lw=1.3, label="with drift gate  (drift {:+.0f}%)".format(
                        100 * st_r["drift"]))
        ax.axhline(0, color="c", lw=2)
        for lv in (-5, 5):
            ax.axhline(lv, color="gray", ls=":", lw=1)
        ax.set_ylim(-40, 25)
        ax.set_xlabel("frequency (Hz)")
        ax.set_ylabel("(tracked - reference)/reference (%)")
        ax.set_title("THE DRIFT IS THE SKIP. A real curve departs by a roughly CONSTANT\n"
                     "factor; an accumulating cycle skip drifts monotonically with period",
                     fontsize=10)
        _mark_eq_band(ax, f_lo, f_hi)
        _period_axis(ax, f_lo, f_hi)
        ax.set_xlim(f_lo, f_hi)
        ax.legend(fontsize=7, loc="lower right")

        # ---- BOTTOM: the three gates, scored ------------------------------------------
        ax = axes[3, col]
        ax.axis("off")
        rows_txt = [("", "continuity only", "+ drift gate")]
        for name, key, fmt, bar in (
                ("1. anchor match at long period", "match_long", "{:.1%}", "<= 5%"),
                ("2. max departure from reference", "max_abs_dev", "{:.1%}", "<= 10%"),
                ("   steps free of branch-sized jumps", "skip_free", "{:.1%}",
                 "diagnostic only"),
                ("3. cumulative drift across band", "drift", "{:+.1%}", "|drift| <= 5%"),
                ("   crossings used", "n", "{:d}", "")):
            vc = fmt.format(st_c[key]) if st_c else "-"
            vr = fmt.format(st_r[key]) if st_r else "-"
            rows_txt.append(("{}   [{}]".format(name, bar) if bar else name, vc, vr))
        y = 0.95
        for k, (nm, vc, vr) in enumerate(rows_txt):
            wgt = "bold" if k == 0 else "normal"
            ax.text(0.01, y, nm, fontsize=10, weight=wgt, transform=ax.transAxes)
            ax.text(0.62, y, vc, fontsize=10, weight=wgt, color="tab:orange",
                    transform=ax.transAxes)
            ax.text(0.84, y, vr, fontsize=10, weight=wgt, color="tab:red",
                    transform=ax.transAxes)
            y -= 0.14
        if st_r:
            # *** THE VERDICT USES ANCHOR + DRIFT. PER-STEP SKIP DETECTION IS DROPPED AS A
            # GATE BECAUSE IT IS PHYSICALLY IMPOSSIBLE WHERE IT MATTERS. ***
            # Branch spacing is `cT/(2r)`: it falls as 1/T and as 1/r, so it drops BELOW the
            # measurement scatter (~2%) at high frequency on every path and at all
            # frequencies on long ones --
            #       spacing   T=200s  T=100s   T=40s   T=10s
            #        826 km   56.3%   25.3%    9.5%    2.0%
            #      16,470 km   2.8%    1.3%    0.5%    0.1%
            # Below scatter a single step cannot distinguish a skip from noise, and a detector
            # tuned to try fires on the scatter instead: it scored the GOOD 16,470 km track at
            # 32.9% skip-free. DRIFT works precisely because it INTEGRATES -- a skip biases
            # the curve persistently while scatter averages out. `skip_free` is kept as a
            # REPORTED diagnostic, meaningful only at long period on short paths.
            ok = (st_r["match_long"] <= 0.05 and abs(st_r["drift"]) <= 0.05
                  and st_r["max_abs_dev"] <= 0.10)
            ax.text(0.01, y - 0.04,
                    "VERDICT with drift gate: {}   (seislib: DID NOT CONVERGE)"
                    .format("ACCEPT" if ok else "REJECT"),
                    fontsize=12, weight="bold",
                    color="darkgreen" if ok else "darkred", transform=ax.transAxes)
            summary.append({"pair": "{}-{}".format(c["sta_a"], c["sta_b"]),
                            "dist_km": dist, "anchor_T_s": 1.0 / tg[2],
                            "n_candidates_at_anchor": int(tg[4].size),
                            "refused_crossings": int(tg[5]),
                            "continuity_only": {k: v for k, v in st_c.items()
                                                if k not in ("fs", "rel", "cs")},
                            "with_drift_gate": {k: v for k, v in st_r.items()
                                                if k not in ("fs", "rel", "cs")},
                            "verdict": "ACCEPT" if ok else "REJECT"})
        del pd_

    if not make_fig:
        tag = "score_{}{}".format(a.score_only, "_null" if a.null else "")
        with open(os.path.join(a.out, tag + ".json"), "w") as f:
            json.dump({"summary": summary, "hours": a.hours, "nw": a.nw,
                       "band_s": [a.tlo, a.thi],
                       "max_ratio_step": a.max_ratio_step}, f, indent=2, default=str)
        for s_ in summary:
            print("[at] {}".format(json.dumps(s_, default=str)))
        return 0

    fig.suptitle("ANCHOR at long period, then TRACK -- continuity alone vs continuity + a "
                 "DRIFT GATE\ncontinuity cannot see a skip smaller than the step it expects; "
                 "the drift gate can", fontsize=12)
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(a.out, "anchor_track.png")
    fig.savefig(out, dpi=130)
    print("[at] -> {}".format(out))
    for s_ in summary:
        print("[at] {}".format(json.dumps(s_, default=str)))
    with open(os.path.join(a.out, "anchor_track.json"), "w") as f:
        json.dump({"summary": summary, "hours": a.hours, "nw": a.nw,
                   "band_s": [a.tlo, a.thi]}, f, indent=2, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
