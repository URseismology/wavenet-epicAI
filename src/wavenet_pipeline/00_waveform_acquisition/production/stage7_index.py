#!/usr/bin/env python
"""Stage 7: the pair job index -- `pairs.parquet` + `day_jobs.parquet`.

AUTHORITATIVE FOR NOTHING, exactly like the 6B index it is built from. Both tables are a
function of `stage6/stations.parquet` + `station_days.parquet` (themselves a function of
the shards) plus the corpus-wide fill scan. Rebuild them; never patch them. The Stage 7
design says this in as many words, and the reason is the one 6B gives: a derived table that
becomes a second source of truth drifts from the shards and nobody notices.

WHAT THE TWO TABLES ARE FOR, AND WHY THERE ARE TWO.

  `pairs.parquet`     one row per pair with >= 1 shared vertical day. It answers "is this
                      pair a job at all, and what is it worth" -- and, through `pair_id`,
                      gives the correlation engine the dense integer address of that pair's
                      slot in the one contiguous stack array (Round 2A).
  `day_jobs.parquet`  one row per (day, station) for days with >= 2 active stations. THIS
                      IS THE SCHEDULER'S WORK LIST: group by `day_index` and each group is
                      one self-contained job -- load those stations' vertical traces once,
                      correlate every wanted pair, accumulate.

  The split is the whole design argument. Pair-major iteration reads 86,433 GB to do this
  corpus; day-major reads 518 GB, the vertical corpus exactly once. 167x, measured on the
  real per-station byte counts (Stage 7 Round 1 result 2). The pair table says WHICH pairs;
  the day table says in WHAT ORDER, and the order is where the saving is.

WHAT IS PROMOTED AND WHAT IS NEW. The per-pair shared-day arithmetic was already done as
research output (`stage7_effective.py` -> `pairs_effective.parquet`): the matmul counts,
the fill-weighted effective counts, the per-theta filter columns, `amplitude_bias`,
`record_class`, `needs_resample`. Those are PROMOTED verbatim rather than recomputed -- and
then checked, because promoting a file is trusting one (principle A). A fresh `C = B @ B.T`
is 0.4 s and `shared_days_Z` must agree with it exactly, every row, or this refuses.

  NEW HERE: `pair_id`, `az_ab`/`baz_ba`, `deg_a`/`deg_b`, `broadband_a`/`broadband_b`,
  `patch_level_a`/`patch_level_b`, `first_shared_day`/`last_shared_day` (+ their dates),
  `n_chunks_spanned`, and the whole of `day_jobs.parquet`, which did not exist.

SETTLED BEFORE THIS RAN, and not re-opened here (PI, 2026-12-07):
  * algorithm FastMSPEC; iteration DAY-MAJOR; ranking by TIME TO COMPLETENESS only.
    `dist_km` is a column and never a key -- under day-major the I/O is identical whatever
    order the pairs sit in, so a proximity rank buys nothing.
  * 6 h windows at 50% overlap = **7 windows/day**, which is what FastMSPEC's own
    `build_windows` computes: `nwin = floor(24/winlength_hours)*2 - 1`.
  * built at >= 1 shared day. EVERY floor is a QUERY FILTER on a column, never a build
    parameter, so no later change of algorithm or threshold forces a rebuild.
  * NO build-time fill gate. Fill enters as columns -- `fill` per station-day,
    `shared_days_effective` per pair, `shared_days_ge_<theta>` as the filter and
    `amplitude_bias` as the tracking.

THE DAY LOOP, AND WHY IT IS AFFORDABLE. `first_shared_day`, `last_shared_day` and
`n_chunks_spanned` are not matrix products -- they are order-dependent. They are computed
by walking the day grid ascending and touching, for each day, only the C(n_d, 2) pairs
active that day. The total work is therefore sum_d C(n_d, 2) = the corpus's own
`shared_days_Z` total, 151.5M pair-day updates, which is ~1 minute of numpy. Walking pairs
instead would be the 167x read order this stage exists to avoid, applied to arithmetic.

    stage7_index.py --fill DIR/station_day_fill.parquet \
                    --pairs DIR/pairs_effective.parquet --out DIR [--tasks 24]
"""
import argparse
import datetime as dt
import json
import os
import time

import numpy as np
import pandas as pd

from not_earth import not_earth_stations
from preflight import preflight
# ONE definition of the determinism digest and the file hash, imported rather than
# re-written. 6B proved its index by rebuilding it to identical digests; this table is held
# to the same bar and must therefore be measured with the same instrument (clause T5).
from stage6_index import EPOCH, S6, digest_frame, sha256_of

# 2 adds the CHANNEL-KEYED columns (`*_chan`, `chan_a`, `chan_b`, `days_lost_to_union`).
# Schema 1 counted a shared day whenever BOTH stations held *some* vertical channel that
# day -- the union of each station's Z channels -- while a correlation reads exactly ONE
# channel from each end. Schema 2 keeps every schema-1 column so earlier figures still
# reconcile, and adds the number a correlation can actually use. PI, 2026-12-08: "go for
# cheaper index."
INDEX_SCHEMA = 2

# SEED band codes whose sensor is broadband -- B/H (broadband and high-broadband), and
# L/V/U (long, very long, ultra long period). M is mid-period and S/E are short-period:
# those have little surface-wave sensitivity at 1 sps however many days a pair shares.
# A FLAG, not a ranking key (Round 4 point 3).
BROADBAND_BANDS = set("BHLVU")

# Windows per day. NOT a free parameter: this is FastMSPEC's own `build_windows`,
# `nwin = floor(24/winlength_hours)*2 - 1`, at the 6 h / 50%-overlap convention the PI
# settled on 2026-12-07. It is carried here because `coh_num` -- and therefore Stage 8's
# `coh_num_effective` -- is counted in windows, not days.
WINDOW_HOURS = 6.0
WINDOWS_PER_DAY = int(24 // WINDOW_HOURS) * 2 - 1      # = 7

# Day-grid chunking for the array job that will consume this. Equal PAIR-DAYS, not equal
# days: the corpus is near-empty before 1990 (1.8-7 concurrent stations) and dense
# 2005-2025, so equal-day chunks give wildly unequal work (Round 2A refinement).
DEFAULT_TASKS = 24


def log(m):
    print("[s7idx] {}".format(m), flush=True)


def iso_day(d):
    return (EPOCH + dt.timedelta(days=int(d))).isoformat()


def azimuths(lat_a, lon_a, lat_b, lon_b):
    """Forward azimuth a->b and back azimuth b->a, degrees clockwise from north.

    SPHERICAL, on the same 6371 km sphere `dist_km` was computed on in
    `stage7_effective.py` and that Stage 5's ray-path work binned. FastMSPEC's
    `prepare_data.station_distance_km` uses the WGS84 ellipsoid instead and the two differ
    by up to ~0.3%; mixing them inside one table would make `dist_km` and `az_ab`
    disagree about the same path, which is worse than either convention alone. The
    difference is immaterial at the scale anything here uses it for (interpretation and
    binning, never a gate), and the convention is recorded in the manifest.
    """
    la_a, lo_a = np.radians(lat_a), np.radians(lon_a)
    la_b, lo_b = np.radians(lat_b), np.radians(lon_b)
    dlon = lo_b - lo_a
    y = np.sin(dlon) * np.cos(la_b)
    x = np.cos(la_a) * np.sin(la_b) - np.sin(la_a) * np.cos(la_b) * np.cos(dlon)
    az = np.degrees(np.arctan2(y, x)) % 360.0
    dlon2 = lo_a - lo_b
    y2 = np.sin(dlon2) * np.cos(la_a)
    x2 = np.cos(la_b) * np.sin(la_a) - np.sin(la_b) * np.cos(la_a) * np.cos(dlon2)
    baz = np.degrees(np.arctan2(y2, x2)) % 360.0
    return az, baz


def pair_ids(a, b, n):
    """Flat upper-triangle index of (a, b), a < b, for an n x n pair space.

    The SAME addressing `np.triu_indices(n, 1)` produces in order, so a pair's position in
    the dense `pair_id` space and its position in a triu-ordered array are one number. That
    is what lets the correlation engine hold one contiguous `float32[n_pairs, n_lags]` and
    index it with `stack[pid] += ccf` (Round 2A).
    """
    a = a.astype(np.int64)
    b = b.astype(np.int64)
    return a * (2 * n - a - 1) // 2 + (b - a - 1)


def day_grid(BT, pairs_present, n_stations, day_lo, day_hi, chunk_of_day):
    """One ascending walk of the day grid. Returns per-pair first/last day and chunk span.

    `BT` is (days, stations) boolean presence. For each day the active stations are a
    handful (mean 86, max 262), so the pairs active that day are C(n_d, 2) -- the walk
    costs sum_d C(n_d, 2) = 151.5M updates over the whole corpus, not n_pairs x n_days.

    `n_active` and `n_wanted` are returned per day as well, because they are exactly what
    `day_jobs.parquet` needs and recomputing them in a second pass would be a second
    chance to disagree.
    """
    npairs = n_stations * (n_stations - 1) // 2
    first = np.full(npairs, -1, dtype=np.int32)
    last = np.full(npairs, -1, dtype=np.int32)
    nchunk = np.zeros(npairs, dtype=np.int16)
    seen_chunk = np.full(npairs, -1, dtype=np.int16)

    n_active = np.zeros(BT.shape[0], dtype=np.int32)
    n_wanted = np.zeros(BT.shape[0], dtype=np.int64)
    triu_cache = {}
    t0 = time.time()

    for d in range(day_lo, day_hi + 1):
        act = np.flatnonzero(BT[d])
        n = act.size
        n_active[d] = n
        if n < 2:
            continue
        tc = triu_cache.get(n)
        if tc is None:
            tc = np.triu_indices(n, k=1)
            # Only a handful of distinct widths recur often; cap the cache so a long tail
            # of one-off widths cannot grow it without bound (principle D).
            if len(triu_cache) < 512:
                triu_cache[n] = tc
        ii, jj = tc
        pid = pair_ids(act[ii], act[jj], n_stations)

        # Every pair active on a day has >= 1 shared day BY CONSTRUCTION, so it must be in
        # the pair table. Asserted rather than assumed -- if this ever fires, the pair
        # table and the presence matrix disagree about the corpus.
        n_wanted[d] = pid.size

        new = first[pid] < 0
        if new.any():
            first[pid[new]] = d
        last[pid] = d                      # ascending walk: the last write wins
        c = chunk_of_day[d]
        fresh = seen_chunk[pid] != c
        if fresh.any():
            fp = pid[fresh]
            nchunk[fp] += 1
            seen_chunk[fp] = c
        if d % 4000 == 0:
            log("  day {:,}/{:,}  active {:>3}  {:.0f}s".format(
                d, day_hi, n, time.time() - t0))

    # The standing assertion the loop above sets up: the pair table's membership is
    # exactly "appeared on some day with another station".
    touched = last >= 0
    extra = np.setdiff1d(np.flatnonzero(touched), pairs_present, assume_unique=False)
    missing = np.setdiff1d(pairs_present, np.flatnonzero(touched), assume_unique=False)
    return first, last, nchunk, n_active, n_wanted, extra, missing


THETAS = (0.01, 0.10, 0.25, 0.50, 0.75, 0.90, 0.99)


def channel_matrices(dy, fl, stations, sidx, D):
    """Presence and fill keyed on (station, CHANNEL) rather than on station.

    A station may hold BHZ *and* LHZ. `days_Z` unions them; a correlation opens one. The
    union is therefore an upper bound that no job can realise -- 2.87% corpus-wide, and
    very unevenly: CH.SLE claims 14,445 vertical days and its best single channel holds
    7,917.

    Returns the channel list, a station -> channel-row map, and the two matrices.
    """
    zc = dy[dy.slot == "Z"][["station", "channel", "day_index"]].drop_duplicates()
    key = zc.station.astype(str) + "|" + zc.channel.astype(str)
    chans = sorted(set(key))
    cmap = {c: i for i, c in enumerate(chans)}
    nC = len(chans)
    M = np.zeros((nC, D), dtype=np.float32)
    M[key.map(cmap).values, zc.day_index.values] = 1.0

    fz = fl[fl.slot == "Z"][["station", "channel", "day_index", "fill"]]
    fkey = fz.station.astype(str) + "|" + fz.channel.astype(str)
    keep = fkey.isin(cmap)
    Fc = np.zeros((nC, D), dtype=np.float32)
    Fc[fkey[keep].map(cmap).values, fz.day_index[keep].values.astype(int)] = \
        fz.fill[keep].values

    # station index -> the rows of M belonging to it, as a flat array plus offsets, so the
    # combination enumeration below stays vectorised.
    per_station = [[] for _ in range(len(stations))]
    for c, i in cmap.items():
        s = c.split("|", 1)[0]
        j = sidx.get(s)
        if j is not None:
            per_station[j].append(i)
    cnt = np.array([len(x) for x in per_station], dtype=np.int64)
    offs = np.concatenate([[0], np.cumsum(cnt)[:-1]])
    flat = np.array([i for x in per_station for i in x], dtype=np.int64)
    return chans, cmap, M, Fc, cnt, offs, flat


def best_channel_pair(Craw, ia, ib, cnt, offs, flat):
    """For every station pair, the channel pair that maximises shared days.

    NOT the per-station 'best' channel taken independently. Picking each station's
    globally-longest vertical channel can miss the overlap entirely -- a station whose BHZ
    ran 2000-2010 and LHZ 2010-2020 should be read on LHZ for a partner that only recorded
    after 2010, whatever BHZ's total. The exact per-PAIR maximum costs one more matmul at
    channel resolution (~1,800 x 1,800) and a vectorised enumeration of each pair's channel
    combinations, which the corpus makes cheap: most stations hold exactly one vertical
    channel, so the average pair has ~1.4 combinations, not many.

    Returns (chan_row_a, chan_row_b) per pair -- the ROWS of the channel matrices, so the
    same choice can then be read out of the fill and per-theta products for free.
    """
    k = cnt[ia] * cnt[ib]                      # combinations per pair
    total = int(k.sum())
    npairs = ia.size
    rep = np.repeat(np.arange(npairs, dtype=np.int64), k)
    start = np.cumsum(k) - k
    pos = np.arange(total, dtype=np.int64) - np.repeat(start, k)
    nb_rep = np.repeat(cnt[ib], k)
    ca = flat[np.repeat(offs[ia], k) + pos // nb_rep]
    cb = flat[np.repeat(offs[ib], k) + pos % nb_rep]
    vals = Craw[ca, cb]

    # Sort by (pair, value); the LAST entry of each pair's run is its maximum.
    order = np.lexsort((vals, rep))
    r = rep[order]
    is_last = np.empty(r.size, dtype=bool)
    is_last[-1] = True
    is_last[:-1] = r[1:] != r[:-1]
    sel = order[is_last]
    return ca[sel], cb[sel], total


def build_chunks(n_active, tasks):
    """Day-grid boundaries at equal PAIR-DAYS, and the chunk each day belongs to.

    Equal days would be wrong by an order of magnitude: 1970-1990 carries 1.8-7 concurrent
    stations and 2010-2025 carries ~200, so a chunk of the early grid is almost no work.
    The index can compute these boundaries exactly before anything runs, which is the whole
    point of having it.
    """
    per_day = n_active.astype(np.int64) * (n_active.astype(np.int64) - 1) // 2
    total = int(per_day.sum())
    cum = np.cumsum(per_day)
    # Day d belongs to chunk floor(cum_before_d * tasks / total), which puts equal
    # pair-day mass in each chunk and is a pure function of the corpus.
    before = cum - per_day
    chunk = np.minimum((before * tasks) // max(total, 1), tasks - 1).astype(np.int16)
    chunk[per_day == 0] = -1          # a day with no job belongs to no chunk
    bounds = []
    for c in range(tasks):
        days = np.flatnonzero(chunk == c)
        if days.size == 0:
            bounds.append({"chunk": c, "day_first": -1, "day_last": -1,
                           "n_days": 0, "pair_days": 0})
            continue
        bounds.append({"chunk": c, "day_first": int(days[0]), "day_last": int(days[-1]),
                       "date_first": iso_day(days[0]), "date_last": iso_day(days[-1]),
                       "n_days": int(days.size), "pair_days": int(per_day[days].sum())})
    return chunk, bounds, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fill", required=True, help="station_day_fill.parquet")
    ap.add_argument("--pairs", required=True, help="pairs_effective.parquet to promote")
    ap.add_argument("--out", required=True)
    ap.add_argument("--tasks", type=int, default=DEFAULT_TASKS)
    ap.add_argument("--partial", action="store_true",
                    help="permit a day window that does not cover the corpus")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()

    # Refuses, rather than advises: test output outside production, an explicit bounded
    # window, a provable environment, and a stamp of the code that actually ran.
    pf = preflight(out_dir=a.out, kind="test",
                   code_dir=os.path.dirname(os.path.abspath(__file__)))
    log("preflight: passed={} crossed={}".format(pf["passed"], pf["crossed"]))

    # ---- stations: the corpus, and only the corpus ---------------------------------------
    st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
    st = st[st.present_in_corpus & st.has_vertical].copy()
    drop = set(not_earth_stations(st))
    if drop:
        st = st[~st.station.isin(drop)].copy()
        log("REMOVED {} non-terrestrial station(s): {}".format(
            len(drop), ", ".join(sorted(drop))))
    if "not_earth" in st.columns and bool(st.not_earth.any()):
        raise SystemExit("index says not_earth but they survived the filter")

    stations = np.array(sorted(st.station))
    sidx = {s: i for i, s in enumerate(stations)}
    N = len(stations)
    log("vertical stations in the corpus: {:,}".format(N))

    # ---- presence, from the 6B index ------------------------------------------------------
    dy = pd.read_parquet(os.path.join(S6, "station_days.parquet"),
                         columns=["station", "channel", "slot", "day_index", "admitted"])
    dy = dy[(dy.admitted) & (dy.day_index >= 0) & (dy.station.isin(set(stations)))]
    D = int(dy.day_index.max()) + 1
    z = dy[dy.slot == "Z"][["station", "day_index"]].drop_duplicates()
    B = np.zeros((N, D), dtype=np.float32)
    B[z.station.map(sidx).values, z.day_index.values] = 1.0
    BT = np.ascontiguousarray(B.T.astype(bool))        # day-major, for the walk
    station_days_Z = int(B.sum())
    log("presence matrix {:,} stations x {:,} days; station-days_Z {:,}".format(
        N, D, station_days_Z))

    # ---- the day window, which must be a real bound and not a formality -------------------
    present_days = np.flatnonzero(BT.any(axis=1))
    corpus_lo, corpus_hi = int(present_days[0]), int(present_days[-1])
    env_lo = os.environ.get("WAVENET_DAY_START")
    env_hi = os.environ.get("WAVENET_DAY_END")
    day_lo = int(env_lo) if env_lo not in (None, "") else corpus_lo
    day_hi = int(env_hi) if env_hi not in (None, "") else corpus_hi
    covers = day_lo <= corpus_lo and day_hi >= corpus_hi
    log("day window [{}, {}]; corpus spans [{}, {}]; covers={}".format(
        day_lo, day_hi, corpus_lo, corpus_hi, covers))
    if not covers and not a.partial:
        raise SystemExit(
            "the requested day window [{}, {}] does not cover the corpus [{}, {}]. "
            "A table built from part of the grid is a PARTIAL index and must say so: "
            "pass --partial deliberately, or widen WAVENET_DAY_START/END.".format(
                day_lo, day_hi, corpus_lo, corpus_hi))
    day_lo, day_hi = max(day_lo, 0), min(day_hi, D - 1)

    # ---- promote the research table, then check it against a fresh matmul -----------------
    pe = pd.read_parquet(a.pairs)
    log("promoting {:,} rows from {}".format(len(pe), a.pairs))
    if not (stations[pe.idx_a.values] == pe.sta_a.values).all() or \
       not (stations[pe.idx_b.values] == pe.sta_b.values).all():
        raise SystemExit("promoted pair table's station indices do not match this corpus; "
                         "it was built against a different station set")

    iu = np.triu_indices(N, k=1)
    log("matmul: raw shared days, to check the promoted column ...")
    C = B @ B.T
    raw = C[iu].astype(np.int32)
    del C
    pid_all = pair_ids(pe.idx_a.values, pe.idx_b.values, N)
    bad = int((raw[pid_all] != pe.shared_days_Z.values).sum())
    if bad:
        raise SystemExit("{} promoted shared_days_Z values disagree with a fresh "
                         "C = B @ B.T. The promoted table is stale.".format(bad))
    ever = np.flatnonzero(raw >= 1)
    if ever.size != len(pe) or not np.array_equal(np.sort(pid_all), ever):
        raise SystemExit("the promoted table's pair SET differs from 'ever concurrent' "
                         "({:,} promoted vs {:,} recomputed)".format(len(pe), ever.size))
    log("promoted shared_days_Z agrees with the matmul on all {:,} pairs".format(len(pe)))

    # ---- the ascending day walk -----------------------------------------------------------
    n_active_pre = BT.sum(axis=1).astype(np.int32)
    chunk_of_day, chunk_bounds, pair_days_total = build_chunks(n_active_pre, a.tasks)
    log("walking the day grid for first/last shared day and chunk span ...")
    first, last, nchunk, n_active, n_wanted, extra, missing = day_grid(
        BT, np.sort(pid_all), N, day_lo, day_hi, chunk_of_day)
    if extra.size or missing.size:
        raise SystemExit(
            "pair-table membership and day-grid concurrency disagree: {} pairs active on "
            "some day are absent from the table, {} table pairs are active on no "
            "day".format(extra.size, missing.size))
    if int(n_wanted.sum()) != int(pe.shared_days_Z.sum()):
        raise SystemExit(
            "pair-days from the day walk ({:,}) != sum of shared_days_Z ({:,})".format(
                int(n_wanted.sum()), int(pe.shared_days_Z.sum())))
    log("day walk agrees with the pair table: {:,} pair-days".format(int(n_wanted.sum())))

    # ---- fill, per station-day ------------------------------------------------------------
    fl_all = pd.read_parquet(a.fill, columns=["station", "channel", "slot", "day_index",
                                              "fill"])
    fl_all = fl_all[(fl_all.slot == "Z") & (fl_all.station.isin(set(stations)))]
    # A station can hold BHZ and HHZ on one day; a correlation reads ONE channel, so the
    # day's usable fill is the best of them, not their union. This is the STATION-level
    # reduction, kept because the schema-1 columns are built on it; the channel-keyed
    # columns below do not use it.
    fl = fl_all.groupby(["station", "day_index"], observed=True, as_index=False).fill.max()
    F = np.full((N, D), np.nan, dtype=np.float32)
    F[fl.station.map(sidx).values, fl.day_index.values.astype(int)] = fl.fill.values

    # *** A DAY WITH NO FILL ROW AND A DAY MEASURED AS EMPTY ARE DIFFERENT THINGS. ***
    # `stage7_effective.py` initialised its fill matrix to ZERO, so the two were
    # indistinguishable and its `index_present_days_without_fill_row` counts both. Here
    # unmeasured is NaN and `fill_known` carries the difference, so no consumer is told
    # "0% full" when the honest answer is "not scanned".
    presentZ = BT.T                                      # (stations, days) bool
    unmeasured = int((presentZ & np.isnan(F)).sum())
    measured_zero = int((presentZ & (F == 0.0)).sum())
    log("present vertical station-days: unmeasured {:,} · measured EXACTLY ZERO {:,}".format(
        unmeasured, measured_zero))

    # ---- per-station attributes the pair table carries ------------------------------------
    sti = st.set_index("station").loc[stations]
    lat = sti.latitude.values.astype(float)
    lon = sti.longitude.values.astype(float)
    patch = sti.patch_level.values.astype(np.int16)
    bands = sti.bands.fillna("").values
    broadband = np.array([any(b[:1] in BROADBAND_BANDS for b in s.split(";") if b)
                          for s in bands])
    band_only = {}
    for s, bb in zip(bands, broadband):
        if not bb:
            band_only[s] = band_only.get(s, 0) + 1
    log("broadband stations {:,} of {:,} ({:.1f}%); non-broadband band sets: {}".format(
        int(broadband.sum()), N, 100.0 * broadband.sum() / N,
        ", ".join("{}={}".format(k or "(none)", v)
                  for k, v in sorted(band_only.items()))))

    ia, ib = pe.idx_a.values, pe.idx_b.values
    az, baz = azimuths(lat[ia], lon[ia], lat[ib], lon[ib])
    deg = np.bincount(np.concatenate([ia, ib]), minlength=N).astype(np.int32)

    # ---- CHANNEL KEYING: the number a correlation can actually use ------------------------
    # PI 2026-12-08, "go for cheaper index". Everything above this point counts a shared day
    # when both stations held SOME vertical channel; a correlation opens one channel at each
    # end. These columns are that, exactly, and they are the PRIMARY ones for Stage 8.
    log("channel keying: building (station, channel) matrices ...")
    chans, cmap, M, Fc, cnt, offs, flat = channel_matrices(dy, fl_all, stations, sidx, D)
    log("vertical channels: {:,} over {:,} stations ({:,} stations hold more than one)"
        .format(len(chans), N, int((cnt > 1).sum())))
    log("channel matmul: raw ...")
    Craw = (M @ M.T)
    ca, cb, n_combos = best_channel_pair(Craw, ia, ib, cnt, offs, flat)
    log("enumerated {:,} channel combinations for {:,} pairs ({:.2f} per pair)".format(
        n_combos, len(pe), n_combos / max(len(pe), 1)))
    sd_chan = Craw[ca, cb].astype(np.int32)
    del Craw
    # *** NOT A MATMUL, AND THAT IS THE POINT. ***
    # `Fc @ Fc.T` gave a table that would not rebuild to the same bytes: two runs differed
    # on 214,264 rows of this column by up to 0.054 of a day. Nothing was wrong with the
    # arithmetic -- BLAS picks its accumulation order from the thread count and blocking it
    # happens to choose, and summing NON-INTEGER fills is not associative in float32. The
    # integer columns were bit-identical across the same two runs, because a sum of 1.0s
    # below 2^24 is exact whatever the order, which is why `Craw` and the theta counts
    # below can stay matmuls.
    #
    # So the fill-weighted value is computed as an explicit reduction over only the chosen
    # channel pairs: 282,481 dot products instead of a 2,082 x 2,082 product, in float64,
    # row-wise. `sum(axis=1)` over a contiguous (block, days) array has a summation order
    # fixed by the DAY count alone, so the result does not depend on the block size, the
    # thread count, or the machine.
    log("fill-weighted days for the chosen channel pairs (deterministic reduction) ...")
    Fc64 = Fc.astype(np.float64)
    eff64 = np.empty(ca.size, dtype=np.float64)
    CH = 2048
    for s in range(0, ca.size, CH):
        sl = slice(s, min(s + CH, ca.size))
        eff64[sl] = (Fc64[ca[sl]] * Fc64[cb[sl]]).sum(axis=1)
    eff_chan = eff64.astype(np.float32)
    del Fc64, eff64

    theta_chan = {}
    for th in THETAS:
        log("channel matmul: fill >= {:.2f} ...".format(th))
        Bt = (Fc >= th).astype(np.float32)
        Ct = Bt @ Bt.T          # counts of 0/1 -- exact in float32 below 2^24
        theta_chan[th] = Ct[ca, cb].astype(np.int32)
        del Bt, Ct

    # The pair SET cannot change under channel keying, and that is a property worth
    # asserting rather than assuming: a union shared day means both ends held some vertical
    # channel that day, so SOME channel pair covers it, so the per-pair maximum is >= 1.
    if int((sd_chan < 1).sum()):
        raise SystemExit("{} pairs lost every shared day under channel keying; the "
                         "per-pair maximum should never be 0".format(
                             int((sd_chan < 1).sum())))
    if int((sd_chan > pe.shared_days_Z.values).sum()):
        raise SystemExit("channel-keyed shared days exceed the union count for {} pairs; "
                         "the union is an upper bound by construction".format(
                             int((sd_chan > pe.shared_days_Z.values).sum())))

    # Reconciliation against the figure Round 5 point 7 published, which used each
    # station's own best single channel independently of its partner.
    station_best = int(sum(M[flat[offs[s]:offs[s] + cnt[s]]].sum(axis=1).max()
                           for s in range(N) if cnt[s]))
    log("station-days_Z: union {:,} · best single channel per station {:,} "
        "(inflation {:.2f}%)".format(
            station_days_Z, station_best,
            100.0 * (station_days_Z - station_best) / max(station_best, 1)))

    out = pe.copy()
    out.insert(0, "pair_id", pid_all.astype(np.int32))
    chan_names = np.array([c.split("|", 1)[1] for c in chans])
    out["chan_a"] = chan_names[ca]
    out["chan_b"] = chan_names[cb]
    out["shared_days_Z_chan"] = sd_chan
    out["shared_days_effective_chan"] = eff_chan
    out["days_lost_to_union"] = (pe.shared_days_Z.values - sd_chan).astype(np.int32)
    with np.errstate(invalid="ignore", divide="ignore"):
        out["amplitude_bias_chan"] = (
            1.0 - eff_chan / np.maximum(sd_chan, 1)).astype(np.float32)
    for th in THETAS:
        out["shared_days_ge_%g_chan" % th] = theta_chan[th]
    out["az_ab"] = az.astype(np.float32)
    out["baz_ba"] = baz.astype(np.float32)
    out["deg_a"] = deg[ia]
    out["deg_b"] = deg[ib]
    out["broadband_a"] = broadband[ia]
    out["broadband_b"] = broadband[ib]
    out["patch_level_a"] = patch[ia]
    out["patch_level_b"] = patch[ib]
    out["first_shared_day"] = first[pid_all]
    out["last_shared_day"] = last[pid_all]
    out["date_first_shared"] = [iso_day(d) for d in out.first_shared_day.values]
    out["date_last_shared"] = [iso_day(d) for d in out.last_shared_day.values]
    out["n_chunks_spanned"] = nchunk[pid_all].astype(np.int16)
    out["finished_in_one_chunk"] = out.n_chunks_spanned == 1
    out = out.sort_values("pair_id", kind="mergesort").reset_index(drop=True)

    # ---- day_jobs: the scheduler's work list ----------------------------------------------
    log("building day_jobs ...")
    jobdays = np.flatnonzero(n_active >= 2)
    rows_day, rows_sta = [], []
    for d in jobdays:
        act = np.flatnonzero(BT[d])
        rows_day.append(np.full(act.size, d, dtype=np.int32))
        rows_sta.append(act.astype(np.int32))
    rows_day = np.concatenate(rows_day)
    rows_sta = np.concatenate(rows_sta)
    fillv = F[rows_sta, rows_day]
    jobs = pd.DataFrame({
        "day_index": rows_day,
        "date": [iso_day(d) for d in rows_day],
        "station": stations[rows_sta],
        "station_idx": rows_sta,
        "fill": fillv,
        "fill_known": ~np.isnan(fillv),
        "n_active_that_day": n_active[rows_day],
        "n_wanted_pairs_that_day": n_wanted[rows_day].astype(np.int64),
        "chunk": chunk_of_day[rows_day],
    })
    jobs = jobs.sort_values(["day_index", "station"],
                            kind="mergesort").reset_index(drop=True)

    pp = os.path.join(a.out, "pairs.parquet")
    jp = os.path.join(a.out, "day_jobs.parquet")
    out.to_parquet(pp, index=False)
    jobs.to_parquet(jp, index=False)

    # ---- the manifest: totals, digests, and what Stage 8 is bound to ----------------------
    man = {
        "index_schema": INDEX_SCHEMA,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": {
            "stations_parquet": os.path.join(S6, "stations.parquet"),
            "station_days_parquet": os.path.join(S6, "station_days.parquet"),
            "fill_parquet": os.path.abspath(a.fill),
            "promoted_pairs_parquet": os.path.abspath(a.pairs),
        },
        "preflight": pf,
        "pairs_rows": int(len(out)),
        "day_jobs_rows": int(len(jobs)),
        "pairs_digest": digest_frame(out),
        "day_jobs_digest": digest_frame(jobs),
        "pairs_file_sha256": sha256_of(pp),
        "day_jobs_file_sha256": sha256_of(jp),
        "pairs_file_bytes": os.path.getsize(pp),
        "day_jobs_file_bytes": os.path.getsize(jp),
        "corpus": {
            "vertical_stations": int(N),
            "day_grid_days": int(D),
            "corpus_day_first": corpus_lo, "corpus_day_last": corpus_hi,
            "corpus_date_first": iso_day(corpus_lo),
            "corpus_date_last": iso_day(corpus_hi),
            "station_days_Z": station_days_Z,
            "pairs_possible": int(N * (N - 1) // 2),
            "pairs_ever_concurrent": int(len(out)),
            "pair_days": int(n_wanted.sum()),
            "job_days": int(jobdays.size),
            "days_with_fewer_than_2_active": int((n_active < 2).sum()),
            "max_concurrent_stations": int(n_active.max()),
            "mean_concurrent_stations_on_job_days":
                round(float(n_active[jobdays].mean()), 2),
            "not_earth_removed": sorted(drop),
        },
        "fill": {
            "present_days_unmeasured": unmeasured,
            "present_days_measured_exactly_zero": measured_zero,
            "note": "unmeasured is NaN and fill_known=False; it is NOT the same as a day "
                    "measured as entirely empty, and conflating them reports a day that "
                    "was never scanned as 0% full.",
        },
        "window": {
            "day_start": day_lo, "day_end": day_hi,
            "covers_corpus": bool(covers), "partial": bool(a.partial),
        },
        "scheduling": {
            "iteration": "day-major with a pair mask",
            "ranking": "time to completeness only; dist_km is a column, never a key",
            "window_hours": WINDOW_HOURS,
            "windows_per_day": WINDOWS_PER_DAY,
            "windows_per_day_formula": "floor(24/window_hours)*2 - 1  (FastMSPEC "
                                       "prepare_data.build_windows, 50% overlap)",
            "tasks": a.tasks,
            "pair_days_total": pair_days_total,
            "chunks": chunk_bounds,
            "pairs_finished_in_one_chunk": int(out.finished_in_one_chunk.sum()),
            "pairs_needing_merge": int((~out.finished_in_one_chunk).sum()),
        },
        "geometry": {
            "dist_km": "spherical great circle, R = 6371 km",
            "az_ab": "forward azimuth a->b, degrees CW from north, same sphere",
            "baz_ba": "back azimuth b->a, same sphere",
            "note": "FastMSPEC's prepare_data uses WGS84 and differs by up to ~0.3%; "
                    "these columns are for interpretation and binning, never a gate.",
        },
        # *** WHICH COLUMNS STAGE 8 MUST USE. Added with schema 2, PI 2026-12-08. ***
        # Both families are in the table and they answer different questions. Quoting the
        # wrong one overstates the corpus by ~3%, which is exactly the trap Round 5 point 7
        # found and D-10(b) records.
        "channel_keying": {
            "primary_for_stage8": [
                "shared_days_Z_chan", "shared_days_effective_chan",
                "amplitude_bias_chan", "shared_days_ge_<theta>_chan",
                "chan_a", "chan_b"],
            "retained_for_reconciliation": [
                "shared_days_Z", "shared_days_effective", "amplitude_bias",
                "shared_days_ge_<theta>"],
            "what_changed": "a shared day now requires ONE named vertical channel at each "
                            "end to be present, chosen per PAIR to maximise the overlap. "
                            "The union columns counted a day when both stations held ANY "
                            "vertical channel, which no single correlation can realise.",
            "selection_rule": "argmax over the pair's channel combinations of raw shared "
                              "days; the fill-weighted and per-theta values are then read "
                              "out of the SAME chosen channel pair, so the row is "
                              "internally consistent.",
            "vertical_channels": len(chans),
            "stations_with_more_than_one_vertical": int((cnt > 1).sum()),
            "channel_combinations_enumerated": int(n_combos),
            "station_days_Z_union": station_days_Z,
            "station_days_Z_best_single_channel": station_best,
            "shared_days_Z_union_total": int(out.shared_days_Z.sum()),
            "shared_days_Z_chan_total": int(out.shared_days_Z_chan.sum()),
            "days_lost_to_union_total": int(out.days_lost_to_union.sum()),
            "pct_optimistic": round(
                100.0 * out.days_lost_to_union.sum() / max(out.shared_days_Z.sum(), 1), 4),
            "pairs_unchanged": int((out.days_lost_to_union == 0).sum()),
            "note_3c": "shared_days_3C is still union-keyed. A 3-component job reads one "
                       "channel per COMPONENT and needs the same treatment; it is not "
                       "scheduled, so it was not done rather than done carelessly.",
        },
        "flags": {
            "broadband_stations": int(broadband.sum()),
            "non_broadband_stations": int((~broadband).sum()),
            "broadband_bands": "".join(sorted(BROADBAND_BANDS)),
            "pairs_needing_resample": int(out.needs_resample.sum()),
            "pairs_not_earth": int(out.not_earth.sum()),
            "record_class": {k: int(v) for k, v in out.record_class.value_counts().items()},
        },
        # *** CLAUSE T5: A BIAS TRACKED ONLY IN THE INDEX IS NOT TRACKED. ***
        # The index PREDICTS the fill dilution from what it holds; a run can diverge from
        # that for any number of reasons, and then the prediction is a story about the
        # input rather than a measurement of the output. So the requirement is recorded
        # where the correlation engine reads its work from -- this manifest, beside the
        # two tables it must open -- and not only in a document.
        "stage8_requirements": {
            "coh_num_effective": {
                "requirement": "Stage 8 MUST write `coh_num_effective` beside FastMSPEC's "
                               "raw `coh_num` for every pair. Two integers per pair.",
                "why": "`coh_num` is `coh.shape[1]`, the RAW trace count. An empty day "
                       "gives sxx~syy~0 so coh -> NaN -> 0 and contributes nothing to "
                       "coh_sum, but still increments coh_num. The normalised stack is "
                       "therefore biased LOW by the empty fraction -- 5.00% corpus-wide, "
                       "median 2.20% per pair, p99 93.89%.",
                "how": "accumulate fill_a(d) * fill_b(d) * windows_per_day over the days "
                       "actually stacked; `day_jobs.parquet` carries `fill` per (day, "
                       "station) so no shard needs reopening.",
                "decided_by": "PI, 2026-12-07 (Stage 7 Q2); recorded in "
                              "stage_7_pair_job_index.md THE THREE ANSWERS.",
            },
            "resample_on_read": {
                "requirement": "Resample the off-rate stations to 1.0 Hz ON READ, keyed "
                               "off `needs_resample`. Do NOT rewrite the shards.",
                "detail": "22 terrestrial stations at exactly 125/124 Hz -- an exact "
                          "rational resample, 697 samples of drift per day. Rewriting 22 "
                          "shards to gain 1.27% of pairs would put a lossy transformation "
                          "into the only copy of that data (principle C).",
            },
            "dt_tolerance": {
                "requirement": "Four further stations are off 1.0 Hz by <= 20 ppm (< 2 "
                               "samples of drift per day). They need a TOLERANCE in "
                               "FastMSPEC's dt check, not resampling.",
                "detail": "prepare_data.validate_pair refuses on an exact comparison; "
                          "resampling these would be a lossy no-op.",
            },
            "hoist_verification": {
                "requirement": "Verify the hoisted per-station multitaper transform "
                               "against the inline one to ~1e-15 relative L2 BEFORE using "
                               "it (Round 3, PI).",
                "tool": "stage7_mtm_verify.py, legacy BlueHive `debug`.",
            },
            "use_the_channel_keyed_columns": {
                "requirement": "Stage 8 reads `shared_days_Z_chan` / "
                               "`shared_days_effective_chan` / `*_chan` thetas, and opens "
                               "`chan_a` and `chan_b` -- NOT the union columns.",
                "why": "the union columns count a day when a station held any vertical "
                       "channel; a correlation opens one. Quoting the union overstates "
                       "the corpus by ~3%, concentrated in 195 stations.",
                "decided_by": "PI, 2026-12-08 (Stage 7 Q6): go for cheaper index.",
            },
            "deterministic_reduction": {
                "requirement": "Fix the day order within a chunk and the chunk order in "
                               "the merge. Complex float addition is not associative, so "
                               "without this a re-run will not reproduce bitwise and a "
                               "real change cannot be told from a scheduling artefact.",
                "detail": "`day_jobs.parquet` is sorted by (day_index, station) and "
                          "`chunk` is a pure function of the corpus, so both orders are "
                          "already determined by the table.",
            },
        },
        "elapsed_s": round(time.time() - t0, 1),
    }
    mp = os.path.join(a.out, "stage7_manifest.json")
    with open(mp, "w") as f:
        json.dump(man, f, indent=2, sort_keys=True)
    print(json.dumps(man, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
