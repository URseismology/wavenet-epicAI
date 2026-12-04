#!/usr/bin/env python
"""
Orchestrator: one SLURM array task = one station's full download -> preprocess ->
package pipeline. This is the "actor" the master (master.py) fans out across the fixed
2,000-station network (metadata3/fps_stations.csv, locked -- never regenerate).

Pipeline logic (download restrictions, response removal, Nyquist guard, HDF5 schema) is
the exact verified logic from ../rover_download/mdl_bluehive_quicktest.py (confirmed
correct against ADAMA's independent reference, correlation 0.9523 -- see
docs/ncf_pipeline_stages/hdf5_schema.md). This file generalizes it: configurable
root/manifest instead of hardcoded paths, zero-padded idx for a 4-digit station count,
and idempotent skip-if-already-packaged so a re-submitted array (crash recovery, adding
stragglers) doesn't redo finished work.

Env vars (set by orchestrator.slurm, not hardcoded, so the same script serves both a
small sanity-check root and the eventual full-2000 production root):
    WAVENET_PROD_ROOT     scratch root, e.g. /scratch/tolugboj_lab/wavenet_ncf_production
    WAVENET_STATIONS_CSV  path to the station manifest (defaults to ROOT/manifest/fps_stations.csv)

Download window (PI, 2026-09-24): full available history for every station, not a
connectivity-gated subset -- "the goal is to get all the data." DOWNLOAD_START/END below
are the outer bound (the full plausible modern seismic-archive era); the actual
per-station year LOOP is bounded to that station's own real deployment span from the
key index (station_summary.csv), not the full 1970-2026 range for every station --
see "download" section below for why this was a real, not theoretical, fix. Channel
selection (BH?/LH?) is unchanged from verification.
"""
import atexit
import os
import random
import re
import sys
import time
import json
from collections import defaultdict, OrderedDict

import h5py
import numpy as np
import pandas as pd
from obspy import UTCDateTime, read, read_inventory
from obspy.clients.fdsn.mass_downloader import Restrictions, MassDownloader, RectangularDomain
from obspy.core.inventory import PolynomialResponseStage
from obspy.signal.util import _npts2nfft
from obspy.signal.invsim import cosine_taper, cosine_sac_taper, invert_spectrum

from lockutil import scratch_quota, acquire_station_lock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "rover_download"))
from build_master_h5 import write_channel_day, align_to_integer_second  # schema v2 absolute-grid writer

ROOT = os.environ["WAVENET_PROD_ROOT"]
STATIONS_CSV = os.environ.get("WAVENET_STATIONS_CSV", os.path.join(ROOT, "manifest", "fps_stations.csv"))

# Full available history (PI, 2026-09-24) -- 1970 predates any station in the real key
# index (earliest confirmed start 1982, station_summary.csv), so this is a safe lower
# bound, not a guess. Upper bound is capped to the END of yesterday, not the literal
# current instant (PI, 2026-09-24) -- avoids requesting a partial "today" that most
# providers haven't finished ingesting/replicating yet, which would just come back empty
# or truncated rather than actually getting today's data.
DOWNLOAD_START = UTCDateTime(os.environ.get("WAVENET_START", "1970-01-01"))
DOWNLOAD_END = (UTCDateTime(os.environ["WAVENET_END"]) if "WAVENET_END" in os.environ
                else UTCDateTime(UTCDateTime.now().date) - 1)  # default: midnight today, minus 1s -> end of yesterday

# [PATCH 6] Per-run overrides (defaults reproduce the previous hard-coded behaviour exactly):
#   WAVENET_START / WAVENET_END      download + processing window (ISO date/time)
#   WAVENET_CHANNELS                 obspy channel selector, default "LH?,MH?,BH?,SH?,HH?,EH?"
#   WAVENET_CHANNEL_PRIORITIES       comma list, default "LH?,MH?,BH?,SH?,HH?,EH?"
#   WAVENET_LOCATION_PRIORITIES      comma list, default "*" (accept every location code)
#   WAVENET_SKIP_DOWNLOAD=1          reprocess raw files already in scratch_work/ (no network)
#   WAVENET_SKIP_PACKAGE=1           download only; stop once raw SEED is on disk
#   WAVENET_DAY_START / _DAY_END     'YYYYMMDD' inclusive; process only these days (parallel date-range chunks)
#   WAVENET_TAPER_PCT                per-end taper fraction applied to every processed day, default 0.05
#
# Channel defaults widened 2026-09-30 after auditing the 954 stations that returned nothing.
# 312 of them HAVE a real seismometer that "BH?,LH?" simply never asked for (HH 659, EH 90,
# SH 52, MH 31, CH 17 occurrences). Every band listed here is a high-gain seismometer (2nd
# SEED char 'H') sampling at >= 1 Hz, ordered cheapest-first.
#
# Two rules are encoded in that order, both from the PI (2026-09-30):
#   * "always choose the channels with lowest sample rate" -- the product is 1 Hz and
#     response-removal cost scales with sampling rate, so LH before BH before HH.
#   * the list FLOORS at LH (1 Hz) because Nyquist must stay >= 0.5 Hz for the 0.4 Hz
#     lowpass. VH?/UH? are genuine high-gain seismometers at 0.1/0.01 Hz and are excluded
#     for exactly that reason -- selecting them would silently destroy the target band.
# Low-gain seismometers (?L?), accelerometers (?N?) and the state-of-health families
# (VM mass position, LOG, ACE, Q*) are deliberately absent.
CHANNELS = os.environ.get("WAVENET_CHANNELS", "LH?,MH?,BH?,SH?,HH?,EH?")
CHANNEL_PRIORITIES = os.environ.get(
    "WAVENET_CHANNEL_PRIORITIES", "LH?,MH?,BH?,SH?,HH?,EH?").split(",")
# Accept EVERY location code. The previous hard-coded ["", "00", "10"] silently discarded
# real instruments: in a 25-station sample of the "should have worked" category, 10 had ALL
# their location codes outside that set (observed 01, 02, 30, 31, 32). Multiple location
# codes usually mean several sensors at one site (different depths), not junk -- PI,
# 2026-09-30. This is strictly more permissive, so it can only ever add data.
LOCATION_PRIORITIES = os.environ.get("WAVENET_LOCATION_PRIORITIES", "*").split(",")
# Length of ONE download request, in days. Must match the checkpoint granularity (1 day).
# Anything longer silently returns a fraction of the days asked for -- see the measured
# table at the download loop. Configurable only so the tradeoff can be re-measured, never
# to be raised without re-running that measurement.
WINDOW_DAYS = int(os.environ.get("WAVENET_DOWNLOAD_WINDOW_DAYS", "1"))
# Concurrent connections THIS task opens to a provider. obspy's default is 3, and that
# multiplier was invisible to us: an array at %23 was not 23 connections but 69.
#
# EarthScope publishes the limit -- "no more than 5 concurrent connections to any combination
# of web services" and "no more than 10 connections per second", enforced by TCP RESET
# (ds.iris.edu/ds/nodes/dmc/services/usage/). The R-1 validation ran 69 and drew 20x HTTP 503
# plus 19x 429, delivering 0.70x of what we already held; the same code at 3 connections
# delivered 97% of a station's span with 3 errors in total.
#
# Default stays 3 so existing behaviour is unchanged. Set to 1 and cap the array at 5 to make
# provider-facing concurrency equal the task count -- one honest knob instead of a product.
WAVENET_DOWNLOAD_THREADS = int(os.environ.get("WAVENET_DOWNLOAD_THREADS", "3"))
SKIP_DOWNLOAD = os.environ.get("WAVENET_SKIP_DOWNLOAD", "0") == "1"
# Acquisition and packaging are separable: the download loop writes raw SEED to
# scratch_work/ and the packaging block below consumes it. SKIP_PACKAGE stops once the
# raw is on disk so the two can run as separate SLURM arrays with different shapes --
# downloads are provider-capped and idle ~95% of a task's wall time, packaging is
# CPU-bound and wants far more concurrency. Mirror of SKIP_DOWNLOAD, one code path.
SKIP_PACKAGE = os.environ.get("WAVENET_SKIP_PACKAGE", "0") == "1"
DAY_START = os.environ.get("WAVENET_DAY_START")
DAY_END = os.environ.get("WAVENET_DAY_END")
TAPER_PCT = float(os.environ.get("WAVENET_TAPER_PCT", "0.05"))

# Which processing pipeline produced a station's packaged data. Written as an HDF5 group
# attribute (travels with the shard), into the result JSON, and into the inspector's
# station index -- so a downstream consumer can refuse to silently mix levels.
#   1 = pre-patch (before 2026-09-25): grid anchored at an arbitrary sub-second phase, so a
#       piecewise timing error up to ~1s; days silently dropped on small overlaps;
#       units="m" asserted whenever response removal succeeded (10^9 off where the
#       StationXML declares NM/S); no QC sidecar. Correctable downstream ONLY via the
#       banked per-day offsets (wavenet_ncf_migration/timing_offsets/), which require the
#       raw SEED headers and so must be computed before that raw data is purged.
#   2 = patches 1, 1b, 2, 3, 4, 6 from the XD.MTAN/XD.RUNG smoke test.
#   3 = schema v2: absolute-time grid anchored at a shared epoch, so insertion is
#       O(1) in both directions and two stations share one index space. Overlap
#       stops being an error condition, and per-sample time is exact by
#       construction rather than anchored on whichever day arrived first.
PIPELINE_PATCH_LEVEL = 3

# Attempts per YEAR of download. See the retry block for why this matters so much.
DOWNLOAD_ATTEMPTS = int(os.environ.get("WAVENET_DOWNLOAD_ATTEMPTS", "4"))

# ---- optional discovery manifest (see ../discovery/discover_stations.py) ----
# Purely additive and fully optional. With no manifest -- or a manifest that does not
# mention this station -- every code path below behaves exactly as it did before, so an
# existing campaign is unaffected and this file stays safe to deploy mid-run.
#
# Why it exists: MassDownloader() with no pinned providers performs its own federated
# client discovery. Built once per station and reused across every year (below), a single
# failed discovery pass makes every subsequent year query a provider set that does not
# hold the data; ObsPy reports that as "no data available" and returns cleanly, so the
# station records zero bytes, raises nothing, and never retries. Measured 2026-10-01:
# 763 of 910 stations the campaign called empty have real, routable data.
#
# NOTE this deliberately does NOT change PIPELINE_PATCH_LEVEL. Patch level describes the
# DATA LAYOUT (schema v2, absolute-time grid). Where the bytes were fetched from does not
# change the channels selected, the response removal, or the grid, so shards produced with
# and without a manifest are interchangeable and must not be marked as mixed.
DISCOVERY_MANIFEST = os.environ.get("WAVENET_DISCOVERY_MANIFEST", "")
_DISCOVERY_CACHE = {}

# Packaging waveforms with no instrument response produces raw counts, which are not
# amplitude-comparable across stations and so cannot be cross-correlated meaningfully.
# The pipeline now refuses rather than recording the degradation and carrying on; see the
# guard in the response-removal block. Set to 1 only for a deliberate exception.
ALLOW_RAW_COUNTS = os.environ.get("WAVENET_ALLOW_RAW_COUNTS", "0") == "1"


def discovery_lookup(network, station):
    """
    Return {"providers": [...], "year_min": int, "year_max": int} for this station, or
    None. Any problem at all -- no env var, missing file, unreadable file, absent station,
    station not routable -- returns None, which restores the pre-existing behaviour.
    """
    if not DISCOVERY_MANIFEST:
        return None
    if "df" not in _DISCOVERY_CACHE:
        try:
            _DISCOVERY_CACHE["df"] = pd.read_csv(DISCOVERY_MANIFEST)
        except Exception as exc:
            print(f"[discovery] manifest unreadable ({exc}); using default download path",
                  flush=True)
            _DISCOVERY_CACHE["df"] = None
    df = _DISCOVERY_CACHE["df"]
    if df is None or "status" not in df.columns:
        return None
    try:
        m = df[(df["network"].astype(str) == str(network))
               & (df["station"].astype(str) == str(station))]
        if not len(m) or str(m.iloc[0]["status"]) != "ROUTED":
            return None
        row = m.iloc[0]
        provs = [p for p in str(row.get("obspy_providers", "")).split(";") if p]
        y0, y1 = row.get("year_min"), row.get("year_max")
        if not provs or pd.isna(y0) or pd.isna(y1):
            return None
        return {"providers": provs, "year_min": int(y0), "year_max": int(y1),
                "n_channel_epochs": int(row.get("n_channel_epochs") or 0),
                # Exact channel-epoch bounds. Day-granular requests make the difference
                # between these and the year bounds material: a station that opened in
                # September costs 8 months of pointless requests if bounded by year alone.
                "start_utc": row.get("start_utc"), "end_utc": row.get("end_utc")}
    except Exception as exc:
        print(f"[discovery] lookup failed ({exc}); using default download path", flush=True)
        return None


def canonical_sampling_rate(sr, rel_tol=1e-4):
    """Collapse floating-point jitter in a raw miniSEED header's declared sampling rate.

    Found 2026-09-28, from real production loss: II.NIL (a 30+ year GSN station) lost 591
    of 4867 processed days -- 1963 individual channel-day REFUSEDs plus 226 outright
    Stream.merge() crashes -- to "differing sampling rates" between record segments of the
    SAME channel on the SAME day. Confirmed directly against the raw files: the identical
    channel reports 1.0000000000 and 1.0000001192 across different segments (delta exactly
    2**-23, a single float32 ULP), and elsewhere a delta of ~2.67e-6 relative (1.0 vs
    0.999997329711914). obspy's Stream.merge() requires EXACT sampling_rate equality to
    merge same-id traces (zero tolerance), so any such jitter crashes the whole day;
    write_channel_day's own 1e-6 ABSOLUTE tolerance is tripped by the larger end of the
    same jitter.

    Fix: snap to a grid with ~1e-4 RELATIVE spacing (rel_tol), immediately after reading
    each raw trace and before any merge/decimate/compare -- so every legitimate reading of
    the same physical rate becomes numerically identical again. That is ~37x coarser than
    the worst jitter observed (2.67e-6) and still 2-3 orders of magnitude tighter than any
    genuine rate distinction, so it cannot plausibly merge two truly different rates.

    Handles the power-of-ten boundary explicitly (this is not an edge case here -- 1 Hz,
    a nominal rate this pipeline uses constantly, sits exactly on one): a naive
    digits = N - floor(log10(sr)) gives 0.999997... one MORE digit of precision than
    1.0000001..., because floor(log10(x)) is genuinely discontinuous at a power of ten --
    so the two jittered readings of the same physical 1 Hz rate would round to DIFFERENT
    grid points and the whole fix would silently fail on exactly the case that motivated
    it. Detecting "within rel_tol of the next power of ten" and using that exponent instead
    fixes it: both readings then land on the same grid point.
    """
    if sr is None or sr <= 0:
        return sr
    from math import floor, log10
    exp = int(floor(log10(abs(sr))))
    if abs(sr - 10 ** (exp + 1)) / (10 ** (exp + 1)) < rel_tol:
        exp += 1
    digits = 4 - exp
    return round(sr, max(digits, 0))


# One SLURM array task = one station = every day of that station's history sharing (almost
# always) a single response epoch and sampling rate, hence a single nfft. Profiling
# (2026-09-28, real NU.CORN data) showed 96.5% of remove_response's wall time is ObsPy's
# evalresp call -- a function of (response epoch, delta, nfft) only, NEVER of the waveform
# data -- so it's cached per (channel, epoch, nfft, output, water_level) here instead of
# recomputed every day. Confirmed bit-exact (max abs diff 0.0) against tr.remove_response()
# on real production data from both this campaign (PS.TGY, II.RAYN) and the separate
# SAmericaNoise packaging pipeline before being ported in.
_RESPONSE_CACHE = OrderedDict()
_CACHE_BYTES = 0
# Byte-capped LRU. Ported from terravibranium's live sam_package_one.py after the same
# unbounded cache OOM-killed 76 stations there (2026-09-30) and 182 here (R-11): the key
# includes nfft, which derives from each file's own sample count, so partial and gap-filled
# days mint near-but-not-equal entries of 39-79 MB that were never evicted -- 349 distinct
# nfft values for G.CRZF alone.
#
# Verified by isolated before/after on identical stations and data: G.PAF went from 7,163 MB
# at 2,902 days to 1,406 MB at 2,894 days -- same work, 5.1x less memory -- and output was
# bit-identical on 21 of 24 channels (the 3 that differ are R-15, a pre-existing
# fragmented-day nondeterminism unrelated to this cache).
#
# Eviction is safe by construction: this memoizes a deterministic function of
# (channel, response epoch, nfft, output, water_level), so a miss costs a recomputation and
# nothing else. The hot full-day nfft stays resident under LRU; only the long tail of one-off
# partial days is recomputed.
_CACHE_MAX_BYTES = int(os.environ.get("WAVENET_RESP_CACHE_MB", "512")) * 2**20


def cached_remove_response(tr, inv, output="DISP", water_level=60, pre_filt=None,
                            zero_mean=True, taper=True, taper_fraction=0.05):
    """Bit-exact reimplementation of Trace.remove_response(), reusing a cached evalresp
    evaluation across calls sharing (channel, response epoch, nfft, output, water_level).
    Falls back to the real ObsPy call for response types that bypass evalresp entirely
    (pure polynomial stages), matching ObsPy's own special-casing."""
    response = tr._get_response(inv)
    if (not response.response_stages and response.instrument_polynomial) or \
            (len(response.response_stages) == 1 and
             isinstance(response.response_stages[0], PolynomialResponseStage)):
        return tr.remove_response(inventory=inv, output=output, water_level=water_level,
                                   pre_filt=pre_filt, zero_mean=zero_mean, taper=taper,
                                   taper_fraction=taper_fraction)

    data = tr.data.astype(np.float64)
    npts = len(data)
    if zero_mean:
        data -= data.mean()
    if taper:
        data *= cosine_taper(npts, taper_fraction, sactaper=True, halfcosine=False)
    nfft = _npts2nfft(npts)
    data = np.fft.rfft(data, n=nfft)

    sta_inv = inv.select(network=tr.stats.network, station=tr.stats.station,
                          location=tr.stats.location, channel=tr.stats.channel,
                          time=tr.stats.starttime)
    chan = sta_inv[0][0][0]
    key = (tr.id, str(chan.start_date), str(chan.end_date), nfft, output, water_level)
    global _CACHE_BYTES
    cached = _RESPONSE_CACHE.get(key)
    if cached is None:
        freq_response, freqs = response.get_evalresp_response(tr.stats.delta, nfft,
                                                                output=output)
        if water_level is None:
            freq_response[0] = 0.0
            freq_response[1:] = 1.0 / freq_response[1:]
        else:
            invert_spectrum(freq_response, water_level)
        cached = (freq_response, freqs)
        _RESPONSE_CACHE[key] = cached
        _CACHE_BYTES += freq_response.nbytes + freqs.nbytes
        # Evict least-recently-used until back under the cap. Always keep the entry just
        # inserted (len > 1), so a single oversized response still works.
        while _CACHE_BYTES > _CACHE_MAX_BYTES and len(_RESPONSE_CACHE) > 1:
            _, (e_fr, e_fq) = _RESPONSE_CACHE.popitem(last=False)
            _CACHE_BYTES -= e_fr.nbytes + e_fq.nbytes
    else:
        _RESPONSE_CACHE.move_to_end(key)
    freq_response, freqs = cached

    if pre_filt:
        data = data * cosine_sac_taper(freqs, flimit=pre_filt)
    data = data * freq_response
    data[-1] = abs(data[-1]) + 0.0j
    data = np.fft.irfft(data)[0:npts]
    tr.data = data
    return tr


def select_lowest_rate_band(st):
    """Keep only the cheapest USABLE seismometer band in this stream.

    PORTED VERBATIM from terravibranium's sam_package_one.py, which packaged 889 stations
    with it (measured 15x cheaper where LH replaces BH, 43x where it replaces HH).

    PI rule (2026-09-30): LH, else BH, else HH -- "always choose the channels with lowest
    sample rate". The product is 1 Hz and response-removal cost scales with sampling rate.
    Falling through to BH, then HH, is INTENDED, not a degradation: measured 2026-10-13,
    53.2% of this network selects LH, 31.4% BH, and 13.4% has nothing below 100 Hz.

    Two guards make "lowest rate" safe. Without them the archive's non-seismic channels win:
    VM0-VM6 (mass position, 0.1 Hz) offers seven components and would outrank LH.
      * 2nd SEED char must be 'H' (high-gain seismometer) -- excludes VM/LOG/ACE/Q*, plus
        accelerometers (?N?) and low-gain seismometers (?L?).
      * rate >= 1 Hz -- excludes VH?/UH?, real seismometers but below the 0.4 Hz lowpass.

    Chosen per day, since band coverage changes over a station's lifetime. Returns the
    stream unchanged if nothing qualifies, so an unusual station is never silently dropped.

    KNOWN, ACCEPTED (PI 2026-10-13): run over raw that ALREADY contains several bands, the
    retained channel differs from a single-band download by <= 4.3e-7 relative on ~0.02% of
    samples -- below float32 storage precision (eps 1.19e-7). The function itself is
    bit-exact given identical input; the residual appears only when other bands are present
    in the day stream at merge time, and that obspy-internal mechanism is NOT verified.
    """
    cand = [tr for tr in st
            if len(tr.stats.channel) >= 2
            and tr.stats.channel[1].upper() == "H"
            and tr.stats.sampling_rate >= 1.0]
    if not cand:
        return st

    by_band = {}
    for tr in cand:
        by_band.setdefault(tr.stats.channel[:2], []).append(tr)
    if len(by_band) <= 1:
        return st.__class__(traces=cand)

    def rate(b):
        return max(t.stats.sampling_rate for t in by_band[b])

    def ncomp(b):
        return len({t.stats.channel[2:] for t in by_band[b]})

    full = [b for b in by_band if ncomp(b) >= 3]
    pool = full if full else list(by_band)
    best = min(pool, key=lambda b: (rate(b), b))
    return st.__class__(traces=by_band[best])


def _raw_qc(x, n_segments):
    """[PATCH 3] Non-destructive per-channel-day quality flags from the RAW counts (nothing is altered or removed).
    Flag = int32-saturated, or heavy-tailed (RMS / robust sigma > 30; quiet days were <= ~9, corrupt days > 100
    on XD.MTAN / XD.RUNG), or the day contains more than one record segment (gap / recorder restart)."""
    x = np.asarray(x, dtype=np.float64)
    med = np.median(x)
    robust = float(np.median(np.abs(x - med)) * 1.4826 + 1e-12)
    rms, mx = float(np.sqrt(np.mean(x ** 2))), float(np.max(np.abs(x)))
    ptp = float(np.ptp(x)) if x.size else 0.0

    # DEAD CHANNEL. A channel carrying one single value has no signal in it at all, and
    # that is a fact about the data, not a judgement about what looks reasonable. Found
    # 2026-10-01 on YM.37: every sample of every day is exactly 2097151 == 2**21 - 1, a
    # 22-bit digitizer railed at full scale. It packaged as a clean success -- units='m',
    # response_ok=True -- because demeaning a constant gives zeros, so the shard held 93%
    # zero days while reporting no problem at all.
    #
    # The existing saturation test could not catch it: it compares against 2**31 (int32),
    # and real digitizers here rail at 22/24-bit full scale, three orders of magnitude
    # lower. Both tests are kept -- they catch different hardware.
    dead = bool(x.size and ptp == 0.0)
    rails = (2 ** 21 - 1, 2 ** 22 - 1, 2 ** 23 - 1, 2 ** 24 - 1, 2 ** 31 - 1)
    railed = bool(any(abs(mx - r) <= 1 for r in rails) and robust < 1.0)

    ratio, saturated = rms / robust, bool(mx >= 0.999 * 2 ** 31)
    return dict(rms=rms, robust_sigma=robust, max_abs=mx, rms_over_robust_sigma=float(ratio),
                saturated=saturated, n_segments=int(n_segments),
                ptp=ptp, dead=dead, railed=railed,
                flag=bool(saturated or dead or railed or ratio > 30 or n_segments > 1))


_UNIT_SCALE = {"M/S": ("m", 1.0), "M": ("m", 1.0), "NM/S": ("m", 1e-9), "NM": ("m", 1e-9),
               "MM/S": ("m", 1e-3), "UM/S": ("m", 1e-6)}


def _disp_units(inv, tr):
    """[PATCH 4] remove_response(output='DISP') returns displacement in the response's OWN length unit (input
    NM/S -> nanometres) and never converts to metres. Return (label, scale) so the packaged data really are
    metres; an unrecognised/unreadable unit is labelled as such and left unscaled instead of being called 'm'."""
    try:
        u = inv.get_response(tr.id, tr.stats.starttime).instrument_sensitivity.input_units.upper()
    except Exception:
        return "unknown (response input units unreadable)", 1.0
    return _UNIT_SCALE.get(u, (f"displacement[{u}-derived, not rescaled]", 1.0))

# Discard raw SEED after packaging is NOT done here -- that's the inspector's job, gated
# on verifying the merged master-h5 copy is good (docs/ncf_pipeline_stages/PROGRESS.md's
# "discard only once proven solid" principle, applied per-station instead of globally).

RESULT_DIR = os.path.join(ROOT, "results")
H5_DIR = os.path.join(ROOT, "packaged_h5")
os.makedirs(RESULT_DIR, exist_ok=True)
os.makedirs(H5_DIR, exist_ok=True)

# SLURM's MaxArraySize (1001, confirmed 2026-09-24) caps the max array INDEX, not the
# task count -- a chunk whose global manifest rows start above that (e.g. idx 1131-1999)
# can't be submitted directly as $SLURM_ARRAY_TASK_ID. master.py works around this by
# submitting such chunks REBASED to 0-(chunk_size-1) and passing the true starting row
# via WAVENET_IDX_OFFSET; chunks that already fit under the cap just get offset=0.
idx = int(sys.argv[1]) + int(os.environ.get("WAVENET_IDX_OFFSET", 0))
manifest = pd.read_csv(STATIONS_CSV)
sta = manifest.iloc[idx]
network, station, lat, lon = sta["network"], sta["station"], sta["lat"], sta["lon"]

# Per-station year bound, not the full 1970-2026 range for every station. Found by
# direct evidence, not guessing (2026-09-24, real canary run): a full 56-year loop for
# EVERY station regardless of actual deployment span means a station that really only
# ever recorded 1-2 years still pays 56 rounds of multi-provider availability
# negotiation -- the real observed download rate on the canary run was ~40x slower
# than earlier assumed, and the average real station year-span in the key index is only
# 5.55 years (station_summary.csv, 1984 stations with a valid range) vs the 56-year
# loop every station was actually running -- a ~10x average overhead multiplier, worse
# for short-deployment stations (all but 2 of 1984 span under 50 years). A missing
# summary entry (shouldn't happen for the locked 2,000-network, but not assumed) falls
# back to the full DOWNLOAD_START/END range rather than skipping the station.
STATION_SUMMARY_PATH = os.path.join(os.path.dirname(__file__), "..", "metadata3",
                                     "key_index_summary", "station_summary.csv")
station_year_start, station_year_end = None, None
if os.path.exists(STATION_SUMMARY_PATH):
    summary = pd.read_csv(STATION_SUMMARY_PATH)
    match = summary[(summary["network"] == network) & (summary["station"] == station)]
    if len(match) and pd.notna(match.iloc[0].get("year_min")) and pd.notna(match.iloc[0].get("year_max")):
        # +/-1 year margin -- the key index's year boundaries come from an S3 prefix
        # scan, not a guaranteed-exact deployment date, so a one-year buffer avoids
        # clipping a station whose first/last real byte lands right at a year edge.
        station_year_start = int(match.iloc[0]["year_min"]) - 1
        station_year_end = int(match.iloc[0]["year_max"]) + 1

# Pre-flight storage check. Running /scratch out of space mid-write is far worse than
# not starting: an HDF5 file being appended to when the filesystem fills can be left
# corrupt, taking that station's whole shard with it. /scratch here is quota-limited
# (10 TB soft / 11 TB hard) even though `df` shows hundreds of TB free on the shared
# filesystem, and raw SEED is several times the packaged size -- so this ceiling is real
# and reachable. Exit cleanly and let the day be retried once the inspector has purged.
_q = scratch_quota()
if _q and _q["pct_of_hard"] >= float(os.environ.get("WAVENET_QUOTA_STOP_PCT", "95")):
    print(f"[orchestrator] REFUSING to start {network}.{station}: scratch at "
          f"{_q['used_gb']:,.0f}/{_q['hard_gb']:,.0f} GB ({_q['pct_of_hard']:.1f}% of hard "
          f"limit, {_q['free_gb']:,.0f} GB free). Waiting for the inspector to purge rather "
          f"than risking a half-written shard.", flush=True)
    sys.exit(0)

result_path = os.path.join(RESULT_DIR, f"{idx:04d}_{network}_{station}.json")

# Idempotent resume: a prior run that already packaged this station successfully is not
# redone -- lets master.py re-submit a partial/failed array range without re-downloading
# everything that already succeeded.
if os.path.exists(result_path):
    with open(result_path) as f:
        prior = json.load(f)
    if prior.get("package_ok"):
        print(json.dumps({**prior, "skipped_already_done": True}))
        sys.exit(0)

# Exactly one orchestrator may write a given shard. The schema has always assumed this and
# nothing enforced it, so when requeue_sweep's liveness check failed to match its own job
# names, 106 stations were packaged by 2-3 tasks at once and AC.VLO's HDF5 was destroyed
# mid-write (R-26). Taken AFTER the idempotent-resume check above, so a station that is
# already finished still exits 0 without contending for a lock it does not need.
_release_station_lock = acquire_station_lock(ROOT, f"{network}.{station}")
atexit.register(_release_station_lock)

work_dir = os.path.join(ROOT, "scratch_work", f"{network}_{station}")
mseed_dir = os.path.join(work_dir, "mseed")
xml_dir = os.path.join(work_dir, "stationxml")
os.makedirs(mseed_dir, exist_ok=True)
os.makedirs(xml_dir, exist_ok=True)

result = dict(idx=idx, network=network, station=station,
              download_ok=False, preprocess_ok=False, package_ok=False)

# ---- download ----
# Chunked by YEAR, not one single call spanning the whole DOWNLOAD_START-DOWNLOAD_END
# range. Found by direct testing (2026-09-24, real production run on all 2,000
# stations): a single MassDownloader call spanning many decades reproducibly triggers
# an internal ObsPy bug when it queries IRIS's availability endpoint over that wide a
# span (`TypeError: sequence item 0: expected str instance, tuple found`) -- sometimes
# raised (crashing the whole station), sometimes silently swallowed inside ObsPy and
# reported as "IRIS has no data" (a SILENT data-loss failure mode, not just a crash).
# A real full-scale launch hit 0% success across ~800 completed stations before this
# was caught. Confirmed fix by direct re-test: three separate single-year windows
# (1988, 2000, 2010) against the same station that crashed on the full span all
# succeeded cleanly, zero TypeErrors -- every prior verification test (1-week windows)
# already proved a narrow span is safe; year-chunking just applies that same proven
# scope to the new full-history requirement instead of one all-or-nothing request.
t0 = time.time()
year_errors = {}
n_download_retries = 0
try:
    domain = RectangularDomain(minlatitude=lat - 0.5, maxlatitude=lat + 0.5,
                                minlongitude=lon - 0.5, maxlongitude=lon + 0.5)
    # With a discovery manifest: pin the providers that actually hold this station, so no
    # client discovery happens at job time at all. Without one: unchanged behaviour.
    disco = discovery_lookup(network, station)

    # ONE construction site, used for the initial build AND every retry rebuild.
    # There were two before, and the retry one was missed when pinning was added -- the
    # downloader silently reverted to federated discovery on any retry, 106 of 110
    # stations hit a retry, and the campaign finished at a median 3.6% of each station's
    # span while reporting success. A factory makes a second site impossible to forget;
    # _mdl_builds records what was actually used so the invariant can be asserted rather
    # than assumed.
    _mdl_builds = []

    def new_downloader():
        provs = disco["providers"] if disco else None
        _mdl_builds.append(tuple(provs) if provs else ())
        return MassDownloader(providers=provs) if provs else MassDownloader()

    mdl = None if SKIP_DOWNLOAD else new_downloader()
    if disco:
        print(f"[discovery] {network}.{station} pinned to {disco['providers']} "
              f"years {disco['year_min']}-{disco['year_max']} "
              f"({disco['n_channel_epochs']} channel-epochs)", flush=True)

    loop_year_start = station_year_start if station_year_start is not None else DOWNLOAD_START.year
    loop_year_end = station_year_end if station_year_end is not None else DOWNLOAD_END.year
    if disco:
        # Discovery's epochs come from the federator's own channel listing, which is more
        # precise than the S3-prefix-derived bounds above. Keep the same +/-1 year margin
        # those bounds use, for the same reason (a year edge should not clip real data).
        loop_year_start = disco["year_min"] - 1
        loop_year_end = disco["year_max"] + 1
    # Request window must match the checkpoint granularity: ONE DAY.
    #
    # Year-long windows silently return a fraction of the days they are asked for. Measured
    # 2026-10-02 against JM.YHJB, a station independently proven to hold data (a plain
    # dataselect GET for 2015-06-01 returns 555,008 bytes, HTTP 200), using the
    # orchestrator's exact Restrictions and domain, varying ONLY the window length:
    #
    #     window     expected files   delivered
    #     1 day            3              3      <- complete
    #     1 week          21              3
    #     1 month         93             24
    #     3 months       276             39
    #     1 year        1098              0      <- what production was asking for
    #
    # chunklength_in_sec=86400 was NOT enough: it chunks the DOWNLOAD, but ObsPy still
    # resolves availability across the whole window in one shot, and EarthScope's retired
    # fdsnws-availability service makes MassDownloader fall back to "unreliable
    # availability" over that span -- which then reports "No data available for request"
    # per interval and raises nothing. A silent partial, not an error, which is why every
    # result JSON said success while the shards held a median of 70 days each.
    #
    # Every verification this pipeline ever passed used a short window; only production
    # used a year. That is the test/deploy gap, and the fix is to make production ask the
    # way the tests asked. Cost is more HTTP calls, but MassDownloader skips files already
    # on disk, so a resumed or retried station re-requests only what it is missing.
    day_windows = []
    if not SKIP_DOWNLOAD:
        cur = max(DOWNLOAD_START, UTCDateTime(loop_year_start, 1, 1))
        stop = min(DOWNLOAD_END, UTCDateTime(loop_year_end, 12, 31, 23, 59, 59))
        # Tighten to the exact channel epochs where discovery gives them. At day
        # granularity this is the difference between sweeping whole empty years and
        # requesting only days the station was actually recording. Open-ended epochs
        # (end_utc = 2599-12-31) collapse to DOWNLOAD_END via the min/max above.
        if disco:
            for field, op in (("start_utc", "lo"), ("end_utc", "hi")):
                raw = disco.get(field)
                if raw is None or (isinstance(raw, float) and raw != raw):
                    continue
                try:
                    t = UTCDateTime(str(raw))
                except Exception:
                    continue
                if op == "lo":
                    cur = max(cur, t - 86400)       # one day of margin, as the year bounds use
                else:
                    stop = min(stop, t + 86400)
        while cur < stop:
            day_windows.append(cur)
            cur += WINDOW_DAYS * 86400
    for day_start in day_windows:
        year = day_start.year
        year_start = day_start
        year_end = min(DOWNLOAD_END, day_start + WINDOW_DAYS * 86400)
        if year_start > year_end:
            continue
        restrictions = Restrictions(
            starttime=year_start, endtime=year_end,
            chunklength_in_sec=86400, network=network, station=station,
            # R-20: `channel` is deliberately NOT passed. obspy DISABLES
            # channel_priorities whenever `channel` is given (restrictions.py: "the
            # same is true for the channel argument and priority list"), so passing it
            # meant every band was downloaded and the PI 2026-09-30 rule -- lowest
            # sample rate first, LH before BH before HH -- never took effect. Omitting
            # it lets CHANNEL_PRIORITIES select the cheapest band actually present,
            # falling through to BH then HH when nothing cheaper exists.
            # Verified 2026-10-13: bit-identical output, 174x less preprocessing.
            reject_channels_with_gaps=False, minimum_length=0.0,
            channel_priorities=CHANNEL_PRIORITIES,
            location_priorities=LOCATION_PRIORITIES,
        )
        # RETRY, because this failure is TRANSIENT and enormously expensive. Measured
        # 2026-09-25 against the key index: stations that recorded a year_error obtained a
        # median of 0.14 of their expected days (84% got under half), versus a median of
        # exactly 1.00 for stations that did not -- and 63% of completed stations had hit
        # it. The usual culprit is ObsPy's availability-endpoint bug, "TypeError: sequence
        # item 0: expected str instance, tuple found", which aborts the download() call
        # partway (after waveforms are written incrementally, before StationXML is written
        # at the end -- which is why missing metadata was the visible symptom).
        # It is not deterministic: isolated re-runs of two stations that failed in
        # production both succeeded cleanly (YP.NE83 2009 -> 642 files, EI.IMAY 2023 ->
        # 1083 files), which is why a retry recovers it where a single attempt did not.
        # Retrying is cheap: MassDownloader skips files already on disk, so an attempt
        # resumes rather than re-downloading. A fresh instance each time avoids reusing a
        # client whose discovery state may be part of the problem.
        last_err = None
        for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
            try:
                mdl.download(domain, restrictions, mseed_storage=mseed_dir,
                              stationxml_storage=xml_dir,
                              threads_per_client=WAVENET_DOWNLOAD_THREADS)
                last_err = None
                break
            except Exception as ye:
                last_err = f"{type(ye).__name__}: {ye}"
                n_download_retries += 1
                if attempt < DOWNLOAD_ATTEMPTS:
                    time.sleep(10 * attempt + random.uniform(0, 5))
                    mdl = new_downloader()   # same pinning as the initial build
        if last_err:
            # One bad year doesn't sink the whole station -- keep whatever other years
            # succeeded. Recorded, not silently dropped (see result["year_errors"]).
            year_errors[year] = f"after {DOWNLOAD_ATTEMPTS} attempts: {last_err}"
    mseed_files = [os.path.join(mseed_dir, f) for f in os.listdir(mseed_dir)]
    xml_files = [os.path.join(xml_dir, f) for f in os.listdir(xml_dir)]
    download_bytes = sum(os.path.getsize(f) for f in mseed_files)
    result.update(download_ok=len(mseed_files) > 0, download_bytes=download_bytes,
                   download_elapsed_s=time.time() - t0, n_channels=len(mseed_files),
                   download_year_range=[loop_year_start, loop_year_end],
                   n_download_retries=n_download_retries)
    if year_errors:
        result["year_errors"] = year_errors

    # ASSERT THE INVARIANT. Discovery said where this station's data lives; every
    # downloader built for it must have been pinned there. A single unpinned build means
    # the job silently fell back to federated discovery, which is how the first corrected
    # campaign produced a median 3.6% of each station's span while reporting success.
    # Recorded, and fatal -- an unpinned download is not a smaller result, it is a
    # different and untrustworthy one.
    result["downloader_builds"] = len(_mdl_builds)
    if disco:
        unpinned = [i for i, p in enumerate(_mdl_builds) if not p]
        if unpinned:
            raise RuntimeError(
                f"{network}.{station}: {len(unpinned)} of {len(_mdl_builds)} downloader "
                f"build(s) ran UNPINNED despite a discovery manifest routing this station "
                f"to {disco['providers']}. The result cannot be trusted -- see the retry "
                f"path in the download loop.")

    # CONTRACT CHECK. Discovery asserted this station has real, routable channels. If the
    # download then produced nothing AND no year raised an error, that is a contradiction,
    # not a result -- it is exactly the silent failure that cost the campaign ~655
    # stations (zero bytes, no exception, nothing retried, recorded as if it were truth).
    # Recorded, deliberately non-fatal: the task still exits as it always did, so the
    # inspector/logger see unchanged semantics, but the condition can no longer pass as
    # "this station has no data". Sweep for it with: jq 'select(.discovery_contradiction)'
    if disco and download_bytes == 0 and not year_errors:
        result["discovery_contradiction"] = (
            f"discovery routed {disco['n_channel_epochs']} channel-epochs to "
            f"{disco['providers']} over {disco['year_min']}-{disco['year_max']}, "
            f"but the download returned 0 bytes with no year error -- retry this station")
        print(f"[discovery] CONTRADICTION {network}.{station}: "
              f"{result['discovery_contradiction']}", flush=True)
except Exception as e:
    result.update(download_elapsed_s=time.time() - t0, download_error=f"{type(e).__name__}: {e}")

# ---- preprocess + package, ONE CALENDAR DAY AT A TIME, CHECKPOINTED ----
# Rewritten 2026-09-24 after a real OOM finding on the exact station this bug hit
# hardest: reading + merging under half a year of this station's data into one
# in-memory Stream (the previous design, matching mdl_bluehive_quicktest.py) used 7.3GB
# RSS and got OOM-killed at an 8GB ceiling before processing even started -- and that
# was well short of a full year, let alone full history. Full-history-per-station (this
# pipeline's actual requirement as of 2026-09-24) makes the old whole-station-at-once
# design untenable regardless of how much memory it's given.
#
# PI decision (2026-09-24): day-by-day, matching the already-proven-safe design from
# preprocess_existing_archive.py (551MB RSS regardless of history length, confirmed on
# a real 27-year archive, because it never holds more than one day's data across all
# channels at once) -- "compute time is expensive, this should be robust, even though
# it means more read-write time... it is what it is." Each day is detrended/response-
# removed/filtered/decimated/tapered on its own, then appended DIRECTLY into the
# per-station HDF5 shard via append_channel_data() (the same gap-fill/append logic
# logger.py already uses to merge shards into the master file -- reused, not
# reimplemented). A day-completion checkpoint file tracks which days are already in the
# shard, so a crash/timeout/preemption loses at most the single day in flight, not the
# whole station -- and a resumed run skips straight to where it left off instead of
# reprocessing from scratch.
t0 = time.time()
n_days_processed = 0
n_dead_channel_days = 0      # channel-days dropped as dead/railed (see _raw_qc)
dead_channels = {}           # channel -> count of dead days, reported in the result JSON
n_days_refused = 0      # [PATCH 2]
response_failures = {}     # channel -> why its response could not be removed
channels_seen = set()
channels_response_ok = set()
day_errors = {}
day_notes = {}          # [PATCH 1b/2] benign statuses (e.g. SKIPPED = already stored), kept apart from real errors
if result["download_ok"] and not SKIP_PACKAGE:
    h5_path = os.path.join(H5_DIR, f"{network}.{station}.h5")
    day_state_path = h5_path + ".daystate.json"
    done_days = set()
    if os.path.exists(day_state_path):
        with open(day_state_path) as f:
            done_days = set(json.load(f))

    def save_day_state():
        tmp = day_state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(sorted(done_days), f)
        os.replace(tmp, day_state_path)  # atomic -- a resumed run never sees a partial list

    # Filenames are NET.STA.LOC.CHAN__STARTISO__ENDISO.mseed (MassDownloader's own
    # naming, chunklength_in_sec=86400 in the Restrictions above means one file per
    # channel per calendar day already) -- group by the calendar day encoded in the
    # start timestamp so each group is exactly one day's files across all channels.
    files_by_day = defaultdict(list)
    for mf in mseed_files:
        base = os.path.basename(mf)
        parts = base.split("__")
        if len(parts) >= 2 and len(parts[1]) >= 8:
            files_by_day[parts[1][:8]].append(mf)

    if DAY_START or DAY_END:                      # [PATCH 6] parallel date-range chunks
        files_by_day = defaultdict(list, {k: v for k, v in files_by_day.items()
                                          if (not DAY_START or k >= DAY_START) and (not DAY_END or k <= DAY_END)})

    # [PATCH 3] per-day raw-quality sidecar (JSON next to the shard), same atomic pattern as daystate
    qc_path = h5_path + ".qc.json"
    qc_all = json.load(open(qc_path)) if os.path.exists(qc_path) else {}

    def save_qc():
        tmp = qc_path + ".tmp"
        with open(tmp, "w") as fq:
            json.dump(qc_all, fq)
        os.replace(tmp, qc_path)

    # channel_meta is just a small per-channel tally (n_samples, sampling_rate) kept in
    # memory across the day loop -- bounded by channel count (<=6 here), not by how
    # many days/years are processed, so it doesn't reintroduce the history-length-
    # scaling memory problem this rewrite exists to fix.
    channel_meta = {}
    try:
        # Response metadata comes from the DEDICATED fetch_station_metadata.py stage, not
        # from whatever MassDownloader happened to leave beside the waveforms. Coupling the
        # two silently cost us the response for 283 of the first 667 stations (36.9% of all
        # channels left in raw counts) even though the metadata was available on request --
        # and raw counts cannot be compared in amplitude across stations. The sidecar is
        # kept only as a fallback for roots predating that stage.
        station_xml = os.path.join(ROOT, "station_metadata", f"{network}.{station}.xml")
        if os.path.exists(station_xml):
            inv, inv_source = read_inventory(station_xml), "station_metadata"
        elif xml_files:
            inv, inv_source = read_inventory(os.path.join(xml_dir, "*.xml")), "massdownloader_sidecar"
        else:
            inv, inv_source = None, "NONE -- no response available, data stays in raw counts"
        result["inventory_source"] = inv_source

        # REFUSE TO PACKAGE UNCORRECTABLE DATA (PI, 2026-10-01: "data that is not correct
        # is not useful data ... it has to be packaged correctly").
        #
        # We have real waveforms but no response anywhere, so every sample would land in
        # raw counts -- not amplitude-comparable across stations, and therefore useless for
        # the cross-correlation work this archive exists for. Previously the pipeline
        # packaged it anyway and recorded the fact, which is how 36.2% of v2's packaged
        # stations ended up uncorrected: a recorded degradation still silently fills the
        # archive with data nobody can use. Failing here instead means the station stays
        # visibly incomplete and is re-run once Stage 1.5 (fetch_station_metadata.py) has
        # its response, rather than being marked done with bad data.
        #
        # This fires ONLY when waveforms exist and no response could be found. A station
        # with no usable channels never reaches this point (it has no waveforms), so the
        # legitimate "this site has no seismometer" case is unaffected.
        # WAVENET_ALLOW_RAW_COUNTS=1 overrides, for the deliberate exception.
        if inv is None and not ALLOW_RAW_COUNTS:
            raise RuntimeError(
                f"refusing to package {network}.{station} in raw counts: waveforms "
                f"downloaded but NO instrument response available from "
                f"{ROOT}/station_metadata/ or the MassDownloader sidecar. Run "
                f"fetch_station_metadata.py --root {ROOT} first (see "
                f"docs/ncf_pipeline_stages/2026-09-25_production_migration_decisions.md), "
                f"or set WAVENET_ALLOW_RAW_COUNTS=1 to accept uncorrected data.")

        for day_str in sorted(files_by_day):
            if day_str in done_days:
                continue
            try:
                # ---- process ONE day, entirely OUTSIDE any open HDF5 file handle ----
                day_stream = None
                for mf in files_by_day[day_str]:
                    st_part = read(mf)
                    for tr_p in st_part:
                        # Canonicalize BEFORE combining/merging -- this is what makes two
                        # segments of the same real channel numerically mergeable again.
                        tr_p.stats.sampling_rate = canonical_sampling_rate(tr_p.stats.sampling_rate)
                    day_stream = st_part if day_stream is None else day_stream + st_part
                seg_count = {}
                for tr_ in day_stream:                 # [PATCH 3] record segments per channel BEFORE merge (gaps / restarts)
                    seg_count[tr_.id] = seg_count.get(tr_.id, 0) + 1
                day_stream.merge(fill_value=0)  # scoped to ONE day now -- cheap, not the 7.3GB version
                # R-20: keep only the cheapest usable band. Everything below is
                # unchanged, so retained traces are processed exactly as before.
                day_stream = select_lowest_rate_band(day_stream)

                day_traces = []
                day_qc = {}
                for tr in day_stream:
                    qc = _raw_qc(tr.data, seg_count.get(tr.id, 1))
                    day_qc[tr.stats.channel] = qc

                    # Do not package a channel-day with no signal in it. Demeaning a
                    # constant yields zeros, which pass every downstream check and enter
                    # the archive looking complete (PI, 2026-10-01: use this to "flag bad
                    # channels before packaging"). Dropped here, before response removal,
                    # so the expensive work is skipped too. The day is recorded in the QC
                    # sidecar either way, so this is a visible exclusion, not a silent one.
                    if qc.get("dead") or qc.get("railed"):
                        n_dead_channel_days += 1
                        dead_channels.setdefault(tr.stats.channel, 0)
                        dead_channels[tr.stats.channel] += 1
                        continue

                    tr.detrend("linear")
                    tr.detrend("demean")
                    response_removed = False
                    units_out = "counts"
                    azimuth, dip = None, None
                    if inv is not None:
                        try:
                            cached_remove_response(tr, inv, output="DISP", water_level=60,
                                                    pre_filt=(0.001, 0.005, 0.4, 0.5))
                            response_removed = True
                            units_out, scale_ = _disp_units(inv, tr)      # [PATCH 4]
                            if scale_ != 1.0:
                                tr.data = tr.data * scale_
                        except Exception as e:
                            # Never silent: a channel that keeps its raw counts is not
                            # amplitude-comparable with any other station, so record which
                            # channel failed and why instead of letting "counts" quietly
                            # appear in the packaged output.
                            response_failures.setdefault(
                                tr.stats.channel, f"{type(e).__name__}: {str(e)[:150]}")
                    else:
                        response_failures.setdefault(tr.stats.channel, "no inventory available")
                    channels_seen.add(tr.stats.channel)
                    if response_removed:
                        channels_response_ok.add(tr.stats.channel)
                        try:
                            meta = inv.get_channel_metadata(tr.id, tr.stats.starttime)
                            azimuth, dip = meta["azimuth"], meta["dip"]
                        except Exception:
                            pass
                    if tr.stats.sampling_rate > 0.8:
                        tr.filter("lowpass", freq=0.4, corners=4, zerophase=True)
                    tr.filter("highpass", freq=1.0 / 3600.0, corners=4, zerophase=True)
                    if tr.stats.sampling_rate >= 2:
                        # Decimation alone only lands on exactly 1 Hz when the native rate
                        # is an INTEGER multiple of it. It usually is, but not always: a
                        # 20.1613 Hz channel decimated by 20 gives 1.00806 Hz, and the
                        # shard then carries sampling_rate=1.00806 while claiming a place
                        # on the shared 1 Hz absolute grid. That breaks the grid's whole
                        # premise -- "two stations are time-aligned if you index the same
                        # range" -- because 0.8% of rate error accumulates to ~700 s of
                        # drift per day, so correlating such a channel against a true 1 Hz
                        # station is meaningless. Measured 2026-10-01: 54 of 2,044 channels
                        # in v1's response-corrected set sit at 1.0081 Hz, plus 3 at
                        # 0.9921, so this is already in delivered data.
                        #
                        # NOT the same thing as canonical_sampling_rate() above, which
                        # collapses float32 ULP jitter (~2.7e-6 relative). This is a
                        # genuinely different declared rate, three orders of magnitude
                        # larger, and must be RESAMPLED rather than snapped.
                        #
                        # Ported from terravibranium's sam_package_one.py, which has had
                        # this guard; BH3's orchestrator never received it.
                        factor = int(round(tr.stats.sampling_rate))
                        if factor and abs(tr.stats.sampling_rate / factor - 1.0) < 1e-6:
                            tr.decimate(factor=factor, no_filter=True)
                        else:
                            # window='hann' is REQUIRED on this stack, not cosmetic.
                            # obspy 1.2.2 defaults to window='hanning' and passes it to
                            # scipy.signal.get_window; scipy >= 1.10 removed that spelling,
                            # so the bare resample(1.0) raises "ValueError: Unknown window
                            # type." on every day. BH3 runs exactly that pair (obspy 1.2.2
                            # + scipy 1.10.1); terravibranium runs obspy 1.4.2 + scipy 1.15
                            # where the bare call works, which is why porting it verbatim
                            # from there looked right and failed here. Verified directly:
                            # 'hann' and 'blackman' succeed, 'hanning' and the default fail.
                            tr.resample(1.0, window="hann")
                    align_to_integer_second(tr)                            # [PATCH 1] sample 0 exactly on an integer UTC second
                    tr.detrend("demean")
                    tr.taper(max_percentage=TAPER_PCT)                     # [PATCH 6] was hard-coded 0.05
                    day_traces.append((tr, response_removed, azimuth, dip, units_out))
                qc_all[day_str] = day_qc
                save_qc()

                # ---- open the shard ONLY to append this one day, then close it again.
                # HDF5 has no journal/crash-safety against a hard kill (OOM SIGKILL,
                # scancel, node failure) mid-write -- keeping the file open across the
                # WHOLE station's history (the original design) meant a kill at any
                # point could corrupt the shard, defeating the point of checkpointing.
                # Minimizing the open window to one day's worth of appends means a kill
                # either lands cleanly between days (file valid, day_state accurate) or,
                # worst case, corrupts only the current shard -- caught by the inspector
                # later regardless, but far less likely than with the file open for a
                # station's whole multi-year run. ----
                day_refused = False
                with h5py.File(h5_path, "a") as f:
                    grp = f.require_group(f"{network}.{station}")
                    grp.attrs["network"] = network
                    grp.attrs["station"] = station
                    grp.attrs["latitude"] = float(lat)
                    grp.attrs["longitude"] = float(lon)
                    # Provenance travels WITH the data (PI, 2026-09-25). A shard that
                    # already holds channel data but carries no patch_level was written by
                    # pre-patch code, so a run that resumes it is MIXING two pipelines --
                    # and that cannot be fixed by appending, because each channel's grid is
                    # anchored at its first stored sample (docs/ncf_pipeline_stages/
                    # xd_mtan_rung_smoke_test/REPORT.md 4.1). Record that instead of
                    # silently stamping this run's level over it.
                    if "patch_level" not in grp.attrs:
                        has_prior_data = any(k != "_stationxml_raw" for k in grp.keys())
                        grp.attrs["patch_level"] = 1 if has_prior_data else PIPELINE_PATCH_LEVEL
                        if has_prior_data:
                            grp.attrs["patch_level_mixed"] = f"1+{PIPELINE_PATCH_LEVEL}"
                    elif int(grp.attrs["patch_level"]) != PIPELINE_PATCH_LEVEL:
                        grp.attrs["patch_level_mixed"] = \
                            f"{int(grp.attrs['patch_level'])}+{PIPELINE_PATCH_LEVEL}"
                    # Store the SAME inventory the response was actually removed with, so
                    # the shard is self-describing and a later reader can check the
                    # calibration rather than trust the units label.
                    xml_to_store = station_xml if os.path.exists(station_xml) else (
                        xml_files[0] if xml_files else None)
                    if xml_to_store and "_stationxml_raw" not in grp:
                        with open(xml_to_store, "rb") as xf:
                            grp.create_dataset("_stationxml_raw", data=np.void(xf.read()))

                    for tr, response_removed, azimuth, dip, units_out in day_traces:
                        channel = tr.stats.channel
                        data = tr.data.astype(np.float32)
                        units = units_out                                  # [PATCH 4] was: "m" if response_removed else "counts"
                        # [SCHEMA v2] Absolute-grid write. Position depends only on the
                        # day's own timestamp, so this is O(1) and order-independent --
                        # an earlier year can be added later without touching anything
                        # else. Overlap is no longer an error: the same instant is the
                        # same slot, so a duplicate day is an idempotent overwrite. That
                        # removes v1's trim/skip/refuse-on-overlap handling entirely
                        # (and with it the 18%-of-days losses those thresholds caused).
                        status = write_channel_day(grp, channel, data, tr.stats.sampling_rate,
                                                    tr.stats.starttime, units,
                                                    azimuth=azimuth, dip=dip)
                        if status.startswith("REFUSED"):
                            # Now only a genuine anomaly: before the epoch, or a
                            # sampling-rate change mid-channel.
                            day_errors[f"{day_str}/{channel}"] = status
                            day_refused = True
                            continue
                        meta_entry = channel_meta.setdefault(
                            channel, dict(n_samples=0, sampling_rate=tr.stats.sampling_rate))
                        meta_entry["n_samples"] += len(data)
                if day_refused:
                    # [PATCH 2] a refused day used to be marked done anyway (silently lost). Now it is NOT marked done
                    # (a resubmit retries it) and is counted in the result JSON (n_days_refused / day_errors).
                    n_days_refused += 1
                    continue
                # File is now safely closed -- only mark the day done AFTER that, so
                # day_state can never claim a day is in the shard when it isn't.
                done_days.add(day_str)
                save_day_state()  # checkpoint after EVERY day, not just at the end
                n_days_processed += 1
            except Exception as de:
                # One bad day doesn't sink the whole station -- move on, keep the
                # checkpoint where it is (this day is NOT marked done, so a
                # resubmit will retry it), record what happened.
                day_errors[day_str] = f"{type(de).__name__}: {de}"

        if n_dead_channel_days:
            # Visible exclusion, not a silent one: these channel-days carried a single
            # constant value (dead/railed digitizer) and were dropped before packaging.
            result["n_dead_channel_days"] = n_dead_channel_days
            result["dead_channels"] = dict(dead_channels)
        result.update(preprocess_ok=n_days_processed > 0, package_ok=n_days_processed > 0,
                       preprocess_elapsed_s=time.time() - t0, n_days_processed=n_days_processed,
                       n_processed=len(channel_meta), channel_meta=channel_meta,
                       h5_size_bytes=os.path.getsize(h5_path) if os.path.exists(h5_path) else 0,
                       packaged_h5_path=h5_path, n_days_refused=n_days_refused,
                       n_days_qc_flagged=sum(1 for v in qc_all.values() if any(c.get("flag") for c in v.values())),
                       qc_sidecar=qc_path, day_notes=day_notes,
                       patch_level=PIPELINE_PATCH_LEVEL,
                       n_channels_response_ok=len(channels_response_ok),
                       n_channels_total=len(channels_seen),
                       response_ok=bool(channels_seen) and channels_response_ok == channels_seen,
                       response_failures=response_failures,
                       schema_version=2)
        if day_errors:
            result["day_errors"] = day_errors
    except Exception as e:
        result.update(preprocess_elapsed_s=time.time() - t0, preprocess_error=f"{type(e).__name__}: {e}",
                       n_days_processed=n_days_processed)

# Raw SEED is deliberately NOT purged here -- the inspector purges it once it has
# independently confirmed the master-h5 copy is intact (docs/ncf_pipeline_stages/
# PROGRESS.md's discard-after-proof principle, applied per-station).
result["raw_seed_kept_at"] = work_dir

# Atomic write (temp file + rename), matching the pattern already used for state files
# elsewhere in this framework (logger.py/inspector.py's save_state) -- a plain
# `open(...).write()` here leaves a window where `master.py progress`, run frequently by
# more than one person now, could read a half-written file and crash on invalid JSON.
# rename() is atomic on the same filesystem, so a reader always sees either the old
# content or the complete new content, never a partial write.
# MERGE, do not clobber, when this run did not do the acquisition.
#
# With SKIP_PACKAGE/SKIP_DOWNLOAD a station is produced by TWO runs and the second
# writes last. Measured 2026-10-13: phase 2 replaced phase 1's download_elapsed_s of
# 33.07 s with its own no-op 0.069 s. A run that did not download must not assert
# download facts.
#
# The field list is explicit on purpose. A blanket merge would also carry STALE
# PACKAGING fields forward from an earlier run -- the accumulation that made shards
# disagree with their result JSONs (R-17/R-19).
ACQUISITION_FIELDS = (
    "download_ok", "download_bytes", "download_elapsed_s", "n_download_retries",
    "downloader_builds", "download_year_range", "n_channels",
    "discovery_contradiction", "raw_seed_kept_at",
)
if SKIP_DOWNLOAD and os.path.exists(result_path):
    try:
        with open(result_path) as f:
            _prior = json.load(f)
    except (ValueError, OSError):
        _prior = {}
    _restored = []
    for _k in ACQUISITION_FIELDS:
        if _k in _prior:
            if result.get(_k) != _prior[_k]:
                _restored.append(_k)
            result[_k] = _prior[_k]
    if _restored:
        result["acquisition_fields_from_prior_run"] = _restored

tmp_path = result_path + ".tmp"
with open(tmp_path, "w") as f:
    json.dump(result, f)
os.replace(tmp_path, result_path)
print(json.dumps(result))
