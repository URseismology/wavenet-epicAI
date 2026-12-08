━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 7 — PAIR JOB INDEX AND CORRELATION SCHEDULING
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

**STATUS 2026-12-08: THE INDEX IS BUILT.** `pairs.parquet` (282,481 rows x 40 columns) and
`day_jobs.parquet` (1,782,295 rows x 11 columns), **Stage 7 schema 3**. Both rebuild to
identical file hashes and reconcile against the corpus; 31 checks, 0 failed.

- **ROUND 7** — the build.
- **ROUND 8** — the three PI decisions: the manifest now agrees with the corpus (**1,994**
  stations), the atos archive index is current (index schema 3, release `20261208_v2`), and
  a per-pair channel keying that **ROUND 9 withdrew the same day**.
- **ROUND 9** — the PI's correction: *LHZ and BHZ are the same stream after resampling.*
  They are, the packager has kept one band per day since 2026-09-30, and keying on one
  channel was discarding 51,102 station-days of real data. Reverted exactly —
  `pairs.parquet` hashes back to its pre-keying bytes — and the channel moved to
  `day_jobs`, per day, which is where it belongs.

**Questions 6 and 8 are CLOSED.** Everything before ROUND 7 is the research and the design
that argued for it.

Rounds 1-6 were **RESEARCH and a DESIGN, not a result** (PI direction 2026-12-07: research
and plan before implementation). They are kept as written. The measurements in them are
real — Rounds 1-3 from the Stage 6B index, Rounds 4-6 from the shards themselves — and
ROUND 7 says which of their conclusions the build confirmed and which it corrected.

**The three blocking PI questions were ANSWERED 2026-12-07.** See OPEN QUESTIONS, "THE
THREE ANSWERS".

**THE CORPUS CHANGED on 2026-12-07** — three Apollo lunar stations were removed from the
index (retained on disk). Rounds 1-5 below were computed BEFORE that and still quote
1,497 stations / 1,119,756 possible / 282,498 pairs. The current figures are **1,494 /
1,115,271 / 282,481**; the difference is 17 lunar pairs and nothing else, and no conclusion
in any round changes. ROUND 6 point 3 carries the full before/after.

**It is numbered 7, but it ran BEFORE Stage 5 closed.** Three of the four questions in
Stage 5's DECISION ("the delivered pair count as a floor", "whether any maximum-separation
limit should be adopted", "whether the 90-day gate stands pending measurement") are exactly
what this stage measured; Stage 5 closed on 2026-12-07 using these numbers plus its own
ray-path work and a five-pair test. Stage numbers are labels, not an execution order —
Stage 6 was built before Stage 5 closed too.

---

HYPOTHESIS

  The archive will be used for pairwise cross-correlation of stations that were recording
  AT THE SAME TIME. The dominant costs are not the correlation arithmetic; they are
  (a) scanning metadata to discover which pairs are viable at all, and (b) reading the same
  station's waveforms repeatedly because the iteration order demands it.

  A precomputed job index — one row per viable pair, ranked by proximity, connectivity and
  shared duration, plus a per-day roster of concurrently-active stations — can eliminate
  most of both costs before a single byte of waveform is read.

SETUP

  Source: `stage6/stations.parquet` and `stage6/station_days.parquet` (Stage 6B).
  **No HDF5 file was opened.** That is the first result: the entire concurrency structure
  of the corpus is already answerable from the index, which is what the index was for.

  Code: `wavenet_ncf/run/pair_research.py` (research only; writes no job index).
  Run: BlueHive3, 4 cores / 64 GB, job 2685959. **Total runtime 2 seconds.**

  Method. The shared-day count for every pair at once is a boolean matrix product:
  `C = B @ B.T` where `B[s,d] = 1` iff station s holds vertical day d. At 1,497 stations
  × 20,787 days that is a 119 MB float32 matmul — **0.4 s under BLAS** — giving the EXACT
  shared-day count for all 1,119,756 pairs. No sampling, no approximation.

  Scope: vertical (Z) days only. Z-Z is the first correlation that matters, and a pair
  with no common vertical day is not a job whatever horizontal data it holds. 1,497 of the
  1,712 consolidated stations have at least one vertical day; the other 215 are D-5's
  no-vertical set and are excluded by construction.

---

RESULTS

  1. THREE QUARTERS OF ALL POSSIBLE PAIRS ARE NOT JOBS

     possible pairs (1,497 stations)        1,119,756
     ever concurrent (>= 1 shared day)        282,498   25.2%
     >= 30 shared days                        252,449
     >= 90 shared days                        212,606   19.0%
     >= 180                                   170,821
     >= 365                                   101,650    9.1%
     >= 730                                    46,198
     >= 1825 (5 yr)                            20,924

     **837,258 pairs never recorded on the same day.** Discovering that by opening files
     would mean touching both stations of every pair to find nothing. The index answers it
     in 0.4 s. This alone is the metadata-scan saving the PI asked for.

  2. READ AMPLIFICATION IS 167x, AND THAT IS THE WHOLE DESIGN ARGUMENT

     Two iteration orders, same science, measured on the real per-station byte counts in
     the index:

       PAIR-MAJOR  for each viable pair, read both stations' shared days
                   -> 86,433 GB  (84 TB)
       DAY-MAJOR   for each day, read every active station ONCE, correlate every
                   wanted pair that day
                   ->    518 GB  (the entire vertical corpus, read once)

       amplification  167.0x

     At a sustained 500 MB/s that is **48 hours of pure I/O versus 17 minutes.** The
     correlation arithmetic is unchanged; only the order of the loops differs.

  3. A WHOLE DAY OF THE CORPUS FITS IN MEMORY, WHICH IS WHY DAY-MAJOR IS EASY

     concurrently-active stations per day   mean 86 · median 53 · p90 209 · MAX 262

     At 1 sample/s, 262 stations × 86,400 samples × 4 bytes = **90 MB**. The worst day in
     57 years of corpus fits in a tenth of a gigabyte. Day-major needs no blocking, no
     tiling, no cache strategy — just load the day.

  4. THE CORPUS HAS AN ERA, AND IT IS 2005-2025

     from   active days   mean concurrent   max   pairs available
     1970          1826               1.8     3            1.6e03
     1985          1826               7.0    11            4.1e04
     1995          1826              49.3    70            2.2e06
     2005          1826             127.8   187            1.5e07
     2010          1826             198.4   262            3.6e07
     2015          1826             220.9   256            4.4e07
     2020          1827             197.6   218            3.6e07
     2025           698             174.0   201            1.1e07

     Before 1990 the corpus cannot produce meaningful correlation: fewer than 10 stations
     are ever concurrent. ~97% of available pair-days fall after 2000. A scheduler that
     walks 1970 forward spends its first 7,300 days producing almost nothing.

  5. THE VIABLE POPULATION IS LONG-PATH DOMINATED — AND THIS IS THE UNCOMFORTABLE ONE

     distance distribution of the 212,606 pairs with >= 90 shared days:

           < 100 km            0
         100 -   500 km    2,238
         500 - 1,000 km    3,133
       1,000 - 3,000 km   14,528
       3,000 - 10,000 km  95,272
          > 10,000 km     97,435
       median                9,463 km

     **There is not one viable pair closer than 100 km, and only 5,371 closer than
     1,000 km.** This is a direct and predictable consequence of Stage 0's design: farthest-
     point sampling was chosen precisely to spread 2,000 stations evenly over the globe, and
     even spreading maximises inter-station distance. The network is optimal for long-period
     global tomography and nearly empty of the short paths that short-period surface-wave
     work needs.

     This is not a defect and nothing went wrong. But it bounds the science, it was never
     written down, and it should be settled in Stage 5's DECISION rather than discovered
     later by someone wondering where the short paths went.

  6. CONNECTIVITY IS EXTREMELY UNEVEN

     degree (partners with >= 90 shared days)   mean 284 · median 232 · MAX 1,310
     stations with NO such partner                                             174

     The hubs are exactly who you would expect — long-running GSN/GEOSCOPE permanents:
     G.DRV 1,298 · G.CRZF 1,288 · G.PAF 1,280 · GT.PLCA 1,265 · PS.SYO 1,264 · GE.RGN 1,260
     · CI.ISA 1,253. Each has 10,000-12,500 vertical days.

     Under pair-major iteration a hub is read up to 1,310 times. Under day-major it is read
     once per day regardless of degree. **Degree is therefore not a scheduling key — it is
     a diagnostic.** It tells you which stations dominate the result and which 174 are
     effectively orphans, but it does not tell the scheduler anything once the loop order
     is right.

---

ROUND 2 — MEASURED ANSWERS TO THE PI'S FEEDBACK (2026-12-07)

  PI raised four points. All four were measured; `wavenet_ncf/run/pair_research2.py`,
  job 2686084, 28 s.

  A. STACK-AND-SAVE PER PAIR IS A RAM PROBLEM, NOT AN I/O PROBLEM

     One pair's stack is one array. The whole set fits in memory at ANY threshold:

       floor      pairs      stack RAM (+/-3000 s)   (+/-6000 s)
       >= 90 d   212,606        4.75 GB                9.5 GB
       >=  7 d   273,516        6.11 GB               12.2 GB
       >=  1 d   282,498        6.80 GB               13.6 GB

     So: one contiguous `float32[n_pairs, n_lags]` plus an `int32[n_pairs]` window
     counter, pairs addressed by a dense integer id from `pairs.parquet`. The inner loop
     is `stack[pid] += ccf; count[pid] += 1`. Written once at the end. No database, no
     out-of-core scheme, no random writes.

     *** CORRECTION TO THE +/-3000 s FIGURE USED ABOVE. *** The median viable path here is
     9,463 km; at ~3.5 km/s that is a 2,700 s traveltime, and a 20,000 km path needs
     ~5,700 s. +/-3000 s does not even cover the median path. **Use +/-6000 s**, which
     doubles every stack figure above. 13.6 GB still sits comfortably on one 64 GB node.

     PARALLELISM IS THE ONLY REAL CONSTRAINT, and contiguity solves most of it. A pair is
     FINISHED by one task if its whole shared-day span falls inside that task's day range:

       tasks  days/task  finished by one task   needing merge   partials
         12      1,732        67.7%                 88,454       3.95 GB
         24        866        52.2%                130,763       5.85 GB
         48        433        30.6%                189,750       8.48 GB
        192        108         9.2%                248,358      11.1 GB

     **T = 12-24 is the sweet spot.** Two-thirds to half of all pairs emerge complete with
     no partial and no merge; the remainder merge by elementwise addition, which is
     associative and therefore trivially correct. STRIDED partitioning would destroy this
     -- every task would see nearly every pair and the merge would be T x 6 GB.

     REFINEMENT: do not split on equal DAY counts. The corpus is near-empty before 1990
     (1.8-7 concurrent stations) and dense 2005-2025, so equal-day chunks give wildly
     unequal work. Split on equal PAIR-DAYS; the index can compute those boundaries exactly
     before anything runs.

  B. A 7-DAY FLOOR INSTEAD OF 90 IS ALMOST FREE

       pairs >= 90 d   212,606      segments (4 windows/day)  0.595 billion
       pairs >=  7 d   273,516  (+28.6%)                      0.606 billion  (+1.8%)

     **+28.6% more pairs for +1.8% more compute**, because the added pairs are short-
     overlap by construction. >= 7 d also lands within 3.2% of the ceiling (282,498 pairs
     are ever concurrent at all).

     RECOMMENDATION: build the index at >= 1 shared day and make the floor a QUERY filter,
     not a build parameter. Then a change of correlation algorithm never forces an index
     rebuild. Carry `shared_days` per row so the consumer can weight or threshold -- the
     low-overlap pairs have intrinsically poorer SNR and that should be visible, not
     silently pre-filtered away.

  C. FOUR WINDOWS PER DAY: FREE, AND SLIGHTLY CHEAPER

     6-hour windows. A +/-6000 s lag is 28% of a window -- workable but check it against
     the algorithm's own assumptions (+/-3000 s would be 14%).

     Compute is a marginal WIN: four FFTs of N/4 cost `N log N - N log 4`, slightly less
     than one full-day FFT. The stack array does not grow at all; only the per-pair window
     count rises 4x. And per-window outlier rejection before stacking is the standard
     defence against earthquake contamination, which single-day stacking cannot do.

  D. VERTICAL AS A PROXY: 3.5% OF DAYS, 5.3% OF PAIRS

       station-days with Z                 1,788,040
       station-days with all three          1,725,724
       Z but NOT 3-component                   62,316   3.5%
       pairs >= 7 d, Z                        273,516
       pairs >= 7 d, 3-component              259,068   -5.3%

     So Z-only overstates the 3C-capable population by ~5%. The fix is one extra column:
     carry BOTH `shared_days_Z` and `shared_days_3C` per pair. A Z-Z job reads the first,
     a full-tensor job the second, and neither forces a rebuild.

---

ROUND 3 — THE ALGORITHM IS FIXED: FastMSPEC (PI, 2026-12-07)

  https://github.com/URseismology/FastMSPEC -- correlation computed, stacked and saved in
  the FREQUENCY domain with Slepian multitapers (Karnik's Fast Slepian Transform).
  Read at `python/ccf_pipeline/`. This changes the memory arithmetic entirely.

  WHAT IT KEEPS PER PAIR, from `crosscorr_mtc.py`:

      coh_sum : np.ndarray    # TWO-SIDED, length N (the window's sample count)
      coh_num : int           # number of (day x window) traces stacked
      taper_size : int

  with `coh = sxy / (sqrt(sxx)*sqrt(syy))`, NaN -> 0, then `coh.sum(axis=1)`.

  TWO GOOD PROPERTIES, BOTH LOAD-BEARING.
    * The persistent state is a complex SUM plus an integer COUNT -- exactly the structure
      Round 2 proposed. Because the coherency normalisation happens per window BEFORE the
      sum, **day-major accumulation is exactly equivalent, not an approximation**: partial
      sums over any partition of days add.
    * Tapers are consumed inside the window and never retained, so there is no K-fold
      blow-up in the stored stack.

  THE PERSISTENT COST, at 1 sps (N = winlength_hours*3600/dt + 1):

      window      N        per pair (complex128)    x 282,498 pairs
        4 h    14,401            230 KB                  65.1 GB
        6 h    21,601            346 KB                  97.6 GB
       12 h    43,201            691 KB                 195.2 GB
       24 h    86,401           1.38 MB                 390.0 GB

  97.6 GB at 6 h is not RAM-resident. Three reductions:

    1. STORE ONE-SIDED. `_coherency_stack` computes `coh_sum_onesided` and then calls
       `_reflect_onesided_to_twosided`. The two-sided array is conjugate-symmetric
       redundancy; reflect at write time.                        LOSSLESS   -> 48.8 GB
    2. complex64 FOR THE STORED STACK. Coherency is bounded by 1 in magnitude; accumulate
       in complex128 within a task and downcast for partials and output.
                                                       LOSSLESS to ~1e-7   -> 24.4 GB
    3. BAND-LIMIT.  *** DEMOTED 2026-12-07: NOT PART OF THE PLAN. ***  -> 9.6 GB

  *** BAND-LIMITING IS THE ONLY LOSSY STEP, AND IT IS NOW DEFERRED (PI). ***
  The useful band is a function of inter-station distance AND of source excitation, and
  excitation is not knowable a priori. So the band is not an input to be guessed. One-sided
  + complex64 alone gives **24.4 GB full-band**, which IS RAM-resident on a standard node.
  Run full band first, then measure SNR(f) against distance FROM THE RESULTING STACKS, and
  band-limit later runs only if more concurrency is needed. The whole chain then stays
  lossless, and the band becomes an output of the pilot rather than an assumption in it.

  THE TRANSIENT, AND THE ONE CHANGE THAT MATTERS MOST.
  `mmatx = fft(sx)[:n//2+1]` has shape `(Fbins, n_traces, r)`: per trace per taper,
  10,801 x 16 B = 173 KB. Those FFTs currently happen INSIDE the per-pair function. Under
  day-major with hub degrees up to 1,310, that recomputes a station's multitaper transform
  up to 1,310 times in a single day.

  **HOIST THE PER-STATION MULTITAPER TRANSFORM OUT OF THE PAIR LOOP.** Transform each
  active station once per day; every pair is then `mmatx * conj(mmaty)` summed over tapers.
  Working set for the densest day (262 stations x 7 windows):

      tapers r = 10   ->  3.2 GB        r = 20  ->  6.3 GB

  This is the 167x argument applied to COMPUTE instead of I/O, and it is the single
  highest-value change to FastMSPEC for this use. Note `K = ceil(2*wband*N)-1` grows with
  N, but the fast-Slepian path only materialises the `r` transition tapers explicitly
  (`z = (z0 + z1)/fmtse.K`), which is what keeps the transient tractable. `r` has not been
  measured here and should be.

  VERIFY BEFORE IMPLEMENTING (PI). Hoisting is the same arithmetic computed once instead of
  N times, so hoisted-vs-inline must agree to floating-point summation order -- the ~1e-15
  relative L2 the repo's own Octave verification already uses as its bar.
  **Run it on BH3's `debug` partition: ONE node, 56 CPUs, 493 GB, confirmed idle, 1 h cap**
  -- bounded by construction and big enough to hold an unoptimised reference stack.

  BENCHMARK AGAINST THE CLASSICAL PATHS (PI). The repo ships `classical_cross_spectrum.py`
  and the `Mspec` / `MspecBestK` techniques. That gives a clean 2x2 on the same pairs:

                        reference precision     proposed savings
      classical              A                       B
      FastMspec              C                       D

  A vs C validates the fast algorithm; A vs B and C vs D validate the memory changes; and
  nothing is confounded with anything else. `verification/octave_verify_ccf_pipeline/` is
  already the right harness.

---

ROUND 4 — WHAT THE DESIGN HAD NOT ACCOUNTED FOR (measured 2026-12-07)

  `wavenet_ncf/run/corr_readiness.py`, job 2686290, 38 s. Bounded sample: 40 stations,
  up to 25 days each, slicing only the days asked for.

  1. *** PER-DAY FILL IS NOT IN THE INDEX, AND EMPTY DAYS SILENTLY BIAS THE STACK. ***
     THE MOST IMPORTANT GAP FOUND SO FAR.
     >> SUPERSEDED BY ROUND 5. The 40-station sample's 7.6%/4.6%/3.0% are slightly
     >> pessimistic; the corpus-wide figures are 6.07%/3.15%/1.53%. The "~3-7% dilution"
     >> is 5.00% exactly, and ROUND 5 point 4 corrects what it costs: amplitude, not SNR.

     `consolidate.derive_coverage` marks a day present iff it holds AT LEAST ONE NONZERO
     SAMPLE. That is exactly right for refusing to fabricate data (D-1) and far too weak to
     gate a correlation. Measured over 1,342 sampled vertical station-days:

         median fill        1.000
         days < 99% full      7.6%
         days < 50% full      4.6%
         days < 10% full      3.0%
         p1 fill            0.000     <- days flagged present that are ENTIRELY ZERO
                                         (YT.THRO HHZ, ten of them in the sample)

     THE CONSEQUENCE IS SPECIFIC AND CODE-VERIFIED. An all-zero day gives sxx ~ syy ~ 0, so
     `coh = sxy/(sqrt(sxx)*sqrt(syy))` -> NaN -> set to 0 by `_coherency_stack`. It
     contributes nothing to `coh_sum` -- **but `coh_num` is `coh.shape[1]`, the raw trace
     count, so it still increments.** The normalised stack is therefore diluted by the
     empty fraction, ~3-7%, invisibly and everywhere.

     FIX, two parts: carry a `fill` column per station-day in the index, and make the
     shared-day floor count EFFECTIVE (fill-weighted) days rather than raw days. A 7-day
     floor is otherwise 7 days of which one or two may be empty.

  2. SAMPLING RATE IS UNIFORM -- a worry removed, not a problem found.
     100% of sampled channels are **1.0 Hz**. So N is a single number, `prepare_data`'s
     dt-mismatch refusal will not fire, and every memory figure above holds as written.
     >> *** WRONG, AND WITHDRAWN. SEE ROUND 5 POINT 6. *** The corpus holds NINE rates and
     >> 24 vertical-bearing stations are off 1.0 Hz by more than 1e-4, 22 of them by
     >> 8,064 ppm (697 samples of drift per day). `prepare_data`'s refusal WILL fire. The
     >> memory figures still hold, because 99.03% of channel-days are exactly 1.0 Hz --
     >> but "N is a single number" is false and pairing is not unrestricted.
     >> This is what a 40-station sample can and cannot tell you.

  3. INSTRUMENT CLASS -- minor, free to carry.
     97.7% of the 1,497 vertical-bearing stations have a broadband channel; **28 are
     short-period only and 7 are MH-only**. An SH-only pair at 1 sps has little
     surface-wave sensitivity however many days it shares. A flag column, not a ranking key.

  4. DETERMINISTIC REDUCTION ORDER. Stage 6B proved its index by rebuilding it to identical
     digests; the stack deserves the same discipline. Complex float addition is not
     associative, so fix the day order within a chunk and the chunk order in the merge --
     otherwise a re-run will not reproduce bitwise and a real change cannot be told from a
     scheduling artefact.

  5. CLOCK QUALITY. NCF phase is only as good as both clocks, and a timing error maps
     straight to a traveltime error. `inspector.py` holds stations as "pre-patch, timing
     offsets not banked yet" and every product carries `patch_level`, so the information
     exists. Carry `patch_level` per station and decide whether pre-patch stations are
     admissible.

  6. WINDOW POLICY AT GAPS. `build_windows` assumes a full day and uses 50% overlap. On a
     61%-full day some windows straddle the gap and those zeros enter the taper and the FFT
     as data. Needs a per-WINDOW fill gate, not only a per-day one.

---

ROUND 5 — THE CORPUS-WIDE FILL SCAN (measured 2026-12-07; supersedes Round 4 points 1-2)

  Round 4 sampled 40 stations. This is all 1,712 products: every station-channel-day in the
  corpus, 7,250,261 rows, 2,333 GB decompressed, 48 array tasks on BH3 `standard`, ~8 min.
  `stage7_fill.py part|reduce`, job 2686501 then 2686585.

  METHOD, and the one discipline that makes it affordable. `_coverage` is read FIRST and
  only the days it marks present are sliced; present days are grouped into CONTIGUOUS RUNS
  and read a run at a time, capped at 32 days so the working set is 11 MB however long a
  station recorded. Slicing whole channels to find the empty days would have read the
  corpus several times over for the same answer -- one channel exceeds a billion samples.

  IT RECONCILES EXACTLY WITH THE 6B INDEX, which is the check that it scanned the right
  thing: 7,250,261 day rows against the index's 7,250,261 channel-days, and 1,788,040
  vertical station-days against the index's `days_Z`. Zero stations errored.

  1. FILL, OVER THE WHOLE CORPUS

                              all channel-days        vertical only
       channel-days               7,250,261              2,323,046
       mean fill                     0.96761                0.96777
       median fill                   0.99998                0.99998
       p5  fill                        0.871                  0.875
       p1  fill                        0.044                  0.048
       below 99% full              442,569  6.10%        141,031  6.07%
       below 50% full              229,347  3.16%         73,286  3.15%
       below 10% full              111,117  1.53%         35,429  1.53%
       EXACTLY ZERO                 16,551  0.23%          5,004  0.22%

     Round 4's sampled 7.6% / 4.6% / 3.0% were close and slightly pessimistic; the true
     figures are 6.1% / 3.2% / 1.5%. The shape is what matters and it held: the distribution
     is bimodal, not a tail. A day is either essentially full (median 99.998%) or badly
     broken; there is very little in between.

  2. THE ALL-ZERO DAYS ARE REAL, AND IT WAS WORTH PROVING RATHER THAN ASSERTING

     4,524 vertical STATION-days (5,004 channel-days) are flagged present and contain not
     one nonzero sample. "Absent from the scan" and "scanned and empty" look identical in a
     matrix and mean opposite things -- one would be a bug in the scan, the other is the
     defect. Checked directly: of 1,788,040 index-present vertical station-days, **1,788,040
     were scanned and 0 were missing**, so all 4,524 are genuinely empty.

  3. `shared_days_effective`, AND IT IS STILL ONE MATMUL

     Replace the 1 in `B[s,d]` with the day's fill and `C = F @ F.T` gives the fill-weighted
     shared-day count for all 1,119,756 pairs in the same 0.4 s.

     `fill_a*fill_b` is the expected overlap IF the two stations' gaps are independent; the
     truth lies between `max(0, fa+fb-1)` and `min(fa, fb)`. Resolving it exactly would mean
     comparing gap positions sample by sample for every pair -- the pair-major order this
     stage measured at 167x and rejected. So the optimistic bound was computed too, exactly,
     day-block by day-block:

       shared_days_Z              151,461,932     (raw, the number Round 1 reported)
       shared_days_effective      143,885,184     product form       -5.00%
       shared_days_effective_min  143,912,032     min(fa,fb) bound   -4.98%

     **The bracket is 0.018 percentage points wide, so the independence assumption does not
     matter.** The answer is 5.0%. Per-pair floors:

       floor      raw Z      3C       effective
       >=   1   282,498   268,248     277,080
       >=   7   273,516   259,068     269,599
       >=  90   212,606   201,603     205,055
       >= 365   101,650    95,078      96,533

  4. WHAT THE DILUTION ACTUALLY COSTS -- A CORRECTION TO ROUND 4

     Round 4 said empty days dilute "every normalised stack ~3-7%, invisibly". The dilution
     is real and is 5.0%, but Stage 5's five-pair test stacked each pair BOTH ways and the
     SNRs are indistinguishable (93.23 counted vs 93.76 gated; 36.06 vs 35.59; 7.94 vs 8.01).

     The reason is the mechanism, not luck: **SNR is a ratio, so an inflated `coh_num`
     divides numerator and denominator alike and cancels.** The bias is in the stack's
     AMPLITUDE, not its signal-to-noise. Therefore
       * FTAN and dispersion picking, which read phase and relative shape, are UNAFFECTED;
       * amplitude-bearing work -- attenuation, cross-pair comparison, amplitude-weighted
         inversion -- is biased low by 0-11% per pair and will NOT cancel between pairs.
     The fix is still the same (count effective windows), but the urgency depends entirely
     on which of those two Stage 8 is for.

  4b. *** THE 5.00% IS AN AVERAGE AND THE PER-PAIR DISTRIBUTION IS HEAVY-TAILED. ***
      Added 2026-12-07 after the PI asked for the bias to be TRACKED rather than gated on.
      Tracking it per pair is what exposed this; the corpus aggregate hides it completely.

        shared-day-weighted bias (the headline)     5.00%
        median pair                                 2.20%
        mean pair                                   8.33%
        p90                                        18.01%
        p99                                        93.89%
        max                                       100.00%
        pairs biased > 10%                         45,197   16.0%
        pairs biased > 25%                         23,129    8.2%

      The 5.00% is dominated by the long-overlap GSN/GEOSCOPE permanents, which have
      excellent fill. **8.2% of pairs are biased by more than a quarter, and the worst 1%
      have shared days that are ~94% empty** -- pairs the raw `shared_days_Z` presents as
      jobs and which carry almost no data. These are exactly the low-overlap pairs a 7-day
      floor ADDS back relative to 90 (Round 2B), so the two decisions interact: the cheap
      +28.6% of pairs is also where the bias concentrates.

      This is the argument for `amplitude_bias` being a column. An aggregate of 5% invites
      the conclusion that nothing needs doing; the p99 does not.

  5. A FILL FLOOR IS CHEAP. Pairs surviving at each floor theta, as a QUERY filter:

       theta    pairs >= 7 shared days    cost vs raw
       (raw)            273,516               --
       0.10             271,214             -0.8%
       0.50             269,678             -1.4%
       0.90             266,113             -2.7%
       0.99             262,554             -4.0%

     Gating at theta = 0.9 removes the bias for 2.7% of the pair population. It is a filter
     on a column, so it costs nothing at build time and forces no rebuild.

  6. *** SAMPLING RATE IS NOT UNIFORM. ROUND 4 POINT 2 IS WITHDRAWN. ***

     Round 4 sampled 40 stations, found 100% at 1.0 Hz, and removed the worry. The corpus
     holds NINE distinct rates:

       rate          channel-days    stations    offset      drift / day
       1.000000         7,180,018       1,686      0 ppm        0 samples
       1.008065            25,107          27  +8,064 ppm      697 samples
       0.946429             9,598           2 -53,571 ppm    4,629 samples
       0.992063               230           1  -7,937 ppm      686 samples
       four more           23,308           4   <=20 ppm      <=1.7 samples

     99.03% of channel-days are exactly 1.0 Hz. But **24 vertical-bearing stations are off
     1.0 Hz by more than 1e-4** -- 22 at 1.008065 (BL, XT, YF, YS, ZL temporary deployments)
     and XA.S14 / XA.S16 at 0.946429, which also carry TWO rates each. `prepare_data`
     refuses a dt mismatch outright, so a pair straddling that boundary is not a job without
     resampling, and 697 samples of drift per day is a traveltime error, not a rounding one.
     The four ppm-level rates drift under 2 samples/day and are harmless physically, but
     they will still fail an exact float comparison.

     This is also a clean instance of why a 40-station sample answers "does it exist here"
     and never "does it exist". `patch_level` (Round 4 point 5) was established the same way
     and has not been re-checked corpus-wide.

  7. *** THE SHARED-DAY COUNTS UNION A STATION'S VERTICAL CHANNELS. A CORRELATION READS ONE. ***
     FOUND BY THE FIVE-PAIR TEST, FROM THE BYTES, NOT FROM THE INDEX.

     CI.ISA - CI.VTV is 9,364 shared days in the index and **9,072** when each station's
     single best vertical channel is used. The index unions LHZ and BHZ; a correlation picks
     one. Corpus-wide:

       vertical station-days, union of Z channels     1,788,040
       vertical station-days, best single channel     1,736,703
       inflation                                         51,337    2.87%
       stations affected                                    195

     It is very unevenly spread. CH.SLE -- one of this stage's own named test pairs, cited
     as "13,068 shared days, longest overlap in the corpus" -- claims 14,445 vertical days
     and its best single channel holds 7,917. PS.TSK, HL.ARG, GE.SUMG and EI.IDGL each lose
     over 2,000. Keying the index on (station, channel) rather than station is a one-line
     change to the matmul and is in OPEN QUESTIONS.

  ARTEFACTS
    station_day_fill.parquet   7,250,261 rows, 18,866,796 B
                               content digest eb5ebab95fde0c4de1d9d5d384e3013f12713f59...
    fill_manifest.json         totals, percentiles, the nine sampling rates
    fill_scan_summary.parquet  one row per product: rows, bytes read, error (0 errors)
    pairs_effective.parquet    282,498 rows -- raw / 3C / effective / min-bound / per-theta
    effective_summary.json     the floor tables above
    fill_verification.json     the three checks in 2, 6 and 7
    all under `/scratch/tolugboj_lab/wavenet_ncf/run/stage7_fill/`

    RESEARCH OUTPUT, NOT THE INDEX. None of this is the Stage 7 job index, which is still
    blocked on the three PI answers below. It is a derived measurement of the consolidated
    products, rebuildable and authoritative for nothing -- the same contract as the 6B index.

---

ROUND 6 — THE FLAGS, AND THREE STATIONS THAT ARE NOT ON EARTH (2026-12-07, PI direction)

  PI: "is this just an incomplete record? if so create a flag so future consumers can
  decide to discard or weight etc", and "if possible downsample the stations to 1 Hz".
  Both turned into measurements. The second turned into something else as well.

  1. YES, IT IS AN INCOMPLETE RECORD -- BUT COMPLETENESS AND QUANTITY ARE INDEPENDENT,
     AND ONLY ONE OF THEM IS WHAT A FLOOR CONTROLS.

     The bias does concentrate in low-overlap pairs, as expected:

       shared days    pairs    median bias   p90     p99    >25% bias
         1 -    7     8,982       0.333     0.974   1.000     58.8%
         7 -   30    21,067       0.067     0.340   1.000     13.6%
        30 -   90    39,843       0.036     0.228   0.959      9.4%
        90 -  365   110,956       0.018     0.142   0.809      7.0%
       365 - 1825    80,726       0.016     0.084   0.753      3.7%
       1825 +        20,924       0.019     0.061   0.748      2.4%

     *** BUT A FLOOR ON EFFECTIVE DAYS DOES NOT REMOVE THE TAIL. *** This is the result
     that decides the design, and it is the opposite of what "it's just low-overlap pairs"
     would predict:

       floor on EFFECTIVE days    pairs kept    median bias    p99     still >25%
             >=  1 d               277,080        0.021       0.763   18,234  6.58%
             >=  7 d               269,599        0.021       0.755   14,842  5.51%
             >= 30 d               245,853        0.019       0.748   10,831  4.41%
             >= 90 d               205,055        0.016       0.732    5,978  2.92%

     Even at a 90-day EFFECTIVE floor, 2.92% of surviving pairs are more than a quarter
     absent and the p99 is still 0.73. A pair with 500 shared days each 20% full has 100
     effective days -- it passes any floor you care to set and is four-fifths missing.

     So there are TWO AXES and they are not substitutes:
       HOW MUCH     `shared_days_effective`  -- a floor controls this
       HOW COMPLETE `amplitude_bias`         -- a floor does NOT control this

     AND THE SPARSE PAIRS ARE NOT EMPTY, which is why discarding them is the wrong
     DEFAULT. Pairs biased >25% have a median of 82 raw shared days and **24.1 effective
     days** -- that is a real stack, not nothing. Weight them; do not silently drop them.

  2. THE FLAG, AS COLUMNS IN `pairs_effective.parquet`

       record_class   complete   201,020   71.2%   bias <= 0.05
                      partial     58,349   20.7%   0.05 < bias <= 0.25
                      sparse      23,129    8.2%   bias > 0.25
       amplitude_bias  the continuous value, for weighting
       not_earth       either end is a lunar station (below)
       needs_resample  exactly one end is off 1.0 Hz, so dt does not agree

     `record_class` is a LABEL and nothing is dropped on it. A consumer discards on
     `record_class == "sparse"`, or weights by `1 - amplitude_bias`, or ignores both --
     which is the right answer for dispersion picking, where SNR is a ratio and the bias
     cancels. The point is that the choice is now visible in the table rather than
     requiring someone to read this document.

  3. *** FIVE STATIONS IN THE LOCKED MANIFEST ARE ON THE MOON. THREE WERE DELIVERED. ***

     *** AND MARS WAS ALREADY REMOVED, WHICH IS THE POINT. *** (PI asked, 2026-12-07:
     "did we not remove moon and mars channels?")

     MARS: YES, ONE STATION, 2026-09-30. `channel_audit_2026_09_30/
     finalize_replacements.py` carries `MARS = {("XB","ELYH0")}` and
     `manifest_v2_changes.csv` records `DELETED,693,XB.ELYH0,,,,InSight lander on Mars`.
     **That single deletion is what took the locked manifest from 2,000 to 1,999** -- a
     number quoted all over this pipeline without the reason attached. Verified today: the
     2,000-row `fps_stations.csv` contains it, the 1,999-row manifest does not, and no
     InSight station appears anywhere in the index.

     MOON: NO. Never considered. Five Apollo stations are in the 1,999:

       station   ALSEP        FPS rank   status     days_Z   bytes
       XA.S11    Apollo 11          89   retired         0   --
       XA.S12    Apollo 12         304   ok          2,830   2.74 GB
       XA.S14    Apollo 14         ***8***  ok          716   1.47 GB
       XA.S15    Apollo 15          58   absent          0   --
       XA.S16    Apollo 16       1,254   ok          1,834   1.79 GB
                                                     5,380   5.99 GB delivered

     **Apollo 14 is rank 8 of 2,000 and Apollo 15 is rank 58.** That is not bad luck, it is
     the selection working as designed: farthest-point sampling maximises distance from
     everything already chosen, and a point that is not on this planet is maximally far
     from every terrestrial station. FPS ranked the Moon among the most valuable sites in
     the global network, correctly by its own criterion, because nobody told it which body
     it was sampling.

     WHY THE MARS FIX DID NOT CATCH THE MOON. Two reasons, and both generalise:
       * IT WAS AN INSTANCE, NOT A CLASS -- a hardcoded two-tuple inside one audit script's
         replacement loop. Clause T5: a decision recorded in one layer is not a decision
         taken by the system.
       * IT WAS FOUND BY ACCIDENT. The channel audit flagged XB.ELYH0 as
         `no_seismometer_on_station` (InSight's channels are LEA/LEV/LK1/LK2/LKA...,
         engineering and housekeeping) and someone then read the coordinates. **The Apollo
         stations carry real seismometer channels**, so that check never fires on them.

     Chasing "downsample the off-rate stations to 1 Hz" is what led here. Two of the 24
     off-rate stations are at exactly **53/56 Hz = 6.625/7 Hz**, and 6.625 sps is the
     Apollo Passive Seismic Experiment long-period rate. Checking their metadata against
     the ALSEP deployments:

       station   index date_first   Apollo landing   index lat/lon      ALSEP lat/lon
       XA.S14    1971-02-05         1971-02-05       -3.6445 -17.4775   -3.6445 -17.4777
       XA.S16    1972-04-21         1972-04-21       -8.9758  15.4965   -8.9759  15.4986
       XA.S12    1970-01-01*        1969-11-19       -3.0108 -23.4246   -3.0094 -23.4246

     Landing dates match to the DAY, coordinates to ~0.002 deg, and all three stop on or
     before 1977-09-30, the day ALSEP was commanded off. These are Apollo 12, 14 and 16
     lunar seismometers. (*S12's `date_first` is the day-grid epoch, not its landing date,
     because the grid starts 1970-01-01 and its first two months predate day 0.)

     WHY NOTHING CAUGHT THIS FOR THREE MONTHS, and it is worth stating because the same
     blind spot will recur:
       * NETWORK CODE IS USELESS HERE. `XA` is a generic temporary-network code; this
         corpus also holds XA.MM01 (Massachusetts 1995), XA.O07H (Argentina 1987) and 15
         XA.SA* (South Africa 1997-99), all perfectly ordinary terrestrial stations.
       * SAMPLING RATE ONLY CATCHES TWO OF THE THREE. **XA.S12 is at exactly 1.0 Hz**, so
         the rate check that found S14 and S16 does not see it -- and S12 is the largest
         of the three, with 2,830 vertical days.
       * COORDINATES ARE THE ONLY TEST THAT WORKS, because selenographic latitude and
         longitude are perfectly valid terrestrial numbers. Nothing was malformed.

     WHAT IT COSTS TODAY: 5,380 vertical days, 5.99 GB shipped to atos, 17 pairs and 5,907
     shared days, each carrying a `dist_km` computed as an Earth-surface great circle
     between selenographic coordinates -- a distance between nothing. Small, and every one
     of them is a job the index would have scheduled and a "Rayleigh arrival" somebody
     would later have tried to interpret.

     THE FIX IS A SHARED MODULE, NOT ANOTHER LOCAL LIST. `production/not_earth.py` holds
     all seven known non-terrestrial seismic deployments (six ALSEP + InSight) and the
     position test, and every layer imports it -- precisely because the Mars exclusion
     lived in one script's local constant and the Moon was never added to it.

       `stage6_index.py`      schema 1 -> 2, adds `not_earth` and `not_earth_site`. This
                              is the layer everything else reads. Checked from the
                              MANIFEST position first so a station we do NOT hold is still
                              answered, then refined from the product's own coordinates.
       `stage7_effective.py`  `lunar_stations()` now calls the shared module.
       `not_earth.py`         carries its own known-good / known-bad `self_test()`.

     VERIFIED, both directions, on legacy BH `debug` (jobs 31682843, 31682844):
       known-good  shard 0/200, 10 ordinary stations -> 0 flagged
       known-bad   shards 130-134, 60 stations -> exactly 5 flagged, all five Apollo
       **including S11 and S15, whose product coordinates are NaN** because one is retired
       and the other was never delivered -- they are caught from the manifest position,
       which is why the check runs before the missing-product early return.

     *** REMOVED FROM THE INDEX, RETAINED ON DISK -- PI, 2026-12-07: "Remove moon from
     index. No need to delete from archive: retire." DONE. ***

       stage6_index.py      schema 2; the three carry `status = retired_not_earth` and are
                            excluded from every corpus total. `present_in_corpus` stays
                            TRUE -- it is a statement about the filesystem and the file is
                            still there. Setting it false would make them read as permanent
                            drift on every future `stage6_ship.py plan`.
       stage7_effective.py  drops them BEFORE the matmul, so they never become pairs at
                            all. The flag columns are kept as a standing assertion that
                            must now read zero, and it does: `pairs_not_earth = 0`.
       atos archive         UNTOUCHED. All 1,712 shards still there, plus a new
                            `RETIRED_not_earth.md` recording which three and why.

     THE REBUILD WAS SURGICAL, AND THAT WAS CHECKED RATHER THAN HOPED. Comparing the new
     index against the old field by field: the lunar rows changed and **no other row did**
     -- including every `product_sha256`. So the 6C incremental baseline still holds and
     `plan` still returns 0 shards to ship. (jobs 2693119 build, 2693217 reduce+diff,
     2693345 promote+regenerate.)

     THE CORPUS AFTER REMOVAL:

                               before        after
       products in corpus       1,712        **1,709**
       products on disk         1,712          1,712   (unchanged -- retired, not deleted)
       days_Z               1,788,040    **1,782,660**
       days_3c              1,725,724    **1,720,710**
       channel_days         7,250,261    **7,231,163**
       vertical stations        1,497        **1,494**
       pairs                  282,498      **282,481**
       off-rate stations           24           **22**   <- the two lunar ones are gone,
                                                            so ROUND 6 point 4's "22, not
                                                            24" is now mechanically true

     Still open as question 8: whether to also amend the LOCKED MANIFEST, which still
     carries all five (including S11 and S15, which were never delivered). That is the same
     operation the Mars deletion performed and it needs the same explicit approval.

  4. DOWNSAMPLING TO 1 Hz: THE POPULATION IS 22, NOT 24, AND THE RATES ARE EXACT RATIONALS

     Remove the two lunar stations and the resampling target is **22 terrestrial stations**,
     all at exactly **125/124 Hz** (sample interval 124/125 = 0.992 s, 697 samples of drift
     per day). They are short temporary deployments, 1999-2007, 10-604 days each:
     BL.* (Brazil, 7), XT.* (Caribbean, 4), YF.* (Mediterranean, 4), YS.* (Pacific, 4),
     ZL.* (Gulf of California, 3).

       pairs with any off-rate end            3,590   1.27% of 282,498
       pairs needing a resample (XOR)         3,519   the other 71 are both off-rate at
                                                      the SAME rate and already agree
       shared days in those                 694,027   0.47% of the corpus

     125/124 is a clean rational resample -- exact, standard, no approximation.

     A SEPARATE AND SMALLER POPULATION NEEDS NOTHING AT ALL. Four more stations are off
     1.0 Hz by 20 ppm or less, which is under 2 samples of drift per day and physically
     irrelevant. They fail only an EXACT float comparison. Resampling them would be a
     lossy no-op; the fix for those is a tolerance in the dt check, not a transformation
     of the data.

     RECOMMENDATION -- RESAMPLE ON READ, NOT BY REWRITING THE ARCHIVE. The correlation
     engine resamples the off-rate station's day as it loads it, keyed off the
     `needs_resample` flag. The archive stays what the provider sent (principle C: preserve
     what you cannot reconstruct), the operation is reversible, and no re-package, no
     re-verification and no new archive sync is needed for 0.47% of the corpus. Rewriting
     22 shards to gain 1.27% of pairs would put a lossy transformation into the only copy
     of that data.

---

PROPOSED DESIGN     *** BUILT 2026-12-08 AS SPECIFIED. See ROUND 7 for the result. ***
                    Row counts below predate the lunar removal: `pairs.parquet` is
                    282,481 rows, not 282,498. Nothing else in this section changed.

  TWO TABLES, BOTH DERIVED, BOTH REBUILDABLE, AUTHORITATIVE FOR NOTHING — same contract as
  the Stage 6B index, for the same reason: anything that can drift from the shards must be
  cheap to regenerate rather than trusted.

  NO PROXIMITY / BAND / DISTANCE RANKING (PI, 2026-12-07). Under day-major the I/O is
  identical whatever order pairs sit in, so a proximity rank buys nothing. The only
  scheduling metric that means anything is TIME TO COMPLETENESS, and it has a concrete
  definition: a pair is complete when its last shared day-window has been accumulated.
  `dist_km` stays as a COLUMN -- it is free and every consumer wants it for interpretation
  -- but it is not a key.

  `pairs.parquet` — one row per pair with >= 1 shared day (282,498 rows)
      sta_a, sta_b                 ordered so the key is stable
      shared_days_Z                exact, from the matmul
      shared_days_3C               so a full-tensor job needs no rebuild
      shared_days_effective        FILL-WEIGHTED -- the floor applies to this, not to raw
      first_shared_day, last_shared_day, n_chunks_spanned
      dist_km, az_ab, baz          columns, not ranking keys
      deg_a, deg_b                 diagnostic
      broadband_a, broadband_b     false for the 28 short-period-only stations
      patch_level_a, patch_level_b clock-quality gate

  `day_jobs.parquet` — one row per (day, station) for days with >= 2 active stations
      day_index, date, station, fill, n_active_that_day, n_wanted_pairs_that_day
      This IS the scheduler's work list: group by day, and each group is one self-contained
      job. `fill` travels with it so the per-window gate can be applied without reopening
      the shard.

  ITERATION ORDER: DAY-MAJOR WITH A PAIR MASK.
      For each day: load the active stations' vertical traces once, correlate only the
      pairs present in `pairs.parquet` above the chosen floor, accumulate into per-pair
      stacks. Gets the 167x I/O saving AND skips unwanted arithmetic. Stacking is
      associative, so days partition freely across array tasks with a per-task partial
      stack merged at the end — the same "parallel produce, serial merge" split the
      packaging campaign already uses.

  WHAT THE INDEX MUST NOT DO. It must not become a second source of truth about coverage.
  It is a function of `stations.parquet` + `station_days.parquet`, which are themselves a
  function of the shards. Rebuild it, never patch it.

---

OPEN QUESTIONS FOR PI — these are decisions, and they are not mine to make

  *** ALL THREE BLOCKERS ANSWERED BY THE PI, 2026-12-07. THE INDEX BUILD IS UNBLOCKED. ***
  Question numbers are kept as written, including the duplicate 3/4 pair, because
  renumbering would break citations for nothing.

  THE THREE ANSWERS, AND WHAT THEY BIND:

    Q1  "Go with the correct window and overlap."
        -> 6 h windows, 50% overlap, **7 windows per day**, which is what
           `nwin = floor(24/winlength_hours)*2 - 1` already computes. The 4-window
           convention is retired; it was never in the code, only in Round 2's arithmetic.
        Round 2B's comparison is UNAFFECTED, and it is worth saying why rather than
        re-deriving it: segments = pairs x shared_days x windows_per_day, so changing
        windows/day scales BOTH floors by the same factor and the ratio is invariant. A
        7-day floor is still +28.6% pairs for +1.8% compute. Only the absolute figures
        move, by 7/4: 0.595 -> **1.041 billion** segments at >=90 d, 0.606 -> **1.061
        billion** at >=7 d. Round 3's memory table does not move at all -- the stack is
        one array per pair whatever the window count; only `coh_num` rises.

    Q2  "Dispersion is the use case but let's track bias and have a way to filter."
        -> NO BUILD-TIME FILL GATE. The index is built at >= 1 shared day, as already
           settled, and fill enters as COLUMNS, not as a filter:
             `fill`                       per station-day (the corpus-wide scan)
             `shared_days_effective`      per pair, fill-weighted
             `shared_days_effective_min`  the optimistic bound
             `shared_days_ge_<theta>`     the FILTER, at theta in {0.01 ... 0.99}
             `amplitude_bias`             the TRACKING, = 1 - effective/raw
        `amplitude_bias` is a column rather than a sentence in this document deliberately
        (PRINCIPLES.md: every rule that held was compiled into tooling). Dispersion
        picking ignores it -- SNR is a ratio and the bias cancels; amplitude-bearing work
        multiplies it back. It is emitted by `stage7_effective.py`.

        *** AND IT BINDS THE PRODUCTION RUN TOO, NOT JUST THE INDEX (clause T5). *** A
        bias tracked only in the index is not tracked, because the index can drift from
        what a run actually stacked. Stage 8 must write `coh_num_effective` -- the
        fill-weighted window count -- ALONGSIDE FastMSPEC's raw `coh_num`, so the bias is
        recoverable from the OUTPUT and not merely predicted from the input. Two integers
        per pair. This is a Stage 8 requirement and is recorded here because that is where
        it was decided.

    Q3  "Go ahead on [tackling] clock issues."
        -> MEASURED, AND THERE IS NOTHING TO ADMIT OR EXCLUDE. Every consolidated product
           AND every source shard the merge consumed carries `patch_level = 3`, with zero
           `patch_level_mixed`:

             consolidated products      1,712  all level 3,  0 mixed
             source shards consumed     2,826  all level 3,  0 mixed
             stations whose campaigns disagree on patch_level       0
             pairs with a pre-patch end           0 of 282,498  (0.00%)
             shared days lost if pre-patch excluded   0 of 151,461,932

        READ FROM THE SOURCES, NOT JUST THE PRODUCTS, AND THAT WAS THE POINT.
        `consolidate.py:371` copies group attrs from `handles[0]` -- the FIRST contributing
        campaign only -- so a product whose v1 contribution was pre-patch and whose v2 was
        patched would still read 3 and the corpus would look clean without being clean.
        Scanning all 2,826 sources is what makes the zero real rather than inherited.
        `clockscan.py`, legacy BlueHive `debug`, job 31682476.

        STILL CARRY `patch_level_a` / `patch_level_b` as columns. The answer is zero today;
        a Stage 6E re-package at a different pipeline level would change that silently, and
        a column costs nothing.

  SETTLED BY THE PI 2026-12-07, no longer open: the algorithm is FastMSPEC; iteration is
  day-major; proximity/band/distance ranking is DROPPED in favour of time-to-completeness;
  the floor drops 90 -> 7 if the algorithm supports it, and is a QUERY filter on an index
  built at >= 1 so no algorithm change ever forces a rebuild; band-limiting is DEFERRED as
  the only lossy step; hoisting is approved subject to a correctness test first.

  1. WINDOWS PER DAY.  **ANSWERED — 7 at 6 h, 50% overlap. See THE THREE ANSWERS above.**
     `nwin = floor(24/winlength_hours)*2 - 1`
     with 50% overlap gives **7 windows at 6 h, not 4**. Which convention is intended? It
     changes `coh_num` and the stack SNR, not the memory. Round 2B's "+1.8% compute"
     arithmetic was done at 4 windows/day; at 7 the segment counts rise by 75% and that
     comparison should be re-read before it is quoted. Stage 5's five-pair test used 7, the
     code's own number, and says so — it did not pick a default for the pipeline.

  2. MINIMUM FILL.  **ANSWERED — no build-time gate; track bias, filter by query. See
     THE THREE ANSWERS above.** The corpus-wide scan (ROUND 5) gives the
     numbers the decision needs: 6.07% of vertical days below 99% full, 1.53% below 10%,
     and 4,524 station-days ENTIRELY ZERO. The cost of a floor is measured — theta = 0.9
     removes 2.7% of pairs — and so is what it buys: a 5.00% amplitude bias, bracketed to
     0.018 percentage points. What fill fraction makes a DAY usable, and a WINDOW?
     ROUND 5 point 4 narrows what is at stake: the bias is in amplitude, not SNR, so this
     is urgent for amplitude-bearing science and cosmetic for dispersion picking. No
     default has been chosen here.

  3. PRE-PATCH CLOCKS.  **ANSWERED — there are none. 0 of 2,826 source shards and 0 of
     1,712 products are pre-patch. See THE THREE ANSWERS above.** The question was whether
     stations whose timing offsets were never banked are admissible; the corpus contains no
     such station, so it does not arise. Tallied corpus-wide rather than sampled, which is
     the lesson ROUND 5 point 6 paid for.

  4. MAXIMUM SEPARATION.  **ANSWERED — Stage 5 D3, 2026-12-07.** No cap. The >10,000 km
     paths are what light the ocean basins and the poles, where this network's coverage is
     unexpectedly good, and an 18,348 km pair returns a clean 3.74 km/s Rayleigh arrival
     from 2% of its data. `dist_km` is a column and a flag, not a build-time filter.

  3. SHORT PATHS. **Recorded, deferred.** There are none below 100 km and only 5,371 below
     1,000 km. Stage 5 D2 quantifies the consequence: resolution is ~450 km at 25 s and
     scales as sqrt(period), so short-period work is not merely under-sampled, it is out of
     reach. Densifying would be the first change to Stage 0's fixed station set and needs
     explicit PI approval. Not a blocker for Stage 7.

  4. Z-Z ONLY, OR THE FULL TENSOR? Still open, still not a blocker — ROUND 2D's fix (carry
     both `shared_days_Z` and `shared_days_3C`) means the answer never forces a rebuild, and
     ROUND 5 confirms it at 268,248 pairs 3C against 282,498 Z.

  5. WHICH FEW PAIRS FOR THE STAGE 5 TEST?  **DONE 2026-12-07 — see Stage 5 result 6.**
     Three named pairs ran as proposed; the two regime slots were chosen by query with
     already-used stations EXCLUDED, because taking the maximum shared-day pair put G.DRV in
     three of five. Final set and outcome:
       CI.ISA - CI.VTV      161 km   SNR 93.2 @ 10-40 s
       CH.SLE - G.SSB       409 km   SNR 59.2
       G.DRV  - PS.SYO    3,751 km   SNR 36.1
       G.TAM  - GE.RGN    3,590 km   SNR  7.9   (median regime)
       CI.CIA - G.CRZF   18,348 km   SNR  3.0   (antipodal)
     All five return fundamental-mode Rayleigh at the right group velocity from 200 days.

  6. KEY ON (station, CHANNEL)?  **ANSWERED: NO — THE UNION IS CORRECT. 2026-12-08.**
     Tried in ROUND 8 and **withdrawn in ROUND 9** on the PI's correction: *"lhz and bhz
     are the same since they've been resampled to the same frequency."* They are. Stage 3
     brings every channel to 1 Hz and `select_lowest_rate_band` keeps ONE band PER DAY
     (PI rule, 2026-09-30; R-20), so a station's vertical channels are interchangeable
     sources for one stream that partly PARTITION its days. Keying on one discarded
     **51,102 station-days** of real data.
     `shared_days_Z` = 151,456,025, union-keyed, as it was in schema 1. What a reader
     genuinely needs — which dataset to open — is a **per-day** fact and is now
     `day_jobs.channel`.

  7. Twenty-four vertical-bearing stations are not at 1.0 Hz (ROUND 5 point 6),
     22 of them by 8,064 ppm = 697 samples of drift per day. `prepare_data` refuses a dt
     mismatch, so these are not jobs with the 1.0 Hz bulk.
     **ANSWERED 2026-12-07: downsample to 1.0 Hz** (PI). Recommended ON READ via the
     `needs_resample` flag rather than by rewriting the shards -- see ROUND 6 point 4. The
     population is 22, not 24: the other two are lunar and are question 8's problem.

  8. NON-TERRESTRIAL STATIONS.  **MOSTLY ANSWERED 2026-12-07** (PI: "Remove moon from
     index. No need to delete from archive: retire."). DONE -- the three held products are
     `retired_not_earth`, excluded from every corpus total and from the pair table, and
     the bytes are untouched on disk and in the atos archive. ROUND 6 point 3 has the
     before/after and the verification.

     *** FULLY CLOSED 2026-12-08 (PI: "make manifest and corpus agree"). See ROUND 8
     points 7 and 8. *** The locked manifest is **1,994**; all five Apollo rows are gone,
     recorded in the Mars deletion's own changes schema, with the superseded manifest kept
     beside it. Both copies were amended -- the repo's and the deployed one eleven
     production scripts read.

     Two things fell out of doing it. `master.py init` still defaulted to the 2,000-row
     raw FPS output and would have re-deployed MARS; it now defaults to the amended
     manifest and refuses any manifest carrying an off-world station. And removing the
     rows removed the only coordinates we held for XA.S11 and XA.S15, which silently
     un-flagged them -- fixed by a station-code fallback and `not_earth_source`, index
     schema 3.

---

WHAT THIS STAGE WOULD COST TO BUILD

  The research took 2 seconds on data already in hand. Building the two tables is the same
  computation plus geometry and ranking — minutes, not hours, and no HDF5 reads. The real
  work is in the correlation engine that consumes them, which is a separate stage and
  should not be bundled into this one.

  Prerequisite: none. Stage 6C/6D can proceed in parallel; this reads the index, not the
  archive.

  >> MEASURED: **20.1 seconds**, 4 cores / 64 GB, BH3 `standard`, no HDF5 file opened.
  >> The estimate was right for the right reason — the arithmetic is one matrix product
  >> and one walk of the day grid.

---

ROUND 7 — THE BUILD (2026-12-08). THIS IS THE RESULT; EVERYTHING ABOVE IS THE DESIGN.

  `stage7_index.py`, jobs 2696870 (pass a) and 2696871 (pass b), BH3 `standard`, 20.1 s
  each. Output under `/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/`:
  `index_a/`, `index_b/` (the two determinism passes) and `current/` (the promoted copy,
  byte-identical to `index_a`).

  SAME CONTRACT AS THE 6B INDEX: **authoritative for nothing.** Both tables are a function
  of `stations.parquet` + `station_days.parquet` + the corpus-wide fill scan. Rebuild
  them; never patch them.

  1. THE TWO TABLES

     pairs.parquet       282,481 rows · 40 columns · 20,442,370 B
                         sha256 32c597961a96c59d4258b5861b5995a6b31f1f17611386839df703d65a2d8d37
     day_jobs.parquet  1,782,295 rows ·  9 columns ·  3,082,051 B
                         sha256 3dfced3f33a8663d0cc091f9af66186266660ab48efab42aea962ca08ebf9cf3
     stage7_manifest.json   totals, digests, chunk boundaries, and STAGE 8's requirements

     `pairs.parquet` PROMOTES `pairs_effective.parquet` rather than recomputing it — the
     matmul counts, the effective counts, the seven `shared_days_ge_<theta>` filter
     columns, `amplitude_bias`, `record_class`, `needs_resample` — and then CHECKS it: a
     fresh `C = B @ B.T` must agree with the promoted `shared_days_Z` on every one of the
     282,481 rows, and the promoted pair SET must equal "ever concurrent" exactly. It does.
     Promoting a file is trusting one, and principle A says check it.

     NEW in the build: `pair_id` (the dense integer address of the pair's slot in the one
     contiguous stack array, Round 2A), `az_ab`/`baz_ba`, `deg_a`/`deg_b`,
     `broadband_a`/`broadband_b`, `patch_level_a`/`patch_level_b`,
     `first_shared_day`/`last_shared_day` + their dates, `n_chunks_spanned`,
     `finished_in_one_chunk`.

  2. DETERMINISM — THE 6B BAR, AND IT CLEARS IT ON THE STRONGER READING

     Two independent builds agree not merely on the content digest but on the **file
     sha256 and the byte count** of both tables. 24 checks, 0 failed
     (`stage7_compare.py`, `COMPARE_RC=0`).

  3. RECONCILIATION — THE FOUR NUMBERS THE PIPELINE QUOTES, RECOVERED FROM THE TABLES

       products in corpus       1,709       from stations.parquet
       vertical stations        1,494       the pair population
       pairs                  282,481
       days_Z               1,782,660
       pair-days          151,456,025       <- THE ONE THAT IS REAL EVIDENCE

     The last one is the check worth having. `sum_pairs shared_days_Z` and
     `sum_days C(n_active, 2)` are computed by completely different routes — a matrix
     product and an ascending walk of the day grid — and they agree exactly. The day walk
     also asserts set membership in both directions: every pair active on some day is in
     the table (0 missing) and every table pair is active on some day (0 extra).

     day_jobs rows 1,782,295 + **365** station-days that fall on a day with fewer than two
     active stations = 1,782,660. Those 365 are not jobs and are correctly absent.

  4. *** A DAY WITH NO FILL ROW AND A DAY MEASURED AS EMPTY ARE DIFFERENT THINGS, AND THE
     RESEARCH TABLE COULD NOT TELL THEM APART. ***

     `stage7_effective.py` initialised its fill matrix to ZERO, so "not scanned" and
     "scanned and empty" were the same value, and its
     `index_present_days_without_fill_row = 4,331` reported both. Built with NaN for
     unmeasured instead:

       present vertical station-days, UNMEASURED              0
       present vertical station-days, measured EXACTLY ZERO   4,331

     So the 4,331 are all genuinely empty days, not gaps in the scan — ROUND 5 point 2's
     conclusion survives the lunar removal intact. `day_jobs.parquet` carries `fill_known`
     so no consumer is ever told "0% full" when the honest answer is "never scanned", and
     `fill_known` is True on every one of its 1,782,295 rows.

  5. *** ROUND 2A's "52.2% FINISHED BY ONE TASK" WAS MEASURED ON A PARTITION IT THEN TOLD
     US NOT TO USE. BALANCING THE LOAD COSTS CONTIGUITY. ***

     Round 2A measured pairs-finished-by-one-task on chunks of equal DAY COUNT, and in the
     same paragraph refined the scheme to equal PAIR-DAYS because the corpus is near-empty
     before 1990 and dense 2005-2025. Both are right; nobody noticed they pull against
     each other. Equal pair-days makes the dense era's chunks only a few hundred days
     wide, so a long-lived pair crosses more boundaries.

     Measured on the built index (`stage7_chunksweep.py`, job 2697155, BH3 `debug`):

       scheme            T   min pair-d   max pair-d   spread%  1-chunk%  merge   partials
       equal-pair-days   6   25,232,932   25,254,657      0.09      65.5   97,370   38.4 GB
       equal-pair-days  12   12,612,943   12,633,485      0.16      51.1  138,128   52.2 GB
       equal-pair-days  24    6,289,474    6,323,469      0.54      34.6  184,835   78.9 GB
       equal-pair-days  48    3,137,856    3,173,803      1.14      23.4  216,352  128.9 GB
       equal-days       12        4,872   38,936,727    308.46      65.3   97,949   37.4 GB
       equal-days       24        1,841   20,389,311    323.06      50.8  138,912   49.6 GB
       equal-days       48          812   10,628,632    336.82      30.5  196,379   73.4 GB

     Equal-days at T=24 reproduces Round 2A (50.8% against its 52.2%), which confirms that
     is what it measured. **And its load spread is 323%** — one task carries 20.4M
     pair-days while another carries 1,841, so T=24 buys about 7x of real parallelism, not
     24x. Equal pair-days holds the spread to 0.54%.

     COMPARED AT MATCHED COST RATHER THAN MATCHED T, EQUAL PAIR-DAYS SIMPLY WINS. Against
     equal-days T=24 (longest task 20.4M pair-days, 49.6 GB of partials, 50.8% single-chunk),
     equal-pair-days T=12 gives a longest task of **12.6M pair-days — 1.6x less wall clock —
     for 52.2 GB and the same 51.1% single-chunk.** Round 2A's "T = 12-24 is the sweet spot"
     survives; the reason it gave for it does not.

     BUILT AT **T = 24**, recorded in the manifest with every chunk boundary, because
     partial memory is not the binding constraint it was assumed to be: 78.9 GB spread over
     24 tasks is 3.3 GB per task. `n_chunks_spanned` is the one column that is relative to
     a partition, so the partition ships beside it; `stage7_chunksweep.py` recomputes it
     for any other T without rebuilding the index.

       chunk 0   1976-09-08 .. 2003-07-10   9,729 days   6,312,197 pair-days
       chunk 3   2008-11-22 .. 2010-03-17     481 days   6,307,466 pair-days

     Twenty-seven years of corpus and sixteen months of corpus are the same amount of work.
     That is the Round 2A refinement doing exactly what it was for.

  6. WHAT THE BUILD MEASURED THAT THE ROUNDS HAD NOT

     ONE VERTICAL STATION HAS NO PARTNER AT ALL. **SR.MAIO** — 90 vertical days,
     1975-10-03 to 1976-10-26, 36.300 N 59.494 E — recorded in a window when essentially
     nothing else in this corpus was recording (Round 1 result 4: fewer than 10 stations
     are ever concurrent before 1990). It is in the corpus, it is in `stations.parquet`,
     and it is in no pair. 1,493 of 1,494 vertical stations are schedulable.

     THE CORPUS'S REAL ERA, from the day grid rather than from a 5-year sampling:
       corpus day span       1972-06-29 .. 2026-11-29   (day 910 .. 20,786)
       days carrying a job   18,271 of 20,787; 2,516 days have fewer than 2 active
       active stations       mean 97.6 · median 72 · p90 212 · **max 262**
       the densest day       2014-12-01, 262 stations, 34,191 wanted pairs = C(262,2)

     BROADBAND: **1,462 of 1,494 (97.9%)**, 32 not. Round 4 point 3 said 28 short-period
     only and 7 MH-only out of 1,497. Measured now: 28 short-period only (SH 14, EH 11,
     EH;SH 3) and **4** MH-only. The three that left are the three Apollo stations — the
     ALSEP long-period channel is MH — which is an independent confirmation that the
     lunar removal landed where it was supposed to.

     TIME TO COMPLETENESS, which is the only ranking key: the shared-day SPAN is median
     364 days, p90 2,765, max 15,238; **23.2% of all pairs are complete before 2010** and
     need nothing from the back half of the grid.

     `patch_level` is 3 on BOTH ends of all 282,481 pairs, so Q3's "there are no pre-patch
     clocks" is now true of the built table and not only of the corpus scan.

  7. THE HOIST IS EXACT — ROUND 3's TEST, RUN BEFORE ANYTHING USES IT (PI)

     `stage7_mtm_verify.py`, job 2694687, BH3 `debug`. Real FastMSPEC, real environment,
     the production constants (`wband` 0.001, `cutoff` 1-1e-5, `epsilon` 1e-5) taken from
     the repo's own driver rather than invented. 6 stations, 2 days, 7 windows,
     N = 21,601 samples.

       worst relative L2 over 15 pairs     **0.000e+00**
       bitwise identical                   **15 of 15**
       bar asked for                        ~1e-15

     Hoisting is not merely within tolerance, it is the same bytes. That was not a
     foregone conclusion: `_complex_floor` depends on a GLOBAL max over the array it is
     handed, and the auto-spectrum branch is selected by an `x is y` IDENTITY check rather
     than by value, so a reorganisation had two specific ways to change the answer
     quietly. Neither fires.

     AND THE TEST CAN FAIL (rule 14 / clause T4). Perturbing one station's hoisted
     transform by one part in 1e-9 produces a relative L2 of 4.98e-10, and all 5 pairs
     touching that station are rejected by the same 1e-13 bar that passed the unperturbed
     run. A comparison that cannot fail proves nothing.

     MEASURED, AND ROUND 3 ASKED FOR IT: **r = 14 transition tapers** at N = 21,601
     ("`r` has not been measured here and should be"), with K = 36. So the densest day's
     hoisted working set is 262 stations x 7 windows x 10,801 bins x 14 tapers x 16 B =
     **4.4 GB**, between Round 3's r=10 (3.2 GB) and r=20 (6.3 GB) brackets.

     THE SAVING, ALREADY VISIBLE AT SIX STATIONS: 189.7 s inline against 5.5 s hoisted,
     **34x**, of which 2.6 s is the six transforms. The ratio grows with degree, and the
     hubs in this corpus reach 1,310 partners.

  8. WHAT WAS NOT DONE, DELIBERATELY

     * Stage 8 is NOT started. The correlation engine is a separate stage.
     * The two tables are research output under `run/`, like the fill scan. They are NOT
       in the 6B index, NOT in the atos archive, and shipping them would be an
       index-schema change and a rebuild, not a copy.
     * No floor was applied. The tables are built at >= 1 shared day and every floor is a
       query filter, so no later change forces a rebuild.
     * Band-limiting remains DEFERRED — the only lossy step, and still not taken.

---

ROUND 8 — THE CHEAPER INDEX, AND THE MANIFEST (2026-12-08, three PI decisions)

  PI, 2026-12-08: *"make manifest and corpus agree, make schema consistent and recent, go
  for cheaper index."* All three are done. Question 6 and question 8 are now CLOSED.

  STAGE 7 INDEX SCHEMA 2. `pairs.parquet` 282,481 rows x 53 columns.
  Every schema-1 column is kept, so Rounds 1-7 and Stage 5 still reconcile; the
  channel-keyed columns are ADDED beside them and are PRIMARY for Stage 8.

  1. *** THE INDEX IS 2.60% CHEAPER, AND THE PAIR COUNT DID NOT MOVE. ***

     Question 6 asked whether to key on (station, CHANNEL) rather than station. Keyed:

       shared days, union of each station's Z channels    151,456,025
       shared days, ONE named channel at each end         147,524,045
       pair-days that were never jobs                       3,931,980    **2.60%**

     THE PAIR POPULATION IS UNCHANGED at 282,481, and that is a property, not a
     coincidence: a union shared day means both ends held *some* vertical channel that
     day, so *some* channel pair covers it, so the per-pair maximum is at least 1. It is
     asserted in `stage7_compare.py` rather than assumed. **The correction does not change
     WHICH pairs are jobs. It changes what each job is worth.**

  2. THE AVERAGE HIDES THE SHAPE, AS IT DID FOR `amplitude_bias`

       pairs unchanged by keying        249,024   88.2%
       pairs that lose days              33,457
         median relative loss                        2.9%
         p90                                        30.3%
         max                                        68.9%
         largest single loss                     7,294 days  (CH.SLE - PS.TSK)

     So 2.60% corpus-wide is 0% for seven pairs in eight, and a third of the record for
     the worst tenth of the rest. Exactly the distinction ROUND 5 point 4b had to make
     about the fill bias, for the same reason: an aggregate invites "nothing to do here".

  3. *** ONE OF THIS PROJECT'S OWN PUBLISHED TEST PAIRS WAS OVERSTATED BY 42%. ***

     `CH.SLE - G.SSB` is one of Stage 5's five named NCF test pairs (409 km, SNR 59.2) and
     was cited in this document as "13,068 shared days, longest overlap in the corpus".

       union                     13,068 days
       LHZ at both ends           7,638 days      -41.6%

     The SNR result stands — that test stacked 200 days and measured what it measured —
     but the overlap figure beside it did not describe a job anyone could run. CH.SLE
     across all 1,489 of its pairs: 1,727,196 union days against 1,532,366 real ones.

  4. FLOORS BARELY MOVE, WHICH IS WHY THIS WAS CHEAP TO DO NOW

       floor        union   channel-keyed    delta
       >= 1       282,481         282,481        0
       >= 7       273,500         273,477      -23
       >= 30      252,433         252,241     -192
       >= 90      212,590         212,129     -461
       >= 365     101,646         100,549   -1,097
       >= 1825     20,923          19,995     -928

     Nothing about the schedulable population changes. Had Stage 8 run first and published
     a pair count or a day total, every one of those figures would have needed restating.

  5. HOW THE CHANNEL IS CHOSEN, AND WHY NOT THE OBVIOUS WAY

     Per PAIR, not per station. Picking each station's longest vertical channel
     independently can miss the overlap entirely: a station whose BHZ ran 2000-2010 and
     LHZ 2010-2020 must be read on LHZ for a partner that only recorded after 2010,
     whatever BHZ's total. The exact per-pair maximum costs one 2,082 x 2,082 matmul and a
     vectorised enumeration of each pair's channel combinations — 685,198 of them, 2.43
     per pair — because most stations hold one vertical channel.

       vertical channels                     2,082 over 1,494 stations
       stations holding more than one          508
       chosen:  LHZ 259,325 · BHZ 225,215 · HHZ 65,334 · SHZ 6,892 · EHZ 6,530 · MHZ 1,666

     `chan_a` and `chan_b` travel in the table, so Stage 8 opens a NAMED channel rather
     than rediscovering the choice. The fill-weighted and per-theta values are read from
     the SAME chosen pair, so a row is internally consistent.

     RECONCILES WITH ROUND 5 point 7: station-days union 1,782,660 against best-single
     1,731,558 = 2.95% inflation, where Round 5 measured 2.87% over 1,497 stations
     including the three lunar ones. The pair-level loss (2.60%) is SMALLER than the
     station-level one (2.95%) precisely because the choice is made per pair.

  6. *** A FLOAT32 MATMUL MADE THE TABLE UNREPRODUCIBLE, AND THE DIGEST CAUGHT IT. ***

     The first schema-2 build failed its own determinism check: two independent runs
     differed on **214,264 rows** of `shared_days_effective_chan`, by up to 0.054 of a
     day, and on `amplitude_bias_chan` derived from it. Every other column of 53 — including
     `chan_a`, `chan_b` and all seven integer theta columns — was bit-identical.

     THE DIAGNOSIS IS THE USEFUL PART. `Fc @ Fc.T` sums NON-INTEGER fills, and BLAS picks
     its accumulation order from whatever thread count and blocking it chooses at runtime;
     float addition is not associative. The integer matmuls were safe for a reason that is
     worth writing down rather than rediscovering: a sum of 1.0s stays exact in float32
     below 2^24, whatever the order, and the largest count here is 15,238.

     FIXED by not using a matmul: the fill-weighted value is now an explicit reduction over
     only the 282,481 CHOSEN channel pairs, in float64, row-wise. `sum(axis=1)` over a
     contiguous (block, days) array has an order fixed by the day count alone, so the
     result does not depend on block size, thread count or machine. It is also less work
     than the 2,082 x 2,082 product it replaced.

     This is the determinism bar earning its keep. Nothing about the numbers was WRONG —
     a 0.05-day difference changes no conclusion — but a table that cannot be rebuilt to
     the same bytes cannot tell a real change from a scheduling artefact later, which is
     precisely what Round 4 point 4 asks of the stack.

  7. THE MANIFEST AND THE CORPUS NOW AGREE — QUESTION 8 CLOSED

       locked manifest   1,999 -> **1,994**     the five Apollo rows removed
       corpus             1,709 products         unchanged; nothing deleted anywhere

     Done with `amend_manifest_not_earth.py`, which imports `not_earth.py` rather than
     carrying a list, keeps the superseded manifest beside the new one, and records the
     deletions in the SAME `action,rank,old,new,band,dist_deg,note` schema the Mars
     deletion used in September. Ranks are NOT renumbered, for the same reason stage and
     rule numbers are not: things cite them.

     BOTH COPIES, because one would not have been enough (clause T5): the repo's
     `metadata3/fps_stations_v2.csv` and the deployed `ROOT/manifest/fps_stations.csv`
     that eleven production scripts actually read.

     *** AND THE SEPTEMBER MARS FIX HAD A HOLE THIS FOUND. ***
     `master.py init` defaulted to `metadata3/fps_stations.csv` — the 2,000-row raw FPS
     output, which still contains XB.ELYH0 (InSight, on Mars, rank 693) *and* all five
     Apollo stations. Nothing had re-run `init` since September, so it never fired; a
     re-init with default arguments would have deployed Mars straight back into the
     manifest every production script reads. The deletion bound one file and not the
     layer that regenerates it — clause T5, in the same place it was diagnosed.
     Fixed two ways: the default now points at the amended manifest, and
     `_refuse_off_world` makes `master.py init` FAIL CLOSED on any manifest containing an
     off-world station, so a `--manifest` argument cannot smuggle one in either.
     Verified both directions: refuses the 1,999-row pre-amendment file naming all five,
     accepts the 1,994-row one.

  8. A REGRESSION THIS CREATED, CAUGHT THE SAME HOUR — INDEX SCHEMA 3

     Removing the manifest rows removed the only COORDINATES we held for XA.S11 and
     XA.S15. Neither was ever delivered, so there is no product to read a position from
     either, and the positional test — the only test Round 6 said works — had nothing to
     work with. Both silently reverted to looking like any other retired or absent
     station: `not_earth = False`, no site, no reason.

     The manifest and the corpus agreed, and **the reason they agreed stopped being
     answerable from the index**, which is most of what the index is for.

     `not_earth.py` gains `NON_TERRESTRIAL_STATION_CODES`, consulted ONLY when no position
     exists anywhere, and `stage6_index.py` goes to schema 3 with `not_earth_source`
     recording WHICH test answered. Position still wins wherever there is a position:

       XA.S11  retired            not_earth=True   station_code_fallback
       XA.S12  retired_not_earth  not_earth=True   product_position     2,830 days
       XA.S14  retired_not_earth  not_earth=True   product_position       716
       XA.S15  absent             not_earth=True   station_code_fallback
       XA.S16  retired_not_earth  not_earth=True   product_position     1,834

     The residual risk is stated in the module rather than hidden: a future terrestrial
     station named XA.S11 arriving with NO coordinates would be wrongly flagged. One with
     a real position is tested on that position and never reaches the fallback.

  9. THE ARCHIVE INDEX IS CURRENT — release `20261208_v2`

     The atos copy was schema 1, shipped with `20261207_v1`, and predated both the lunar
     removal and this amendment. The index was rebuilt and committed.

       plan                 1,712 products in the archive, **TO SHIP 0** — the manifest
                            amendment changed no product bytes, as expected
       committed            stations.parquet, station_days.parquet, index_manifest.json
       verified AT REST     sha256 computed ON ATOS matches the local index exactly
       archive now reads    index_schema 3 · in_fps_manifest 1,994 · products 1,709

     The superseded index is kept at
     `stage6/index_archive_20261208_pre_manifest_amend/`, and `stage6_ship.py commit`
     refuses to record a release if any index file fails to upload — the baseline is what
     makes the next sync 13 files instead of 2 TB.

 10. WHAT STILL HAS NOT BEEN DONE

     * `shared_days_3C` is still UNION-keyed. A 3-component job reads one channel per
       COMPONENT and needs the same treatment. It is not scheduled, so it was left undone
       rather than done carelessly, and the manifest says so under `channel_keying.note_3c`.
     * Stage 8 is still not started.
     * Band-limiting is still deferred.

  *** ROUND 8 POINTS 1-6 ARE WITHDRAWN. The channel keying was WRONG and was reverted the
  same day; see ROUND 9. Points 7-9 (the manifest, the Mars hole, the archive index) stand
  unchanged. ***

---

ROUND 9 — THE CHANNEL KEYING WAS WRONG, AND THE REASON WAS ALREADY WRITTEN DOWN
          (2026-12-08, PI correction)

  PI: *"lhz and bhz are the same since they've been resampled to the same frequency.
  Connect and evaluate."*

  THE CORRECTION IS RIGHT AND ROUND 8's PREMISE WAS BACKWARDS. Round 8 treated a station's
  vertical channels as competing ALTERNATIVES — pick one, count only its days — and on that
  basis removed 3,931,980 pair-days as "days no correlation could read". They are not
  alternatives. They are **interchangeable sources for one 1 Hz stream**, and keying on one
  of them discards real data.

  1. THE RULE WAS IN THE CODE AND IN THE ISSUES LOG THE WHOLE TIME

     `orchestrator.select_lowest_rate_band`, called at `orchestrator.py:810`, keeps exactly
     ONE band **PER DAY**: *"LH, else BH, else HH — always choose the channels with lowest
     sample rate"* (PI rule, 2026-09-30; R-20). Its own docstring says *"Chosen per day,
     since band coverage changes over a station's lifetime."* Stage 3 then decimates
     whatever survived to 1 Hz and removes the response.

     So a shard holding both `BHZ` and `LHZ` is not holding two versions of the same days.
     It is holding **one 1 Hz vertical stream whose days are filed under whichever band code
     won that day.** R-18 records the same structure from the other side: *"LH is 93.0%
     complete while BH is 74.2% across 4x fewer operating days, on the same stations."*

     *** THIS SHOULD HAVE BEEN READ BEFORE THE KEYING WAS BUILT, NOT AFTER. *** Round 5
     point 7 found the union inflation from the BYTES and concluded "the index unions LHZ
     and BHZ; a correlation picks one". The first half was an observation; the second was
     an inference about the pipeline, and the pipeline's own packager already answered it.

  2. MEASURED THREE WAYS BEFORE REVERTING — the PI said "evaluate", so none of this rests
     on the argument above alone.

     (a) THE DAYS PARTLY PARTITION. Over the 508 multi-channel stations' 986,694
         station-days:

           held by EXACTLY ONE channel    521,244   52.8%
           held by TWO OR MORE            465,450   47.2%
           held ONLY by a NON-DOMINANT channel        **51,102 station-days**

         That last line is what Round 8 was throwing away. For 13 stations the minority
         channel is the sole holder of more than 1,000 days.

     (b) WHERE BOTH ARE PRESENT, THEY AGREE. `stage7_chanpair_eval.py`, legacy BH `debug`,
         job 31684399: 40 clean stations + 13 R-22 collisions, 8 days each, 421 usable
         day-comparisons, read from the bytes.

           correlation in the 20-100 s band   median **0.979**   p95 0.99996
           lag at maximum correlation          **exactly 0 on 91.3%** of day-pairs
           amplitude ratio in band             median 0.90
           r > 0.95                            78.4%

         The R-22 collision group was sampled SEPARATELY, because those stations' two
         channels may be two different instruments and averaging them in would have
         described neither population. They look the same (median r 0.983), which is itself
         informative: this is not a sensor-identity effect.

     (c) SPLICING THE TWO BUYS NOTHING. On days where both exist, the union of their
         non-zero samples beats the better single channel by a **median 0.001%** of a day.
         So there is no case for sample-level merging — just read the better one.

     HONEST LIMIT OF (b): 8.4% of day-pairs correlate below 0.5. The band-pass runs on the
     contiguous day including gap zeros, so a day where the two channels have different gap
     structure gets ringing and decorrelates for a reason that is an artefact of the
     measurement, not of the data. The central result — median 0.98, zero lag — is not
     sensitive to that tail, and the decision does not rest on (b) alone.

  3. WHAT CHANGED, AND THE CHECK THAT MAKES THE REVERT CREDIBLE

     Schema 2's per-pair columns are **WITHDRAWN**: `chan_a`, `chan_b`,
     `shared_days_Z_chan`, `shared_days_effective_chan`, `amplitude_bias_chan`,
     `days_lost_to_union`, and the seven `shared_days_ge_<theta>_chan`.
     `shared_days_Z` — the union — is the usable day count again, as it was in schema 1.

     **`pairs.parquet` now hashes to `32c597961a96c59d4258b5861b5995a6b31f1f1761…`, which
     is byte-for-byte the table the first build produced before any keying.** The revert is
     therefore exact and not merely approximately undone.

  4. THE CHANNEL STILL HAS TO BE NAMED — AND IT BELONGS IN `day_jobs`, NOT IN `pairs`

     This is the part Round 8 got right for the wrong reason. A reader *does* need to know
     which dataset to open, because on 47.2% of a multi-channel station's days there are two
     and reading both would double-count the same ground motion. But that is a **per-DAY**
     fact about a station, not a per-pair one — the same station can legitimately be read on
     LHZ one day and BHZ the next, which a single per-pair choice cannot express at all.

       `day_jobs.parquet`  + `channel`                 the dataset to open that day
                           + `n_channels_that_day`     1 for 73.9% of rows, 2+ for 26.1%

     Chosen as the day's **highest-fill** channel, tie-broken by the packager's own
     preference L > B > H > M > S > E. Fill first because by the time a day reaches the
     product every channel is already 1 Hz, so the cost argument that made "lowest rate" the
     packaging rule no longer applies; and choosing on fill keeps `day_jobs.channel`
     consistent with `day_jobs.fill`, which is the max over that day's channels. The build
     asserts both — every row names a channel (0 do not) and the named channel's fill equals
     the row's fill.

     Six distinct vertical channels are named across the corpus. 1,782,295 of 1,782,295 job
     rows carry one.

  5. WHAT THIS COSTS AND WHAT IT RESTORES

       shared days, the number Stage 8 will use    **151,456,025**   (union, restored)
       what Round 8 would have used                 147,524,045
       restored                                       3,931,980 pair-days

     Round 8 point 3's headline — "CH.SLE – G.SSB overstated by 42%" — is **withdrawn**.
     13,068 is the right number for that pair. What is true, and was true before Round 8, is
     that a correlation must open ONE channel per station-day; it may open a different one
     on a different day, and `day_jobs` now says which.

  6. THE LESSON, WHICH IS NOT "READ MORE CAREFULLY"

     Round 8 measured the union inflation precisely, asserted the invariants around it
     correctly, verified its determinism, and was wrong, because the quantity it computed
     so carefully was not the quantity the pipeline needed. Nothing in the determinism bar,
     the reconciliation checks or the 31-check comparator could have caught that — they all
     verify internal consistency, and the error was in the premise.

     The thing that would have caught it was reading `select_lowest_rate_band` before
     keying on channels, and it is three calls up from the data the index is built on. The
     PI's own 2026-09-30 rule, recorded in the function's docstring and in R-20.
     **A derived table cannot be validated against itself.** Before keying an index on a
     field, read the code that WROTE that field.
