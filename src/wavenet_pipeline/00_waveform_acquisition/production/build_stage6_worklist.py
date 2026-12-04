#!/usr/bin/env python
"""Build the Stage 6 work list: one line per station, ASCENDING total source bytes.

Ascending cost, not raw file count. Measured on this project's packaging campaigns:
shortest-processing-time ordering clears the queue's backlog far sooner and makes the
completion rate meaningful early, because the first completions are not all giants. It
also means a wall-clock estimate can be projected from the first few percent instead of
being guessed up front.

Each line: <station> <campaign:path>[,<campaign:path>...]
"""
import glob
import os
import sys

CAMPAIGNS = [
    ("v1", "/scratch/tolugboj_lab/wavenet_ncf_production/packaged_h5"),
    ("v2", "/scratch/tolugboj_lab/wavenet_ncf_production_v2/packaged_h5"),
]

out = sys.argv[1]
stations = {}
for camp, root in CAMPAIGNS:
    if not os.path.isdir(root):
        continue
    for p in glob.glob(os.path.join(root, "*.h5")):
        if "_quarantine" in p:
            continue
        key = os.path.basename(p)[:-3]
        try:
            b = os.path.getsize(p)
        except OSError:
            continue
        stations.setdefault(key, []).append((camp, p, b))

rows = []
for key, srcs in stations.items():
    total = sum(b for _, _, b in srcs)
    rows.append((total, key, ",".join("{}:{}".format(c, p) for c, p, _ in sorted(srcs))))
rows.sort()

with open(out, "w") as f:
    for _, key, spec in rows:
        f.write("{} {}\n".format(key, spec))

tot = sum(r[0] for r in rows)
print("stations          : {:,}".format(len(rows)))
print("total source bytes: {:,.1f} GB".format(tot / 2 ** 30))
print("in both campaigns : {:,}".format(sum(1 for _, k, s in rows if "," in s)))
print("smallest / largest: {:,.1f} MB / {:,.1f} GB".format(
    rows[0][0] / 2 ** 20, rows[-1][0] / 2 ** 30))
print("wrote " + out)
