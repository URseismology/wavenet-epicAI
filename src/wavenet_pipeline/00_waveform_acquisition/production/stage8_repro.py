#!/usr/bin/env python
"""Where does the ~1e-9 day-major-vs-serial difference actually come from?

THE STATE OF THE QUESTION. `stage8_engine.py verify` reports `coh_num` and
`coh_num_effective` EXACT against a serial re-run (28 vs 28, 28.0 vs 28.0) but the coherency
sums differing by ~1e-9 relative L2 -- far above float64 rounding for a four-day sum. A
thread-count explanation was proposed and is NOT sufficient: with threads pinned to 8 on both
sides the difference is still 4.6e-10.

So this stops theorising and bisects it, cheaply, in one job. Four questions, in the order
that isolates the answer:

  1. IS ONE FFT REPRODUCIBLE AT ALL? Transform the same array twice in the same process.
     If this differs, numpy's FFT is not run-to-run deterministic at this thread count and
     nothing downstream can be bitwise.
  2. IS ONE PAIR-DAY REPRODUCIBLE? The whole `coherency_onesided` for one day, twice.
     If 1 passes and this fails, the non-determinism is in the hoisted transform or the
     combine, not the FFT itself.
  3. DOES THE AUTOSPEC CACHE MATTER? Day-major computes a station's auto-spectrum ONCE and
     reuses it across every partner; the serial path recomputes it per pair. `_complex_floor`
     takes a GLOBAL max over the array it is handed, and the auto branch is selected by an
     `x is y` IDENTITY check -- two specific ways a reorganisation can change the answer
     quietly, both flagged in Stage 7 ROUND 7 and neither fired THERE at m = n.
  4. DOES THE SUMMATION ASSOCIATION MATTER? The merge computes (d1+d2) + (d3+d4) while a
     serial re-run computes ((d1+d2)+d3)+d4. Addition is not associative, so these differ --
     the question is by how much, and whether it is 1e-16 or 1e-9.

Each question's answer narrows the next. Whatever this finds is reported as the cause; if
none of them reproduces 1e-9, that is also an answer and says the bisection is in the wrong
place.

    stage8_repro.py --out DIR [--pair CI.ISA,CI.VTV]
"""
import argparse
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from stage8_engine import (                                            # noqa: E402
    RUN_INDEX, SPD, CUTOFF, EPSILON, WAVENET_FFT_THREADS,
    StationTransform, build_windows_day, coherency_onesided, combine, autospec,
    load_index, Reader, preflight, HERE as ENGINE_HERE)
from thomson_multitaper import FastMultitaper                          # noqa: E402


def log(m):
    print("[repro] {}".format(m), flush=True)


def rel(a, b):
    d = np.linalg.norm(b)
    return float(np.linalg.norm(a - b) / d) if d else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pair", default="CI.ISA,CI.VTV")
    ap.add_argument("--n", type=int, default=21601)
    ap.add_argument("--nw", type=float, default=21.601)
    ap.add_argument("--m", type=int, default=32768)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rep = preflight(out_dir=a.out, kind="test", code_dir=ENGINE_HERE)
    log("threads pinned at {}".format(WAVENET_FFT_THREADS))

    n, nw, m = a.n, a.nw, a.m
    fm = FastMultitaper(n, nw / n, CUTOFF, EPSILON)
    pairs, jobs, row_of, _ = load_index()
    sa, sb = a.pair.split(",")
    ja = jobs[jobs.station == sa].set_index("day_index")
    jb = jobs[jobs.station == sb].set_index("day_index")
    common = sorted(set(ja.index) & set(jb.index))
    d = common[len(common) // 2]
    reader = Reader(allow_offrate=True)
    xa = reader.day(sa, ja.channel[d], int(d))
    xb = reader.day(sb, jb.channel[d], int(d))
    wa = build_windows_day(xa, n).T.copy()
    wb = build_windows_day(xb, n).T.copy()
    log("pair {} - {}, day {}, n={:,} m={:,} NW={}".format(sa, sb, d, n, m, nw))

    res = {"preflight": rep, "threads": WAVENET_FFT_THREADS, "pair": [sa, sb],
           "day": int(d), "n": n, "nw": nw, "m": m, "questions": []}

    def q(name, value, verdict):
        res["questions"].append({"question": name, "relative_l2": value,
                                 "verdict": verdict})
        log("  {:<52} {:.3e}   {}".format(name, value, verdict))

    # 1. one FFT, twice
    f1 = np.fft.fft(wa, n=2 * n, axis=0)
    f2 = np.fft.fft(wa, n=2 * n, axis=0)
    v = rel(f1, f2)
    q("1. the same FFT twice", v, "DETERMINISTIC" if v == 0 else "NOT reproducible")

    # 2. one pair-day, twice, fresh transforms each time
    o1, _ = coherency_onesided(StationTransform(fm, wa, m), StationTransform(fm, wb, m))
    o2, _ = coherency_onesided(StationTransform(fm, wa, m), StationTransform(fm, wb, m))
    v = rel(o1, o2)
    q("2. one pair-day twice, fresh transforms", v,
      "DETERMINISTIC" if v == 0 else "NOT reproducible")

    # 3. the autospec cache: reused across partners vs recomputed per pair
    ta, tb = StationTransform(fm, wa, m), StationTransform(fm, wb, m)
    autospec(ta)
    autospec(tb)                       # warm, as day-major does before the pair loop
    o_cached, _ = coherency_onesided(ta, tb)
    o_fresh, _ = coherency_onesided(StationTransform(fm, wa, m),
                                    StationTransform(fm, wb, m))
    v = rel(o_cached, o_fresh)
    q("3. autospec cached vs recomputed per pair", v,
      "no effect" if v < 1e-15 else "*** THIS IS THE CAUSE ***")

    # 3b. and the thing Stage 7 ROUND 7 flagged: does _complex_floor see a different array
    # when the auto-spectrum is taken alone rather than inside a batch?
    sxx_alone = combine(tb, tb, auto=True)
    v = rel(sxx_alone, autospec(tb))
    q("3b. _complex_floor on the auto-spectrum, two ways", v,
      "no effect" if v < 1e-15 else "*** THIS IS THE CAUSE ***")

    # 4. summation association: (d1+d2)+(d3+d4) vs ((d1+d2)+d3)+d4
    four = common[len(common) // 2: len(common) // 2 + 4]
    per_day = []
    for dd in four:
        ya = reader.day(sa, ja.channel[dd], int(dd))
        yb = reader.day(sb, jb.channel[dd], int(dd))
        o, _ = coherency_onesided(
            StationTransform(fm, build_windows_day(ya, n).T.copy(), m),
            StationTransform(fm, build_windows_day(yb, n).T.copy(), m))
        per_day.append(o)
    merged = (per_day[0] + per_day[1]) + (per_day[2] + per_day[3])
    serial = per_day[0].copy()
    for o in per_day[1:]:
        serial = serial + o
    v = rel(merged, serial)
    q("4. merge association vs serial accumulation", v,
      "rounding only" if v < 1e-14 else "*** THIS IS THE CAUSE ***")
    # 5. THE ONE STRUCTURAL DIFFERENCE LEFT: the chunk path builds transforms for EVERY
    #    active station of the day and walks the pair list; the serial path builds two.
    #    If 1-4 are all clean, the inputs must differ, and this is where they could.
    day_rows = jobs[jobs.day_index == d]
    si_all = np.sort(day_rows.station_idx.values)
    chan_of = dict(zip(day_rows.station_idx.values, day_rows.channel.values))
    sta_of = dict(zip(day_rows.station_idx.values, day_rows.station.values))
    ia = int(pairs.loc[row_of[0, 0] if False else 0, "idx_a"])  # placeholder, replaced below
    mrow = pairs[((pairs.sta_a == sa) & (pairs.sta_b == sb))
                 | ((pairs.sta_a == sb) & (pairs.sta_b == sa))].iloc[0]
    ia, ib = int(mrow.idx_a), int(mrow.idx_b)
    log("  day {} has {} active stations; the pair is idx {} / {}".format(
        d, si_all.size, ia, ib))
    tx = {}
    for s_ in si_all:
        s_ = int(s_)
        x = reader.day(sta_of[s_], chan_of[s_], int(d))
        if x is None:
            continue
        tx[s_] = StationTransform(fm, build_windows_day(x, n).T.copy(), m)
    # warm every autospec, exactly as the pair loop does across ~26,000 pairs
    for s_ in sorted(tx):
        autospec(tx[s_])
    o_chunkstyle, _ = coherency_onesided(tx[ia], tx[ib])
    o_serialstyle, _ = coherency_onesided(StationTransform(fm, wa, m),
                                          StationTransform(fm, wb, m))
    v = rel(o_chunkstyle, o_serialstyle)
    q("5. chunk-style (all {} stations) vs serial (2)".format(len(tx)), v,
      "no effect" if v < 1e-14 else "*** THIS IS THE CAUSE ***")

    # 5b. and if it IS the cause, is it the CHANNEL the two paths chose?
    res["channel_chunk"] = {"a": chan_of.get(ia), "b": chan_of.get(ib)}
    res["channel_serial"] = {"a": str(ja.channel[d]), "b": str(jb.channel[d])}
    same_chan = (res["channel_chunk"]["a"] == res["channel_serial"]["a"]
                 and res["channel_chunk"]["b"] == res["channel_serial"]["b"])
    log("  channels: chunk {} / serial {}  -> {}".format(
        res["channel_chunk"], res["channel_serial"],
        "SAME" if same_chan else "*** DIFFERENT -- that is the cause ***"))
    res["channels_match"] = bool(same_chan)

    # 6. THE STORED ARTIFACT. 1-5 say the math and the reorganisation are exact, so the
    #    difference must be between what the run WROTE and what a serial re-run computes.
    #    This compares ONE partial (no merge involved) against a serial sum over exactly the
    #    days that partial recorded, and prints the per-day sums so a single divergent day
    #    is visible rather than inferred.
    part = os.environ.get("WAVENET_PARTIAL")
    if part and os.path.exists(part):
        z = np.load(part)
        prows, pdays = z["rows"], (z["days"] if "days" in z else None)
        rid = int(row_of[ia, ib])
        where = np.flatnonzero(prows == rid)
        log("  partial {}".format(os.path.basename(part)))
        log("    days in the partial: {}".format(list(map(int, pdays)) if pdays is not None
                                                 else "NOT RECORDED"))
        if where.size and pdays is not None:
            stored = z["coh_sum"][int(where[0])]
            use = [int(x) for x in pdays if int(x) in set(map(int, common))]
            log("    pair is on {} of them: {}".format(len(use), use))
            acc_ser = np.zeros_like(stored)
            cn = 0
            for dd in use:
                ya = reader.day(sa, ja.channel[dd], int(dd))
                yb = reader.day(sb, jb.channel[dd], int(dd))
                o, c = coherency_onesided(
                    StationTransform(fm, build_windows_day(ya, n).T.copy(), m),
                    StationTransform(fm, build_windows_day(yb, n).T.copy(), m))
                acc_ser += o
                cn += c
                log("      day {}  |sum| {:.6e}  running rel L2 {:.3e}".format(
                    dd, float(np.linalg.norm(o)), rel(acc_ser, stored)))
            v = rel(acc_ser, stored)
            res["partial_coh_num_serial"] = cn
            res["partial_coh_num_stored"] = int(z["coh_num"][int(where[0])])
            q("6. ONE partial vs serial over its own days", v,
              "exact" if v < 1e-14 else "*** THE RUN AND THE SERIAL PATH DISAGREE ***")
            log("    coh_num stored {} vs serial {}".format(
                res["partial_coh_num_stored"], cn))
        else:
            log("    pair not in this partial")
    else:
        log("  (set WAVENET_PARTIAL to a partial_chunkNNN.npz to run question 6)")
    reader.close()

    worst = max((x["relative_l2"] for x in res["questions"]
                 if x["relative_l2"] == x["relative_l2"]), default=0.0)
    res["largest_effect"] = worst
    res["reproduces_the_1e9"] = bool(worst > 1e-11)
    log("largest single effect {:.3e} -- {}".format(
        worst, "reproduces the reported ~1e-9" if res["reproduces_the_1e9"]
        else "does NOT reproduce it; the cause is elsewhere"))
    with open(os.path.join(a.out, "stage8_repro.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
