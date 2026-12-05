#!/usr/bin/env python
"""Does admitting a 1.0 Hz day onto a 0.946 Hz channel overrun into the next day?

A day on a 0.9464285714 Hz grid is 81,771 slots. A resampled day carries 86,400 samples.
86,400 > 81,771, so the write may run 4,629 samples past the day boundary and into the
region the NEXT day will occupy. If so, each day's tail is overwritten by its successor and
~5.4% of every admitted day is lost -- still a large net gain over refusing the day outright,
but it must be known and logged rather than discovered later.

The 0.8% case is the opposite sign: 86,400 samples into an 87,096-slot day UNDER-fills by
696, leaving a trailing gap and no overlap at all.

Synthetic only. Writes a temporary file; touches no campaign data.
"""
import os
import sys
import tempfile
import warnings

warnings.filterwarnings("ignore")
TREE = "/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20"
sys.path.insert(0, os.path.join(TREE, "rover_download"))
sys.path.insert(0, os.path.join(TREE, "production"))

import h5py
import numpy as np
from obspy import UTCDateTime

import build_master_h5 as B
from build_master_h5 import write_channel_day, absolute_index

DAY = 86400
B.RATE_ADMIT_REL_TOL = 0.1


def probe(rate, label):
    slots = int(86400 * rate)
    print("\n%s  stored=%.10f  slots/day=%d  samples/day=%d  delta=%+d"
          % (label, rate, slots, DAY, DAY - slots))
    with tempfile.TemporaryDirectory() as d:
        with h5py.File(os.path.join(d, "t.h5"), "w") as f:
            g = f.create_group("XX.T")
            t0 = UTCDateTime("2005-03-01T00:00:00")
            # day 0 establishes the channel at the off-nominal rate, as the real shard did
            write_channel_day(g, "MHZ", np.full(slots, 1.0, np.float32), rate, t0, "m")
            i0 = absolute_index(t0, rate)
            # days 1 and 2 arrive resampled to 1 Hz
            for k in (1, 2):
                write_channel_day(g, "MHZ", np.full(DAY, float(k + 1), np.float32),
                                  1.0, t0 + k * DAY, "m")
            i1 = absolute_index(t0 + DAY, rate)
            i2 = absolute_index(t0 + 2 * DAY, rate)
            d1 = g["MHZ"][i1:i2]
            over = (i1 + DAY) - i2
            # how much of day 1 survived as its own value (2.0)?
            kept = int(np.count_nonzero(d1 == 2.0))
            print("   day1 region = %d slots; day1 wrote %d samples; overrun = %+d"
                  % (i2 - i1, DAY, over))
            print("   day1 slots still holding day1's value: %d of %d (%.1f%%)"
                  % (kept, i2 - i1, 100.0 * kept / max(i2 - i1, 1)))
            if over > 0:
                print("   -> OVERRUN: day1's last %d samples were overwritten by day2" % over)
            else:
                print("   -> no overlap; %d trailing slots left as gap" % (-over))


probe(0.9464285714285714, "XA.S14 / XA.S16  (53/56, 5.4%)")
probe(1.0080645161290323, "BL.TRMB / YS.PL70 (125/124, 0.8%)")
