━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 7 — PAIR JOB INDEX AND CORRELATION SCHEDULING
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

**This is RESEARCH and a DESIGN, not a result.** PI direction 2026-12-07: research and
plan before implementation. Nothing here is built. The measurements below are real and
were taken from the Stage 6B index; the design they argue for is a proposal.

**It is numbered 7, but it runs BEFORE Stage 5 closes.** Stage 5's DECISION field is still
an unfilled template, and three of the four questions it asks ("the delivered pair count as
a floor", "whether any maximum-separation limit should be adopted", "whether the 90-day gate
stands pending measurement") are exactly what this stage measures. Stage 5 closes using
these numbers, then tests a few pairs. Stage numbers are labels, not an execution order —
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

PROPOSED DESIGN

  TWO TABLES, BOTH DERIVED, BOTH REBUILDABLE, AUTHORITATIVE FOR NOTHING — same contract as
  the Stage 6B index, for the same reason: anything that can drift from the shards must be
  cheap to regenerate rather than trusted.

  `pairs.parquet` — one row per pair with >= 1 shared day (282,498 rows)
      sta_a, sta_b                 ordered so the key is stable
      shared_days_Z                exact, from the matmul
      first_shared_day, last_shared_day
      dist_km, az_ab, baz          great-circle geometry
      min_period_s                 what the separation physically supports (>= 3 wavelengths)
      deg_a, deg_b                 diagnostic, not a scheduling key
      era_span                     which 5-year buckets the overlap falls in
      rank_proximity, rank_duration, rank_composite

  `day_jobs.parquet` — one row per (day, station) for days with >= 2 active stations
      day_index, date, station, n_active_that_day, n_wanted_pairs_that_day
      This IS the scheduler's work list: group by day, and each group is one self-contained
      job whose working set is at most 90 MB.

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

  1. SHARED-DAY FLOOR. 90 days keeps 212,606 pairs; 365 keeps 101,650; 730 keeps 46,198.
     Stage 5's template asks "whether the 90-day gate stands pending measurement" — this is
     the measurement. What is the floor?

  2. MAXIMUM SEPARATION. 97,435 pairs exceed 10,000 km, where the stationary-phase
     approximation for surface-wave Green's function retrieval is strained and the
     correlation is dominated by a small azimuthal band of sources. Adopt a cap, or keep
     them and flag them?

  3. SHORT PATHS. There are none below 100 km and only 5,371 below 1,000 km. If short-period
     work matters, that needs a deliberate densification decision — and it would be the
     first change to Stage 0's fixed station set, which requires explicit PI approval.

  4. Z-Z ONLY, OR THE FULL TENSOR? This research measured vertical only. Horizontals exist
     for most stations but add 8x the correlation work and need consistent N/E vs 1/2 slot
     handling (a trap that has already produced wrong completeness numbers twice).

  5. WHICH FEW PAIRS FOR THE STAGE 5 TEST? The PI asked to test only a few. The index makes
     that a query rather than a guess. A defensible set of 5 spanning the real regimes:
       CI.ISA  - CI.VTV    9,364 shared days,   161 km   shortest well-sampled path
       CH.SLE  - G.SSB    13,068 shared days,   410 km   longest overlap in the corpus
       G.DRV   - PS.SYO       hub-hub, polar, several thousand km
       one pair at ~3,000-5,000 km   the median-regime workhorse
       one pair > 15,000 km          the antipodal stress case
     Confirm or replace.

---

WHAT THIS STAGE WOULD COST TO BUILD

  The research took 2 seconds on data already in hand. Building the two tables is the same
  computation plus geometry and ranking — minutes, not hours, and no HDF5 reads. The real
  work is in the correlation engine that consumes them, which is a separate stage and
  should not be bundled into this one.

  Prerequisite: none. Stage 6C/6D can proceed in parallel; this reads the index, not the
  archive.
