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

  3b. *** PADDING TO A POWER OF TWO IS NOT AVAILABLE. ANSWERED 2026-12-08 (PI asked). ***
      `stage8_fftlen.py`, job 31684796, legacy BH `debug`.

      THE CODE CONTAINS NO PADDING LOGIC AT ALL -- no `next_fast_len`, no `nextpow2`, no
      power-of-two anywhere in the FastMSPEC tree. Every FFT length is either the window
      length `n` or `l = 2n`. That is not an oversight; it is forced:

        m = n
        l = m * ceil(2n/m)            -> 2n, always, since m == n
        ...
        if l > m: z0 = z0[0 :: l//m]  <-- THE CONSTRAINT

      `z0[0::l//m]` is a DECIMATION IN FREQUENCY: taking every (l/m)-th bin of an l-point
      grid yields the m-point grid **only when l is an exact multiple of m**. At l = 65,536
      and m = 21,601, `l//m` is 3, and bins 0, 3, 6 ... are the frequencies 0, 3/65536,
      6/65536 ..., which are not k/21,601 for any k. And the taper term `fft(sx, n=n)` is a
      length-n DFT by definition, which cannot be padded without moving the grid at all.

      A power of two is a multiple of n only when n is itself a power of two, and
      n = hours*3600 (+1) never is -- checked for 3, 4, 6, 8 and 12 h windows.

      DEMONSTRATED, NOT JUST ARGUED (rule 14, both directions):

        l = 2n   = 43,202   rel L2 against the shipped function   **0.000e+00**
        l = pow2 = 65,536   rel L2 against the shipped function   **1.386e+00**  <- garbage

      **So padding is not a lever. The window length is the only one.**

  3. *** THE WINDOW LENGTH IS 21,601 SAMPLES AND 21,601 IS PRIME. ***

     `build_windows` returns `win_length + 1` because the MATLAB it was translated from
     used an inclusive `pts_begin:pts_end` range. At 6 h / 1 Hz that is 21,601, which has
     no factors at all, so every FFT falls back to Bluestein — and the inner cross-spectrum
     takes two transforms of 2N = 43,202 per trace per pair.

       N = 21,601   prime                        fft(2N) on 7 traces   0.0343 s
       N = 21,600   2^5 x 3^3 x 5^2              fft(2N) on 7 traces   **0.0065 s**
                                                 -> **5.3x** on that term

     MEASURED END TO END, not propagated — the first estimate here said 31% because it
     only counted the 2N transform. The length-n taper FFT is Bluestein too:

       per pair-day, isolated   n=21,601  0.1033 s     n=21,600  0.0374 s   **2.76x**
       per pair-day, real data  (inline, 420 traces, CI.ISA-CI.VTV)         **2.51x**

       as written, N = 21,601     7,518 CPU-h
       with N = 21,600            **~3,100 CPU-h**   — a saving of ~4,400 CPU-hours,
                                                       roughly 59% of the whole run

  3c. *** AND IT DOES NOT CHANGE THE ANSWER. Correctness checked on real data. ***
      `stage8_winlen_check.py`, job 31684815. CI.ISA - CI.VTV (160.8 km), the 60
      highest-fill shared days from the corpus, stacked BOTH ways:

        n = 21,601   SNR 746.12   peak at 55.0 s = 2.92 km/s   126.9 s
        n = 21,600   SNR 749.24   peak at 55.0 s = 2.92 km/s    50.5 s

        pearson r between the two stacks   **0.998065**
        lag offset                         **0 samples**
        peak-lag difference                **0.0 s**
        relative L2                        6.23e-02

      The arrival, the velocity and the SNR are the same. They cannot be bitwise equal —
      a different N is a different frequency grid and a different Slepian basis — so the
      question was only ever whether the NCF anyone would interpret is the same one, and
      it is.

      *** STATED RATHER THAN BURIED: the 6.2% relative L2 is LARGER than the Python-vs-
      MATLAB spread across ADAMA's 363 pairs (median 1.76e-3, p90 2.62e-2). *** Two
      window lengths differ from each other by more than this implementation differs from
      the MATLAB it was translated from. That is expected — the ADAMA comparison holds N
      fixed and this one does not — but it means the choice cannot be defended as "within
      numerical noise". It is defended by the arrival, the velocity and the SNR agreeing,
      which is a seismological argument, not a numerical one.

     *** THIS IS A DECISION, NOT AN OPTIMISATION, AND IT IS THE PI'S. *** Dropping the
     sample is a deviation from the reference implementation, and the project's own
     verification harness compares against that reference.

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

  1. *** THE WINDOW LENGTH. 21,601 (as the reference does it) or 21,600? ***
     Padding is NOT an option (result 3b, proven). 21,600 is **2.5-2.8x cheaper per pair**
     and takes the run from ~7,500 to ~3,100 CPU-hours. Correctness checked on real data
     (result 3c): same arrival, same 2.92 km/s, SNR 746 vs 749, r = 0.998, zero lag
     offset. The honest caveat is that the two differ by 6.2% relative L2, which is larger
     than this implementation's own distance from MATLAB. **Recommendation: take 21,600,
     and confirm it once in Octave before the full run** -- the pilot is cheap enough to
     run both ways if you prefer.
  2. Verification bar for the pilot — ADAMA's median 1.76e-3 against MATLAB is the honest
     reference, not the README's 3.9e-6. Result 4.
  3. Concurrency: 24 chunks is the index's partition, but the run is free to use 96 or 192.
     More tasks means more partial-stack merge volume (223 GB at T=96, measured in Stage 7
     ROUND 7). Nothing forces a choice yet.

---

THE PLAN — THREE STEPS, AND THE FIRST TWO ARE SMALL

  STEP 0  SETTLE THE WINDOW LENGTH -- done bar the PI's word. Results 3b and 3c.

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
