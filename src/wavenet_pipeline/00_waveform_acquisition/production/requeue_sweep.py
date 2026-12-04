#!/usr/bin/env python
"""Re-queue array tasks that stopped without finishing. Nothing else re-queues them.

WHY THIS EXISTS. R-21 left a residual we accepted knowingly: a task that exceeds its
walltime TIMEOUTs and stops, and no mechanism re-submits it. Over one month that produced
**64 orphaned tasks** across six jobs -- 33 of them from preempt's 2-day cap, and 7 from
pk_Y_exp which timed out even at 15 days. The campaign looked finished; it had quietly
stalled. A fix nobody re-runs is not deployed (PIPELINE_PRINCIPLES §4), and neither is a
re-run nobody triggers.

Tasks are RESUMABLE -- the orchestrator skips days already in the daystate -- so repeated
passes converge. The only thing missing was something to force a pass.

REFUSES TO SUBMIT WHEN SCRATCH IS OVER THE GUARD. The orchestrator stops itself at
WAVENET_QUOTA_STOP_PCT (97%) and exits COMPLETED in ~30 s having done nothing. On
2026-11-17 that silently no-opped 73 re-queued tasks and looked exactly like a successful
run. Submitting into a full filesystem manufactures false evidence of progress, so this
checks the same quota file the orchestrator reads and declines.

DECIDES FROM THE PRODUCT ON DISK, NOT FROM sacct. This originally selected tasks whose LAST
sacct state was TIMEOUT/FAILED/etc. That is unsound, and it failed in exactly the way this
file warns about. At 09:24 on 2026-11-17, 73 re-queued tasks ran while scratch was over the
quota guard: each orchestrator stopped itself in ~30 s and exited 0, so SLURM recorded
COMPLETED for every one. The stations were never packaged. From then on the sweep saw no
dead tasks and reported "nothing to re-queue" hourly while 302 stations sat unfinished --
a silent false all-clear, found only by counting shards on disk.

A job that exits cleanly having done nothing is indistinguishable from success in the
scheduler's record, so the scheduler's record cannot be the authority (PIPELINE_PRINCIPLES
§1 silence is not success, §7 verify the artifact not the label). A task is now unfinished
if and only if ITS STATION IS NOT PACKAGED. sacct is still read, but only to report what
happened -- never to decide.

SKIPS WHAT IS ALREADY DONE OR ALREADY QUEUED, so running it hourly is harmless.

    requeue_sweep.py --root ROOT --dry-run
    requeue_sweep.py --root ROOT
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

import pandas as pd

# job-name prefix -> (slurm script, index file, partition, walltime)
# urseismo for everything: preempt's 2-day cap caused 33 of the 64 observed timeouts.
JOBS = {
    "pk_":        ("r1dec_pk.slurm",     "r1dec_idx.txt",        "urseismo", "15-00:00:00"),
    "r1dec_pk":   ("r1dec_pk.slurm",     "r1dec_idx.txt",        "urseismo", "15-00:00:00"),
    "s4_retry":   ("step4_retry.slurm",  "step4_retry_idx.txt",  "urseismo", "15-00:00:00"),
    "step4_repack": ("step4_retry.slurm", "step4_retry_idx.txt", "urseismo", "15-00:00:00"),
    "s4_refetch": ("step4_refetch.slurm", "step4_refetch_idx.txt", "urseismo", "15-00:00:00"),
}
DEAD = ("TIMEOUT", "FAILED", "NODE_FAIL", "OUT_OF_MEMORY", "PREEMPTED", "CANCELLED")


def sweep_job_name(script):
    """The -J this sweep submits under. ONE definition, used by both the liveness check and
    the sbatch, because the campaign's worst defect was those two disagreeing."""
    return "sweep_" + script.split(".")[0]


def quota_pct(root):
    """The same number the orchestrator's guard reads, so we agree with it by construction."""
    try:
        gid = os.stat(root).st_gid
        for line in open("/software/circ/share/quota-rep/{}".format(gid)):
            f = line.split()
            if len(f) >= 4 and f[0].endswith("scratch"):
                return 100.0 * float(f[1]) / float(f[3])
    except Exception:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--since", default="2026-10-01", help="sacct start date")
    ap.add_argument("--max-pct", type=float, default=96.0,
                    help="refuse to submit if scratch is above this percent of hard limit")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    R = args.root

    pct = quota_pct(R)
    print("[sweep] {}  scratch at {}".format(
        time.strftime("%Y-%m-%dT%H:%M:%S"),
        "{:.2f}% of hard".format(pct) if pct is not None else "UNKNOWN"))
    if pct is not None and pct > args.max_pct:
        print("[sweep] REFUSING to submit: {:.2f}% > {:.1f}%. The orchestrator's own guard "
              "would stop every task in ~30 s and report COMPLETED, which looks like "
              "success. Waiting for the inspector to free space.".format(pct, args.max_pct))
        return 0

    # Which stations are finished, judged by the SHARD ON DISK. package_ok alone is not
    # enough: a result can claim success while the shard is absent, and that station still
    # needs the work doing.
    done = set()
    for p in glob.glob(os.path.join(R, "results", "*.json")):
        try:
            d = json.load(open(p))
        except Exception:
            continue
        if not d.get("package_ok"):
            continue
        key = "{}.{}".format(d.get("network"), d.get("station"))
        shard = d.get("packaged_h5_path") or os.path.join(R, "packaged_h5", key + ".h5")
        if os.path.exists(shard):
            done.add(key)

    man = pd.read_csv(os.path.join(R, "manifest", "fps_stations.csv"))
    man["key"] = man["network"].astype(str) + "." + man["station"].astype(str)
    key_of = list(man["key"])

    # Anything currently queued or running, so an hourly run does not pile up.
    #
    # THIS MATCH MUST INCLUDE THE SWEEP'S OWN JOB NAMES. It did not, and the result was the
    # worst defect of the campaign. Submissions are named `sweep_<script stem>` (see the
    # sbatch below), but liveness was tested only against the ORIGINAL launch prefixes --
    # and "sweep_r1dec_pk".startswith("r1dec_pk") is False. So every hourly pass re-queued
    # tasks that were already queued. By 2026-11-20 three overlapping arrays were live and
    # **106 stations were being packaged by 2-3 orchestrators at once**.
    #
    # Nothing downstream catches that: orchestrator.py takes no per-station lock, and the
    # whole schema rests on inspector.py's assumption that "the only writer of a shard is
    # that station's own orchestrator". One shard (AC.VLO) was left unreadable -- "bad
    # symbol table node signature", an HDF5 structure destroyed mid-write.
    live = set()
    out = subprocess.run(["squeue", "-u", os.environ.get("USER", "tolugboj"), "-h", "-r",
                          "-o", "%j|%i"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        f = line.split("|")
        if len(f) == 2 and "_" in f[1]:
            t = f[1].split("_")[1]
            if t.isdigit():
                live.add((f[0], int(t)))

    # Walk each launch's index file and ask the DISK whether that task's station is done.
    # Every task is considered, whatever sacct says happened to it -- a task that "COMPLETED"
    # without producing a shard is unfinished work, and that is the case this exists to catch.
    plan = {}
    needs_raw = []
    for cfg in {v for v in JOBS.values()}:
        script, idxfile, part, wall = cfg
        ip = os.path.join(R, idxfile)
        if not os.path.exists(ip):
            continue
        # The name this sweep submits under, derived from the SAME expression as the sbatch
        # below so the two cannot drift apart again.
        own = sweep_job_name(script)
        prefixes = [k for k, v in JOBS.items() if v == cfg]
        live_tasks = {t for (name, t) in live
                      if name == own or any(name.startswith(p) for p in prefixes)}
        idxs = [int(x) for x in open(ip).read().split()]
        for task, mi in enumerate(idxs):
            if task in live_tasks or mi >= len(key_of):
                continue
            key = key_of[mi]
            if key in done:
                continue
            # Every launch this sweep manages runs WAVENET_SKIP_DOWNLOAD=1: it packages
            # from raw already on scratch and never contacts the provider. A station whose
            # raw is gone cannot be packaged, only re-downloaded, so queueing it here buys
            # a guaranteed failure. Measured 2026-11-18: 126 of 302 unfinished stations had
            # no raw left. They need the download half (r1dec_dl, WAVENET_SKIP_PACKAGE=1),
            # which is capped at 5 concurrent by EarthScope's limits -- a different job with
            # a different throttle, so it is reported rather than silently submitted here.
            raw = os.path.join(R, "scratch_work", key.replace(".", "_", 1), "mseed")
            if not os.path.isdir(raw) or not os.listdir(raw):
                needs_raw.append((idxfile, task, key))
                continue
            plan.setdefault(cfg, []).append((task, key))

    if needs_raw:
        print("[sweep] {} station(s) have NO RAW on scratch -- these need the download half, "
              "not packaging; not queued here:".format(len(needs_raw)))
        for f, t, k in needs_raw[:6]:
            print("          {:<22} task {:<5} {}".format(f, t, k))
        if len(needs_raw) > 6:
            print("          ... and {} more".format(len(needs_raw) - 6))

    # Diagnostic only, never a decision: how many of the tasks we are about to re-queue does
    # sacct believe already COMPLETED? That count is the size of the false-success population
    # the old selection logic was blind to.
    try:
        sacct = subprocess.run(
            ["sacct", "-X", "-n", "-P", "-S", args.since, "-o", "JobID,JobName,State"],
            capture_output=True, text=True).stdout
        latest = {}
        for line in sacct.splitlines():
            f = line.split("|")
            if len(f) == 3 and "_" in f[0] and f[0].split("_")[1].isdigit():
                latest[(f[1], int(f[0].split("_")[1]))] = f[2].split()[0]
        completed_by_cfg = {}
        for (n, tt), st in latest.items():
            if st != "COMPLETED":
                continue
            for p, v in JOBS.items():
                if n.startswith(p):
                    completed_by_cfg.setdefault(v, set()).add(tt)
        ghosts = sum(1 for cfg, items in plan.items() for t, _ in items
                     if t in completed_by_cfg.get(cfg, ()))
        if ghosts:
            print("[sweep] note: {} of these recorded COMPLETED in sacct but produced no "
                  "shard -- exited 0 having done nothing".format(ghosts))
    except Exception:
        pass

    if not plan:
        print("[sweep] nothing to re-queue")
        return 0

    for (script, idxfile, part, wall), items in plan.items():
        tasks = sorted({t for t, _ in items})
        print("[sweep] {:<22} {:>3} orphaned task(s) -> {} {}".format(
            script, len(tasks), part, wall))
        for t, k in sorted(items)[:8]:
            print("          task {:<5} {}".format(t, k))
        if len(items) > 8:
            print("          ... and {} more".format(len(items) - 8))
        if args.dry_run:
            continue
        cmd = ["sbatch", "--export=NONE", "-p", part, "--qos", part, "-t", wall,
               "-J", sweep_job_name(script),
               "--array", ",".join(str(t) for t in tasks) + "%40",
               os.path.join(R, script)]
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=R)
        print("          -> {}".format(
            r.stdout.strip() if r.returncode == 0 else "FAILED: " + r.stderr.strip()[:160]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
