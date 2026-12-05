#!/usr/bin/env python
"""Verify a consolidated shard against the sources it claims to be made from.

Written as an INDEPENDENT check: it re-derives the expected union from the contribution
files rather than trusting anything the merge recorded. A verifier that reads the merge's
own bookkeeping would agree with the merge by construction.

Five gates, and the last two are the ones that matter:

  1. every source day the source CAN DELIVER appears in the product   (nothing LOST)
  2. every product day exists in some source                          (nothing INVENTED)
  3. each product day's recorded origin really holds it (provenance is true, not decorative)
  4. sample data for N randomly chosen days is BYTE-IDENTICAL to the origin it names
  5. every day the product does NOT hold is recorded in `_exclusions` WITH A REASON,
     and a sample of those reasons is confirmed against the source itself

WHAT GATE 1 MEANS BY "CAN DELIVER", AND WHY IT IS NOT A WEAKENING. A `_coverage` bit is a
CLAIM, not data. Two kinds of claim cannot be honoured: a day whose samples lie beyond the
end of the channel array (D-1 -- PS.TGY asserted 31 BHZ days the file did not contain),
and a day whose compressed block will not inflate (D-2). Counting those as LOST made this
verifier stricter than physical reality: it failed the merge for correctly refusing to
fabricate data. That was the fifth validator on this project to be stricter than the thing
it validates (§14), and the previous four each produced a false finding that cost time.

So gate 1 now intersects each source's claim with what that source physically holds, which
this file derives ITSELF from the channel array length -- it does not read the merge's
opinion. The strictness removed from gate 1 is more than repaid by gate 5, which is new:
a day missing from the product must be EXPLAINED, and the explanation is then checked
against the source rather than believed. Silently dropping a readable day still fails.

VOIDS ON AN EMPTY COMPARISON. A bit-exactness checker on this project once reported
BIT-IDENTICAL having compared zero channel-days (§14). If there is nothing to compare,
this says VOID, never PASS.
"""
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np

N_SAMPLE_DAYS = int(os.environ.get("VERIFY_SAMPLE_DAYS", "8"))
# How many recorded exclusions to re-check against the source. Each one costs a day-sized
# read, so this is a sample, not a sweep -- enough to catch a merge that excuses itself.
N_PROBE_EXCL = int(os.environ.get("VERIFY_PROBE_EXCLUSIONS", "6"))
DAY = 86400


def cov(g, ch, L):
    v = np.zeros(L, dtype=bool)
    if "_coverage" in g and ch in g["_coverage"]:
        a = g["_coverage"][ch][:].astype(bool)
        n = min(a.size, L)
        v[:n] = a[:n]
    return v


def deliverable(g, ch, L):
    """The days this source both claims AND physically holds.

    Derived here from the channel array length, independently of anything the merge
    recorded. The ceiling is deliberate: a final day with fewer than 86,400 samples is
    truncated real data, not an absent day, and flooring would discard it across most of
    the corpus (D-1's near miss).
    """
    c = cov(g, ch, L)
    if ch in g:
        avail = -(-int(g[ch].shape[0]) // DAY)
        if avail < L:
            c[avail:] = False
    return c


def main():
    prod_path, contrib_dir = sys.argv[1], sys.argv[2]
    rng = np.random.default_rng(0)
    fails, checks = [], 0

    with h5py.File(prod_path, "r", locking=False) as fp:
        gname = [k for k in fp.keys() if not k.startswith("_")][0]
        gp = fp[gname]
        contributions = json.loads(bytes(fp["_contributions"][()]).decode())
        order = json.loads(bytes(fp["_order"][()]).decode())
        key = gname
        excl = json.loads(bytes(fp["_exclusions"][()]).decode()) \
            if "_exclusions" in fp else []
        # Day indices the product says it deliberately does not hold, per channel.
        # Counts alone cannot answer "was THIS day dropped on purpose", which is why the
        # merge records indices.
        excused = {}
        for e in excl:
            if e.get("day_index"):
                excused.setdefault(e["channel"], set()).update(e["day_index"])

        srcs = {}
        for c in contributions:
            p = os.path.join(contrib_dir, "{}__{}.h5".format(c["campaign"], key))
            if not os.path.exists(p):
                fails.append("contribution missing on disk: " + p)
                continue
            srcs[c["campaign"]] = h5py.File(p, "r", locking=False)
        if not srcs:
            print("VOID: no contributions available to compare against")
            return 2

        channels = [c for c in gp if not c.startswith("_")]
        if not channels:
            print("VOID: product has no channels")
            return 2

        for ch in channels:
            L = gp["_coverage"][ch].shape[0]
            prod = cov(gp, ch, L)
            union = np.zeros(L, dtype=bool)
            per_src = {}
            claimed = np.zeros(L, dtype=bool)
            for camp, h in srcs.items():
                gi = h[list(h.keys())[0]]
                if ch not in gi:
                    continue
                c = deliverable(gi, ch, L)
                per_src[camp] = c
                union |= c
                claimed |= cov(gi, ch, L)

            missing = union & ~prod
            invented = int((prod & ~union).sum())
            if invented:
                fails.append("{}: {} product day(s) INVENTED".format(ch, invented))
            checks += int(union.sum())

            # gate 5: anything absent must be excused, and the excuse must be true
            if missing.any():
                mdays = np.flatnonzero(missing)
                ex = excused.get(ch, set())
                silent = [int(d) for d in mdays if int(d) not in ex]
                if silent:
                    fails.append("{}: {} day(s) LOST with no exclusion recorded "
                                 "(first: {})".format(ch, len(silent), silent[:5]))
                probe = [int(d) for d in mdays if int(d) in ex][:N_PROBE_EXCL]
                for d in probe:
                    for camp, c in per_src.items():
                        if not c[d]:
                            continue
                        gi = srcs[camp][list(srcs[camp].keys())[0]]
                        lo = d * DAY
                        hi = min(lo + DAY, gi[ch].shape[0])
                        if hi <= lo:
                            continue
                        try:
                            gi[ch][lo:hi]
                        except Exception:
                            continue        # genuinely unreadable; the excuse holds
                        fails.append(
                            "{}: day {} excluded as unavailable but reads cleanly "
                            "from {}".format(ch, d, camp))
            # A claim beyond the end of the array is not a loss, but it must be recorded.
            unholdable = claimed & ~union
            if unholdable.any():
                u = [int(d) for d in np.flatnonzero(unholdable)]
                un = [d for d in u if d not in excused.get(ch, set())]
                if un:
                    fails.append("{}: {} out-of-bounds coverage day(s) not recorded as "
                                 "exclusions (first: {})".format(ch, len(un), un[:5]))

            # gate 3+4: origin is true, and the bytes match the origin it names
            origin = gp["_day_source"][ch][:]
            days = np.flatnonzero(prod)
            if days.size == 0:
                continue
            pick = rng.choice(days, size=min(N_SAMPLE_DAYS, days.size), replace=False)
            for d in pick:
                oi = int(origin[d])
                if oi == 0 or oi > len(order):
                    fails.append("{}: day {} has no recorded origin".format(ch, d))
                    continue
                camp = order[oi - 1]
                if camp not in per_src or not per_src[camp][d]:
                    fails.append("{}: day {} claims origin {} which does not hold it"
                                 .format(ch, d, camp))
                    continue
                gi = srcs[camp][list(srcs[camp].keys())[0]]
                lo, hi = int(d) * 86400, (int(d) + 1) * 86400
                a = gp[ch][lo:min(hi, gp[ch].shape[0])]
                b = gi[ch][lo:min(hi, gi[ch].shape[0])]
                n = min(a.size, b.size)
                if n == 0:
                    fails.append("{}: day {} compared ZERO samples".format(ch, d))
                elif not np.array_equal(a[:n], b[:n]):
                    fails.append("{}: day {} differs from its origin {}".format(ch, d, camp))

        for h in srcs.values():
            h.close()

    if checks == 0:
        print("VOID: compared zero channel-days")
        return 2
    if fails:
        print("FAIL ({} channel-days compared)".format(checks))
        for f in fails[:20]:
            print("   " + f)
        return 1
    print("PASS: {} channel-days reconciled, no day lost or invented, "
          "provenance verified on sampled days".format(checks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
