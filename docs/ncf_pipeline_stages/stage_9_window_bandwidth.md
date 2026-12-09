━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 9 — WINDOW LENGTH AND BANDWIDTH FOR A GLOBAL NETWORK
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

**STATUS 2026-12-09: OPEN. Nothing here is decided and nothing here blocks Stage 8.**

Opened because Stage 8's build answered its own questions and left three that are genuinely
separate, genuinely open, and not loose ends of an engine: **what `n` and `NW` should be for a
network whose median path is 9,509 km**, whether windows must cross day boundaries to get
there, and whether the band stays full.

PI, 2026-12-09: *"Decision is on choosing n and nw. These are open questions for our global
dataset, however we need to prioritize deployment before choice. Choice can come from informed
empirical tests."* Stage 8 deployed. This is the choice.

Numbers are append-only: this is 9 because 8 is taken, and nothing is renumbered.

---

WHY THIS IS NOT PART OF STAGE 8

  Stage 8 is the ENGINE, and it takes `(n, NW, m)` as parameters and records them in every
  partial's manifest. Whatever Stage 9 lands on is a flag, not a rebuild of the engine. At
  the measured **1,485 CPU-h** for the whole corpus, re-running the stack under a revised
  choice is well under a day of cluster time rather than a reason to guess now.

  The separation also keeps a real risk visible: a stack produced before this stage closes is
  a stack produced at parameters nobody has defended. Stage 8's DECISION says so.

---

HYPOTHESIS

  The governing relation is the one the PI stated and the FastMSPEC repo derives
  independently: **at longer station separation you need more frequency resolution, so the
  permitted bandwidth W shrinks, and the window length N must grow to keep the taper count
  usable.**

      2W  <~  Delta_f_zero = c / (2R)          resolving the Bessel-coherence zero crossings
      W_high = c / (4R)                        a frequency fixed by DISTANCE, independent of N
      NW = N * W                               so N must grow as R grows to hold NW up
      NW >= ~3                                 a HARD floor: below it FastMultitaper raises

  `NW_high ~ N*c/(4R)` is `docs/notebook5_revamp_progress.md`'s own derivation, and that
  document flags it **explicitly as speculative and not data-confirmed**. The lower bound
  (`NW_low ~ K_min/2`, from Haley & Anitescu's bias-variance MSE framework) is theory with no
  `K_min` yet. So the whole relation is a hypothesis here, not a result.

---

WHAT IS ALREADY MEASURED (Stage 8 RESULTS 9 and 10 — the two empirical inputs this starts from)

  1. THE CORPUS'S GEOMETRY. 282,481 pairs, from `pairs.parquet`:

       percentile     R          W_high        N at NW=3        N at NW=10
       p10        3,183 km     2.75e-04 Hz     3.0 h            10.1 h
       p25        6,206 km     1.41e-04        5.9 h            19.7 h
       **p50      9,509 km     9.20e-05        9.1 h            30.2 h**
       p75       12,992 km     6.73e-05        12.4 h           41.2 h
       p90       15,569 km     5.62e-05        14.8 h           49.4 h

       window      R_max at NW=3        share of pairs served
       6 h          6,300 km                  25.5%
       12 h        12,600 km                  72.3%
       24 h        25,200 km                 100.0%

     **The 6 h window Stage 7 fixed serves a quarter of this corpus at the bare taper floor,
     and the median pair needs a window longer than a day to reach NW = 10.** ADAMA's
     `winlength = 3` was chosen for a Madagascar regional array and does not transfer.

  2. THE HARD-CUTOFF PREDICTION IS REFUTED, AND THE SOFT ONE IS NOT.
     A derivation that smoothing caps the recoverable lag at `tau_max ~ N/(2*NW)` predicted
     that three of Stage 5's five pairs could not be seen at NW = 22.21. Measured
     (`stage8_bandwidth.py`, jobs 31686380/31686381, 15 days, against the single-taper
     reference): **no cliff** -- the 3,590 km arrival survives at 2.7x `tau_max`. What IS
     real is a monotonic decline in FastMSPEC's advantage with distance (19.7x / 16.0x /
     6.2x / 1.4x from 161 km to 18,348 km) and a window-length interaction:

                                6 h        12 h
         161 km,    NW 22.21   SNR 311      213      short windows win short paths
         3,590 km,  NW 10.8    SNR  12.2     37.0    3x
         18,348 km, NW 22.21   SNR   5.8     12.1    2x

     15 days only. The long pair's +/-700 s peak wander is within noise.

  3. `r` IS BOUNDED AND `K` IS NOT. Measured at N = 21,601: NW 22.21 -> K 37, r 14; NW 10.8
     -> K 15, r 13; NW 5.0 -> K 5, r 11; NW 3.5 -> K 2, r 11. This reproduces the repo's own
     NW = 5..400 sweep (r stays 11-20 while K grows 5 -> 790). **So NW is nearly free on the
     cost side** -- the correlate term pays for `r`, not `K` -- and the choice is a
     statistical one, not a budget one. That is the headline architectural argument for
     FastMSPEC and it is why this stage can be run on the science alone.

---

THE THREE QUESTIONS

  Q1. WHAT ARE `n` AND `NW`, AND IS ONE PAIR ENOUGH?

      PI, 2026-12-09: *"Choose n and NW with the correct band for only the pairs that need
      it."* A single global `(n, NW)` has to serve 127 km and 19,989 km at once. A
      regime-partitioned choice does not, and it is affordable: the transform term is 2.4%
      of the run, so running 2-3 configurations per station-day costs a few percent, not a
      multiple. `dist_km` becomes a PARAMETER SELECTOR, which does not conflict with Stage 7's
      "never a key" -- that rule is about scheduling rank.

      The exit condition is a measured table of (regime, n, NW) with the evidence for each,
      not a defended single number.

  Q2. MUST WINDOWS CROSS DAY BOUNDARIES?

      If the median pair needs N > 86,400 samples, the answer is yes, and **that is an
      architectural change, not a parameter.** Day-major can do it -- process days ascending
      and carry the previous day per station -- but:
        - a straddling window needs BOTH days present, which `day_jobs.fill` can answer in
          advance rather than discovering mid-run;
        - the window count per day drops below 1, so `coh_num` and `coh_num_effective`
          accounting changes shape;
        - the chunk boundaries become seams, and a pair's partial stacks stop being
          independent across chunks.
      The reference anticipated the range -- its own `zero_padding_list` runs to 172,800 s
      (48 h) -- but it pads to those lengths, it does not window across days.

  Q3. DOES THE BAND STAY FULL?

      Carried over from Stage 8's SETUP, still deliberately deferred: band-limiting is the
      only lossy reduction available, the useful band depends on distance AND on source
      excitation, and excitation is not knowable in advance. The pilot stacks are full-band
      and RAM-resident at 24.4 GB, so the band can become an OUTPUT of this stage -- SNR(f)
      measured from real stacks -- rather than an assumption in it.

---

PROPOSED METHOD — empirical, and it must be able to fail

  The instrument already exists: `stage8_engine.py ncf` stacks named pairs through the
  engine's own transform at any `(n, NW, m)` and reports arrival lag, group velocity and SNR;
  `stage8_bandwidth.py` does the same against the independently-verified 5% Cosine
  Single-Taper reference, which applies no spectral smoothing and so has no bandwidth-limited
  reach of its own.

  1. A STRATIFIED PAIR SET, not five. Stage 5's five span the distances but are five; the
     SNR differences this stage is reading are smaller than the pair-to-pair spread. Sample
     by distance decile from `pairs.parquet`, with a fill floor as a query filter, and keep
     the set fixed across the sweep so the comparison is within-pair.
  2. SWEEP `n` ACROSS 3/4/6/8/12/24 h AND `NW` ACROSS THE VALID RANGE, at enough days that
     the SNR is not noise -- Stage 8's 15-day runs were explicitly too few, and the 200-day
     exit test shows what a settled number looks like.
  3. MEASURE WHAT THE SCIENCE USES: arrival lag against the single-taper reference, group
     velocity, SNR, and the lag STABILITY across the sweep. Not dispersion curves -- picking
     is out of scope by PI instruction and ADAMA's picker converged on only 26% of FastMspec
     pairs anyway, which is a downstream problem this stage must not inherit.
  4. TEST THE RELATION ITSELF, both directions. If `W_high = c/(4R)` governs, SNR should
     degrade when `NW > N*c/(4R)` and not before. One prediction from it has already been
     refuted (Stage 8 RESULT 9); a sweep that cannot refute the rest is not evidence for it.

---

WHAT THIS STAGE MUST NOT DO

  * Not re-open the algorithm. FastMSPEC is settled (PI, 2026-12-07, reaffirmed 2026-12-09).
  * Not re-open the station selection. Stage 0 is fixed.
  * Not launch the full Stage 8 run. That is a separate PI approval.
  * Not pick a number and defend it afterwards. The exit condition is a measurement.

---

EXIT CONDITION

  A table of `(distance regime, n, NW)` with the measurement behind each row, a stated
  position on Q2 (cross-day windows: needed or not, and at what distance), and Q3 either
  answered from real stacks or explicitly re-deferred with its reason. Then a row in
  `PIPELINE_STAGES_OVERVIEW.md` and a handoff block per STAGE6_HANDOFF §5.

OPEN QUESTIONS FOR PI

  1. Does Stage 9 run BEFORE the full Stage 8 run, or beside it? At 1,485 CPU-h a rebuild
     under revised parameters is cheap, so "run now at the current parameters and rebuild
     later" is a real option rather than a rationalisation.
  2. Is a regime-partitioned `(n, NW)` acceptable as a product, or must one choice serve the
     whole corpus? A partitioned stack is harder to describe in a paper and cheaper to
     compute well.
  3. Is cross-day windowing in scope at all, or is 24 h the hard ceiling? That bounds Q1
     before the sweep starts.
