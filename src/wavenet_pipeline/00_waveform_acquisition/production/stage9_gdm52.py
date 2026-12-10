#!/usr/bin/env python
"""A PER-PATH phase AND group reference from GDM52, via Ekstrom's own path integration.

    stage9_gdm52.py build --out DIR --sample sample.json      # curves for a sample's pairs
    stage9_gdm52.py check --out DIR                           # known-good against the author's

WHY THIS REPLACES THE 1-D REFERENCE. Stage 9's first reference layer was two 1-D CPS models
(continental and oceanic) and the spread between them -- 3.2-3.9% in phase velocity over
50-200 s -- was taken as the reference error. That number is what made the phase axis
inadmissible beyond 6,600 km, i.e. for 72.69% of the corpus. It was an honest estimate of a
GLOBAL AVERAGE curve's error and the wrong quantity for a *path*: a great-circle path has a
specific, modellable average, and a 1-D model is not an estimate of it.

GDM52 (Ekstrom 2011, GJI, doi:10.1111/j.1365-246X.2011.05225.x) is a global model of
fundamental-mode Love and Rayleigh dispersion, 25-250 s, derived from phase anomalies measured
on 2000-2009 global data. Its distribution includes a FORTRAN program that evaluates the model
*along a path* rather than at a point, which is exactly the integral a two-station measurement
samples:

    GDM52_dispersion   option 77  toggle Love <-> Rayleigh
                       option  6  "Dispersion for a path (full)"  -- source then receiver
                       option 99  quit
    output             100 frequencies, 4-40 mHz (250-25 s), appended to GDM52_dispersion.out
                       columns: f(mHz)  c(PREM)  c  dc(%)  U(PREM)  U  dU(%)

*** IT RETURNS BOTH PHASE AND GROUP, PER PATH. *** That is the part that changes the protocol
rather than just improving a number. Stage 9's group axis had no per-path prior at all, so the
FTAN ridge could be measured but not checked against anything except itself; now it can.
And the phase reference is an integrated path average including azimuthal anisotropy for
Rayleigh, which is the quantity the Bessel analysis actually needs.

KNOWN-GOOD, AND IT IS THE AUTHOR'S OWN (rule 14 / clause T4). `check` reruns the distributed
`sample2.s` -- Rayleigh dispersion for the path (33N,44E) -> (55N,66E), the paper's Fig. 19 --
and compares against the shipped `GDM52_dispersion_sample2.out`. On axon-1 and on BlueHive3
the result is identical on every one of 103 lines except one last digit of a derived
percentage (-8.237 vs -8.236, i.e. 1e-5 relative, a compiler rounding difference in a column
this module does not read). The `c` and `U` columns, which are the ones used, match exactly.

ONE SESSION, MANY PATHS. The program appends to its output file within a session, so every
pair in a sample is evaluated by one process: `77`, then `6` + two coordinate lines per pair,
then `99`. Blocks are split on the `Dispersion for a path:` header.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
GDM52_DIR = os.environ.get("WAVENET_GDM52_DIR", os.path.join(HERE, "stage9_data", "gdm52"))
BINARY = os.path.join(GDM52_DIR, "GDM52_dispersion")

# The model files are read from the CURRENT DIRECTORY by the FORTRAN, and the output file is
# `GDM52_dispersion.out` in the current directory, overwritten per session. So every run
# happens in a scratch directory that symlinks the model files in -- never in GDM52_DIR
# itself, where two concurrent array tasks would overwrite each other's output. That is the
# same one-writer discipline `lockutil` enforces for shards, applied to a 2011 FORTRAN
# program that has no idea it is being called from a job array.
MODEL_FILES = ("RAYL_320_80_32000_8000.disp", "LOVE_400_100.disp")


class Gdm52Error(RuntimeError):
    pass


def _run_session(requests, wave="rayleigh"):
    """requests: [(lat1, lon1, lat2, lon2), ...] -> list of parsed blocks, same order."""
    if not os.path.exists(BINARY):
        raise Gdm52Error("GDM52_dispersion is not built at {}. Compile it with "
                         "`gfortran -ffixed-line-length-132 -std=legacy -w "
                         "GDM52_dispersion.f -o GDM52_dispersion`.".format(BINARY))
    lines = []
    if wave == "rayleigh":
        lines.append("77")                 # the model loaded first is LOVE; 77 toggles
    for la1, lo1, la2, lo2 in requests:
        lines += ["6", "{:.4f} {:.4f}".format(la1, lo1), "{:.4f} {:.4f}".format(la2, lo2)]
    lines.append("99")
    stdin = "\n".join(lines) + "\n"

    with tempfile.TemporaryDirectory(prefix="gdm52_") as tmp:
        for f in MODEL_FILES:
            src = os.path.join(GDM52_DIR, f)
            if not os.path.exists(src):
                raise Gdm52Error("missing GDM52 model file {}".format(src))
            os.symlink(src, os.path.join(tmp, f))
        p = subprocess.run([BINARY], cwd=tmp, input=stdin, capture_output=True, text=True)
        out = os.path.join(tmp, "GDM52_dispersion.out")
        if not os.path.exists(out):
            raise Gdm52Error("GDM52_dispersion wrote no output.\nstdout:\n{}\nstderr:\n{}"
                             .format(p.stdout[-2000:], p.stderr[-2000:]))
        with open(out) as fh:
            text = fh.read()
    return _parse(text)


def _parse(text):
    """Split the appended output into one block per path and read the numeric table."""
    blocks, cur = [], None
    for line in text.splitlines():
        if line.startswith("Dispersion for a path:"):
            if cur is not None:
                blocks.append(cur)
            cur = {"header": line.strip(), "rows": []}
            continue
        if cur is None:
            continue
        parts = line.split()
        if len(parts) == 7:
            try:
                cur["rows"].append([float(x) for x in parts])
            except ValueError:
                continue          # the column header line
    if cur is not None:
        blocks.append(cur)
    out = []
    for b in blocks:
        a = np.array(b["rows"])
        if a.size == 0:
            raise Gdm52Error("a path block parsed to zero rows: {}".format(b["header"]))
        out.append({"header": b["header"], "f_mhz": a[:, 0], "c_prem": a[:, 1],
                    "c_kms": a[:, 2], "dc_pct": a[:, 3], "U_prem": a[:, 4],
                    "U_kms": a[:, 5], "dU_pct": a[:, 6]})
    return out


def path_curves(requests, wave="rayleigh"):
    """One (c, U) curve per request, in order. Raises rather than silently returning fewer."""
    blocks = _run_session(requests, wave=wave)
    if len(blocks) != len(requests):
        raise Gdm52Error("asked for {} paths and parsed {} blocks -- refusing to guess which "
                         "is which".format(len(requests), len(blocks)))
    return blocks


class PathReference(object):
    """Same interface as `stage9_reference.Reference`, but for ONE path.

    Periods ascend; the program emits ascending FREQUENCY, so the arrays are reversed once
    here rather than at every call site.
    """

    __slots__ = ("model", "T", "c", "U", "header")

    def __init__(self, block, model="GDM52"):
        T = 1000.0 / block["f_mhz"]            # mHz -> s
        o = np.argsort(T)
        self.model = model
        self.header = block["header"]
        self.T, self.c, self.U = T[o], block["c_kms"][o], block["U_kms"][o]

    def c_of_T(self, T):
        return np.interp(T, self.T, self.c, left=np.nan, right=np.nan)

    def U_of_T(self, T):
        return np.interp(T, self.T, self.U, left=np.nan, right=np.nan)

    def c_of_f(self, f):
        f = np.asarray(f, dtype=float)
        out = np.full(f.shape, np.nan)
        ok = f > 0
        out[ok] = self.c_of_T(1.0 / f[ok])
        return out

    def seislib_ref_curve(self, fmin, fmax, n=200):
        f = np.linspace(fmin, fmax, n)
        return np.column_stack([f, self.c_of_f(f)])


def cmd_check(a):
    """Reproduce the author's own distributed sample -- the known-good for this instrument."""
    os.makedirs(a.out, exist_ok=True)
    ref_path = os.path.join(GDM52_DIR, "GDM52_dispersion_sample2.out")
    blocks = path_curves([(33.0, 44.0, 55.0, 66.0)])
    want = _parse(open(ref_path).read())
    got, exp = blocks[0], want[0]
    dc = float(np.max(np.abs(got["c_kms"] - exp["c_kms"])))
    dU = float(np.max(np.abs(got["U_kms"] - exp["U_kms"])))
    ok = dc == 0.0 and dU == 0.0
    print("GDM52 path sample2 (33N,44E)->(55N,66E), Rayleigh, {} rows".format(got["c_kms"].size))
    print("  max |dc| = {:.3e} km/s   max |dU| = {:.3e} km/s   -> {}".format(
        dc, dU, "EXACT" if ok else "DIFFERS"))
    res = {"rows": int(got["c_kms"].size), "max_abs_dc_kms": dc, "max_abs_dU_kms": dU,
           "verdict": "PASS" if ok else "FAIL"}
    with open(os.path.join(a.out, "gdm52_check.json"), "w") as f:
        json.dump(res, f, indent=2)
    print("VERDICT:", res["verdict"])
    return 0 if ok else 1


def cmd_build(a):
    """Per-path curves for every pair in a sample, plus the comparison against the 1-D models.

    The comparison is the point: it replaces Stage 9's ASSUMED 3.5% reference error with a
    measured per-path one, and the admissible distance scales as 1/that.
    """
    import pandas as pd
    import stage9_reference as S9R
    os.makedirs(a.out, exist_ok=True)
    sample = json.load(open(a.sample))["sample"]
    stations = pd.read_parquet(a.stations, columns=["station", "latitude", "longitude"])
    pos = {r.station: (float(r.latitude), float(r.longitude))
           for r in stations.itertuples() if np.isfinite(r.latitude)}

    reqs, keep = [], []
    for c in sample:
        if c["sta_a"] not in pos or c["sta_b"] not in pos:
            print("  no coordinates for {} - {}; skipped".format(c["sta_a"], c["sta_b"]))
            continue
        la1, lo1 = pos[c["sta_a"]]
        la2, lo2 = pos[c["sta_b"]]
        reqs.append((la1, lo1, la2, lo2))
        keep.append(c)
    blocks = path_curves(reqs)

    refs = S9R.load_references()
    cont, ocean = refs["continental"], refs["oceanic"]
    T = np.array([50.0, 75.0, 100.0, 150.0, 200.0])
    rows = []
    for c, blk, rq in zip(keep, blocks, reqs):
        pr = PathReference(blk)
        cg, ug = pr.c_of_T(T), pr.U_of_T(T)
        cc, co = cont.c_of_T(T), ocean.c_of_T(T)
        row = {"pair_id": c["pair_id"], "sta_a": c["sta_a"], "sta_b": c["sta_b"],
               "decile": c["decile"], "dist_km": c["dist_km"],
               "lat1": rq[0], "lon1": rq[1], "lat2": rq[2], "lon2": rq[3],
               "periods_s": [float(x) for x in T],
               "c_gdm52": [float(x) for x in cg], "U_gdm52": [float(x) for x in ug],
               "c_continental": [float(x) for x in cc],
               "c_oceanic": [float(x) for x in co],
               "rel_1d_cont_vs_gdm52": [float(x) for x in np.abs(cc - cg) / cg],
               "rel_1d_ocean_vs_gdm52": [float(x) for x in np.abs(co - cg) / cg],
               "tilt_gdm52": float(np.log(cg[-1] / cg[0])),
               "tilt_continental": float(np.log(cc[-1] / cc[0])),
               "header": blk["header"]}
        rows.append(row)

    # The two numbers the protocol actually needs.
    lev = np.array([r["rel_1d_cont_vs_gdm52"] for r in rows])
    tilt_err = np.array([abs(r["tilt_continental"] - r["tilt_gdm52"]) for r in rows])
    summary = {
        "n_paths": len(rows),
        "level_err_1d_vs_gdm52_median": float(np.median(lev)),
        "level_err_1d_vs_gdm52_p90": float(np.percentile(lev, 90)),
        "level_err_1d_vs_gdm52_max": float(np.max(lev)),
        "tilt_err_1d_vs_gdm52_median": float(np.median(tilt_err)),
        "tilt_err_1d_vs_gdm52_max": float(np.max(tilt_err)),
        "spread_of_gdm52_path_curves_at_T": {
            "{:.0f}s".format(t): float(np.std([r["c_gdm52"][i] for r in rows])
                                       / np.mean([r["c_gdm52"][i] for r in rows]))
            for i, t in enumerate(T)},
    }
    print("\n{} paths".format(len(rows)))
    print("  1-D continental vs GDM52 per-path, LEVEL: median {:.2%}  p90 {:.2%}  max {:.2%}"
          .format(summary["level_err_1d_vs_gdm52_median"],
                  summary["level_err_1d_vs_gdm52_p90"],
                  summary["level_err_1d_vs_gdm52_max"]))
    print("  1-D continental vs GDM52 per-path, TILT (ln c200 - ln c50): median {:.2%} "
          " max {:.2%}".format(summary["tilt_err_1d_vs_gdm52_median"],
                               summary["tilt_err_1d_vs_gdm52_max"]))
    print("  path-to-path spread of GDM52 itself: " + ", ".join(
        "{} {:.2%}".format(k, v) for k, v in
        summary["spread_of_gdm52_path_curves_at_T"].items()))
    print("\n   dec        dist_km   c(50s)  c(200s)  U(50s)  U(200s)   1-D level err")
    for r in rows:
        print("  {:>3}  {:>12,.0f}   {:>6.3f}  {:>6.3f}  {:>6.3f}  {:>6.3f}   {:>12.2%}"
              .format(r["decile"], r["dist_km"], r["c_gdm52"][0], r["c_gdm52"][-1],
                      r["U_gdm52"][0], r["U_gdm52"][-1],
                      float(np.median(r["rel_1d_cont_vs_gdm52"]))))

    out = {"summary": summary, "paths": rows}
    p = os.path.join(a.out, "gdm52_paths.json")
    with open(p, "w") as f:
        json.dump(out, f, indent=2, sort_keys=True, default=str)
    print("\n-> {}".format(p))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_check)
    s = sub.add_parser("build")
    s.add_argument("--out", required=True)
    s.add_argument("--sample", required=True)
    s.add_argument("--stations", default="/scratch/tolugboj_lab/wavenet_ncf_production_v2/"
                                         "stage6/stations.parquet")
    s.set_defaults(fn=cmd_build)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
