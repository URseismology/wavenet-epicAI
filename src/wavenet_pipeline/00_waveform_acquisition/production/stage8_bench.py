#!/usr/bin/env python
"""How long does the dense era actually take? Measured on a real day, not estimated.

WHY MEASURED. This project has already paid for a cost estimate scaled from an aggregate:
BL.TRMB was predicted at 7 hours and took 3 minutes, because 97 GB of source held only 850
days. The handoff lists it under "traps that have already cost time". So this opens the
densest day in the corpus, does the real day-major work on it, and reports what it cost.

THREE THINGS IT MEASURES, and they scale differently, which is the whole point:

  READ        per DAY   -- the 167x argument's denominator; day-major reads each active
                           station once
  TRANSFORM   per (station, day) -- the hoisted multitaper, O(n_stations)
  CORRELATE   per (pair, window) -- O(C(n,2)), and the only term that grows quadratically

A chunk's cost is then read x days + transform x station-days + correlate x pair-days x
windows, and every one of those three counts is already in `day_jobs.parquet` exactly. No
extrapolation from an average is needed.

IT ALSO CHECKS THE WINDOW LENGTH, WHICH MAY BE THE CHEAPEST SPEED-UP AVAILABLE.
FastMSPEC's `build_windows` returns `win_length + 1` samples -- 21,601 at 6 h / 1 Hz --
because the MATLAB it was translated from used an inclusive `pts_begin:pts_end` range.
21,601 is PRIME, so every FFT of that length falls back to Bluestein's algorithm, and the
inner cross-spectrum takes two FFTs of 2N = 43,202 per trace per pair. 21,600 factors as
2^5 x 3^3 x 5^2. The ratio between them is measured here rather than assumed; it is a
decision for the PI either way, because dropping the sample is a deviation from the
reference implementation.

    stage8_bench.py --pairs 300 --out DIR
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

from ccf_pipeline.crosscorr_mtc import _coherency_stack          # noqa: E402
from ccf_pipeline.fast_cross_spectrum import _complex_floor      # noqa: E402
from thomson_multitaper import FastMultitaper                    # noqa: E402

from stage6_index import S6                                      # noqa: E402

RUN = "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current"
ADAMA = "/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch"
WBAND_NW = 22.21          # ADAMA's TARGET_NW; wband = NW / n_samples
CUTOFF, EPSILON = 1 - 1e-5, 1e-5
SPD = 86400
WINDOW_HOURS = 6.0


def log(m):
    print("[bench] {}".format(m), flush=True)


def factor(n):
    f, d, m = [], 2, n
    while d * d <= m:
        while m % d == 0:
            f.append(d)
            m //= d
        d += 1
    if m > 1:
        f.append(m)
    return f


def build_windows_from_day(x, window_hours=WINDOW_HOURS, dt=1.0, inclusive=True):
    """FastMSPEC's `build_windows` for one full day already on the grid.

    `inclusive` reproduces the MATLAB `pts_begin:pts_end` range (win_length + 1 samples).
    False drops the final sample, giving a highly-composite length.
    """
    win = int(window_hours * 3600 / dt)
    nwin = int(np.floor(24 / window_hours)) * 2 - 1
    n = win + 1 if inclusive else win
    out = np.zeros((nwin, n))
    for i in range(nwin):
        b = int(win * 0.5 * i)
        e = b + n
        if e > x.size:
            b, e = x.size - n, x.size
        out[i] = x[b:e]
    return out


class StationTransform(object):
    """The hoisted per-station half of `fast_spectrum_batch`."""

    def __init__(self, fmtse, x):
        self.fmtse = fmtse
        n = fmtse.n
        self.n, self.l = n, 2 * n
        self.fx = np.fft.fft(x, n=self.l, axis=0)
        sx = fmtse.S[:, None, :] * x[:, :, None]
        self.mmat = np.fft.fft(sx, n=n, axis=0)[: n // 2 + 1]
        self.auto = None


def combine(tx, ty, auto):
    fm = tx.fmtse
    n, l = tx.n, tx.l
    vec_sinc = np.concatenate([[2 * fm.w], fm.vec_half_sinc,
                               np.zeros(l - 2 * n + 1), fm.vec_half_sinc[::-1]])
    fxy = tx.fx * np.conj(ty.fx)
    z0 = np.fft.ifft(np.fft.fft(fxy, n=l, axis=0) * vec_sinc[:, None], n=l, axis=0)
    if l > n:
        z0 = z0[0:: l // n]
    z0 = z0[: n // 2 + 1]
    eig = tx.mmat * np.conj(ty.mmat)
    ip = fm.index_plus
    z = (z0 + eig[:, :, ip].sum(axis=2) - eig[:, :, ~ip].sum(axis=2)) / fm.K
    return _complex_floor(z, np.finfo(float).eps) if auto else z


def autospec(t):
    if t.auto is None:
        t.auto = combine(t, t, auto=True)
    return t.auto


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=int, default=300)
    ap.add_argument("--max-stations", type=int, default=0, help="0 = all active that day")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    res = {}

    # ---- 0. the ADAMA reference run -------------------------------------------------------
    log("=" * 70)
    log("0. ADAMA reference (prior FastMSPEC production run on this cluster)")
    mp = os.path.join(ADAMA, "manifest.csv")
    if os.path.exists(mp):
        man = pd.read_csv(mp)
        g = man.groupby("technique")
        ad = {}
        for tech, sub in g:
            ad[tech] = {
                "n_pairs": int(len(sub)),
                "runtime_s_median": float(sub.runtime_s.median()),
                "runtime_s_p90": float(np.percentile(sub.runtime_s.dropna(), 90)),
                "converged_pct": float(100 * sub.converged.astype(str).eq("True").mean()),
            }
            if sub.matlab_rel_l2_error.notna().any():
                e = sub.matlab_rel_l2_error.dropna()
                ad[tech]["matlab_rel_l2_error"] = {
                    "median": float(e.median()), "p90": float(np.percentile(e, 90)),
                    "max": float(e.max()), "n": int(len(e))}
            if sub.matlab_coh_num.notna().any():
                ad[tech]["coh_num_median"] = float(sub.matlab_coh_num.median())
            log("  {:<14} n={:<5} runtime median {:>8.1f}s  p90 {:>8.1f}s  converged {:>5.1f}%"
                .format(tech, len(sub), sub.runtime_s.median(),
                        np.percentile(sub.runtime_s.dropna(), 90),
                        100 * sub.converged.astype(str).eq("True").mean()))
        res["adama"] = ad
        fm = man[man.technique == "FastMspec"]
        if fm.matlab_rel_l2_error.notna().any():
            e = fm.matlab_rel_l2_error.dropna()
            log("  FastMspec vs MATLAB: rel L2 median {:.3e}  p90 {:.3e}  max {:.3e}"
                .format(e.median(), np.percentile(e, 90), e.max()))

    # ---- 1. the window length ------------------------------------------------------------
    log("=" * 70)
    log("1. WINDOW LENGTH: 21,601 is prime; 21,600 is not")
    win = int(WINDOW_HOURS * 3600)
    timings = {}
    for n in (win + 1, win):
        f = factor(n)
        x = np.random.default_rng(0).standard_normal((n, 7))
        np.fft.fft(x, n=2 * n, axis=0)                      # warm
        t0 = time.time()
        for _ in range(3):
            np.fft.fft(x, n=2 * n, axis=0)
        dt = (time.time() - t0) / 3
        timings[n] = dt
        log("  N={:,}  factors {:<28} fft(2N) on 7 traces: {:.4f}s".format(
            n, "x".join(map(str, f[:6])) + ("..." if len(f) > 6 else ""), dt))
    speedup = timings[win + 1] / timings[win] if timings[win] > 0 else None
    log("  -> dropping ONE sample would make the inner FFT {:.1f}x faster".format(speedup))
    res["window_length"] = {
        "n_inclusive": win + 1, "n_composite": win,
        "n_inclusive_is_prime": len(factor(win + 1)) == 1,
        "fft_s_inclusive": timings[win + 1], "fft_s_composite": timings[win],
        "speedup_if_dropped": speedup,
        "caveat": "dropping the sample deviates from the MATLAB reference "
                  "(pts_begin:pts_end is inclusive). A decision, not an optimisation.",
    }

    # ---- 2. the densest real day ----------------------------------------------------------
    log("=" * 70)
    log("2. THE DENSEST DAY IN THE CORPUS, read day-major")
    jobs = pd.read_parquet(os.path.join(RUN, "day_jobs.parquet"))
    d = int(jobs.loc[jobs.n_active_that_day.idxmax(), "day_index"])
    day = jobs[jobs.day_index == d].sort_values("station").reset_index(drop=True)
    if a.max_stations:
        day = day.head(a.max_stations)
    log("  day_index {} ({}) -- {} active stations".format(
        d, day.date.iloc[0], len(day)))

    t0 = time.time()
    traces, missing = {}, 0
    for r in day.itertuples():
        p = os.path.join(S6, "consolidated", r.station + ".h5")
        try:
            with h5py.File(p, "r", locking=False) as f:
                g = [x for x in f.keys() if not x.startswith("_")][0]
                ds = f[g][r.channel]
                lo, hi = d * SPD, min((d + 1) * SPD, ds.shape[0])
                x = np.zeros(SPD)
                if hi > lo:
                    seg = ds[lo:hi]
                    x[: seg.size] = seg
                traces[r.station] = x
        except Exception as e:
            missing += 1
            log("    miss {}: {}".format(r.station, type(e).__name__))
    t_read = time.time() - t0
    gb = len(traces) * SPD * 8 / 1e9
    log("  READ {} stations in {:.1f}s  ({:.2f} GB in memory, {:.0f} MB/s effective)"
        .format(len(traces), t_read, gb, gb * 1000 / max(t_read, 1e-9)))

    # ---- 3. hoisted transform -------------------------------------------------------------
    log("=" * 70)
    log("3. HOISTED TRANSFORM, once per station")
    names = sorted(traces)
    n_samples = win + 1
    wb = WBAND_NW / n_samples
    t0 = time.time()
    fmtse = FastMultitaper(n_samples, wb, CUTOFF, EPSILON)
    t_fm = time.time() - t0
    log("  FastMultitaper(N={:,}, NW={}) built in {:.1f}s -- K={}, r={} tapers".format(
        n_samples, WBAND_NW, t_fm, fmtse.K, fmtse.r))

    t0 = time.time()
    tr = {}
    for s in names:
        w = build_windows_from_day(traces[s])
        tr[s] = StationTransform(fmtse, w.T.copy())
    t_tx = time.time() - t0
    per_tx = t_tx / max(len(names), 1)
    mem = len(names) * (n_samples // 2 + 1) * 7 * fmtse.r * 16 / 1e9
    log("  {} transforms in {:.1f}s  ({:.3f}s each); mmat working set {:.2f} GB"
        .format(len(names), t_tx, per_tx, mem))

    # ---- 4. correlate -----------------------------------------------------------------
    log("=" * 70)
    log("4. CORRELATE, per pair")
    rng = np.random.default_rng(7)
    idx = [(i, j) for i in range(len(names)) for j in range(i + 1, len(names))]
    sample = [idx[k] for k in rng.choice(len(idx), min(a.pairs, len(idx)), replace=False)]
    for s in names[: min(8, len(names))]:
        autospec(tr[s])                                     # warm the auto cache
    t0 = time.time()
    for i, j in sample:
        ta, tb = tr[names[i]], tr[names[j]]
        sxx, syy = autospec(tb), autospec(ta)
        sxy = combine(tb, ta, auto=False)
        _coherency_stack(sxx, syy, sxy, n_samples)
    t_corr = time.time() - t0
    per_pair = t_corr / len(sample)
    log("  {} pairs in {:.1f}s  -> {:.4f}s per pair-day ({} windows)".format(
        len(sample), t_corr, per_pair, 7))

    # ---- 5. extrapolate, from day_jobs's own counts ---------------------------------------
    log("=" * 70)
    log("5. THE DENSE ERA, costed from day_jobs (no averaging)")
    per_day = jobs.drop_duplicates("day_index")[
        ["day_index", "chunk", "n_active_that_day", "n_wanted_pairs_that_day"]]
    rows = []
    for ch, sub in per_day.groupby("chunk"):
        if ch < 0:
            continue
        nd = len(sub)
        nsd = int(sub.n_active_that_day.sum())
        npd = int(sub.n_wanted_pairs_that_day.sum())
        cpu_h = (nd * t_read + nsd * per_tx + npd * per_pair) / 3600.0
        rows.append({"chunk": int(ch), "days": nd, "station_days": nsd,
                     "pair_days": npd, "cpu_hours": round(cpu_h, 1),
                     "date_first": jobs[jobs.chunk == ch].date.min(),
                     "date_last": jobs[jobs.chunk == ch].date.max()})
    ct = pd.DataFrame(rows)
    tot = ct.cpu_hours.sum()
    log("  per chunk: median {:.0f} CPU-h, max {:.0f} CPU-h".format(
        ct.cpu_hours.median(), ct.cpu_hours.max()))
    log("  WHOLE CORPUS: {:,.0f} CPU-hours = {:,.0f} CPU-days".format(tot, tot / 24))
    for cores in (24, 96, 192, 384):
        log("    at {:>3} cores, perfectly parallel: {:>6.1f} h wall".format(
            cores, tot / cores))
    dense = ct[ct.date_first >= "2005-01-01"]
    log("  THE DENSE ERA (chunks starting >= 2005): {} chunks, {:,.0f} CPU-hours".format(
        len(dense), dense.cpu_hours.sum()))
    ct.to_csv(os.path.join(a.out, "chunk_cost.csv"), index=False)

    res.update({
        "day_index": d, "date": str(day.date.iloc[0]),
        "n_active": int(len(day)), "n_read": len(traces), "n_missing": missing,
        "seconds_read_day": t_read, "gb_in_memory": gb,
        "seconds_fastmultitaper_build": t_fm,
        "seconds_per_station_transform": per_tx,
        "mmat_working_set_gb_full_day": mem,
        "seconds_per_pair_day": per_pair,
        "n_samples": n_samples, "windows_per_day": 7,
        "fastmspec_K": int(fmtse.K), "fastmspec_r": int(fmtse.r),
        "nw": WBAND_NW,
        "total_cpu_hours": float(tot),
        "dense_era_cpu_hours": float(dense.cpu_hours.sum()),
        "chunk_cost_csv": os.path.join(a.out, "chunk_cost.csv"),
    })
    with open(os.path.join(a.out, "stage8_bench.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True)
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
