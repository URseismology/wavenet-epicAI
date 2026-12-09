━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 9 — A QUALITY PROTOCOL FOR CORRELATIONS,
          AND (n, NW) ACROSS THE CORPUS FROM IT
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

**STATUS 2026-12-09: OPEN. Nothing here is decided.**

**THE FULL STAGE 8 RUN IS NOT AUTHORIZED AND DOES NOT PRECEDE THIS STAGE** (PI, 2026-12-09).
It belongs at the tail of Stage 9 or in a Stage 10, after the protocol below exists and has
been exercised. Stage 8's own DECISION says a stack built before this closes is a stack built
at parameters nobody has defended; that is now a scheduling rule, not a caveat.

This document was first written on 2026-12-09 asking for `(n, NW)` first and a quality metric
second. **That order was wrong and the PI corrected it the same day.** Without a protocol for
judging a correlation there is no objective function for the sweep, and `stage8_bandwidth.py`
can only report peak-over-RMS against a hand-drawn arrival window.

---

WHAT THIS STAGE IS FOR, STATED PLAINLY

  **We need a protocol to judge the quality of a correlation.** Not a cost model, not a
  convergence flag, not "it ran" — a measurement that says whether an NCF is good, applied the
  same way to every pair in a 9,509 km-median global corpus.

  PI, 2026-12-09, which sets the whole structure:
  - *"we need a protocol to judge quality of correlations"*
  - *"Fastmspec looks at quality of correlation as Bessel quality: max, min, zero crossing"*
  - *"Choice of bandwidth is actually a function of period as well as distance"*
  - *"for time domain SNR, the better test is FTAN quality"*
  - *"evaluate on a sample of full corpus that represents our distance distribution"*

---

PART A — THE TWO QUALITY AXES, AND WHERE EACH ALREADY EXISTS

  A correlation is judged in two domains and they fail differently. Both instruments exist
  already; neither has been pointed at this corpus.

  **A1. FREQUENCY DOMAIN — BESSEL QUALITY (the barcode).**

  Aki (1957): the real part of the coherence follows `rho(f, r) ~ J_0(2*pi*f*r / c(f))`. Its
  structure is exactly known given `c(f)`, so a candidate spectrum can be scored against a
  *physical template* rather than against itself.

  `docs/coherence_barcode_design.tex` (FastMSPEC repo) defines the **barcode** as the ordered,
  typed, frequency-tagged event sequence of a coherence curve:

      Z   zero-crossing     J_0(x) = 0                 at x = j_{0,k}  scipy.special.jn_zeros(0,.)
      M   local maximum     J_0'(x) = -J_1(x) = 0      at x = j_{1,k}  scipy.special.jn_zeros(1,.)
      N   local minimum     same family, interlacing strictly with Z

  **Template events are ANALYTICALLY EXACT** — the Bessel-zero targets are tabulated, so only
  the root-find for `f` in `x(f) = 2*pi*f*r/c(f)` carries tolerance. M/N come from
  `jn_zeros(1,.)` — Hawkins & Sambridge (2019) extending Ekström et al. (2009)'s zero-crossing
  construction to turning points. Z/M/N interlace, which is a free internal consistency check.

  Scoring, as that document settles it: same-type matching with a tolerance scaled to the
  template's **local** event spacing; **precision AND recall** combined (recall alone rewards a
  noisy candidate — raw single-taper produced ~1,135 crossings where FastMspec produced 126);
  **hard corridor rejection** of any event implying a velocity no corridor member can explain
  (AkiNet's architectural ±0.8 km/s bound, not a soft penalty); and **frequency-dependent
  trust**, weighting mismatches more heavily at long period where a reference model is most
  reliable and regional deviation is least legitimate.

  > [!WARNING]
  > **THAT DOCUMENT REVISES ITSELF, AND THE REVISION IS THE PART TO IMPLEMENT.** Its section
  > *"Revision: From Barcode Matching to Instrumented Reference-Guided Picking"* discards the
  > raw Z/M/N event scanner outright. Naive local-extremum detection on noisy data produced
  > **~5x as many "reliable" M/N events as Z events, dominated by per-bin noise wiggles**, and
  > the conclusion drawn is that this *"is not a tunable threshold problem — naive local-event
  > detection on raw noisy data is simply not a sound foundation for a quality metric."*
  >
  > What replaces it: pick a real dispersion curve FIRST, with a picker that has internal
  > quality control, and read the quality out of **that** process. `python/dispcurve_pick/`
  > vendors and instruments seislib's `extract_dispcurve` to surface the diagnostics it already
  > computes and then throws away. **A principled quality gate for M/N turning points is an
  > explicitly NAMED OPEN ITEM there**, deferred until the Z-based picker is validated at scale.
  >
  > So *"Bessel quality: max, min, zero crossing"* is the right ambition and **only Z is
  > currently implemented soundly.** Stage 9 must either use Z-only and say so, or do the M/N
  > work the upstream document deferred — which is real work, not a flag.

  The instrumented picker's exposed signals (`dispcurve_pick/diagnostics.py`) — the usable
  Bessel-quality score today:

      converged                whether a curve was returned at all
      bad_quality_fraction     share of candidate crossings failing seislib's own 3-criterion
                               gate: adjacent-peak amplitude ratio > 3.0, crossing amplitude
                               below half the smoothed local envelope, or spacing > 1.5x the
                               reference-predicted step. LOWER IS BETTER.
      n_candidate_crossings    how many crossings existed to work with at all
      n_accepted_picks         survivors of the kernel-density picking loop
      freq_coverage_fraction   span of the log-frequency grid the final curve covers
      mean_amp_ratio           sharpness of each accepted pick's density peak

  **A2. TIME DOMAIN — FTAN QUALITY, NOT A PEAK-TO-RMS SNR.**

  Stage 8 judged the time domain with peak-in-an-arrival-window over late-coda RMS. That is a
  blunt instrument: the window must be drawn in advance, it collapses a dispersed wavetrain to
  one number, and it moved when the lag axis changed length (Stage 8 RESULT 6b's own caveat).
  **The better test is FTAN** — the group-velocity/period image — because a real fundamental-
  mode Rayleigh arrival is a *ridge*, and a bad NCF fails by having no ridge, a broken ridge,
  or a ridge in the wrong place, none of which a scalar SNR distinguishes.

  **THIS IS ALREADY BUILT IN THIS REPO**, for the CPS-synthetic ML pipeline, and it consumes
  exactly the quantity Stage 8's engine produces:

      src/wavenet_pipeline/03_machine_learning/validate_ftan.py
          recompute_ftan_from_coherence(coh_real, freqs_hz, sep_km, dt, dj, fmin, fmax)
          -> ifft the coherence, detrend, 5% cosine taper, band-pass, fold to the one-sided
             EGF, pycwt Morlet CWT (dj = 1/24), regrid onto (period x group velocity)

      src/wavenet_pipeline/03_machine_learning/ftan_grid.py
          weighted_centroid_curve(...)    the group-velocity pick off the image
          PERIOD_GRID, VEL_GRID           the canonical axes

  > [!IMPORTANT]
  > **THE CANONICAL GRID IS WRONG FOR THIS CORPUS AND MUST BE WIDENED FIRST.** `ftan_grid` is
  > `PERIOD 1-20 s` x `VEL 2-5 km/s` with `dt = 0.5` and `fmin, fmax = 0.05, 1.0 Hz`, chosen
  > for **127 km CPS synthetics**. Our data is **1 Hz** (`dt = 1.0`, Nyquist 0.5 Hz) and our
  > median path is **9,509 km**, where the usable band is tens to ~200 s. Run unchanged it
  > would evaluate every global pair in a band it has no energy in and report a uniformly empty
  > FTAN — a failure that looks like bad data. Widening the period axis is a prerequisite.

  Candidate FTAN-quality measures, to be CHOSEN in Stage 9 rather than assumed here: ridge
  **prominence** (peak-to-flank within a period row), ridge **continuity** across period,
  **period coverage** (fraction of the band carrying a ridge above threshold), and **deviation
  of the picked group velocity from the per-path reference**. The last needs A3.

  Note the two axes measure different velocities — the barcode constrains **phase** velocity,
  FTAN measures **group** velocity. They are not interchangeable and a protocol that reports
  one as a check on the other has to say how it converts.

  **A3. THE REFERENCE CURVE — AND IT EXISTS FOR ANY PAIR ON EARTH.**

  Both axes need `c(f)` for *this* path: the barcode template is built from it, and the FTAN
  pick is judged against it.

      FastMSPEC_dispcurve_batch/python/dispcurve_pick/hybrid_reference_curve.py
          build_reference_curve(point_a, point_b, wave_type) -> per-path curve
          Gdm52Map    GLOBAL, >= 25 s (used 45-150 s here)   <- the universal fallback
          AdamaMap    Africa only, 6-40 s, higher resolution

  Slowness-averaged along the great circle (Ekström convention, `1/c_avg = mean(1/c(s))`),
  smoothed with a penalized regression spline, and **every sample tagged with its source and a
  `low_confidence` flag** rather than silently averaged into one curve.

  > [!NOTE]
  > **`hybrid_reference_curve.py` and `gvib_loader.py` are in the DEPLOYED tree on BH3 and NOT
  > in the public FastMSPEC repo HEAD** (verified by diff, 2026-12-09: `ccf_pipeline/` and
  > `thomson_multitaper/` are byte-identical between the two; only `dispcurve_pick*` differs).
  > Use `/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/python/`, and record that the newer
  > half's provenance is the deployed tree, not the repo.

---

PART B — BANDWIDTH IS A FUNCTION OF PERIOD AS WELL AS DISTANCE (the review)

  Stage 8 used `W_high = c/(4r)` with a single `c = 3.5 km/s`. Right relation, wrong `c`, and
  it hides the period dependence. The correct statement, from
  `docs/stage5_bandwidth_theory.tex`:

      2W  <~  Delta_f_zero(f) = c(f) / (2r)       the resolution criterion, PER FREQUENCY
      NW_high(r) ~ N * c_min / (4 r)              c_min = the MINIMUM phase velocity over the
                                                  ANALYSIS BAND, not the mean or the maximum

  **"The constraint is tightest wherever c(f) is smallest"** — and for Rayleigh `c(f)` rises
  with period, so `c_min` sits at the SHORT-period end of whatever band is analysed. **The band
  choice therefore sets the bandwidth ceiling.** That is the first period dependence, and for
  us it is weak: over 20-200 s, `c_min` moves 3.85 -> 4.25 km/s, about 10% on the required `N`.

  **The second period dependence is the strong one, and it runs the other way.** A path carries
  a period band set by geometry — Aki's formulation needs the far field, conventionally
  `r >~ 2*lambda = 2*c*T`:

      T_max(r) ~ r / (2c)        long paths carry long periods
      r_min(T) ~ 2*c*T           and SHORT paths cannot carry long ones at all

  At our minimum separation of **127 km**, even 20 s needs 154 km — **the shortest pairs are
  outside the far field for the whole band a 1 Hz global corpus is good for.** And the number
  of Bessel events in a band scales as `(f2 - f1) * 2r / c`:

      r = 127 km,    band 5-50 s     ~ 3 zero-crossings     little to match, easy to resolve
      r = 9,509 km,  band 20-200 s   ~ 214 zero-crossings   much to match, hard to resolve

  **So the two quality axes do not peak at the same place.** Barcode quality wants many
  crossings *resolved*, which wants a long path AND a small `W`; FTAN quality wants a clean
  dispersed wavetrain, which wants enough bandwidth to see a ridge at all. The protocol must
  report both, and the `(n, NW)` choice must trade them per regime.

  Carried through to the window length — with a PLACEHOLDER global Rayleigh `c(f)` that Stage 9
  must replace with the real per-path GDM52 average from A3:

      R (km)      usable band     c_min      N at NW=3       N at NW=10
      3,183       20-200 s        3.85       2.8 h           9.2 h
      6,206       20-200 s        3.85       5.4 h           17.9 h
      **9,509     20-200 s        3.85       8.2 h           27.4 h**
      12,992      20-200 s        3.85       11.2 h          37.5 h
      19,989      20-200 s        3.85       17.3 h          57.7 h

  Restricting to long period only (100-200 s) raises `c_min` to 4.25 and buys ~9% — real, and
  not the lever. **The lever is `N`, and the median pair needs a window longer than a day to
  reach NW = 10.** Stage 8's architectural flag stands: a window beyond 86,400 samples cannot
  be built from one day, so cross-day windowing is a change to the engine, not a parameter.

  AND THE TAPER FLOOR IS HARD, NOT SOFT. `FastMultitaper` RAISES at `K = 0`, which this
  project's `cutoff = 1-1e-5` hits below `NW ~ 3` — a guard added upstream on 2026-09-04 after
  65/300 sweep points failed with a confusing downstream error. There is no "just use a
  smaller bandwidth" escape below it.

---

PART C — THE SAMPLE: REPRESENTATIVE OF THE CORPUS, NOT FIVE PAIRS

  PI: *"evaluate on a sample of full corpus that represents our distance distribution."*

  Stage 5's five pairs span the regimes but are five, and the differences this stage reads are
  smaller than the pair-to-pair spread. The corpus distribution, from `pairs.parquet`:

      p0 127 km · p10 3,183 · p25 6,206 · **p50 9,509** · p75 12,992 · p90 15,569 · p100 19,989

  Design requirements for the sample:
  - **Stratified by distance decile**, so the result is a function of regime rather than an
    average over one.
  - **Fixed across the whole sweep**, so every `(n, NW)` comparison is within-pair.
  - **Query-filtered, not hand-picked**: a `shared_days_ge_<theta>` floor and an
    `amplitude_bias` ceiling are already columns (Stage 7's "every floor is a query filter").
  - **No station reused across strata.** Stage 5 hit this: selecting by maximum shared days put
    G.DRV in three of five pairs — testing one station's data three times and calling it five
    pairs.
  - **Enough days per pair that the metric is not noise.** Stage 8's bandwidth sweep used 15
    days and its long-pair peak wandered ±700 s; the 200-day exit test did not. Size this from
    a convergence check, not from taste.
  - Sized against the measured cost. At **0.0332 s/pair-day**, 200 pairs x 200 days x ~20
    `(n, NW)` points is ~4,500 CPU-h — more than the whole corpus at one setting (1,485), which
    is itself the budget question for PART E.

---

PART D — WHAT STAGE 9 MUST PRODUCE

  1. **A written protocol** for judging a correlation's quality: the Bessel/barcode score
     (Z-only, or Z+M/N with the deferred turning-point gate actually designed), the FTAN score,
     the reference curve each is measured against, how the two are combined or reported
     separately, and the cases where it declines to judge.
  2. **Instruments that can fail**, validated known-good AND known-bad before use, as Stage 8's
     engine selftest and padding test were. A quality metric that cannot fail is the same
     mistake as a comparison that cannot fail.
  3. **The widened FTAN grid** for a 1 Hz, long-period, global corpus, with the period and
     velocity ranges justified against the data rather than inherited from the CPS grid.
  4. **A measured table of (distance regime, n, NW)** with the evidence per row, and an explicit
     statement of which regimes a within-day window serves and which it does not.
  5. **A position on cross-day windows**: needed or not, from what distance, at what cost.
  6. **A position on the band**: still full, or band-limited — now answerable from real stacks.

EXIT CONDITION

  The protocol exists, is implemented, has been run on the stratified sample, and the
  `(n, NW)` table is filled from its output. Then a row in `PIPELINE_STAGES_OVERVIEW.md`, a
  handoff block per `STAGE6_HANDOFF.md` §5, and a recommendation on PART E.

---

PART E — THE FULL RUN

  **NOT AUTHORIZED. It is the tail of Stage 9 or a Stage 10** (PI, 2026-12-09).

  Stage 8 measured it at **1,485 CPU-h, 15.5 h wall at 96 tasks** — cheap enough that running
  it twice is not the obstacle. The obstacle is that a stack built at undefended parameters
  becomes the thing everything downstream cites, and the second run never happens.

  Open for the PI once the protocol exists:
  - ONE `(n, NW)` for the corpus, or per-distance-regime? A partitioned product is harder to
    describe in a paper and cheaper to compute well.
  - Is cross-day windowing in scope, or is 24 h a hard ceiling? That bounds item 4 before the
    sweep starts.
  - Pin the cluster? Stage 8 RESULT 14: a stack whose chunks land on different CPUs cannot be
    rebuilt bitwise (~6e-10 within a cluster, ~2.5e-5 across).

---

WHAT THIS STAGE MUST NOT DO

  * Not re-open the algorithm. FastMSPEC is settled (PI, 2026-12-07, reaffirmed 2026-12-09).
  * Not re-open the station selection. Stage 0 is fixed.
  * Not launch the full Stage 8 run before PART D is met.
  * Not pick a number and defend it afterwards. The exit condition is a measurement.
