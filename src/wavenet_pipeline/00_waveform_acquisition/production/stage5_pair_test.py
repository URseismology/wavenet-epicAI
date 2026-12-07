#!/usr/bin/env python
"""STAGE 5's few-pair test: does the delivered corpus actually produce an NCF?

THE PI ASKED FOR A FEW PAIRS, NOT A CAMPAIGN. Stage 5's last DECISION question is "is this
network good enough to do science with yet". Every other number in Stage 5 and Stage 7 is
metadata about the corpus; none of them shows a surface wave. This reads the actual bytes
for a handful of pairs spanning the real distance regimes and asks whether a coherent
arrival emerges at a plausible group velocity.

THIS IS NOT STAGE 8 AND NOT FastMSPEC. It is a deliberately ordinary time-domain NCF --
6 h windows, spectral whitening, running-absolute-mean normalisation, stack -- precisely so
that what it demonstrates is a property of the DATA and not of the production algorithm,
which is not built yet. Reproducing it under FastMSPEC is Stage 8's business.

IT ALSO MEASURES THE DILUTION, which is the point of doing it now. Every pair is stacked
TWICE from the same windows:

    counted   every window in a day the index calls present is stacked and counted,
              which is exactly what FastMSPEC does today -- `coh_num` is `coh.shape[1]`,
              the raw trace count, so a window of zeros divides the stack without adding
              to it.
    gated     only windows where BOTH stations clear a fill floor are counted.

The ratio of the two SNRs is the cost of not having a fill column, measured on real pairs
rather than inferred from the fill histogram.

BOUNDED BY CONSTRUCTION (rule 13): a fixed pair list and `--days` days per pair, sampled
evenly across the shared span so the result is not a property of one season.

    stage5_pair_test.py --pairs DIR/pairs_effective.parquet --out DIR [--days 200]
"""
import argparse
import json
import os
import time
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np
import pandas as pd

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
CONS = os.path.join(S6, "consolidated")
SPD = 86400
WIN_H = 6.0
MAX_LAG_S = 6000               # +/-6000 s: a 20,000 km path at ~3.5 km/s needs ~5,700 s
WHITEN_BAND = (0.005, 0.2)     # 5-200 s, the useful band at 1 sps for these path lengths
BANDS = {"10-40s": (1.0 / 40, 1.0 / 10), "40-150s": (1.0 / 150, 1.0 / 40)}
VEL_SIGNAL = (2.0, 4.5)        # km/s window where a surface wave must arrive
VEL_NOISE_MAX = 1.2            # km/s: everything slower than this is the noise reference
RAM_WIN = 128                  # running-absolute-mean half-width, samples

# The PI's candidates (stage_7_pair_job_index.md, OPEN QUESTIONS 5). The first three are
# named; the last two are defined by regime and chosen by query, so the choice is recorded
# rather than guessed.
NAMED = [("CI.ISA", "CI.VTV", "shortest well-sampled path"),
         ("CH.SLE", "G.SSB", "longest overlap in the corpus"),
         ("G.DRV", "PS.SYO", "hub-hub, polar")]
REGIMES = [((3000.0, 5000.0), "median-regime workhorse"),
           ((15000.0, 21000.0), "antipodal stress case")]


def log(m):
    print("[pt] {}".format(m), flush=True)


def open_station(key):
    """(h5 file, group, {slotZ channel: dataset}, coverage bits per channel)."""
    p = os.path.join(CONS, key + ".h5")
    f = h5py.File(p, "r", locking=False)
    G = f[[k for k in f.keys() if not k.startswith("_")][0]]
    cov = G["_coverage"]
    zch = sorted(c for c in G if not c.startswith("_") and c[-1].upper() == "Z"
                 and c in cov)
    return f, G, zch, cov


def best_vertical(G, zch, cov):
    """The vertical channel with the most present days. A station can hold BHZ and HHZ;
    a correlation reads one of them, so pick the one with the most data rather than
    unioning them (which would promise days no single channel has)."""
    best, bits, sr = None, None, 1.0
    for ch in zch:
        b = cov[ch][:].astype(bool)
        if best is None or b.sum() > bits.sum():
            best, bits = ch, b
            sr = float(G[ch].attrs.get("sampling_rate", 1.0) or 1.0)
    return best, bits, sr


def ram_normalise(x, half):
    """Running-absolute-mean normalisation -- the standard earthquake suppressor. Keeps
    the waveform's shape where it is quiet and flattens it where a transient dominates."""
    a = np.abs(x)
    k = np.ones(2 * half + 1) / (2 * half + 1)
    w = np.convolve(a, k, mode="same")
    m = np.median(w[w > 0]) if np.any(w > 0) else 1.0
    w = np.where(w > 1e-12 * max(m, 1e-30), w, np.inf)
    return x / w


def whiten(X, freqs, band):
    amp = np.abs(X)
    m = (freqs >= band[0]) & (freqs <= band[1])
    ref = np.median(amp[m]) if np.any(m & (amp > 0)) else 1.0
    out = np.where(amp > 1e-12 * max(ref, 1e-30), X / np.maximum(amp, 1e-30), 0.0)
    taper = np.zeros_like(freqs)
    taper[m] = 1.0
    # cosine shoulders so the band edges do not ring into the correlation
    for lo, hi, up in ((band[0] * 0.5, band[0], True), (band[1], band[1] * 1.5, False)):
        s = (freqs > lo) & (freqs < hi)
        if np.any(s):
            t = (freqs[s] - lo) / max(hi - lo, 1e-12)
            taper[s] = 0.5 * (1 - np.cos(np.pi * t)) if up else 0.5 * (1 + np.cos(np.pi * t))
    return out * taper


def pair_stack(ka, kb, days_cap, fill_floor, maxlag_s):
    """Correlate one pair. Returns the two stacks and the bookkeeping behind them."""
    fa, Ga, za, cva = open_station(ka)
    fb, Gb, zb, cvb = open_station(kb)
    try:
        cha, ba, sra = best_vertical(Ga, za, cva)
        chb, bb, srb = best_vertical(Gb, zb, cvb)
        if cha is None or chb is None:
            return None
        if abs(sra - srb) > 1e-9:
            return {"error": "sampling rates differ: {} vs {}".format(sra, srb)}
        sr = sra
        spd = int(round(SPD * sr))
        L = min(ba.size, bb.size)
        shared = np.flatnonzero(ba[:L] & bb[:L])
        if shared.size == 0:
            return {"error": "no shared vertical day"}
        # Evenly spaced across the whole shared span, so the answer is not one season's.
        sel = shared if shared.size <= days_cap else shared[
            np.unique(np.linspace(0, shared.size - 1, days_cap).astype(int))]

        nwin_len = int(round(WIN_H * 3600 * sr))
        step = nwin_len // 2
        nlag = int(round(maxlag_s * sr))
        nfft = 1
        while nfft < 2 * nwin_len:
            nfft *= 2
        freqs = np.fft.rfftfreq(nfft, d=1.0 / sr)

        acc = {"counted": np.zeros(nfft), "gated": np.zeros(nfft)}
        num = {"counted": 0, "gated": 0}
        fills = []
        da, db = Ga[cha], Gb[chb]
        for d in sel:
            lo = int(d) * spd
            xa = np.asarray(da[lo:lo + spd], dtype=np.float64)
            xb = np.asarray(db[lo:lo + spd], dtype=np.float64)
            if xa.size < spd or xb.size < spd:
                n = min(xa.size, xb.size)
                xa, xb = xa[:n], xb[:n]
            fills.append((np.count_nonzero(xa) / spd, np.count_nonzero(xb) / spd))
            for s in range(0, max(xa.size - nwin_len + 1, 0), step):
                wa, wb = xa[s:s + nwin_len], xb[s:s + nwin_len]
                fw_a = np.count_nonzero(wa) / nwin_len
                fw_b = np.count_nonzero(wb) / nwin_len
                use = (fw_a >= fill_floor) and (fw_b >= fill_floor)
                # "counted" is what the pipeline does today: the window is stacked and
                # counted whatever it holds. An empty window contributes zero and still
                # divides.
                if fw_a > 0 and fw_b > 0:
                    ta = wa - wa.mean()
                    tb = wb - wb.mean()
                    tap = np.hanning(nwin_len)
                    ta = ram_normalise(ta * tap, RAM_WIN)
                    tb = ram_normalise(tb * tap, RAM_WIN)
                    Xa = whiten(np.fft.rfft(ta, nfft), freqs, WHITEN_BAND)
                    Xb = whiten(np.fft.rfft(tb, nfft), freqs, WHITEN_BAND)
                    cc = np.fft.irfft(np.conj(Xa) * Xb, nfft)
                else:
                    cc = np.zeros(nfft)
                acc["counted"] += cc
                num["counted"] += 1
                if use:
                    acc["gated"] += cc
                    num["gated"] += 1

        out = {"sta_a": ka, "sta_b": kb, "chan_a": cha, "chan_b": chb,
               "sampling_rate": sr, "shared_days_total": int(shared.size),
               "days_used": int(sel.size), "nwin_len": nwin_len, "nlag": nlag,
               "n_windows_counted": num["counted"], "n_windows_gated": num["gated"],
               "fill_floor": fill_floor,
               "mean_day_fill_a": float(np.mean([f[0] for f in fills])),
               "mean_day_fill_b": float(np.mean([f[1] for f in fills]))}
        stacks = {}
        for k in ("counted", "gated"):
            if num[k] == 0:
                stacks[k] = np.zeros(2 * nlag + 1)
                continue
            full = acc[k] / num[k]
            # rfft/irfft puts negative lags at the end; roll into a symmetric lag axis
            stacks[k] = np.concatenate((full[-nlag:], full[:nlag + 1]))
        return out, stacks, sr, nlag
    finally:
        fa.close()
        fb.close()


def band_snr(stack, sr, nlag, dist_km, band):
    """Peak-to-RMS SNR of the surface-wave window after band-limiting the stack.

    THE NOISE WINDOW HAS TO BE CHOSEN, NOT ASSUMED. The natural reference is the coda
    beyond the surface wave -- lags slower than `VEL_NOISE_MAX`. For an antipodal path that
    window does not exist inside +/-6000 s (20,000 km at 1.2 km/s is 16,667 s), and the
    first version of this returned NaN for exactly the pair that most needed measuring.
    So when the late window is unavailable the PRE-ARRIVAL window is used instead: lags
    faster than the fastest plausible surface wave, which for a long path is thousands of
    seconds wide. Which one was used is REPORTED, because they are not the same reference.
    """
    n = stack.size
    X = np.fft.rfft(stack)
    f = np.fft.rfftfreq(n, d=1.0 / sr)
    X[(f < band[0]) | (f > band[1])] = 0
    y = np.fft.irfft(X, n)
    lag = (np.arange(n) - nlag) / sr
    t_hi = dist_km / VEL_SIGNAL[0]
    t_lo = dist_km / VEL_SIGNAL[1]
    sig = (np.abs(lag) >= t_lo) & (np.abs(lag) <= t_hi)
    noi = np.abs(lag) >= dist_km / VEL_NOISE_MAX
    which = "late_coda"
    if noi.sum() < 50:
        # pre-arrival: faster than the fastest surface wave, and clear of the zero-lag
        # peak, which is an autocorrelation artefact and not noise.
        noi = (np.abs(lag) >= 300.0) & (np.abs(lag) <= 0.75 * t_lo)
        which = "pre_arrival"
    if not sig.any() or noi.sum() < 50:
        return float("nan"), float("nan"), float("nan"), "none_available"
    rms = float(np.sqrt(np.mean(y[noi] ** 2)))
    pk = float(np.max(np.abs(y[sig])))
    at = float(lag[sig][int(np.argmax(np.abs(y[sig])))])
    vel = dist_km / abs(at) if at != 0 else float("nan")
    return (pk / rms if rms > 0 else float("nan")), vel, at, which


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=200)
    ap.add_argument("--fill-floor", type=float, default=0.9)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()

    pr = pd.read_parquet(a.pairs)
    key = {}
    for _, r in pr.iterrows():
        key[(r.sta_a, r.sta_b)] = r
        key[(r.sta_b, r.sta_a)] = r

    chosen = []
    for x, y, why in NAMED:
        r = key.get((x, y))
        if r is None:
            log("NAMED PAIR NOT IN THE PAIR TABLE: {} - {}".format(x, y))
            chosen.append({"sta_a": x, "sta_b": y, "why": why, "in_table": False})
            continue
        chosen.append({"sta_a": r.sta_a, "sta_b": r.sta_b, "why": why, "in_table": True,
                       "shared_days_Z": int(r.shared_days_Z),
                       "dist_km": float(r.dist_km)})
    # The regime pairs are picked by query, but NOT by shared days alone: taking the
    # maximum put G.DRV -- the corpus's biggest hub -- in three of five pairs, which tests
    # one station's data three times and calls it five pairs. Stations already chosen are
    # excluded so each regime is an independent observation.
    used = {c["sta_a"] for c in chosen} | {c["sta_b"] for c in chosen}
    for (lo, hi), why in REGIMES:
        m = pr[(pr.dist_km >= lo) & (pr.dist_km < hi)
               & ~pr.sta_a.isin(used) & ~pr.sta_b.isin(used)]
        if not len(m):
            log("no pair in regime {}-{} km clear of already-chosen stations".format(lo, hi))
            continue
        r = m.loc[m.shared_days_Z.idxmax()]
        used |= {r.sta_a, r.sta_b}
        chosen.append({"sta_a": r.sta_a, "sta_b": r.sta_b, "why": why, "in_table": True,
                       "shared_days_Z": int(r.shared_days_Z),
                       "dist_km": float(r.dist_km)})

    results = []
    npz = {}
    for c in chosen:
        ka, kb = c["sta_a"], c["sta_b"]
        log("--- {} - {}  ({}) ---".format(ka, kb, c["why"]))
        if not os.path.exists(os.path.join(CONS, ka + ".h5")) or \
           not os.path.exists(os.path.join(CONS, kb + ".h5")):
            c["error"] = "product missing on disk"
            results.append(c)
            continue
        try:
            got = pair_stack(ka, kb, a.days, a.fill_floor, MAX_LAG_S)
        except Exception as e:
            c["error"] = "{}: {}".format(type(e).__name__, e)
            results.append(c)
            log("  ERROR " + c["error"])
            continue
        if got is None or isinstance(got, dict):
            c.update(got or {"error": "no vertical channel"})
            results.append(c)
            continue
        info, stacks, sr, nlag = got
        c.update(info)
        dist = c.get("dist_km", float("nan"))
        for k in ("counted", "gated"):
            for bn, bd in BANDS.items():
                s, v, t, which = band_snr(stacks[k], sr, nlag, dist, bd)
                c["snr_{}_{}".format(k, bn)] = round(float(s), 3) if s == s else None
                c["vel_{}_{}".format(k, bn)] = round(float(v), 3) if v == v else None
                c["lag_{}_{}".format(k, bn)] = round(float(t), 1) if t == t else None
                c["noiseref_{}_{}".format(k, bn)] = which
            npz["{}__{}__{}".format(ka, kb, k)] = stacks[k].astype(np.float32)
        npz["{}__{}__lag".format(ka, kb)] = ((np.arange(stacks["counted"].size) - nlag)
                                             / sr).astype(np.float32)
        dil = (c["n_windows_gated"] / max(c["n_windows_counted"], 1))
        c["gated_window_fraction"] = round(dil, 4)
        log("  windows {} counted / {} gated ({:.1%}); "
            "SNR 10-40s counted {} gated {}".format(
                c["n_windows_counted"], c["n_windows_gated"], dil,
                c.get("snr_counted_10-40s"), c.get("snr_gated_10-40s")))
        results.append(c)

    np.savez_compressed(os.path.join(a.out, "pair_test_stacks.npz"), **npz)
    res = {"built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "days_cap": a.days, "fill_floor": a.fill_floor,
           "window_hours": WIN_H, "max_lag_s": MAX_LAG_S,
           "whiten_band_hz": list(WHITEN_BAND), "bands": {k: list(v) for k, v in
                                                          BANDS.items()},
           "signal_velocity_km_s": list(VEL_SIGNAL), "noise_slower_than_km_s":
               VEL_NOISE_MAX,
           "pairs": results, "elapsed_s": round(time.time() - t0, 1)}
    with open(os.path.join(a.out, "pair_test.json"), "w") as f:
        json.dump(res, f, indent=2, sort_keys=True, default=str)
    print(json.dumps(res, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
