#!/usr/bin/env python
"""The four facts the engine's shape depends on, read from the artifacts before it is built.

WHY A SEPARATE SCRIPT. Each of these is a number the engine would otherwise ASSUME, and
Stage 7 ROUND 9 is what assuming costs: a table keyed on a field whose writing code nobody
read. All four are answerable in under a minute from the index and a handful of shards, and
three of them change the engine's memory footprint or its reader.

  1. PARTIAL MEMORY PER CHUNK. The accumulator is `[pairs touched by this chunk, n_onesided]`
     complex. The plan quotes 3.3 GB per task at T=24 from a 78.9 GB total, but that total
     was computed at complex64 over `n_chunks_spanned`; what the engine actually allocates is
     the count of DISTINCT pairs active in the chunk, which is not the same number. Measured
     per chunk here, at both dtypes.

  2. HOW AN OFF-RATE STATION IS ACTUALLY STORED. `needs_resample` says a pair has exactly one
     end off 1.0 Hz, and `stage8_requirements.resample_on_read` says to resample on read. It
     does NOT say how many samples a day of such a station holds, which is the thing the
     reader has to get right: 86,400 at a 1.008065 Hz clock is a day that is 697 samples
     SHORT of a real day, and reading it as if it were 1 Hz silently mis-times every window.

  3. WHICH STATIONS ARE INSIDE THE 20 ppm TOLERANCE, and therefore must NOT be resampled --
     a resample of 2 samples per day is a lossy no-op (principle C).

  4. THE FIVE STAGE 5 PAIRS, with the channels `day_jobs` names for their best days, so the
     STEP 1 verification reads what the index says to read rather than re-deriving it.

    stage8_probe.py --out DIR
"""
import argparse
import json
import os
import sys
import warnings
from collections import defaultdict

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from preflight import preflight                                   # noqa: E402
from stage6_index import S6                                       # noqa: E402

RUN = "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current"
SPD = 86400
PPM_TOL = 20e-6          # the dt tolerance Stage 7 asked for, as a relative difference

# The five pairs Stage 5 published, with the SNR each returned in its 10-40 s band from 200
# evenly-spaced days. These are the engine's exit test, not a sanity check.
STAGE5 = [("CI.ISA", "CI.VTV", 160.8, 93.23, 2.924),
          ("CH.SLE", "G.SSB", 409.5, 59.18, 3.441),
          ("G.DRV", "PS.SYO", 3751.4, 36.06, 3.047),
          ("G.TAM", "GE.RGN", 3590.5, 7.94, 2.912),
          ("CI.CIA", "G.CRZF", 18348.5, 2.99, 3.224)]


def log(m):
    print("[probe] {}".format(m), flush=True)


def shard_rates(station):
    """Every vertical channel's stored sampling_rate and dataset length, from the bytes."""
    p = os.path.join(S6, "consolidated", station + ".h5")
    out = {}
    with h5py.File(p, "r", locking=False) as f:
        g = [k for k in f.keys() if not k.startswith("_")][0]
        G = f[g]
        for ch in G:
            if ch.startswith("_") or not ch[-1].upper() == "Z":
                continue
            ds = G[ch]
            sr = float(ds.attrs.get("sampling_rate", float("nan")))
            out[ch] = {"sampling_rate": sr, "n_samples": int(ds.shape[0]),
                       "days_on_grid": ds.shape[0] / float(SPD),
                       "rel_diff_from_1hz": abs(sr - 1.0),
                       "drift_samples_per_day": abs(sr - 1.0) * SPD}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=HERE)
    log("preflight: {} passed, {} crossed".format(len(rep["passed"]), len(rep["crossed"])))

    res = {"preflight": rep}
    pairs = pd.read_parquet(os.path.join(RUN, "pairs.parquet"))
    jobs = pd.read_parquet(os.path.join(RUN, "day_jobs.parquet"))
    log("pairs {:,} x {}   day_jobs {:,} x {}".format(
        len(pairs), pairs.shape[1], len(jobs), jobs.shape[1]))

    # ---- 1. distinct pairs touched per chunk ------------------------------------------------
    log("=" * 74)
    log("1. HOW BIG IS A CHUNK'S ACCUMULATOR -- distinct pairs touched, not pair-days")
    # *** `pair_id` IS NOT A DENSE STACK ADDRESS, THOUGH TWO DOCUMENTS SAY IT IS. ***
    # `stage7_index.pair_ids()` returns the flat UPPER-TRIANGLE index over all n_stations,
    # so its space is C(1494,2) = 1,115,271 slots of which only 282,481 are pairs -- 3.95x.
    # Its own docstring and GLOSSARY.md both state that `stack[pid] += ccf` works against a
    # `[n_pairs, n_lags]` array; it does not, and the first version of this probe died on
    # exactly that (`index 299750 is out of bounds for axis 0 with size 282481`). Taking the
    # docstring literally costs 96.4 GB instead of 24.4 GB.
    # THE DENSE ADDRESS IS THE ROW POSITION in `pairs.parquet`, which is sorted by pair_id.
    n_sta = int(max(pairs.idx_b.max(), jobs.station_idx.max())) + 1
    row_of = np.full((n_sta, n_sta), -1, dtype=np.int32)
    rowpos = np.arange(len(pairs), dtype=np.int32)
    row_of[pairs.idx_a.values, pairs.idx_b.values] = rowpos
    row_of[pairs.idx_b.values, pairs.idx_a.values] = rowpos
    log("  station index space: {} (pairs idx_b max {}, day_jobs station_idx max {})".format(
        n_sta, int(pairs.idx_b.max()), int(jobs.station_idx.max())))
    log("  pair_id range {:,}..{:,} over {:,} rows -> NOT dense; using row position".format(
        int(pairs.pair_id.min()), int(pairs.pair_id.max()), len(pairs)))
    res["pair_id_is_dense"] = bool(int(pairs.pair_id.max()) == len(pairs) - 1)
    res["triu_slots"] = int(n_sta * (n_sta - 1) // 2)

    rows = []
    for ch, sub in jobs.groupby("chunk", sort=True):
        if ch < 0:
            continue
        seen = np.zeros(len(pairs), dtype=bool)
        npd = 0
        order = np.argsort(sub.day_index.values, kind="stable")
        di = sub.day_index.values[order]
        sidx = sub.station_idx.values[order]
        bounds = np.flatnonzero(np.diff(di)) + 1
        for lo, hi in zip(np.r_[0, bounds], np.r_[bounds, len(di)]):
            si = np.sort(sidx[lo:hi])
            if si.size < 2:
                continue
            ii, jj = np.triu_indices(si.size, k=1)
            rp = row_of[si[ii], si[jj]]
            rp = rp[rp >= 0]
            seen[rp] = True
            npd += rp.size
        rows.append({"chunk": int(ch), "distinct_pairs": int(seen.sum()),
                     "pair_days": int(npd)})
        log("    chunk {:>3}  distinct pairs {:>7,}  pair-days {:>12,}".format(
            int(ch), int(seen.sum()), npd))
    ct = pd.DataFrame(rows)
    for n in (6 * 3600 + 1, 6 * 3600):
        onesided = n // 2 + 1
        ct["gb_c64_n{}".format(n)] = ct.distinct_pairs * onesided * 8 / 1e9
        ct["gb_c128_n{}".format(n)] = ct.distinct_pairs * onesided * 16 / 1e9
    log("  chunks {}; distinct pairs min {:,} median {:,.0f} max {:,}".format(
        len(ct), ct.distinct_pairs.min(), ct.distinct_pairs.median(),
        ct.distinct_pairs.max()))
    log("  accumulator at n=21,601 one-sided (10,801 bins):")
    log("    complex64   max {:.2f} GB per task, {:.1f} GB summed over all chunks".format(
        ct["gb_c64_n21601"].max(), ct["gb_c64_n21601"].sum()))
    log("    complex128  max {:.2f} GB per task, {:.1f} GB summed over all chunks".format(
        ct["gb_c128_n21601"].max(), ct["gb_c128_n21601"].sum()))
    ct.to_csv(os.path.join(a.out, "chunk_accumulator.csv"), index=False)
    res["chunk_accumulator"] = {
        "n_chunks": int(len(ct)),
        "distinct_pairs_max": int(ct.distinct_pairs.max()),
        "distinct_pairs_median": float(ct.distinct_pairs.median()),
        "pair_days_total": int(ct.pair_days.sum()),
        "gb_complex64_max": float(ct["gb_c64_n21601"].max()),
        "gb_complex128_max": float(ct["gb_c128_n21601"].max()),
        "gb_complex128_total": float(ct["gb_c128_n21601"].sum()),
        "csv": os.path.join(a.out, "chunk_accumulator.csv"),
    }
    # the pair-day total is a check, not a report: it must be the index's own figure
    res["chunk_accumulator"]["pair_days_matches_index"] = bool(
        int(ct.pair_days.sum()) == int(pairs.shared_days_Z.sum()))
    log("  pair-days walked here = {:,}; index sum(shared_days_Z) = {:,}  -> {}".format(
        int(ct.pair_days.sum()), int(pairs.shared_days_Z.sum()),
        "AGREE" if res["chunk_accumulator"]["pair_days_matches_index"] else "DISAGREE"))

    # ---- 2 & 3. the off-rate stations, read from the shards --------------------------------
    log("=" * 74)
    log("2+3. THE OFF-RATE STATIONS, read from the shards rather than from the flag")
    off = sorted(set(pairs.loc[pairs.offrate_a, "sta_a"]) |
                 set(pairs.loc[pairs.offrate_b, "sta_b"]))
    log("  {} stations carry the offrate flag".format(len(off)))
    orows = []
    for s in off:
        try:
            r = shard_rates(s)
        except Exception as e:
            orows.append({"station": s, "error": "{}: {}".format(type(e).__name__, e)})
            continue
        for ch, v in r.items():
            rel = v["rel_diff_from_1hz"]
            orows.append({"station": s, "channel": ch, "sampling_rate": v["sampling_rate"],
                          "n_samples": v["n_samples"], "days_on_grid": v["days_on_grid"],
                          "rel_diff": rel,
                          "drift_samples_per_day": v["drift_samples_per_day"],
                          "action": ("tolerate" if rel <= PPM_TOL else
                                     "resample" if rel > PPM_TOL else "none")})
    od = pd.DataFrame(orows)
    od.to_csv(os.path.join(a.out, "offrate_stations.csv"), index=False)
    if "action" in od:
        log("  by action: {}".format(od.action.value_counts().to_dict()))
        for act in ("resample", "tolerate"):
            sub = od[od.action == act]
            if len(sub):
                log("  {}: {} channel(s) over {} station(s); rates {}".format(
                    act, len(sub), sub.station.nunique(),
                    sorted(set(round(x, 8) for x in sub.sampling_rate))))
                log("     drift {:.1f} .. {:.1f} samples/day; days on the 86,400 grid "
                    "{:.1f} .. {:.1f}".format(sub.drift_samples_per_day.min(),
                                              sub.drift_samples_per_day.max(),
                                              sub.days_on_grid.min(),
                                              sub.days_on_grid.max()))
    # The question the reader actually needs answered: is the dataset laid out on the
    # 86,400-sample day grid regardless of the clock, or at the station's own rate?
    integral = bool(od.days_on_grid.apply(lambda x: abs(x - round(x)) < 1e-9).all()) \
        if "days_on_grid" in od else None
    log("  EVERY off-rate dataset length is an exact multiple of 86,400: {}".format(integral))
    res["offrate"] = {
        "n_flagged_stations": len(off),
        "rows": int(len(od)),
        "all_lengths_are_whole_days_on_the_86400_grid": integral,
        "ppm_tolerance_used": PPM_TOL,
        "csv": os.path.join(a.out, "offrate_stations.csv"),
        "counts": (od.action.value_counts().to_dict() if "action" in od else {}),
    }

    # ---- 4. the five Stage 5 pairs ----------------------------------------------------------
    log("=" * 74)
    log("4. THE FIVE STAGE 5 PAIRS, with what day_jobs says to open")
    five = []
    for sa, sb, dist, snr_ref, vel_ref in STAGE5:
        m = pairs[((pairs.sta_a == sa) & (pairs.sta_b == sb))
                  | ((pairs.sta_a == sb) & (pairs.sta_b == sa))]
        if m.empty:
            five.append({"sta_a": sa, "sta_b": sb, "in_index": False})
            log("  {} - {}  NOT IN THE INDEX".format(sa, sb))
            continue
        r = m.iloc[0]
        ja = jobs[jobs.station == sa]
        jb = jobs[jobs.station == sb]
        common = sorted(set(ja.day_index) & set(jb.day_index))
        cha = sorted(ja.channel.unique().tolist())
        chb = sorted(jb.channel.unique().tolist())
        five.append({"sta_a": sa, "sta_b": sb, "in_index": True,
                     "pair_id": int(r.pair_id),
                     "dist_km": float(r.dist_km),
                     "dist_km_stage5": dist,
                     "shared_days_Z": int(r.shared_days_Z),
                     "shared_job_days": len(common),
                     "channels_a": cha, "channels_b": chb,
                     "needs_resample": bool(r.needs_resample),
                     "amplitude_bias": float(r.amplitude_bias),
                     "stage5_snr_10_40s": snr_ref,
                     "stage5_velocity_km_s": vel_ref})
        log("  {:>8} - {:<8} pair_id {:>6}  {:>8.1f} km  shared {:,}  job-days {:,}  "
            "chans {}/{}  bias {:.3f}".format(
                sa, sb, int(r.pair_id), float(r.dist_km), int(r.shared_days_Z),
                len(common), "+".join(cha), "+".join(chb), float(r.amplitude_bias)))
    res["stage5_pairs"] = five

    with open(os.path.join(a.out, "stage8_probe.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    print(json.dumps(res, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
