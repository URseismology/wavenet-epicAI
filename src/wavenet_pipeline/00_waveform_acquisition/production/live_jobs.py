#!/usr/bin/env python
"""What is actually running, on every cluster, INCLUDING what no scheduler knows about.

WHY THIS EXISTS. The Stage 6 handoff's live-jobs gate said, in prose, "check both clusters
before doing anything" and spelled that as `squeue -u tolugboj`. On 2026-12-06 that gate
was satisfied and still missed an `inspector.py` that had been running for **18 days 20
hours** on the BlueHive3 login node, started with `setsid nohup ... & disown`. It was
archiving raw SEED to terravibranium and freeing the local copies the whole time.

A detached login-node process appears in NO scheduler record. `squeue` shows it not;
`sacct` shows it not, now or ever. So three separate investigations ruled the inspector out
"because no inspector job ran", and R-30 spent a day concluding that 25 stations had lost
their only raw copy. They had not — the data was on terravibranium, exactly where the
invisible process had put it.

PRINCIPLES.md, principle A, already says the thing that would have prevented this: *"Read
the scheduler to EXPLAIN, never to DECIDE."* The scheduler is a proxy for "what is
running". The process table is the artifact. This script asks both, because a rule that
lives only in prose is the one that gets violated (PRINCIPLES.md, closing section).

IT REPORTS, AND IT EXITS NON-ZERO WHEN ANYTHING IS LIVE, so a release step or a stage gate
can depend on it mechanically rather than on someone reading output. "Nothing running" is
a verdict this can produce; it is not the default.

    live_jobs.py                 # human-readable
    live_jobs.py --json          # for a gate
    live_jobs.py --quiet         # exit status only
"""
import argparse
import json
import subprocess
import sys

# Both are ssh aliases on axon-1. They are deliberately DISTINCT names here: on axon-1
# `bluehive` and `bluehive3` are different clusters and this project uses both (CLAUDE.md).
CLUSTERS = ("bluehive3", "bluehive")

# Processes that can mutate the corpus without ever being a scheduled job. Matched against
# the full command line on each cluster's LOGIN node, which is where a detached run lands.
WATCHED = ("inspector.py", "orchestrator.py", "logger.py", "consolidate.py",
           "stage6_task.py", "stage6_index.py", "requeue_sweep.py", "purge_scratch_raw.py",
           "master.py", "step4_repackage.py")

LOCK_ROOTS = ("/scratch/tolugboj_lab/wavenet_ncf_production_v2",
              "/scratch/tolugboj_lab/wavenet_ncf_production")


def ssh(host, cmd, timeout=90):
    """Run one command on `host`. Returns (rc, stdout, stderr)."""
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", host, cmd],
                           capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout after {}s".format(timeout)
    except OSError as e:
        return 1, "", str(e)


def queued(host):
    """Scheduled work. Explains; does not decide."""
    rc, out, err = ssh(host, "squeue -u $USER -h -o '%i|%j|%t|%M|%R'")
    if rc != 0:
        return None, err.strip()[-200:]
    rows = []
    for line in out.splitlines():
        p = line.split("|")
        if len(p) >= 5 and p[0].strip():
            rows.append(dict(jobid=p[0].strip(), name=p[1].strip(), state=p[2].strip(),
                             elapsed=p[3].strip(), reason=p[4].strip()))
    return rows, None


def detached(host):
    """Pipeline processes on the LOGIN node. This is the half `squeue` cannot see.

    Matching on the command line rather than the process name, because every one of these
    runs as `python3 <path>/<name>.py` and so is named `python3`.
    """
    rc, out, err = ssh(host, "ps -eo pid,etimes,etime,args --no-headers -u $USER")
    if rc != 0:
        return None, err.strip()[-200:]
    rows = []
    for line in out.splitlines():
        if not any(w in line for w in WATCHED):
            continue
        if "ps -eo" in line or "grep" in line:
            continue
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        pid, esecs, etime, args = parts
        try:
            esecs = int(esecs)
        except ValueError:
            esecs = -1
        rows.append(dict(pid=pid, elapsed=etime, elapsed_s=esecs, cmd=args.strip()[:300]))
    return rows, None


def locks(host):
    """Who holds a shard right now. A locked station is BUSY, not failed -- merging one
    reads a file mid-write and records a spurious failure."""
    cmd = "; ".join("ls {}/state/station_locks/ 2>/dev/null".format(r) for r in LOCK_ROOTS)
    rc, out, _ = ssh(host, cmd)
    return sorted({l.strip()[:-5] for l in out.splitlines()
                   if l.strip().endswith(".lock")})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    report = {"clusters": {}, "errors": []}
    live = 0
    for host in CLUSTERS:
        q, qerr = queued(host)
        d, derr = detached(host)
        if qerr:
            report["errors"].append("{}: squeue: {}".format(host, qerr))
        if derr:
            report["errors"].append("{}: ps: {}".format(host, derr))
        entry = {"queued": q or [], "detached": d or [],
                 "queue_readable": q is not None, "ps_readable": d is not None}
        if host == CLUSTERS[0]:
            entry["station_locks"] = locks(host)
        report["clusters"][host] = entry
        live += len(entry["queued"]) + len(entry["detached"])
    report["n_live"] = live

    # Cannot prove quiet -> do not claim quiet. An unreachable cluster is not an empty one.
    unknown = [h for h, e in report["clusters"].items()
               if not e["queue_readable"] or not e["ps_readable"]]
    report["unverified_hosts"] = unknown

    if a.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    elif not a.quiet:
        for host, e in report["clusters"].items():
            print("=== {} ===".format(host))
            if not e["queue_readable"]:
                print("  !! QUEUE UNREADABLE -- cannot conclude anything about this host")
            for j in e["queued"]:
                print("  job      {:<14} {:<16} {:<3} {:>12}  {}".format(
                    j["jobid"], j["name"], j["state"], j["elapsed"], j["reason"]))
            if not e["ps_readable"]:
                print("  !! PROCESS TABLE UNREADABLE -- a detached run would be invisible")
            for p in e["detached"]:
                flag = "  <-- NOT IN ANY QUEUE" if p["elapsed_s"] > 3600 else ""
                print("  DETACHED pid {:<9} {:>14}  {}{}".format(
                    p["pid"], p["elapsed"], p["cmd"][:110], flag))
            if e.get("station_locks"):
                print("  locks    {}".format(", ".join(e["station_locks"])))
            if not e["queued"] and not e["detached"]:
                print("  (nothing)")
        for err in report["errors"]:
            print("ERROR {}".format(err))
        print("\n{} live item(s) across {} cluster(s){}".format(
            live, len(CLUSTERS),
            "; UNVERIFIED: " + ",".join(unknown) if unknown else ""))

    # Non-zero when anything is live OR when a host could not be checked. "I could not
    # look" must not be reported as "nothing is there" -- that is the whole defect.
    return 1 if (live or unknown) else 0


if __name__ == "__main__":
    sys.exit(main())
