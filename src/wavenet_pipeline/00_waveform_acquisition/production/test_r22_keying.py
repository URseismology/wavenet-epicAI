#!/usr/bin/env python
"""Unit test for R-22's (band, location) keying in select_lowest_rate_band.

The defect being guarded: `write_channel_day` keys the HDF5 dataset by channel code alone,
so if this function returns traces from TWO location codes carrying the same channel, both
are written into one dataset at the same absolute day index and the last silently wins.
BL.IPNA lost three instruments that way across a 524,000x sensitivity spread.

So the assertion that matters is not "a location was chosen" but **the returned stream
contains at most one location per channel code**. That is the property write_channel_day
actually needs, and it is checked directly rather than inferred from which group won.

Synthetic streams only -- no raw, no network, runs in seconds.

    test_r22_keying.py [<tree>]
"""
import os
import sys

TREE = sys.argv[1] if len(sys.argv) > 1 else \
    "/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261205_6a"
sys.path.insert(0, os.path.join(TREE, "production"))
sys.path.insert(0, os.path.join(TREE, "rover_download"))

import re

import numpy as np
from obspy import Stream, Trace, UTCDateTime

# orchestrator.py executes at import (it is a script: it reads sys.argv and required env
# at module level), so the function is EXTRACTED and exec'd in an isolated namespace
# instead. That also guarantees the test exercises the deployed text rather than a copy
# that could drift from it.
_src = open(os.path.join(TREE, "production", "orchestrator.py")).read()
_m = re.search(r"def select_lowest_rate_band.*?(?=\n(?:def |class |@))", _src, re.S)
assert _m, "select_lowest_rate_band not found in orchestrator.py"
_ns = {}
exec(_m.group(0), _ns)
select_lowest_rate_band = _ns["select_lowest_rate_band"]

T0 = UTCDateTime("2010-01-01T00:00:00")
fails = []


def tr(chan, loc, rate):
    t = Trace(data=np.ones(100, dtype=np.float32))
    t.stats.channel = chan
    t.stats.location = loc
    t.stats.sampling_rate = rate
    t.stats.network, t.stats.station, t.stats.starttime = "XX", "TEST", T0
    return t


def check(label, traces, expect_locs_per_chan=1, expect_kept=None):
    out = select_lowest_rate_band(Stream(traces=traces))
    per_chan = {}
    for t in out:
        per_chan.setdefault(t.stats.channel, set()).add(t.stats.location)
    worst = max((len(v) for v in per_chan.values()), default=0)
    ok = worst <= expect_locs_per_chan
    got = sorted({(t.stats.channel, t.stats.location) for t in out})
    if expect_kept is not None and sorted(expect_kept) != got:
        ok = False
    print("  {:<48} -> {} {}".format(
        label, got if len(got) <= 4 else "{} traces".format(len(out)),
        "OK" if ok else "*** WRONG (a channel kept {} locations) ***".format(worst)))
    if not ok:
        fails.append(label)


print("R-22 (band, location) keying, against", TREE)
print()

# The defect itself: one band, two locations. Pre-fix this returned BOTH and they
# collided in the shard.
check("BHZ at loc 00 and loc 10, same rate",
      [tr("BHZ", "00", 20.0), tr("BHN", "00", 20.0), tr("BHE", "00", 20.0),
       tr("BHZ", "10", 20.0), tr("BHN", "10", 20.0), tr("BHE", "10", 20.0)])

# BL.IPNA's shape: four locations, different rates. Lowest rate must win.
check("four locations at 10/50/100/200 Hz -> lowest",
      [tr(c, l, r) for l, r in (("01", 100.0), ("02", 200.0),
                                ("10", 10.0), ("50", 50.0))
       for c in ("SHZ", "SHN", "SHE")],
      expect_kept=[("SHE", "10"), ("SHN", "10"), ("SHZ", "10")])

# Band selection must still work, and must not be broken by the new key.
check("LH beats BH across locations",
      [tr("BHZ", "00", 20.0), tr("BHN", "00", 20.0), tr("BHE", "00", 20.0),
       tr("LHZ", "10", 1.0), tr("LHN", "10", 1.0), tr("LHE", "10", 1.0)],
      expect_kept=[("LHE", "10"), ("LHN", "10"), ("LHZ", "10")])

# A 3-component group must beat a 1-component group even if the latter is cheaper.
check("3-component BH beats 1-component LH",
      [tr("LHZ", "00", 1.0),
       tr("BHZ", "10", 20.0), tr("BHN", "10", 20.0), tr("BHE", "10", 20.0)],
      expect_kept=[("BHE", "10"), ("BHN", "10"), ("BHZ", "10")])

# Single location: unchanged behaviour, nothing dropped.
check("single location passes through untouched",
      [tr("BHZ", "", 20.0), tr("BHN", "", 20.0), tr("BHE", "", 20.0)],
      expect_kept=[("BHE", ""), ("BHN", ""), ("BHZ", "")])

# The non-seismic guards must survive the change.
check("VM mass-position still excluded",
      [tr("VMZ", "00", 0.1), tr("VM1", "00", 0.1), tr("VM2", "00", 0.1),
       tr("LHZ", "00", 1.0), tr("LHN", "00", 1.0), tr("LHE", "00", 1.0)],
      expect_kept=[("LHE", "00"), ("LHN", "00"), ("LHZ", "00")])

print()
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CORRECT: at most one location per channel survives, lowest rate wins for")
print("location as for band, and the band/component/non-seismic guards are intact.")
