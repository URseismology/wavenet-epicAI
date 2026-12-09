━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 8 — NCF PRODUCTION RUN (FastMSPEC)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

**STATUS 2026-12-08: NOT STARTED. This document is the COSTING and the PLAN.**
Nothing is built. No cross-correlation has been computed by this pipeline — a grep for
correlation code across the acquisition tree still returns nothing, which is the gap this
stage closes. The product the project is named for.

Gated on nothing. Stage 5 closed 2026-12-07; Stage 7's index was built 2026-12-08.

---

HYPOTHESIS

  The index makes the run tractable. Day-major iteration over `day_jobs.parquet` reads the
  vertical corpus ONCE (518 GB rather than 86,433 GB), the hoisted multitaper transform
  removes the per-partner recomputation, and the remaining cost is the irreducible
  per-pair cross-spectrum. If that is true the whole corpus is a few hundred CPU-days, not
  a few thousand, and it is embarrassingly parallel over day chunks.

SETUP — WHAT IS ALREADY SETTLED, AND NOT TO BE RE-OPENED

  algorithm          FastMSPEC `compute_crosscorr_mtc_fastmspec` (PI, 2026-12-07)
  iteration          DAY-MAJOR with a pair mask
  ranking            time to completeness only; `dist_km` is a column, never a key
  windows            6 h, 50% overlap, **7 per day** (`floor(24/h)*2-1`)
  floor              none at build time; every floor is a QUERY on a column
  components         **Z-Z ONLY for the first run (PI, 2026-12-08).** `shared_days_3C` is
                     already in the table, so the full tensor never forces a rebuild.
  band               FULL. Band-limiting is the only lossy step and stays DEFERRED until
                     SNR(f) can be measured from real stacks.
  channel            open the ONE channel `day_jobs.channel` names for each (day, station).
                     A station's vertical channels are the same 1 Hz stream (Stage 7
                     ROUND 9); never read two for one station-day.
  hoist              VERIFIED BITWISE identical to the inline path, and re-runnable in
                     ~5 min (`stage7_mtm_verify.py`).

---

RESULTS — THE COST, MEASURED ON THE DENSEST REAL DAY (2026-12-08)

  `stage8_bench.py`, job 31684490, legacy BlueHive `debug`, 3m26s. It opens day 16,405
  (**2014-12-01, 262 active stations** — the corpus maximum), reads it day-major, hoists
  262 transforms and correlates a 200-pair sample, then costs every chunk from
  `day_jobs.parquet`'s own counts. **Nothing here is scaled from an aggregate** — the trap
  that predicted 7 hours for a station that took 3 minutes.

  1. THE THREE TERMS, AND ONE OF THEM IS EVERYTHING

       read        0.227 s per station-day      112 CPU-h     1.5%
       transform   0.258 s per station-day      128 CPU-h     1.7%
       correlate   0.173 s per PAIR-day       7,278 CPU-h    **96.8%**
       ------------------------------------------------------------
       TOTAL                                  **7,518 CPU-h = 313 CPU-days**

     The design worked: I/O and the multitaper transform together are 3.2% of the run.
     Everything that matters from here is the per-pair cross-spectrum.

  2. THE CHUNKS ARE EVEN, WHICH IS WHAT THE PARTITION WAS FOR

       per chunk (T=24)   min 309 · median 312 · **max 337 CPU-h**  — a 9% spread
       dense era (chunks starting >= 2005)   22 chunks, **6,862 CPU-h, 91% of the run**
       pre-2005                               2 chunks,    657 CPU-h

     Equal-pair-day chunking earns its keep here: chunk 0 covers 1976-2003 and chunk 4
     covers eleven months, and they are within 8% of each other in work.

     WALL CLOCK is then just total / concurrency, because days partition freely:

       24 tasks x 1 core    337 h   (the longest chunk)
       96 tasks x 1 core     78 h
       192 tasks x 1 core    39 h   — BH3 has sustained 260+ concurrent tasks

  3. *** THE WINDOW LENGTH IS 21,601 SAMPLES AND 21,601 IS PRIME. ***

     `build_windows` returns `win_length + 1` because the MATLAB it was translated from
     used an inclusive `pts_begin:pts_end` range. At 6 h / 1 Hz that is 21,601, which has
     no factors at all, so every FFT falls back to Bluestein — and the inner cross-spectrum
     takes two transforms of 2N = 43,202 per trace per pair.

       N = 21,601   prime                        fft(2N) on 7 traces   0.0343 s
       N = 21,600   2^5 x 3^3 x 5^2              fft(2N) on 7 traces   **0.0065 s**
                                                 -> **5.3x** on that term

     Propagated through the whole run (the taper term does not change):

       as written, N = 21,601     7,518 CPU-h
       with N = 21,600            **5,162 CPU-h**   — a 31% saving, ~2,350 CPU-hours

     *** THIS IS A DECISION, NOT AN OPTIMISATION, AND IT IS THE PI'S. *** Dropping the
     sample is a deviation from the reference implementation, and the project's own
     verification harness compares against that reference. It must be validated against
     Octave before it is adopted, not simply taken because it is faster.

  4. THE ADAMA RUN IS AN INDEPENDENT CHECK, AND IT AGREES

     `/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/` holds a completed FastMSPEC
     production run: 380 station pairs x 4 techniques, with per-pair runtime and a recorded
     error against MATLAB.

       technique       n     runtime median      p90      dispersion converged
       FastMspec      380        863 s        1,449 s          26.1%
       MspecBestK     380        889 s        1,376 s          26.3%
       Mspec          380      2,067 s        2,676 s          15.3%
       single-taper   380        396 s          714 s           0.0%

     THE HOIST SHOWS UP IN THE COMPARISON. ADAMA's FastMspec is 863 s at a median
     `coh_num` of 4,590 traces = **0.188 s per trace**, computed inline. Ours is 0.173 s
     per pair-day of 7 traces = **0.0247 s per trace** — **7.6x faster**, on the same
     cluster and the same code path. That is very close to what the structure predicts: the
     inline path recomputes 2 x r = 28 taper FFTs per trace that the hoist does once per
     station. Two independent measurements of the hoist now agree it is worth roughly an
     order of magnitude in production.

     *** AND IT CORRECTS THE ACCURACY BAR WE WOULD OTHERWISE HAVE QUOTED. *** FastMSPEC's
     README reports agreement with an independent Octave run of **3.9e-6** — for ONE pair
     (SA53/SA58). Across ADAMA's 363 pairs the Python-vs-MATLAB relative L2 is:

       median 1.76e-3 · p90 2.62e-2 · **max 1.87e-1**

     That is ~450x looser than the headline at the median and 19% in the worst case. Any
     Stage 8 verification bar must be set against this distribution, not against the
     README's single pair.

     A SEPARATE WARNING, AND IT IS NOT ABOUT STAGE 8. ADAMA's dispersion picker converged
     on only **26%** of FastMspec pairs. That is a downstream problem — these are real NCFs
     and the picking failed — and it will be inherited by whatever consumes our stacks.
     Worth knowing before anyone budgets for dispersion curves.

  5. THE STORAGE IS NOT A CONSTRAINT

       stacks, one-sided complex64, full band        24.4 GB for 282,481 pairs
       partials at T=24                              78.9 GB total, 3.3 GB per task
       scratch headroom                              ~6.6 TB

---

DECISION — to be filled when the pilot has run. Nothing is decided yet.

OPEN QUESTIONS FOR PI

  1. *** THE WINDOW LENGTH. 21,601 (as the reference does it) or 21,600 (31% cheaper)? ***
     Must be validated against Octave either way. Result 3.
  2. Verification bar for the pilot — ADAMA's median 1.76e-3 against MATLAB is the honest
     reference, not the README's 3.9e-6. Result 4.
  3. Concurrency: 24 chunks is the index's partition, but the run is free to use 96 or 192.
     More tasks means more partial-stack merge volume (223 GB at T=96, measured in Stage 7
     ROUND 7). Nothing forces a choice yet.

---

THE PLAN — THREE STEPS, AND THE FIRST TWO ARE SMALL

  STEP 1  THE ENGINE, PROVEN AGAINST A KNOWN ANSWER
    Build the day-major driver: read `day_jobs` for a chunk, open the named channel per
    station-day, hoist the transform, correlate the pairs in `pairs.parquet`, accumulate
    into one contiguous `float32[n_pairs, n_lags]`, write `coh_num` AND
    `coh_num_effective`.
    VERIFY on the five Stage 5 pairs, which already returned fundamental-mode Rayleigh at
    3.73-4.05 km/s (161 km SNR 93.2 · 409 km 59.2 · 3,751 km 36.1 · 3,590 km 7.9 ·
    18,348 km 3.0). Hitting those is the exit test, not "it ran".
    est: hours. Output under `run/`, never a production root.

  STEP 2  ONE CHUNK END TO END
    A dense-era chunk — they are ~310-340 CPU-h each and carry the 262-station peak day.
    This is where the partial-stack merge is proven and the cost model is checked against
    reality. Do NOT estimate the full run from step 1.
    exit: the chunk's partials merge to the same stack as a serial re-run of a few pairs.

  STEP 3  THE FULL RUN
    Only after step 2 produces a measured number.

---

CARRIED FORWARD — recorded machine-readably in
`run/stage7_index/current/stage7_manifest.json` under `stage8_requirements`

  * `coh_num_effective` beside FastMSPEC's raw `coh_num`, every pair. An empty day
    contributes nothing to `coh_sum` but still increments `coh_num`, so the normalised
    stack is biased low — 5.00% corpus-wide, p99 93.9%. Accumulate
    `fill_a * fill_b * windows` from `day_jobs.fill`; no shard needs reopening.
  * Open `day_jobs.channel`, one vertical channel per station-day.
  * Resample the 22 off-rate stations (exactly 125/124 Hz) ON READ via `needs_resample`.
    Never rewrite a shard.
  * The 4 stations off by <= 20 ppm need a dt TOLERANCE, not a resample.
  * Fix the day order within a chunk and the chunk order in the merge. Both are already
    determined: `day_jobs` is sorted by (day_index, station) and `chunk` is a pure function
    of the corpus.
  * `not_earth.py` is the single definition of non-terrestrial stations. Import it.
