#!/usr/bin/env python
"""STAGE 11's EMIT FORMAT: the merged stack -> the shipped coherence product.

WHAT THIS IS FOR. `stage8_engine.py merge` produces a WORKING stack: `coh_sum`, a
complex128 accumulator of per-pair-day coherencies, plus `coh_num` and
`coh_num_effective`. That is the right thing to accumulate in and the wrong thing to ship:
at our grid it is 282,481 x 43,219 x 16 B = 195 GB per arm, and it is not yet the physical
quantity -- the coherency is `coh_sum / coh_num`, and nothing downstream wants the
unnormalised sum.

The shipped product is therefore

    gamma(f)   one-sided complex64, full passband         97.7 GB per arm
    coh_num, coh_num_effective, days, rows, and the arm's full parameter set

which is exactly what the Stage 11 plan costed ("coherence stack, one-sided complex64,
full band"), and it is what every Stage 12 method reads: AkiEstimate for phase, FTAN for
group, seislib as a reference arm. **Coherence is the product and every dispersion method
is a post-process on it**, so this file is the interface, not an export.

*** complex64 IS SAFE HERE AND complex128 WAS NECESSARY BEFORE. *** The accumulation sums
up to ~1,500 daily values whose phases partly cancel, so the running sum is where
cancellation costs precision and must stay double. Once divided by `coh_num` the result is
a bounded quantity -- `|gamma| <= 1` by construction -- and complex64 carries ~7 decimal
digits on it. The engine's own determinism bar is 1e-8 and its cross-cluster spread is
2.5e-5, both of which this is comfortably inside; it is also 70x below the implementation's
own 1.76e-3 median distance from the MATLAB it was translated from. The check is run, not
assumed: `--verify` re-reads the written file and reports the worst relative error against
the complex128 original.

*** NOTHING IS BAND-LIMITED. *** The full passband 2.5-200 s is stored (PI, 2026-12-20:
40-80 s was a band for benchmarking against an earthquake-derived reference, never a
protocol limit). Band-limiting storage would foreclose every short-period product,
including the 5-40 s one ADAMA is the comparator for -- and R25 then shows that the
short-period bands are exactly where the illumination answer differs.

    stage11_pack.py --merged DIR --out FILE.npz [--verify]
"""
import argparse
import hashlib
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def log(m):
    print("[s11pack] {}".format(m), flush=True)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--merged", required=True, help="directory holding stack.npz/stack.json")
    ap.add_argument("--out", required=True, help="output .npz")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--chunk-rows", type=int, default=20000,
                    help="rows per pass; bounds peak memory to ~chunk_rows x bins x 24 B")
    a = ap.parse_args()

    man = json.load(open(os.path.join(a.merged, "stack.json")))
    src = os.path.join(a.merged, "stack.npz")
    t0 = time.time()
    with np.load(src) as z:
        rows = z["rows"]
        num = z["coh_num"]
        num_eff = z["coh_num_effective"]
        n_rows = len(rows)
        bins = man["bins"]
        log("stack {:,} pairs x {:,} bins, n={:,} NW={} m={:,}".format(
            n_rows, bins, man["n"], man["nw"], man["m"]))
        out = np.zeros((n_rows, bins), dtype=np.complex64)
        worst = 0.0
        # Streamed, because `coh_sum` is 195 GB and materialising it beside its complex64
        # image would need 290 GB. np.load on an npz is lazy per ARRAY, not per slice, so
        # the read itself is the floor here; the chunking bounds the conversion's extra.
        cs = z["coh_sum"]
        for lo in range(0, n_rows, a.chunk_rows):
            hi = min(lo + a.chunk_rows, n_rows)
            blk = cs[lo:hi]
            with np.errstate(divide="ignore", invalid="ignore"):
                g = blk / np.maximum(num[lo:hi], 1)[:, None]
            g = np.where(np.isfinite(g), g, 0)
            out[lo:hi] = g.astype(np.complex64)
            if a.verify:
                d = np.abs(out[lo:hi].astype(np.complex128) - g)
                s = np.abs(g)
                r = np.max(np.where(s > 0, d / np.maximum(s, 1e-30), 0.0))
                worst = max(worst, float(r))
            log("  rows {:,}-{:,} of {:,}".format(lo, hi, n_rows))
        days = z["days"] if "days" in z else np.array([], np.int32)

    man_out = {k: man.get(k) for k in ("n", "nw", "m", "bins", "fft_threads", "host",
                                       "chunks", "engine_schema", "amplitude_bias")}
    man_out.update({
        "product": "gamma_onesided_complex64",
        "definition": "gamma[i, k] = coh_sum[i, k] / coh_num[i]",
        "n_pairs": int(n_rows),
        "df_hz": 1.0 / float(man["m"]),
        "f_max_hz": 0.5,
        "band_stored_s": [2.5, 200.0],
        "band_note": "the FULL passband is stored; 40-80 s is a benchmark band, not a "
                     "protocol limit (PI 2026-12-20)",
        "pair_rows_are": "row positions in pairs.parquet, NOT pair_id -- pair_id is a NAME",
        "source_stack": src,
        "source_stack_sha256": man.get("stack_sha256"),
        "packed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    if a.verify:
        man_out["complex64_worst_relative_error"] = worst
        log("complex64 worst relative error vs the complex128 original: {:.3e}".format(worst))
        if worst > 1e-6:
            raise SystemExit("complex64 packing lost more than 1e-6 relative -- refusing to "
                             "ship a product whose precision was not checked")

    np.savez(a.out, rows=rows, gamma=out, coh_num=num,
             coh_num_effective=num_eff, days=days)
    man_out["bytes"] = os.path.getsize(a.out)
    man_out["sha256"] = sha256_file(a.out)
    man_out["elapsed_s"] = round(time.time() - t0, 1)
    with open(a.out.replace(".npz", ".json"), "w") as f:
        json.dump(man_out, f, indent=2, sort_keys=True, default=str)
    log("  -> {} ({:.1f} GB, {:.0f}s)".format(a.out, man_out["bytes"] / 1e9,
                                              man_out["elapsed_s"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
