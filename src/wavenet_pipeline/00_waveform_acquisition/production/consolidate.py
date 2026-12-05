#!/usr/bin/env python
"""Stage 6: normalise each campaign's shards, then merge them into one shard per station.

TWO PHASES, deliberately separated (PI, 2026-12-04: package individually before merging).

  normalise  per (campaign, station) -> one contribution shard in the canonical schema,
             with the admission predicate applied and every exclusion recorded.
             Embarrassingly parallel, restartable, one writer per output.

  merge      per station -> union the contributions on the shared absolute day grid.
             Pure index arithmetic: no unit conversion, no resampling, no per-campaign
             branching, because normalise already removed every difference.

WHY IT IS SAFE TO RUN AGAINST A LIVE CAMPAIGN. Three properties, together:

  * the 1970-anchored absolute day grid makes a late-arriving day an O(1) insert, never
    a reflow -- a day's index does not depend on what arrived before it;
  * each output records a `_contributions` table of (campaign, source, sha256, days),
    and a contribution is incorporated iff its sha256 is absent -- so re-running over
    unchanged input is a NO-OP and re-running after the campaign grows picks up exactly
    what is new;
  * admitted days are append-only; a better copy arriving later is recorded as a
    supersession, never an in-place overwrite.

So MERGE is continuous and RELEASE is a tagged snapshot. Only the release needs the
campaign to hold still, and only for as long as it takes to checksum.

ADMISSION IS UNITS ONLY (PI, 2026-10-08). Sampling-rate jitter is accepted and recorded;
QC flags travel with the data as advisory metadata. A day that fails is never silently
dropped -- it is written to the exclusions table with a reason, because the index has to
answer "what do we hold that we chose not to use, and why" (§1).

WHAT THIS DELIBERATELY DOES NOT DO. It does not repair R-22. The packaged shards key
channels by code alone, with no location dimension -- that IS the defect -- so a shard
holding BH1;BH2;BHE;BHN;BHZ from two instruments cannot have its days re-attributed after
the fact. Collisions are DETECTED, RECORDED, and the station marked as needing a
re-package from raw. Pretending to resolve it would bury the problem in the product.

    consolidate.py normalise --campaign v2 --station NET.STA --out DIR [--build-dir D]
    consolidate.py merge     --station NET.STA --contrib DIR --out DIR
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np

SCHEMA_VERSION = 3
EPOCH_DAY0 = "1970-01-01"
# Admission. PI 2026-10-08: clean means units, nothing else.
ADMIT_UNITS = "m"


def sha256_of(path, chunk=1 << 22):
    """Identity of a contribution. Hashing a multi-GB shard costs ~seconds at 500 MB/s and
    is what makes re-runs a no-op rather than a rebuild."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def attr_str(g, key, default=""):
    v = g.attrs.get(key, default)
    return v.decode() if isinstance(v, bytes) else str(v)


def xml_locations_for_band(raw, band):
    """Which location codes this station's own metadata lists for a band.

    More than one means the shard's flat channel names may have merged instruments --
    R-22. Detected here; never 'fixed' here.
    """
    import re
    if isinstance(raw, np.ndarray):
        raw = raw.tobytes()
    if isinstance(raw, str):
        raw = raw.encode()
    locs = set()
    for m in re.finditer(rb'<Channel\b[^>]*>', raw, re.I):
        tag = m.group(0)
        c = re.search(rb'\bcode="([^"]+)"', tag)
        l = re.search(rb'\blocationCode="([^"]*)"', tag)
        if c and c.group(1).decode(errors="replace")[:2].upper() == band.upper():
            locs.add((l.group(1).decode(errors="replace") if l else ""))
    return sorted(locs)


def read_coverage(gin, ch):
    """The channel's coverage bitmap, (array, status).

    Reading it FORCES inflation, and that is the point. `h5py.copy()` moves compressed
    chunks without inflating them, so a corrupt `_coverage` block passes straight through
    normalise and only detonates in the merge -- which is precisely how three stations
    (II.RPN, NU.BILN, PQ.NAB2) came to look unopenable when in fact only their bitmaps
    were damaged and every sample was intact. Verify the artifact, not the label (§7).
    """
    if "_coverage" not in gin or ch not in gin["_coverage"]:
        return None, "absent"
    try:
        return gin["_coverage"][ch][:].astype(bool), "read"
    except Exception:
        return None, "unreadable"


def derive_coverage(dset, n_days, block=64):
    """Rebuild a lost coverage bitmap from the samples themselves.

    A day is present iff it holds at least one nonzero sample. The array is created with
    fillvalue=0.0 and never written for an absent day, so "all zero" IS "absent" by
    construction. The test errs in the safe direction: the failure mode this project cares
    about is claiming a day that holds nothing (D-1, silently fabricated presence, which
    cross-correlates rather than failing), and a presence test taken FROM the data cannot
    make that error. The opposite error -- discarding a genuinely all-zero day -- discards
    a day that carries no signal to correlate.

    Damage-tolerant: a block that will not inflate is retried day by day, and a day that
    still will not read is marked absent, because a day that cannot be read cannot be
    delivered whatever the bitmap says.
    """
    cov = np.zeros(n_days, dtype=bool)
    n = dset.shape[0]
    for s in range(0, n_days, block):
        e = min(s + block, n_days)
        lo, hi = s * 86400, min(e * 86400, n)
        if hi <= lo:
            break
        try:
            a = dset[lo:hi]
        except Exception:
            for d in range(s, e):
                dlo, dhi = d * 86400, min((d + 1) * 86400, n)
                if dhi <= dlo:
                    continue
                try:
                    cov[d] = bool(np.any(dset[dlo:dhi]))
                except Exception:
                    pass                    # unreadable -> undeliverable -> absent
            continue
        for d in range(s, e):
            o = (d - s) * 86400
            seg = a[o:o + 86400]
            if seg.size and np.any(seg):
                cov[d] = True
    return cov


def normalise(args):
    """One campaign's shard -> one canonical contribution. Never modifies the source."""
    src = args.source
    key = args.station
    out_path = os.path.join(args.out, "{}__{}.h5".format(args.campaign, key))
    if not os.path.exists(src):
        print(json.dumps({"station": key, "campaign": args.campaign,
                          "status": "source_missing", "source": src}))
        return 0

    sha = sha256_of(src)
    # Idempotence: an existing contribution built from the same bytes is already correct.
    if os.path.exists(out_path):
        try:
            with h5py.File(out_path, "r", locking=False) as f:
                if attr_str(f, "source_sha256") == sha:
                    print(json.dumps({"station": key, "campaign": args.campaign,
                                      "status": "already_current", "sha256": sha}))
                    return 0
        except Exception:
            pass        # unreadable prior output is rebuilt, not trusted

    build_dir = args.build_dir or args.out
    tmp = os.path.join(build_dir, ".tmp_{}__{}.h5".format(args.campaign, key))
    admitted = {}
    excluded = []
    collisions = {}
    rebuilt = {}
    t0 = time.time()

    with h5py.File(src, "r", locking=False) as fin:
        gname = list(fin.keys())[0]
        gin = fin[gname]
        channels = [c for c in gin if not c.startswith("_")]
        raw_xml = gin["_stationxml_raw"][()] if "_stationxml_raw" in gin else None

        with h5py.File(tmp, "w") as fout:
            gout = fout.create_group(gname)
            for k, v in gin.attrs.items():
                gout.attrs[k] = v
            fout.attrs["schema_version"] = SCHEMA_VERSION
            fout.attrs["day_grid_epoch"] = EPOCH_DAY0
            fout.attrs["source_campaign"] = args.campaign
            fout.attrs["source_path"] = src
            fout.attrs["source_sha256"] = sha
            fout.attrs["built_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            fout.attrs["built_by"] = os.path.basename(__file__)

            cov = gout.create_group("_coverage")
            for ch in channels:
                d = gin[ch]
                units = attr_str(d, "units")
                n_src = int(d.shape[0])
                n_days = -(-n_src // 86400)
                bits, cstat = read_coverage(gin, ch)
                if cstat == "unreadable":
                    # The bitmap is corrupt but the samples may be perfectly fine. Rebuild
                    # presence from the data instead of declaring the station lost: II.RPN,
                    # NU.BILN and PQ.NAB2 each looked unopenable on this alone, and between
                    # them hold every sample intact.
                    bits = derive_coverage(d, n_days)
                    rebuilt[ch] = int(bits.sum())
                if units != ADMIT_UNITS:
                    excluded.append({"channel": ch, "reason": "units=" + (units or "?"),
                                     "days": int(bits.sum()) if bits is not None else 0})
                    continue
                if args.safe_copy:
                    # Day-wise rebuild instead of a bulk copy. `copy()` moves compressed
                    # chunks by walking the chunk index, so a damaged B-tree kills the
                    # PROCESS -- AT.MID's v2 shard segfaults h5py outright (rc=-11, empty
                    # stderr), which no try/except can catch. Reading on the day boundary
                    # does not walk that index and recovers everything either side of the
                    # damage. Slower, so it is opt-in rather than the default.
                    out = gout.create_dataset(ch, shape=(n_src,), dtype="f4",
                                              chunks=(86400,), compression="gzip",
                                              fillvalue=0.0)
                    for k, v in d.attrs.items():
                        out.attrs[k] = v
                    got = np.zeros(n_days, dtype=bool)
                    for day in np.flatnonzero(bits if bits is not None
                                              else np.ones(n_days, bool)):
                        lo, hi = int(day) * 86400, min((int(day) + 1) * 86400, n_src)
                        if hi <= lo:
                            continue
                        try:
                            out[lo:hi] = d[lo:hi]
                            got[day] = True
                        except Exception:
                            pass
                    dropped = int((bits.sum() if bits is not None else n_days) - got.sum())
                    if dropped:
                        excluded.append({"channel": ch, "days": dropped,
                                         "reason": "unreadable in the source shard "
                                                   "(recovered day-wise after a bulk-copy "
                                                   "failure)"})
                    bits = got
                else:
                    # Byte-level carry-over. The day grid is already absolute, so this is
                    # not a re-gridding.
                    gin.copy(ch, gout)
                if bits is not None:
                    cov.create_dataset(ch, data=bits.astype("u1"), compression="gzip")
                admitted[ch] = int(bits.sum()) if bits is not None else 0
            if raw_xml is not None:
                gout.create_dataset("_stationxml_raw", data=gin["_stationxml_raw"][()])
                # R-22 detection, recorded not repaired
                for band in sorted({c[:2].upper() for c in admitted}):
                    locs = xml_locations_for_band(raw_xml, band)
                    if len(locs) > 1:
                        collisions[band] = locs

            meta = {"admitted": admitted, "excluded": excluded,
                    "location_collisions": collisions,
                    "coverage_rebuilt_from_samples": rebuilt,
                    "needs_repackage_r22": bool(collisions)}
            gout.create_dataset("_normalise_report",
                                data=np.frombuffer(json.dumps(meta).encode(), dtype="u1"))

    os.replace(tmp, out_path) if os.path.dirname(tmp) == os.path.dirname(out_path) \
        else (shutil.move(tmp, out_path))
    print(json.dumps({"station": key, "campaign": args.campaign, "status": "built",
                      "sha256": sha, "n_admitted": len(admitted),
                      "coverage_rebuilt": rebuilt, "safe_copy": bool(args.safe_copy),
                      "n_excluded": len(excluded),
                      "days_admitted": int(sum(admitted.values())),
                      "r22_collision": bool(collisions),
                      "elapsed_s": round(time.time() - t0, 1), "out": out_path}))
    return 0


def _days_of(grp, ch):
    if "_coverage" in grp and ch in grp["_coverage"]:
        return int(np.count_nonzero(grp["_coverage"][ch][:]))
    return 0


def _runs(mask):
    """Contiguous True runs as (start, stop). Copying a 400-day run as one slice instead of
    400 slices is the difference between seconds and minutes per channel."""
    if not mask.any():
        return []
    d = np.diff(mask.astype(np.int8))
    starts = list(np.flatnonzero(d == 1) + 1)
    stops = list(np.flatnonzero(d == -1) + 1)
    if mask[0]:
        starts.insert(0, 0)
    if mask[-1]:
        stops.append(mask.size)
    return list(zip(starts, stops))


def merge(args):
    """Union the contributions for one station onto the shared absolute day grid.

    Pure index arithmetic. No unit conversion, no resampling, no per-campaign branching --
    Phase N removed every difference, which is the entire reason it exists.

    PRECEDENCE. Admission is units-only, so every admitted day is equally clean and
    "quality first, campaign second" collapses to campaign order among equals. A day is
    taken from the first contribution that holds it, in --order, and the winner is recorded
    per day so the choice is auditable rather than implied.
    """
    key = args.station
    srcs = []
    order = args.order.split(",")
    for camp in order:
        p = os.path.join(args.contrib, "{}__{}.h5".format(camp, key))
        if os.path.exists(p):
            srcs.append((camp, p))
    if not srcs:
        print(json.dumps({"station": key, "status": "no_contributions"}))
        return 0

    out_path = os.path.join(args.out, key + ".h5")
    want = {}
    for camp, p in srcs:
        want[camp] = sha256_of(p)

    # Idempotence: if the output already incorporates exactly these contributions, stop.
    if os.path.exists(out_path):
        try:
            with h5py.File(out_path, "r", locking=False) as f:
                have = json.loads(bytes(f["_contributions"][()]).decode())
                if {c["campaign"]: c["sha256"] for c in have} == want:
                    print(json.dumps({"station": key, "status": "already_current",
                                      "contributions": len(srcs)}))
                    return 0
        except Exception:
            pass

    lock_release = None
    if args.lock_root:
        from lockutil import acquire_station_lock       # R-26: one writer per shard
        lock_release = acquire_station_lock(args.lock_root, key)

    build = args.build_dir or args.out
    tmp = os.path.join(build, ".tmp_merge_{}.h5".format(key))
    contributions, exclusions = [], []
    per_channel = {}
    # days a source's coverage claims but whose samples lie beyond its channel array
    short = {}
    # days a source holds but whose compressed blocks will not inflate (D-2)
    unreadable = {}
    # days some source could physically hold that NO source could actually deliver
    lost = {}
    t0 = time.time()
    try:
        handles = [(camp, h5py.File(p, "r", locking=False), p) for camp, p in srcs]
        gname = list(handles[0][1].keys())[0]

        with h5py.File(tmp, "w") as fout:
            gout = fout.create_group(gname)
            for k, v in handles[0][1][gname].attrs.items():
                gout.attrs[k] = v
            fout.attrs["schema_version"] = SCHEMA_VERSION
            fout.attrs["day_grid_epoch"] = EPOCH_DAY0
            fout.attrs["built_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            cov_out = gout.create_group("_coverage")
            src_out = gout.create_group("_day_source")

            channels = sorted({c for _, h, _ in handles for c in h[gname]
                               if not c.startswith("_")})
            for ch in channels:
                members = [(i, camp, h) for i, (camp, h, _) in enumerate(handles)
                           if ch in h[gname]]
                n = max(h[gname][ch].shape[0] for _, _, h in members)
                L = max(h[gname]["_coverage"][ch].shape[0] for _, _, h in members
                        if "_coverage" in h[gname] and ch in h[gname]["_coverage"])
                dset = gout.create_dataset(ch, shape=(n,), dtype="f4",
                                           chunks=(86400,), compression="gzip",
                                           fillvalue=0.0)
                for k, v in members[0][2][gname][ch].attrs.items():
                    dset.attrs[k] = v
                taken = np.zeros(L, dtype=bool)
                origin = np.zeros(L, dtype="u1")       # 0 = no day, else index+1 in --order
                counts = {}
                # days SOME contribution both claims and can physically hold -- the only
                # days whose absence from the product is a real loss
                holdable = np.zeros(L, dtype=bool)
                for i, camp, h in members:
                    gi = h[gname]
                    cv = np.zeros(L, dtype=bool)
                    a = gi["_coverage"][ch][:].astype(bool)
                    cv[:min(a.size, L)] = a[:min(a.size, L)]
                    n_src = gi[ch].shape[0]
                    # Days holding AT LEAST ONE sample. Using n_src // 86400 would drop the
                    # final partial day of every channel -- a day with fewer than 86,400
                    # samples is truncated, not absent, and discarding it would have
                    # silently deleted real data from most channels in the corpus.
                    avail = -(-n_src // 86400)
                    inb = np.zeros(L, dtype=bool)
                    inb[:min(avail, L)] = True
                    # A `_coverage` bit beyond the end of the channel array claims data the
                    # file does not contain. Admitting it produced a product asserting
                    # coverage for days holding nothing -- silently fabricated presence,
                    # which for NCF cross-correlates rather than failing. PS.TGY showed it
                    # as BHZ days=31 with both campaigns contributing 0 (D-1).
                    beyond = np.flatnonzero(cv & ~inb)
                    if beyond.size:
                        short.setdefault(ch, {})[camp] = [int(d) for d in beyond]
                    cv &= inb
                    holdable |= cv
                    new = cv & ~taken
                    if not new.any():
                        counts[camp] = 0
                        continue
                    moved = 0
                    copied = np.zeros(L, dtype=bool)
                    bad = []
                    for s, e in _runs(new):
                        s, e = int(s), int(e)
                        lo, hi = s * 86400, min(e * 86400, n_src)
                        if hi <= lo:
                            continue
                        try:
                            dset[lo:hi] = gi[ch][lo:hi]
                            copied[s:e] = True
                            moved += e - s
                        except Exception:
                            # One corrupt gzip block condemns the whole slice, so fall back
                            # to the 86,400-sample chunk the shard was written with. Damage
                            # then costs the DAY that carries it instead of the run that
                            # contains it: measured across the 15 affected stations, 141
                            # channel-days of 179,804 are unreadable (0.078%), so a run-level
                            # or campaign-level write-off would discard ~99.9% good data to
                            # avoid 0.1% bad. Days left unclaimed here stay in `new` for the
                            # next contribution, which gives per-DAY campaign fallback for
                            # free -- the right granularity for D-2's option (a).
                            for d in range(s, e):
                                dlo, dhi = d * 86400, min((d + 1) * 86400, n_src)
                                if dhi <= dlo:
                                    continue
                                try:
                                    dset[dlo:dhi] = gi[ch][dlo:dhi]
                                    copied[d] = True
                                    moved += 1
                                except Exception:
                                    bad.append(int(d))
                    if bad:
                        unreadable.setdefault(ch, {})[camp] = bad
                    taken |= copied
                    origin[copied] = i + 1
                    # int(), because _runs() yields numpy integers and the status line is
                    # JSON. The first run of this at scale wrote 208 correct products and
                    # then died on json.dumps, which the driver read as 208 failures.
                    counts[camp] = int(moved)
                gone = np.flatnonzero(holdable & ~taken)
                if gone.size:
                    lost[ch] = [int(d) for d in gone]
                cov_out.create_dataset(ch, data=taken.astype("u1"), compression="gzip")
                src_out.create_dataset(ch, data=origin, compression="gzip")
                per_channel[ch] = {"days": int(taken.sum()), "by_campaign": counts}

            for camp, h, p in handles:
                rep = {}
                if "_normalise_report" in h[gname]:
                    rep = json.loads(bytes(h[gname]["_normalise_report"][()]).decode())
                contributions.append({"campaign": camp, "source": p,
                                      "sha256": want[camp],
                                      "incorporated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                      "r22_collision": bool(rep.get("location_collisions"))})
                for e in rep.get("excluded", []):
                    exclusions.append(dict(e, campaign=camp))
            # Exclusions carry DAY INDICES, not just counts. Two reasons: the verifier has
            # to decide whether a day absent from the product was excluded on purpose or
            # lost silently, and it cannot do that from a count; and Stage 6B's index is
            # specified per station-channel-day. The per-campaign rows say WHY a given
            # campaign could not supply a day; the "*" rows say what the product actually
            # lacks after every campaign has been tried. A day can appear in both.
            for ch, per in short.items():
                for camp, days in per.items():
                    exclusions.append({"channel": ch, "campaign": camp, "days": len(days),
                                       "day_index": days,
                                       "reason": "coverage claims days beyond the end of "
                                                 "the source channel array"})
            for ch, per in unreadable.items():
                for camp, days in per.items():
                    exclusions.append({"channel": ch, "campaign": camp, "days": len(days),
                                       "day_index": days,
                                       "reason": "unreadable compressed block in the "
                                                 "source shard"})
            for ch, days in lost.items():
                exclusions.append({"channel": ch, "campaign": "*", "days": len(days),
                                   "day_index": days,
                                   "reason": "held by no contribution that could deliver "
                                             "it; see the per-campaign rows for this "
                                             "channel"})

            fout.create_dataset("_contributions", data=np.frombuffer(
                json.dumps(contributions).encode(), dtype="u1"))
            fout.create_dataset("_exclusions", data=np.frombuffer(
                json.dumps(exclusions).encode(), dtype="u1"))
            # The campaigns actually PRESENT, in precedence order -- not the requested
            # order. `origin` stores an index into the handles list, which only contains
            # contributions that exist. Writing the full requested order mislabels every
            # day for any station missing an earlier campaign: a v1-only station recorded
            # origin=1 and `order[0]` read "v2", so every day claimed a source that does
            # not hold it. Data was never wrong; provenance was. The verifier caught it.
            fout.create_dataset("_order", data=np.frombuffer(
                json.dumps([c for c, _ in srcs]).encode(), dtype="u1"))
        for _, h, _ in handles:
            h.close()
        shutil.move(tmp, out_path) if os.path.dirname(tmp) != os.path.dirname(out_path) \
            else os.replace(tmp, out_path)
    finally:
        if lock_release:
            lock_release()

    print(json.dumps({"station": key, "status": "built", "contributions": len(srcs),
                      "channels": len(per_channel),
                      "days_total": int(sum(v["days"] for v in per_channel.values())),
                      "per_channel": per_channel, "n_exclusions": len(exclusions),
                      "elapsed_s": round(time.time() - t0, 1), "out": out_path}))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("normalise")
    n.add_argument("--campaign", required=True)
    n.add_argument("--station", required=True)
    n.add_argument("--source", required=True)
    n.add_argument("--out", required=True)
    n.add_argument("--build-dir", default=None,
                   help="node-local scratch; the finished file is moved to --out")
    n.add_argument("--safe-copy", action="store_true",
                   help="rebuild channels day-wise instead of h5py.copy(); slower, but "
                        "survives a damaged chunk index that would segfault the copy")
    n.set_defaults(func=normalise)

    m = sub.add_parser("merge")
    m.add_argument("--station", required=True)
    m.add_argument("--contrib", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--build-dir", default=None)
    m.add_argument("--order", default="v2,v1,samer",
                   help="precedence among EQUALLY CLEAN days; admission is units-only so "
                        "this is the tie-break, not a quality judgement")
    m.add_argument("--lock-root", default=None,
                   help="campaign root holding state/station_locks (R-26)")
    m.set_defaults(func=merge)

    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
