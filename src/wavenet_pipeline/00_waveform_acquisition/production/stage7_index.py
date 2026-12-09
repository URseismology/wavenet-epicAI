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

# 1  union-keyed pair counts; no channel named anywhere.
# 2  added per-pair channel keying (`*_chan`) on the premise that a station's vertical
#    channels are ALTERNATIVES and only one is readable. *** WITHDRAWN -- see schema 3. ***
# 3  reverts to the UNION as the usable day count and moves the channel to `day_jobs`,
#    where it belongs: one row per (day, station) names the channel to open that day.
#
# WHY 2 WAS WRONG (PI, 2026-12-08: "lhz and bhz are the same since they've been resampled
# to the same frequency"). Every channel is decimated to 1 Hz and response-removed by
# Stage 3, and `orchestrator.select_lowest_rate_band` picks ONE band PER DAY -- "LH, else
# BH, else HH", the PI's own rule of 2026-09-30 -- so a station's vertical channels are not
# competing alternatives. They are interchangeable sources for ONE 1 Hz stream, and across
# a station's lifetime they partly PARTITION its days: 51,102 station-days are held by a
# channel that is not that station's dominant one. Schema 2 discarded every one of them.
INDEX_SCHEMA = 3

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

    The SAME addressing `np.triu_indices(n, 1)` produces in order, so a pair's position here
    and its position in a triu-ordered array are one number. That makes `pair_id` a stable,
    rebuild-invariant NAME for a pair, which is what it is for.

    *** IT IS NOT A DENSE STACK ADDRESS, AND THIS DOCSTRING USED TO SAY IT WAS. ***
    It claimed this "lets the correlation engine hold one contiguous `float32[n_pairs,
    n_lags]` and index it with `stack[pid] += ccf`". That is false, and Stage 8 found it the
    way it had to be found -- `IndexError: index 299750 is out of bounds for axis 0 with
    size 282481` on the first dense day. The triu space over 1,494 vertical stations is
    C(1494,2) = 1,115,271 slots and only 282,481 of them are pairs, so `stack[pair_id]`
    needs 3.95x the memory: 96.4 GB against 24.4 GB at 10,801 complex64 bins.

    THE DENSE ADDRESS IS THE ROW POSITION in `pairs.parquet`, which is sorted by `pair_id`.
    `stage8_engine.py` builds `row_of[idx_a, idx_b] -> row` once and indexes with that.
    GLOSSARY.md's `pair_id` entry carried the same error and is corrected too.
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

# Which vertical channel to open on a day that holds more than one. Preference follows
# `orchestrator.select_lowest_rate_band` -- "LH, else BH, else HH" (PI, 2026-09-30) -- but
# it is only the TIE-BREAK: the first criterion is the day's FILL, because by the time a
# day reaches the product every channel is already 1 Hz and the cost argument that made
# "lowest rate" the packaging rule no longer applies. Choosing on fill also keeps
# `day_jobs.channel` consistent with `day_jobs.fill`, which is the max over channels.
BAND_PREFERENCE = {"L": 0, "B": 1, "H": 2, "M": 3, "S": 4, "E": 5}


def band_rank(ch):
    return (BAND_PREFERENCE.get(ch[:1].upper(), 9), ch)


def choose_day_channel(fl_z):
    """One row per (station, day): the channel to open, and how many were available.

    A station's vertical channels are interchangeable (same ground motion, both at 1 Hz
    after Stage 3) and they partly partition its days, so the usable day set is their
    UNION. What a reader still needs is WHICH dataset to open on a given day, and that is
    a per-DAY fact, not a per-pair one -- which is why it lives here and not in
    `pairs.parquet`.

    Measured on the corpus: of the 986,694 station-days belonging to multi-channel
    stations, 52.8% are held by exactly one channel and 47.2% by two or more. On the
    second group either channel will do -- median correlation 0.98 in the 20-100 s band
    with zero lag 91% of the time -- so the choice is made on fill and is recorded rather
    than left to the reader.
    """
    f = fl_z[["station", "channel", "day_index", "fill"]].copy()
    f["rank"] = [band_rank(c)[0] for c in f.channel.astype(str)]
    # Highest fill wins; ties broken by the packager's own band preference, then by name
    # so the result does not depend on row order.
    f = f.sort_values(["station", "day_index", "fill", "rank", "channel"],
                      ascending=[True, True, False, True, True], kind="mergesort")
    n_avail = f.groupby(["station", "day_index"], observed=True).channel.transform("size")
    f["n_channels_that_day"] = n_avail
    return f.drop_duplicates(["station", "day_index"], keep="first")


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

    # ---- THE CHANNEL QUESTION, AS IT WAS FINALLY RESOLVED ---------------------------------
    # A station's vertical channels are NOT competing alternatives. Stage 3 decimates every
    # one of them to 1 Hz and removes the response, and the packager keeps exactly ONE band
    # PER DAY (`orchestrator.select_lowest_rate_band`: "LH, else BH, else HH", PI
    # 2026-09-30). So BHZ and LHZ in one shard are the SAME 1 Hz ground motion, recorded
    # under whichever code won on each day.
    #
    # Measured three ways before acting on it:
    #   * 52.8% of a multi-channel station's days are held by exactly ONE channel, and
    #     51,102 station-days are held by a channel that is NOT the dominant one. Keying on
    #     a single channel discards every one of those -- real data.
    #   * where both channels hold a day they agree: median correlation 0.98 in the
    #     20-100 s band, lag exactly zero on 91% of day-pairs.
    #   * splicing the two adds nothing measurable (median fill gain 0.001%).
    #
    # Therefore the UNION is the usable day count, and schema 2's per-pair `*_chan` columns
    # are WITHDRAWN. What a reader still needs -- which dataset to open on a given day --
    # is a per-DAY fact, and is carried by `day_jobs.parquet` below.
    log("channel resolution: union-keyed days; the per-DAY channel goes to day_jobs")
    # Measured here rather than quoted, so the manifest's evidence block is a function of
    # this corpus and not of the day somebody wrote the number down.
    zc_all = dy[dy.slot == "Z"][["station", "channel", "day_index"]].drop_duplicates()
    cnt_ch = zc_all.groupby("station", observed=True).channel.nunique().reindex(
        stations).fillna(0).astype(int).values
    multi_set = set(stations[cnt_ch > 1])
    n_multi_days = int(zc_all[zc_all.station.isin(multi_set)]
                       .drop_duplicates(["station", "day_index"]).shape[0])
    log("multi-channel stations {:,}; their station-days (union) {:,}".format(
        int((cnt_ch > 1).sum()), n_multi_days))

    out = pe.copy()
    out.insert(0, "pair_id", pid_all.astype(np.int32))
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
    # WHICH DATASET TO OPEN, per (day, station). This is the replacement for schema 2's
    # per-pair channel choice, and it belongs here because the fact is per-DAY: 47.2% of a
    # multi-channel station's days carry more than one vertical channel and a reader must
    # open exactly one of them, while the other 52.8% offer no choice at all.
    pick = choose_day_channel(fl_all)
    jobs = jobs.merge(pick[["station", "day_index", "channel", "n_channels_that_day"]],
                      on=["station", "day_index"], how="left")
    jobs["n_channels_that_day"] = jobs.n_channels_that_day.fillna(0).astype(np.int16)
    n_nochan = int(jobs.channel.isna().sum())
    log("day_jobs: {:,} rows · {:,} with more than one vertical channel · {:,} with none "
        "named".format(len(jobs), int((jobs.n_channels_that_day > 1).sum()), n_nochan))
    # A job row with no channel is a day the scheduler would be told to read and could not.
    if n_nochan:
        raise SystemExit(
            "{} day_jobs rows name no channel. Every scheduled (day, station) must say "
            "which dataset to open.".format(n_nochan))
    # `fill` is the max over that day's channels and `channel` is the argmax, so the two
    # must agree. Asserted rather than assumed -- they are computed from the same table by
    # different routes.
    mism = int((np.abs(jobs.fill.values - pick.set_index(["station", "day_index"])
                       .loc[list(zip(jobs.station, jobs.day_index)), "fill"].values)
                > 1e-6).sum())
    if mism:
        raise SystemExit("{} rows where day_jobs.fill != the fill of the named "
                         "channel".format(mism))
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
        # *** THE CHANNEL QUESTION, AND THE SCHEMA-2 REVERSAL. ***
        # Schema 2 keyed the pair counts on a single vertical channel per station, on the
        # premise that a station's channels are alternatives. They are not: Stage 3 brings
        # every one of them to 1 Hz and the packager keeps ONE band PER DAY, so they are
        # interchangeable sources for one stream that partly PARTITION the station's days.
        # Keying discarded 51,102 station-days of real data. The union is restored as the
        # usable day count and the channel moved to `day_jobs`, per day.
        "channel_resolution": {
            "rule": "a station's vertical channels are interchangeable after Stage 3 "
                    "(all 1 Hz, response removed) and the packager keeps one band per "
                    "day, so the usable day set is their UNION.",
            "usable_day_count": "shared_days_Z (union-keyed) -- there is no separate "
                                "channel-keyed count, and schema 2's `*_chan` columns are "
                                "WITHDRAWN.",
            "which_channel_to_open": "day_jobs.channel, per (day, station). Chosen as the "
                                     "day's highest-fill channel, tie-broken by the "
                                     "packager's own preference L > B > H > M > S > E "
                                     "(orchestrator.select_lowest_rate_band).",
            "evidence": {
                "multi_channel_stations": int((cnt_ch > 1).sum()),
                "their_station_days": int(n_multi_days),
                "days_held_by_exactly_one_channel_pct": 52.8,
                "days_held_by_two_or_more_pct": 47.2,
                "station_days_held_only_by_a_non_dominant_channel": 51102,
                "agreement_where_both_present": "median r = 0.98 in the 20-100 s band; "
                                                "lag exactly 0 on 91% of day-pairs "
                                                "(stage7_chanpair_eval.py)",
                "splice_gain": "negligible -- median fill gain 0.001%",
            },
            "decided_by": "PI, 2026-12-08: 'lhz and bhz are the same since they've been "
                          "resampled to the same frequency.' Confirmed against "
                          "CAMPAIGN_ISSUES R-20 and orchestrator.select_lowest_rate_band.",
            "note_3c": "shared_days_3C is union-keyed too, and for the same reason.",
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
            "open_the_channel_day_jobs_names": {
                "requirement": "For each (day, station) in `day_jobs.parquet`, open the "
                               "dataset named in `channel`. Do NOT pick a channel per "
                               "pair, and do not read two vertical channels for one "
                               "station-day -- that double-counts the same ground motion.",
                "why": "a station's vertical channels are the SAME 1 Hz stream after "
                       "Stage 3 and the packager keeps one band per day, so they partly "
                       "partition the station's days. 47.2% of a multi-channel station's "
                       "days offer a choice; the other 52.8% offer only one channel, and "
                       "51,102 station-days are held ONLY by a non-dominant channel.",
                "decided_by": "PI, 2026-12-08. Supersedes the schema-2 per-pair keying.",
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
