#!/usr/bin/env python
"""STAGE 5's last open question: what grid resolution does the DELIVERED network support?

Stage 7 answered three of Stage 5's four DECISION questions by measurement (pair count,
the 90-day gate, the separation distribution). The fourth is ray-path density on a grid,
and nothing else in the pipeline will produce it. This does.

WHAT IT DOES. Takes every pair that was ever concurrent, draws its great-circle path as
waypoints, bins the waypoints onto an EQUAL-AREA global grid, and per cell measures:

    n          distinct paths crossing the cell
    w          those paths' shared days, summed -- illumination weighted by how much data
               actually backs each path, not by how many lines pass through
    A, kappa   azimuthal spread. For ray orientations theta_k (mod 180 deg, a ray has no
               direction) with weights w_k, let R = |sum w_k e^{2 i theta_k}| / sum w_k.
               The ray-orientation tensor's eigenvalues are (1 +/- R)/2, so

                   kappa = lambda_max/lambda_min = (1+R)/(1-R)        A = 1 - R = 2/(1+kappa)

               A = 1 is perfectly isotropic illumination, A = 0 is every ray parallel.
               This reproduces Stage 5's SETUP exactly: its "A >= 0.6 (kappa <= 2.33)"
               are the SAME condition under these definitions, which is how the two
               numbers it quotes were checked rather than assumed.
    gap        largest angular gap in the azimuth distribution, over 0-180 deg
    fresnel    sqrt(lambda * Delta)/2, the first-Fresnel-zone half-width at the path
               midpoint, for the reference wavelength. This is the PHYSICAL resolution
               floor: a cell finer than the Fresnel width of the paths lighting it is not
               resolved however many paths cross it.

    resolved   n >= 10  AND  A >= 0.6  AND  gap <= 60 deg       (Stage 5 SETUP)

THE GRID IS SWEPT, NOT ASSUMED. Stage 5's SETUP fixes 3000 cells (412 km). But "what
resolution does the data support" is answered by the finest grid that still resolves, so
the same paths are binned onto a LADDER of grids and the resolved fraction is read off it.
3000 cells remains the reference point so the numbers stay comparable to the PI reference
run.

WAYPOINT SPACING is Stage 5's 25 km, and is SUBSAMPLED per grid so the spacing stays at or
below an eighth of the cell diameter. Finer than that only re-queries the cell a path is
already known to cross; coarser could let a path clip a corner unseen.

Read-only. Opens no HDF5 -- it consumes `pairs_effective.parquet` and `stations.parquet`.

    stage5_raypaths.py --pairs DIR/pairs_effective.parquet --out DIR [--weight COL]
"""
import argparse
import json
import os
import time

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
R_EARTH = 6371.0
STEP_KM = 25.0
LADDER = (750, 1500, 3000, 6000, 12000, 24000)
REF_CELLS = 3000
LAMBDA_KM = 100.0
MIN_PATHS = 10
MIN_A = 0.6
MAX_GAP_DEG = 60.0
AZ_BINS = 36                       # 5 deg over 0-180; the gap test threshold is 60 deg
WAYPOINT_BUDGET = 4_000_000        # bounds the working set regardless of path count


def log(m):
    print("[s5] {}".format(m), flush=True)


def fibonacci_sphere(n):
    """n points of near-equal area on the unit sphere. Deterministic, no RNG."""
    k = np.arange(n, dtype=np.float64) + 0.5
    phi = np.arccos(1.0 - 2.0 * k / n)
    gold = np.pi * (1.0 + 5.0 ** 0.5)
    theta = gold * k
    return np.stack([np.sin(phi) * np.cos(theta),
                     np.sin(phi) * np.sin(theta),
                     np.cos(phi)], axis=1)


def cell_across_km(n):
    """`sqrt(area/n)` -- the "cell across" convention Stage 5's SETUP used (it quotes
    412 km for 3000 cells, which is this and not the cap diameter)."""
    return float(np.sqrt(4.0 * np.pi * R_EARTH ** 2 / n))


def cell_diameter_km(n):
    """Diameter of the equal-area cap holding 1/n of the sphere. Used for the waypoint
    stride, where what matters is the widest a cell can be."""
    return 2.0 * R_EARTH * np.arccos(1.0 - 2.0 / n)


def unit_from_latlon(lat_deg, lon_deg):
    la, lo = np.radians(lat_deg), np.radians(lon_deg)
    return np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], axis=1)


def local_azimuth(p, b):
    """Azimuth at point p toward point b, in radians, from unit vectors."""
    plat = np.arcsin(np.clip(p[:, 2], -1, 1))
    plon = np.arctan2(p[:, 1], p[:, 0])
    blat = np.arcsin(np.clip(b[:, 2], -1, 1))
    blon = np.arctan2(b[:, 1], b[:, 0])
    dl = blon - plon
    y = np.sin(dl) * np.cos(blat)
    x = np.cos(plat) * np.sin(blat) - np.sin(plat) * np.cos(blat) * np.cos(dl)
    return np.arctan2(y, x)


def max_gap_deg(counts):
    """Largest cyclic gap, in degrees over a 0-180 circle, between occupied azimuth bins."""
    occ = np.flatnonzero(counts > 0)
    if occ.size == 0:
        return 180.0
    if occ.size == 1:
        return 180.0
    width = 180.0 / counts.size
    centres = (occ + 0.5) * width
    d = np.diff(centres)
    wrap = (centres[0] + 180.0) - centres[-1]
    return float(max(d.max(), wrap))


def accumulate(A, Bv, w, grids, trees):
    """One pass over all paths, binning into every grid on the ladder.

    A, Bv  unit vectors of the two stations        w  per-path weight
    Returns per grid: paths-per-cell, weight-per-cell, azimuth histogram per cell.
    """
    npair = A.shape[0]
    dot = np.clip((A * Bv).sum(axis=1), -1.0, 1.0)
    ang = np.arccos(dot)
    dist = R_EARTH * ang
    # An exactly antipodal pair has no unique great circle. Nudge rather than drop, so the
    # path count stays equal to the pair count and nothing vanishes silently.
    ang = np.minimum(ang, np.pi - 1e-7)
    sin_ang = np.sin(ang)

    nwp = np.maximum(2, np.ceil(dist / STEP_KM).astype(np.int64) + 1)

    acc = {}
    for g, pts in grids.items():
        acc[g] = {"n": np.zeros(len(pts), np.int64),
                  "w": np.zeros(len(pts), np.float64),
                  "az": np.zeros((len(pts), AZ_BINS), np.int32),
                  "azw": np.zeros((len(pts), AZ_BINS), np.float64),
                  "fmin": np.full(len(pts), np.inf),
                  "fsum": np.zeros(len(pts), np.float64)}
    strides = {g: max(1, int(np.floor(cell_across_km(g) / 6.0 / STEP_KM)))
               for g in grids}
    log("waypoint strides per grid: {}".format(
        {g: strides[g] for g in sorted(strides)}))

    fres = np.sqrt(LAMBDA_KM * dist) / 2.0

    lo = 0
    t0 = time.time()
    while lo < npair:
        hi = lo
        tot = 0
        while hi < npair and (tot + nwp[hi]) <= WAYPOINT_BUDGET:
            tot += int(nwp[hi])
            hi += 1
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
        bv = np.repeat(Bv[lo:hi], cnt, axis=0)
        P = (np.sin((1.0 - f) * an)[:, None] * av
             + np.sin(f * an)[:, None] * bv) / sa[:, None]
        P /= np.linalg.norm(P, axis=1)[:, None]
        az = local_azimuth(P, bv)
        azb = np.minimum((np.degrees(az) % 180.0) / (180.0 / AZ_BINS),
                         AZ_BINS - 1e-9).astype(np.int32)

        for g, tree in trees.items():
            s = strides[g]
            sel = np.ones(total, bool) if s == 1 else ((k % s) == 0) | (k == np.repeat(
                cnt - 1, cnt))
            Ps, pids, azbs = P[sel], pid[sel], azb[sel]
            _, cell = tree.query(Ps, k=1, workers=-1)
            key = pids * (len(grids[g]) + 1) + cell
            uk, first = np.unique(key, return_index=True)
            ucell = (uk % (len(grids[g]) + 1)).astype(np.int64)
            upid = (uk // (len(grids[g]) + 1)).astype(np.int64)
            uaz = azbs[first].astype(np.int64)
            uw = w[upid]
            a = acc[g]
            np.add.at(a["n"], ucell, 1)
            np.add.at(a["w"], ucell, uw)
            np.add.at(a["az"], (ucell, uaz), 1)
            np.add.at(a["azw"], (ucell, uaz), uw)
            np.minimum.at(a["fmin"], ucell, fres[upid])
            np.add.at(a["fsum"], ucell, fres[upid])
        log("  paths {:,}-{:,} of {:,}  ({:.0f}s)".format(lo, hi, npair, time.time() - t0))
        lo = hi
    return acc, dist, fres


def cell_table(pts, a):
    n = a["n"]
    centres = (np.arange(AZ_BINS) + 0.5) * (180.0 / AZ_BINS)
    two = np.radians(2.0 * centres)
    wsum = a["azw"].sum(axis=1)
    c = (a["azw"] * np.cos(two)).sum(axis=1)
    s = (a["azw"] * np.sin(two)).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        R = np.where(wsum > 0, np.sqrt(c * c + s * s) / np.maximum(wsum, 1e-30), 1.0)
    R = np.clip(R, 0.0, 1.0)
    A = 1.0 - R
    kappa = np.where(A > 0, (2.0 - A) / np.maximum(A, 1e-12), np.inf)
    gap = np.array([max_gap_deg(a["az"][i]) for i in range(len(pts))])
    lat = np.degrees(np.arcsin(np.clip(pts[:, 2], -1, 1)))
    lon = np.degrees(np.arctan2(pts[:, 1], pts[:, 0]))
    fmin = np.where(np.isfinite(a["fmin"]), a["fmin"], np.nan)
    fmean = np.where(n > 0, a["fsum"] / np.maximum(n, 1), np.nan)
    resolved = (n >= MIN_PATHS) & (A >= MIN_A) & (gap <= MAX_GAP_DEG)
    return pd.DataFrame({"cell": np.arange(len(pts)), "lat": lat, "lon": lon,
                         "n_paths": n, "w_shared_days": a["w"], "A": A, "kappa": kappa,
                         "max_gap_deg": gap, "fresnel_min_km": fmin,
                         "fresnel_mean_km": fmean, "resolved": resolved})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--weight", default="shared_days_effective",
                    help="column used as each path's illumination weight")
    ap.add_argument("--floor-col", default="shared_days_Z")
    ap.add_argument("--floors", default="1,7,90",
                    help="shared-day floors to report the ladder for")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()

    st = pd.read_parquet(os.path.join(S6, "stations.parquet"),
                         columns=["station", "latitude", "longitude",
                                  "present_in_corpus", "has_vertical"])
    st = st[st.present_in_corpus & st.has_vertical].set_index("station")
    pr = pd.read_parquet(a.pairs)
    log("pairs {:,}, stations {:,}".format(len(pr), len(st)))

    A = unit_from_latlon(st.loc[pr.sta_a, "latitude"].values,
                         st.loc[pr.sta_a, "longitude"].values)
    Bv = unit_from_latlon(st.loc[pr.sta_b, "latitude"].values,
                          st.loc[pr.sta_b, "longitude"].values)

    grids = {g: fibonacci_sphere(g) for g in LADDER}
    trees = {g: cKDTree(grids[g]) for g in LADDER}
    log("grid ladder (cells -> cell across km): {}".format(
        {g: round(cell_across_km(g), 1) for g in LADDER}))

    res = {"built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "weight_column": a.weight, "lambda_km": LAMBDA_KM, "step_km": STEP_KM,
           "resolved_criterion": {"min_paths": MIN_PATHS, "min_A": MIN_A,
                                  "max_gap_deg": MAX_GAP_DEG},
           "n_pairs_total": int(len(pr)), "ladder": {}}

    for floor in [int(x) for x in a.floors.split(",")]:
        m = (pr[a.floor_col].values >= floor)
        log("=== floor {} on {}: {:,} paths ===".format(floor, a.floor_col, int(m.sum())))
        w = pr[a.weight].values.astype(np.float64)[m]
        acc, dist, fres = accumulate(A[m], Bv[m], w, grids, trees)
        for g in LADDER:
            tb = cell_table(grids[g], acc[g])
            lit = tb[tb.n_paths > 0]
            key = "floor{}_cells{}".format(floor, g)
            res["ladder"][key] = {
                "floor": floor, "cells": g,
                "cell_across_km": round(cell_across_km(g), 1),
                "cell_cap_diameter_km": round(cell_diameter_km(g), 1),
                "paths": int(m.sum()),
                "cells_lit": int(len(lit)),
                "cells_lit_pct": round(100.0 * len(lit) / g, 2),
                "cells_resolved": int(tb.resolved.sum()),
                "cells_resolved_pct_all": round(100.0 * tb.resolved.sum() / g, 2),
                "cells_resolved_pct_lit": round(
                    100.0 * tb.resolved.sum() / max(len(lit), 1), 2),
                "median_paths_per_lit_cell": float(np.median(lit.n_paths))
                if len(lit) else 0.0,
                "median_A_lit": float(np.median(lit.A)) if len(lit) else 0.0,
                "median_gap_lit": float(np.median(lit.max_gap_deg)) if len(lit) else 180.0,
                "median_fresnel_min_km": float(np.nanmedian(lit.fresnel_min_km))
                if len(lit) else float("nan"),
            }
            if g == REF_CELLS:
                tb.to_parquet(os.path.join(
                    a.out, "cells_floor{}_n{}.parquet".format(floor, g)), index=False)
        res["path_length_km"] = {
            "median": float(np.median(dist)), "p10": float(np.percentile(dist, 10)),
            "p90": float(np.percentile(dist, 90))}
        res["fresnel_half_width_km"] = {
            "median": float(np.median(fres)), "p10": float(np.percentile(fres, 10)),
            "p90": float(np.percentile(fres, 90))}

    res["elapsed_s"] = round(time.time() - t0, 1)
    with open(os.path.join(a.out, "raypath_resolution.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True)
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
