#!/usr/bin/env python
"""Functional test of the R-27 fix against the DEPLOYED pinned tree.

Not a unit test of canonical_sampling_rate -- that was verified separately. This exercises
the real `write_channel_day` path on a real HDF5 file, through the real import chain, in
the real conda env, because the fix has to survive the environment and not just the file
(PIPELINE_PRINCIPLES 9).

The case reproduced is exactly II.KAPI's: a channel whose STORED attribute carries a
pre-fix jittered rate, then a later day arriving canonicalised to 1.0. Before the fix that
delta (1.335e-6) exceeded the 1e-6 absolute tolerance and the day was refused, every run,
for ever. It must now be accepted -- while a genuinely different rate must still refuse.
"""
import os
import sys
import tempfile
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, "/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/rover_download")
sys.path.insert(0, "/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production")

import h5py
import numpy as np
from obspy import UTCDateTime

from build_master_h5 import write_channel_day, canonical_sampling_rate

LEGACY = 0.999998664855957          # what II.KAPI's shard actually stores
DAY = 86400
fails = []


def attempt(grp, ch, rate, day_offset):
    t = UTCDateTime("2000-01-01T00:00:00") + day_offset * DAY
    data = np.ones(DAY, dtype=np.float32)
    return write_channel_day(grp, ch, data, rate, t, "m")


def case(name, stored, incoming, expect_written):
    with tempfile.TemporaryDirectory() as d:
        with h5py.File(os.path.join(d, "t.h5"), "w") as f:
            g = f.create_group("XX.TEST")
            s1 = attempt(g, "BHZ", stored, 0)
            s2 = attempt(g, "BHZ", incoming, 1)
    written = not s2.startswith("REFUSED")
    ok = written == expect_written
    print("  {:<46} stored={:<20} new={:<10} -> {:<9} {}".format(
        name, stored, incoming, "written" if written else "REFUSED",
        "OK" if ok else "*** WRONG ***"))
    if not ok:
        fails.append((name, s2))
    if not s1.startswith("written"):
        fails.append((name + " (first write)", s1))


print("canonical_sampling_rate imported from:", canonical_sampling_rate.__module__)
print("  canonical(%r) = %r" % (LEGACY, canonical_sampling_rate(LEGACY)))
print()
print("R-27 functional test against the deployed pinned tree:")
# The defect itself: a legacy stored rate vs a canonicalised arrival.
case("II.KAPI case: legacy stored vs canonical 1.0", LEGACY, 1.0, True)
case("the reverse direction", 1.0, LEGACY, True)
case("other observed jitter (1.000003)", 1.0, 1.000003, True)
case("other observed jitter (0.999995)", 1.0, 0.999995, True)
# Must STILL refuse: these are real rate changes, not jitter.
case("genuine change 0.946429 vs 1.0", 0.946429, 1.0, False)
case("genuine change 1.008065 vs 1.0", 1.008065, 1.0, False)
case("genuine change 1.0 vs 2.0", 1.0, 2.0, False)
case("genuine change 20.0 vs 40.0", 20.0, 40.0, False)
case("genuine change 1.0 vs 1.001", 1.0, 1.001, False)

print()
if fails:
    print("FAILED {} case(s):".format(len(fails)))
    for n, s in fails:
        print("   {}: {}".format(n, s))
    sys.exit(1)
print("ALL CASES CORRECT: jitter accepted, genuine rate changes still refused.")
