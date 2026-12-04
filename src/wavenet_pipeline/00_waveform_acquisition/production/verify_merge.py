#!/usr/bin/env python
"""Verify a consolidated shard against the sources it claims to be made from.

Written as an INDEPENDENT check: it re-derives the expected union from the contribution
files rather than trusting anything the merge recorded. A verifier that reads the merge's
own bookkeeping would agree with the merge by construction.

Four gates, and the last one is the one that matters:

  1. every source day appears in the product            (nothing LOST)
  2. every product day exists in some source            (nothing INVENTED)
  3. each product day's recorded origin really holds it (provenance is true, not decorative)
  4. sample data for N randomly chosen days is BYTE-IDENTICAL to the origin it names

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


def cov(g, ch, L):
    v = np.zeros(L, dtype=bool)
    if "_coverage" in g and ch in g["_coverage"]:
        a = g["_coverage"][ch][:].astype(bool)
        v[:a.size] = a
    return v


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
            for camp, h in srcs.items():
                gi = h[list(h.keys())[0]]
                if ch not in gi:
                    continue
                c = cov(gi, ch, L)
                per_src[camp] = c
                union |= c

            lost = int((union & ~prod).sum())
            invented = int((prod & ~union).sum())
            if lost:
                fails.append("{}: {} source day(s) LOST".format(ch, lost))
            if invented:
                fails.append("{}: {} product day(s) INVENTED".format(ch, invented))
            checks += int(union.sum())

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
