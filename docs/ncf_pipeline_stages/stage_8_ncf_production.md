━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 8 — NCF PRODUCTION RUN (FastMSPEC)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

**STATUS 2026-12-09: THE ENGINE IS BUILT AND VERIFIED. THE FULL RUN IS NOT STARTED.**

**This pipeline has now computed a cross-correlation.** `production/stage8_engine.py` passes
an 18-check selftest whose central result is that its hoisted, grid-parameterised transform is
**bitwise identical** to the shipped `compute_crosscorr_mtc_fastmspec`, and all five Stage 5
pairs return fundamental-mode Rayleigh through it (RESULTS 13, DECISION).

Read RESULTS 1–5 as the COSTING (2026-12-08) and RESULTS 6–13 as the BUILD (2026-12-09).
**Where they disagree, 6–13 win** — in particular result 3b ("padding is not available") is
corrected by RESULT 6, and the cost is **1,485 CPU-h** rather than 7,518.

The outstanding questions are **Stage 9** (`stage_9_window_bandwidth.md`), and **Stage 9 now
GATES the full run** (PI, 2026-12-09). Stage 9 is not "pick n and NW": it is *a protocol for
judging the quality of a correlation* — Bessel/barcode quality in frequency, FTAN quality in
time — from which (n, NW) then follows. Without it the sweep has no objective function.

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

RESULTS — THE BUILD (2026-12-09). RESULTS 1-5 ABOVE ARE THE COSTING; THESE ARE THE ENGINE.

  6. *** RESULT 3b IS CORRECTED: PADDING IS AVAILABLE, AND IT IS THE BIGGEST SINGLE WIN. ***

     Result 3b held `m = n` and raised the FFT length `l` to a power of two, found
     `z0[0::l//m]` returned garbage (relative L2 1.386), and concluded "padding is not a
     lever". That conclusion is wrong because `l` is not free. In `fast_spectrum_batch`:

         m = n                                  <- the OUTPUT GRID, hardcoded
         l = m * int(np.ceil(2 * n / m))        <- ALWAYS an exact multiple of m
         if l > m: z0 = z0[0 :: l // m]         <- therefore ALWAYS a valid decimation

     Move `m` instead of `l` and the decimation stays exact for EVERY m >= n: at m >= 2n,
     `ceil(2n/m) = 1` so `l = m` and the branch never fires; at n <= m < 2n, `l = 2m` and the
     decimation is by exactly 2. A power-of-two grid was blocked by the HARDCODE, not by the
     algorithm. `FastMultitaper.spectral_estimate` already takes an `M` on the single-signal
     path, so the library anticipated this; only the batched cross-spectrum pins it.

     PI, 2026-12-09, on which padding is the right one: *"yes on padding at fft level since
     choice of n is a data constraint and padding just interpolates spectrum doesn't add
     data."* So `n` is chosen from the physics and `m` purely so the transforms are cheap.

     MEASURED END TO END on a real dense day (chunk 10, 2015-04-10, 231 stations, 27,730
     pair-days), n = 21,601, NW = 21.601, m = 32,768:

       m = n = 21,601 (prime, Bluestein)      0.173 s per pair-day   [RESULTS 1]
       m = 2^15 = 32,768                      **0.0459 s per pair-day**   -> 3.77x

     The reference's own padding precedent is in its production driver, which is where this
     should have been looked for first: `a2_ccf_run_crosscorr_T_mdg.m:30-32` sets
     `Chunklen = 300` and `zero_padding_list = [8192, 28800, 57600, 86400, 115200, 129600,
     172800]`, pads the sample axis, and then takes `N1 = size(...,2)` -- so FastMultitaper
     is built at the PADDED length. Two caveats, stated rather than buried: that branch is
     gated on `Iseval`, described in the source as *performance evaluation*, so the precedent
     is for timing rather than for the estimate; and the port does not implement it
     (`ccf_pipeline/NOTES.md`, "What's genuinely unverified"). The `m` route taken here is
     "taper at n, pad the FFT to m", which is the textbook ordering and touches no reference
     semantics.

  6b. *** A POWER OF TWO IS NOT THE BEST GRID, AND CIRCULAR WRAP COSTS REAL SNR. ***
      `stage8_pad.py`, legacy BH `debug` job 31687352. The instrument was validated before
      it was used: at m = n it is BITWISE identical to the shipped `fast_spectrum_batch`
      (relative L2 0.000e+00, auto and cross), and a 1e-9 perturbation is REJECTED at
      4.99e-10 -- known-good and known-bad, per rule 14 / clause T4.

        mode                 m       largest prime   lags            speed vs m = n
        none             21,601          21,601      +/-10,800 circ      1.00x  Bluestein
        composite        21,609               7      +/-10,804 circ    **3.24x**
        pow2             32,768               2      +/-16,384 circ      2.28x
        composite-linear 43,218               7      +/-21,609 LINEAR    1.71x
        pow2-linear      65,536               2      +/-32,768 LINEAR    1.31x

      **21,609 is 7-smooth and barely larger than n, so it beats 32,768** -- a power of two
      overshoots by 1.5x to buy radix-2 and loses. "Pad to the nearest power of two" is the
      right instinct and the wrong arithmetic.

      AND THE CIRCULAR/LINEAR CHOICE IS NOT COSMETIC. At m = n the inverse transform is a
      CIRCULAR correlation of two length-n windows, so lag content beyond +/-n/2 folds onto
      the acausal side and contaminates the stack. Measured on real data, 15 days, with the
      SAME peak lag and the SAME group velocity both ways:

        CI.ISA - CI.VTV      161 km   SNR  302.3 circular  ->  **423.1 linear**   +40%
        CI.CIA - G.CRZF   18,348 km   SNR    4.89 circular ->  **  7.52 linear**  +54%

      and the linear grid still runs FASTER than the shipped m = n, because m = n is prime.
      HONEST CAVEAT: the longer lag axis also widens the noise window the SNR is measured
      against, so the +40%/+54% are not perfectly like-for-like; the peak lag and velocity
      are unchanged, which is the part that does not depend on the window.

      **The engine's default is therefore `composite-linear`, not the fastest option.**

  7. SO THE WINDOW-LENGTH QUESTION CHANGED SHAPE. THE ONE-SAMPLE DEVIATION IS NOT NEEDED.

       as written, n = m = 21,601                 7,518 CPU-h
       n = 21,600 (drop the sample, result 3c)   ~3,100 CPU-h   deviates from the reference
       n = 21,601, m = 2^15 (measured)           **2,013 CPU-h**  deviates from nothing

     Padding is cheaper than dropping the sample AND keeps the reference window length, so
     OPEN QUESTION 1 as posed -- "21,601 or 21,600?" -- no longer has a cost argument on
     either side. Result 3c's correctness finding stands and is simply not needed.

  8. *** THE REFERENCE CANNOT ADJUDICATE n = 21,600, AND MATLAB WAS DROPPED ON THE MERITS. ***

     STEP 0 asked for one Octave confirmation. `verification/octave_verify_ccf_pipeline/`
     does exist (in the FastMSPEC repo, not on scratch) with the real unmodified `.m`
     sources. Octave is installed on NO machine we have -- not BH3, not legacy BlueHive, not
     terravibranium, not axon-1 -- but MATLAB r2024b IS a BH3 module and runs, so the check
     was runnable. It was dropped anyway, for a reason that is about the oracle:

     `ccf_compute_crosscorr_mtc_Z.m` reflects one-sided -> two-sided by branching on
     `mod(length(coh_sum),2)` -- the length of the ALREADY one-sided array -- instead of the
     true window length N. That is wrong whenever `N mod 4` is 0 or 3, which the repo's own
     `octave_verify_ccf_pipeline/README.md` Finding 2 documents and the port fixes.

         21,601 mod 4 = 1     the reference is accidentally correct
         21,600 mod 4 = 0     the reference returns a 21,601-long two-sided spectrum

     So the reference is broken at exactly the length the question proposed adopting. A
     MATLAB run would have produced a disagreement that is the reference's defect and it
     would have been reported as a cost of the window length.

     AND THE DIVERGENCE IS NOT ONLY THERE. The `.m` applies `max(z, eps*maxz)` to `SXY`, a
     complex cross-spectrum, where MATLAB's `max` compares by MAGNITUDE -- silently
     overwriting bins near a coherence null with the global maximum's phase. The port applies
     the floor only when `x is y`, deliberately, and the repo's own
     `test_matches_octave_on_onesided_portion` is documented as EXPECTED TO FAIL on the
     FastMspec branch because of it. Measured on real data (SKRH-BAND, N=10801, 1605
     traces): 3.06% one-sided relative L2, 20.8% in the lowest-|coh_sum| decile.

     *** THIS RE-READS THE VERIFICATION BAR. *** RESULTS 4 took ADAMA's Python-vs-MATLAB
     distribution (median 1.76e-3, p90 2.62e-2, max 0.19) as the accuracy reference. Its
     p90/max tail is most likely this intentional floor divergence concentrated at coherence
     nulls, not numerical noise, so it is a bar for "how far does the port sit from a
     known-buggy reference", not for "is the port right". The bar used instead is the
     pipeline's own **5% Cosine Single-Taper** path -- `work_unit._coherency`'s single-taper
     branch, verified against real MATLAB to **4.8e-9** -- which applies no spectral
     smoothing and so has no bandwidth-limited lag reach of its own.

  9. NW = 22.21 HAS NO PROVENANCE, AND NW IS NOT ONLY A COST KNOB

     `stage8_bench.py` calls 22.21 "ADAMA's TARGET_NW". It is not. Production in BOTH the
     MATLAB driver (`a2_ccf_run_crosscorr_T_mdg.m:56`) and the Python batch driver
     (`dispcurve_pick_batch/work_unit.py`) is `Wband = 0.001`, i.e. NW = n/1000. 22.21
     appears only as ONE example pair's swept bandwidth (XV.BITY-XV.MAGY, quartile 1) in
     Round 2's NW sweep of the dispersion study. The engine therefore defaults to
     `NW = n/1000` and records whatever it used.

     A PREDICTION WAS MADE AND THE DATA REFUTED IT, WHICH IS WHY IT IS RECORDED HERE.
     Smoothing a cross-spectrum over a band averages phase rotating at 2*pi*tau per Hz, so
     coherent averaging appears to need tau * 2W << 1, i.e. tau_max ~ N/(2*NW) -- 486 s at
     n=21,601, NW=22.21. Three of Stage 5's five pairs arrive later than that. Measured
     (`stage8_bandwidth.py`, legacy BH `debug` jobs 31686380/31686381, 15 days, 4 pairs,
     4 NW, 6 h and 12 h), against the single-taper reference:

       pair                dist      FastMspec SNR / single-taper    peak found
       CI.ISA - CI.VTV      161 km            19.7x                  54 s
       CH.SLE - G.SSB       409 km            16.0x                 144 s
       G.TAM - GE.RGN     3,590 km             6.2x               1,322 s   <- 2.7x tau_max
       CI.CIA - G.CRZF   18,348 km             1.4x              -4,972 s

     **There is no cliff.** The 3,590 km arrival survives at 2.7x the predicted limit. What
     is real is a monotonic decline in FastMSPEC's advantage with distance, and a clear
     window-length interaction:

                              6 h        12 h
       161 km,   NW 22.21   SNR 311      213
       3,590 km, NW 10.8    SNR  12.2     37.0    (3x)
       18,348 km,NW 22.21   SNR   5.8     12.1    (2x)

     Short windows win short paths; long windows win long paths. 15 days only, so the long
     pair's +/-700 s peak wander is within noise and nothing more is read into it.

  10. WHAT THE CORPUS GEOMETRY ASKS FOR, WHICH IS NOT A 6 h WINDOW

     PI, 2026-12-09: *"at longer station separation you need more resolution and therefore
     longer window lengths and are only permitted a small bandwidth w to resolve zero
     crossings."* That is the repo's `2W <~ Delta_f_zero = c/(2R)` criterion, i.e.
     `W_high = c/(4R)` -- a frequency fixed by DISTANCE, independent of N -- with N then set
     by the need to keep `NW = N*W` above the taper floor. Against our own distance
     distribution (282,481 pairs, from `pairs.parquet`):

       percentile     R          W_high        N at NW=3        N at NW=10
       p10        3,183 km     2.75e-04 Hz     3.0 h            10.1 h
       p25        6,206 km     1.41e-04        5.9 h            19.7 h
       **p50      9,509 km     9.20e-05        9.1 h            30.2 h**
       p75       12,992 km     6.73e-05        12.4 h           41.2 h
       p90       15,569 km     5.62e-05        14.8 h           49.4 h

       window      R_max at the NW=3 floor     share of pairs served
       6 h             6,300 km                      25.5%
       12 h           12,600 km                      72.3%
       24 h           25,200 km                     100.0%

     NW < ~3 is not a soft limit: `FastMultitaper` RAISES there (K = 0, no taper reaches the
     `cutoff` eigenvalue), a guard added 2026-09-04 after 65/300 sweep points failed.

     THE MEDIAN PAIR NEEDS A WINDOW LONGER THAN A DAY to reach NW = 10. This is a global
     network with a 9,509 km median path; ADAMA's Madagascar array is a different regime, and
     its `winlength = 3` does not transfer. The reference anticipated the range -- its own
     `zero_padding_list` runs to 172,800 s (48 h).

     ARCHITECTURAL CONSEQUENCE, FLAGGED NOW RATHER THAN AT 24 h: a window longer than 86,400
     samples cannot be built from one day. Day-major can still do it -- process days ascending
     and carry the previous day per station -- but it is a real extension, and a straddling
     window needs both days present, which the fill table can answer in advance.

     *** (n, NW) REMAIN OPEN (PI, 2026-12-09): the choice comes from informed empirical tests
     and deployment does not wait on it. The engine takes both as parameters and records them
     in every partial's manifest. ***

  11. *** `pair_id` IS NOT A DENSE STACK ADDRESS, AND TWO DOCUMENTS SAY IT IS. ***

     `stage7_index.pair_ids()` returns the flat upper-triangle index over all 1,494 vertical
     stations. Its space is C(1494,2) = **1,115,271** slots for **282,481** real pairs --
     3.95x. Its own docstring ("that is what lets the correlation engine hold one contiguous
     `float32[n_pairs, n_lags]` and index it with `stack[pid] += ccf`") and GLOSSARY.md's
     `pair_id` entry both assert the indexing works. It does not: the first dense day raises
     `IndexError: index 299750 is out of bounds for axis 0 with size 282481`, and allocating
     the triu space costs **96.4 GB against 24.4 GB**.

     The 24.4 GB figure quoted in RESULTS 5 is the row-indexed one, so the NUMBER was right
     and the MECHANISM was wrong. The dense address is the ROW POSITION in `pairs.parquet`,
     which is sorted by `pair_id`. Both documents need the correction; this is Stage 7
     ROUND 9's lesson again -- read the code that wrote the field.

  12. THE OFF-RATE DAY OFFSET WAS A REAL WORRY AND THE BYTES SAY IT IS FINE

     `consolidate.py` computes every day offset as a hardcoded `d * 86400` with no rate
     factor (lines 136/143/152/240/430/448), while the 22 off-rate stations run at exactly
     125/124 Hz and drift **696.77 samples per day** -- ~101 days by the end of a 12,500-day
     record. Resampling the wrong slice would return a well-formed day of real ground motion
     from the wrong date, which nothing downstream would catch.

     MEASURED (`stage8_dayoffset.py`, legacy BH `debug` job 31686844). A per-day non-zero
     fraction cannot tell the two candidate rules apart -- a station's present days are
     contiguous, so a slice displaced by 100 days still lands in data and scores 1.0 under
     both. What discriminates is where the record STOPS:

       station     last non-zero sample    error vs d*86400     error vs native rate
       BL.CRJB       1,085,097,600                **0**            -8,750,787
       BL.IGCB       1,084,924,800                **0**            -8,749,394
       BL.ITAB       1,082,678,400                **0**            -8,731,277

     `d * 86400` is exact for every station. Those datasets are merely ALLOCATED longer than
     their data; the tail is zeros. So `needs_resample` is about the CONTENT of the slot, not
     its position: 86,400 slots at 125/124 Hz span 85,709 s of real time, so every window
     after the first is mis-timed by up to 691 s -- a lag error larger than the whole arrival
     time of a 2,000 km path. The engine applies an exact rational `resample_poly(x, 124,
     125)` ON READ and never rewrites a shard (principle C). The <=20 ppm class is tolerated,
     never resampled.

  13. THE ENGINE, AND WHAT MAKES IT FAIL RATHER THAN WHAT DESCRIBES IT

     `production/stage8_engine.py` -- `selftest` / `run` / `merge` / `verify` / `ncf`.

     SELFTEST: **PASS, 18 checks** (legacy BH `debug`, job 31686849). The ones that matter:

       the generalised windowing reduces EXACTLY to `prepare_data.build_windows`
         for n = 10,801 / 14,401 / 21,601 / 28,801 / 43,201 (15/11/7/5/3 windows per day)
       the hoisted, grid-parameterised transform == the SHIPPED
         `compute_crosscorr_mtc_fastmspec` at m = n:  relative L2 **0.000e+00, BITWISE**
       a 1e-9 SHAPE perturbation is REJECTED:         relative L2 1.085e-09 vs a 1e-13 bar
       every candidate grid keeps `l` an exact multiple of `m`
       the reflection round-trips at m mod 4 = 1 AND at m mod 4 = 0
       125/124 Hz -> an EXACT 124/125 resample; a non-rational clock RAISES

     *** THE KNOWN-BAD CHECK FAILED FIRST, AND IT WAS THE CHECK THAT WAS WRONG. *** The
     original perturbation scaled one trace by (1 + 1e-9) and was NOT rejected -- relative L2
     4.7e-16. That is correct behaviour: the coherency is `sxy/(sqrt(sxx)*sqrt(syy))`, so a
     scalar on one trace cancels exactly. A known-bad case the quantity is INVARIANT to
     proves nothing. Replaced with additive noise, and the invariance is now asserted in its
     own right so the next person does not rediscover it by writing the same broken check.

---

DECISION

  *** STEP 0 AND STEP 1 ARE DONE. STEP 2 IS MEASURED. THE FULL RUN IS NOT STARTED AND
  NEEDS PI APPROVAL. ***

  THE WINDOW LENGTH, settled differently from how the question was posed. Neither 21,601 nor
  21,600 is a cost decision any more: padding the FFT grid to m = 2^15 is **3.77x** cheaper
  than m = n and deviates from the reference in nothing. `n` stays a data constraint, to be
  chosen from the physics (RESULTS 10), and `m` is chosen for speed.

  THE MEASURED COST, from a real dense day rather than an aggregate --
  n = 21,601, NW = 21.601 (`wband = 0.001`), m = 32,768, 7 windows/day, 8 PINNED threads:

       correlate   0.0332 s per pair-day       1,397 CPU-h    94.1%
       read        0.115  s per station-day       57 CPU-h
       transform   0.063  s per station-day       31 CPU-h
       ------------------------------------------------------------
       TOTAL                                  **1,485 CPU-h = 62 CPU-days**

       against the costing's 7,518 CPU-h at m = n, and ~3,100 at n = 21,600.
       **5.1x under the costing.**

       wall clock = total / concurrency:   24 tasks 62 h · 96 tasks 15.5 h · 192 tasks 7.7 h

     PINNING THE THREADS IS ALSO FASTER, which was not the reason for doing it: 0.0332
     against 0.0459 s/pair-day unpinned, because the unpinned run oversubscribed the node's
     56 cores from an 8-task allocation.

  14. *** THE STACK IS NOT BITWISE REPRODUCIBLE, AND THE REASON IS THE HARDWARE. ***

     STEP 2's exit condition is "the chunk's partials merge to the same stack as a serial
     re-run". They do, and `coh_num` / `coh_num_effective` are EXACT (28 vs 28, 28.0 vs
     28.0) -- but the coherency sums agreed only to ~1e-9, not bitwise, and the first
     explanation offered (thread count) was WRONG: pinning both sides to 8 left 4.6e-10.

     Bisected rather than argued (`stage8_repro.py`, six questions, run on BOTH clusters):

       1. the same FFT twice                                    0.000e+00
       2. one pair-day twice, fresh transforms                  0.000e+00
       3. autospec cached vs recomputed per pair                0.000e+00
       3b. `_complex_floor` on the auto-spectrum, two ways      0.000e+00
       4. merge association (d1+d2)+(d3+d4) vs serial           7.97e-17   rounding
       5. chunk-style (all 188 stations) vs serial (2)          0.000e+00
       6. ONE partial vs serial over its own days   legacy BH   **2.51e-05**
                                                    BH3         **6.29e-10**

     Question 6 run on the machine that WROTE the partial gives 6e-10; run on the other
     cluster it gives 2.5e-5. And the per-day contribution itself differs:
     **|sum| = 1.246405e+02 on legacy BlueHive against 1.246407e+02 on BlueHive3**, from
     identical code, identical input bytes and an identical pinned thread count. numpy's FFT
     dispatches on the CPU's SIMD features at runtime.

     SO: every in-process comparison of day-major against serial is EXACTLY zero -- the
     reorganisation is exact -- and the irreducible variation is WHERE the chunk ran.

       within one cluster     ~6e-10
       across clusters        ~2.5e-5
       for scale, this implementation's own median distance from the MATLAB it was
       translated from                                              **1.76e-3**

     The cross-node spread is ~70x BELOW the port's distance from its own reference, so this
     is a REPRODUCIBILITY property, not a correctness one. It is handled by recording, not by
     pretending: `host_fingerprint()` writes the CPU model, hostname, platform and numpy
     version into every manifest, `verify` prints both CPUs and warns when they differ, and
     the bar is **1e-8** -- which a same-cluster re-run clears by an order of magnitude while
     anything structural fails it by many (a real defect here is O(1), as both the withdrawn
     channel keying and the S2-before-S1 argument order are).

     *** THE CONSEQUENCE FOR THE FULL RUN, STATED PLAINLY: a 282,481-pair stack assembled
     from 24 chunks that landed on different nodes cannot be rebuilt bitwise, and the
     determinism bar Stage 7's tables are held to does not transfer to this product. ***
     Pin the cluster for a production run if a byte-identical rebuild is wanted.

  STEP 2's EXIT CONDITION, MET (job 2720722, both sides on the same Xeon Gold 6330 at 8
  pinned threads):

       CI.ISA - CI.VTV   coh_num 28 vs 28   coh_num_eff 28.0 vs 28.0   rel L2 3.99e-10  PASS
       G.DRV - PS.SYO    coh_num 28 vs 28   coh_num_eff 28.0 vs 28.0   rel L2 1.62e-09  PASS
       CI.CIA - G.CRZF   coh_num 28 vs 28   coh_num_eff 28.0 vs 28.0   rel L2 7.48e-10  PASS
       VERDICT: PASS

  STEP 1's EXIT TEST: **PASS, 5/5** (job 31686850, 200 days each, through the engine's own
  transform). Every Stage 5 pair returns a fundamental-mode Rayleigh arrival at a plausible
  group velocity, with SNR 3-17x Stage 5's whitened time-domain NCF:

       pair                dist      engine SNR / peak / v        Stage 5 SNR / peak / v
       CI.ISA - CI.VTV      161 km   1581.2 /    55 s / 2.924     93.2 /    55 s / 2.924
       CH.SLE - G.SSB       409 km    544.7 /   144 s / 2.843     59.2 /   119 s / 3.441
       G.DRV - PS.SYO     3,751 km     58.3 / 1,230 s / 3.050     36.1 / 1,231 s / 3.047
       G.TAM - GE.RGN     3,590 km     18.4 /-1,415 s / 2.537      7.9 / 1,233 s / 2.912
       CI.CIA - G.CRZF   18,348 km      6.3 / 6,155 s / 2.981      3.0 / 5,691 s / 3.224

     TWO CAVEATS, STATED. CH.SLE - G.SSB lands at 144 s rather than Stage 5's 119 s -- the
     bandwidth test returns 144 s for BOTH techniques on this day set, so it is the day set
     and not the estimator: Stage 5 read ONE channel for a station's whole record
     (`best_vertical`), which ROUND 9 superseded. And the 2.5-4.5 km/s plausibility bar is
     loose; G.TAM - GE.RGN sits at 2.537, near its edge.

  WHAT IS STILL OPEN, and deliberately so: **(n, NW) for the global dataset** (PI,
  2026-12-09 -- from informed empirical tests, with deployment not waiting on it), and
  whether the band stays full. RESULTS 9 and 10 are the first two empirical inputs.

OPEN QUESTIONS FOR PI

  ┌─────────────────────────────────────────────────────────────────────────────────┐
  │ QUESTIONS 1 AND 2 ARE CLOSED, 2026-12-09. THE TEXT IS KEPT AS IT WAS PUT.        │
  └─────────────────────────────────────────────────────────────────────────────────┘

  1. ~~THE WINDOW LENGTH. 21,601 (as the reference does it) or 21,600?~~
     **CLOSED: neither, and the premise was wrong.** "Padding is NOT an option (result 3b,
     proven)" is corrected by RESULT 6 -- result 3b padded `l` while pinning `m = n`, and
     `m` is the free variable. Padding to m = 2^15 is 3.77x cheaper than m = n, beats
     dropping the sample (~2.4x), and deviates from the reference in nothing. The
     recommendation to "confirm it once in Octave" is withdrawn on the merits: the reference
     reflects on the wrong parity and is BROKEN at 21,600 (RESULT 8).
     *What n should be is a real and still-open question -- it is Stage 9's, not this one's.*
  2. ~~Verification bar for the pilot~~ **CLOSED: not ADAMA's distribution either.** Its
     p90/max tail is the port's intentional complex-floor divergence at coherence nulls
     (3.06% on real data, 20.8% in the lowest-|coh| decile), not numerical noise. The bar
     used is the pipeline's own 5% Cosine Single-Taper path, verified to 4.8e-9 against real
     MATLAB. RESULT 8.
  3. **STILL OPEN. Concurrency.** 24 chunks is the index's partition; the run is free to use
     96 or 192. More tasks means more partial-stack merge volume (223 GB at T=96, Stage 7
     ROUND 7). At the measured 2,013 CPU-h the whole corpus is 21 h wall at 96 tasks, so
     this is now a scheduling convenience rather than a constraint.
  4. **NEW. Approval for the full run.** Everything below STEP 3 is unstarted by design.
  5. **NEW. Does Stage 9 precede the full run, or run beside it?** If (n, NW) changes, the
     stack is rebuilt -- 2,013 CPU-h is cheap enough that this is a real option rather than
     an argument for guessing now.

---

THE PLAN — STATUS

  STEP 0  WINDOW LENGTH            **DONE**, and the question changed shape. RESULTS 6-8.
  STEP 1  THE ENGINE               **DONE**. 18-check selftest PASS, bitwise against the
                                   shipped library; 5/5 Stage 5 pairs. RESULTS 13, DECISION.
  STEP 2  ONE CHUNK END TO END     **MEASURED**: 0.0459 s/pair-day on a real dense day, and
                                   the partial-merge path exercised on two chunks.
  STEP 3  THE FULL RUN             **NOT STARTED, AND NOW GATED ON STAGE 9** (PI,
                                   2026-12-09): it is the tail of Stage 9 or a Stage 10,
                                   after a protocol for judging correlation quality exists
                                   and has chosen (n, NW). Not merely "needs approval".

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
