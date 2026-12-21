"""Stage 13 — the metadata scan.  WHICH new stations would turn the red cells green.

Metadata only: no waveform bytes are fetched here and nothing is downloaded.

It reuses R25's machinery verbatim -- `resolve_cells`, the crossing walker, the
cell grid, `T_detect(r)` -- so the objective it maximises is THE SAME FUNCTION
that drew Figure 4.  A separate reimplementation would be a second definition of
"resolved" and the two would drift.

C1  candidates must be ON LAND.
C2  concurrency with the existing corpus is a PRE-FILTER: a candidate's channel
    epochs must overlap days its would-be neighbours actually hold.  The overlap
    count is also the pair WEIGHT, so C2 binds the objective, not just the gate.
C3  the output is a per-station epoch window, so the fetch can be bounded.
"""
import os, sys, json, argparse
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stage9_illumination as S9          # the single definition of "resolved"

S6   = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
R25  = "/scratch/tolugboj_lab/wavenet_ncf/run/stage9/r25"
R    = 6371.0
EPOCH = np.datetime64("1970-01-01")


def log(m):
    print("[s13] " + m, flush=True)


def tdetect_radius(t_lo, fit, sigma=0.0):
    """Largest r whose T_detect(r) still clears the band's SHORT edge.

    sigma shifts the fit by its own 1-sigma residual factor, which is how the
    20-pair caveat is turned into a measured sensitivity instead of a warning.
    """
    a, b = fit["a"], fit["b"]
    f = fit["resid_factor_1sigma"] ** sigma
    # exp(a)*f * r**b = t_lo
    return float(np.exp((np.log(t_lo) - a - np.log(f)) / b))


def unit(lon, lat):
    la, lo = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    return np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], -1)


def _land_mask():
    """The SAME land definition `stage13_map.py` paints with -- cartopy's LAND
    union -- so the candidate filter, the cell split and the map all agree."""
    import cartopy.feature as cfeature
    from shapely.geometry import Point
    from shapely.ops import unary_union
    from shapely.prepared import prep
    return prep(unary_union(list(cfeature.LAND.geometries()))), Point


# ---------------------------------------------------------------- candidates
def build_candidates(a):
    inv = pd.read_csv(a.inventory, sep="|", comment=None, dtype=str,
                      skiprows=0, engine="python")
    inv.columns = [c.strip().lstrip("#").strip() for c in inv.columns]
    inv = inv.rename(columns={"Network": "net", "Station": "sta",
                              "Latitude": "lat", "Longitude": "lon",
                              "Channel": "cha", "StartTime": "t0", "EndTime": "t1"})
    for c in ("lat", "lon"):
        inv[c] = pd.to_numeric(inv[c], errors="coerce")
    inv["t0"] = pd.to_datetime(inv.t0, errors="coerce")
    inv["t1"] = pd.to_datetime(inv.t1, errors="coerce")
    inv = inv.dropna(subset=["lat", "lon", "t0"])
    inv["t1"] = inv.t1.fillna(pd.Timestamp("2026-12-31"))
    log("inventory rows {:,}".format(len(inv)))

    g = inv.groupby(["net", "sta"]).agg(
        lat=("lat", "median"), lon=("lon", "median"),
        t0=("t0", "min"), t1=("t1", "max"),
        chans=("cha", lambda s: ",".join(sorted(set(s))))).reset_index()
    g["station"] = g.net + "." + g.sta
    log("distinct stations {:,}".format(len(g)))

    # --- already ours -------------------------------------------------------
    st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
    m = st.present_in_corpus & st.has_vertical
    if "not_earth" in st.columns:
        m &= ~st.not_earth.astype(bool)
    corpus = st[m].copy()
    g["in_corpus"] = g.station.isin(set(corpus.station))
    g["in_manifest_tried"] = g.station.isin(set(st.station))
    cand = g[~g.in_manifest_tried].copy()
    log("not already selected or tried: {:,}".format(len(cand)))

    # --- C1: on land --------------------------------------------------------
    land, Point = _land_mask()
    cand["on_land"] = [land.contains(Point(x, y)) for x, y in zip(cand.lon, cand.lat)]
    cand = cand[cand.on_land].copy()
    log("C1 on land: {:,}".format(len(cand)))

    # --- C2: concurrency with days the corpus ACTUALLY holds ----------------
    # The day grid column is `day_index`, not `day`, and a row is only a real
    # day if `admitted` is true -- the table also carries rejected rows with
    # their reason.  Vertical only: these are the days that can form a Z-Z pair.
    sd = pd.read_parquet(os.path.join(S6, "station_days.parquet"),
                         columns=["station", "channel", "slot", "day_index",
                                  "admitted", "day_index_known"])
    sd = sd[sd.admitted.astype(bool) & sd.day_index_known.astype(bool)]
    vert = (sd.slot.astype(str) == "Z") if "slot" in sd.columns else \
           sd.channel.astype(str).str.endswith("Z")
    sd = sd[vert & sd.station.isin(set(corpus.station))]
    idx = {s: i for i, s in enumerate(sorted(corpus.station))}
    nday = int(sd.day_index.max()) + 1
    have = np.zeros((len(idx), nday), bool)
    have[sd.station.map(idx).values.astype(np.int64),
         sd.day_index.values.astype(np.int64)] = True
    log("corpus day bitmap {} x {}  ({:,} station-days)".format(*have.shape, int(have.sum())))
    corpus = corpus.set_index("station").loc[sorted(idx)].reset_index()

    d0 = ((cand.t0.values - EPOCH) / np.timedelta64(1, "D")).astype(np.int64)
    d1 = ((cand.t1.values - EPOCH) / np.timedelta64(1, "D")).astype(np.int64)
    cand["day0"] = np.clip(d0, 0, nday - 1)
    cand["day1"] = np.clip(d1, 0, nday - 1)
    cand = cand[cand.day1 > cand.day0].copy()
    log("with a day window inside the grid: {:,}".format(len(cand)))
    return cand.reset_index(drop=True), corpus, have


# ------------------------------------------------------- baseline reconciliation
def _reconcile(a, res_b, n_cell):
    """Say out loud why this baseline is not the number on Figure 4.

    R25 reports TWO different counts for the same band and they differ by 160
    cells at 10-20 s (415 here, 575 on the map).  Neither is wrong:

      415  cells resolved using EVERY path that carries the band.  That is the
           state of the corpus as it actually stands, and it is what a new
           station has to improve on.  `illumination_table.csv` carries it at
           every cut >= 4,000 km.
      575  cells with a FINITE X_min -- resolved at *some* distance cut.  That
           is the map's `robust` class.

    The 160 in between resolve at a short cut and LOSE it when the long paths
    are added back, and measured on R25's own per-cell table the failing gate
    is A < 0.6 for 160 of 160, with n = 148 paths at the median and no gap
    violation anywhere.  They are not path-starved; the long paths all arrive
    from one azimuth family and drag the weighted isotropy from 0.71 down to
    0.50.  So "resolved" is NOT monotone in path count, and this scan must
    therefore score a candidate by its NET effect -- cells won minus cells
    broken -- not by cells won alone.  That is what `run()` does below.

    The 160 stay IN the target set: a station that fills the missing azimuth
    fixes them, which is precisely the lever Stage 13 pulls.
    """
    path = os.path.join(R25, "illumination_table.csv")
    if not os.path.exists(path):
        return
    tab = pd.read_csv(path)
    row = tab[(tab.band_lo_s == a.band_lo) & (tab.cut_km == tab.cut_km.max())]
    if len(row):
        r25 = int(row.cells_resolved.iloc[0])
        ok = "MATCHES" if r25 == int(res_b.sum()) else "DIFFERS FROM"
        log("  this {} R25's illumination_table.csv at the widest cut ({})"
            .format(ok, r25))
    cp = os.path.join(R25, "cell_class_summary.csv")
    if not os.path.exists(cp):
        return
    cs = pd.read_csv(cp)
    r = cs[cs.band_lo_s == a.band_lo]
    if not len(r):
        return
    rob, lng = int(r.robust.iloc[0]), int(r.long_dependent.iloc[0])
    here = int(res_b.sum())
    log("  Figure 4 for this band: robust {}, long-dependent {}".format(rob, lng))
    # The difference runs BOTH ways and the direction is the whole meaning, so it is
    # computed, not assumed.  At 10-20 s the band gate caps path length below the cut
    # ladder, so robust > here: cells resolve short and LOSE it long.  At 20-40 s long
    # paths are admitted and here > robust by roughly the long-dependent class.
    if rob > here:
        log("    robust is {} MORE than this baseline: cells that resolve at a short "
            "cut and lose it when the long paths return (R-32). They stay in the "
            "target -- azimuth-starved, not path-starved.".format(rob - here))
    elif here > rob:
        log("    this baseline is {} MORE than robust: long paths are admitted in this "
            "band, so it also holds cells robust excludes -- the long-dependent class "
            "({}).".format(here - rob, lng))
    else:
        log("    the two agree for this band.")


# ------------------------------------------------------------------- scan
def cmd_scan(a):
    os.makedirs(a.out, exist_ok=True)
    fit = json.load(open(os.path.join(R25, "tdetect_fit.json")))
    r_max = tdetect_radius(a.band_lo, fit, a.sigma)
    log("band {:.0f}-{:.0f} s, sigma {:+.1f} -> usable path radius {:,.0f} km"
        .format(a.band_lo, a.band_hi, a.sigma, r_max))

    cand, corpus, have = build_candidates(a)
    cells = pd.read_parquet(os.path.join(R25, "cells.parquet"))
    n_cell = len(cells)
    C = unit(cells.lon.values, cells.lat.values)

    # ---- BASELINE: the existing corpus, same gate, same test ---------------
    cr = pd.read_parquet(os.path.join(R25, "crossings.parquet"))
    pa = pd.read_parquet(os.path.join(R25, "paths.parquet"))
    tdet = np.exp(fit["a"]) * (fit["resid_factor_1sigma"] ** a.sigma) \
        * pa.dist_km.values ** fit["b"]
    tdet = np.maximum(tdet, fit["r24_band_s"][0])
    carries = tdet <= a.band_lo
    base = cr[np.isin(cr["path"].values, np.flatnonzero(carries))]
    w0 = pa[a.weight].values.astype(np.float64)
    n_b, _, A_b, gap_b, res_b = S9.resolve_cells(base, w0, n_cell)
    log("baseline resolved {} / {}  (paths carrying the band: {:,})"
        .format(int(res_b.sum()), n_cell, int(carries.sum())))
    _reconcile(a, res_b, n_cell)

    cnt_b = np.zeros((n_cell, S9.AZ_BINS), np.int64)
    np.add.at(cnt_b, (base["cell"].values.astype(np.int64),
                      base["az_bin"].values.astype(np.int64)), 1)
    wcnt_b = np.zeros((n_cell, S9.AZ_BINS), np.float64)
    np.add.at(wcnt_b, (base["cell"].values.astype(np.int64),
                       base["az_bin"].values.astype(np.int64)),
              w0[base["path"].values])

    # ---- candidate paths ---------------------------------------------------
    S = unit(corpus.longitude.values, corpus.latitude.values)
    K = unit(cand.lon.values, cand.lat.values)
    stride = max(1, int(np.floor(S9.cell_across_km(n_cell) / 6.0 / S9.STEP_KM)))
    log("walking candidate paths, stride {}".format(stride))

    per_cand, rows = [], []
    for i in range(len(cand)):
        cosd = np.clip(S @ K[i], -1, 1)
        d = R * np.arccos(cosd)
        nb = np.flatnonzero((d <= r_max) & (d >= a.min_km))
        if len(nb) == 0:
            per_cand.append(None); rows.append((0, 0, 0.0)); continue
        # C2: concurrent days with each neighbour, inside the candidate's epoch
        conc = have[nb, cand.day0.values[i]:cand.day1.values[i] + 1].sum(axis=1)
        keep = conc >= a.min_days
        nb, conc = nb[keep], conc[keep].astype(np.float64)
        if len(nb) == 0:
            per_cand.append(None); rows.append((0, 0, 0.0)); continue
        cc, aa, ww = [], [], []
        for j, jj in enumerate(nb):
            cid, azb = _walk(K[i], S[jj], C, n_cell, stride)
            if len(cid) == 0:
                continue
            cc.append(cid); aa.append(azb); ww.append(np.full(len(cid), conc[j]))
        if not cc:
            per_cand.append(None); rows.append((len(nb), 0, float(conc.sum()))); continue
        cid = np.concatenate(cc); azb = np.concatenate(aa); wwv = np.concatenate(ww)
        # Precompute the scatter addresses ONCE.  A candidate only ever touches the
        # cells its own paths cross, so every gain evaluation below works on a
        # (len(cu), AZ_BINS) slice instead of the full (3000, 36) board -- which is
        # what makes a 25-step greedy over 20k candidates finish at all.
        cu = np.unique(cid)
        pos = np.searchsorted(cu, cid)
        per_cand.append((cu, pos, azb, wwv))
        rows.append((len(nb), int(len(cid)), float(conc.sum())))
        if (i + 1) % 2000 == 0:
            log("  walked {:,}/{:,}".format(i + 1, len(cand)))

    cand["n_partners"] = [r[0] for r in rows]
    cand["n_crossings"] = [r[1] for r in rows]
    cand["concurrent_pair_days"] = [r[2] for r in rows]
    log("candidates with >=1 usable partner: {:,}"
        .format(int((cand.n_partners > 0).sum())))

    # ---- greedy, and the null ---------------------------------------------
    # The cell land mask, computed here rather than read from cells.parquet --
    # which carries only cell/lat/lon, so the earlier `"on_land" in cells.columns`
    # guard made --land-only-score a flag that silently did nothing.
    land, Point = _land_mask()
    on_land = np.array([land.contains(Point(x, y))
                        for x, y in zip(cells.lon.values, cells.lat.values)])
    log("cells on land: {:,} of {:,}".format(int(on_land.sum()), n_cell))

    target = (~res_b)
    if a.land_only_score:
        target = target & on_land
        log("--land-only-score: scoring ONLY land cells")
    log("target (unresolved with every band-carrying path): {:,}  "
        "[{:,} land, {:,} offshore]".format(
            int(target.sum()), int((target & on_land).sum()),
            int((target & ~on_land).sum())))

    np.save(os.path.join(a.out, "_baseline.npy"),
            np.array([res_b.sum(), target.sum()], dtype=np.int64))
    cand.to_parquet(os.path.join(a.out, "candidates.parquet"), index=False)

    def _rows_resolved(c2, w2):
        """The three gates, on a SUBSET of rows. Same thresholds, same formulas,
        same `max_gap_deg_matrix` as S9.resolve_cells -- only the row set differs."""
        centres = (np.arange(S9.AZ_BINS) + 0.5) * (180.0 / S9.AZ_BINS)
        two = np.radians(2.0 * centres)
        tot = w2.sum(axis=1)
        cc = (w2 * np.cos(two)).sum(axis=1)
        ss = (w2 * np.sin(two)).sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            Rr = np.where(tot > 0, np.sqrt(cc * cc + ss * ss) / np.maximum(tot, 1e-30), 1.0)
        A = 1.0 - np.clip(Rr, 0.0, 1.0)
        gap = S9.max_gap_deg_matrix(c2)
        return (c2.sum(axis=1) >= S9.MIN_PATHS) & (A >= S9.MIN_A) & (gap <= S9.MAX_GAP_DEG)

    def _trial(ci, cnt, wcnt):
        cu, pos, azb, wwv = per_cand[ci]
        c2 = cnt[cu].copy(); w2 = wcnt[cu].copy()
        np.add.at(c2, (pos, azb), 1)
        np.add.at(w2, (pos, azb), wwv)
        return cu, c2, w2, _rows_resolved(c2, w2)

    # Only candidates that touch at least one target cell can ever score.
    usable = [i for i in range(len(cand))
              if per_cand[i] is not None and bool(target[per_cand[i][0]].any())]
    log("usable candidates (>=1 target cell on a path): {:,} of {:,}"
        .format(len(usable), len(cand)))

    def run(order, label, budget):
        cnt, wcnt = cnt_b.copy(), wcnt_b.copy()
        res = res_b.copy()
        picked, curve, won, broke, wland = [], [], [], [], []
        pool = list(order)
        for step in range(budget):
            best, best_net, best_pack = None, None, None
            for ci in pool:
                cu, c2, w2, new = _trial(ci, cnt, wcnt)
                winmask = new & target[cu] & ~res[cu]
                g = int(winmask.sum())
                # A cell can be LOST: adding paths raises n and shrinks the gap, but
                # it can drive azimuthal isotropy DOWN.  R25's own table shows 160
                # cells at 10-20 s doing exactly that.  Score the net.
                l = int((~new & res[cu]).sum())
                gl = int((winmask & on_land[cu]).sum())
                if best_net is None or (g - l) > best_net:
                    best, best_net, best_pack = ci, g - l, (cu, c2, w2, new, g, l, gl)
                if label == "null":
                    best, best_net, best_pack = ci, g - l, (cu, c2, w2, new, g, l, gl)
                    break
            if best is None:
                break
            if label != "null" and best_net <= 0:
                log("  greedy stops at step {}: no candidate left with positive net gain"
                    .format(step + 1))
                break
            cu, c2, w2, new, g, l, gl = best_pack
            cnt[cu] = c2; wcnt[cu] = w2; res[cu] = new
            picked.append(best); pool.remove(best)
            curve.append(int((res & target).sum()))
            won.append(g); broke.append(l); wland.append(gl)
            log("  {:<6} step {:>2}  +{:<4} (-{:<3}) net {:<5} cum {:<5}  land {:<4} "
                "offshore {:<4}  {}  ({} partners, {:,.0f} concurrent pair-days)"
                .format(label, step + 1, g, l, g - l, curve[-1], gl, g - gl,
                        cand.station.values[best],
                        int(cand.n_partners.values[best]),
                        cand.concurrent_pair_days.values[best]))
        return picked, curve, won, broke, wland

    log("greedy over {:,} candidates, budget {}".format(len(usable), a.budget))
    gp, gc, gw, gb, gl = run(sorted(usable, key=lambda i: -cand.n_crossings.values[i]),
                             "greedy", a.budget)
    rng = np.random.default_rng(0)
    npk, nc, nw, nb_, nl = run(list(rng.permutation(usable)), "null", a.budget)

    out = pd.DataFrame({
        "rank": np.arange(1, len(gp) + 1),
        "station": cand.station.values[gp],
        "lat": cand.lat.values[gp], "lon": cand.lon.values[gp],
        "n_partners": cand.n_partners.values[gp],
        "concurrent_pair_days": cand.concurrent_pair_days.values[gp],
        "day0": cand.day0.values[gp], "day1": cand.day1.values[gp],
        "chans": cand.chans.values[gp],
        "cells_won": gw, "cells_won_land": gl, "cells_broken": gb,
        "cum_cells_resolved": gc})
    out.to_parquet(os.path.join(a.out, "ranking.parquet"), index=False)
    out.to_csv(os.path.join(a.out, "ranking.csv"), index=False)
    json.dump({"band": [a.band_lo, a.band_hi], "sigma": a.sigma,
               "r_max_km": r_max, "baseline_resolved": int(res_b.sum()),
               "target_cells": int(target.sum()),
               "greedy_curve": gc, "greedy_won": gw, "greedy_won_land": gl,
               "greedy_broken": gb, "cells_on_land": int(on_land.sum()),
               "null_curve": nc, "null_won": nw, "null_won_land": nl, "null_broken": nb_,
               "n_candidates": int(len(cand)), "n_usable": len(usable),
               "min_km": a.min_km, "min_days": a.min_days, "weight": a.weight,
               "land_only_score": bool(a.land_only_score)},
              open(os.path.join(a.out, "scan_summary.json"), "w"), indent=2)
    log("greedy cumulative: {}".format(gc))
    log("null   cumulative: {}".format(nc))
    return 0


def _walk(pa_, pb_, C, n_cell, stride):
    """One great-circle path, mirroring R25's `cmd_crossings` exactly.

    Two things here are copied rather than re-derived, because a second
    definition of either would make this scan's objective a DIFFERENT function
    from the one that drew Figure 4, and the whole point of importing S9 is
    that it is the same one:

      * the azimuth reference is the path ENDPOINT `pb_`, not the chord
        `pb_ - pa_`.  `S9.local_azimuth(p, b)` takes two arrays of unit vectors
        ON THE SPHERE and returns the initial bearing from each p to each b; it
        is a spherical formula, so handing it a chord is a category error.  The
        chord version also raised ValueError, which is how this was caught --
        the shape mismatch was the symptom, the wrong quantity was the defect.
      * cells are deduplicated by FIRST OCCURRENCE over the whole path, the way
        R25's `np.unique(pid*(CELLS+1)+cell, return_index=True)` does -- not by
        consecutive change, which counts a cell twice if the path re-enters it.
    """
    d = float(np.arccos(np.clip(float(pa_ @ pb_), -1.0, 1.0)))
    s_ = np.sin(d)
    if s_ < 1e-12:
        return np.empty(0, np.int64), np.empty(0, np.int64)
    npts = max(2, int(np.ceil(d * R / S9.STEP_KM)) + 1)
    k = np.arange(npts)
    sel = (k % stride == 0) | (k == npts - 1)      # R25 always keeps the last point
    t = k[sel] / (npts - 1.0)
    P = (np.sin((1.0 - t) * d)[:, None] * pa_ + np.sin(t * d)[:, None] * pb_) / s_
    P /= np.linalg.norm(P, axis=1, keepdims=True)
    cid = np.argmax(P @ C.T, axis=1)
    bv = np.broadcast_to(pb_, P.shape)
    az = S9.local_azimuth(P, bv)
    azb = np.minimum((np.degrees(az) % 180.0) / (180.0 / S9.AZ_BINS),
                     S9.AZ_BINS - 1e-9).astype(np.int64)
    _, first = np.unique(cid, return_index=True)
    first = np.sort(first)
    return cid[first].astype(np.int64), azb[first]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--inventory", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--band-lo", type=float, default=10.0)
    p.add_argument("--band-hi", type=float, default=20.0)
    p.add_argument("--sigma", type=float, default=0.0)
    p.add_argument("--min-km", type=float, default=150.0)   # far field, r >~ 2 lambda
    p.add_argument("--min-days", type=int, default=30)
    p.add_argument("--budget", type=int, default=25)
    p.add_argument("--weight", default="shared_days_effective")
    p.add_argument("--land-only-score", action="store_true")
    a = p.parse_args()
    return cmd_scan(a)


if __name__ == "__main__":
    sys.exit(main())
