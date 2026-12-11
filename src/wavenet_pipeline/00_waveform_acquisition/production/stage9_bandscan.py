#!/usr/bin/env python
"""Where in PERIOD is the coherence actually usable, per distance regime? Measured, 4-250 s.

    stage9_bandscan.py --out DIR --sample sample.json --gdm52 g.json --index I

*** THIS EXISTS BECAUSE R18's "40-80 s IS BEST AT EVERY DISTANCE" WAS CONDITIONED ON NEVER
HAVING LOOKED BELOW 20 s. *** (PI, 2026-12-10: *"coherence can be estimated often all the way
to 0.3 Hz with Nyquist at 0.5 Hz. What does that mean for the overlap period band used for
the FTAN?"*) The grid started at 15 s and `ANALYSIS_T_LO_S` was 20 s, so the comparison
offered four bands from 20 s upward and 40-80 s won among them. That is not the same claim.

WHAT THE REPO SAYS, read rather than assumed:

  `orchestrator.py`      response removal `pre_filt=(0.001, 0.005, 0.4, 0.5)` Hz and an
                         anti-alias lowpass at 0.4 Hz -> the corpus is FULL FIDELITY from
                         **2.5 s to 200 s**. Nyquist is 0.5 Hz.
  `stage5_pair_test.py`  this project's own verified pair test used `WHITEN_BAND =
                         (0.005, 0.2)` = **5-200 s**, and scored in **10-40 s** and 40-150 s.
                         It found fundamental-mode Rayleigh on all five pairs. So 10-40 s is
                         a band this corpus is already known to work in.
  `dispcurve_pick_batch/work_unit.py`   production picking runs `PICK_FREQMIN, PICK_FREQMAX =
                         0.01, 0.5` = **2-100 s**, with `PICK_CMIN, PICK_CMAX = 1.2, 4.8`.
                         Stage 9 used 0.005-0.05 Hz and 2.5-5.0 km/s -- narrower at the high
                         end by 10x, and a velocity window that excludes everything below
                         2.5 km/s.
  Round 2's overlays     drawn "over the full 0-0.35 Hz band", i.e. down to ~3 s.

AND THE PHYSICS RUNS THE OTHER WAY AT SHORT DISTANCE, which is what makes a single band wrong:

    far field          T <= r/(2c)            SHORT paths cannot carry LONG periods
    velocity resolution dv/v = k(a)*T*U/r     SHORT paths resolve only SHORT periods
    attenuation        short periods do not survive long paths

  At 826 km the far field caps T at ~106 s and a 10% velocity resolution caps it at ~43 s, so
  the usable band is roughly **3-40 s** -- and a measurement scored at 40-80 s sits almost
  entirely OUTSIDE it. At 16,470 km neither constraint binds and the short end is attenuated
  away instead. **The band should move with distance, and at the short end it moves the
  opposite way from what a distance-averaged table suggested.**

This scans 5-250 s on one grid and reports DETECTION (`band_snr`) and ACCURACY (`|dU|/U`
against the reference, GDM52 above 25 s and continued with the CPS shape below it) per band,
per pair, so the band becomes a measurement rather than a constant.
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

import stage8_engine as E                                                   # noqa: E402
import stage9_ftan as S9F                                                   # noqa: E402
import stage9_gdm52 as G                                                    # noqa: E402
import stage9_quality as S9Q                                                # noqa: E402
import stage9_reference as S9R                                              # noqa: E402
import stage9_resolution as S9RES                                           # noqa: E402
import stage9_sweep as S9S                                                  # noqa: E402
from preflight import preflight                                             # noqa: E402

BANDS = [(5, 10), (10, 20), (20, 40), (40, 80), (80, 150), (150, 250)]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", required=True)
    ap.add_argument("--gdm52", required=True)
    ap.add_argument("--index", type=int, required=True)
    ap.add_argument("--days", type=int, default=150)
    ap.add_argument("--hours", type=int, default=12)
    ap.add_argument("--nw", type=float, default=None)
    ap.add_argument("--alphas", type=float, nargs="+", default=[5.0, 20.0])
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    preflight(out_dir=a.out, kind="test", code_dir=HERE)

    c = json.load(open(a.sample))["sample"][a.index]
    dist = float(c["dist_km"])
    refs = S9R.load_references()
    cont = refs["continental"]
    paths = {int(p["pair_id"]): p for p in json.load(open(a.gdm52))["paths"]}
    p = paths[int(c["pair_id"])]
    pref = G.PathReference(G.path_curves(
        [(p["lat1"], p["lon1"], p["lat2"], p["lon2"])])[0])

    _, jobs, _, _ = E.load_index()
    pd_ = S9S.PairDays(c["sta_a"], c["sta_b"], jobs, a.days)
    n = a.hours * 3600 + 1
    nw = a.nw if a.nw else S9R.nw_high(n, dist, pref)[0] * 1.5
    nw = max(nw, S9S.NW_FLOOR)

    gamma, m, cn, ce, K, rr, secs, err = S9S.stack(pd_, n, nw)
    if err:
        print("[scan] stack refused: {}".format(err))
        return 1
    egf = S9F.egf_from_ncf(S9Q.ncf_from_coherency(gamma, m))

    # ONE grid spanning the whole response passband, log-spaced. 4 s is 0.25 Hz; the anti-alias
    # lowpass is at 0.4 Hz and the response pre-filter is flat from 0.005 Hz, so 4-250 s is
    # what the DATA allows -- not what a previous band choice allowed.
    grid = S9F.FtanGrid(4.0, 250.0, log_period=True, n_periods=80,
                        vel_min=1.5, vel_max=5.0, vel_bins=700)
    u_ext, scale = S9RES.extended_reference(pref, cont, grid.periods)

    print("[scan] {} - {}  {:,.0f} km  {} h  NW {:.2f}  K {}  {} days  coh_num {}"
          .format(c["sta_a"], c["sta_b"], dist, a.hours, nw, K, pd_.n_days, cn))
    ff = dist / (2.0 * float(pref.c_of_T(50.0)))
    print("[scan]   far-field cap T <= {:.0f} s".format(ff))

    # *** THE ADMISSIBILITY MASK MUST NOT BE GATED ON THE REFERENCE'S OWN DOMAIN. ***
    # `admissible_periods` tests `isfinite(c) & far_field & packet_fits`, and GDM52 stops at
    # 25 s -- so passing it `pref.c_of_T(T)` silently marked EVERY row below 25 s inadmissible
    # and left the whole microseism band unmeasured. The far-field test needs *a* phase
    # velocity, not *this model's* phase velocity; the CPS-continued curve covers 8-400 s.
    c_ext_phase = np.where(np.isfinite(pref.c_of_T(grid.periods)),
                           pref.c_of_T(grid.periods),
                           cont.c_of_T(grid.periods) * scale)

    rows = []
    for al in a.alphas:
        img, _ = S9F.ftan_image(egf, dist, grid, alpha=al)
        adm = S9F.admissible_periods(grid, dist, c_ext_phase, alpha=al)
        rg = S9F.ridge(img, grid, min_prominence=0.0, admissible=adm)
        snr = S9F.band_snr(egf, dist, grid, alpha=al)
        res10 = 0.1 * dist / (S9RES.k_alpha(al) * float(pref.U_of_T(50.0)))
        print("[scan]   alpha {:>5.1f}: 10%-velocity-resolution cap T <= {:.0f} s".format(
            al, res10))
        print("[scan]   {:>10} {:>9} {:>10} {:>9} {:>7}".format(
            "band (s)", "rows", "band SNR", "|dU|/U", "adm"))
        for blo, bhi in BANDS:
            m_ = (grid.periods >= blo) & (grid.periods <= bhi)
            s_ = snr[m_]
            ok = m_ & np.isfinite(rg["U_kms"]) & (snr >= 5.0)
            d_ = (np.abs(rg["U_kms"][ok] - u_ext[ok]) / u_ext[ok]) if ok.any() else np.array([])
            rows.append({"alpha": al, "band": [blo, bhi], "n_rows": int(m_.sum()),
                         "n_admissible": int((m_ & adm).sum()),
                         "band_snr_median": (float(np.nanmedian(s_))
                                             if np.isfinite(s_).any() else None),
                         "dU_over_U_median": (float(np.nanmedian(d_)) if d_.size else None),
                         "n_scored": int(d_.size)})
            r = rows[-1]
            print("[scan]   {:>10} {:>9} {:>10} {:>9} {:>7}".format(
                "{}-{}".format(blo, bhi), r["n_rows"],
                "{:.1f}".format(r["band_snr_median"]) if r["band_snr_median"] else "-",
                "{:.1%}".format(r["dU_over_U_median"]) if r["dU_over_U_median"] else "-",
                r["n_admissible"]))

    out = {"pair": c, "dist_km": dist, "hours": a.hours, "nw": nw, "K": K,
           "days": pd_.n_days, "coh_num": cn, "far_field_T_max_s": ff,
           "short_period_scale": scale, "rows": rows, "host": E.host_fingerprint()}
    with open(os.path.join(a.out, "bandscan_{}.json".format(a.index)), "w") as f:
        json.dump(out, f, indent=2, sort_keys=True, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
