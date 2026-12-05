#!/usr/bin/env python
"""Stage 6 progress and ETA, projected from MEASURED throughput rather than guessed.

Projects on BYTES, not station count. The work list is size-sorted ascending, so counting
stations would make the early rate look wonderful and the estimate collapse later when the
giants arrive -- the same shape of error as judging a packaging campaign by file count.

Also separates real work from the idempotent fast path: a station whose product already
existed returns in milliseconds and must not inflate the rate.
"""
import glob
import json
import os
import subprocess
import sys

S6 = sys.argv[1]
res = glob.glob(os.path.join(S6, "results", "*.json"))
done, failed = [], []
for p in res:
    try:
        d = json.load(open(p))
    except Exception:
        continue
    (failed if os.path.basename(p).startswith("_FAILED_") else done).append(d)

wl = os.path.join(S6, "worklist.txt")
work = [l.split(None, 1)[0] for l in open(wl) if l.strip()]
total_n = len(work)

gb_done = sum(d.get("gb_source", 0) for d in done)
real = [d for d in done if d.get("elapsed_s", 0) > 0.5]       # excludes already_current
gb_real = sum(d.get("gb_source", 0) for d in real)
sec_real = sum(d.get("elapsed_s", 0) for d in real)

tot_gb = 0.0
for l in open(wl):
    if not l.strip():
        continue
    for item in l.split(None, 1)[1].split(","):
        p = item.split(":", 1)[1].strip()
        try:
            tot_gb += os.path.getsize(p) / 2 ** 30
        except OSError:
            pass

print("stations   {:>6,} of {:,} done   ({:.1f}%)".format(
    len(done), total_n, 100.0 * len(done) / max(total_n, 1)))
print("failed     {:>6,}".format(len(failed)))
print("bytes      {:>6,.0f} GB of {:,.0f} GB  ({:.1f}%)".format(
    gb_done, tot_gb, 100.0 * gb_done / max(tot_gb, 1)))
print()
if sec_real > 0 and gb_real > 0:
    per_task = gb_real / sec_real                      # GB/s for ONE task
    print("measured   {:.1f} MB/s per task over {:,} real stations ({:,.0f} GB)".format(
        per_task * 1024, len(real), gb_real))
    try:
        q = subprocess.run(["squeue", "-u", os.environ.get("USER", "tolugboj"), "-h", "-r",
                            "-t", "R", "-n", "stage6"], capture_output=True, text=True)
        ntask = max(len([x for x in q.stdout.splitlines() if x.strip()]), 1)
    except Exception:
        ntask = 1
    remain_gb = max(tot_gb - gb_done, 0)
    eta_s = remain_gb / (per_task * ntask)
    print("running    {} tasks".format(ntask))
    print("remaining  {:,.0f} GB".format(remain_gb))
    print("ETA        {:.1f} hours at the current width".format(eta_s / 3600.0))
    print()
    print("NOTE: the work list is ascending by size, so the stations still to come are")
    print("      larger than those measured. Treat this as a LOWER bound and re-run it")
    print("      once the big tail is in flight.")
else:
    print("not enough real (non-cached) completions yet to project")
