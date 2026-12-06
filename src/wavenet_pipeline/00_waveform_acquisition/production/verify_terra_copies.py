#!/usr/bin/env python
"""Confirm, ON TERRAVIBRANIUM'S FILESYSTEM, that each purge candidate really has a copy
here -- before anything is deleted from BlueHive scratch.

WHY NOT TRUST THE REGISTRY. The merged registry is a CSV snapshot and says these stations
have a non-scratch copy. That is a LABEL. Rule 7 says verify the artifact, and the cost of
being wrong here is not a wrong number, it is raw SEED that no longer exists anywhere --
R-29's 241 blocked stations are the bill for the last time raw went missing without anyone
noticing. So this opens the directory, counts the files, and sums the bytes.

A station passes only if it has a directory here holding at least MIN_FILES files and
MIN_BYTES bytes. Anything else is reported and must NOT be purged, whatever the CSV says.

Read-only. Deletes nothing, anywhere.
"""
import os
import sys

# Flat roots: <root>/<NET_STA> or <root>/<NET.STA>
ROOTS = [
    "/RAID6/lab_archive/wavenet_ncf_raw_seed/v2",
    "/RAID6/lab_archive/wavenet_ncf_raw_seed/v1",
    "/RAID6/lab_archive/brazil_acq/scratch_work",
]
# Nested roots: <root>/<NET>/<NET>-<STA>. Omitting this tree made the first run of this
# check report 39 false MISSINGs -- a checker stricter than reality, which is rule 14's
# failure mode inside the very check that guards an irreversible delete.
NESTED_ROOTS = [
    "/RAID6/lab_archive/PrjXX_SAmericaNoise/2_Data/2_RoverDB",
]
MIN_FILES = 1
MIN_BYTES = 1 << 20          # 1 MiB: a directory holding less is not a usable copy


def measure(d):
    n = b = 0
    for root, _dirs, files in os.walk(d):
        for f in files:
            try:
                b += os.path.getsize(os.path.join(root, f))
                n += 1
            except OSError:
                pass
    return n, b


def main():
    stations = [l.strip() for l in open(sys.argv[1]) if l.strip()]
    out = sys.argv[2] if len(sys.argv) > 2 else None
    ok, bad, rows = 0, [], []
    for s in stations:
        under = s.replace(".", "_", 1)
        found = None
        net = s.split(".", 1)[0]
        sta = s.split(".", 1)[1] if "." in s else s
        for r in NESTED_ROOTS:
            for cand in (os.path.join(r, net, "{}-{}".format(net, sta)),
                         os.path.join(r, net, under)):
                if os.path.isdir(cand):
                    n, b = measure(cand)
                    if n >= MIN_FILES and b >= MIN_BYTES:
                        found = (cand, n, b)
                        break
            if found:
                break
        if found:
            ok += 1
            rows.append("{},OK,{},{},{}".format(s, found[0], found[1], found[2]))
            continue
        for r in ROOTS:
            for cand in (os.path.join(r, under), os.path.join(r, s)):
                if os.path.isdir(cand):
                    n, b = measure(cand)
                    if n >= MIN_FILES and b >= MIN_BYTES:
                        found = (cand, n, b)
                        break
            if found:
                break
        if found:
            ok += 1
            rows.append("{},OK,{},{},{}".format(s, found[0], found[1], found[2]))
        else:
            bad.append(s)
            rows.append("{},MISSING,,0,0".format(s))

    print("[verify] candidates           {:>5}".format(len(stations)))
    print("[verify] copy CONFIRMED here  {:>5}".format(ok))
    print("[verify] NO usable copy here  {:>5}   <- DO NOT PURGE THESE".format(len(bad)))
    if bad:
        print("[verify] first 15:", ", ".join(bad[:15]))
    if out:
        with open(out, "w") as f:
            f.write("station,status,path,n_files,bytes\n")
            f.write("\n".join(rows) + "\n")
        print("[verify] wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
