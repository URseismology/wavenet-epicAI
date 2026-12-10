#!/usr/bin/env python
"""Why does the FTAN objective jump ~850x between a 12 h and a 24 h window?

    stage9_windiag.py --out DIR --sample sample.json [--index 0] [--days 150]

THE OBSERVATION THAT DEMANDED THIS. On CH.SLE-GE.RGN (826 km), at a matched NW = 6, the
maximum per-row FTAN ridge prominence is 3.8 at a 12 h window and **3,218 at 24 h**. Across
the whole sweep, median `usable_rows` is 0.0 at 3/6/12 h and 4.0 at 24 h. A factor of 850 at
one step of a parameter is a SWITCH, not a gradient, and the only structural thing that
changes there is `windows_per_day` going 3 -> 1.

So before any `(n, NW)` recommendation rests on it, the question has to be settled: is the
24 h case real, is the short-window case broken, or is the FTAN instrument doing something
different in the two regimes?

THE DECISIVE COMPARISON IS AGAINST AN INSTRUMENT THAT IS ALREADY VERIFIED. `stage8_engine`'s
own `_snr_at` measures the time-domain arrival of the SAME stack -- SNR, peak lag and implied
group velocity -- and it passed Stage 8's 5/5 exit test against Stage 5's published numbers.
If the 12 h stack has a healthy `_snr_at` SNR and a correct peak lag while the FTAN reports
nothing, the defect is in the FTAN. If the 12 h stack is itself weak, it is physics.

Reported per window length, at matched NW:
    engine SNR / peak lag / implied U     the verified instrument
    EGF peak lag and amplitude            the thing the FTAN actually reads
    FTAN row at the arrival's period      peak velocity and prominence
    row width                             how broad the envelope is in velocity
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
import stage9_quality as S9Q                                                # noqa: E402
import stage9_reference as S9R                                              # noqa: E402
import stage9_sweep as S9S                                                  # noqa: E402
from preflight import preflight                                             # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", required=True)
    ap.add_argument("--index", type=int, default=0)
    ap.add_argument("--days", type=int, default=150)
    ap.add_argument("--nw", type=float, nargs="+", default=[6.0, 20.0])
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)

    c = json.load(open(a.sample))["sample"][a.index]
    refs = S9R.load_references()
    cont = refs["continental"]
    grid = S9F.corpus_grid()
    _, jobs, _, _ = E.load_index()
    pd_ = S9S.PairDays(c["sta_a"], c["sta_b"], jobs, a.days)
    dist = float(c["dist_km"])
    U_ref = float(cont.U_of_T(50.0))
    expect = dist / U_ref
    print("[diag] {} - {}  {:,.0f} km   {} days   expected group arrival {:.0f} s"
          .format(c["sta_a"], c["sta_b"], dist, pd_.n_days, expect))

    rows = []
    for h in (3, 6, 12, 24):
        n = h * 3600 + 1
        for nw in a.nw:
            gamma, m, cn, ce, K, r, secs, err = S9S.stack(pd_, n, nw)
            if err:
                continue
            ncf = S9Q.ncf_from_coherency(gamma, m)
            # The VERIFIED instrument: stage8's own time-domain measurement of this stack.
            eng = E._snr_at(ncf, dist, expect)
            egf = S9F.egf_from_ncf(ncf)
            lag = np.arange(egf.size)
            win = (lag > 0.5 * expect) & (lag < 2.0 * expect)
            k = int(np.argmax(np.abs(egf[win]))) if win.sum() else 0
            egf_peak_lag = float(lag[win][k]) if win.sum() else float("nan")
            img, _ = S9F.ftan_image(egf, dist, grid)
            adm = S9F.admissible_periods(grid, dist, cont.c_of_T(grid.periods))
            rg = S9F.ridge(img, grid, min_prominence=0.0, admissible=adm)
            # the grid row closest to 50 s, where the reference U was taken
            i50 = int(np.argmin(np.abs(grid.periods - 50.0)))
            row = img[i50]
            nz = row[row > 0]
            rec = {"hours": h, "n": n, "nw": nw, "m": m, "K": K, "coh_num": cn,
                   "windows_per_day": int(E.build_windows_day(np.zeros(86400), n).shape[0]),
                   "engine_snr": eng["snr"], "engine_peak_lag_s": eng["peak_lag_s"],
                   "engine_velocity_km_s": eng["velocity_km_s"],
                   "egf_peak_lag_s": egf_peak_lag,
                   "egf_implied_U": (dist / egf_peak_lag) if egf_peak_lag else None,
                   "ftan_50s_peak_U": float(rg["U_kms"][i50]),
                   "ftan_50s_prominence": float(rg["prominence"][i50]),
                   "ftan_50s_row_frac_above_half": float((row > 0.5).mean()),
                   "ftan_50s_row_nonzero": int((row > 0).sum()),
                   "max_prominence": float(np.nanmax(rg["prominence"][np.isfinite(
                       rg["prominence"]) & (rg["prominence"] < np.inf)]))
                   if np.isfinite(rg["prominence"]).any() else float("nan"),
                   "median_prominence": float(np.nanmedian(rg["prominence"]))
                   if np.isfinite(rg["prominence"]).any() else float("nan"),
                   "n_admissible": int(rg["n_admissible"]),
                   "usable_rows": S9F.ridge_usable_rows(
                       rg["U_kms"], rg["prominence"] >= S9F.MIN_PROMINENCE),
                   "seconds": secs}
            rows.append(rec)
            print("[diag] {:>2} h NW {:>6.2f} wins/day {:>2}  coh_num {:>5}  | engine SNR "
                  "{:>8} lag {:>7} v {:>6} | EGF lag {:>7.0f} U {:>5.2f} | FTAN@50s U {:>5.2f} "
                  "prom {:>9.1f} width {:>5.1%} usable {:>2d}".format(
                      h, nw, rec["windows_per_day"], cn,
                      "n/a" if eng["snr"] is None else "{:.1f}".format(eng["snr"]),
                      "n/a" if eng["peak_lag_s"] is None else "{:.0f}".format(eng["peak_lag_s"]),
                      "n/a" if eng["velocity_km_s"] is None else "{:.3f}".format(
                          eng["velocity_km_s"]),
                      egf_peak_lag, rec["egf_implied_U"] or float("nan"),
                      rec["ftan_50s_peak_U"], rec["ftan_50s_prominence"],
                      rec["ftan_50s_row_frac_above_half"], rec["usable_rows"]))
    out = {"preflight": rep, "pair": c, "days": pd_.n_days, "expected_arrival_s": expect,
           "host": E.host_fingerprint(), "rows": rows}
    p = os.path.join(a.out, "windiag_{}.json".format(a.index))
    with open(p, "w") as f:
        json.dump(out, f, indent=2, sort_keys=True, default=str)
    print("[diag] -> {}".format(p))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
