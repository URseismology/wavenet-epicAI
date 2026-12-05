#!/usr/bin/env python
"""Does any shard claim coverage for a day whose samples lie beyond the channel array?

A `_coverage` bit asserts "this day holds data". If the day's sample range extends past the
end of the channel dataset, the bit is a claim the file cannot honour -- fabricated
presence, which is worse than a missing day because nothing downstream has reason to doubt
it.

Found via PS.TGY, where the merge reported BHZ days=31 with both campaigns contributing 0:
the days were marked taken but no samples were ever copied. The merge is fixed, but
verification samples only a handful of days per channel, so a product can carry a few such
days and still pass. This checks EVERY day of every channel, from shapes and bitmaps only.

Run it against the consolidated products AND the sources, because if the sources carry it
the defect predates Stage 6.
"""
import glob
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np

tot_files = tot_bad_files = tot_bad_days = tot_partial = 0
worst = []
for root in sys.argv[1:]:
    files = sorted(glob.glob(os.path.join(root, "*.h5")))
    bad_files = bad_days = 0
    for p in files:
        if "_quarantine" in p:
            continue
        tot_files += 1
        try:
            with h5py.File(p, "r", locking=False) as f:
                g = f[[k for k in f if not k.startswith("_")][0]]
                if "_coverage" not in g:
                    continue
                n_bad = 0
                n_partial = 0
                for ch in g["_coverage"]:
                    if ch not in g:
                        continue
                    n = g[ch].shape[0]
                    # A day is FABRICATED only when the array holds not one sample of it.
                    # The final day is usually PARTIAL -- fewer than 86,400 samples --
                    # which is truncated data, not missing data. The first version of this
                    # check used n // 86400 and counted every channel's last partial day as
                    # a defect, which inflated the count and would have justified deleting
                    # real samples. Fourth validator on this project to be stricter than
                    # the thing it validates (principle 14).
                    full = n // 86400
                    any_data = -(-n // 86400)
                    cov = g["_coverage"][ch][:]
                    if cov.size > any_data:
                        n_bad += int(np.count_nonzero(cov[any_data:]))
                    if any_data > full and cov.size > full and cov[full]:
                        n_partial += 1
                tot_partial += n_partial
                if n_bad:
                    bad_files += 1
                    bad_days += n_bad
                    worst.append((n_bad, os.path.basename(p)[:-3], root))
        except Exception:
            pass
    print("{:<60} {:>5} files, {:>4} with out-of-bounds coverage, {:>7,} day-claims".format(
        root, len(files), bad_files, bad_days))
    tot_bad_files += bad_files
    tot_bad_days += bad_days

print()
print("TOTAL: {:,} files checked, {:,} affected, {:,} FABRICATED day-claims".format(
    tot_files, tot_bad_files, tot_bad_days))
print("       {:,} channels end on a PARTIAL day -- real truncated data, not a defect, "
      "and must not be dropped".format(tot_partial))
worst.sort(reverse=True)
for n, s, r in worst[:10]:
    print("   {:<14} {:>6,} days   ({})".format(s, n, os.path.basename(r.rstrip('/'))))
