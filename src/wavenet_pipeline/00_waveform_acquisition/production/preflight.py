#!/usr/bin/env python
"""Preconditions that REFUSE, for the rules that can be mechanised.

WHY THIS FILE EXISTS. Every rule that has held on this project was compiled into tooling;
every rule that was violated lived only in prose. On 2026-12-05 the testing policy -- "a
test never RUNS inside production" -- was broken by the session that had quoted it hours
earlier, which wrote 5.8 GB of test output into the production root. Not from disagreement:
it simply was not in the path of anything that ran. That is rule 4 turned on the rule-set
itself, and a document is not a forcing function.

HOW THIS DIFFERS FROM THE DOCS. A doc is read by whoever chooses to. This runs for every
invocation, cannot be omitted silently, and returns the same verdict regardless of how the
caller feels about what a directory "is" -- the violation above came from reading
`stage6/` as a working area rather than as production, and a path check has no opinions.

WHAT IT DELIBERATELY DOES NOT DO. Roughly half the rules are judgment and cannot be
mechanised: rule 11 (audit your own diff first), rule 16's five conditions, clause T1
(fail the smallest unit that isolates the defect). Those stay prose. Pretending a checker
enforces them would be worse than leaving them unenforced, because it would imply cover
that does not exist.

FAILING CLOSED, AND CROSSING DELIBERATELY. Every check raises by default. A crossing is
allowed but must be NAMED and is recorded in the returned report, never a bare skip flag --
`WAVENET_PREFLIGHT_ALLOW="test_outside_production,bounded_window"`. A rule may be crossed
when a principle or a T-clause says so, provided the crossing is recorded (PRINCIPLES.md).

    from preflight import preflight
    report = preflight(out_dir=..., kind="test")     # raises PreflightError on violation
"""
import hashlib
import os
import shutil
import sys

# Roots whose contents a release would ship. Anything written under one of these is
# production, whatever the subdirectory is called.
PRODUCTION_ROOTS = (
    "/scratch/tolugboj_lab/wavenet_ncf_production",
    "/scratch/tolugboj_lab/wavenet_ncf_production_v2",
)
# Where speculative work belongs instead (testing policy, SCRATCH_LAYOUT.md).
RUN_ROOT = "/scratch/tolugboj_lab/wavenet_ncf/run"


class PreflightError(RuntimeError):
    pass


def _allowed():
    raw = os.environ.get("WAVENET_PREFLIGHT_ALLOW", "")
    return {x.strip() for x in raw.split(",") if x.strip()}


def _check(name, ok, message, report):
    if ok:
        report["passed"].append(name)
        return
    if name in _allowed():
        # Recorded, not silent: the result JSON will carry the crossing and its reason.
        report["crossed"].append({"check": name, "would_have_said": message})
        return
    report["failed"].append({"check": name, "message": message})


def test_outside_production(out_dir, report):
    """Testing policy rule 1. A test never RUNS inside production.

    Resolves symlinks before comparing, because a path can reach a production root without
    naming it. The comparison is on path components, so `.../wavenet_ncf_production_v2x`
    is not treated as being inside `.../wavenet_ncf_production_v2`.
    """
    real = os.path.realpath(out_dir)
    for root in PRODUCTION_ROOTS:
        r = os.path.realpath(root)
        if real == r or real.startswith(r + os.sep):
            _check("test_outside_production", False,
                   "test output {} resolves inside the production root {}. Put it under "
                   "{}/TEST_<name>_<date>/ instead (SCRATCH_LAYOUT.md, testing policy "
                   "rule 1).".format(real, r, RUN_ROOT), report)
            return
    _check("test_outside_production", True, "", report)


def bounded_window(report):
    """Rule 13. Bound the test, not the dataset.

    An unbounded canary once pulled 32 GB to answer a question five days of data settle.
    """
    ok = bool(os.environ.get("WAVENET_START") and os.environ.get("WAVENET_END")) or \
        bool(os.environ.get("WAVENET_DAY_START") and os.environ.get("WAVENET_DAY_END"))
    _check("bounded_window", ok,
           "a test run needs an explicit window: set WAVENET_START/WAVENET_END (or "
           "WAVENET_DAY_START/END), taken from the discovery manifest's real epochs "
           "rather than guessed (rule 13).", report)


def environment(report):
    """Rule 9. Prove the environment, not just the code.

    These are the environment facts that have actually broken runs here, so they are
    asserted rather than assumed: the scheduler client must be reachable (under
    `--export=NONE` a job can start without the SLURM bin dir, and the first live R-26
    lock test died on exactly that), and the HDF5 stack must import.
    """
    _check("environment.squeue", shutil.which("squeue") is not None,
           "squeue is not on PATH. Under --export=NONE a job can start without the SLURM "
           "bin dir, which makes every liveness check unable to verify rather than "
           "refusing (rule 9).", report)
    try:
        import h5py  # noqa: F401
        import numpy  # noqa: F401
        ok, why = True, ""
    except Exception as e:
        ok, why = False, "{}: {}".format(type(e).__name__, e)
    _check("environment.h5py", ok,
           "the HDF5 stack does not import in this environment ({}). A double conda "
           "activation breaks pkg_resources in exactly this way (rule 9).".format(why),
           report)


def code_provenance(code_dir, report):
    """Rule 10. Isolate changed code so drift is a diff, not an argument.

    Does not refuse -- it STAMPS. The checksum of the tree actually executing goes into
    the report and from there into the result, so "which code produced this shard" is
    answerable from the artifact rather than inferred from mtimes (R-8).
    """
    h = hashlib.sha256()
    for name in sorted(os.listdir(code_dir)):
        if not name.endswith(".py"):
            continue
        p = os.path.join(code_dir, name)
        try:
            with open(p, "rb") as f:
                h.update(name.encode())
                h.update(f.read())
        except OSError:
            continue
    report["code_sha256"] = h.hexdigest()
    report["code_dir"] = code_dir


def preflight(out_dir=None, kind="production", code_dir=None, raise_on_fail=True):
    """Run the checks appropriate to `kind` and refuse unless everything passed.

    kind="test"        a speculative run: must sit outside production and be bounded
    kind="production"  a campaign run: environment only
    """
    report = {"kind": kind, "passed": [], "failed": [], "crossed": []}
    environment(report)
    if kind == "test":
        if out_dir:
            test_outside_production(out_dir, report)
        bounded_window(report)
    if code_dir:
        code_provenance(code_dir, report)

    if report["failed"] and raise_on_fail:
        lines = ["preflight REFUSED ({} check(s) failed):".format(len(report["failed"]))]
        for f in report["failed"]:
            lines.append("  [{}] {}".format(f["check"], f["message"]))
        lines.append("To cross a check deliberately, name it: "
                     "WAVENET_PREFLIGHT_ALLOW={}".format(
                         ",".join(f["check"] for f in report["failed"])))
        lines.append("The crossing is then recorded in the result, not skipped silently.")
        raise PreflightError("\n".join(lines))
    return report


def main():
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Run Wavenet preconditions and refuse on "
                                             "violation. Exit 0 = may proceed.")
    ap.add_argument("--out-dir")
    ap.add_argument("--kind", default="production", choices=["production", "test"])
    ap.add_argument("--code-dir")
    a = ap.parse_args()
    try:
        rep = preflight(out_dir=a.out_dir, kind=a.kind, code_dir=a.code_dir)
    except PreflightError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(json.dumps(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
