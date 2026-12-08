#!/usr/bin/env python
"""Stage 6B: the master index -- `stations.parquet` + `station_days.parquet`.

AUTHORITATIVE FOR NOTHING. Every number here is derived from the consolidated products and
can be thrown away and rebuilt. The index exists so that "what do we hold, what did we
choose not to use, and why" is answerable without opening 1,700 HDF5 files -- not so that
it becomes a second source of truth that can drift from the shards (§4, 6B goal).

THIS IS THE `MANIFEST.md` THE 2026-09-30 ATOS ARCHIVE PROMISED AND NEVER WROTE. That
archive's README still claims per-file campaign provenance lives beside it; the file does
not exist and never did. So this one is verified by regenerating it and comparing digests,
not by asserting that it is correct.

WHAT IT IS A FUNCTION OF, AND WHAT IT IS NOT. The index reads `stage6/consolidated/`, which
changes ONLY when a merge runs. It does NOT change when the packaging campaign rewrites a
source shard -- that makes a product STALE, which is a release-gate question for 6C
(`stage6_staleness.py`), not an index-determinism question. Keeping those two separate is
what lets the index be rebuilt deterministically while the campaign is still draining.

HASHING A LIVE SOURCE IS A TORN READ, so sources are hashed with a stat taken before AND
after: if size or mtime moved underneath, the hash is discarded and the row records
`src_<c>_sha256_status` saying so, rather than storing a hash of a file that was being
written. 14 source shards were rewritten in the hour before this was first run, so this is
not hypothetical. The product's own `contrib_<c>_sha256` (what the merge actually
incorporated) is recorded alongside, and is the provenance that does not move.

THREE CLASSES OF EXCLUSION, and the difference matters to anyone reading this index:
  * rows carrying a `day_index` list -- the merge knows exactly which days, and why. Three
    reasons: coverage beyond the end of the source array, an unreadable compressed block,
    and campaign "*" meaning no contribution could deliver the day.
  * rows carrying only a COUNT -- the channel was refused at admission (`units=counts`).
    Admission is per channel, so there is no day list to have; this is NOT the same as a
    station that predates the day-index work, and conflating them would misreport the
    corpus. `day_index_known` distinguishes them.
  * coverage REBUILT FROM SAMPLES -- for 3 stations the bitmaps would not inflate and
    presence was derived from the data. Those day lists are DERIVED, not authoritative, and
    the index says so per station (`coverage_derived`).

    stage6_index.py part   --shard N --of M --out DIR [--no-cache]
    stage6_index.py reduce --parts DIR --out DIR
"""
import argparse
import csv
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

from not_earth import is_not_earth, not_earth_by_code

# 2 adds `not_earth` / `not_earth_site`. Three Apollo lunar stations were held as products
# for three months because nothing in any layer asked where a station was. The index is the
# layer everything else reads, so the answer belongs here (clause T5).
# 3 adds `not_earth_source`, and the station-code fallback that makes it necessary. Once
# the 2026-12-08 manifest amendment removed the five Apollo rows, XA.S11 and XA.S15 had no
# coordinates in any layer -- neither was ever delivered -- and silently stopped being
# flagged. The index must still be able to say WHY a station is not in the corpus.
INDEX_SCHEMA = 3
EPOCH = dt.date(1970, 1, 1)
ROOT = "/scratch/tolugboj_lab/wavenet_ncf_production_v2"
S6 = os.path.join(ROOT, "stage6")
CAMPAIGNS = ("v1", "v2")

# Columns that are a function of WHEN the index ran rather than of the shards. They are
# excluded from the determinism digest; everything else is in it.
VOLATILE = ("index_built_at",)


def sha256_of(path, chunk=1 << 23):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def stable_sha256(path):
    """(sha256, status). Refuses to return a hash of a file that moved while being read.

    `os.stat` before and after: a shard the packaging campaign is still growing would
    otherwise be recorded with the hash of a torn read, which is worse than no hash because
    it looks like provenance.
    """
    try:
        a = os.stat(path)
    except OSError as e:
        return None, "stat failed: {}".format(type(e).__name__)
    try:
        d = sha256_of(path)
    except OSError as e:
        return None, "read failed: {}".format(type(e).__name__)
    try:
        b = os.stat(path)
    except OSError as e:
        return None, "stat failed after read: {}".format(type(e).__name__)
    if (a.st_size, a.st_mtime_ns) != (b.st_size, b.st_mtime_ns):
        return None, "source changed while being hashed"
    return d, "ok"


def slot_of(ch):
    """Z / H1 / H2. Horizontals are named N/E **or** 1/2 and treating BH1 as different from
    BHN has produced a wrong completeness number on this project more than once (§6)."""
    c = ch[-1].upper()
    if c == "Z":
        return "Z"
    if c in ("N", "1"):
        return "H1"
    if c in ("E", "2"):
        return "H2"
    return ""


def iso(day):
    return (EPOCH + dt.timedelta(days=int(day))).isoformat()


def read_json_ds(f, name):
    if name not in f:
        return None
    try:
        return json.loads(bytes(f[name][()]).decode())
    except Exception:
        return None


def load_aux():
    """Everything the index must carry that is not inside a product."""
    aux = {}

    fps = {}
    p = os.path.join(ROOT, "manifest", "fps_stations.csv")
    if os.path.exists(p):
        for r in csv.DictReader(open(p)):
            fps["{}.{}".format(r["network"], r["station"])] = r
    aux["fps"] = fps

    retired = {}
    p = os.path.join(S6, "RETIRED_stations.csv")
    if os.path.exists(p):
        for r in csv.DictReader(open(p)):
            retired[r["station"]] = r
    aux["retired"] = retired

    census = {}
    p = os.path.join(S6, "unrepairable_census.csv")
    if os.path.exists(p):
        for r in csv.DictReader(open(p)):
            census[r["station"]] = r
    aux["census"] = census

    rawreg = {}
    p = os.path.join(S6, "raw_seed_registry_merged.csv")
    if os.path.exists(p):
        for r in csv.DictReader(open(p)):
            rawreg[r["station"]] = r
    aux["rawreg"] = rawreg

    worklist = {}
    p = os.path.join(S6, "worklist.txt")
    for line in open(p):
        line = line.strip()
        if not line:
            continue
        key, spec = line.split(None, 1)
        srcs = {}
        for item in spec.split(","):
            camp, path = item.split(":", 1)
            srcs[camp] = path
        worklist[key] = srcs
    aux["worklist"] = worklist
    return aux


def station_rows(key, aux, no_cache, cache):
    """(station_row, [day_rows]) for one station. Opens the product at most once."""
    prod = os.path.join(S6, "consolidated", key + ".h5")
    respath = os.path.join(S6, "results", key + ".json")
    failpath = os.path.join(S6, "results", "_FAILED_" + key + ".json")

    net, _, sta = key.partition(".")
    row = {
        "station": key, "network": net, "sta": sta,
        "status": "", "present_in_corpus": False,
        "latitude": np.nan, "longitude": np.nan, "patch_level": -1,
        "n_channels": 0, "channels": "", "bands": "",
        "slot_Z": False, "slot_H1": False, "slot_H2": False, "has_vertical": False,
        "day_first": -1, "day_last": -1, "date_first": "", "date_last": "",
        "days_any": 0, "days_Z": 0, "days_3c": 0, "channel_days": 0,
        "campaigns": "", "n_contributions": 0, "r22_collision": False,
        "coverage_derived": False, "coverage_derived_channels": "",
        "n_exclusions": 0, "excluded_channel_days": 0, "lost_channel_days": 0,
        "excluded_days_with_index": 0, "excluded_days_count_only": 0,
        "not_earth": False, "not_earth_site": "", "not_earth_source": "",
        "product_path": "", "product_bytes": -1, "product_sha256": "",
        "product_mtime": "", "product_mtime_ns": -1,
        "stale": False, "hardlinked_sources": False,
        "index_schema": INDEX_SCHEMA, "built_at": "",
    }
    for c in CAMPAIGNS:
        row.update({"src_%s_path" % c: "", "src_%s_bytes" % c: -1,
                    "src_%s_mtime" % c: "", "src_%s_mtime_ns" % c: -1,
                    "src_%s_sha256" % c: "", "src_%s_sha256_status" % c: "",
                    "contrib_%s_sha256" % c: ""})

    # ---- result JSON: the recorded verdict, including a legitimate exclusion -------------
    res = None
    if os.path.exists(respath):
        try:
            res = json.load(open(respath))
        except Exception:
            res = None
    if res:
        row["status"] = res.get("status", "")
        derived = {}
        for n in res.get("normalise", []) or []:
            if isinstance(n, dict):
                for ch, d in (n.get("coverage_rebuilt") or {}).items():
                    derived[ch] = int(d)
        if derived:
            row["coverage_derived"] = True
            row["coverage_derived_channels"] = ";".join(sorted(derived))
    elif os.path.exists(failpath):
        row["status"] = "failed"

    # ---- aux ----------------------------------------------------------------------------
    f = aux["fps"].get(key)
    row["in_fps_manifest"] = f is not None
    row["fps_rank"] = int(f["rank"]) if f and f.get("rank") else -1
    row["fps_lat"] = float(f["lat"]) if f and f.get("lat") else np.nan
    row["fps_lon"] = float(f["lon"]) if f and f.get("lon") else np.nan

    # Set from the MANIFEST position first, so a station we do not hold is still answered.
    # Refined below from the product's own coordinates once it is opened.
    site = is_not_earth(row["fps_lat"], row["fps_lon"])
    row["not_earth"] = site is not None
    row["not_earth_site"] = site or ""
    row["not_earth_source"] = "manifest_position" if site else ""

    # *** AND A NAME FALLBACK WHEN NO POSITION EXISTS ANYWHERE. Added 2026-12-08. ***
    # The 2026-12-08 manifest amendment removed the five Apollo rows, which were the only
    # coordinates we ever held for XA.S11 and XA.S15 -- neither was delivered, so there is
    # no product to read a position from either. Without this they revert to looking like
    # any other retired or absent station, and the index stops being able to say WHY they
    # are not in the corpus. Position still wins wherever a position exists; this only
    # answers when none does, and `not_earth_source` records which test fired.
    if not row["not_earth"] and (row["fps_lat"] != row["fps_lat"]):      # NaN -> no position
        site = not_earth_by_code(key)
        if site:
            row["not_earth"] = True
            row["not_earth_site"] = site
            row["not_earth_source"] = "station_code_fallback"

    r = aux["retired"].get(key)
    row["retired"] = r is not None
    row["retired_reason_code"] = r["reason_code"] if r else ""
    row["retired_reopen_when"] = r["reopen_when"] if r else ""
    row["retired_on"] = r["retired_on"] if r else ""

    c = aux["census"].get(key)
    row["census_route"] = c["route"] if c else ""
    row["census_defects"] = c["defects"] if c else ""
    row["census_raw_copies"] = int(c["raw_copies"]) if c and c.get("raw_copies") else -1

    rr = aux["rawreg"].get(key)
    row["raw_copies"] = int(rr["n_copies"]) if rr else 0
    row["raw_hosts"] = rr["hosts"] if rr else ""

    # ---- sources: live stat + a hash that refuses a torn read ---------------------------
    srcs = aux["worklist"].get(key, {})
    inodes = {}
    for camp, path in sorted(srcs.items()):
        if camp not in CAMPAIGNS:
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        row["src_%s_path" % camp] = path
        row["src_%s_bytes" % camp] = st.st_size
        row["src_%s_mtime_ns" % camp] = st.st_mtime_ns
        row["src_%s_mtime" % camp] = time.strftime(
            "%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime))
        inodes.setdefault((st.st_dev, st.st_ino), []).append(camp)
        ck = "{}|{}|{}".format(path, st.st_size, st.st_mtime_ns)
        if not no_cache and ck in cache:
            d, status = cache[ck], "ok (cached)"
        else:
            d, status = stable_sha256(path)
            if d:
                cache[ck] = d
        row["src_%s_sha256" % camp] = d or ""
        row["src_%s_sha256_status" % camp] = status
    # TM.SRDT and PS.TGY have v1/v2 hardlinked to ONE inode: recorded as two contributions
    # but carrying zero redundancy. Anything claiming "held twice" must check this.
    row["hardlinked_sources"] = any(len(v) > 1 for v in inodes.values())

    if not os.path.exists(prod):
        if not row["status"]:
            row["status"] = "retired" if row["retired"] else "absent"
        return row, []

    # ---- the product --------------------------------------------------------------------
    row["present_in_corpus"] = True
    row["product_path"] = prod
    pst = os.stat(prod)
    row["product_bytes"] = pst.st_size
    row["product_mtime_ns"] = pst.st_mtime_ns
    row["product_mtime"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(pst.st_mtime))
    pk = "P|{}|{}|{}".format(prod, pst.st_size, pst.st_mtime_ns)
    if not no_cache and pk in cache:
        row["product_sha256"] = cache[pk]
    else:
        d, _ = stable_sha256(prod)
        row["product_sha256"] = d or ""
        if d:
            cache[pk] = d

    newest_src = max([row["src_%s_mtime_ns" % c] for c in CAMPAIGNS] + [-1])
    row["stale"] = newest_src > pst.st_mtime_ns

    days = []
    with h5py.File(prod, "r", locking=False) as fh:
        row["built_at"] = str(fh.attrs.get("built_at", ""))
        contributions = read_json_ds(fh, "_contributions") or []
        exclusions = read_json_ds(fh, "_exclusions") or []
        order = read_json_ds(fh, "_order") or []

        row["n_contributions"] = len(contributions)
        row["campaigns"] = ";".join(c.get("campaign", "") for c in contributions)
        row["r22_collision"] = any(c.get("r22_collision") for c in contributions)
        for c in contributions:
            if c.get("campaign") in CAMPAIGNS:
                row["contrib_%s_sha256" % c["campaign"]] = c.get("sha256", "")

        gname = [k for k in fh.keys() if not k.startswith("_")]
        if not gname:
            return row, []
        G = fh[gname[0]]
        for k in ("latitude", "longitude", "patch_level"):
            if k in G.attrs:
                try:
                    row[k] = float(G.attrs[k]) if k != "patch_level" else int(G.attrs[k])
                except Exception:
                    pass

        chans = sorted(c for c in G if not c.startswith("_"))
        row["n_channels"] = len(chans)
        row["channels"] = ";".join(chans)
        row["bands"] = ";".join(sorted({c[:2].upper() for c in chans}))

        cov = G.get("_coverage")
        dsrc = G.get("_day_source")
        if cov is None:
            return row, []
        L = 0
        for ch in chans:
            if ch in cov:
                L = max(L, int(cov[ch].shape[0]))
        if L == 0:
            return row, []

        un = {"Z": np.zeros(L, bool), "H1": np.zeros(L, bool), "H2": np.zeros(L, bool)}
        anyd = np.zeros(L, bool)
        cdays = 0
        for ch in chans:
            if ch not in cov:
                continue
            a = cov[ch][:].astype(bool)
            b = np.zeros(L, bool)
            b[:a.size] = a
            anyd |= b
            s = slot_of(ch)
            if s:
                un[s] |= b
            idxs = np.flatnonzero(b)
            cdays += int(idxs.size)
            if idxs.size == 0:
                continue
            # which campaign actually supplied each day -- origin is an index into _order
            if dsrc is not None and ch in dsrc:
                o = dsrc[ch][:]
                oo = np.zeros(L, dtype=o.dtype)
                oo[:o.size] = o
                camps = [order[int(v) - 1] if 0 < int(v) <= len(order) else ""
                         for v in oo[idxs]]
            else:
                camps = [""] * idxs.size
            for d, cm in zip(idxs, camps):
                days.append((key, ch, s, int(d), iso(d), cm, True, "", 1, True))

        # Refine from the PRODUCT's own coordinates. Either source being off-world is
        # enough -- a disagreement between manifest and product is itself a reason to
        # look, never a reason to pass.
        site = is_not_earth(row["latitude"], row["longitude"])
        if site:
            row["not_earth"] = True
            row["not_earth_site"] = site
            # POSITION OVERRIDES THE NAME FALLBACK as the recorded source, because it is
            # the stronger evidence and the fallback may have already fired on a station
            # whose manifest row was removed. Without this the three Apollo products we
            # actually hold -- whose own coordinates prove the case -- would be recorded
            # as having been caught by a name lookup.
            row["not_earth_source"] = "product_position"
        if row["not_earth"]:
            # REMOVED FROM THE CORPUS, NOT FROM THE DISK (PI, 2026-12-07: "remove moon
            # from index. No need to delete from archive: retire.").
            #
            # `present_in_corpus` stays TRUE because it is a statement about the
            # filesystem and the file is still there. Lying about it would break
            # `stage6_ship.py`, which diffs `product_sha256` against the archive's own
            # index copy to decide what to send -- a station that vanished from the index
            # while its bytes sat in the archive would read as permanent drift on every
            # future sync. The exclusion is carried by `status` and `not_earth`, and the
            # corpus TOTALS in `do_reduce` are what actually drop it.
            row["status"] = "retired_not_earth"

        row["days_any"] = int(anyd.sum())
        row["days_Z"] = int(un["Z"].sum())
        row["days_3c"] = int((un["Z"] & un["H1"] & un["H2"]).sum())
        row["channel_days"] = cdays
        row["slot_Z"] = bool(un["Z"].any())
        row["slot_H1"] = bool(un["H1"].any())
        row["slot_H2"] = bool(un["H2"].any())
        row["has_vertical"] = row["slot_Z"]
        nz = np.flatnonzero(anyd)
        if nz.size:
            row["day_first"], row["day_last"] = int(nz[0]), int(nz[-1])
            row["date_first"], row["date_last"] = iso(nz[0]), iso(nz[-1])

        # ---- exclusions: every one, with its reason -------------------------------------
        #
        # THE `campaign="*"` ROWS ARE A ROLL-UP, NOT AN EXTRA LOSS. consolidate.py writes a
        # per-campaign row saying why THAT campaign could not supply a day, and then a "*"
        # row saying what the product lacks after every campaign was tried -- and says
        # outright that a day can appear in both. Summing the two together double-counts:
        # II.RPN's 10 day-indexed exclusions are 5 real days reported twice. So they are
        # accounted separately: `excluded_channel_days` is what a campaign could not give,
        # `lost_channel_days` is what the PRODUCT actually lacks, and only the second is a
        # loss. Both still get day rows, distinguishable by `campaign`.
        row["n_exclusions"] = len(exclusions)
        tot = withidx = cntonly = lost = 0
        for e in exclusions:
            ch = e.get("channel", "")
            cm = e.get("campaign", "")
            why = e.get("reason", "")
            n = int(e.get("days", 0) or 0)
            rollup = (cm == "*")
            if rollup:
                lost += n
            else:
                tot += n
            di = e.get("day_index")
            if di:
                if not rollup:
                    withidx += len(di)
                for d in di:
                    days.append((key, ch, slot_of(ch), int(d), iso(d), cm, False, why,
                                 1, True))
            else:
                if not rollup:
                    cntonly += n
                days.append((key, ch, slot_of(ch), -1, "", cm, False, why, n, False))
        row["excluded_channel_days"] = tot
        row["lost_channel_days"] = lost
        row["excluded_days_with_index"] = withidx
        row["excluded_days_count_only"] = cntonly

    return row, days


DAY_COLS = ["station", "channel", "slot", "day_index", "date", "campaign",
            "admitted", "reason", "n_days", "day_index_known"]


def do_part(a):
    aux = load_aux()
    # The index covers the UNION of the corpus and the manifest, so a station we do NOT
    # hold is a row with a reason rather than an absence the reader has to notice.
    keys = set(aux["worklist"]) | set(aux["fps"]) | set(aux["retired"]) | set(aux["census"])
    keys = sorted(k for k in keys if k)
    mine = [k for i, k in enumerate(keys) if i % a.of == a.shard]
    print("[index] shard {}/{}: {} of {} stations".format(
        a.shard, a.of, len(mine), len(keys)), flush=True)

    os.makedirs(a.out, exist_ok=True)
    cpath = os.path.join(a.out, "hashcache_%04d.json" % a.shard)
    cache = {}
    if not a.no_cache and os.path.exists(cpath):
        try:
            cache = json.load(open(cpath))
        except Exception:
            cache = {}

    srows, drows = [], []
    t0 = time.time()
    for i, k in enumerate(mine):
        try:
            s, d = station_rows(k, aux, a.no_cache, cache)
        except Exception as e:
            print("[index] {} FAILED {}: {}".format(k, type(e).__name__, e), flush=True)
            raise
        srows.append(s)
        drows.extend(d)
        if (i + 1) % 25 == 0:
            print("[index]  {}/{}  {:.0f}s".format(i + 1, len(mine), time.time() - t0),
                  flush=True)

    pd.DataFrame(srows).to_parquet(
        os.path.join(a.out, "stations_%04d.parquet" % a.shard), index=False)
    pd.DataFrame(drows, columns=DAY_COLS).to_parquet(
        os.path.join(a.out, "days_%04d.parquet" % a.shard), index=False)
    with open(cpath, "w") as f:
        json.dump(cache, f)
    print("[index] shard {} done: {} stations, {} day rows, {:.0f}s".format(
        a.shard, len(srows), len(drows), time.time() - t0), flush=True)
    return 0


def digest_frame(df, skip=()):
    """A content digest that does not depend on parquet's container.

    Hashing the FILE would make the verdict depend on pyarrow's metadata and row-group
    layout; hashing the sorted values answers the question actually being asked -- is the
    index the same index.
    """
    h = hashlib.sha256()
    cols = [c for c in df.columns if c not in skip]
    h.update(("|".join(cols) + "\n").encode())
    for t in df[cols].itertuples(index=False, name=None):
        h.update(("\x1f".join("" if v is None or (isinstance(v, float) and np.isnan(v))
                              else str(v) for v in t) + "\n").encode())
    return h.hexdigest()


def do_reduce(a):
    sp = sorted(glob.glob(os.path.join(a.parts, "stations_*.parquet")))
    dp = sorted(glob.glob(os.path.join(a.parts, "days_*.parquet")))
    if not sp:
        print("[index] no parts in " + a.parts, file=sys.stderr)
        return 1
    st = pd.concat([pd.read_parquet(p) for p in sp], ignore_index=True)
    dy = pd.concat([pd.read_parquet(p) for p in dp], ignore_index=True)

    st = st.sort_values("station", kind="mergesort").reset_index(drop=True)
    dy = dy.sort_values(["station", "channel", "day_index", "campaign", "reason"],
                        kind="mergesort").reset_index(drop=True)

    os.makedirs(a.out, exist_ok=True)
    stp = os.path.join(a.out, "stations.parquet")
    dyp = os.path.join(a.out, "station_days.parquet")
    st.to_parquet(stp, index=False)
    dy.to_parquet(dyp, index=False)

    # THE CORPUS IS WHAT IS ON DISK **AND ON THIS PLANET**. `on_disk` keeps the filesystem
    # statement for anything that has to reason about files (the ship/verify path); `held`
    # is the science corpus and every total below is computed from it.
    on_disk = st[st.present_in_corpus]
    held = st[st.present_in_corpus & ~st.not_earth]
    man = {
        "index_schema": INDEX_SCHEMA,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "n_parts": len(sp),
        "stations_rows": int(len(st)),
        "station_days_rows": int(len(dy)),
        "stations_digest": digest_frame(st, skip=VOLATILE),
        "station_days_digest": digest_frame(dy),
        "stations_file_sha256": sha256_of(stp),
        "station_days_file_sha256": sha256_of(dyp),
        "stations_file_bytes": os.path.getsize(stp),
        "station_days_file_bytes": os.path.getsize(dyp),
        "totals": {
            "products": int(held.shape[0]),
            "excluded_no_admissible_channels":
                int((st.status == "excluded_no_admissible_channels").sum()),
            "failed": int((st.status == "failed").sum()),
            "retired": int(st.retired.sum()),
            "in_fps_manifest": int(st.in_fps_manifest.sum()),
            "channel_days": int(held.channel_days.sum()),
            "days_any": int(held.days_any.sum()),
            "days_Z": int(held.days_Z.sum()),
            "days_3c": int(held.days_3c.sum()),
            "no_vertical": int((held.has_vertical == False).sum()),  # noqa: E712
            # Retired, not deleted: these files are still on disk and still in the atos
            # archive. They are simply not part of the corpus any more.
            "products_on_disk": int(on_disk.shape[0]),
            "not_earth_in_manifest": int(st.not_earth.sum()),
            "not_earth_retired_products": int(on_disk.not_earth.sum()),
            "not_earth_days_Z_excluded": int(on_disk.days_Z[on_disk.not_earth].sum()),
            "not_earth_bytes_on_disk": int(
                on_disk.product_bytes[on_disk.not_earth].clip(lower=0).sum()),
            "not_earth_sites": ";".join(sorted(
                set(st.not_earth_site[st.not_earth]) - {""})),
            "r22_collisions": int(held.r22_collision.sum()),
            "coverage_derived": int(held.coverage_derived.sum()),
            "hardlinked_sources": int(held.hardlinked_sources.sum()),
            "stale_products": int(held.stale.sum()),
            "excluded_channel_days": int(held.excluded_channel_days.sum()),
            "admitted_day_rows": int(dy.admitted.sum()),
            "excluded_day_rows": int((~dy.admitted).sum()),
            "excluded_rows_count_only": int((~dy.day_index_known).sum()),
            "product_bytes": int(held.product_bytes.clip(lower=0).sum()),
            "src_hash_not_ok": int(sum(
                (st["src_%s_sha256_status" % c].fillna("").str.startswith("source changed")
                 | st["src_%s_sha256_status" % c].fillna("").str.contains("failed")).sum()
                for c in CAMPAIGNS)),
        },
    }
    mp = os.path.join(a.out, "index_manifest.json")
    with open(mp, "w") as f:
        json.dump(man, f, indent=2, sort_keys=True)
    print(json.dumps(man, indent=2, sort_keys=True))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("part")
    p.add_argument("--shard", type=int, required=True)
    p.add_argument("--of", type=int, required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--no-cache", action="store_true",
                   help="re-read and re-hash every file; the determinism test uses this so "
                        "pass 2 is a genuine rebuild rather than a cache replay")
    p.set_defaults(func=do_part)
    r = sub.add_parser("reduce")
    r.add_argument("--parts", required=True)
    r.add_argument("--out", required=True)
    r.set_defaults(func=do_reduce)
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
