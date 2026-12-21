"""Stage 11 pre-flight facts from the Stage 7 index: chunk shape, memory, distance bands.

Writes `chunk_shape.csv` -- (chunk, job_rows, days, pairs_touched, max_sta_day, pair_days) --
which `stage11_launch.py` reads to DERIVE each arm's `--mem` instead of carrying a constant.
Opens no HDF5 file and computes no correlation; it is a property of the index alone, so it
reruns in seconds whenever the index is rebuilt.

The two numbers it exists to produce:
  * `pairs_touched`  sizes the per-task accumulator, and it ranges 25,352 to 49,047 across
    the 24 chunks -- a 1.9x spread that one `--mem` for a whole array has to cover.
  * `max_sta_day`    sizes the hoisted per-station transforms, which is the term that scales
    with K ~ 2*NW and so differs ELEVENFOLD between the NW = 3.5 and NW = 40 arms.
"""
import os, sys, numpy as np, pandas as pd
RUN_INDEX = os.environ.get("WAVENET_STAGE7_INDEX",
                           "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current")
pairs = pd.read_parquet(os.path.join(RUN_INDEX, "pairs.parquet"))
jobs = pd.read_parquet(os.path.join(RUN_INDEX, "day_jobs.parquet"))
print("pairs  ", pairs.shape, list(pairs.columns))
print("jobs   ", jobs.shape, list(jobs.columns))
n_sta = int(max(pairs.idx_b.max(), jobs.station_idx.max())) + 1
row_of = np.full((n_sta, n_sta), -1, dtype=np.int32)
rp = np.arange(len(pairs), dtype=np.int32)
row_of[pairs.idx_a.values, pairs.idx_b.values] = rp
row_of[pairs.idx_b.values, pairs.idx_a.values] = rp

print("\n=== chunks ===")
g = jobs.groupby("chunk")
print("n_chunks", jobs.chunk.nunique(), "min", jobs.chunk.min(), "max", jobs.chunk.max())
rows = []
for c, sub in g:
    touched = np.zeros(len(pairs), dtype=bool)
    maxsta = 0
    pd_ct = 0
    for d, s2 in sub.groupby("day_index", sort=True):
        si = np.sort(s2.station_idx.values)
        maxsta = max(maxsta, si.size)
        if si.size < 2:
            continue
        ii, jj = np.triu_indices(si.size, k=1)
        rr = row_of[si[ii], si[jj]]
        rr = rr[rr >= 0]
        touched[rr] = True
        pd_ct += rr.size
    rows.append(dict(chunk=int(c), job_rows=len(sub), days=sub.day_index.nunique(),
                     pairs_touched=int(touched.sum()), max_sta_day=int(maxsta),
                     pair_days=int(pd_ct)))
df = pd.DataFrame(rows)
df.to_csv(os.path.join(os.environ.get("OUT", "."), "chunk_shape.csv"), index=False)
print(df.to_string(index=False))
print("\ntotal pair-days", int(df.pair_days.sum()))
print("max pairs_touched", int(df.pairs_touched.max()), " max_sta_day", int(df.max_sta_day.max()))

print("\n=== distance bands (NW arms) ===")
d = pairs.dist_km.values
for lo, hi, nw in [(0, 2500, 40.0), (2500, 9000, 11.0), (9000, 1e9, 3.5)]:
    sel = (d >= lo) & (d < hi)
    print("  {:>8.0f}-{:<8.0f} NW={:<5}  pairs {:>7,} ({:5.1f}%)".format(
        lo, min(hi, d.max()), nw, int(sel.sum()), 100.0 * sel.mean()))
print("  dist_km: min {:.0f} median {:.0f} max {:.0f}".format(d.min(), np.median(d), d.max()))

print("\n=== memory at n=43,201 ===")
n = 43201
for mode, m in [("pow2", 1 << int(np.ceil(np.log2(n)))),
                ("pow2-linear", 1 << int(np.ceil(np.log2(2 * n)))),
                ("composite", None), ("composite-linear", None)]:
    if m is None:
        continue
    bins = m // 2 + 1
    worst = int(df.pairs_touched.max())
    print("  {:<16} m={:>7,} bins={:>7,}  acc(worst chunk {:,} pairs) = {:.1f} GB c128"
          .format(mode, m, bins, worst, worst * bins * 16 / 1e9))
    print("  {:<16} full-corpus store one-sided complex64 = {:.1f} GB"
          .format("", len(pairs) * bins * 8 / 1e9))
