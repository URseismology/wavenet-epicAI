#!/usr/bin/env python
"""Two things Stage 7's design has NOT accounted for. Measured, not assumed.

  1. SAMPLING-RATE HETEROGENEITY. FastMSPEC's `build_windows` takes a single `dt` and
     `prepare_data` refuses a mismatch outright ("sampling interval does not match data").
     Window length N -- and therefore every memory number in the design -- is
     `winlength_hours*3600/dt + 1`. If the corpus is mixed-rate, a pair needs a COMMON dt
     before it is a job at all, and N is not one number.

  2. "PRESENT" IS NOT "USABLE". `consolidate.derive_coverage` sets a day present iff it
     holds AT LEAST ONE NONZERO SAMPLE. That is exactly right for refusing to fabricate
     data (D-1), and far too weak to gate a correlation: a day holding 100 real samples out
     of 86,400 is 99.9% zeros, and the arrays are zero-FILLED, so those zeros enter the
     taper and the FFT as if they were data. The index records PRESENCE per day; it does
     not record FILL.

Bounded by construction: a sample of stations, and for each a sample of days, slicing only
the days asked for -- never a whole channel dataset (one channel can exceed a billion
samples).
"""
import json
import os
import random
import sys
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
CONS = os.path.join(S6, "consolidated")
N_STATIONS = int(sys.argv[1]) if len(sys.argv) > 1 else 40
N_DAYS = int(sys.argv[2]) if len(sys.argv) > 2 else 25
SPD = 86400

st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
st = st[st.present_in_corpus & st.has_vertical]
random.seed(7)
picks = sorted(random.sample(list(st.station), min(N_STATIONS, len(st))))

rates = {}
fill_rows = []
for k in picks:
    p = os.path.join(CONS, k + ".h5")
    if not os.path.exists(p):
        continue
    try:
        with h5py.File(p, "r", locking=False) as f:
            g = [x for x in f.keys() if not x.startswith("_")][0]
            G = f[g]
            cov = G.get("_coverage")
            for ch in sorted(c for c in G if not c.startswith("_")):
                sr = float(G[ch].attrs.get("sampling_rate", -1))
                rates.setdefault(sr, []).append("{}:{}".format(k, ch))
                if ch[-1].upper() != "Z" or cov is None or ch not in cov:
                    continue
                bits = cov[ch][:].astype(bool)
                days = np.flatnonzero(bits)
                if days.size == 0:
                    continue
                n = G[ch].shape[0]
                # per-day fill, on a SAMPLE of this channel's present days
                sel = days if days.size <= N_DAYS else np.array(
                    sorted(random.sample(list(days), N_DAYS)))
                spd = int(round(SPD * sr)) if sr > 0 else SPD
                for d in sel:
                    lo, hi = int(d) * spd, min((int(d) + 1) * spd, n)
                    if hi <= lo:
                        continue
                    try:
                        seg = G[ch][lo:hi]
                    except Exception:
                        continue
                    nz = int(np.count_nonzero(seg))
                    fill_rows.append({"station": k, "channel": ch, "day": int(d),
                                      "sampling_rate": sr, "n_expected": spd,
                                      "n_slice": int(seg.size),
                                      "fill": nz / float(spd)})
    except Exception as e:
        print("[skip] {}: {}".format(k, e), flush=True)

print("=" * 72)
print("1. SAMPLING RATES across {} sampled stations".format(len(picks)))
print("=" * 72)
tot = sum(len(v) for v in rates.values())
for sr in sorted(rates):
    v = rates[sr]
    print("  {:>10} Hz  {:>5} channels  {:>5.1f}%   e.g. {}".format(
        sr, len(v), 100.0 * len(v) / max(tot, 1), ", ".join(v[:3])))
print("  DISTINCT RATES: {}".format(sorted(rates)))

if fill_rows:
    fr = pd.DataFrame(fill_rows)
    print()
    print("=" * 72)
    print("2. PER-DAY FILL on vertical channels ({} station-days sampled)".format(len(fr)))
    print("=" * 72)
    for q in (1, 5, 10, 25, 50, 75, 90):
        print("  p{:<3} fill = {:.3f}".format(q, float(np.percentile(fr.fill, q))))
    print("  mean  fill = {:.3f}".format(float(fr.fill.mean())))
    for thr in (0.99, 0.95, 0.90, 0.75, 0.50, 0.25, 0.10):
        n = int((fr.fill < thr).sum())
        print("  days with fill <  {:.2f} : {:>6}  ({:.1f}%)".format(
            thr, n, 100.0 * n / len(fr)))
    worst = fr.nsmallest(10, "fill")[["station", "channel", "day", "fill", "sampling_rate"]]
    print("\n  worst sampled days:")
    print(worst.to_string(index=False))
    out = "/scratch/tolugboj_lab/wavenet_ncf/run/pair_research/fill_sample.csv"
    fr.to_csv(out, index=False)
    print("\n  wrote " + out)
