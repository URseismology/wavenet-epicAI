#!/usr/bin/env python
"""One Stage 6 array task: normalise -> merge -> verify, for a stride of stations.

STRIDED, NOT BLOCKED. MaxArraySize is 1001 and there are 1,712 stations, so each task
takes stations i, i+N, i+2N... Combined with the size-sorted work list this also balances
load: every task gets a mix of small and large rather than one task inheriting all the
giants.

CONTRIBUTIONS NEVER TOUCH SHARED STORAGE. Phase N's output is an intermediate; writing all
of it to scratch would add ~3 TB to a filesystem already at 89% of quota. It is built in
node-local scratch, consumed by the merge in the same task, verified, and discarded. Only
the consolidated product is written to shared storage.

EXCEPT for the giants: node-local is 175 GB, and a 92 GB station needs room for its
contributions AND its product. Above --local-limit the task falls back to shared scratch,
which is slower but cannot run out.

PROGRESS IS COUNTED FROM PRODUCTS, NOT FROM EXIT CODES (R-25). Each station writes a
result JSON only after its verify passes, so "done" means an artifact exists and was
checked -- never that a task exited 0.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worklist", required=True)
    ap.add_argument("--shard", type=int, required=True)
    ap.add_argument("--of", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--lock-root", required=True)
    ap.add_argument("--local-build", default=None)
    ap.add_argument("--local-limit-gb", type=float, default=50.0)
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    os.makedirs(a.results, exist_ok=True)
    lines = [l.strip() for l in open(a.worklist) if l.strip()]
    mine = [l for i, l in enumerate(lines) if i % a.of == a.shard]
    print("[stage6] shard {}/{}: {} stations".format(a.shard, a.of, len(mine)), flush=True)

    for line in mine:
        key, spec = line.split(None, 1)
        rp = os.path.join(a.results, key + ".json")
        srcs = []
        total = 0
        newest_src = 0.0
        for item in spec.split(","):
            camp, path = item.split(":", 1)
            if os.path.exists(path):
                srcs.append((camp, path))
                total += os.path.getsize(path)
                newest_src = max(newest_src, os.path.getmtime(path))
        if not srcs:
            continue
        if os.path.exists(rp) and os.path.getmtime(rp) >= newest_src:
            continue                                   # done, verified, and still current
        if os.path.exists(rp):
            # The result file used to be an unconditional "done" marker, so a station whose
            # SOURCE was rewritten after its product was built could never be rebuilt: the
            # merge is idempotent by sha256 and would have done the right thing, but nothing
            # ever asked it to. 33 shards across 24 stations were rewritten by the live
            # packaging campaign after the 2026-12-04 build and went unnoticed. A fix nothing
            # forces to run is not deployed (PIPELINE_PRINCIPLES 4), so the marker is now a
            # claim with a date on it rather than a permanent one. The stale record is kept,
            # not dropped, so the previous verdict stays auditable.
            stale_dir = os.path.join(a.results, "superseded")
            os.makedirs(stale_dir, exist_ok=True)
            try:
                os.replace(rp, os.path.join(
                    stale_dir, "{}.{}.json".format(key, int(os.path.getmtime(rp)))))
            except OSError:
                pass
            print(json.dumps({"station": key, "action": "re-merging",
                              "reason": "source newer than recorded result"}), flush=True)

        big = total / 2 ** 30 > a.local_limit_gb
        build = (a.out if big or not a.local_build else a.local_build)
        contrib = os.path.join(build, "contrib_{}".format(key))
        os.makedirs(contrib, exist_ok=True)
        t0 = time.time()
        rec = {"station": key, "gb_source": round(total / 2 ** 30, 3),
               "build": "shared" if big else "node-local", "normalise": [], "status": ""}
        try:
            ok = True
            for camp, path in srcs:
                base = [sys.executable, os.path.join(HERE, "consolidate.py"),
                        "normalise", "--campaign", camp, "--station", key,
                        "--source", path, "--out", contrib, "--build-dir", contrib]
                rc, out, err = run(base)
                if rc != 0:
                    # AUTOMATIC fallback, because nothing else would force it to run
                    # (PIPELINE_PRINCIPLES 4). The fast path uses h5py.copy(), which moves
                    # compressed chunks by walking the chunk index; a damaged index kills
                    # the PROCESS outright -- AT.MID's v2 shard returns rc=-11 with an
                    # EMPTY stderr, which no in-process try/except can catch. --safe-copy
                    # rebuilds the channel on the day boundary instead, recovering
                    # everything either side of the damage. It is slower, so it is a
                    # retry rather than the default.
                    rc2, out2, err2 = run(base + ["--safe-copy"])
                    if rc2 == 0 and out2.startswith("{"):
                        rec["normalise"].append(dict(json.loads(out2),
                                                     recovered_after_rc=rc))
                        continue
                    rec["normalise"].append({"campaign": camp, "rc": rc,
                                             "err": err[-400:],
                                             "safe_copy_rc": rc2,
                                             "safe_copy_err": err2[-400:]})
                    ok = False
                    continue
                rec["normalise"].append(json.loads(out) if out.startswith("{")
                                        else {"campaign": camp, "rc": rc, "err": err[-400:]})
            if ok:
                rc, out, err = run([sys.executable, os.path.join(HERE, "consolidate.py"),
                                    "merge", "--station", key, "--contrib", contrib,
                                    "--out", a.out, "--build-dir", contrib,
                                    "--lock-root", a.lock_root])
                # err[-600:], not err[:300]. A Python traceback puts the exception TYPE on
                # its LAST line, so truncating from the front recorded the banner and threw
                # away the only part that identifies the failure. Every one of the 19 build
                # failures was stored as "Traceback (most recent call last): File ... line
                # 383, in <module>" and nothing else, which is why the real errors
                # (inflate() vs a B-tree signature vs SIGSEGV) had to be rediscovered.
                rec["merge"] = json.loads(out) if rc == 0 and out.startswith("{") \
                    else {"rc": rc, "err": err[-600:]}
                # DO NOT fail on the exit code alone. The first run at scale produced 208
                # correct products and then crashed on its own status line; trusting rc
                # would have discarded all of them (PIPELINE_PRINCIPLES §17 -- the exit
                # status describes the process, not the product). Ask the artifact.
                if rc != 0 and not os.path.exists(os.path.join(a.out, key + ".h5")):
                    ok = False
                elif rc != 0:
                    rec["merge_rc_ignored"] = (
                        "merge exited {} but the product exists; verify decides".format(rc))
            # A station whose every channel failed admission produces an empty product.
            # That is a legitimate OUTCOME, not a pipeline failure: the verifier correctly
            # VOIDs on an empty comparison. Record it with its reasons and drop the empty
            # shard rather than shipping it, so the index can answer "what do we hold that
            # we chose not to use, and why" (§1).
            if ok and isinstance(rec.get("merge"), dict) and rec["merge"].get("channels") == 0:
                prod = os.path.join(a.out, key + ".h5")
                if os.path.exists(prod):
                    os.unlink(prod)
                rec["status"] = "excluded_no_admissible_channels"
                rec["n_exclusions"] = rec["merge"].get("n_exclusions", 0)
                ok = None                                   # neither ok nor failed
            elif ok:
                rc, out, err = run([sys.executable, os.path.join(HERE, "verify_merge.py"),
                                    os.path.join(a.out, key + ".h5"), contrib])
                rec["verify"] = out.splitlines()[0] if out else err[:200]
                rec["verify_rc"] = rc
                ok = (rc == 0)
            if ok is not None:
                rec["status"] = "ok" if ok else "failed"
        except Exception as e:
            rec["status"] = "exception"
            rec["error"] = "{}: {}".format(type(e).__name__, str(e)[:200])
        finally:
            shutil.rmtree(contrib, ignore_errors=True)   # intermediates are disposable

        rec["elapsed_s"] = round(time.time() - t0, 1)
        if rec["status"] in ("ok", "excluded_no_admissible_channels"):
            tmp = rp + ".tmp"
            with open(tmp, "w") as f:
                json.dump(rec, f)
            os.replace(tmp, rp)
        else:
            with open(os.path.join(a.results, "_FAILED_" + key + ".json"), "w") as f:
                json.dump(rec, f)
        print(json.dumps({k: rec[k] for k in ("station", "status", "gb_source",
                                              "elapsed_s") if k in rec}), flush=True)
    print("[stage6] shard {} done".format(a.shard), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
