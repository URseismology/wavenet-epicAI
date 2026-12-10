#!/usr/bin/env python
"""Velocity resolution of the FTAN image, and what `alpha` and the period band buy.

    stage9_resolution.py --out DIR --sample sample.json --index 1 [--days 150]

THREE QUESTIONS, ALL FROM THE PI, 2026-12-10, AND ALL MEASURED RATHER THAN ASSERTED.

1. "EGF is the same as the time-domain version of the coherence, so the SNR from that should
   be the same?" -- Yes, and it is worth asserting rather than assuming. `stage8_engine._snr_at`
   runs on the TWO-SIDED NCF; the FTAN runs on the FOLDED EGF. Folding adds the causal and
   acausal sides, so a coherent arrival adds coherently while independent noise adds in
   quadrature: SNR_EGF should be about sqrt(2) x SNR_NCF, and anything else means
   `egf_from_ncf` is wrong. It has been wrong once already (the even/odd length branch).

2. "Ambient-noise FTAN should only be compared with GDM52 at 20-40 s -- that is the peak
   excitation overlap with earthquakes, and GDM52 is from earthquakes." Accepted. GDM52 is
   derived from 2000-2009 earthquake surface waves and starts at 25 s; the ambient field peaks
   in the microseisms and falls away at long period. So the COMPARISON band is 20-40 s even
   though the measurement band is wider, and below 25 s the prediction is continued with the
   CPS 1-D curve, anchored to GDM52 where the two overlap.

3. "Improving the FTAN image has to do with the bandwidth of the Gaussian windows and velocity
   resolution." This is the one that decides whether a better statistic can help at all.

   THE RESOLUTION RELATION. A Gaussian band-pass `exp(-alpha*((f-f0)/f0)^2)` has relative
   bandwidth `1/sqrt(2*alpha)`, so its wavepacket lasts `dt_packet ~ sqrt(2*alpha)/(2*pi) * T`.
   The arrival sits at lag `r/U`, and `v = r/t` gives `dv/v = dt/t`, so

       **dv/v  ~  [sqrt(2*alpha)/(2*pi)] * T / (r/U)  =  k(alpha) * T * U / r**

   At 826 km, T = 50 s, alpha = 50: k = 1.59, r/U = 226 s, so dv/v = 35%. That is the 73%
   main lobe seen in `ftan_explained_1.png`, and **it is not a defect of any statistic** -- it
   is the time-bandwidth product meeting a path only 4.5 group-periods long.

   The lever cuts both ways, which is why it has to be measured and not just reasoned about:
   SMALLER alpha shortens the packet and sharpens VELOCITY, but widens the filter and blurs
   PERIOD. This script measures both ends of that trade on real data.

   And it gives a per-pair admissibility criterion the grid did not have: a path can only
   resolve velocity to `dv/v` at periods `T <= (dv/v) * r / (k * U)`. At 826 km and a 10%
   target with alpha = 50, that is T <= 14 s -- BELOW GDM52's 25 s floor. Short paths and long
   periods are mutually exclusive, from the other side than the far-field condition says it.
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

import stage8_engine as E                                                   # noqa: E402
import stage9_ftan as S9F                                                   # noqa: E402
import stage9_gdm52 as G                                                    # noqa: E402
import stage9_quality as S9Q                                                # noqa: E402
import stage9_reference as S9R                                              # noqa: E402
import stage9_sweep as S9S                                                  # noqa: E402
from preflight import preflight                                             # noqa: E402

# *** THE CURVE EXTRACTOR IS THE PROJECT'S OWN, NOT A THIRD COPY. *** (PI, 2026-12-10: "use
# our drive code to predict group dispersion from image -- it should be somewhere on wavenet
# pipeline".) `03_machine_learning/ftan_grid.weighted_centroid_curve` is what `validate_ftan`'s
# QA gate uses and what `metrics.py` calls "Stage E's scientific curve extraction". It takes
# any (n_periods, n_velocities) image and its velocity axis, so it works on this grid
# unchanged. It is a per-row WEIGHTED CENTROID, not an argmax, which matters here: on a broad
# asymmetric lobe the centroid is pulled toward the middle of the velocity axis, so comparing
# the two is itself a measure of how resolved the ridge is.
for _p in (os.path.join(HERE, "..", "..", "03_machine_learning"),
           os.path.join(os.path.dirname(HERE), "machine_learning")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)
import ftan_grid as MLG                                                     # noqa: E402

COMPARE_LO_S, COMPARE_HI_S = 20.0, 40.0     # PI 2026-12-10: the ambient/earthquake overlap

# *** THE VELOCITY WINDOW IS WIDENED FROM 2-5 TO 1.5-5.0 km/s. *** (PI, 2026-12-10.) The
# window is what sets how much lag the FTAN can see: it spans `r*(1/vmin - 1/vmax)` seconds,
# so at 826 km, 2-5 km/s is only 248 s and a 50 s wavepacket (~80 s) fills a third of it --
# leaving no background to measure a contrast against. Widening vmin 2.0 -> 1.5 takes that
# span to 386 s, +56%, at the cost of admitting more coda. It is a parameter and it is swept.
VEL_MIN, VEL_MAX, VEL_BINS = 1.5, 5.0, 700


def k_alpha(alpha):
    """Wavepacket duration in units of the period: sqrt(2*alpha)/(2*pi)."""
    return float(np.sqrt(2.0 * float(alpha)) / (2.0 * np.pi))


def predicted_dv_over_v(alpha, T, dist_km, U):
    """`U` may be an array over the same period axis as `T` -- it is the reference curve."""
    return (k_alpha(alpha) * np.asarray(T, float) * np.asarray(U, float)
            / float(dist_km))


def extended_reference(pref, cont, T):
    """GDM52 where it is defined (>=25 s), continued below it with the CPS 1-D SHAPE.

    The continuation is a multiplicative anchor, not a splice: the CPS curve is scaled by the
    median GDM52/CPS ratio over 25-40 s and used only below 25 s, so the short-period
    extension carries GDM52's level and CPS's shape. Stated because it is a model choice, and
    the band it matters in (20-25 s) is inside the comparison band.
    """
    T = np.asarray(T, float)
    u_g = pref.U_of_T(T)
    u_c = cont.U_of_T(T)
    ov = np.isfinite(u_g) & np.isfinite(u_c) & (T >= 25.0) & (T <= 40.0)
    scale = float(np.median(u_g[ov] / u_c[ov])) if ov.any() else 1.0
    out = np.where(np.isfinite(u_g), u_g, u_c * scale)
    return out, scale


def snr_of_trace(trace, lag, expect, half_frac=0.15, half_min=40.0, noise_start=None):
    """Peak |trace| in a window around `expect`, over the RMS at long lag. One-sided."""
    half = max(half_frac * expect, half_min)
    sig = np.abs(lag - expect) <= half
    lo = noise_start if noise_start is not None else min(expect * 2.0 + 500.0,
                                                         0.45 * lag.max())
    noi = lag >= lo
    if sig.sum() == 0 or noi.sum() < 50:
        return float("nan")
    rms = float(np.sqrt(np.mean(trace[noi] ** 2)))
    return float(np.max(np.abs(trace[sig])) / rms) if rms > 0 else float("nan")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", required=True)
    ap.add_argument("--gdm52", required=True)
    ap.add_argument("--index", type=int, default=1)
    ap.add_argument("--days", type=int, default=150)
    ap.add_argument("--hours", type=int, default=12)
    ap.add_argument("--nw", type=float, default=20.0)
    ap.add_argument("--alphas", type=float, nargs="+", default=[5.0, 20.0, 50.0, 200.0])
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    preflight(out_dir=a.out, kind="test", code_dir=HERE)

    c = json.load(open(a.sample))["sample"][a.index]
    dist = float(c["dist_km"])
    refs = S9R.load_references()
    cont = refs["continental"]
    paths = {int(p["pair_id"]): p for p in json.load(open(a.gdm52))["paths"]}
    p = paths[int(c["pair_id"])]
    pref = G.PathReference(G.path_curves([(p["lat1"], p["lon1"], p["lat2"], p["lon2"])])[0])

    _, jobs, _, _ = E.load_index()
    pd_ = S9S.PairDays(c["sta_a"], c["sta_b"], jobs, a.days)
    n = a.hours * 3600 + 1
    gamma, m, cn, ce, K, rr, secs, err = S9S.stack(pd_, n, a.nw)
    ncf = S9Q.ncf_from_coherency(gamma, m)
    egf = S9F.egf_from_ncf(ncf)

    U50 = float(pref.U_of_T(50.0))
    expect = dist / U50
    print("[res] {} - {}  {:,.0f} km  {} days  {} h  NW {:g}  expected arrival {:.0f} s"
          .format(c["sta_a"], c["sta_b"], dist, pd_.n_days, a.hours, a.nw, expect))

    # ---- QUESTION 1: is SNR(EGF) the same measurement as SNR(NCF)? -------------------
    eng = E._snr_at(ncf, dist, expect)
    lag_e = np.arange(egf.size, dtype=float)
    snr_egf = snr_of_trace(egf, lag_e, expect)
    lags2 = np.arange(ncf.size) - ncf.size // 2
    snr_ncf_manual = snr_of_trace(ncf, np.abs(lags2).astype(float), expect)
    ratio = snr_egf / eng["snr"] if eng["snr"] else float("nan")
    print("[res] SNR  engine(two-sided NCF) {:.1f}   same formula on |lag| {:.1f}   "
          "EGF(folded) {:.1f}   ratio EGF/engine {:.2f}  (expect ~1.41 if the two sides "
          "carry independent noise)".format(eng["snr"] or float("nan"), snr_ncf_manual,
                                            snr_egf, ratio))

    # ---- QUESTIONS 2 and 3: resolution against alpha, and the comparison band -------
    grid_lo, grid_hi = 10.0, 120.0
    grid = S9F.FtanGrid(grid_lo, grid_hi, log_period=True, n_periods=44,
                        vel_min=VEL_MIN, vel_max=VEL_MAX, vel_bins=VEL_BINS)
    Tg = grid.periods
    u_ext, scale = extended_reference(pref, cont, Tg)
    print("[res] short-period continuation: CPS scaled by {:.4f} to match GDM52 over 25-40 s"
          .format(scale))

    rows = []
    fig, axes = plt.subplots(2, len(a.alphas), figsize=(4.6 * len(a.alphas), 9))
    for j, al in enumerate(a.alphas):
        img, _ = S9F.ftan_image(egf, dist, grid, alpha=al)
        rg = S9F.ridge(img, grid, min_prominence=0.0)
        # the project's own extractor, on this grid's velocity axis
        cen = MLG.weighted_centroid_curve(img, vel_grid=grid.velocities)
        # measured lobe width, and what the relation predicts
        meas = np.array([rg["lobe_width"][i] * (grid.vel_max - grid.vel_min)
                         / max(rg["U_kms"][i], 1e-9) if np.isfinite(rg["U_kms"][i])
                         else np.nan for i in range(Tg.size)])
        pred = predicted_dv_over_v(al, Tg, dist, u_ext)
        band = (Tg >= COMPARE_LO_S) & (Tg <= COMPARE_HI_S)
        ok = band & np.isfinite(meas) & np.isfinite(rg["U_kms"])
        dU = (np.abs(rg["U_kms"] - u_ext) / u_ext)
        dU_cen = np.abs(cen - u_ext) / u_ext
        rows.append({"alpha": al, "k": k_alpha(al),
                     "median_abs_dU_over_U_20_40s_centroid": float(np.nanmedian(
                         dU_cen[band])),
                     "median_peak_minus_centroid_kms": float(np.nanmedian(
                         np.abs(rg["U_kms"][band] - cen[band]))),
                     "median_lobe_frac_20_40s": float(np.nanmedian(rg["lobe_width"][band])),
                     "median_meas_dv_over_v_20_40s": float(np.nanmedian(meas[ok])),
                     "median_pred_dv_over_v_20_40s": float(np.nanmedian(pred[band])),
                     "median_abs_dU_over_U_20_40s": float(np.nanmedian(dU[ok]))})
        print("[res] alpha {:>6.1f}  k {:.2f}  lobe {:>5.1%} of axis  measured dv/v {:>5.1%}  "
              "predicted {:>5.1%}  |dU|/U vs reference {:>5.1%}   (20-40 s)".format(
                  al, k_alpha(al), rows[-1]["median_lobe_frac_20_40s"],
                  rows[-1]["median_meas_dv_over_v_20_40s"],
                  rows[-1]["median_pred_dv_over_v_20_40s"],
                  rows[-1]["median_abs_dU_over_U_20_40s"]),
              "| centroid |dU|/U {:>5.1%}  peak-centroid {:.2f} km/s".format(
                  rows[-1]["median_abs_dU_over_U_20_40s_centroid"],
                  rows[-1]["median_peak_minus_centroid_kms"]))

        ax = axes[0, j]
        ax.pcolormesh(Tg, grid.velocities, img.T, cmap="magma", shading="auto",
                      vmin=0, vmax=1)
        ax.plot(Tg, pref.U_of_T(Tg), "c--", lw=2, label="GDM52 (>= 25 s)")
        ax.plot(Tg, u_ext, "w:", lw=1.6, label="continued with CPS shape")
        ax.plot(Tg, cen, "o", color="deepskyblue", ms=3.2,
                label="weighted_centroid_curve (ML pipeline)")
        ax.plot(Tg, rg["U_kms"], "+", color="white", ms=5, mew=1.0, label="row argmax")
        ax.axvspan(COMPARE_LO_S, COMPARE_HI_S, facecolor="none", edgecolor="lime", lw=2.2)
        ax.text(COMPARE_LO_S * 1.02, 4.85, "comparison band\n20-40 s", color="lime",
                fontsize=8, va="top")
        ax.set_xscale("log")
        ax.set_xlabel("period (s)")
        if j == 0:
            ax.set_ylabel("group velocity (km/s)")
        ax.set_title("alpha = {:g}   packet = {:.2f} T\nlobe {:.0%} of axis at 20-40 s"
                     .format(al, k_alpha(al), rows[-1]["median_lobe_frac_20_40s"]),
                     fontsize=10)
        ax.legend(loc="lower right", fontsize=7)

        ax = axes[1, j]
        ax.plot(Tg, 100 * pred, "k-", label="predicted  k(alpha)*T*U/r")
        ax.plot(Tg, 100 * meas, "r.", ms=5, label="measured lobe width")
        ax.axvspan(COMPARE_LO_S, COMPARE_HI_S, color="lime", alpha=0.15)
        ax.axhline(10, color="tab:blue", ls=":", label="10% target")
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlabel("period (s)")
        if j == 0:
            ax.set_ylabel("velocity resolution  dv/v  (%)")
        ax.legend(fontsize=7)
        ax.set_ylim(1, 200)

    fig.suptitle("{} - {}   {:,.0f} km   {} h   NW {:g}   {} days\n"
                 "velocity resolution is set by the Gaussian bandwidth: "
                 "dv/v ~ [sqrt(2a)/2pi] * T * U / r"
                 .format(c["sta_a"], c["sta_b"], dist, a.hours, a.nw, pd_.n_days),
                 fontsize=12)
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    p_png = os.path.join(a.out, "resolution_{}.png".format(a.index))
    fig.savefig(p_png, dpi=130)
    print("[res] -> {}".format(p_png))

    out = {"pair": c, "hours": a.hours, "nw": a.nw, "days": pd_.n_days,
           "expected_arrival_s": expect, "snr_engine_two_sided": eng["snr"],
           "snr_egf_folded": snr_egf, "snr_ratio_egf_over_engine": ratio,
           "short_period_scale": scale, "compare_band_s": [COMPARE_LO_S, COMPARE_HI_S],
           "alpha_rows": rows, "host": E.host_fingerprint()}
    with open(os.path.join(a.out, "resolution_{}.json".format(a.index)), "w") as f:
        json.dump(out, f, indent=2, sort_keys=True, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
