#!/usr/bin/env python
"""Remove raw SEED from BlueHive scratch, but only where it is provably redundant.

THE RULE (clause T3). Keep raw until the product is verified AND a second copy exists;
purge only what is held in two or more places, and record the decision. Rule 6 alone
("keep the raw until the product is verified") cannot be obeyed on a finite filesystem, so
it used to be broken silently instead of deliberately. R-29's stations with a defect and no
raw anywhere are the bill for that.

FOUR CONDITIONS, every one required, none inferred from a CSV alone:

  1. the station has a VERIFIED consolidated product (Stage 6 result status "ok");
  2. a copy on another host has been CONFIRMED BY OPENING IT -- directory present, files
     counted, bytes summed past a floor. The first run of that check trusted the merged
     registry's copy count and would have deleted 39 stations whose "second copy" did not
     exist in the form the registry implied;
  3. the station owes NO outstanding repair. A product can verify cleanly and still carry
     an R-22 location collision or R-19 counts -- verification checks the merge, not the
     defect list. 113 stations sat in exactly that gap: purging them loses no data, but it
     moves their repair input behind terravibranium's 117 MB/s port;
  4. no running job is touching it.

Conditions 1, 2 and 4 are about not losing data. Condition 3 is about not making a repair
expensive, which is why it is a separate tier rather than a refusal.

ALWAYS DRY-RUN FIRST. The default is --dry-run; removing requires --execute, and every
removal is logged with its byte count to a journal before it happens, so an interrupted run
is reconstructable.

    purge_scratch_raw.py --root ROOT --list tier1.txt --journal purge.log [--execute]
"""
import argparse
import json
import os
import shutil
import sys
import time


def dir_bytes(d):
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--list", required=True, help="one NET.STA per line, pre-verified")
    ap.add_argument("--journal", required=True)
    ap.add_argument("--execute", action="store_true",
                    help="actually remove. Without this nothing is deleted.")
    ap.add_argument("--sizes", default=None,
                    help="scratch_relief_plan.csv. With it, byte counts are READ from the "
                         "plan instead of re-walked. Walking every file in 324 station "
                         "directories took longer than a 30 min walltime and the recorded "
                         "sizes matched the walk 1.00x over the 60 stations that did "
                         "complete, so the walk buys nothing but time. The directory is "
                         "still opened to confirm it exists and is non-empty -- that check "
                         "is about not deleting the wrong thing and is never skipped.")
    a = ap.parse_args()

    stations = [l.strip() for l in open(a.list) if l.strip()]
    sizes = {}
    if a.sizes:
        import csv as _csv
        for r in _csv.DictReader(open(a.sizes)):
            sizes[r["station"]] = int(r["scratch_bytes"] or 0)
    removed = kept = 0
    freed = 0
    t0 = time.time()
    with open(a.journal, "a") as jnl:
        jnl.write("# purge run {} mode={}\n".format(
            time.strftime("%Y-%m-%dT%H:%M:%S"), "EXECUTE" if a.execute else "DRY-RUN"))
        for sta in stations:
            d = os.path.join(a.root, "scratch_work", sta.replace(".", "_", 1))
            if not os.path.isdir(d):
                kept += 1
                continue
            if sizes:
                # Cheap existence + non-empty check, recorded size. Never a blind delete.
                try:
                    n = 1 if os.listdir(d) else 0
                except OSError:
                    n = 0
                b = sizes.get(sta, 0)
                if n == 0:
                    jnl.write(json.dumps({"station": sta, "path": d,
                                          "action": "skipped_empty"}) + "\n")
                    jnl.flush()
                    kept += 1
                    continue
            else:
                n, b = dir_bytes(d)
            # Journal BEFORE removing, and flush, so an interrupted run leaves a record of
            # exactly what was in flight rather than a gap.
            jnl.write(json.dumps({"station": sta, "path": d, "n_files": n,
                                  "bytes": b, "action":
                                  "remove" if a.execute else "would_remove"}) + "\n")
            jnl.flush()
            if a.execute:
                shutil.rmtree(d, ignore_errors=True)
                if os.path.isdir(d):
                    jnl.write(json.dumps({"station": sta, "error": "rmtree left it "
                                                                  "behind"}) + "\n")
                    jnl.flush()
                    continue
            removed += 1
            freed += b

    print("[purge] mode              {}".format("EXECUTE" if a.execute else "DRY-RUN"))
    print("[purge] stations listed   {:>6}".format(len(stations)))
    print("[purge] {:<17} {:>6}".format(
        "removed" if a.execute else "would remove", removed))
    print("[purge] already absent    {:>6}".format(kept))
    print("[purge] scratch freed     {:>6,.1f} GB".format(freed / 2 ** 30))
    print("[purge] elapsed           {:>6.0f} s".format(time.time() - t0))
    print("[purge] journal           {}".format(a.journal))
    if a.execute:
        print("[purge] NEXT: re-run raw_seed_registry.py + raw_seed_merge.py. A stale "
              "registry turns T3 into a guess.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
