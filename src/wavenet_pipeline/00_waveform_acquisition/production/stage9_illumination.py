#!/usr/bin/env python
"""R25 -- WHICH CELLS DEPEND ON LONG PATHS, PER PERIOD BAND. The illumination table.

THE QUESTION THIS ANSWERS, AND THE ONE IT REPLACES. Stage 5 asked "is every cell lit" and
answered yes -- 3,000 of 3,000 on a 412 km grid, minimum 710 paths. That answer was computed
at ONE reference wavelength (100 km, T ~ 25 s) by paths of 9,463 km median length, and
PERIOD WAS NEVER A VARIABLE IN IT. R24 then measured, reference-free and null-tested, that a
long path carries nothing short: the detection period rises from ~10 s at 826 km to ~23 s at
17,462 km (Spearman +0.897). So "every cell is lit" is a long-period statement, and at 5-20 s
the oceans, Antarctica, South Asia and most of South America are as dark for us as they are
for everyone else.

The question that replaces it (PI, 2026-12-20: *"long-distance is hard to interpret for
obvious reasons, and so should only be interpreted when it adds value to global
illumination"*):

    Which cells go dark, or lose azimuthal coverage, if every path beyond X km is dropped --
    evaluated PER PERIOD BAND, with each path gated by the MEASURED T_detect(r)?

A cell that still resolves without long paths never needs a long-distance interpretation. A
cell that lights up only when long paths are included is exactly where the interpretive
difficulty is worth accepting. **That set is the honest scope for long-distance measurement,
and gating AkiEstimate to it is the single largest cost lever in the project** -- ungated it
is ~282,000 CPU-h per component, about 24x the entire correlation programme.

*** IT IS NEVER A BUILD FILTER. *** The output is per-cell and per-pair COLUMNS. Every floor
in this pipeline is a query filter and `dist_km` is a parameter selector, never a scheduling
key; Stage 11 correlates everything regardless, because correlation is cheap and is the only
step expensive to redo.

HOW IT IS CHEAP ENOUGH TO SWEEP. The cuts are NESTED, so the great-circle binning is done
ONCE and every (band, cut) pair is then a filter over the result. A path crosses ~23 cells of
a 412 km grid, so the whole corpus is ~6.5M (path, cell, azimuth) crossings -- tens of MB.
Stage 5 re-walked every path for every floor; this walks them once and queries 36 times.
`crossings.parquet` is therefore the artifact, and the table is a view of it: a later change
of band ladder, cut ladder or resolved-criterion is a re-read, not a recomputation. Stage 9
learned that the hard way when a broken objective had to be re-thresholded from 2,260 stored
units rather than recomputed.

    stage9_illumination.py crossings --out DIR          # the one expensive pass
    stage9_illumination.py table     --out DIR          # the (band x cut) sweep, from it
    stage9_illumination.py maps      --out DIR          # per-cell PNGs
    stage9_illumination.py tdetect   --out DIR          # fit T_detect(r) from R24's scores
"""
import argparse
import glob
import json
import os
import sys
import time

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
RUN_INDEX = os.environ.get(
    "WAVENET_STAGE7_INDEX",
    "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current")
ANCHOR = os.environ.get(
    "WAVENET_STAGE9_ANCHOR",
    "/scratch/tolugboj_lab/wavenet_ncf/run/stage9/anchor_all")

R_EARTH = 6371.0
STEP_KM = 25.0
CELLS = 3000                       # Stage 5's reference grid: 412 km across
AZ_BINS = 36                       # 5 deg over 0-180
MIN_PATHS, MIN_A, MAX_GAP_DEG = 10, 0.6, 60.0      # Stage 5's `resolved`, unchanged

# The period bands. Deliberately NOT 40-80 s: that is a benchmark band for comparing
# ambient-noise quality against an earthquake-derived model, not a protocol limit (PI,
# 2026-12-20), and R25's whole point is that the answer is band-dependent.
BANDS = [(5.0, 10.0), (10.0, 20.0), (20.0, 40.0), (40.0, 80.0),
         (80.0, 150.0), (150.0, 200.0)]
# The maximum-separation ladder. The last entry is the corpus maximum, i.e. "no cut".
CUTS_KM = [1000, 2000, 3000, 4000, 6000, 9000, 12000, 16000, 20100]
# R24's own band, needed to invert its crossing counts for a detection frequency.
R24_BAND_S = (10.0, 200.0)


def log(m):
    print("[r25] {}".format(m), flush=True)


def fibonacci_sphere(n):
    """n points of near-equal area on the unit sphere. Deterministic, no RNG.
    Same construction as stage5_raypaths, so cell indices are COMPARABLE between the two."""
    i = np.arange(n, dtype=np.float64) + 0.5
    phi = np.arccos(1.0 - 2.0 * i / n)
    theta = np.pi * (1.0 + 5.0 ** 0.5) * i
    return np.stack([np.cos(theta) * np.sin(phi),
                     np.sin(theta) * np.sin(phi),
                     np.cos(phi)], axis=1)


def cell_across_km(n):
    return float(np.sqrt(4.0 * np.pi * R_EARTH ** 2 / n))


def cell_diameter_km(n):
    cos_a = 1.0 - 2.0 / n
    return float(2.0 * R_EARTH * np.arccos(np.clip(cos_a, -1, 1)))


def unit_from_latlon(lat_deg, lon_deg):
    la, lo = np.radians(lat_deg), np.radians(lon_deg)
    return np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], axis=1)


def local_azimuth(p, b):
    plat = np.arcsin(np.clip(p[:, 2], -1, 1))
    plon = np.arctan2(p[:, 1], p[:, 0])
    blat = np.arcsin(np.clip(b[:, 2], -1, 1))
    blon = np.arctan2(b[:, 1], b[:, 0])
    dl = blon - plon
    y = np.sin(dl) * np.cos(blat)
    x = np.cos(plat) * np.sin(blat) - np.sin(plat) * np.cos(blat) * np.cos(dl)
    return np.arctan2(y, x)


def max_gap_deg_matrix(counts):
    """Largest cyclic gap per row, over 0-180 deg. Vectorised: `cell_table`'s per-cell
    Python loop is 3,000 iterations per (band, cut) and there are 54 of those."""
    n_cell, nb = counts.shape
    width = 180.0 / nb
    out = np.full(n_cell, 180.0)
    occ_any = counts > 0
    k = occ_any.sum(axis=1)
    multi = np.flatnonzero(k > 1)
    for i in multi:                       # only cells with >=2 occupied bins
        c = (np.flatnonzero(occ_any[i]) + 0.5) * width
        d = np.diff(c)
        out[i] = max(d.max() if d.size else 0.0, (c[0] + 180.0) - c[-1])
    return out


# ------------------------------------------------------------------------------------
# T_detect(r) -- R24's measurement, re-derived here rather than copied as three brackets
# ------------------------------------------------------------------------------------

def _reference(model="continental"):
    """Stage 9's own reference layer, imported rather than re-tabulated.

    R25 must not carry a dispersion curve of its own: the whole inversion below is in the
    units of the quantity it inverts, and that quantity (R24's crossing count) was computed
    against THIS reference. A second table that drifted from it would produce a T_detect
    that is a property of the drift."""
    import stage9_reference as s9r
    refs = s9r.load_references()
    if model not in refs:
        raise SystemExit("stage9_reference has no model {!r}; it has {}".format(
            model, sorted(refs)))
    return refs[model]


def n_pred(r_km, f_lo, f_hi, c_of_T):
    """R24's geometric Bessel count: `N = 2r (f_hi/c_hi - f_lo/c_lo)`.

    Zero crossings of `J_0(2 pi f r / c(f))` are equally spaced in the argument, so the
    number between two frequencies is the argument's span over pi -- which is this, and it
    carries `r` explicitly. That is WHY the statistic survives its null: a phase-scrambled
    coherency gives a count flat at 4,094 +/- 49 across a 21x distance range, because noise
    cannot know `r`."""
    c_lo = float(np.atleast_1d(c_of_T(np.array([1.0 / f_lo])))[0])
    c_hi = float(np.atleast_1d(c_of_T(np.array([1.0 / f_hi])))[0])
    return 2.0 * r_km * (f_hi / c_hi - f_lo / c_lo)


def fit_tdetect(out_dir):
    """Invert R24's OBSERVED crossing counts for the detection period, per pair, then fit.

    The shortfall is itself the measurement: a long path delivers FEWER crossings than the
    geometry predicts over 10-200 s, because the short-period end of its band has stopped
    being coherent. Solving `N(f*) = N_obs` for the band's low... no: for its HIGH-frequency
    edge gives the shortest period the path still detects."""
    ref = _reference()
    c_of_T = ref.c_of_T
    rows = []
    for f in sorted(glob.glob(os.path.join(ANCHOR, "score_[0-9]*.json"))):
        if "null" in os.path.basename(f):
            continue
        d = json.load(open(f))
        band = tuple(d.get("band_s", R24_BAND_S))
        for s in d["summary"]:
            dens = s.get("density") or {}
            if not dens.get("n_obs"):
                continue
            rows.append(dict(pair=s["pair"], dist_km=float(s["dist_km"]),
                             n_obs=float(dens["n_obs"]), n_pred=float(dens["n_pred"]),
                             ratio=float(dens["ratio"]), band_lo=band[0], band_hi=band[1]))
    if not rows:
        raise SystemExit("no R24 scores under {} -- T_detect cannot be measured and this "
                         "script will not substitute a guess".format(ANCHOR))
    df = pd.DataFrame(rows)
    f_lo = 1.0 / df.band_hi.values          # band is (T_short, T_long) in SECONDS
    f_hi = 1.0 / df.band_lo.values
    # Solve N_obs = 2r (f*/c(f*) - f_lo/c_lo) for f*, by bisection on period.
    T = np.geomspace(2.0, 400.0, 4000)
    c = np.asarray(c_of_T(T), float)
    ok = np.isfinite(c) & (c > 0)
    T, c = T[ok], c[ok]
    k = (1.0 / T) / c                        # f/c, monotone decreasing in T
    tdet = np.full(len(df), np.nan)
    for i in range(len(df)):
        c_lo = float(np.interp(1.0 / f_lo[i], T, c))
        target = df.n_obs.values[i] / (2.0 * df.dist_km.values[i]) + f_lo[i] / c_lo
        # k is decreasing in T; find the T whose k matches `target`
        j = np.argsort(k)
        tdet[i] = float(np.interp(target, k[j], T[j]))
    df["T_detect_s"] = tdet
    df["T_band_short_s"] = 1.0 / f_hi
    # The fit. Linear in log r, which is the simplest form the data supports; the residual
    # scatter is reported because R25's gate is only as good as it.
    m = np.isfinite(df.T_detect_s) & (df.T_detect_s > 0)
    b, a = np.polyfit(np.log(df.dist_km.values[m]), np.log(df.T_detect_s.values[m]), 1)
    pred = np.exp(a + b * np.log(df.dist_km.values[m]))
    resid = np.log(df.T_detect_s.values[m]) - np.log(pred)
    rho = pd.Series(df.dist_km.values[m]).corr(
        pd.Series(df.T_detect_s.values[m]), method="spearman")
    fit = {"form": "T_detect_s = exp(a) * r_km**b",
           "a": float(a), "b": float(b),
           "T_at_1000km": float(np.exp(a + b * np.log(1000.0))),
           "T_at_9509km": float(np.exp(a + b * np.log(9509.0))),
           "T_at_20000km": float(np.exp(a + b * np.log(20000.0))),
           "resid_log_rms": float(np.sqrt((resid ** 2).mean())),
           "resid_factor_1sigma": float(np.exp(np.sqrt((resid ** 2).mean()))),
           "spearman_dist_vs_Tdetect": float(rho),
           "n_pairs": int(m.sum()),
           "r24_band_s": [float(df.band_lo.iloc[0]), float(df.band_hi.iloc[0])],
           "CAVEAT": "measured on 20 pairs. Recompute from real per-pair detection once "
                     "Stage 11 output exists; this fit is the best available gate, not a "
                     "settled law."}
    os.makedirs(out_dir, exist_ok=True)
    df.sort_values("dist_km").to_csv(os.path.join(out_dir, "tdetect_pairs.csv"), index=False)
    with open(os.path.join(out_dir, "tdetect_fit.json"), "w") as fh:
        json.dump(fit, fh, indent=2, sort_keys=True)
    log("T_detect(r) = {:.4g} * r_km^{:.4f}   [{:.1f} s at 1,000 km, {:.1f} s at 9,509 km, "
        "{:.1f} s at 20,000 km]".format(np.exp(a), b, fit["T_at_1000km"],
                                        fit["T_at_9509km"], fit["T_at_20000km"]))
    log("  1-sigma scatter x{:.2f}; Spearman(dist, T_detect) = {:+.3f}; n = {}".format(
        fit["resid_factor_1sigma"], rho, int(m.sum())))
    return df, fit


# ------------------------------------------------------------------------------------
# the one expensive pass
# ------------------------------------------------------------------------------------

def load_paths():
    st = pd.read_parquet(os.path.join(S6, "stations.parquet"),
                         columns=["station", "latitude", "longitude",
                                  "present_in_corpus", "has_vertical"])
    st = st[st.present_in_corpus & st.has_vertical].set_index("station")
    pr = pd.read_parquet(os.path.join(RUN_INDEX, "pairs.parquet"),
                         columns=["pair_id", "sta_a", "sta_b", "dist_km",
                                  "shared_days_Z", "shared_days_effective", "not_earth"])
    if "not_earth" in pr and int(pr.not_earth.sum()):
        raise SystemExit("the pair table carries off-world pairs; not_earth.py is the "
                         "single definition and says they must not be scheduled")
    A = unit_from_latlon(st.loc[pr.sta_a, "latitude"].values,
                         st.loc[pr.sta_a, "longitude"].values)
    B = unit_from_latlon(st.loc[pr.sta_b, "latitude"].values,
                         st.loc[pr.sta_b, "longitude"].values)
    return pr, A, B


def cmd_crossings(a):
    os.makedirs(a.out, exist_ok=True)
    from preflight import preflight
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    log("preflight: {} passed, {} crossed".format(len(rep["passed"]), len(rep["crossed"])))
    pr, A, B = load_paths()
    log("paths {:,}  stations {:,}".format(len(pr), len(set(pr.sta_a) | set(pr.sta_b))))

    pts = fibonacci_sphere(CELLS)
    tree = cKDTree(pts)
    stride = max(1, int(np.floor(cell_across_km(CELLS) / 6.0 / STEP_KM)))
    log("grid {} cells, {:.1f} km across ({:.1f} km cap diameter); waypoint stride {}"
        .format(CELLS, cell_across_km(CELLS), cell_diameter_km(CELLS), stride))

    dot = np.clip((A * B).sum(axis=1), -1.0, 1.0)
    ang = np.minimum(np.arccos(dot), np.pi - 1e-7)
    dist = R_EARTH * ang
    sin_ang = np.sin(ang)
    nwp = np.maximum(2, np.ceil(dist / STEP_KM).astype(np.int64) + 1)

    out_pid, out_cell, out_az = [], [], []
    budget = 4_000_000
    lo, t0 = 0, time.time()
    while lo < len(pr):
        hi, tot = lo, 0
        while hi < len(pr) and (tot + nwp[hi]) <= budget:
            tot += int(nwp[hi]); hi += 1
        hi = max(hi, lo + 1)
        cnt = nwp[lo:hi]
        total = int(cnt.sum())
        pid = np.repeat(np.arange(lo, hi, dtype=np.int64), cnt)
        start = np.repeat(np.cumsum(cnt) - cnt, cnt)
        k = np.arange(total, dtype=np.int64) - start
        f = k / np.repeat((cnt - 1).astype(np.float64), cnt)
        an = np.repeat(ang[lo:hi], cnt)
        sa = np.repeat(sin_ang[lo:hi], cnt)
        av = np.repeat(A[lo:hi], cnt, axis=0)
        bv = np.repeat(B[lo:hi], cnt, axis=0)
        P = (np.sin((1.0 - f) * an)[:, None] * av
             + np.sin(f * an)[:, None] * bv) / sa[:, None]
        P /= np.linalg.norm(P, axis=1)[:, None]
        az = local_azimuth(P, bv)
        azb = np.minimum((np.degrees(az) % 180.0) / (180.0 / AZ_BINS),
                         AZ_BINS - 1e-9).astype(np.int8)
        sel = np.ones(total, bool) if stride == 1 else \
            ((k % stride) == 0) | (k == np.repeat(cnt - 1, cnt))
        _, cell = tree.query(P[sel], k=1, workers=-1)
        pids, azbs = pid[sel], azb[sel]
        key = pids * (CELLS + 1) + cell
        uk, first = np.unique(key, return_index=True)
        out_pid.append((uk // (CELLS + 1)).astype(np.int32))
        out_cell.append((uk % (CELLS + 1)).astype(np.int16))
        out_az.append(azbs[first])
        log("  paths {:,}-{:,} of {:,}  ({:.0f}s)".format(lo, hi, len(pr), time.time() - t0))
        lo = hi

    cr = pd.DataFrame({"path": np.concatenate(out_pid),
                       "cell": np.concatenate(out_cell),
                       "az_bin": np.concatenate(out_az)})
    cr.to_parquet(os.path.join(a.out, "crossings.parquet"), index=False)
    pr = pr.assign(dist_km=dist)
    pr.to_parquet(os.path.join(a.out, "paths.parquet"), index=False)
    pd.DataFrame({"cell": np.arange(CELLS),
                  "lat": np.degrees(np.arcsin(np.clip(pts[:, 2], -1, 1))),
                  "lon": np.degrees(np.arctan2(pts[:, 1], pts[:, 0]))}
                 ).to_parquet(os.path.join(a.out, "cells.parquet"), index=False)
    man = {"cells": CELLS, "cell_across_km": cell_across_km(CELLS),
           "step_km": STEP_KM, "stride": stride, "az_bins": AZ_BINS,
           "n_paths": int(len(pr)), "n_crossings": int(len(cr)),
           "crossings_per_path_median": float(cr.groupby("path").size().median()),
           "elapsed_s": round(time.time() - t0, 1), "preflight": rep}
    with open(os.path.join(a.out, "crossings.json"), "w") as fh:
        json.dump(man, fh, indent=2, sort_keys=True, default=str)
    log("{:,} crossings over {:,} paths, median {:.0f} cells/path, {:.0f}s".format(
        len(cr), len(pr), man["crossings_per_path_median"], man["elapsed_s"]))
    return 0


# ------------------------------------------------------------------------------------
# the sweep, which is a query over the crossings
# ------------------------------------------------------------------------------------

def resolve_cells(cr, w, n_cell):
    """n, weight, A, gap, resolved per cell for ONE selection of paths."""
    cell = cr["cell"].values.astype(np.int64)
    azb = cr["az_bin"].values.astype(np.int64)
    ww = w[cr["path"].values]
    n = np.bincount(cell, minlength=n_cell)
    wsum = np.bincount(cell, weights=ww, minlength=n_cell)
    counts = np.zeros((n_cell, AZ_BINS), np.int64)
    np.add.at(counts, (cell, azb), 1)
    wcounts = np.zeros((n_cell, AZ_BINS), np.float64)
    np.add.at(wcounts, (cell, azb), ww)
    centres = (np.arange(AZ_BINS) + 0.5) * (180.0 / AZ_BINS)
    two = np.radians(2.0 * centres)
    tot = wcounts.sum(axis=1)
    c = (wcounts * np.cos(two)).sum(axis=1)
    s = (wcounts * np.sin(two)).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        R = np.where(tot > 0, np.sqrt(c * c + s * s) / np.maximum(tot, 1e-30), 1.0)
    Aiso = 1.0 - np.clip(R, 0.0, 1.0)
    gap = max_gap_deg_matrix(counts)
    resolved = (n >= MIN_PATHS) & (Aiso >= MIN_A) & (gap <= MAX_GAP_DEG)
    return n, wsum, Aiso, gap, resolved


def cmd_table(a):
    cr = pd.read_parquet(os.path.join(a.out, "crossings.parquet"))
    pr = pd.read_parquet(os.path.join(a.out, "paths.parquet"))
    cells = pd.read_parquet(os.path.join(a.out, "cells.parquet"))
    fit = json.load(open(os.path.join(a.out, "tdetect_fit.json")))
    dist = pr.dist_km.values
    w = pr[a.weight].values.astype(np.float64)
    # THE GATE: a path carries a band only if it still DETECTS at the band's short edge.
    tdet_raw = np.exp(fit["a"]) * dist ** fit["b"]

    # *** THE FIT IS CLAMPED AT R24's OWN BAND EDGE, AND THIS IS NOT CONSERVATISM. ***
    # R24 measured crossing counts over 10-200 s. Inverting that count for a detection
    # period can return a value BELOW 10 s -- the fit gives 6.1 s at 1,000 km -- but 10 s is
    # where the measurement stopped looking. A path reported as detecting at 6 s would be
    # the extrapolation speaking, not the data, and R25's whole purpose is to replace a
    # single-wavelength extrapolation (Stage 5's) with a measurement.
    #
    # The consequence is a result, not a limitation: NO PATH IN THE CORPUS IS CERTIFIED TO
    # DETECT BELOW 10 s, so a band whose short edge is below 10 s is **UNMEASURED**, not
    # dark. Those are different claims and only one of them is ours to make.
    t_floor = float(fit["r24_band_s"][0])
    tdet = np.maximum(tdet_raw, t_floor)
    log("T_detect {:.1f}-{:.1f} s over {:.0f}-{:.0f} km (raw fit {:.1f}-{:.1f} s, clamped "
        "at R24's band edge {:.0f} s)".format(tdet.min(), tdet.max(), dist.min(),
                                              dist.max(), tdet_raw.min(), tdet_raw.max(),
                                              t_floor))

    n_cell = len(cells)
    rows, percell = [], []
    for (t_lo, t_hi) in BANDS:
        if t_lo < t_floor:
            log("  band {:>5.0f}-{:<5.0f}s  UNMEASURED -- its short edge is below R24's "
                "{:.0f} s band, so no path is certified to detect it. Not reported as "
                "dark; reported as not looked at.".format(t_lo, t_hi, t_floor))
            rows.append(dict(band_lo_s=t_lo, band_hi_s=t_hi, cut_km=-1, n_paths=-1,
                             cells_lit=-1, cells_resolved=-1, cells_resolved_pct=float("nan"),
                             median_paths_per_lit_cell=float("nan")))
            continue
        carries = tdet <= t_lo
        for cut in CUTS_KM:
            m = carries & (dist <= cut)
            if not m.any():
                rows.append(dict(band_lo_s=t_lo, band_hi_s=t_hi, cut_km=cut,
                                 n_paths=0, cells_lit=0, cells_resolved=0,
                                 cells_resolved_pct=0.0, median_paths_per_lit_cell=0.0))
                continue
            keep = np.flatnonzero(m)
            sub = cr[np.isin(cr["path"].values, keep)]
            n, wsum, Aiso, gap, res = resolve_cells(sub, w, n_cell)
            rows.append(dict(band_lo_s=t_lo, band_hi_s=t_hi, cut_km=cut,
                             n_paths=int(m.sum()),
                             cells_lit=int((n > 0).sum()),
                             cells_resolved=int(res.sum()),
                             cells_resolved_pct=round(100.0 * res.sum() / n_cell, 2),
                             median_paths_per_lit_cell=float(np.median(n[n > 0]))
                             if (n > 0).any() else 0.0))
            percell.append(pd.DataFrame({
                "cell": np.arange(n_cell), "band_lo_s": t_lo, "band_hi_s": t_hi,
                "cut_km": cut, "n_paths": n, "w": wsum, "A": Aiso,
                "max_gap_deg": gap, "resolved": res}))
            log("  band {:>5.0f}-{:<5.0f}s  cut {:>6d} km  paths {:>7,}  lit {:>4d}  "
                "resolved {:>4d} ({:5.1f}%)".format(
                    t_lo, t_hi, cut, int(m.sum()), int((n > 0).sum()), int(res.sum()),
                    100.0 * res.sum() / n_cell))
    tab = pd.DataFrame(rows)
    tab.to_csv(os.path.join(a.out, "illumination_table.csv"), index=False)
    pc = pd.concat(percell, ignore_index=True)
    pc.to_parquet(os.path.join(a.out, "cell_band_cut.parquet"), index=False)

    # THE CLASSIFICATION, and it is derived -- X_min is the whole answer and any
    # robust/long-dependent/dark split is a threshold on it, chosen by the reader.
    cls = []
    for (t_lo, t_hi) in BANDS:
        if t_lo < t_floor:
            cls.append(pd.DataFrame({
                "cell": np.arange(n_cell), "lat": cells.lat.values, "lon": cells.lon.values,
                "band_lo_s": t_lo, "band_hi_s": t_hi, "X_min_km": np.nan,
                "class": "unmeasured"}))
            continue
        sub = pc[(pc.band_lo_s == t_lo)]
        xmin = np.full(n_cell, np.inf)
        for cut in sorted(CUTS_KM):
            r = sub[sub.cut_km == cut].sort_values("cell").resolved.values
            xmin = np.where((xmin == np.inf) & r, float(cut), xmin)
        ever = np.isfinite(xmin)
        cls.append(pd.DataFrame({
            "cell": np.arange(n_cell), "lat": cells.lat.values, "lon": cells.lon.values,
            "band_lo_s": t_lo, "band_hi_s": t_hi,
            "X_min_km": xmin,
            "class": np.where(~ever, "dark",
                              np.where(xmin <= a.robust_cut_km, "robust",
                                       "long_dependent"))}))
    cl = pd.concat(cls, ignore_index=True)
    cl.to_parquet(os.path.join(a.out, "cell_class.parquet"), index=False)
    log("")
    log("CLASSIFICATION (robust = resolves with paths <= {:,} km):".format(a.robust_cut_km))
    piv = cl.groupby(["band_lo_s", "band_hi_s", "class"]).size().unstack(fill_value=0)
    for c in ("robust", "long_dependent", "dark", "unmeasured"):
        if c not in piv:
            piv[c] = 0
    piv = piv[["robust", "long_dependent", "dark", "unmeasured"]]
    log("\n" + piv.to_string())
    piv.to_csv(os.path.join(a.out, "cell_class_summary.csv"))
    return 0


def cmd_cost(a):
    """THE REASON R25 EXISTS: how many pairs does a gated AkiEstimate actually run on?

    AkiEstimate ungated is ~282,000 CPU-h per component, about 24x the entire correlation
    programme, so the number of pairs it is pointed at is the single largest cost lever in
    the project. A pair is worth inverting if it ILLUMINATES a cell that will be
    interpreted -- i.e. it crosses at least one cell that is robust or long-dependent in
    the band of interest. A pair whose every cell is dark buys nothing that can be read.

    This is a COLUMN, not a filter: Stage 11 correlates everything regardless, because
    correlation is cheap and is the only step expensive to redo."""
    cr = pd.read_parquet(os.path.join(a.out, "crossings.parquet"))
    cl = pd.read_parquet(os.path.join(a.out, "cell_class.parquet"))
    pr = pd.read_parquet(os.path.join(a.out, "paths.parquet"))
    fit = json.load(open(os.path.join(a.out, "tdetect_fit.json")))
    t_floor = float(fit["r24_band_s"][0])
    dist = pr.dist_km.values
    tdet = np.maximum(np.exp(fit["a"]) * dist ** fit["b"], t_floor)
    w = pr[a.weight].values.astype(np.float64)
    n_pairs = len(pr)
    rows = []
    flags = {}
    for (t_lo, t_hi) in BANDS:
        s = cl[cl.band_lo_s == t_lo]
        if (s["class"] == "unmeasured").all():
            continue
        carries = tdet <= t_lo
        for keep_cls, label in ((("robust", "long_dependent"), "interpretable"),
                                (("robust",), "robust_only")):
            good = set(s.cell[s["class"].isin(keep_cls)].values.tolist())
            sel = cr[cr["cell"].isin(good)]
            useful = np.zeros(n_pairs, bool)
            useful[np.unique(sel["path"].values)] = True
            useful &= carries
            rows.append(dict(band_lo_s=t_lo, band_hi_s=t_hi, target=label,
                             n_cells=len(good), n_pairs=int(useful.sum()),
                             pct_of_corpus=round(100.0 * useful.sum() / n_pairs, 2)))
            if label == "interpretable":
                flags["aki_useful_{:.0f}_{:.0f}s".format(t_lo, t_hi)] = useful
    tab = pd.DataFrame(rows)
    tab.to_csv(os.path.join(a.out, "aki_gating_cost.csv"), index=False)
    out = pd.DataFrame({"pair_id": pr.pair_id.values, "dist_km": dist,
                        "T_detect_s": tdet})
    for k, v in flags.items():
        out[k] = v
    out.to_parquet(os.path.join(a.out, "pair_illumination_flags.parquet"), index=False)
    log("")
    log("AKIESTIMATE GATING -- pairs worth inverting, per band")
    log("  (ungated: {:,} pairs.)".format(n_pairs))
    log("\n" + tab.to_string(index=False))

    # *** AND THE FIRST GATE IS NOT A GATE. *** "does this pair cross an interpretable
    # cell" is true for 92-99.9% of the corpus at 20 s and longer, because a 9,500 km path
    # crosses ~23 cells of a 412 km grid and can hardly miss a resolved one. The selectivity
    # is in the BAND (9.7% at 10-20 s), not in the geometry. Reporting 99.9% as a cost lever
    # would have been reporting the question back as an answer.
    #
    # The quantity that IS a lever is REDUNDANCY. `resolved` needs 10 paths per cell; at
    # 40-80 s the median lit cell has 2,209. So the corpus is ~220x over-determined, and the
    # real question is how many pairs are needed to keep every resolvable cell resolved.
    # Measured here by a per-cell quota: rank each cell's paths by illumination weight, keep
    # the top K, and count the union. No claim that the quota is optimal -- a set cover
    # would do better -- but it is a measured UPPER bound on the pairs a gated AkiEstimate
    # must run, which is what the budget needs.
    rows2 = []
    for (t_lo, t_hi) in BANDS:
        sc = cl[cl.band_lo_s == t_lo]
        if (sc["class"] == "unmeasured").all():
            continue
        good = set(sc.cell[sc["class"].isin(("robust", "long_dependent"))].values.tolist())
        carries = tdet <= t_lo
        sel = cr[cr["cell"].isin(good) & np.isin(cr["path"].values,
                                                 np.flatnonzero(carries))].copy()
        sel["w"] = w[sel["path"].values]
        sel = sel.sort_values(["cell", "w"], ascending=[True, False])
        rank = sel.groupby("cell").cumcount()
        for K in (10, 20, 50, 100, 200, 500, 1000):
            keep = np.unique(sel["path"].values[rank.values < K])
            # check the quota still RESOLVES, rather than assuming it does
            sub = sel[np.isin(sel["path"].values, keep)]
            n, _, Aiso, gap, res = resolve_cells(sub, w, int(cl.cell.max()) + 1)
            still = int(sum(res[c] for c in good))
            rows2.append(dict(band_lo_s=t_lo, band_hi_s=t_hi, per_cell_quota=K,
                              n_pairs=int(keep.size),
                              pct_of_corpus=round(100.0 * keep.size / n_pairs, 2),
                              cells_target=len(good), cells_still_resolved=still,
                              pct_target_kept=round(100.0 * still / max(len(good), 1), 1)))
    q = pd.DataFrame(rows2)
    q.to_csv(os.path.join(a.out, "aki_gating_quota.csv"), index=False)
    log("")
    log("REDUNDANCY -- pairs needed to keep the interpretable cells resolved")
    log("\n" + q.to_string(index=False))
    return 0


# ---------------------------------------------------------------------------
# Maps.
#
# TWO choices here are substantive, not cosmetic.
#
# 1. EQUAL-AREA PROJECTION (Mollweide), because the grid is equal-area -- 3,000
#    fibonacci cells, 412.3 km across.  The whole claim these panels make is
#    "this fraction of the Earth depends on long paths", and an equirectangular
#    panel stretches polar cells ~10x in longitude, so the Southern Ocean reads
#    several times its true share.  The projection was distorting the RESULT,
#    not only its presentation.  Robinson is prettier and is NOT equal-area.
#
# 2. NEAREST-NEIGHBOUR RASTER, not scatter markers.  Mollweide preserves area
#    but shears badly toward the limb, so a constant axis-aligned square marker
#    leaves moire gaps there however it is sized -- white stripes that read as
#    missing data and are not.  Each cell's value is instead painted onto a
#    0.4-degree lat/lon raster by nearest cell centre (great-circle, via unit
#    vectors) and warped by cartopy.  That is a faithful picture of a Voronoi
#    tessellation of the fibonacci points, which is what the grid actually is.
#
# Coastlines are drawn OVER the field (it is opaque), Natural Earth 110m --
# finer detail would imply a precision a 412 km cell does not have.
# ---------------------------------------------------------------------------

CLASS_CODE = {"robust": 0, "long_dependent": 1, "dark": 2, "unmeasured": 3}
CLASS_HEX = ["#1b7837", "#f0a202", "#3f3f3f", "#cfcfcf"]
CLASS_LABEL = ["robust (resolves without long paths)",
               "long-dependent (resolves ONLY with them)",
               "dark (never resolves, at any cut)",
               "unmeasured (band below R24's 10 s edge)"]
RASTER_STEP_DEG = 0.4
PANEL_W_IN = 7.4          # one Mollweide panel, two per row
TOP_IN = 1.15             # reserved for the suptitle
BOT_IN = 0.60             # reserved for the legend / colorbar


def _layout(nrow, top_in=TOP_IN, bot_in=BOT_IN, title_in=0.42):
    """Figure size + margins for an nrow x 2 grid of 2:1 Mollweide panels.

    GeoAxes do not support tight_layout (matplotlib warns and the result is
    wrong), and the aspect is fixed at 2:1, so the figure is sized to the map
    rather than the map squeezed into the figure.  Without this the panels sat
    in a band of white half the figure's height.
    """
    panel_h = PANEL_W_IN / 2.0 + title_in
    w = 2 * PANEL_W_IN
    h = nrow * panel_h + top_in + bot_in
    return (w, h), dict(left=0.012, right=0.988, top=1.0 - top_in / h,
                        bottom=bot_in / h, wspace=0.02, hspace=0.10)


def _unit(lon, lat):
    la = np.radians(np.asarray(lat, dtype=float))
    lo = np.radians(np.asarray(lon, dtype=float))
    return np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], -1)


def _nn_raster(lon_c, lat_c, vals, step=RASTER_STEP_DEG):
    """Paint per-cell values onto a lat/lon raster by nearest cell centre."""
    from scipy.spatial import cKDTree
    tree = cKDTree(_unit(lon_c, lat_c))
    glon = np.arange(-180.0 + step / 2.0, 180.0, step)
    glat = np.arange(90.0 - step / 2.0, -90.0, -step)
    LO, LA = np.meshgrid(glon, glat)
    _, i = tree.query(_unit(LO.ravel(), LA.ravel()))
    return np.asarray(vals, dtype=float)[i].reshape(LA.shape)


def _cartopy():
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature
    return ccrs, cfeature


def _paint(ax, lon_c, lat_c, vals, pc, **kw):
    img = _nn_raster(lon_c, lat_c, vals)
    return ax.imshow(img, origin="upper", extent=[-180, 180, -90, 90],
                     transform=pc, interpolation="nearest", zorder=2, **kw)


def _frame(ax, ccrs, cfeature, coast="#101010", lw=0.5, grid="#ffffff", ga=0.35):
    ax.set_global()
    ax.gridlines(crs=ccrs.PlateCarree(), draw_labels=False,
                 xlocs=range(-180, 181, 30), ylocs=range(-60, 61, 30),
                 linewidth=0.3, color=grid, alpha=ga, zorder=5)
    ax.add_feature(cfeature.COASTLINE, linewidth=lw, edgecolor=coast, zorder=6)
    try:
        ax.spines["geo"].set_edgecolor("#444444")
    except Exception:
        pass


def _stations():
    try:
        st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
        # present_in_corpus is a statement about the FILESYSTEM and stays true
        # for the three retired Apollo stations.  Their stored coordinates are
        # SELENOGRAPHIC: XA.S12 and XA.S14 plot in the South Atlantic, XA.S16
        # over Angola.  Dropping them here is what makes 1,497 -> 1,494, the
        # pair population every other number in this project quotes.
        m = st.present_in_corpus & st.has_vertical
        if "not_earth" in st.columns:
            m &= ~st.not_earth.astype(bool)
        return st.loc[m, ["station", "latitude", "longitude"]]
    except Exception:
        return None


def _draw_stations(ax, st, pc):
    """One small crisp dot per station.

    An earlier version drew a white halo under each dot for contrast.  The halo
    was wider than the dot, and over the dense continental networks -- which is
    exactly where the robust cells are -- it painted out the field being judged.
    The stations are a geographic anchor, not the measurement; they lose the
    contrast argument to the data.
    """
    if st is None:
        return
    ax.scatter(st.longitude.values, st.latitude.values, c="#c2111b", s=1.6,
               marker=".", linewidths=0, alpha=0.85, transform=pc, zorder=8)


def cmd_maps(a):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap, BoundaryNorm
    ccrs, cfeature = _cartopy()
    proj = ccrs.Mollweide(central_longitude=a.central_lon)
    pc = ccrs.PlateCarree()

    cl = pd.read_parquet(os.path.join(a.out, "cell_class.parquet"))
    st = _stations()
    cmap = ListedColormap(CLASS_HEX)
    norm = BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], cmap.N)
    nrow = (len(BANDS) + 1) // 2
    size, marg = _layout(nrow)

    # ---- FIGURE 1: the classification, one panel per band -------------------
    fig = plt.figure(figsize=size)
    for i, (t_lo, t_hi) in enumerate(BANDS):
        ax = fig.add_subplot(nrow, 2, i + 1, projection=proj)
        s = cl[cl.band_lo_s == t_lo]
        v = s["class"].map(CLASS_CODE).values
        _paint(ax, s.lon.values, s.lat.values, v, pc, cmap=cmap, norm=norm)
        _draw_stations(ax, st, pc)
        _frame(ax, ccrs, cfeature)
        n = [int((v == k).sum()) for k in range(4)]
        ax.set_title("{:.0f}-{:.0f} s     {}".format(
            t_lo, t_hi,
            "UNMEASURED -- band is below R24's 10 s edge" if n[3] else
            "robust {}   |   long-dependent {}   |   dark {}".format(n[0], n[1], n[2])),
            fontsize=11)
    h = [plt.Line2D([], [], marker="s", linestyle="", color=c, markersize=10,
                    label=l) for c, l in zip(CLASS_HEX, CLASS_LABEL)]
    # The count is COMPUTED, never written in.  An earlier legend carried a
    # hardcoded "1,493", which is a claim about the index that the figure was
    # in no position to make -- and it did not match any index on disk.
    h.append(plt.Line2D([], [], marker=".", linestyle="", color="#b2182b",
                        markersize=10,
                        label="station ({:,} with a vertical day)".format(
                            0 if st is None else len(st))))
    fig.legend(handles=h, loc="lower center", ncol=3, frameon=False, fontsize=10)
    fig.suptitle("R25 illumination -- which cells depend on long paths, per period band\n"
                 "robust = resolves using paths <= {:,.0f} km only;  each path gated by "
                 "the measured T_detect(r)\nMollweide (equal-area, matching the "
                 "412 km / 3,000-cell equal-area grid)".format(a.robust_cut_km),
                 fontsize=12.5)
    fig.subplots_adjust(**marg)
    p = os.path.join(a.out, "illumination_classes.png")
    fig.savefig(p, dpi=170, facecolor="white")
    plt.close(fig)
    log("  -> {}".format(p))

    # ---- FIGURE 2: X_min, the continuous quantity the classes threshold -----
    vcmap = plt.get_cmap("viridis").copy()
    vcmap.set_bad("#3f3f3f")
    size2, marg2 = _layout(nrow, bot_in=1.05)
    fig = plt.figure(figsize=size2)
    axes, sc = [], None
    for i, (t_lo, t_hi) in enumerate(BANDS):
        ax = fig.add_subplot(nrow, 2, i + 1, projection=proj)
        axes.append(ax)
        s = cl[cl.band_lo_s == t_lo]
        x = s.X_min_km.values.astype(float) / 1000.0
        img = _nn_raster(s.lon.values, s.lat.values, x)
        im = ax.imshow(np.ma.masked_invalid(img), origin="upper",
                       extent=[-180, 180, -90, 90], transform=pc,
                       interpolation="nearest", zorder=2, cmap=vcmap,
                       vmin=min(CUTS_KM) / 1000.0, vmax=max(CUTS_KM) / 1000.0)
        if np.isfinite(x).any():
            sc = im
        _frame(ax, ccrs, cfeature, coast="#ffffff", lw=0.5, grid="#ffffff", ga=0.25)
        # Grey means two different things and the panel must say which: in a
        # measured band it is "never resolves", in an unmeasured band it is
        # "no evidence either way".  Reading the second as the first is exactly
        # the error the T_detect clamp exists to prevent.
        unmeas = bool((s["class"] == "unmeasured").all())
        ax.set_title("{:.0f}-{:.0f} s     {}".format(
            t_lo, t_hi,
            "UNMEASURED -- grey is no evidence, not 'never'" if unmeas else
            "shortest cut at which the cell resolves (grey = never)"), fontsize=11)
    if sc is not None:
        cax = fig.add_axes([0.18, 0.055, 0.64, 0.013])
        cb = fig.colorbar(sc, cax=cax, orientation="horizontal")
        cb.set_label("X_min -- shortest max-separation cut that resolves the cell "
                     "(1,000 km)", fontsize=10)
    fig.suptitle("R25: X_min per cell and band -- the continuous quantity the classes "
                 "threshold\na cell is 'long-dependent' precisely when X_min exceeds "
                 "{:,.0f} km".format(a.robust_cut_km), fontsize=12.5)
    fig.subplots_adjust(**marg2)
    p = os.path.join(a.out, "illumination_xmin.png")
    fig.savefig(p, dpi=170, facecolor="white")
    plt.close(fig)
    log("  -> {}".format(p))

    # ---- FIGURE 3: the cut sequence -- the question as the PI asked it ------
    cb_ = pd.read_parquet(os.path.join(a.out, "cell_band_cut.parquet"))
    seq = [c for c in (2000, 4000, 6000, 9000, 12000, 16000) if c in CUTS_KM]
    band_lo, band_hi = a.seq_band
    xy = cl.drop_duplicates("cell")[["cell", "lon", "lat"]]
    cbb = cb_[cb_.band_lo_s == band_lo].merge(xy, on="cell", how="left")
    if cbb.empty:
        log("  cut sequence: band {:.0f}-{:.0f} s has no rows (below the T_detect "
            "floor); skipping figure 3".format(band_lo, band_hi))
        return 0
    nrow3 = (len(seq) + 1) // 2
    size3, marg3 = _layout(nrow3)
    fig = plt.figure(figsize=size3)
    for i, cut in enumerate(seq):
        ax = fig.add_subplot(nrow3, 2, i + 1, projection=proj)
        s = cbb[cbb.cut_km == cut]
        v = np.where(s.resolved.values, 0, 2)
        _paint(ax, s.lon.values, s.lat.values, v, pc, cmap=cmap, norm=norm)
        _draw_stations(ax, st, pc)
        _frame(ax, ccrs, cfeature)
        ax.set_title("paths <= {:,} km       resolved {:,} / {:,} cells  ({:.0f}%)".format(
            int(cut), int(s.resolved.sum()), len(s), 100.0 * s.resolved.mean()),
            fontsize=11)
    h2 = [plt.Line2D([], [], marker="s", linestyle="", color=CLASS_HEX[0],
                     markersize=10, label="resolved at this cut"),
          plt.Line2D([], [], marker="s", linestyle="", color=CLASS_HEX[2],
                     markersize=10, label="NOT resolved at this cut"),
          plt.Line2D([], [], marker=".", linestyle="", color="#b2182b",
                     markersize=10, label="station")]
    fig.legend(handles=h2, loc="lower center", ncol=3, frameon=False, fontsize=10)
    fig.suptitle("R25: what the map LOSES as the maximum path length is cut back, "
                 "{:.0f}-{:.0f} s\nresolved = n>=10 paths AND azimuth-spread A>=0.6 AND "
                 "largest gap <= 60 deg, each path gated by T_detect(r)"
                 .format(band_lo, band_hi), fontsize=12.5)
    fig.subplots_adjust(**marg3)
    p = os.path.join(a.out, "illumination_cutseq.png")
    fig.savefig(p, dpi=170, facecolor="white")
    plt.close(fig)
    log("  -> {}".format(p))
    return 0


def cmd_tdetect(a):
    os.makedirs(a.out, exist_ok=True)
    fit_tdetect(a.out)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("crossings", cmd_crossings), ("table", cmd_table),
                     ("maps", cmd_maps), ("tdetect", cmd_tdetect), ("cost", cmd_cost)):
        p = sub.add_parser(name)
        p.add_argument("--out", required=True)
        p.add_argument("--weight", default="shared_days_effective")
        p.add_argument("--robust-cut-km", type=float, default=4000.0)
        p.add_argument("--central-lon", type=float, default=0.0)
        p.add_argument("--seq-band", type=float, nargs=2,
                       default=(20.0, 40.0))
        p.set_defaults(fn=fn)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
