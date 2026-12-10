#!/usr/bin/env python
"""Draw the FTAN image, and show on it exactly what `prominence` and engine `SNR` measure.

    stage9_figure.py --out DIR --sample sample.json --index 1 --days 150

WHY THIS EXISTS. Stage 9 spent a long time arguing about a scalar (`prominence`) without
anyone looking at the image it is computed from. Two successive versions of that scalar came
out ANTI-correlated with `stage8_engine._snr_at`, the instrument that is already verified --
which is a sign that the picture, not the formula, is what needs inspecting.

Three panels per window length, left to right the same pair at two window lengths:

  TOP     the FTAN image itself: period (x) x GROUP velocity (y), each period row normalised
          to its own maximum. The GDM52 per-path group curve is overlaid. This is the thing
          `usable_rows` counts rows of.
  MIDDLE  the EGF against lag, with the two windows `stage8_engine._snr_at` uses -- a SIGNAL
          window around the expected arrival and a NOISE window at long lag. SNR is the peak
          in the first over the RMS in the second. Note that it measures ACROSS lag, on the
          broadband trace.
  BOTTOM  one period row of the FTAN image, with the peak, its half-maximum MAIN LOBE, the
          exclusion zone, and the median of what remains. `prominence` is peak / that median
          -- and it measures ACROSS VELOCITY, within one narrow period band.

That difference is the whole point of the figure: SNR asks "is there an arrival at the right
lag", prominence asks "is the arrival isolated in velocity at this period". They are not the
same question, and at short distances the 2-5 km/s velocity window is only
`r*(1/2 - 1/5) = 0.3r` seconds wide -- 248 s at 826 km -- which a 50 s wavepacket (~80 s long)
already fills a third of. There may be no room left in the window to measure a background.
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


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", required=True)
    ap.add_argument("--gdm52", default=None)
    ap.add_argument("--index", type=int, default=1)
    ap.add_argument("--days", type=int, default=150)
    ap.add_argument("--nw", type=float, default=20.0)
    ap.add_argument("--hours", type=int, nargs=2, default=[12, 24])
    ap.add_argument("--period", type=float, default=50.0)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    preflight(out_dir=a.out, kind="test", code_dir=HERE)

    c = json.load(open(a.sample))["sample"][a.index]
    refs = S9R.load_references()
    cont = refs["continental"]
    grid = S9F.corpus_grid()
    dist = float(c["dist_km"])

    pref = None
    if a.gdm52 and os.path.exists(a.gdm52):
        paths = {int(p["pair_id"]): p for p in json.load(open(a.gdm52))["paths"]}
        p = paths.get(int(c["pair_id"]))
        if p is not None:
            pref = G.PathReference(G.path_curves(
                [(p["lat1"], p["lon1"], p["lat2"], p["lon2"])])[0])
    uref = pref if pref is not None else cont

    _, jobs, _, _ = E.load_index()
    pd_ = S9S.PairDays(c["sta_a"], c["sta_b"], jobs, a.days)
    U50 = float(cont.U_of_T(50.0))
    expect = dist / U50

    fig, axes = plt.subplots(3, 2, figsize=(14, 12))
    fig.suptitle("{} - {}   {:,.0f} km   {} days stacked   NW = {:g}\n"
                 "what `prominence` and engine `SNR` each measure"
                 .format(c["sta_a"], c["sta_b"], dist, pd_.n_days, a.nw),
                 fontsize=13, y=0.98)

    for col, h in enumerate(a.hours):
        n = h * 3600 + 1
        gamma, m, cn, ce, K, rr, secs, err = S9S.stack(pd_, n, a.nw)
        ncf = S9Q.ncf_from_coherency(gamma, m)
        eng = E._snr_at(ncf, dist, expect)
        egf = S9F.egf_from_ncf(ncf)
        img, _ = S9F.ftan_image(egf, dist, grid)
        adm = S9F.admissible_periods(grid, dist, cont.c_of_T(grid.periods))
        rg = S9F.ridge(img, grid, min_prominence=0.0, admissible=adm)

        # ---- TOP: the FTAN image ----------------------------------------------------
        ax = axes[0, col]
        pm = ax.pcolormesh(grid.periods, grid.velocities, img.T, cmap="magma",
                           shading="auto", vmin=0, vmax=1)
        Tg = grid.periods
        ax.plot(Tg, uref.U_of_T(Tg), "c--", lw=2,
                label="GDM52 path group velocity" if pref is not None
                      else "1-D group velocity")
        if adm.any():
            ax.axvspan(Tg[adm].max(), Tg.max(), color="w", alpha=0.35)
            ax.text(Tg[adm].max() * 1.05, 4.7, "inadmissible\n(far field /\npacket > window)",
                    fontsize=7, color="k", va="top")
        ax.set_xscale("log")
        ax.set_xlabel("period (s)")
        ax.set_ylabel("group velocity (km/s)")
        ax.set_title("{} h window   {} windows/day   coh_num {}\n"
                     "engine SNR {:.1f} at lag {:.0f} s  (v = {:.2f} km/s)"
                     .format(h, int(E.build_windows_day(np.zeros(86400), n).shape[0]), cn,
                             eng["snr"] or float("nan"), eng["peak_lag_s"] or float("nan"),
                             eng["velocity_km_s"] or float("nan")), fontsize=10)
        ax.legend(loc="lower right", fontsize=8)
        fig.colorbar(pm, ax=ax, label="row-normalised envelope")

        # ---- MIDDLE: the EGF and the SNR windows ------------------------------------
        ax = axes[1, col]
        lag = np.arange(egf.size)
        show = lag < min(egf.size, 6 * expect)
        ax.plot(lag[show], egf[show], "k", lw=0.7)
        half = max(0.15 * expect, 40.0)
        ax.axvspan(expect - half, expect + half, color="tab:green", alpha=0.25,
                   label="SNR signal window")
        noi_lo = min(expect * 2.0 + 500.0, 0.45 * ncf.size)
        ax.axvspan(noi_lo, lag[show].max(), color="tab:red", alpha=0.18,
                   label="SNR noise window")
        ax.axvline(dist / grid.vel_max, color="tab:blue", ls=":",
                   label="FTAN velocity window (5 -> 2 km/s)")
        ax.axvline(dist / grid.vel_min, color="tab:blue", ls=":")
        ax.set_xlabel("lag (s)")
        ax.set_ylabel("EGF amplitude")
        ax.set_title("SNR is measured ACROSS LAG on the broadband trace;\n"
                     "the FTAN only ever looks inside the blue window ({:.0f} s wide)"
                     .format(dist / grid.vel_min - dist / grid.vel_max), fontsize=9)
        ax.legend(fontsize=7, loc="upper right")

        # ---- BOTTOM: one velocity row, and what prominence does to it ---------------
        ax = axes[2, col]
        i = int(np.argmin(np.abs(grid.periods - a.period)))
        row = img[i]
        ax.plot(grid.velocities, row, "k", lw=1.2)
        k = int(np.argmax(row))
        lo, hi = S9F._lobe(row, k)
        ax.axhline(0.5, color="gray", ls=":", lw=1, label="half maximum")
        ax.axvspan(grid.velocities[lo], grid.velocities[hi], color="tab:orange", alpha=0.30,
                   label="main lobe ({:.0f}% of axis)".format(100.0 * (hi - lo + 1) / row.size))
        hw = max(hi - k, k - lo, 1)
        aa = int(max(0, k - S9F.LOBE_EXCLUDE * hw))
        bb = int(min(row.size - 1, k + S9F.LOBE_EXCLUDE * hw))
        ax.axvspan(grid.velocities[aa], grid.velocities[bb], color="tab:orange", alpha=0.12,
                   label="excluded ({:.0f}x lobe half-width)".format(S9F.LOBE_EXCLUDE))
        outside = np.concatenate([row[:aa], row[bb + 1:]])
        if outside.size:
            med = float(np.median(outside))
            ax.axhline(med, color="tab:red", ls="--", lw=1.2,
                       label="median outside = {:.3f}".format(med))
        ax.axvline(float(uref.U_of_T(grid.periods[i])), color="c", ls="--", lw=1.5,
                   label="reference U at {:.0f} s".format(grid.periods[i]))
        pr = rg["prominence"][i]
        ax.set_xlabel("group velocity (km/s)")
        ax.set_ylabel("normalised envelope")
        ax.set_title("row at {:.0f} s:  prominence = peak / median outside = {}\n"
                     "(NaN = the lobe fills the axis, nothing left to measure against)"
                     .format(grid.periods[i],
                             "NaN" if not np.isfinite(pr) else "{:.1f}".format(pr)),
                     fontsize=9)
        ax.legend(fontsize=7, loc="upper left")
        ax.set_ylim(0, 1.15)

    fig.tight_layout(rect=[0, 0, 1, 0.96])
    p_out = os.path.join(a.out, "ftan_explained_{}.png".format(a.index))
    fig.savefig(p_out, dpi=130)
    print("[fig] -> {}".format(p_out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
