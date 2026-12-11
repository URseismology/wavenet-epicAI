#!/usr/bin/env python
"""The PHASE axis, drawn: coherence, the cycle ambiguity, picking, and what convergence means.

    stage9_phasefigure.py --out DIR --sample sample.json --gdm52 g.json --index A B

Companion to `stage9_figure.py`, which did the same for the group axis. Built because R22
reports that the picker converges on 4.3% of the corpus and a number that stark should be
visible rather than asserted (PI, 2026-12-10).

Two pairs side by side: one that CONVERGES and one that does not. Three rows.

  TOP     **COHERENCE.** `Re gamma(f)`, which under a diffuse field follows
          `J_0(2*pi*f*r/c(f))`. Its ZERO CROSSINGS are the measurement -- everything the
          phase axis knows comes from where this curve crosses zero. Crossings are marked and
          coloured by seislib's own quality gate, with the REFERENCE-FREE criterion (C1,
          peak-ratio) separated from the two that consult the reference (C2, C3). That split
          is the protocol's STEP C and the reason C1 alone is reported as data quality.

  MIDDLE  **THE CYCLE AMBIGUITY, WHICH IS THE WHOLE DIFFICULTY.** Each crossing at frequency
          `f` is consistent with `c = 2*pi*f*r / j_{0,k}` for EVERY zero `j_{0,k}` of `J_0`,
          so one crossing becomes a vertical ladder of candidate velocities. Picking means
          choosing one rung per crossing and tracking a continuous curve through them. The
          ladder's spacing is `|dc|/c = 1/(2 N_cycles)` -- wide on short paths, tight on long
          ones -- and that is why the same picture looks tractable at 826 km and hopeless at
          17,000 km.

  BOTTOM  **WHAT CONVERGENCE MEANS, literally.** seislib interpolates the accepted picks onto
          a LOG-SPACED frequency grid and accepts the curve only if it spans more than
          **1/5** of that grid (`freq_coverage_fraction > 0.2`); otherwise it raises and
          there is no curve at all. The panel shows the grid, the span the picks achieved, and
          the 20% bar. "Did not converge" is that bar, and nothing more -- which is why
          Round 2's B6 insisted it is not the same statement as "bad correlation".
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
import stage9_sweep as S9S                                                  # noqa: E402
from preflight import preflight                                             # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", required=True)
    ap.add_argument("--gdm52", required=True)
    ap.add_argument("--index", type=int, nargs=2, default=[1, 19])
    ap.add_argument("--days", type=int, default=150)
    ap.add_argument("--hours", type=int, default=6)
    ap.add_argument("--nw", type=float, default=20.0)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    preflight(out_dir=a.out, kind="test", code_dir=HERE)

    from dispcurve_pick._vendored_seislib_an_processing import get_zero_crossings
    extract, _, _ = S9Q._picker()

    sample = json.load(open(a.sample))["sample"]
    paths = {int(p["pair_id"]): p for p in json.load(open(a.gdm52))["paths"]}
    refs = S9R.load_references()
    _, jobs, _, _ = E.load_index()

    fig, axes = plt.subplots(3, 2, figsize=(15, 13))
    for col, idx in enumerate(a.index):
        c = sample[idx]
        dist = float(c["dist_km"])
        p = paths[int(c["pair_id"])]
        pref = G.PathReference(G.path_curves(
            [(p["lat1"], p["lon1"], p["lat2"], p["lon2"])])[0])
        pd_ = S9S.PairDays(c["sta_a"], c["sta_b"], jobs, a.days)
        n = a.hours * 3600 + 1
        gamma, m, cn, ce, K, rr, secs, err = S9S.stack(pd_, n, a.nw)
        ncf = S9Q.ncf_from_coherency(gamma, m)

        lo, hi = S9R.usable_period_window(dist, pref, refs=refs)
        if not np.isfinite(lo):
            lo, hi = 20.0, 200.0
        f_lo, f_hi = 1.0 / hi, 1.0 / lo
        freqs = np.fft.fftshift(np.fft.fftfreq(ncf.size, 1.0))
        spec = np.fft.fftshift(np.fft.fft(np.fft.ifftshift(ncf)))
        pos = freqs > 0
        freqs, spec = freqs[pos], spec[pos]
        ref_curve = pref.seislib_ref_curve(f_lo, f_hi)

        crit = S9Q.bad_quality_by_criterion(freqs, spec, dist, ref_curve,
                                            f_lo, f_hi, 2.5, 5.0)
        zc = get_zero_crossings(freqs, spec, dist, freqmin=f_lo, freqmax=f_hi,
                                cmin=2.5, cmax=5.0, return_indexes=True)
        curve, diag, converged = None, None, False
        try:
            res = extract(freqs, spec, dist, ref_curve, freqmin=f_lo, freqmax=f_hi,
                          cmin=2.5, cmax=5.0, return_diagnostics=True)
            curve, diag, converged = res[1], res[2], True
        except Exception as e:
            diag = getattr(e, "diagnostics", None)

        band = (freqs >= f_lo) & (freqs <= f_hi)

        # ---- TOP: the coherence and its zero crossings --------------------------------
        ax = axes[0, col]
        ax.plot(freqs[band], spec.real[band], "k", lw=0.8)
        ax.axhline(0, color="gray", lw=0.6)
        w = np.unique(zc[:, 0])
        w = w[(w > ref_curve[:, 0].min()) & (w < ref_curve[:, 0].max())]
        if crit["c1"] is not None and len(w) == len(crit["c1"]):
            good = ~(crit["c1"] | crit["c2"] | crit["c3"])
            ax.plot(w[good], np.zeros(good.sum()), "o", color="tab:green", ms=4,
                    label="crossing, passes all 3 criteria ({})".format(int(good.sum())))
            ax.plot(w[crit["c1"]], np.zeros(int(crit["c1"].sum())), "x", color="tab:red",
                    ms=6, mew=1.4,
                    label="flagged by C1, REFERENCE-FREE ({})".format(int(crit["c1"].sum())))
            only23 = (~crit["c1"]) & (crit["c2"] | crit["c3"])
            ax.plot(w[only23], np.zeros(int(only23.sum())), "s", color="tab:orange", ms=4,
                    mfc="none", label="flagged ONLY by C2/C3, reference-dependent ({})"
                                      .format(int(only23.sum())))
        ax.set_xlabel("frequency (Hz)")
        ax.set_ylabel("Re $\\gamma(f)$")
        ax.set_title("{} - {}   {:,.0f} km   {} h, NW {:g}, {} days\n"
                     "COHERENCE: every measurement comes from where this crosses zero"
                     .format(c["sta_a"], c["sta_b"], dist, a.hours, a.nw, pd_.n_days),
                     fontsize=10)
        ax.legend(fontsize=7, loc="upper right")

        # ---- MIDDLE: the cycle ambiguity ----------------------------------------------
        ax = axes[1, col]
        ax.plot(zc[:, 0], zc[:, 1], ".", color="0.65", ms=2.0,
                label="candidate velocities ({:,}) -- one per Bessel zero".format(len(zc)))
        T_ref = 1.0 / np.linspace(f_lo, f_hi, 300)
        ax.plot(1.0 / T_ref, pref.c_of_T(T_ref), "c-", lw=2.2,
                label="GDM52 per-path phase velocity")
        if curve is not None and len(curve):
            cv = np.asarray(curve)
            ax.plot(cv[:, 0], cv[:, 1], "r-", lw=2.4, label="PICKED curve")
        c_mid = float(pref.c_of_T(0.5 * (lo + hi)))
        sp = float(S9R.branch_spacing(dist, 0.5 * (lo + hi), c_mid))
        ax.set_xlabel("frequency (Hz)")
        ax.set_ylabel("phase velocity (km/s)")
        ax.set_title("THE CYCLE AMBIGUITY: branch spacing $|\\Delta c|/c = 1/(2N_{{cyc}})$ "
                     "= {:.1%} here\npicking = choosing one rung per crossing and tracking it"
                     .format(sp), fontsize=10)
        ax.set_ylim(2.5, 5.0)
        ax.legend(fontsize=7, loc="upper right")

        # ---- BOTTOM: what convergence means -------------------------------------------
        ax = axes[2, col]
        cov = getattr(diag, "freq_coverage_fraction", float("nan")) if diag else float("nan")
        npk = getattr(diag, "n_accepted_picks", 0) if diag else 0
        nx = getattr(diag, "n_candidate_crossings", 0) if diag else 0
        bq = getattr(diag, "bad_quality_fraction", float("nan")) if diag else float("nan")
        ax.barh([0], [1.0], color="0.88", edgecolor="0.5",
                label="seislib's log-spaced frequency grid")
        ax.barh([0], [cov if cov == cov else 0.0], color="tab:green" if converged
                else "tab:red", label="span the smoothed picks achieved")
        ax.axvline(0.2, color="k", ls="--", lw=2,
                   label="acceptance threshold, 1/5 of the grid")
        ax.set_xlim(0, 1)
        ax.set_yticks([])
        ax.set_xlabel("fraction of the frequency grid covered")
        ax.set_title("CONVERGENCE IS THIS BAR AND NOTHING MORE\n"
                     "{}   coverage {:.2f}   accepted picks {}   crossings {}   "
                     "bad_quality {:.2f}   C1 alone {:.2f}".format(
                         "CONVERGED" if converged else "DID NOT CONVERGE",
                         cov if cov == cov else 0.0, npk, nx,
                         bq if bq == bq else float("nan"),
                         crit["c1_fraction"] if crit["c1_fraction"] == crit["c1_fraction"]
                         else float("nan")),
                     fontsize=10,
                     color="darkgreen" if converged else "darkred")
        ax.legend(fontsize=7, loc="lower right")
        del pd_

    fig.suptitle("The PHASE axis: coherence, the cycle ambiguity, and what 'convergence' means\n"
                 "left: a pair the picker converges on    right: one it does not "
                 "(R22: 4.3% of the corpus converges)", fontsize=12)
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = os.path.join(a.out, "phase_explained.png")
    fig.savefig(out, dpi=130)
    print("[fig] -> {}".format(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
