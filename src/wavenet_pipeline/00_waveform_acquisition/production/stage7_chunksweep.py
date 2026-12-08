#!/usr/bin/env python
"""What does the day-grid partition actually cost? Equal days against equal pair-days.

WHY THIS EXISTS. Round 2A measured "pairs finished by one task" on a partition into equal
DAY counts (T=24 -> 52.2% finished, 130,763 needing a merge) and used it to argue T=12-24
is the sweet spot. In the SAME paragraph it refined the scheme: do not split on equal days,
because the corpus is near-empty before 1990 and dense 2005-2025, so equal-day chunks give
wildly unequal work -- split on equal PAIR-DAYS instead.

Both statements are right and they pull against each other, which nobody noticed until the
index was built: equal pair-days makes the dense era's chunks only a few hundred days wide,
so a pair spanning several years crosses more boundaries. Balancing the LOAD costs
CONTIGUITY. The built index at T=24 finishes 34.6% of pairs in one chunk, not 52.2%.

So this measures the trade rather than choosing from the earlier number. Both schemes, a
ladder of T, and for each: how evenly the work divides, how many pairs emerge complete, and
how much partial-stack memory the merge actually has to carry -- which is the quantity the
"sweet spot" was about in the first place, and the one Round 2A estimated rather than
computed from the real pair-to-chunk map.

Bounded, read-only, opens no shard. Reads the built index and nothing else.

    stage7_chunksweep.py --index DIR [--tasks 6,12,24,48,96] [--out DIR]
"""
import argparse
import json
import os

import numpy as np
import pandas as pd

from stage7_index import pair_ids

# One pair's persistent stack, at the settled configuration: 6 h windows (N = 21,601
# samples), stored ONE-SIDED in complex64 -- Round 3's two lossless reductions, which take
# the full-band corpus to 24.4 GB and make it RAM-resident. Band-limiting is DEFERRED and
# is deliberately NOT applied here.
ONE_SIDED_BINS = 21601 // 2 + 1
BYTES_PER_PAIR = ONE_SIDED_BINS * 8          # complex64


def chunk_of(per_day, tasks):
    """Day -> chunk, splitting the grid at equal PAIR-DAYS."""
    total = int(per_day.sum())
    before = np.cumsum(per_day) - per_day
    c = np.minimum((before * tasks) // max(total, 1), tasks - 1).astype(np.int32)
    c[per_day == 0] = -1
    return c


def chunk_of_equal_days(per_day, tasks):
    """Day -> chunk, splitting the grid into equal numbers of ACTIVE days.

    Round 2A's original scheme. Only days that carry work are counted, which is the most
    favourable reading of it -- splitting the raw 20,787-day grid would be worse still.
    """
    active = np.flatnonzero(per_day > 0)
    c = np.full(per_day.size, -1, dtype=np.int32)
    pos = np.arange(active.size)
    c[active] = np.minimum(pos * tasks // max(active.size, 1), tasks - 1)
    return c


def span(jobs, chunk, n_stations):
    """Per-pair chunk count, by walking the day grid once for this partition."""
    npairs = n_stations * (n_stations - 1) // 2
    nchunk = np.zeros(npairs, dtype=np.int16)
    seen = np.full(npairs, -1, dtype=np.int32)

    triu_cache = {}
    for d, grp in jobs.groupby("day_index", sort=True):
        act = np.sort(grp.station_idx.values)
        n = act.size
        if n < 2:
            continue
        tc = triu_cache.get(n)
        if tc is None:
            tc = np.triu_indices(n, k=1)
            if len(triu_cache) < 512:
                triu_cache[n] = tc
        ii, jj = tc
        pid = pair_ids(act[ii], act[jj], n_stations)
        c = int(chunk[d])
        fresh = seen[pid] != c
        if fresh.any():
            fp = pid[fresh]
            nchunk[fp] += 1
            seen[fp] = c
    return nchunk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True)
    ap.add_argument("--tasks", default="6,12,24,48,96")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    jobs = pd.read_parquet(os.path.join(a.index, "day_jobs.parquet"),
                           columns=["day_index", "station_idx", "n_active_that_day"])
    pairs_tbl = pd.read_parquet(os.path.join(a.index, "pairs.parquet"),
                                columns=["pair_id", "idx_a", "idx_b"])
    man = json.load(open(os.path.join(a.index, "stage7_manifest.json")))
    N = man["corpus"]["vertical_stations"]
    D = man["corpus"]["day_grid_days"]

    day_n = np.zeros(D, dtype=np.int64)
    u = jobs.drop_duplicates("day_index")
    day_n[u.day_index.values] = u.n_active_that_day.values
    per_day = day_n * (day_n - 1) // 2
    pid_tbl = pair_ids(pairs_tbl.idx_a.values, pairs_tbl.idx_b.values, N)

    print("{:<14} {:>4} {:>12} {:>12} {:>10} {:>9} {:>12} {:>11}".format(
        "scheme", "T", "min pair-d", "max pair-d", "spread%", "1-chunk%",
        "needing mrg", "partials GB"))
    rows = []
    for scheme, fn in (("equal-pair-days", chunk_of), ("equal-days", chunk_of_equal_days)):
        for T in [int(x) for x in a.tasks.split(",")]:
            chunk = fn(per_day, T)
            load = np.array([per_day[chunk == c].sum() for c in range(T)], dtype=np.int64)
            nchunk = span(jobs, chunk, N)
            nc = nchunk[pid_tbl]
            one = float((nc == 1).mean())
            # The merge's real cost: every (task, pair) that a task holds a partial for.
            partial_slots = int(nc.sum())
            gb = partial_slots * BYTES_PER_PAIR / 1e9
            spread = 100.0 * (load.max() - load.min()) / max(load.mean(), 1)
            print("{:<14} {:>4} {:>12,} {:>12,} {:>10.2f} {:>9.1f} {:>12,} {:>11.1f}".format(
                scheme, T, int(load.min()), int(load.max()), spread, 100 * one,
                int((nc > 1).sum()), gb))
            rows.append({"scheme": scheme, "tasks": T,
                         "load_min": int(load.min()), "load_max": int(load.max()),
                         "load_spread_pct": round(spread, 3),
                         "pairs_one_chunk": int((nc == 1).sum()),
                         "pairs_one_chunk_pct": round(100 * one, 2),
                         "pairs_needing_merge": int((nc > 1).sum()),
                         "partial_slots": partial_slots,
                         "partials_gb": round(gb, 2),
                         "mean_chunks_spanned": round(float(nc.mean()), 3)})
    res = {"bytes_per_pair": BYTES_PER_PAIR, "one_sided_bins": ONE_SIDED_BINS,
           "pairs": int(len(pairs_tbl)), "rows": rows}
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "chunk_sweep.json"), "w") as f:
            json.dump(res, f, indent=2, sort_keys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
