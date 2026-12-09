#!/usr/bin/env python
"""Does the 21,601st sample change the NCF? Correctness, on real data.

THE DECISION THIS SETTLES. `build_windows` returns `win_length + 1` samples because the
MATLAB it was translated from used an inclusive `pts_begin:pts_end` range. At 6 h / 1 Hz
that is 21,601, which is PRIME, so every FFT in the cross-spectrum falls back to
Bluestein's algorithm. Dropping the sample gives 21,600 = 2^5 x 3^3 x 5^2 and measures
**2.76x faster per pair** -- about 4,600 of the run's 7,500 CPU-hours.

Padding is NOT an alternative: `fast_spectrum_batch` recovers its output grid with
`z0[0::l//m]`, a decimation that is only valid when the FFT length is an exact multiple of
the window length, so a power-of-two length returns garbage (demonstrated in
`stage8_fftlen.py`: relative L2 of 1.39 against the correct result). The window length is
the only lever.

SO THE QUESTION IS NOT PERFORMANCE, IT IS WHETHER THE TWO ANSWER THE SAME. They cannot be
bitwise equal -- a different N is a different frequency grid and a different Slepian basis.
What matters is whether the NCF a seismologist would use is the same one. This stacks a
real pair both ways, from the real corpus, and compares the thing that gets interpreted:
the time-domain cross-correlation, its arrival lag, and its SNR.

The PI's framing (2026-12-08): correctness only; dispersion picking is not in scope here.

    stage8_winlen_check.py --pair CI.ISA,CI.VTV --days 60 --out DIR
"""
import argparse
import json
import os
import sys
import time
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd

FASTMSPEC = os.environ.get(
    "FASTMSPEC_PY", "/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/python")
if FASTMSPEC not in sys.path:
    sys.path.insert(0, FASTMSPEC)

from ccf_pipeline.crosscorr_mtc import compute_crosscorr_mtc_fastmspec   # noqa: E402
from stage6_index import S6                                              # noqa: E402

RUN = "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current"
NW = 22.21
CUTOFF, EPSILON = 1 - 1e-5, 1e-5
SPD = 86400
HOURS = 6.0


def log(m):
    print("[winlen] {}".format(m), flush=True)


def windows(x, n, hours=HOURS):
    """`build_windows` for a full day already on the grid, at a chosen sample count."""
    win = int(hours * 3600)
    nwin = int(np.floor(24 / hours)) * 2 - 1
    out = np.zeros((nwin, n))
    for i in range(nwin):
        b = int(win * 0.5 * i)
        e = b + n
        if e > x.size:
            b, e = x.size - n, x.size
        out[i] = x[b:e]
    return out


def read_day(station, channel, d):
    p = os.path.join(S6, "consolidated", station + ".h5")
    with h5py.File(p, "r", locking=False) as f:
        g = [k for k in f.keys() if not k.startswith("_")][0]
        ds = f[g][channel]
        lo, hi = d * SPD, min((d + 1) * SPD, ds.shape[0])
        x = np.zeros(SPD)
        if hi > lo:
            seg = ds[lo:hi]
            x[: seg.size] = seg
    return x


def ncf_from_coh(coh_sum, coh_num):
    """Two-sided coherency sum -> zero-lag-centred time-domain NCF."""
    cc = np.real(np.fft.ifft(coh_sum / max(coh_num, 1)))
    return np.fft.fftshift(cc)


def snr(cc, dist_km, dt=1.0, vmin=2.0, vmax=5.0, noise_start_s=None):
    """Peak in the surface-wave arrival window against the RMS of a late noise window."""
    n = cc.size
    lags = (np.arange(n) - n // 2) * dt
    t1, t2 = dist_km / vmax, dist_km / vmin
    sig = np.abs(lags) >= t1
    sig &= np.abs(lags) <= max(t2, t1 + 50)
    ns = noise_start_s if noise_start_s else max(t2 * 1.5, t2 + 500)
    noi = np.abs(lags) >= ns
    if sig.sum() == 0 or noi.sum() < 50:
        return float("nan"), float("nan")
    rms = np.sqrt(np.mean(cc[noi] ** 2))
    peak = np.max(np.abs(cc[sig]))
    tpk = lags[sig][np.argmax(np.abs(cc[sig]))]
    return float(peak / rms) if rms > 0 else float("nan"), float(tpk)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default="CI.ISA,CI.VTV")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    sa, sb = a.pair.split(",")

    pairs = pd.read_parquet(os.path.join(RUN, "pairs.parquet"))
    row = pairs[((pairs.sta_a == sa) & (pairs.sta_b == sb))
                | ((pairs.sta_a == sb) & (pairs.sta_b == sa))]
    if row.empty:
        raise SystemExit("{} is not a pair in the index".format(a.pair))
    row = row.iloc[0]
    dist = float(row.dist_km)
    log("pair {} - {}  dist {:.1f} km  shared days {:,}".format(
        sa, sb, dist, int(row.shared_days_Z)))

    jobs = pd.read_parquet(os.path.join(RUN, "day_jobs.parquet"),
                           columns=["day_index", "station", "channel", "fill"])
    ja = jobs[jobs.station == sa].set_index("day_index")
    jb = jobs[jobs.station == sb].set_index("day_index")
    common = sorted(set(ja.index) & set(jb.index))
    log("{:,} shared job days; taking the {} with the best combined fill".format(
        len(common), a.days))
    sc = sorted(common, key=lambda d: -(ja.fill[d] * jb.fill[d]))[: a.days]
    sc = sorted(sc)

    t0 = time.time()
    da, db = [], []
    for d in sc:
        da.append(read_day(sa, ja.channel[d], d))
        db.append(read_day(sb, jb.channel[d], d))
    log("read {} day-pairs in {:.1f}s".format(len(sc), time.time() - t0))

    res = {"pair": [sa, sb], "dist_km": dist, "n_days": len(sc),
           "shared_days_total": int(row.shared_days_Z), "variants": {}}
    stacks = {}
    for n in (6 * 3600 + 1, 6 * 3600):
        t0 = time.time()
        A = np.stack([windows(x, n) for x in da], axis=0)
        B = np.stack([windows(x, n) for x in db], axis=0)
        r = compute_crosscorr_mtc_fastmspec(A, B, wband=NW / n,
                                            cutoff=CUTOFF, epsilon=EPSILON)
        el = time.time() - t0
        cc = ncf_from_coh(r.coh_sum, r.coh_num)
        s, tp = snr(cc, dist)
        stacks[n] = cc
        res["variants"][str(n)] = {
            "n_samples": n, "coh_num": int(r.coh_num), "taper_size": int(r.taper_size),
            "seconds": round(el, 1), "snr": s, "peak_lag_s": tp,
            "peak_velocity_km_s": (dist / abs(tp)) if tp else None,
        }
        log("  n={:<7,} coh_num={:<5} {:>6.1f}s   SNR {:>7.2f}   peak at {:>7.1f}s "
            "= {:.2f} km/s".format(n, r.coh_num, el, s, tp,
                                   dist / abs(tp) if tp else float("nan")))

    # ---- do the two agree where it matters? ----------------------------------------------
    c1, c0 = stacks[6 * 3600 + 1], stacks[6 * 3600]
    m = min(c1.size, c0.size)
    # Compare on a common lag axis around zero, which is what anyone interprets.
    half = min(c1.size // 2, c0.size // 2) - 1
    w1 = c1[c1.size // 2 - half: c1.size // 2 + half]
    w0 = c0[c0.size // 2 - half: c0.size // 2 + half]
    w1n = (w1 - w1.mean()) / (w1.std() + 1e-300)
    w0n = (w0 - w0.mean()) / (w0.std() + 1e-300)
    r_full = float(np.corrcoef(w1, w0)[0, 1])
    rel = float(np.linalg.norm(w1 - w0) / np.linalg.norm(w1))
    lag = int(np.argmax(np.correlate(w1n, w0n, mode="same")) - half)
    res["agreement"] = {
        "pearson_r": r_full,
        "relative_l2": rel,
        "lag_samples": lag,
        "snr_21601": res["variants"][str(6 * 3600 + 1)]["snr"],
        "snr_21600": res["variants"][str(6 * 3600)]["snr"],
        "peak_lag_difference_s": abs(res["variants"][str(6 * 3600 + 1)]["peak_lag_s"]
                                     - res["variants"][str(6 * 3600)]["peak_lag_s"]),
        "adama_matlab_vs_python_median": 1.76e-3,
        "adama_matlab_vs_python_p90": 2.62e-2,
    }
    log("=" * 70)
    log("AGREEMENT between the two window lengths, on the time-domain NCF:")
    log("  pearson r            {:.6f}".format(r_full))
    log("  relative L2          {:.3e}".format(rel))
    log("  lag offset           {} samples".format(lag))
    log("  SNR                  {:.2f} vs {:.2f}".format(
        res["agreement"]["snr_21601"], res["agreement"]["snr_21600"]))
    log("  peak-lag difference  {:.1f} s".format(res["agreement"]["peak_lag_difference_s"]))
    log("  for scale, Python-vs-MATLAB across ADAMA's 363 pairs: median 1.76e-3, "
        "p90 2.62e-2")

    np.savez_compressed(os.path.join(a.out, "winlen_stacks.npz"),
                        n21601=c1, n21600=c0, dist_km=dist, days=np.array(sc))
    with open(os.path.join(a.out, "winlen_check.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True)
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
