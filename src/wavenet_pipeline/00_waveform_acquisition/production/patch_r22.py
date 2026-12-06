#!/usr/bin/env python
"""Port R-22's (band, location) keying into the current orchestrator.

THE DEFECT. `write_channel_day` keys the HDF5 dataset by CHANNEL CODE ALONE, so a station
carrying the same channel at several location codes writes every instrument into the same
dataset at the same absolute day index. Last writer wins, per day, silently, and the
`_coverage` bitmap marks the day present either way. BL.IPNA had four locations whose
sensitivities spanned 524,000x; its shard kept the badly-calibrated loc 01 at ~80,000x
physical amplitude and the other three instruments were lost.

THE FIX is Option 2 from R-22's own entry: `select_lowest_rate_band` already picks ONE
band, so make it pick one (band, location) pair instead. Written and unit-tested
2026-10-15 at brazil_acq/code_r22, never deployed. This ports the CHANGE rather than the
file, because orchestrator.py has moved a long way since (R-27, rate admission).

LOWEST RATE WINS FOR LOCATION EXACTLY AS FOR BAND -- the same objective, the cheapest
usable data. Deliberately NOT most-days, which would select BL.IPNA's loc 01; and not
sensitivity, which would mean judging data quality from metadata, something this function
does not do.

NOT LOSSLESS, and that is a recorded choice. Option 2 discards an instrument rather than
keeping both; Option 1 (key by LOC.CHA) keeps everything at the cost of a schema change
every consumer must follow. Option 2 was chosen for Brazil where one location was badly
calibrated. A deliberate recorded choice beats a silent overwrite either way.

    python3 patch_r22.py <tree>
"""
import ast
import os
import sys

OLD = '''    by_band = {}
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
    return st.__class__(traces=by_band[best])'''

NEW = '''    # R-22: group by (BAND, LOCATION), not band alone. write_channel_day keys the HDF5
    # dataset by channel code only, so two location codes carrying the same channel write
    # into one dataset at the same absolute day index and the last one silently wins.
    # BL.IPNA had four locations spanning 524,000x in sensitivity; its shard held the
    # badly-calibrated one at ~80,000x physical amplitude and three instruments were lost.
    by_group = {}
    for tr in cand:
        by_group.setdefault((tr.stats.channel[:2], tr.stats.location), []).append(tr)
    if len(by_group) <= 1:
        return st.__class__(traces=cand)

    def rate(g):
        return max(t.stats.sampling_rate for t in by_group[g])

    def ncomp(g):
        return len({t.stats.channel[2:] for t in by_group[g]})

    # Lowest rate wins for location exactly as for band -- the same objective, the cheapest
    # usable data. Deliberately NOT most-days: that would pick BL.IPNA's loc 01, the one
    # instrument there whose calibration is wrong. Choosing on sensitivity would mean
    # judging data quality from metadata, which this function does not do.
    full = [g for g in by_group if ncomp(g) >= 3]
    pool = full if full else list(by_group)
    best = min(pool, key=lambda g: (rate(g), g))
    return st.__class__(traces=by_group[best])'''


def main():
    tree = sys.argv[1]
    p = os.path.join(tree, "production", "orchestrator.py")
    s = open(p).read()
    if "by_group" in s:
        print("already patched")
        return 1
    if OLD not in s:
        print("REFUSING: the pre-R22 block was not found verbatim. orchestrator.py has "
              "diverged; port the change by hand rather than risk a partial apply.")
        return 1
    s = s.replace(OLD, NEW, 1)
    ast.parse(s)
    open(p, "w").write(s)
    print("patched", p)
    print("  groups by (band, location):", "tr.stats.location)" in s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
