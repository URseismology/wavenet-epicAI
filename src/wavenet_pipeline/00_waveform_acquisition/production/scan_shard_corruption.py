#!/usr/bin/env python
"""Locate unreadable (corrupt) compressed blocks inside packaged SOURCE shards.

Read-only. Never opens a source for writing. This is a MEASUREMENT pass: it decides
nothing and repairs nothing, it reports which (campaign, channel, day) cannot be
inflated so the repair option can be chosen per station from evidence
(PIPELINE_PRINCIPLES §15 -- measure and log before you patch).

WHY A SUBPROCESS PER CHANNEL. Two distinct failure modes appear in these shards:

  * h5py raises OSError("Can't read data (inflate() failed)") -- catchable;
  * the HDF5 filter pipeline SEGFAULTS outright -- not catchable. Observed as rc=-11
    from `normalise` on AT.MID and PQ.NAB2, with an EMPTY stderr, which is why the
    failure records for those two carried no message at all.

A scanner that read in-process would die on the second kind and report nothing for the
rest of the station -- it could not fail cleanly, and a check that cannot fail cleanly
produces false findings (§14). So each channel is read in a child process that journals
the day it is about to touch. A segfault then costs ONE DAY, not one station: the parent
reads the journal, records that day as bad, and resumes the child at the next one.

WHY DAY-BY-DAY AND NOT ONE SLICE. A whole channel can exceed a billion samples (§6), and
a single bad block would condemn the entire channel. Reading on the 86,400-sample chunk
boundary -- the chunk the shard was written with -- isolates damage to the day that
actually carries it, which is what makes option (a) decidable: if the corrupt days of one
campaign are held intact by the other, nothing is lost.

    scan_shard_corruption.py --station NET.STA --source v1:/path,v2:/path --out DIR
    scan_shard_corruption.py --child --source PATH --channel CH --start-day N \
                             --journal FILE
"""
import argparse
import json
import os
import subprocess
import sys
import time
import warnings

warnings.filterwarnings("ignore")
import h5py
import numpy as np

DAY = 86400
ADMIT_UNITS = "m"


def attr_str(g, key, default=""):
    v = g.attrs.get(key, default)
    return v.decode() if isinstance(v, bytes) else str(v)


def group_of(f):
    return [k for k in f.keys() if not k.startswith("_")][0]


def covered_days(gi, ch, n_src):
    """Days the shard CLAIMS, intersected with days it could physically hold.

    The ceiling is deliberate. `n_src // DAY` would treat every channel's final PARTIAL
    day as absent; 6,851 channels in this corpus end on a partial day and those are
    truncated real data, not missing data (D-1's near miss). A day holding at least one
    sample is a day.
    """
    avail = -(-n_src // DAY)
    if "_coverage" in gi and ch in gi["_coverage"]:
        cov = gi["_coverage"][ch][:].astype(bool)
    else:
        return np.arange(avail, dtype=np.int64), 0
    days = np.flatnonzero(cov)
    beyond = int((days >= avail).sum())
    return days[days < avail].astype(np.int64), beyond


def child(a):
    """Read one channel day by day, journalling the day about to be touched."""
    bad = []
    with h5py.File(a.source, "r", locking=False) as f:
        gi = f[group_of(f)]
        d = gi[a.channel]
        n_src = d.shape[0]
        days, _ = covered_days(gi, a.channel, n_src)
        days = days[days >= a.start_day]
        with open(a.journal, "w") as j:
            for day in days:
                # Journal BEFORE the read, and flush to the OS. A flushed buffer survives
                # SIGSEGV (the kernel holds the page); fsync would be correct too and far
                # too slow at one call per day.
                j.seek(0)
                j.write("%012d\n" % day)
                j.flush()
                lo, hi = int(day) * DAY, min((int(day) + 1) * DAY, n_src)
                try:
                    d[lo:hi]
                except Exception as e:
                    bad.append([int(day), "{}: {}".format(type(e).__name__,
                                                          str(e).strip()[:120])])
    print(json.dumps({"channel": a.channel, "bad": bad, "done": True}))
    return 0


def scan_channel(source, ch, journal, n_days_hint):
    """Drive the child across segfaults. Returns (bad_days, n_crashes)."""
    bad, crashes, start = [], 0, 0
    while True:
        if os.path.exists(journal):
            os.unlink(journal)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child",
                            "--source", source, "--channel", ch,
                            "--start-day", str(start), "--journal", journal],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip().startswith("{"):
            bad.extend(json.loads(r.stdout.strip().splitlines()[-1])["bad"])
            return bad, crashes
        # Died without finishing. The journal names the day it was reading.
        died_on = None
        try:
            with open(journal) as j:
                died_on = int(j.read().strip())
        except Exception:
            pass
        crashes += 1
        if died_on is None:
            # It never reached a read -- the channel cannot be opened at all.
            bad.append([-1, "open failed rc={} {}".format(
                r.returncode, (r.stderr or "").strip()[-160:])])
            return bad, crashes
        bad.append([died_on, "FATAL rc={} (uncatchable; killed the reader)".format(
            r.returncode)])
        start = died_on + 1
        if crashes > 200 or start > n_days_hint + 1:
            bad.append([-1, "giving up after {} crashes".format(crashes)])
            return bad, crashes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--child", action="store_true")
    ap.add_argument("--source")
    ap.add_argument("--channel")
    ap.add_argument("--start-day", type=int, default=0)
    ap.add_argument("--journal")
    ap.add_argument("--station")
    ap.add_argument("--sources", help="camp:path,camp:path")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.child:
        return child(a)

    t0 = time.time()
    rec = {"station": a.station, "campaigns": {}}
    jdir = os.environ.get("TMPDIR", "/tmp")
    for item in a.sources.split(","):
        camp, path = item.split(":", 1)
        c = {"path": path, "exists": os.path.exists(path), "channels": {}}
        if not c["exists"]:
            rec["campaigns"][camp] = c
            continue
        c["bytes"] = os.path.getsize(path)
        try:
            with h5py.File(path, "r", locking=False) as f:
                gi = f[group_of(f)]
                chans = [x for x in gi if not x.startswith("_")]
                meta = {}
                for ch in chans:
                    n_src = int(gi[ch].shape[0])
                    days, beyond = covered_days(gi, ch, n_src)
                    meta[ch] = {"units": attr_str(gi[ch], "units"),
                                "n_samples": n_src,
                                "n_days_claimed": int(days.size) + beyond,
                                "n_days_readable_range": int(days.size),
                                "days_beyond_array": beyond,
                                "first_day": int(days[0]) if days.size else None,
                                "last_day": int(days[-1]) if days.size else None}
        except Exception as e:
            c["open_error"] = "{}: {}".format(type(e).__name__, str(e)[:200])
            rec["campaigns"][camp] = c
            continue
        for ch in sorted(meta):
            m = meta[ch]
            if m["units"] != ADMIT_UNITS:
                m["scanned"] = False
                m["skip_reason"] = "not admitted (units=%s)" % (m["units"] or "?")
                c["channels"][ch] = m
                continue
            journal = os.path.join(jdir, "scanj_{}_{}_{}".format(a.station, camp, ch))
            bad, crashes = scan_channel(path, ch, journal,
                                        m["last_day"] or 0)
            m["scanned"] = True
            m["n_bad_days"] = len(bad)
            m["n_crashes"] = crashes
            m["bad_days"] = [b[0] for b in bad][:500]
            m["first_error"] = bad[0][1] if bad else None
            m["n_good_days"] = m["n_days_readable_range"] - len(bad)
            c["channels"][ch] = m
            print("  {:>4} {:<6} claimed={:<6} bad={:<5} crashes={}".format(
                camp, ch, m["n_days_claimed"], len(bad), crashes), flush=True)
        c["corrupt"] = any(v.get("n_bad_days") for v in c["channels"].values())
        rec["campaigns"][camp] = c

    rec["elapsed_s"] = round(time.time() - t0, 1)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, a.station + ".json"), "w") as f:
        json.dump(rec, f, indent=1)
    print(json.dumps({"station": a.station,
                      "corrupt_campaigns": [k for k, v in rec["campaigns"].items()
                                            if v.get("corrupt")],
                      "elapsed_s": rec["elapsed_s"]}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
