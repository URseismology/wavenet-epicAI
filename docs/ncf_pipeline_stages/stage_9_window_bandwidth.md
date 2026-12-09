━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 9 — A QUALITY PROTOCOL FOR CORRELATIONS,
          AND (n, NW) ACROSS THE CORPUS FROM IT
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

**STATUS 2026-12-09: OPEN. Nothing here is decided.**

**THE FULL STAGE 8 RUN IS NOT AUTHORIZED AND DOES NOT PRECEDE THIS STAGE** (PI, 2026-12-09).
It is the tail of Stage 9 or a Stage 10, after the protocol below exists and has been
exercised.

Two corrections already applied to this document, both from the PI on 2026-12-09:

1. It first asked for `(n, NW)` and treated quality as a detail. **Backwards** — without a
   protocol for judging a correlation the sweep has no objective function.
2. It then proposed implementing the **coherence barcode**. **Abandoned.** *"The phase
   dispersion curve picking branch superseded the scanner."* The barcode's own design document
   says so too; this stage builds on what that branch **found**, not on the scanner it retired.

---

PART A — ONE STACK, TWO READINGS, AND THE RELATION BETWEEN THEM

  This is the part to be clear on before anything is implemented, because the two quality axes
  are not two opinions about one number — they are two different physical quantities extracted
  from **the same array** by two different transforms.

  The engine produces one thing per pair: the stacked complex coherency

      gamma(f) = coh_sum / coh_num        one-sided, on the m-point grid

  **A1. FREQUENCY-DOMAIN READING -> PHASE VELOCITY c(f).**
  Aki (1957): under a diffuse field the real part follows `Re gamma(f) ~ J_0(2*pi*f*r/c(f))`.
  Its zero crossings sit at the tabulated zeros `j_{0,k}` of `J_0`, so each observed crossing
  implies a velocity `c = 2*pi*f*r / j_{0,k}` — one candidate per possible `k`, which is the
  **2*pi cycle ambiguity**, resolved against a reference curve. This is phase velocity, and it
  is what `dispcurve_pick.extract_dispcurve` picks.

  **A2. TIME-DOMAIN READING -> GROUP VELOCITY U(T).**
  The inverse transform of `gamma(f)` is the time-domain NCF; folding its causal and acausal
  sides gives the EGF. FTAN band-passes the EGF at a series of centre periods, takes the
  analytic-signal envelope of each, and reads the lag of the envelope peak: at period `T` an
  arrival at lag `t` implies `U(T) = r/t`. This is group velocity, and it is what
  `validate_ftan.recompute_ftan_from_coherence` computes — **its first line is literally
  `np.fft.ifft(coh_real)`**, so it consumes exactly what A1 consumes.

  **A3. THE TWO ARE DERIVATIVE-COUPLED, NOT INDEPENDENT.**
  With `k = omega/c(omega)` and `U = d omega / dk`:

      U = c / [ 1 - (omega/c) dc/domega ]      equivalently, in period,

      **U(T) = c(T) / [ 1 + (T/c) dc/dT ]**

  Consequences that the protocol has to respect:

  - For normal dispersion (`dc/dT > 0`, phase velocity rising with period) **U < c** always.
    A protocol that compares an FTAN pick against a *phase*-velocity reference without
    converting will find a systematic deficit and misread it as a defect.
  - **Group velocity is a derivative of phase velocity.** It amplifies both real small-scale
    structure and error. So `U(T)` is the more sensitive and the noisier of the two; `c(T)` is
    smoother but carries a discrete cycle ambiguity that `U(T)` does not.
  - **They fail differently, which is the whole reason to carry both.** The phase reading fails
    by **cycle-skipping** — committing to the wrong Bessel branch, a discrete, catastrophic,
    often confident-looking failure (AkiNet names this as the characteristic failure mode of
    this class of method). The FTAN reading fails **continuously** — the ridge broadens,
    fragments, or is contaminated by overtones and precursors.
  - **Cross-consistency is a quality signal neither axis provides alone, and it is
    reference-free.** Differentiate the picked `c(T)` to predict `U(T)`, or integrate the FTAN
    `U(T)` to predict `c(T)` up to a constant, and compare. This matters more than it looks —
    see PART B's finding that the picker's own quality scalar is *contaminated by reference-
    curve error*, while a phase/group consistency check is not.

  - A caveat worth stating rather than discovering: the NCF approximates the **time derivative**
    of the Green's function, a `pi/2` phase shift and an `omega` factor. That moves phase and
    amplitude; it leaves the envelope peak — hence the group arrival — essentially alone. And
    `recompute_ftan_from_coherence` folds causal and acausal into a symmetric EGF, so azimuthal
    asymmetry is averaged away. Both are fine for a quality metric and both must be stated if a
    number from it is ever quoted as a measurement.

---

PART B — WHAT THE PICKING BRANCH ALREADY FOUND (this replaces the barcode)

  Sources, and **two of the three are not in the public repo** — they are in the deployed tree
  at `/scratch/tolugboj_lab/FastMSPEC_dispcurve_batch/`:

      report_build/round2_hypothesis_evaluation.{tex,pdf}   <- BH3 only, the findings document
      python/dispcurve_pick/hybrid_reference_curve.py       <- BH3 only, per-path c(f)
      data/results/dispcurve_quality/{README.md,manifest.csv,round2_sweep/}   in the repo

  Round 1: 380 pairs x 4 techniques = 1,520 units, zero errors. Round 2: 60 distance-stratified
  pairs x 5 bandwidths = 300 units, FastMspec only.

  **B1. CONVERGENCE, AND SINGLE-TAPER'S ZERO IS MECHANISTIC.**

      single-taper   0/380    0.0%     unsmoothed coherence defeats cycle-jump tracking
      FastMspec     99/380   26.1%
      Mspec         58/380   15.3%
      MspecBestK   100/380   26.3%

  **B2. THERE WAS NO INTERIOR OPTIMUM IN BANDWIDTH. WIDER WAS MONOTONICALLY BETTER.** (H2)

      NW/NW_high                    1.5     1.0     0.7     0.45    0.25
      convergence (excl. K=0)       37%     28%     21%     17%     14%
      mean bad_quality_fraction    0.634   0.651   0.663   0.666   0.800
      mean freq_coverage_fraction  0.540   0.486   0.476   0.358   0.366

  Every measure improves monotonically out to **1.5x the nominal resolution ceiling** with no
  turnover. The bias-variance framework predicts an interior optimum and the sweep did not find
  one. **Stage 9 must not assume one exists**, and the branch's own recommendation is to extend
  the sweep ABOVE `NW_high` (2.0-3.0x) rather than below it.

  **B3. A REAL EXISTENCE CLIFF AT DISTANCE, AND THE FIX IS WINDOW LENGTH.** (H3)

  Quartile 4 (780-1,538 km): **zero converged units out of 75 attempts**, every pair
  individually, including at 1.5x its own already-small `NW_high` (2.30-5.08). Not a decline —
  an absence. The recommendation that follows is explicit: *"the only lever that helps every far
  pair simultaneously is a longer window — no choice of bandwidth within a fixed N can rescue a
  pair whose ceiling is already below where the method needs to operate."*

  > [!WARNING]
  > **ADAMA'S FAILING QUARTILE IS 780-1,538 km. OUR MEDIAN PATH IS 9,509 km.**
  > Our *entire* corpus sits roughly an order of magnitude beyond the regime where every
  > multitaper technique they tested returned nothing at a 3 h window. This is the central risk
  > of the stage and the reason it exists.

  **B4. `NW_high` IS ALREADY A SAMPLE COUNT — a first-principles floor, exactly.**

      n_bins = Delta_f_zero / (1/N) = N*c/(2r) = **2 * NW_high**

  So `NW_high = 10` means 20 independent DFT bins per zero-crossing interval, `NW_high = 3`
  means 6, and `NW_high < 1` means fewer than 2 — not enough grid points to represent that two
  crossings exist at all, whatever the smoothing. This is a Rayleigh-resolution argument about
  the transform length, prior to and independent of any estimator-variance bound. The branch
  notes that the `K = 0` floor sits at `NW ~ 3` — the same place — and reads the two as
  plausibly the same limit seen twice, without claiming a proof.

  **B5. THE PICKER'S QUALITY SCALAR IS CONTAMINATED BY THE REFERENCE CURVE.** *(the finding
  that most constrains how Stage 9 may use it)*

  Two of seislib's three `bad_quality` criteria depend on `expected_fstep = c_ref(f)/(2r)` —
  computed from the **reference** velocity, not the true one. Isolated synthetically: the same
  376 crossings through the same unmodified picker, changing **only** the reference curve
  (3.5 km/s truth vs a 1.5 km/s offset), moved criterion-2 flags from **119 to 210**.

  So `bad_quality_fraction` is a joint measure of coherence quality **and** reference-curve
  accuracy, and the two are not currently separated. The reference curve also (2) resolves the
  cycle ambiguity and seeds the walk, and (3) defines the band `freq_coverage_fraction` is
  measured against. The mismatch was present in all four quartiles, so it does not explain the
  near/far gap — but it does mean **a protocol that scores quality with this scalar alone is
  partly scoring its own prior.** The named, not-done follow-up is to compare
  `bad_quality_fraction` against per-pair reference-curve deviation. PART A3's phase/group
  consistency check is the other way out, because it uses no reference at all.

  **B6. "DID NOT CONVERGE" IS NOT "BAD CORRELATION".** Over the full 0-0.35 Hz band, quartile
  4's coherence has a real, strong, multi-lobed envelope — the picker's own cropped diagnostic
  view suggested unstructured noise and was misleading. Two mechanistic explanations for
  quartile 4's failure (branch-continuity fragmentation, walk reseeding) were tested and **both
  came back negative**. This is the single strongest argument for carrying FTAN as an
  independent axis: at exactly the distances that are our whole corpus, the picking verdict
  alone misread the data.

  **B7. THE WINDOW-LENGTH FIX WAS TESTED ONCE AND THE RESULT WAS NEGATIVE — BUT THE TEST WAS
  CONFOUNDED IN A WAY OURS WOULD NOT BE.**

  They spliced a quartile-4 pair's 3 h windows into ~24 h (`N` 10,801 -> 86,401) and it still
  did not converge. The stated confounds: splicing collapsed `coh_num` from the baseline's
  **1,605 to 107** — a ~15x loss of multi-record averaging to buy an 8x gain in `N`; only one
  bandwidth was tested at the new `N`; and sub-daily averaging structure was lost. Their own
  verdict: *"the right follow-up, not yet done: repeat this test across several quartile-4
  pairs, with a small NW sweep at the new N each time."*

  **That follow-up is affordable here and the confound is far weaker**, because we have days
  they did not. Traces per pair at each window length (`windows/day = floor(24/h)*2-1`):

      window   win/day   CI.ISA-CI.VTV   CH.SLE-G.SSB   CI.CIA-G.CRZF
      3 h        15        140,460         196,020         142,815
      6 h         7         65,548          91,476          66,647
      12 h        3         28,092          39,204          28,563
      **24 h      1          9,364          13,068           9,521**

  At 24 h our worst case is **9,364 traces — 5.8x ADAMA's uncollapsed 3 h baseline of 1,605.**
  So the window-length fix can be tested here as a real experiment rather than a confounded
  one, and doing so is one of this stage's most valuable deliverables.

---

PART C — BANDWIDTH IS A FUNCTION OF PERIOD AS WELL AS DISTANCE

  Stage 8 used `W_high = c/(4r)` with a single `c = 3.5 km/s`: right relation, wrong `c`, and it
  hides the period dependence. From `docs/stage5_bandwidth_theory.tex`:

      2W <~ Delta_f_zero(f) = c(f)/(2r)        the resolution criterion, PER FREQUENCY
      NW_high(r) ~ N * c_min / (4r)            c_min = MINIMUM phase velocity over the
                                               ANALYSIS BAND, not the mean

  **First period dependence (weak here).** `c(f)` rises with period, so `c_min` sits at the
  short-period end of whatever band is analysed — *the band choice sets the ceiling*. Over
  20-200 s, `c_min` moves 3.85 -> 4.25 km/s: ~10% on the required `N`.

  **Second period dependence (strong, and it runs the other way).** The far-field condition
  `r >~ 2*lambda = 2cT` decides which band a path carries at all:

      T_max(r) ~ r/(2c)       long paths carry long periods
      r_min(T) ~ 2cT          short paths cannot carry long ones

  At our minimum separation of **127 km**, even 20 s needs 154 km — the shortest pairs are
  outside the far field for the whole band a 1 Hz global corpus is good for. And the event count
  in a band scales as `(f2-f1)*2r/c`: ~**3** zero crossings at 127 km over 5-50 s against ~**214**
  at 9,509 km over 20-200 s.

  **So the two axes do not peak at the same place.** The phase/Bessel axis wants many crossings
  *resolved* — long path, small `W`. The FTAN/group axis wants enough bandwidth and lag reach to
  see a ridge. And B2 measured convergence still *improving* at 1.5x the resolution ceiling,
  which points the opposite way from the theory. Stage 9 resolves this empirically or not at all.

  Window length required, with a PLACEHOLDER global Rayleigh `c(f)` that Stage 9 must replace
  with the real per-path GDM52 average:

      R (km)      usable band     c_min      N at NW_high=3    N at NW_high=10
      3,183       20-200 s        3.85       2.8 h             9.2 h
      6,206       20-200 s        3.85       5.4 h             17.9 h
      **9,509     20-200 s        3.85       8.2 h             27.4 h**
      12,992      20-200 s        3.85       11.2 h            37.5 h
      19,989      20-200 s        3.85       17.3 h            57.7 h

  Read `NW_high = 3` as "6 DFT bins per crossing, thin" and `NW_high = 10` as "20 bins,
  comfortable" (B4). The branch's own caveat applies: **10 is an empirical anchor, not derived**
  — it is roughly what their nearest quartile already had — and B4 makes `5-6` the better-
  grounded target. **The median pair needs a window longer than a day to reach NW_high = 10**,
  and a window beyond 86,400 samples cannot be built from one day: cross-day windowing is a
  change to the Stage 8 engine, not a parameter.

  AND THE TAPER FLOOR IS HARD. `FastMultitaper` RAISES at `K = 0`, below `NW ~ 3`. The branch's
  standing instruction: **floor any sweep grid well above it by construction** rather than
  rediscovering it — they lost 65/300 points, 51% of quartile 4's, to exactly this.

---

PART D — THE SAMPLE

  PI: *"evaluate on a sample of full corpus that represents our distance distribution."*

  Corpus distribution, from `pairs.parquet` (282,481 pairs):

      p0 127 km · p10 3,183 · p25 6,206 · **p50 9,509** · p75 12,992 · p90 15,569 · p100 19,989

  - **Stratified by distance decile**, so the result is a function of regime.
  - **Fixed across the sweep**, so every `(n, NW)` comparison is within-pair.
  - **Query-filtered, not hand-picked**: `shared_days_ge_<theta>` and `amplitude_bias` are
    columns (Stage 7: every floor is a query filter).
  - **No station reused across strata.** Stage 5 selected on maximum shared days and put G.DRV
    in three of five pairs — one station's data tested three times.
  - **Report quality for ALL units, not just converged ones.** The branch's own caveat: its
    quality scalars were averaged over converged units only, so as convergence fell the average
    was taken over a shrinking, selected subset — as few as 3.
  - Size the days per pair from a convergence check. Stage 8's 15-day sweep had a ±700 s peak
    wander at long range; its 200-day run did not.
  - Budget: at **0.0332 s/pair-day**, 200 pairs x 200 days x ~20 `(n, NW)` points is ~4,500
    CPU-h, against 1,485 for the whole corpus at one setting. The sweep is the expensive part.

---

PART E — WHAT STAGE 9 MUST PRODUCE

  1. **A written protocol** for judging a correlation: the phase axis (picker diagnostics, with
     B5's reference-curve contamination handled, not ignored), the FTAN group axis, the
     per-path reference each is measured against, the **phase/group cross-consistency check**
     from A3, and the cases where it declines to judge.
  2. **Instruments validated known-good AND known-bad** before use, as `stage8_engine.py
     selftest` and `stage8_pad.py` were. A quality metric that cannot fail is the same mistake
     as a comparison that cannot fail.
  3. **A widened FTAN grid** for a 1 Hz, long-period, global corpus — see the warning below.
  4. **The window-length experiment B7 asked for and could not afford**: several far pairs, a
     small NW sweep at each new `N`, with `coh_num` reported so the confound is visible.
  5. **A measured (distance regime, n, NW) table**, and which regimes a within-day window serves.
  6. **A position on cross-day windows**, and **on the band** (still full, or limited).

  > [!IMPORTANT]
  > **THE FTAN GRID IS WRONG FOR THIS CORPUS AND MUST BE WIDENED FIRST.**
  > `03_machine_learning/ftan_grid.py` is `PERIOD 1-20 s` x `VEL 2-5 km/s` with `dt = 0.5` and
  > `fmin, fmax = 0.05, 1.0 Hz`, chosen for **127 km CPS synthetics**. Our data is **1 Hz**
  > (`dt = 1.0`, Nyquist 0.5 Hz) and our median path is **9,509 km**, where the usable band is
  > tens to ~200 s. Run unchanged it returns a uniformly empty FTAN for every global pair — a
  > failure that looks like bad data. Note also that `VEL 2-5 km/s` is a **group** velocity
  > axis; the per-path reference from `hybrid_reference_curve.py` is **phase** velocity, and
  > A3's relation is the conversion between them.

EXIT CONDITION

  The protocol exists, is implemented, its instruments pass known-good and known-bad, it has
  been run on the stratified sample, and the `(n, NW)` table is filled from its output — with a
  stated position on cross-day windows and on band-limiting. Then a row in
  `PIPELINE_STAGES_OVERVIEW.md`, a handoff block per `STAGE6_HANDOFF.md` §5, and a
  recommendation on PART F.

---

PART F — THE FULL RUN

  **NOT AUTHORIZED. Tail of Stage 9, or a Stage 10** (PI, 2026-12-09).

  Stage 8 measured it at **1,485 CPU-h, 15.5 h wall at 96 tasks** — cheap enough that running it
  twice is not the obstacle. The obstacle is that a stack built at undefended parameters becomes
  the thing everything downstream cites, and the second run never happens.

  Open for the PI once the protocol exists:
  - ONE `(n, NW)` for the corpus, or per-distance-regime?
  - Is cross-day windowing in scope, or is 24 h a hard ceiling?
  - Pin the cluster? Stage 8 RESULT 14: a stack whose chunks land on different CPUs cannot be
    rebuilt bitwise (~6e-10 within a cluster, ~2.5e-5 across).

---

WHAT THIS STAGE MUST NOT DO

  * Not revive the barcode scanner. The picking branch superseded it (PI, 2026-12-09).
  * Not re-open the algorithm. FastMSPEC is settled (PI, 2026-12-07, reaffirmed 2026-12-09).
  * Not re-open the station selection. Stage 0 is fixed.
  * Not launch the full Stage 8 run before PART E is met.
  * Not pick a number and defend it afterwards. The exit condition is a measurement.
