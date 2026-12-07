#!/usr/bin/env python
"""Stage 6C: ship the consolidated corpus to atos as an INCREMENTAL, ADDITIVE archive.

NOT A ONE-SHOT COPY, AND THAT IS THE WHOLE POINT. §4 specified 6C as "ship ~1.7 TB, verify
sha256", which produces an archive that cannot be grown: next month's re-packaged stations
would mean re-shipping everything, because nothing in the archive says what it already
holds. That is exactly how the 2026-09-30 atos archive ended up unusable -- its README
promises per-file campaign provenance in a `MANIFEST.md` that does not exist and never did,
so today nobody can say which campaign produced any file in it.

SO THE INDEX LIVES INSIDE THE ARCHIVE. `index/stations.parquet` travels with the shards and
is the baseline for every later sync: ship = diff(local index, archive index) on
`product_sha256`, send only the differing files, then replace the archive's index. The
first release is just the case where the archive index is absent and everything differs.

WHY A sha256 DIFF AND NOT mtime OR SIZE. A consolidated product is REBUILT wholesale when
its sources change (the merge writes a tmp file and renames), so "changed" is a whole-file
question, and the hash is the only answer that cannot be faked by a touch. The index
already carries it for all 1,711 products, computed from the bytes.

THIS IS WHAT MAKES TODAY'S 13 STALE STATIONS RECOVERABLE. They ship now, flagged
`stale=true` in the index. When the legacy packagers finish and those stations re-merge,
the next `plan` sees 13 differing hashes and ships 13 files.

VERIFICATION HAPPENS ON ATOS, NOT HERE. Uploaded is not verified (§4's trap): a transfer
that succeeded locally proves nothing about the bytes at rest on the far end. `verify`
hashes on atos and compares to the index. A file whose source was rewritten mid-transfer
shows up as a mismatch and is re-sent next cycle -- reported, never passed over.

    stage6_ship.py plan    [--out FILE]
    stage6_ship.py send    --shiplist FILE --shard N --of M
    stage6_ship.py verify  --shiplist FILE [--all]
    stage6_ship.py commit  --release ID
"""
import argparse
import json
import os
import subprocess
import sys
import time

import pandas as pd

S6 = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
ATOS = "urseismoadmin@10.17.7.230"
# INSIDE A SHARE, not at the volume root. `/volume1` is root-owned 0755 on this Synology,
# so `mkdir /volume1/<anything>` is Permission denied for our account -- and because that
# failure arrives at rsync as a server that exits instantly, it surfaces as
# "connection unexpectedly closed (0 bytes received) ... code 12", which reads like a
# network fault and is not one. `NetBackup` is a real share and is writable (0777+).
AROOT = "/volume1/NetBackup/wavenet_ncf_archive"
SHARDS = AROOT + "/shards"
AINDEX = AROOT + "/index"


def atos(cmd, timeout=1800):
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", ATOS, cmd],
                       capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def put(local, remote_path):
    """Upload one file to atos. Returns True on success.

    RSYNC, NOT scp. OpenSSH 9+ `scp` speaks the SFTP protocol by default, and this
    Synology's SFTP subsystem resolves absolute paths against the share rather than the
    filesystem root -- so `scp foo atos:/volume1/NetBackup/.../index/` fails with
    `dest open(...): No such file or directory` for a directory that demonstrably exists.
    `scp -O` (legacy protocol) and `rsync` both work; rsync is already the transport the
    shards use, so there is no reason to keep a second one.
    """
    r = subprocess.run(["rsync", "-a", "-e", "ssh -o BatchMode=yes", local, remote_path],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("[put] FAILED {} -> {}: {}".format(
            os.path.basename(local), remote_path, r.stderr.strip()[-300:]), file=sys.stderr)
    return r.returncode == 0


def atos_must(cmd):
    """Run on atos and REFUSE to continue if it failed.

    The first version of this file called `atos("mkdir -p ...")` and discarded the result.
    The directory was never created, and the only symptom was an rsync protocol error 12
    three steps later. A swallowed return code does not remove a failure, it relocates it
    (principle A -- judge the artifact, and an ignored exit status is not even a proxy).
    """
    rc, out, err = atos(cmd)
    if rc != 0:
        sys.exit("atos command failed (rc={}): {}\n{}".format(rc, cmd, err.strip()[-400:]))
    return out


def local_index():
    p = os.path.join(S6, "stations.parquet")
    if not os.path.exists(p):
        sys.exit("no local index at {} -- run stage6_index.py first".format(p))
    df = pd.read_parquet(p)
    return df[df.present_in_corpus & (df.product_sha256 != "")].copy()


def atos_hashes(subset=None):
    """{basename: sha256} for what is ACTUALLY in the archive, hashed on atos.

    WHY THIS EXISTS AS A BASELINE OPTION. The archive's committed index says what we
    BELIEVE we shipped. That belief can be wrong, and on the first release it was: one of
    six ship tasks exited 23 because `s6close` re-merged a product while rsync was reading
    it ("No data available (61)" on NO.JMIC), and the index was never committed at all. A
    baseline taken from the committed index would then have silently treated unshipped
    files as present.

    So this hashes the far end and diffs against that -- principle A applied to the
    archive: judge the bytes at rest, not the record of having sent them. It costs about an
    hour for 2 TB (atos measured ~600 MB/s, 8 cores), which 6C's exit condition spends
    anyway.
    """
    if subset:
        names = "\n".join(subset)
        cmd = ("cd {} && printf '%s\\n' \"$(cat <<'EOF'\n{}\nEOF\n)\" | "
               "xargs -P 6 -n 1 sha256sum 2>/dev/null".format(SHARDS, names))
    else:
        cmd = "cd {} && ls *.h5 2>/dev/null | xargs -P 6 -n 1 sha256sum 2>/dev/null".format(
            SHARDS)
    rc, out, err = atos(cmd, timeout=21600)
    got = {}
    for line in out.splitlines():
        p = line.split(None, 1)
        if len(p) == 2:
            got[os.path.basename(p[1].strip())] = p[0].strip()
    return got


def archive_index(tmpdir):
    """The archive's OWN copy of the index -- the baseline. Absent on a first release.

    FETCHED WITH rsync, NOT scp, and the distinction is not cosmetic. With scp this
    returned None even though the file was sitting in the archive, so `plan` announced
    "FIRST RELEASE, everything is new" and queued all 1,712 products -- 2 TB of re-upload
    to replace bytes already verified byte-identical. A baseline that fails OPEN is worse
    than no baseline, because it looks like a decision rather than a fault.
    """
    os.makedirs(tmpdir, exist_ok=True)
    dst = os.path.join(tmpdir, "archive_stations.parquet")
    rc, out, _ = atos("test -f {}/stations.parquet && echo PRESENT".format(AINDEX))
    if rc != 0 or "PRESENT" not in out:
        print("[plan] archive holds no index at {}".format(AINDEX))
        return None
    r = subprocess.run(["rsync", "-a", "-e", "ssh -o BatchMode=yes",
                        "{}:{}/stations.parquet".format(ATOS, AINDEX), dst],
                       capture_output=True, text=True)
    if r.returncode != 0:
        # The file EXISTS and we could not read it. That is a fault, not an empty archive.
        sys.exit("[plan] archive index exists but could not be fetched (rc={}): {}\n"
                 "Refusing to treat this as a first release -- that would re-ship the "
                 "entire corpus.".format(r.returncode, r.stderr.strip()[-300:]))
    return pd.read_parquet(dst)


def do_plan(a):
    cur = local_index()
    have = {}
    if a.baseline == "atos":
        print("[plan] baseline = THE BYTES ON ATOS (hashing; ~1 h for 2 TB)", flush=True)
        byname = atos_hashes()
        have = {n[:-3]: s for n, s in byname.items() if n.endswith(".h5")}
        print("[plan] hashed {:,} file(s) in the archive".format(len(have)))
    else:
        prev = archive_index(a.tmpdir)
        if prev is not None:
            prev = prev[prev.present_in_corpus & (prev.product_sha256 != "")]
            have = dict(zip(prev.station, prev.product_sha256))
            print("[plan] archive index found: {:,} products recorded".format(len(have)))
        else:
            print("[plan] no archive index -- FIRST RELEASE, everything is new")

    rows = []
    for r in cur.itertuples():
        was = have.get(r.station)
        if was == r.product_sha256:
            continue
        rows.append({"station": r.station, "path": r.product_path,
                     "bytes": int(r.product_bytes), "sha256": r.product_sha256,
                     "stale": bool(r.stale),
                     "reason": "new" if was is None else "changed"})
    rows.sort(key=lambda x: x["bytes"])        # ascending cost, as everything else here

    out = a.out or os.path.join(S6, "shiplist.json")
    with open(out, "w") as f:
        json.dump(rows, f, indent=1)

    gb = sum(r["bytes"] for r in rows) / 2 ** 30
    tot = cur.product_bytes.clip(lower=0).sum() / 2 ** 30
    print("[plan] products in corpus     {:,}  ({:,.1f} GB)".format(len(cur), tot))
    print("[plan] already in the archive {:,}".format(len(cur) - len(rows)))
    print("[plan] TO SHIP                {:,}  ({:,.1f} GB)".format(len(rows), gb))
    print("[plan]   new     {:,}".format(sum(1 for r in rows if r["reason"] == "new")))
    print("[plan]   changed {:,}".format(sum(1 for r in rows if r["reason"] == "changed")))
    print("[plan]   of which flagged STALE {:,}  (snapshot of a still-growing shard)"
          .format(sum(1 for r in rows if r["stale"])))
    print("[plan] wrote " + out)
    return 0


def do_send(a):
    rows = json.load(open(a.shiplist))
    mine = [r for i, r in enumerate(rows) if i % a.of == a.shard]
    print("[send] shard {}/{}: {} file(s), {:,.1f} GB".format(
        a.shard, a.of, len(mine), sum(r["bytes"] for r in mine) / 2 ** 30), flush=True)
    atos_must("mkdir -p {}".format(SHARDS))

    listfile = "/tmp/ship_{}_{}.txt".format(os.environ.get("SLURM_JOB_ID", "x"), a.shard)
    with open(listfile, "w") as f:
        for r in mine:
            f.write(r["path"] + "\n")
    t0 = time.time()
    # Whole files, never a random write across the network (§4). --partial so an
    # interrupted transfer resumes instead of restarting 90 GB.
    cmd = ["rsync", "-a", "--partial", "--files-from", listfile, "--no-relative",
           "-e", "ssh -o BatchMode=yes", "/", "{}:{}/".format(ATOS, SHARDS)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    el = time.time() - t0
    gb = sum(r["bytes"] for r in mine) / 2 ** 30
    print("[send] shard {} rc={} {:.0f}s {:.1f} GB {:.0f} MB/s".format(
        a.shard, p.returncode, el, gb, gb * 1024 / max(el, 1)), flush=True)
    if p.returncode != 0:
        print(p.stderr[-800:], file=sys.stderr)
    return p.returncode


def do_verify(a):
    """Hash ON ATOS and compare to the index. Uploaded is not verified."""
    rows = json.load(open(a.shiplist))
    want = {os.path.basename(r["path"]): r["sha256"] for r in rows}
    if a.all:
        cur = local_index()
        want = {os.path.basename(p): s
                for p, s in zip(cur.product_path, cur.product_sha256) if p}
    print("[verify] hashing {:,} file(s) on atos (8 cores, ~600 MB/s measured)"
          .format(len(want)), flush=True)

    names = "\n".join(want)
    rc, out, err = atos(
        "cd {} && printf '%s\\n' \"$(cat <<'EOF'\n{}\nEOF\n)\" | "
        "xargs -P 6 -n 1 sha256sum 2>/dev/null".format(SHARDS, names), timeout=14400)

    got = {}
    for line in out.splitlines():
        p = line.split(None, 1)
        if len(p) == 2:
            got[os.path.basename(p[1].strip())] = p[0].strip()

    ok = bad = missing = 0
    bads, miss = [], []
    for n, s in want.items():
        g = got.get(n)
        if g is None:
            missing += 1
            miss.append(n)
        elif g == s:
            ok += 1
        else:
            bad += 1
            bads.append(n)
    print("[verify] MATCH    {:,}".format(ok))
    print("[verify] MISMATCH {:,}  {}".format(bad, bads[:10]))
    print("[verify] MISSING  {:,}  {}".format(missing, miss[:10]))
    if bad:
        print("[verify] a mismatch means the source was rewritten DURING transfer, or the "
              "copy at rest is damaged. Re-run plan+send; both re-ship it.")
    rep = os.path.join(S6, "ship_verify.json")
    with open(rep, "w") as f:
        json.dump({"checked": len(want), "ok": ok, "mismatch": bads,
                   "missing": miss, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}, f, indent=1)
    print("[verify] wrote " + rep)
    return 0 if (bad == 0 and missing == 0) else 1


README = """# WaveNet NCF — consolidated ambient-noise corpus

One HDF5 per station under `shards/`, each the union of every campaign's contribution for
that station on a shared day grid anchored at 1970-01-01.

## THE INDEX IN `index/` IS PART OF THE ARCHIVE, NOT A DESCRIPTION OF IT

`index/stations.parquet` carries, per station: `product_sha256`, `product_bytes`, lat/lon,
date range, `days_any`/`days_Z`/`days_3c`, component slots, contributing campaigns, the
R-22 collision flag, whether coverage was DERIVED from samples, and the source sha256 and
mtime it was built from. `index/station_days.parquet` carries one row per
station-channel-day, admitted or excluded, with the reason and day index for every
exclusion.

**This is also how the archive grows.** A later sync diffs the current index against
`index/stations.parquet` on `product_sha256` and ships only the differing shards. Do not
replace this file by hand: it is the baseline that makes an incremental update possible,
and the previous archive on this NAS became un-growable precisely because its promised
manifest was never written.

## Read `stale`

Stations flagged `stale = true` were a correct snapshot of a shard that was still being
appended to when this release was cut. They are not wrong, they are incomplete, and a later
release replaces them. `releases/` records what each sync shipped.

## Numbers to quote

Use `days_3c` or `days_Z` summed over `stations.parquet`. Do NOT sum per-campaign rows from
`usable_days.csv` — that counts stations present in both campaigns twice and overstates the
three-component total by about 35%.
"""


def do_commit(a):
    rel = a.release or time.strftime("%Y%m%d_%H%M")
    atos_must("mkdir -p {} {}/releases".format(AINDEX, AROOT))
    # The index copy IS the baseline for every future incremental sync. If it does not
    # land, the next `plan` silently treats the archive as empty and re-ships 2 TB -- so a
    # failed upload here must stop the release, not be printed and walked past. The first
    # run of this function reported "release recorded" after every single upload had
    # failed, which is the same swallowed-return-code defect as the mkdir before it.
    failed = []
    for n in ("stations.parquet", "station_days.parquet", "index_manifest.json"):
        p = os.path.join(S6, n)
        if not os.path.exists(p):
            continue
        ok = put(p, "{}:{}/{}".format(ATOS, AINDEX, n))
        print("[commit] index/{} {}".format(n, "ok" if ok else "FAILED"))
        if not ok:
            failed.append(n)
    if failed:
        sys.exit("[commit] REFUSING to record a release: {} did not upload. The archive "
                 "index is the baseline for the next sync; without it the next plan "
                 "re-ships everything.".format(", ".join(failed)))

    rows = json.load(open(a.shiplist)) if a.shiplist and os.path.exists(a.shiplist) else []
    ver = {}
    vp = os.path.join(S6, "ship_verify.json")
    if os.path.exists(vp):
        ver = json.load(open(vp))
    man = json.load(open(os.path.join(S6, "index_manifest.json")))
    rec = {"release": rel, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "shipped_files": len(rows),
           "shipped_bytes": sum(r["bytes"] for r in rows),
           "stale_at_release": sorted(r["station"] for r in rows if r.get("stale")),
           "verify": {k: ver.get(k) for k in ("checked", "ok", "mismatch", "missing")},
           "index_digests": {k: man[k] for k in
                             ("stations_digest", "station_days_digest",
                              "stations_file_sha256", "station_days_file_sha256")},
           "totals": man["totals"]}
    tmp = os.path.join(S6, "release_{}.json".format(rel))
    with open(tmp, "w") as f:
        json.dump(rec, f, indent=2, sort_keys=True)
    ok_rel = put(tmp, "{}:{}/releases/{}.json".format(ATOS, AROOT, rel))

    rp = os.path.join(S6, "ARCHIVE_README.md")
    with open(rp, "w") as f:
        f.write(README)
    ok_readme = put(rp, "{}:{}/README.md".format(ATOS, AROOT))
    if not (ok_rel and ok_readme):
        sys.exit("[commit] release record or README did not upload -- not recording.")
    print("[commit] release {} recorded".format(rel))
    print(json.dumps(rec, indent=2, sort_keys=True)[:1200])
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--out")
    p.add_argument("--tmpdir", default="/tmp/s6ship")
    p.add_argument("--baseline", choices=["index", "atos"], default="index",
                   help="'index' trusts the archive's committed index (fast); 'atos' "
                        "hashes the archive itself (~1 h for 2 TB) and trusts nothing")
    p.set_defaults(func=do_plan)
    s = sub.add_parser("send")
    s.add_argument("--shiplist", required=True)
    s.add_argument("--shard", type=int, required=True)
    s.add_argument("--of", type=int, required=True)
    s.set_defaults(func=do_send)
    v = sub.add_parser("verify")
    v.add_argument("--shiplist", required=True)
    v.add_argument("--all", action="store_true",
                   help="verify EVERY product in the archive, not just this sync's")
    v.set_defaults(func=do_verify)
    c = sub.add_parser("commit")
    c.add_argument("--release")
    c.add_argument("--shiplist")
    c.set_defaults(func=do_commit)
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
