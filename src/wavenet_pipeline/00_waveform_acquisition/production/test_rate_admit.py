#!/usr/bin/env python
"""Verify rate-jitter admission against the real write_channel_day, both directions.

The thing that must hold: an admitted day lands on the CHANNEL'S OWN grid, not the
arriving one. If it were indexed with the arriving rate, a 5.4% disagreement would place
the day's samples up to ~1.3 h away from where the rest of the channel sits -- a silently
wrong time base, which is the single failure mode this project has paid for most often.
So the test asserts the resulting index, not merely that the write was not refused.
"""
import os
import sys
import tempfile
import warnings

warnings.filterwarnings("ignore")
TREE = sys.argv[1] if len(sys.argv) > 1 else \
    "/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261205_6a"
sys.path.insert(0, os.path.join(TREE, "rover_download"))
sys.path.insert(0, os.path.join(TREE, "production"))

import h5py
import numpy as np
from obspy import UTCDateTime

import build_master_h5 as B
from build_master_h5 import write_channel_day, absolute_index

DAY = 86400
fails = []


def run(stored, arriving, tol, expect_written, label):
    B.RATE_ADMIT_REL_TOL = tol
    B.drain_rate_admissions()
    with tempfile.TemporaryDirectory() as d:
        with h5py.File(os.path.join(d, "t.h5"), "w") as f:
            g = f.create_group("XX.TEST")
            t0 = UTCDateTime("2005-01-01T00:00:00")
            s1 = write_channel_day(g, "MHZ", np.ones(DAY, np.float32), stored, t0, "m")
            t1 = t0 + DAY
            s2 = write_channel_day(g, "MHZ", np.ones(DAY, np.float32), arriving, t1, "m")
            written = not s2.startswith("REFUSED")
            ok = written == expect_written
            detail = ""
            if written and stored != arriving:
                # the decisive assertion: indexed on the channel's grid
                want = absolute_index(t1, stored)
                got = int(s2.split("index ")[1].rstrip(")").replace(",", "")) \
                    if "index" in s2 else -1
                on_grid = (got == want)
                adm = B.drain_rate_admissions()
                detail = " idx={} want={} on_grid={} logged={}".format(
                    got, want, on_grid, len(adm))
                if not on_grid:
                    ok = False
                if not adm:
                    ok = False
                    detail += " NOT LOGGED"
            print("  {:<44} {:<9} {}{}".format(
                label, "written" if written else "REFUSED",
                "OK" if ok else "*** WRONG ***", detail))
            if not ok:
                fails.append(label)


print("rate-jitter admission, against", TREE)
print()
print("tol=0.0 (default) -- nothing changes:")
run(0.9464285714285714, 1.0, 0.0, False, "53/56 vs 1.0, strict")
run(1.0080645161290323, 1.0, 0.0, False, "125/124 vs 1.0, strict")
print()
print("tol=0.1 -- admit the SEED rate-factor artifacts:")
run(0.9464285714285714, 1.0, 0.1, True, "53/56 vs 1.0  (XA.S14/S16)")
run(1.0080645161290323, 1.0, 0.1, True, "125/124 vs 1.0 (BL.TRMB/YS.PL70)")
run(1.0, 0.9464285714285714, 0.1, True, "reverse direction")
print()
print("tol=0.1 -- a real band difference must STILL refuse:")
run(1.0, 0.01, 0.1, False, "1.0 vs 0.01   (GE.PSZ)")
run(1.0, 2.0, 0.1, False, "1.0 vs 2.0")
run(20.0, 40.0, 0.1, False, "20.0 vs 40.0")
print()
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CORRECT: artifacts admitted ON THE CHANNEL'S OWN GRID and logged;")
print("real band differences still refused; default tolerance changes nothing.")
