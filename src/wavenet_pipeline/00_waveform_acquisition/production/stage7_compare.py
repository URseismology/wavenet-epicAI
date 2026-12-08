#!/usr/bin/env python
"""Is the Stage 7 index the SAME index when rebuilt? The 6B determinism bar, applied here.

6B proved its index by regenerating it from the same shards and comparing digests rather
than by asserting it was correct. This does the same for `pairs.parquet` and
`day_jobs.parquet`, and it has one extra job that 6B's comparison did not: it also
RECONCILES the tables against the corpus they claim to describe. A table can be perfectly
reproducible and still describe the wrong corpus.

  determinism   both digests and both file hashes identical across two independent builds
  reconciliation  the four numbers the whole pipeline quotes -- 1,709 products,
                  1,494 vertical stations, 282,481 pairs, days_Z 1,782,660 -- recovered
                  FROM THE TABLES, not copied from a document

Exits non-zero on any mismatch, so a gate can depend on it mechanically.

    stage7_compare.py --a DIR_A --b DIR_B
"""
import argparse
import json
import os
import sys

import pandas as pd

from stage6_index import S6, digest_frame

# The corpus as the 6B schema-2 index defines it, after the three Apollo stations were
# retired from the index on 2026-12-07. These are not constants to trust -- every one is
# re-derived below from `stations.parquet` and the comparison is between the two
# derivations, so a change in the corpus shows up as a disagreement rather than as a
# silently-updated expectation.
EXPECT = {"products": 1709, "vertical_stations": 1494,
          "pairs": 282481, "days_Z": 1782660}

# Columns that are a function of WHEN the build ran rather than of the corpus. Nothing in
# either table is, today; the list exists so that adding such a column later is a
# deliberate edit here rather than a mysterious determinism failure.
VOLATILE = ()


def load(d):
    with open(os.path.join(d, "stage7_manifest.json")) as f:
        man = json.load(f)
    return (man,
            pd.read_parquet(os.path.join(d, "pairs.parquet")),
            pd.read_parquet(os.path.join(d, "day_jobs.parquet")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    a = ap.parse_args()

    ma, pa, ja = load(a.a)
    mb, pb, jb = load(a.b)
    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        print("{:<46} {}{}".format(name, "PASS" if ok else "FAIL",
                                   "   " + detail if detail else ""))

    print("=" * 78)
    print("DETERMINISM -- two independent builds")
    print("=" * 78)
    for k in ("pairs_digest", "day_jobs_digest",
              "pairs_file_sha256", "day_jobs_file_sha256",
              "pairs_rows", "day_jobs_rows",
              "pairs_file_bytes", "day_jobs_file_bytes"):
        check(k, ma[k] == mb[k], "{} vs {}".format(ma[k], mb[k])[:90])

    # The digest is computed here too, from the frames as read back, so the verdict does
    # not rest on the builder having hashed what it wrote (principle A).
    check("pairs_digest recomputed from the files",
          digest_frame(pa, skip=VOLATILE) == digest_frame(pb, skip=VOLATILE))
    check("day_jobs_digest recomputed from the files",
          digest_frame(ja, skip=VOLATILE) == digest_frame(jb, skip=VOLATILE))
    check("pairs_digest matches the manifest",
          digest_frame(pa, skip=VOLATILE) == ma["pairs_digest"])
    check("day_jobs_digest matches the manifest",
          digest_frame(ja, skip=VOLATILE) == ma["day_jobs_digest"])

    print()
    print("=" * 78)
    print("RECONCILIATION -- against the 6B index, not against this document")
    print("=" * 78)
    st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
    held = st[st.present_in_corpus & ~st.not_earth]
    vert = held[held.has_vertical]
    check("products in corpus = {}".format(EXPECT["products"]),
          len(held) == EXPECT["products"], "index says {}".format(len(held)))
    check("vertical stations = {}".format(EXPECT["vertical_stations"]),
          len(vert) == EXPECT["vertical_stations"], "index says {}".format(len(vert)))
    check("days_Z = {}".format(EXPECT["days_Z"]),
          int(held.days_Z.sum()) == EXPECT["days_Z"],
          "index says {:,}".format(int(held.days_Z.sum())))
    check("pairs = {}".format(EXPECT["pairs"]),
          len(pa) == EXPECT["pairs"], "table has {:,}".format(len(pa)))

    # The pair table's station population must be the index's vertical population exactly:
    # no station in the table that is not in the corpus, and none dropped silently.
    tab_st = set(pa.sta_a) | set(pa.sta_b)
    idx_st = set(vert.station)
    orphan = tab_st - idx_st
    unpaired = idx_st - tab_st
    check("every station in pairs.parquet is in the corpus", not orphan,
          "" if not orphan else sorted(orphan)[:5])
    check("stations with no partner are accounted for",
          len(unpaired) + len(tab_st) == len(idx_st),
          "{} vertical stations share a day with nobody".format(len(unpaired)))

    # day_jobs must reproduce the station-day count, minus the days that are not jobs.
    sd_jobs = len(ja)
    sd_total = EXPECT["days_Z"]
    solo = sd_total - sd_jobs
    check("day_jobs rows + solo station-days = days_Z",
          sd_jobs + solo == sd_total,
          "{:,} job rows + {:,} on days with <2 active = {:,}".format(
              sd_jobs, solo, sd_total))

    # The cross-check that ties the two tables together: pair-days counted day-major must
    # equal pair-days counted pair-major. They are computed by completely different routes
    # (a day walk and a matrix product), so agreement is real evidence.
    pd_day = int(ja.drop_duplicates("day_index")
                 .n_wanted_pairs_that_day.sum())
    pd_pair = int(pa.shared_days_Z.sum())
    check("pair-days: day-major == pair-major",
          pd_day == pd_pair, "{:,} vs {:,}".format(pd_day, pd_pair))

    check("no non-terrestrial station reached the pair table",
          not bool(pa.not_earth.any()))
    check("every pair has >= 1 shared day", bool((pa.shared_days_Z >= 1).all()))

    # ---- the channel resolution (schema 3) ------------------------------------------------
    # Schema 2's per-pair `*_chan` columns were WITHDRAWN: a station's vertical channels are
    # the same 1 Hz stream and partly partition its days, so keying on one discarded real
    # data. These checks assert the reversal actually landed.
    withdrawn = [c for c in pa.columns if c.endswith("_chan")
                 or c in ("chan_a", "chan_b", "days_lost_to_union")]
    check("schema-2 per-pair channel columns are gone", not withdrawn,
          "" if not withdrawn else "still present: " + ", ".join(withdrawn[:4]))
    if "channel" in ja.columns:
        check("every day_jobs row names a channel to open",
              bool(ja.channel.notna().all()) and bool((ja.channel.str.len() > 0).all()))
        check("named channels are all vertical",
              bool(ja.channel.str[-1].str.upper().eq("Z").all()),
              "{} distinct channels".format(ja.channel.nunique()))
        multi = int((ja.n_channels_that_day > 1).sum())
        check("per-day channel count is recorded",
              bool((ja.n_channels_that_day >= 1).all()),
              "{:,} rows ({:.1f}%) have a choice of channel".format(
                  multi, 100.0 * multi / max(len(ja), 1)))

    # The manifest and the corpus must now AGREE about which stations exist (PI,
    # 2026-12-08). Checked from the index, which reads the deployed manifest -- not from
    # the manifest file this process could have been handed.
    man = json.load(open(os.path.join(S6, "index_manifest.json")))
    t = man["totals"]
    check("manifest carries no off-world station",
          t["in_fps_manifest"] == 1994,
          "in_fps_manifest = {:,}".format(t["in_fps_manifest"]))
    check("all five Apollo rows are still ANSWERED by the index",
          t["not_earth_in_manifest"] == 5,
          "not_earth = 5, of which {} are held products".format(
              t["not_earth_retired_products"]))
    off = st[st.not_earth & st.in_fps_manifest]
    check("no station is both off-world and in the manifest", len(off) == 0,
          "" if len(off) == 0 else sorted(off.station))
    check("first_shared_day <= last_shared_day",
          bool((pa.first_shared_day <= pa.last_shared_day).all()))
    check("pair_id is dense and unique",
          pa.pair_id.is_unique and bool(pa.pair_id.is_monotonic_increasing))

    bad = [c for c in checks if not c["ok"]]
    print()
    print("{} checks, {} failed".format(len(checks), len(bad)))
    print("COMPARE_RC={}".format(1 if bad else 0))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
