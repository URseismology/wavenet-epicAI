#!/usr/bin/env python3
"""Stage 11 -- emit the `sbatch` line for one NW arm, with --mem DERIVED, not guessed.

WHY A LAUNCHER AND NOT A NUMBER IN THE SLURM FILE. The memory a task needs is a function of
three things that all change between arms and between chunks:

    accumulator   pairs_touched(chunk) x (m/2+1) x 16 B      complex128
    transforms    max_sta_day(chunk)  x nwin x K x (m/2+1) x 16 B
    autospec      max_sta_day(chunk)  x nwin x (m/2+1) x 16 B      (cached per station)

K ~ 2*NW, so the NW = 40 arm holds ELEVEN TIMES the per-station transform that the NW = 3.5
arm does -- 43.5 GB against 3.8 GB on the densest day. A single `--mem` across the three arms
is therefore either an OOM on one of them or a 4x over-request on the others, and an OOM here
loses a whole chunk's correlation. Deriving it means the sizing is re-checked whenever the
chunking, the grid or the arm changes, which a constant in a header is not.

The chunk shape comes from the index, not from a remembered table:
`stage11_probe.py` writes `chunk_shape.csv` (chunk, job_rows, days, pairs_touched,
max_sta_day, pair_days) and this reads it.

    stage11_launch.py --arm 3.5 --shape chunk_shape.csv            # print the sbatch lines
    stage11_launch.py --arm 3.5 --shape chunk_shape.csv --submit   # and run them

`--probe` emits one task on the chunk named by `--chunk`, truncated to `--max-days`.
"""
import argparse
import csv
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# The three arms Stage 11 runs, and WHY these three. Re-derived 2026-12-21 from the rule in
# the Stage 11 entry block -- "take the largest arm within min(3*NW_high, NW_lag)" -- and it
# reproduces the entry block's own ratio spans to two decimals, which is the check that the
# rule and the numbers are the same statement:
#
#     NW_high(r) = n * c_min / (4 r),  n = 43,201, c_min = 3.20 km/s over the FULL passband
#     NW_lag(r)  = n * U / (2 r) = (2 U / c_min) * NW_high ~ 2.36 * NW_high
#
#     arm        ratio NW/NW_high over its band        band from the ratio span
#     NW = 40.0  0.96 (829 km)  -> 2.31 (1,996 km)     entry block: "r < 2,500"
#     NW = 11.0  0.95 (2,985)   -> 2.23 (7,007)        entry block: "2,500-9,000"
#     NW =  3.5  0.96 (9,480)   -> 2.02 (19,989 = max) entry block: "r > 9,000"
#
# EVERY ARM RUNS THE FULL CORPUS. The bands above are the rationale for the three VALUES, not
# a restriction on which pairs each arm sees: the PI asked for Stage 11 "as a sweep", and
# coherence is the product with every dispersion method a post-process on it, so which arm a
# given pair is read from is a downstream, revisable choice. Restricting each arm to its own
# band would be cheaper and would foreclose exactly that choice.
ARMS = {
    "3.5":  dict(nw=3.5,  band="r > 9,000 km",      ratio="0.96-2.02x NW_high"),
    "11.0": dict(nw=11.0, band="r 2,500-9,000 km",  ratio="0.95-2.23x NW_high"),
    "40.0": dict(nw=40.0, band="r < 2,500 km",      ratio="0.96-2.31x NW_high"),
}

N_DEFAULT = 43201          # 12 h. R-31: 24 h needs 86,401 samples and a day holds 86,400.
PAD_DEFAULT = "composite-linear"
GB = 1e9


def pad_grid(n, mode):
    """Mirrors stage8_engine.pad_grid. Duplicated deliberately: the launcher must size a job
    WITHOUT importing the engine, which pins FFT thread counts at import time."""
    if mode == "none":
        return n
    target = 2 * n if mode.endswith("linear") else n
    if mode.startswith("pow2"):
        return 1 << int(math.ceil(math.log2(target)))
    k = target
    while True:
        f, d, mm = [], 2, k
        while d * d <= mm:
            while mm % d == 0:
                f.append(d)
                mm //= d
            d += 1
        if mm > 1:
            f.append(mm)
        if max(f) <= 7:
            return k
        k += 1


def windows_per_day(n, spd=86400):
    """`build_windows_day`'s window count, without importing the engine."""
    win = n - 1
    step = win // 2
    nwin = max((spd // win) * 2 - 1, 1)
    if step * (nwin - 1) + 1 + win < spd:
        nwin += 1
    return nwin


def n_tapers(nw):
    """An UPPER BOUND on FastMultitaper's K, which is what a memory request needs.

    The textbook Slepian count is `2*NW - 1`, and this code used it until the probe ran.
    MEASURED on 2026-12-21 (the engine prints K, so this is read from the artifact):

        NW       3.5    11.0    21.601    40.0
        2*NW-1     6      21      42.2      79
        K actual   2      16        36      72

    FastMultitaper keeps only tapers whose concentration exceeds `CUTOFF = 1 - 1e-5`, so K
    falls short of `2*NW - 1`, and the shortfall is proportionally LARGEST at small NW --
    the NW = 3.5 arm gets **two tapers**. That is a real property of the arm (it is the
    arm for 54% of the corpus, every path beyond 9,000 km) and it belongs in the record,
    not just in a sizing formula.

    `ceil(2*NW)` is used here because a `--mem` must bound K, never estimate it."""
    return max(int(math.ceil(2.0 * nw)), 1)


def mem_gb(pairs_touched, max_sta_day, nw, n, pad, headroom=1.45):
    bins = pad_grid(n, pad) // 2 + 1
    nwin = windows_per_day(n)
    K = n_tapers(nw)
    acc = pairs_touched * bins * 16 / GB            # complex128 accumulator
    tx = max_sta_day * nwin * K * bins * 16 / GB    # hoisted per-station transforms
    auto = max_sta_day * nwin * bins * 16 / GB      # autospec cache
    fx = max_sta_day * pad_grid(n, pad) * int(math.ceil(2 * n / pad_grid(n, pad))) \
        * nwin * 16 / GB
    base = acc + tx + auto + fx
    return base, dict(acc=acc, tx=tx, auto=auto, fx=fx, bins=bins, nwin=nwin, K=K,
                      total=base, requested=math.ceil(base * headroom))


def read_shape(path):
    with open(path) as f:
        return {int(r["chunk"]): {k: int(v) for k, v in r.items()} for r in csv.DictReader(f)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--arm", required=True, choices=sorted(ARMS))
    ap.add_argument("--shape", required=True, help="chunk_shape.csv from stage11_probe.py")
    ap.add_argument("--out", default=None)
    ap.add_argument("--n", type=int, default=N_DEFAULT)
    ap.add_argument("--pad", default=PAD_DEFAULT)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--chunk", type=int, default=10)
    ap.add_argument("--max-days", type=int, default=2)
    ap.add_argument("--partition", default="standard")
    ap.add_argument("--time", default=None)
    ap.add_argument("--submit", action="store_true")
    a = ap.parse_args()

    arm = ARMS[a.arm]
    shape = read_shape(a.shape)
    root = a.out or "/scratch/tolugboj_lab/wavenet_ncf/run/stage11/{}nw{}".format(
        "probe_" if a.probe else "arm_", a.arm)

    # SIZE EVERY ARRAY TASK FROM THE WORST CHUNK IT CONTAINS, not from the average. A SLURM
    # array carries ONE --mem for every task; the spread across chunks is 25,352 to 49,047
    # pairs touched, so sizing from the mean OOMs the dense half.
    chunks = [a.chunk] if a.probe else sorted(shape)
    worst = max(chunks, key=lambda c: mem_gb(shape[c]["pairs_touched"],
                                             shape[c]["max_sta_day"],
                                             arm["nw"], a.n, a.pad)[0])
    total, d = mem_gb(shape[worst]["pairs_touched"], shape[worst]["max_sta_day"],
                      arm["nw"], a.n, a.pad)
    # *** THE PROBE IS SIZED LIKE THE ARM, AND THIS IS NOT CONSERVATISM. ***
    # The first version scaled the accumulator by (max_days / chunk_days), reasoning that a
    # truncated chunk touches proportionally fewer pairs. It does not: pair coverage
    # SATURATES. Chunk 10 holds 229 days and 43,833 pairs, and its first TWO days already
    # touch 28,179 of them -- 64%, not 0.9%. The NW = 3.5 probe was given 14 GB against a
    # 19.5 GB accumulator and was OOM-killed (job 2899293, rc=137). Measured, then fixed:
    # a day of ~250 stations is ~31,000 pairs on its own, so one dense day is already most
    # of the chunk. No scaling.

    m = pad_grid(a.n, a.pad)
    print("# STAGE 11 arm NW={}  ({}, {})".format(a.arm, arm["band"], arm["ratio"]))
    print("# n={:,}  pad={}  m={:,}  bins={:,}  nwin={}  K={}  linear={}".format(
        a.n, a.pad, m, d["bins"], d["nwin"], d["K"], m >= 2 * a.n))
    print("# sizing from chunk {} ({:,} pairs touched, {} stations on its densest day):"
          .format(worst if not a.probe else a.chunk,
                  shape[worst if not a.probe else a.chunk]["pairs_touched"],
                  shape[worst if not a.probe else a.chunk]["max_sta_day"]))
    print("#   accumulator {:6.1f} GB   transforms {:6.1f} GB   autospec {:5.1f} GB   "
          "fx {:5.1f} GB".format(d["acc"], d["tx"], d["auto"], d["fx"]))
    print("#   total {:.1f} GB  ->  --mem={}G  (x1.45 headroom)".format(
        d["total"], d["requested"]))
    print("# storage: partials {:.0f} GB, merged stack {:.0f} GB (complex128)".format(
        sum(shape[c]["pairs_touched"] for c in chunks) * d["bins"] * 16 / GB,
        282481 * d["bins"] * 16 / GB))

    array = str(a.chunk) if a.probe else "{}-{}".format(min(chunks), max(chunks))
    walltime = a.time or ("08:00:00" if a.probe else "48:00:00")
    env = ["NW={}".format(arm["nw"]), "N={}".format(a.n), "PAD={}".format(a.pad),
           "MAX_DAYS={}".format(a.max_days if a.probe else 0), "S11_OUT={}".format(root),
           "WAVENET_FFT_THREADS=8"]
    # *** ONE --export, AND IT IS NEITHER `ALL` NOR `NONE`. *** An explicit assignment list
    # gives the job the arm's parameters and NOTHING ELSE from the submitting shell, which is
    # what `--export=NONE` is for; `--export=NONE` cannot be combined with assignments, and
    # `--export=ALL,...` would re-admit the caller's environment. The arm must not be able to
    # arrive from a shell variable -- an unset NW falls back to n/1000 = 43.2, which is a
    # fourth arm that would look exactly like a successful run.
    cmd = ["sbatch",
           "--export=" + ",".join(env),
           "-p", a.partition, "--qos", a.partition,
           "--mem={}G".format(d["requested"]),
           "-t", walltime,
           "--array={}".format(array),
           "-J", "s11{}nw{}".format("p" if a.probe else "", a.arm),
           os.path.join(HERE, "stage11_arm.slurm")]
    print(" ".join(cmd))
    if a.submit:
        return subprocess.run(cmd).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
