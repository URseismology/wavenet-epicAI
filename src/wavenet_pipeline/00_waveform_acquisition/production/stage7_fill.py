#!/usr/bin/env python
"""Per-station-channel-day FILL over the WHOLE corpus. The column the index does not have.

WHY. `consolidate.derive_coverage` marks a day present iff it holds AT LEAST ONE NONZERO
SAMPLE. That is exactly right for refusing to fabricate data (D-1) and far too weak to gate
a correlation. `corr_readiness.py` sampled 40 stations and found 7.6% of vertical days below
99% full, 3.0% below 10%, and some ENTIRELY ZERO while still flagged present.

THE CONSEQUENCE IS CODE-VERIFIED, not speculative. In FastMSPEC's `_coherency_stack`,
`coh = sxy/(sqrt(sxx)*sqrt(syy))` on an all-zero day is NaN and is set to 0, so it adds
nothing to `coh_sum` -- but `coh_num` is `coh.shape[1]`, the RAW TRACE COUNT, and still
increments. Every normalised stack is therefore diluted by the empty fraction, invisibly.
A sample tells you the problem exists; it cannot tell you which pair is affected. This does
the whole corpus so the fill can become a column and the day floor can count EFFECTIVE days.

WHAT IT IS, AND IS NOT. It is a function of the consolidated products, exactly like the
Stage 6B index: derived, authoritative for nothing, rebuildable, and it must never become a
second source of truth about coverage. It does NOT build the Stage 7 pair index, which is
blocked on three PI answers.

READ DISCIPLINE. `_coverage` is read FIRST and only the days it marks present are sliced.
One channel can exceed a billion samples (~4.9 GB); slicing a whole channel to find out
which days are empty would read the corpus many times over for no information. Present days
are grouped into CONTIGUOUS RUNS and read a run at a time, capped at `--run-days` so the
working set is bounded regardless of how long a station recorded.

    stage7_fill.py part   --shard N --of M --out DIR
    stage7_fill.py reduce --parts DIR --out DIR
"""
import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import sys
import time
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd

FILL_SCHEMA = 1
EPOCH = dt.date(1970, 1, 1)
ROOT = "/scratch/tolugboj_lab/wavenet_ncf_production_v2"
S6 = os.path.join(ROOT, "stage6")
CONS = os.path.join(S6, "consolidated")
SECONDS_PER_DAY = 86400


def slot_of(ch):
    """Z / H1 / H2 -- identical to stage6_index.slot_of. Horizontals are named N/E OR 1/2
    and treating BH1 as different from BHN has produced a wrong completeness number on this
    project more than once."""
    c = ch[-1].upper()
    if c == "Z":
        return "Z"
    if c in ("N", "1"):
        return "H1"
    if c in ("E", "2"):
        return "H2"
    return ""


def runs_of(days):
    """Contiguous runs in a sorted array of day indices -> [(start, length), ...]."""
    if days.size == 0:
        return []
    brk = np.flatnonzero(np.diff(days) != 1)
    starts = np.concatenate(([0], brk + 1))
    ends = np.concatenate((brk, [days.size - 1]))
    return [(int(days[s]), int(days[e]) - int(days[s]) + 1) for s, e in zip(starts, ends)]


def channel_fill(G, ch, bits, run_days):
    """(day_index array, nonzero-count array, samples-per-day) for one channel.

    Returns counts of NONZERO samples per present day. Gaps are zero-FILLED by the packager,
    and real response-removed float data is never exactly 0.0, so nonzero count is the fill.
    """
    ds = G[ch]
    n = int(ds.shape[0])
    sr = float(ds.attrs.get("sampling_rate", 1.0) or 1.0)
    spd = int(round(SECONDS_PER_DAY * sr)) if sr > 0 else SECONDS_PER_DAY
    days = np.flatnonzero(bits).astype(np.int64)
    if days.size == 0:
        return days, np.zeros(0, np.int64), spd, sr, 0

    out = np.zeros(days.size, dtype=np.int64)
    pos = {int(d): k for k, d in enumerate(days)}
    read_bytes = 0
    for start, length in runs_of(days):
        off = 0
        while off < length:
            m = min(run_days, length - off)
            lo = (start + off) * spd
            hi = min(lo + m * spd, n)
            if hi <= lo:
                off += m
                continue
            seg = np.asarray(ds[lo:hi])
            read_bytes += seg.nbytes
            full = seg.size // spd
            if full:
                blk = seg[:full * spd].reshape(full, spd)
                nz = np.count_nonzero(blk, axis=1)
                for k in range(full):
                    out[pos[start + off + k]] = int(nz[k])
            rem = seg.size - full * spd
            if rem and (start + off + full) in pos:
                out[pos[start + off + full]] = int(np.count_nonzero(seg[full * spd:]))
            off += m
    return days, out, spd, sr, read_bytes


def station_fill(key, run_days):
    """(summary_dict, DataFrame of day rows) for one consolidated product."""
    prod = os.path.join(CONS, key + ".h5")
    summ = {"station": key, "present": False, "n_channels": 0, "n_day_rows": 0,
            "read_bytes": 0, "error": "", "rates": ""}
    if not os.path.exists(prod):
        return summ, None

    sta, chn, slt, dyi, nzc, exp, srr = [], [], [], [], [], [], []
    rates = set()
    with h5py.File(prod, "r", locking=False) as fh:
        gnames = [k for k in fh.keys() if not k.startswith("_")]
        if not gnames:
            return summ, None
        G = fh[gnames[0]]
        cov = G.get("_coverage")
        if cov is None:
            return summ, None
        summ["present"] = True
        chans = sorted(c for c in G if not c.startswith("_"))
        summ["n_channels"] = len(chans)
        for ch in chans:
            if ch not in cov:
                continue
            bits = cov[ch][:].astype(bool)
            days, nz, spd, sr, rb = channel_fill(G, ch, bits, run_days)
            summ["read_bytes"] += rb
            rates.add(sr)
            if days.size == 0:
                continue
            s = slot_of(ch)
            sta.extend([key] * days.size)
            chn.extend([ch] * days.size)
            slt.extend([s] * days.size)
            dyi.append(days.astype(np.int32))
            nzc.append(nz.astype(np.int32))
            exp.extend([spd] * days.size)
            srr.extend([sr] * days.size)
    summ["rates"] = ";".join(str(r) for r in sorted(rates))
    if not sta:
        return summ, None
    df = pd.DataFrame({
        "station": pd.Series(sta, dtype="category"),
        "channel": pd.Series(chn, dtype="category"),
        "slot": pd.Series(slt, dtype="category"),
        "day_index": np.concatenate(dyi),
        "n_nonzero": np.concatenate(nzc),
        "n_expected": np.asarray(exp, dtype=np.int32),
        "sampling_rate": np.asarray(srr, dtype=np.float32),
    })
    df["fill"] = (df.n_nonzero.astype(np.float64)
                  / np.maximum(df.n_expected.astype(np.float64), 1.0)).astype(np.float32)
    summ["n_day_rows"] = int(len(df))
    return summ, df


def worklist_keys():
    """The stations to scan: everything with a consolidated product on disk.

    From the FILESYSTEM, not from the index -- the index is what this is meant to extend,
    and deriving the work list from it would make a station the index missed invisible here
    too (principle A: judge the artifact).
    """
    return sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(CONS, "*.h5")))


def do_part(a):
    keys = worklist_keys()
    mine = [k for i, k in enumerate(keys) if i % a.of == a.shard]
    print("[fill] shard {}/{}: {} of {} products, run_days={}".format(
        a.shard, a.of, len(mine), len(keys), a.run_days), flush=True)
    os.makedirs(a.out, exist_ok=True)

    frames, summ = [], []
    t0 = time.time()
    for i, k in enumerate(mine):
        try:
            s, df = station_fill(k, a.run_days)
        except Exception as e:
            # A station that cannot be read is RECORDED, never dropped: a missing row would
            # read downstream as "no low-fill days here" (rule 1, silence is not success).
            s = {"station": k, "present": False, "n_channels": 0, "n_day_rows": 0,
                 "read_bytes": 0, "error": "{}: {}".format(type(e).__name__, e), "rates": ""}
            df = None
            print("[fill] {} ERROR {}".format(k, s["error"]), flush=True)
        summ.append(s)
        if df is not None:
            frames.append(df)
        if (i + 1) % 10 == 0:
            gb = sum(x["read_bytes"] for x in summ) / 2.0 ** 30
            el = time.time() - t0
            print("[fill]  {}/{}  {:.0f}s  {:.1f} GB read  {:.0f} MB/s".format(
                i + 1, len(mine), el, gb, gb * 1024 / max(el, 1e-9)), flush=True)

    dyp = os.path.join(a.out, "fill_%04d.parquet" % a.shard)
    if frames:
        pd.concat(frames, ignore_index=True).to_parquet(dyp, index=False)
    else:
        pd.DataFrame(columns=["station", "channel", "slot", "day_index", "n_nonzero",
                              "n_expected", "sampling_rate", "fill"]).to_parquet(
            dyp, index=False)
    pd.DataFrame(summ).to_parquet(
        os.path.join(a.out, "summary_%04d.parquet" % a.shard), index=False)
    el = time.time() - t0
    gb = sum(x["read_bytes"] for x in summ) / 2.0 ** 30
    print("[fill] shard {} done: {} stations, {} day rows, {:.1f} GB, {:.0f}s, "
          "{:.0f} MB/s".format(a.shard, len(summ), sum(x["n_day_rows"] for x in summ),
                               gb, el, gb * 1024 / max(el, 1e-9)), flush=True)
    return 0


def digest_frame(df):
    h = hashlib.sha256()
    cols = list(df.columns)
    h.update(("|".join(cols) + "\n").encode())
    for t in df[cols].itertuples(index=False, name=None):
        h.update(("\x1f".join(str(v) for v in t) + "\n").encode())
    return h.hexdigest()


def do_reduce(a):
    fp = sorted(glob.glob(os.path.join(a.parts, "fill_*.parquet")))
    sp = sorted(glob.glob(os.path.join(a.parts, "summary_*.parquet")))
    if not fp:
        print("[fill] no parts in " + a.parts, file=sys.stderr)
        return 1
    df = pd.concat([pd.read_parquet(p) for p in fp], ignore_index=True)
    sm = pd.concat([pd.read_parquet(p) for p in sp], ignore_index=True)
    df["station"] = df.station.astype(str)
    df["channel"] = df.channel.astype(str)
    df["slot"] = df.slot.astype(str)
    df = df.sort_values(["station", "channel", "day_index"],
                        kind="mergesort").reset_index(drop=True)

    os.makedirs(a.out, exist_ok=True)
    outp = os.path.join(a.out, "station_day_fill.parquet")
    df.to_parquet(outp, index=False)
    sm.sort_values("station").to_parquet(
        os.path.join(a.out, "fill_scan_summary.parquet"), index=False)

    z = df[df.slot == "Z"]
    man = {
        "fill_schema": FILL_SCHEMA,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "n_parts": len(fp),
        "rows": int(len(df)),
        "digest": digest_frame(df),
        "file_bytes": os.path.getsize(outp),
        "stations_scanned": int(sm.present.sum()),
        "stations_errored": int((sm.error.astype(str) != "").sum()),
        "bytes_read": int(sm.read_bytes.sum()),
        "distinct_sampling_rates": sorted(set(float(x) for x in df.sampling_rate.unique())),
        "all": fill_stats(df),
        "vertical": fill_stats(z),
    }
    with open(os.path.join(a.out, "fill_manifest.json"), "w") as f:
        json.dump(man, f, indent=2, sort_keys=True)
    print(json.dumps(man, indent=2, sort_keys=True))
    return 0


def fill_stats(df):
    if not len(df):
        return {}
    s = {"channel_days": int(len(df)),
         "mean_fill": float(df.fill.mean()),
         "sum_fill_days": float(df.fill.sum())}
    for q in (1, 5, 10, 25, 50, 75, 90, 99):
        s["p%d" % q] = float(np.percentile(df.fill, q))
    for thr in (0.999, 0.99, 0.95, 0.90, 0.75, 0.50, 0.25, 0.10, 0.01):
        n = int((df.fill < thr).sum())
        s["below_%g" % thr] = n
        s["below_%g_pct" % thr] = round(100.0 * n / len(df), 4)
    s["exactly_zero"] = int((df.n_nonzero == 0).sum())
    return s


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("part")
    p.add_argument("--shard", type=int, required=True)
    p.add_argument("--of", type=int, required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--run-days", type=int, default=32,
                   help="max days per read. Bounds the working set: 32 days at 1 sps is "
                        "11 MB however long the station recorded (rule 13).")
    p.set_defaults(func=do_part)
    r = sub.add_parser("reduce")
    r.add_argument("--parts", required=True)
    r.add_argument("--out", required=True)
    r.set_defaults(func=do_reduce)
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
