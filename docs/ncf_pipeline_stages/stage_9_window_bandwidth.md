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
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
THE PROTOCOL — WRITTEN DOWN AND IMPLEMENTED, 2026-12-09
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  PART E.1. The implementation is `production/stage9_quality.py`; the modules it stands on are
  `stage9_reference.py` (the reference layer and the coupling) and `stage9_ftan.py` (the
  group axis). The protocol is five steps and it is written so that each one can REFUSE.

  ┌──────────────────────────────────────────────────────────────────────────────────┐
  │ STEP A   ADMISSIBILITY, decided BEFORE any measurement is attempted              │
  └──────────────────────────────────────────────────────────────────────────────────┘

  Two bounds squeeze the usable band from opposite ends:

      far field     r >~ 2*lambda = 2cT        ->  T <= r/(2c)     long paths carry long periods
      decidable     1/(2 N_cycles) > 2*eps(T)  ->  T >  4*eps*r/c  N_cycles = r/(cT) = r/lambda

  The second bound is the one this stage had to derive, and it is short. `get_zero_crossings`
  turns one observed crossing at frequency `f` into one candidate velocity per Bessel zero,
  `c = 2*pi*f*r / j_{0,k}`. Consecutive zeros of `J_0` are ~`pi` apart, so with
  `j = 2*pi*f*r/c = 2*pi*N_cycles`:

      **|dc|/c  =  pi/j  =  1 / (2 * N_cycles)**     the gap between ADJACENT branches

  The reference does not have to be accurate in the abstract. It has to be accurate
  **compared to that gap**, and only at the frequency where the walk is SEEDED — seislib
  starts at `freqmin`, the longest period, and Round 2 verified directly that the tracked
  branch index then rises smoothly and monotonically across the whole band. So the cycle
  count is chosen once, where the branches are furthest apart.

  **`eps(T)` IS MEASURED — AND THE FIRST THING IT WAS MEASURED FROM WAS THE WRONG QUANTITY.**
  See RESULTS R1. The value used is the **GDM52 path-to-path spread** over 20 real corpus
  paths (1.20% at 50 s falling to **0.37% at 200 s**), not the continental-vs-oceanic 1-D
  end-member contrast (3.5%), which answers a different question and is ~9x larger at 200 s.

  **THE SEED IS WHAT HAS TO BE DECIDABLE, NOT EVERY POINT IN THE BAND.** seislib's walk starts
  at `freqmin` — the LONGEST period — and tracks branch continuity upward in frequency; Round 2
  verified directly that the tracked branch index then rises smoothly and monotonically across
  the whole band. So the cycle count is chosen **once**, where the branches are furthest apart.

      T                 50 s      100 s      150 s       200 s
      eps              1.20%      0.92%      0.54%       0.37%
      max seedable r  4,166 km  11,350 km  30,445 km  **62,853 km**

  > [!IMPORTANT]
  > **THE PHASE AXIS IS ADMISSIBLE ACROSS THE CORPUS — 150 to 20,075 km, contiguous.**
  > Seeding at the long-period end makes every path in the corpus (127–19,989 km) decidable
  > except the shortest, which fail the *far-field* condition instead. The binding constraint
  > moves off the reference entirely and onto the resolution ceiling `NW_high >= 3`, which is a
  > **window-length** question — see R5/R6.

  **AND THERE IS A SECOND, INDEPENDENT HANDLE ON THE BRANCH: THE TILT.** (PI, 2026-12-09:
  *"group velocity can bound phase dispersion"*.) A measured `U(T)` fixes the SHAPE of
  `k(omega)` exactly, leaving only the constant of integration — which **is** the cycle count.
  A uniform branch error sends `k -> k ± pi/r`, displacing `c` by `cT/(2r)`: proportional to
  period, so a **tilt**, not a level shift. The reference's shape is far better known than its
  level (measured: 1.06% tilt error against 1.54% level error), and one branch tilts by 5.31%
  at 6,600 km, 3.73% at 9,509 km and 1.80% at 19,989 km — margins of 5.0x / 3.5x / 1.7x. The
  tilt test is strongest exactly where the level test is weakest.

  **IT STILL RETRODICTS ROUND 2's CLIFF.** At their diagnostic band's low edge (~25 s) branch
  spacing across their four distance quartiles is **21.6 / 10.8 / 7.0 / 4.3%** against measured
  convergence of **80 / 53 / 13 / 0%** — monotone in the same order, and their reference was a
  single generic curve whose mismatch they documented as large and dataset-wide. They tested
  branch-continuity fragmentation and walk reseeding and both came back negative (B6); this is
  a third mechanism they did not test. The lesson their data supports is not "far pairs cannot
  be picked" — it is **"seed at long period against a path-specific reference"**.

  ┌──────────────────────────────────────────────────────────────────────────────────┐
  │ STEP B   THE GROUP AXIS — and it consults no prior at all                        │
  └──────────────────────────────────────────────────────────────────────────────────┘

  `ifft(gamma)` → fold causal and acausal into the symmetric EGF → Gaussian band-pass at each
  centre period → analytic-signal envelope → the lag of the peak gives `U(T) = r/t`. Three
  numbers come out, all scale-free and all reference-free:

      U_kms              velocity of each period row's maximum
      prominence         row max over that row's own median AWAY from the peak (±5% in
                         velocity), so a broad-but-real arrival is not punished for being
                         broad while a flat row scores ~1
      usable_rows        the longest run of ADJACENT periods that are measured and over which
                         the ridge moves less than 8% — "how much of the dispersion curve did
                         this correlation actually give us"

  `usable_rows` is the sweep's objective function, and it is deliberately **a count**. The
  alternative was a product of coverage, continuity and prominence with three invented
  coefficients, which buries the choice inside the metric.

  **THE GRID IS NOT THE ML PIPELINE'S AND COULD NOT BE.** `03_machine_learning/ftan_grid.py`
  is `1–20 s × 2–5 km/s` at `dt = 0.5` with `fmax = 1.0 Hz`, every one of those chosen for
  **127 km CPS synthetics**. Our `dt` is 1.0 (so `fmax` is past Nyquist) and our median path is
  9,509 km, where the band is tens to ~200 s: the two period axes **do not overlap at all**,
  and run unchanged the result is a uniformly empty FTAN that reads as bad data. Stage 9's grid
  is **15–250 s, log-spaced, 48 rows**, and `selftest` asserts the same constructor reproduces
  the ML grid bitwise when handed the ML parameters. The ML module is not edited — its
  constants are a trained model's input contract.

  The long end is set by the data, read from the code that wrote it rather than inferred from
  the 1 Hz sample rate: `orchestrator.py` removes the response with
  `pre_filt = (0.001, 0.005, 0.4, 0.5)` Hz and lowpasses at 0.4 Hz, so the corpus is
  **full-fidelity from 2.5 s to 200 s** and merely tapered out to 1000 s. 200–250 s is inside
  the taper; it is included and flagged, not silently used and not cut.

  ┌──────────────────────────────────────────────────────────────────────────────────┐
  │ STEP C   THE PHASE AXIS, with the reference contamination SEPARATED              │
  └──────────────────────────────────────────────────────────────────────────────────┘

  seislib's `bad_quality` is three criteria OR-ed together and only the merged fraction is
  surfaced. `bad_quality_by_criterion` transcribes the block (`_vendored_seislib_
  an_processing.py` lines 1093–1121) keeping them apart:

      C1  peak-ratio          max/min spectral peak between neighbouring crossings > 3
                              *** REFERENCE-FREE — this is the data-quality number ***
      C2  envelope amplitude  crossamps < 0.5*peakamps, peakamps resampled THROUGH
                              `expected_fstep = c_ref(f)/(2r)`            reference-dependent
      C3  crossing spacing    diff(w_axis) > 1.5*expected_fstep           reference-dependent

  B5 is therefore handled rather than noted: **C1 alone is reported as data quality**, and the
  merged `bad_quality_fraction` is kept beside it as what the picker itself used.

  ┌──────────────────────────────────────────────────────────────────────────────────┐
  │ STEP D   CROSS-CONSISTENCY — and a correction to this document's own design      │
  └──────────────────────────────────────────────────────────────────────────────────┘

  Differentiate the picked `c(T)` to predict `U(T)`; compare against the FTAN `U(T)` on the
  periods they share. No reference enters the comparison, so a reference error cannot
  manufacture a disagreement.

  > [!WARNING]
  > **PART A3 SAID THIS CATCHES CYCLE-SKIPPING. IT DOES NOT, AND CANNOT.**
  > A uniform branch error is a **constant offset in wavenumber** — consecutive `J_0` zeros are
  > a constant ~`pi` apart, so choosing the neighbouring branch sends `k = j/r` to `k ± pi/r`
  > at *every* frequency alike. And `U = d(omega)/dk` is invariant to a constant in `k`.
  > Measured, not argued: one branch off moves phase velocity **4.42%** at 4,000 km and
  > **1.91%** at 9,509 km, and moves the predicted group velocity by **1e-6 relative** —
  > machine precision. Both readings shift together and the comparison stays silent.
  >
  > So **STEP A is not a convenience that a later consistency check could rescue. It is the
  > only defence against a uniform cycle skip**, because no quantity derived from the group
  > axis carries the information. That raises the stakes on the 72.69% above rather than
  > lowering them.

  What STEP D **does** catch, and it is worth having: a branch index that **changes within**
  the band — a slip rather than an offset — which puts a step in `k(omega)` and a singularity
  in its derivative (**max |dU|/U = 171%** for a one-branch step at 100 s, against a median of
  0.0%); an FTAN ridge latched onto an overtone or a precursor; and plain incoherence. The
  verdict therefore uses **two** statistics — a median bar of 8% for a broadly wrong curve and
  a max bar of 30% for a localised blow-up. A median-only verdict called the slip consistent,
  which was the metric failing, not the test.

  > This is the **second** time on this project that a proposed known-bad case turned out to be
  > one the measured quantity is invariant to. Stage 8's first selftest scaled one trace by
  > `(1 + 1e-9)` and was not rejected — correctly, because a per-trace scalar cancels in a
  > coherency. The pattern is worth naming: **before trusting a check, displace the thing it is
  > supposed to notice and confirm the number moves.**

  ┌──────────────────────────────────────────────────────────────────────────────────┐
  │ STEP E   WHEN IT DECLINES — an outcome of its own, never folded into "bad"       │
  └──────────────────────────────────────────────────────────────────────────────────┘

      coh_num below `min_coh_num` (50)       too thin to judge — but the group axis is still
                                             MEASURED and reported, so every unit carries the
                                             same fields
      STEP A's window empty                  phase axis declined; verdict `group-only`
      fewer than 6 measured FTAN rows        group axis has nothing to report
      the picker raised                      recorded as `error`, never as `bad`

  **"DID NOT CONVERGE" IS NOT "BAD CORRELATION"** (B6), and quality is reported for ALL units,
  converged or not. Round 2's own caveat is that its quality scalars were averaged over
  converged units only, so as convergence fell the mean was taken over a shrinking, selected
  subset — as few as 3. Nothing in this protocol is conditioned on an outcome.

---

INSTRUMENTS — VALIDATED KNOWN-GOOD **AND** KNOWN-BAD BEFORE USE (PART E.2)

  `stage9_quality.py selftest` — **VERDICT: PASS, 17/17**, BlueHive3 `debug`, job 2721851, and
  identical numbers on axon-1. Rule 14 / clause T4: a checker earns trust once, with both
  cases, when it is written.

  The synthetic everything is tested against is built **from a known dispersion curve**:
  `gamma(f) = J_0(2*pi*f*r/c(f))`. That is the Aki form the phase axis is *defined* by, and
  because `J_0(x) ~ sqrt(2/(pi x)) cos(x - pi/4)` its inverse transform is a dispersive
  wavetrain whose envelope peaks at the **group** arrival of the same curve. One synthetic,
  two known answers — the architecture under test, not a convenience.

  | check | what it establishes |
  |---|---|
  | `grid_reduces_to_ml_grid` | the constructor reproduces `ftan_grid.PERIOD_GRID`/`VEL_GRID` **bitwise** (76 × 300) |
  | `corpus_grid_covers_our_band` | 15–250 s, 48 log rows — and is **not** the ML grid |
  | `coupling_phase_to_group` | `U = c/[1+(T/c)dc/dT]` vs CPS's own independent `U` column: max rel err **1.13e-03** |
  | `coupling_group_to_phase` | `k = k0 + ∫dω/U` vs CPS's own `C`: max rel err **2.43e-04** — integration beats differentiation 5×, which is A3's "group is the noisier one", quantified |
  | `known_good_ftan_recovers_group_velocity` | 34 rows, median **0.14%** against the curve it was built from |
  | `known_good_ridge_is_continuous` | continuity 1.00 |
  | `known_bad_noise_is_distinguishable` | pure noise: median 28.3% vs 0.1% |
  | `scaling_gamma_is_a_no_op_by_construction` | **an invariance asserted in its own right**, so nobody writes it as a known-bad |
  | `ref_offset_moves_C2_C3_but_not_C1` | Round 2's isolation re-run on our own synthetic: 1,464 identical crossings, reference +1.5 km/s → **C1 535→535 unchanged, C2 435→512** |
  | `criteria_split_matches_picker` | the three-way split reproduces the picker's merged number **exactly**: 0.559426 vs 0.559426 |
  | `far_pair_declines_the_phase_axis` | 4,000 km admissible; 15,000 km declined |
  | `far_pair_still_reports_the_group_axis` | 48 rows at 15,000 km — declining one axis is not declining |
  | `alpha_sensitivity_is_bounded` | the FTAN resolution constant swept 20→200: median error 0.1–0.2% |
  | `cross_check_accepts_the_truth` | median 0.014% |
  | `cross_check_rejects_a_mid_band_branch_slip` | median 0.0%, **max 171%** → rejected |
  | `cross_check_is_BLIND_to_a_uniform_cycle_skip` | phase 4.42%, group **1.4e-04** — the STEP D correction, as a passing assertion |
  | `reference_error_is_measured_and_period_dependent` | 15.1% at 20 s vs 3.2% at 100 s |

  One degradation, stated: on BH3 the ML `ftan_grid` module is not in the deployed tree, so
  the first check falls back to shape and endpoints there. The **bitwise** comparison is the
  axon-1 run, where both modules are present.

---

WHAT WAS TRIED — THE SAMPLE

  `stage9_sweep.py sample` (job 2721852). **20 pairs, 40 distinct stations.**

  - Stratified by **distance decile of the full corpus**, not of the filtered subset: the
    strata have to describe the population the answer will be applied to.
  - Floors are **query filters on columns** (Stage 7's rule), not hand-picks:
    `shared_days_effective >= 300`, `amplitude_bias <= 0.10`, `not needs_resample`,
    `not not_earth`. **115,228 of 282,481** pairs survive.
  - **No station appears twice in the whole sample**, enforced in the builder. Stage 5 put
    G.DRV in three of five pairs and tested one station's data three times.
  - `needs_resample` pairs are excluded: the on-read 124/125 resample is correct and is
    covered by the engine's own selftest, but carrying it into a study whose point is to
    isolate two variables would add a third.
  - Fixed across the sweep, so every `(n, NW)` comparison is **within-pair**.

  The sample's own table already answers one of PART C's questions before any correlation is
  computed — `NW_high(r) = N*c_min/(4r)` with `c_min` taken over the **analysis band**
  (3.58 km/s at 20 s, not Stage 8's single 3.5):

      decile   dist_km     NW_high at   3 h    6 h   12 h   24 h      phase axis
      0            826                 11.7   23.4   46.8   93.5      admissible
      0          2,502                  3.9    7.7   15.4   30.9      admissible
      1          3,751                  2.6    5.1   10.3   20.6      admissible
      2          5,484                  1.8    3.5    7.0   14.1      admissible
      2          6,646                  1.5    2.9    5.8   11.6      declined
      4          9,252                  1.0    2.1    4.2    8.3      declined
      5          9,673                  1.0    2.0    4.0    8.0      declined
      7         13,598                  0.7    1.4    2.8    5.7      declined
      9         17,462                  0.6    1.1    2.2    4.4      declined

  > [!WARNING]
  > **THE 6 h PRODUCTION WINDOW PUTS `NW_high` BELOW THE HARD TAPER FLOOR FOR MOST OF THE
  > CORPUS.** `FastMultitaper` RAISES at `K = 0` below `NW ~ 3`. From decile 2 outward,
  > `NW_high` at 6 h is **2.9 and falling** — so there is no bandwidth that both satisfies the
  > resolution criterion and produces a usable taper. Only at **24 h** does the median pair
  > reach `NW_high ~ 8`. This is Stage 8 RESULT 10 restated with the right `c_min` and against
  > real pairs, and it is the sharpest argument in the stage for a long window.

---

RESULTS

  > [!WARNING]
  > **THIS SECTION HAS BEEN REWRITTEN TWICE IN TWO DAYS AND BOTH REWRITES WERE RETRACTIONS.**
  > Every superseded claim is kept beside what replaced it, because on this stage the
  > corrections *are* the findings: three of them came from PI push-back on a result that
  > looked clean, and two came from plotting a thing instead of arguing about its summary
  > statistic.

  ─────────────────────────────────────────────────────────────────────────────────
  PART 1 — THE REFERENCE
  ─────────────────────────────────────────────────────────────────────────────────

  **R1. THE REFERENCE ERROR WAS MEASURED FROM THE WRONG QUANTITY, AND THAT WROTE OFF 73% OF
  THE CORPUS ON PAPER.** STEP A's arithmetic is `branch spacing > 2*eps`. The arithmetic was
  right; `eps` was not. It was taken as the **continental-vs-oceanic spread of two 1-D CPS
  models** (3.5% at 200 s) — an honest measurement of *how far apart the end members are*, and
  not of *how uncertain the average along a given path is*. A 9,509 km path crosses both and
  averages them.

  Measured properly (`stage9_gdm52.py build`, BH3 job 2722505) over the 20 real sample paths,
  826–17,462 km, the GDM52 **path-integrated** curves agree with one another to

      T                  50 s    75 s   100 s   150 s   200 s
      path-to-path       1.20%   1.12%   0.92%   0.54%   **0.37%**
      1-D end member     3.93%      —       —       —    3.51%     <- what was used before

      | eps at 200 s | max seedable r | phase axis |
      |---|---|---|
      | 3.51% (wrong quantity) | 6,626 km | 27.1% of pairs |
      | **0.37% (measured path spread)** | **62,853 km** | **150 – 20,075 km, the corpus** |

  **R2. GDM52 IS NOW THE REFERENCE, VIA EKSTROM'S OWN PATH INTEGRATION, AND IT RETURNS BOTH
  VELOCITIES.** `stage9_gdm52.py` drives the distributed `GDM52_dispersion` FORTRAN (option 6,
  "dispersion for a path"), integrating along the great circle and returning **phase AND
  group** at 100 frequencies from 4 to 40 mHz (250–25 s), with azimuthal anisotropy for
  Rayleigh. Known-good is the author's own distributed sample: **max |dc| = max |dU| =
  0.000e+00** over 100 rows, on axon-1 and BH3. All 15 Rayleigh maps (`R025`–`R250`) are held
  as well. The group half is what gave the FTAN ridge a per-path prior for the first time.

  **R3. A CYCLE SKIP IS A TILT, NOT A LEVEL SHIFT — WHICH IS HOW THE GROUP AXIS BOUNDS THE
  PHASE AXIS.** (PI, 2026-12-09.) A measured `U(T)` fixes the SHAPE of `k(omega)` exactly;
  the only free parameter is the constant of integration, which **is** the cycle count. A
  uniform branch error sends `k -> k ± pi/r`, displacing `c` by `cT/(2r)` — proportional to
  period, hence a **tilt**. The reference's shape is far better known than its level
  (measured: 1.06% tilt error against 1.54% level error), against a one-branch signature of
  **5.31% / 3.73% / 1.80%** at 6,600 / 9,509 / 19,989 km — margins **5.0x / 3.5x / 1.7x**,
  i.e. it works at every distance in the corpus. `stage9_reference.tilt_signature`.

  **R4. AND STEP D IS STILL BLIND TO A UNIFORM SKIP. BOTH ARE TRUE.** `U = d(omega)/dk` is
  invariant to a constant in `k`: one branch off moves phase velocity **4.42%** and predicted
  group velocity **1.4e-04**. R3 is not a group-vs-group comparison — it compares the *c(T)
  shape the group curve implies* against a reference shape. The group axis supplies the
  shape; the reference breaks the degeneracy. Neither does it alone.

  ─────────────────────────────────────────────────────────────────────────────────
  PART 2 — TWO DEFECTS IN THE INSTRUMENTS, ONE OF THEM IN PRODUCTION CODE
  ─────────────────────────────────────────────────────────────────────────────────

  **R5. RETRACTED: the `tau_max >= 3 x arrival` threshold and `n >= 18 r / U`.** Controlled
  within distance bands it looked solid. Controlled for distance **and window length
  together** it vanishes — at 24 h in the 3,000–6,600 km band the ratio columns read
  18 / 18 / 17 / 17, at 12 h 0 / 0 / 0. A high ratio is only *reachable* at a long window, so
  the ratio bins were window bins. The corpus-coverage table derived from it does not stand.

  **R6. *** THE 24 h WINDOW WAS A CONSTANT. A DEFECT IN `stage8_engine`, NOT IN STAGE 9. ***
  THIS IS THE SINGLE MOST CONSEQUENTIAL FINDING OF THE STAGE SO FAR.**

  The reference convention is `n = hours*3600 + 1`, so a "24 h" window asks for **86,401
  samples and a day holds 86,400**. `build_windows_day`'s overrun branch computed
  `b = spd - n = -1`, and `x[-1:86400]` is **one element**, which numpy broadcast across the
  whole 86,401-sample slot. **Every 24 h window was a constant equal to the day's last
  sample.** A constant has a flat, real, positive spectrum, so the coherency came out
  frequency-independent and its inverse transform is a **delta at lag zero** — an EGF with no
  wavetrain at all (visible directly in `fig/ftan_explained_1.png`, middle-right panel).

  It is silent, and it inverted the stage's headline. The 2026-12-09 sweep read the resulting
  near-delta rows as a spectacular FTAN ridge and ranked 24 h best; `_snr_at` on the same
  stacks reads **SNR 14.0 at 24 h against 220.0 at 12 h** (826 km) and **6.2 against 144.8**
  (2,502 km). Every 24 h number in that sweep is void.

  Stage 8's selftest asserts this function against `prepare_data.build_windows` at
  **3/4/6/8/12 h only**, and Stage 8's production `n` is 21,601 — so nothing it tested could
  catch it and no Stage 8 product is affected. Stage 9 is the first thing to ask for 24 h.

  **FIXED**: the builder now refuses `n > 86,400`, naming the off-by-one, and refuses any
  window that would come out short or broadcast. Every previously-tested `n` is unchanged
  (identical `nwin` and per-window std), and **Stage 8's 18-check selftest still passes**
  (job 2730356).

  > **AND THE CONSEQUENCE IS A PHYSICAL ONE, NOT JUST A BUG FIX.** A 24 h window **cannot be
  > cut from one day** under the reference convention. 24 h is *already* a cross-day window.
  > So the "12 h or 24 h or multi-day" question collapses: **12 h is the longest window that
  > exists within a day**, which is what the PI had proposed freezing on.

  **R7. `NW_high` IS BELOW THE HARD TAPER FLOOR AT 3 h AND 6 h FOR MOST OF THE CORPUS.**
  With `c_min` over the analysis band (3.574 km/s, not Stage 8's single 3.5): from decile 2
  outward, `NW_high` at 6 h is **2.9 and falling**. Round 2's normalised fraction grid
  therefore **degenerates to one floored point** for exactly the pairs this stage exists for,
  which is why an absolute NW ladder runs beside it.

  ─────────────────────────────────────────────────────────────────────────────────
  PART 3 — THE OBJECTIVE FUNCTION WAS WRONG THREE TIMES, AND THE THIRD TIME WAS STRUCTURAL
  ─────────────────────────────────────────────────────────────────────────────────

  **R8. TWO BUGS IN `prominence`, BOTH CAUGHT BY MEASUREMENT AND NEITHER BY REVIEW.**
  (i) The bar was 2.0 — "the peak stands twice the typical level" — which is the **median of
  pure noise** (null: median 2.43, p99 4.7). A noise input scored 10 `usable_rows` against 6
  for a noisy signal. (ii) Raising `S9F.MIN_PROMINENCE` to 8.0 then **changed nothing**,
  because `assess()` carried its own literal `min_prominence=2.0` and shadowed it —
  principle B in a default argument. `selftest` now asserts the two agree. **No correlation
  was recomputed to fix either**: every unit records `group_all_prominence`, so
  `stage9_table.py --bar` rebuilds the objective from the artifact.

  **R9. *** AND THEN THE STATISTIC ITSELF WAS THE WRONG QUESTION. *** The fix made it worse,
  which is what forced the picture.** `prominence` compares the peak against the background
  **within** the velocity window, across velocity. But at 826 km the whole 2–5 km/s window is
  `0.3 r` = **248 s** of lag, and a 50 s wavepacket is ~80 s long — a third of it. There is no
  background inside the window; the statistic was measuring the signal against itself.
  Measured against the verified `_snr_at`, both versions came out first uncorrelated and then
  **anti-correlated**: 1.2 where the engine read SNR 220, 13.8 where it read 5.7.

  Replaced by two quantities that are kept apart because they are different questions:

      DETECTION   `band_snr`    peak envelope INSIDE the velocity window over RMS envelope
                                BEYOND it, per period. Reference-free, and it is the engine's
                                own question resolved in period.
      ACCURACY    `dU_over_U`   against the reference, and ONLY in the comparison band.

  A third quantity, the lobe width, is **RESOLUTION** — recorded, never optimised. See R11.

  ─────────────────────────────────────────────────────────────────────────────────
  PART 4 — WHAT THE PICTURE SHOWED (PI: "show me the FTAN image", 2026-12-10)
  ─────────────────────────────────────────────────────────────────────────────────

  **R10. THE EGF AND THE NCF GIVE THE SAME SNR, AND THE RATIO IS A FREE SYMMETRY DIAGNOSTIC.**
  (PI's question.) `_snr_at` runs on the two-sided NCF, the FTAN on the folded EGF:

      826 km     engine 220.4   EGF 207.8   ratio **0.94**
      2,502 km   engine 145.0   EGF 154.1   ratio **1.06**

  The same measurement, as the PI said. A sqrt(2) gain was expected here and is wrong: that
  assumes the causal and acausal noise are INDEPENDENT, and in a converged ambient NCF they
  are the same wavefield. The ratio's departure from 1 therefore measures how **symmetric**
  the NCF is, i.e. how balanced the sources are — a diagnostic that came free from asking.

  **R11. VELOCITY RESOLUTION IS SET BY THE GAUSSIAN BANDWIDTH, AND IT HAS A FLOOR THE
  SIMPLE RELATION DOES NOT PREDICT.** (PI: "improving the FTAN image has to do with the
  bandwidth of the Gaussian windows and velocity resolution".) A filter
  `exp(-alpha*((f-f0)/f0)^2)` makes a packet of `k(alpha) = sqrt(2*alpha)/(2*pi)` periods, and
  `v = r/t` gives

      **dv/v  ~  k(alpha) * T * U / r**

  Measured at 826 km, 12 h, NW 20, in the 20–40 s band:

      alpha           5       20       50      200
      k            0.50     1.01     1.59     3.18
      lobe width  27.4%    29.5%    42.7%    70.8%      <- resolution, measured
      predicted    5.5%    11.0%    17.4%    34.8%      <- k*T*U/r alone
      |dU|/U       4.7%     5.6%     4.3%     7.4%      <- ACCURACY, ~flat in alpha

  The image sharpens dramatically as alpha falls — but the measured width sits **2–5x above**
  the packet-duration prediction at small alpha and converges only at large alpha. A small
  alpha is a WIDE filter, which spans a range of group velocities, so dispersion inside the
  band floors the lobe. The two terms trade, and the measured optimum is **alpha ~ 5–20**,
  not the 50 that was defaulted to.

  **R12. ACCURACY IS NOT RESOLUTION, AND THE MEASUREMENT WAS NEVER THE PROBLEM.** The ridge is
  **broad and correctly centred**: `|dU|/U` against the reference is **3–6%** at both short
  pairs and at every alpha. Conflating the two is what produced three wrong objective
  functions in a row.

  **R13. THE COMPARISON BAND IS 20–40 s, AND THE SHORT-PERIOD CONTINUATION CHECKS OUT.**
  (PI, 2026-12-10: GDM52 is earthquake-derived and starts at 25 s; the ambient field peaks in
  the microseisms. The honest overlap is 20–40 s.) Below 25 s the prediction is continued with
  the CPS 1-D **shape**, anchored to GDM52 over 25–40 s. The anchor scale is **1.0061**
  (826 km) and **1.0135** (2,502 km) — two independent models agreeing to **0.6–1.4%**, which
  is a real check on the continuation rather than an assumption about it.

  **R14. ON A BROAD LOBE THE ROW ARGMAX BEATS THE PROJECT'S CENTROID EXTRACTOR.**
  `03_machine_learning/ftan_grid.weighted_centroid_curve` is reused rather than reimplemented
  (PI, 2026-12-10), and needed one semantics-preserving line (`from __future__ import
  annotations`) to import under the cluster's Python 3.8. Measured at 826 km: argmax
  **4.3–5.6%** against centroid **6.1–8.0%**; the centroid is pulled toward the middle of the
  velocity axis by the broad high-velocity shoulder. It is the right estimator on a *resolved*
  ridge and the wrong one on a 27–71%-wide lobe.

  **R15. THE VELOCITY WINDOW IS WIDENED TO 1.5–5.0 km/s** (PI, 2026-12-10) — the lag span it
  covers is `r*(1/vmin - 1/vmax)`, so this is +56% at 826 km, and it is what makes the
  short-period structure below 2 km/s visible at all.

  ─────────────────────────────────────────────────────────────────────────────────
  PART 5 — THE MEASUREMENT (sweep 3, 2,260 units, 20 pairs, 150 days, BH3 `urseismo`)
  ─────────────────────────────────────────────────────────────────────────────────

  **R16. THE OBJECTIVE IS VALIDATED AGAINST THE VERIFIED INSTRUMENT, AND THE CHECK IS NOW
  TOOLING.** Rule 19 says a summary statistic must be validated externally before it is
  optimised. `band_snr` against `stage8_engine._snr_at`, which passed Stage 8's 5/5 exit test:

      Spearman rho = **+0.859** over 2,176 units
          0-3,000 km  +0.506      6,600-10,000 km  +0.741
      3,000-6,600 km  +0.797     10,000-25,000 km  +0.769

  Positive in every band. `stage9_table.py` now computes this from the artifact on every build
  and **exits non-zero if it is not positive** — the two previous objectives, which were
  anti-correlated, could not have produced a table at all.

  **R17. THE TABLE.** Selection: maximise DETECTION (`band_snr` in the comparison band)
  subject to ACCURACY (`|dU|/U <= 10%`) as a CONSTRAINT, then prefer the shorter window.
  Accuracy is never scored — mixing "is there an arrival" with "is it in the right place"
  into one number is the conflation that produced three wrong objectives.

      dec   distance (km)        n      NW    x NW_high   alpha   band SNR   |dU|/U
       0      826 -  2,502     12 h   40.00      0.85       5       419.2     5.6%
       1    3,751 -  3,948     12 h   10.29      1.00       5       245.8     2.2%
       2    5,484 -  6,646     12 h   21.12      3.00       5        22.7    10.0%
       3    7,925 -  8,116      6 h    3.57      1.50      20        10.6     8.1%
       4    9,252 -  9,477     12 h   20.00      4.79       5        37.8    47.8%  <- fails
       5    9,579 -  9,673     12 h   12.09      3.00       5        24.8     7.4%
       6   10,938 - 11,287     12 h   10.59      3.00       5        16.3     8.0%
       7   12,683 - 13,598     12 h    9.13      3.00       5        15.4     8.8%
       8   14,299 - 15,136     12 h    3.83      1.50       5        34.6     4.4%
       9   16,470 - 17,462     12 h   43.20     18.43      50         2.6     9.6%

  **`n = 12 h` in 9 of 10 deciles, and `alpha = 5` in 8 of 10.** 12 h is also the longest
  window that can be cut from a day (R6), so the window question is settled twice over. `NW`
  as a multiple of `NW_high` clusters at **1.0-3.0x**, which is Round 2's H1 (the normalised
  variable is the stable one) holding on a global corpus, and sits ABOVE 1.0x, which is their
  H2 ("wider is better") holding too.

  > [!CAUTION]
  > **TWO PAIRS PER DECILE IS THIN, AND THE TABLE SHOWS IT.** Decile 4 fails the accuracy
  > constraint outright (47.8%), and deciles 0/8/9 pick `NW` values that neighbouring deciles
  > do not. Within a decile, forcing both pairs onto one shared setting costs up to **52.6%**
  > of the objective. These are per-regime recommendations from TWO PAIRS EACH, not settled constants.

  **R18. *** THE POOR LONG-RANGE ACCURACY IS A BAND PROBLEM, NOT A DISTANCE LIMIT. *** ** The
  20-40 s restriction is right about *excitation overlap* — it is where the ambient field and
  the earthquake-derived model both have energy — but 20-40 s ambient energy does not survive
  10,000 km of attenuation. Recomputed offline from the per-row arrays (no correlation
  recomputed), median `|dU|/U` against the reference at 12 h, alpha 5, rows with band SNR >= 5:

      distance            20-40 s    **40-80 s**    80-150 s   150-250 s
      0-3,000 km            5.6%       **2.4%**        3.8%       2.1%
      3,000-6,600 km       11.2%       **1.3%**        2.8%       3.1%
      6,600-10,000 km      25.9%      **13.9%**       14.2%      16.4%
      10,000-25,000 km     35.8%      **12.8%**       15.5%      15.7%

  **40-80 s is the best band at every distance**, and at long range it is nearly 3x better
  than 20-40 s. It is also comfortably inside GDM52's own 25-250 s validity, so the comparison
  stays legitimate. With the band chosen per distance the group axis is good to **1.3-2.4% out
  to 6,600 km and ~13% beyond** — a different conclusion from the 20-40 s-only reading, and
  the reason the comparison band should be a per-regime parameter rather than one constant.

  **R19. *** `NW_high` IS A PHASE CRITERION AND DOES NOT GOVERN THE GROUP AXIS. THE TWO AXES
  OBEY DIFFERENT CEILINGS, AND THE RATIO BETWEEN THEM IS PREDICTED. *** **
  (PI, 2026-12-10: *"what do the NW results mean for theory, taper size etc? Does it differ
  for phase vs group? Do the theoretical predictions match empirical results? If not, why?"*)

  Two ceilings exist and they are not the same quantity:

      resolution (PHASE)   2W <= Delta_f_zero = c/(2r)   ->  NW_high = n*c_min/(4r)
      lag reach  (GROUP)   tau_max = n/(2 NW) >= r/U     ->  NW_lag  = n*U/(2r)

      **NW_lag / NW_high = 2U/c_min = 2.14**   (U = 3.830, c_min = 3.574 km/s over 20-200 s)

  Measured, 20 pairs, 12 h, NW that maximises `band_snr`:

      | | vs NW_high | vs NW_lag |
      |---|---|---|
      | GROUP axis, median | **1.73** | **0.81** |
      | | exceeds the ceiling at **19 of 20** | respects it at **18 of 20** |
      | PHASE axis, median (**4 pairs only**) | 1.10 | 0.51 |

  **A ceiling that is exceeded at 19 of 20 pairs is not the ceiling for that measurement.**
  The group optimum violates the resolution criterion by 1.5-4.8x and respects the lag-reach
  criterion almost everywhere — and the median overshoot against `NW_high`, 1.73, sits
  between 1 and the 2.14 that separates the two bounds. That is the signature of a quantity
  limited by the *second* bound and not the first.

  **CARRYING THE BAND CORRECTION THROUGH, so the conclusion is not left resting on the
  superseded `c_min`.** The sweep computed `NW_high` with `c_min` over 20-200 s, which R20/R21
  show is 10.3% too tight for a measurement scored at 40-80 s. Correcting it:

      group overshoot vs NW_high(20-200 s)   1.73      <- as measured
      group overshoot vs NW_high(40-80 s)    1.57      <- band-corrected
      NW_lag / NW_high(40-80 s)              1.94      (2U/c_min with c_min = 3.942)

  **The conclusion is unchanged**: the group optimum still exceeds the resolution ceiling by
  ~57% and still sits below the lag-reach ceiling. A 10% correction does not reach a 73%
  overshoot, which is the point — the two axes obey different ceilings, and that is not an
  artefact of how `c_min` was taken.

  **WHY THE THEORY "FAILS" — it does not; it was applied to the wrong axis.** `NW_high` was
  derived to keep two Bessel **zero crossings** resolvable in the frequency domain. That is
  what the phase picker needs. The group axis reads the **lag of an envelope peak** in the
  time domain and has no crossing-resolution requirement at all; what it cannot survive is
  spectral smoothing wide enough to attenuate the arrival's own lag. Applying a frequency-
  resolution ceiling to a time-domain envelope measurement was the error, and the empirical
  1.73 is the size of it.

  **AND THE BINDING CONSTRAINT SWITCHES WITH DISTANCE**, which is visible in `NW_best/NW_lag`:

      826 - 3,751 km     0.40 - 0.47      interior optimum; NEITHER ceiling binds
      3,948 - 8,116 km   0.57 - 0.73      transition
      9,477 - 17,462 km  0.93 - 0.99      pressed against the LAG-REACH boundary

  At short range SNR is already 250-420 and extra tapers buy nothing while costing velocity
  resolution, so the optimum is genuinely **interior** — the interior optimum the
  bias-variance framework predicts and that Round 2's sweep (H2) did not find. At long range
  tapers are scarce, every one counts, and the optimum sits right at the bound.

  **TAPER COUNT.** `K ~ 2*NW` at the optimum runs **72 at 826 km down to 4 at 17,462 km**, and
  `r` (the fast transform's transition tapers) stays 11-24 throughout, as Round 2 reported for
  NW 5-1600. So the whole corpus is served without re-architecting the estimator — which is
  FastMSPEC's structural claim, holding here unconditionally rather than because NW happened
  to land somewhere convenient.

  **CAVEAT, STATED.** The phase row rests on **4 pairs** and carries one outlier (2,502 km at
  5.19x `NW_high`). "Phase respects its ceiling, group respects the other one" is consistent
  with the data and is not established by it; the phase pass needs the full sample.

  > **NOTATION, because it collided once.** `n` in this document is always the WINDOW LENGTH
  > IN SAMPLES (`n = 43,201` is 12 h). Sample sizes are written out as "4 pairs", "20 pairs",
  > "2,260 units" and never as `n = 4`.

  **R21. `c_min` IS A PROPERTY OF A BAND, AND TUNING FOR ONE BAND COSTS RESOLVABILITY IN
  ANOTHER.** (PI, 2026-12-10.) Two distinct errors, both now explicit and both measured:

      the band it was taken over       20-200 s   20-40 s   40-80 s   80-150 s
      c_min (km/s)                        3.574     3.574     3.942      4.108
      NW_high relative                    1.000     1.000     1.103      1.149

      the reference it was taken from   1-D continental c_min(40-80 s) = 3.942
                                        GDM52 per path: median 3.955, range 3.871-4.038
                                        per-path / 1-D: median **1.003**, spread 4.2%

  The band error is **10.3%**; the per-path correction is **~2%** (small for the same reason
  R1 found — at 40-80 s a long global path averages over enough structure that paths
  converge). Both are now explicit arguments: `stage9_reference.nw_high(n, r, ref, band)`.

  **AND THE COST OF TUNING FOR THE EARTHQUAKE BAND IS REAL.** `Delta_f_zero = c(f)/(2r)` and
  `c(f)` RISES with period, so crossings are packed tightest at SHORT period and the criterion
  binds hardest there. Setting NW from 40-80 s over-smooths below it by `c_min(40-80)/c(T)`:

      T            20 s   25 s   30 s   40 s   80 s
      2W exceeds  x1.10  x1.06  x1.03  x1.00  x0.96

  **This is a phase-axis cost, not a group-axis one.** The FTAN at 60 s uses only frequencies
  near 1/60 and never sees it. The picker WALKS across frequency — seeds long, tracks short —
  so a 10% over-smoothing at 20 s degrades the very crossings the walk must follow. A second,
  independent reason the two axes want different NW, on top of their two different ceilings.
  The phase pass therefore takes its ceiling over the WALKED band and the group axis over the
  MEASUREMENT band (`S9R.BAND_WALK` / `S9R.BAND_MEASURE`).

  > [!IMPORTANT]
  > **HOW THESE CEILINGS ARE TO BE USED** (PI, 2026-12-10): *"this is just a theory, and
  > empirical results may violate theory, but for now it helps us anticipate outcomes of the
  > experiments. When we finally close n and NW we should have a reasoning grounded in data
  > and theory."*
  >
  > So the ceilings are **predictions to be tested, not constraints to be enforced**. R19 is
  > exactly a case of the data violating a theory — the group optimum exceeds `NW_high` at 19
  > of 20 pairs — and the right response was to find the theory that *does* govern that axis,
  > not to clip the data to the one that did not. Neither number closes `(n, NW)` on its own:
  > the sweep without the ceilings is a search with no expectation to falsify, and the
  > ceilings without the sweep are an assertion. **The closing argument must cite both, and
  > must say where they disagree.**

  > [!WARNING]
  > **R20 IS AMENDED, 2026-12-20 (PI): 40–80 s IS A BENCHMARK BAND, NOT A PROTOCOL LIMIT.**
  > *"We didn't settle on 40–80 seconds. We used that as a bandwidth to benchmark quality on
  > noise-vs-earthquakes."* This entry overstated it as a settled measurement band and the
  > overview repeated the overstatement. **The delivered product carries the full passband,
  > 2.5–200 s**, and nothing about ADAMA's 5–40 s range is a limit on a global dataset.
  >
  > **And the R18 band scan's verdict on the short end does not stand either.** It reported
  > 23–49% `|dU|/U` at 5–20 s — but **GDM52 stops at 25 s**, so every row below that was
  > scored against a CPS-*continued* curve. A large part of that "error" is reference error,
  > not measurement error, and it was allowed to read as a verdict on 5–20 s when it was
  > mostly a verdict on the reference. ADAMA is a real 5–40 s comparator over Africa; that is
  > how to actually test the short band, and it is a second reason to front-load Stage 12.

  **R20. DECISION: THE MEASUREMENT BAND IS 40-80 s** (PI, 2026-12-10). R18's table measured
  it; this records it as the setting. 20-40 s remains the right statement about *excitation
  overlap*, and is retained as a secondary diagnostic for short paths.

  **R22. *** THE PHASE PICKER CONVERGES ON 4.3% OF THE CORPUS, AND THE REFERENCE IS NOT WHAT
  IS STOPPING IT. *** ** The full phase pass, 20 pairs, 1,144 units, 150 days, GDM52 per-path
  reference and the walked-band ceiling.

      distance            units   converged
      0 - 3,000 km           70      38.6%
      3,000 - 6,600 km      100       4.0%
      6,600 - 10,000 km     198       **0.0%**
      10,000 - 25,000 km    204       **0.0%**

  Translated to the real distance distribution, the phase axis yields a pick for **~12,170 of
  282,481 pairs = 4.3%** of the corpus. The group axis measures on essentially all of them.

  > [!WARNING]
  > **"ADMISSIBLE" IS NOT "CONVERGES", AND R1's OPTIMISM DID NOT TRANSFER.** R1 established
  > that the *cycle count is decidable* across the corpus once `eps` is the measured path
  > spread — and that stands. It is a statement about whether the branch CAN be chosen. It is
  > not a statement about whether seislib's WALK succeeds, and the walk is what produces a
  > curve. Those were conflated, here by the same document.

  **AND THE BETTER REFERENCE BUYS ESSENTIALLY NOTHING FOR CONVERGENCE**, which is the result
  that locates the problem:

      GDM52 per path    572 units,  31 converged   **5.4%**
      1-D continental   572 units,  32 converged   **5.6%**

  The whole reference programme — R1 through R3, the GDM52 integration, the per-path curves —
  moves convergence by **0.2 percentage points, in the wrong direction**. So the limiting
  factor is not reference accuracy. It matters for the ceiling arithmetic and for separating
  the `bad_quality` contamination, and it does not make the walk succeed.

  **WHAT IS ACTUALLY DEGRADING IS CROSSING QUALITY, measured reference-free (C1):**

      distance            median C1   median crossings
      0 - 3,000 km             0.27          26
      3,000 - 6,600 km         0.52          79
      6,600 - 10,000 km        0.54         105
      10,000 - 25,000 km       0.55          98

  The crossings are *plentiful* at distance — 98-105 of them — and **more than half are poor
  by the one criterion that consults no prior**. Window length barely moves it (6.2 / 6.3 /
  4.1% convergence at 3 / 6 / 12 h). So this is not a bandwidth or a window problem and it
  will not be fixed by tuning `(n, NW)`.

  **THE ROUTE THE PI ALREADY NAMED.** *"There are ways to still use phase when cycle skips,
  i.e. AkiEstimate code... not used here for finding w, but useful regardless for good
  coherence measurements"* (2026-12-09). AkiEstimate fits the Bessel function **continuously**
  rather than picking and tracking discrete zero crossings, so it has no walk to fail. On this
  evidence that is not an alternative worth noting — it is the only identified route to a
  phase product beyond ~3,000 km, and it belongs in the scope of whatever stage owns the phase
  deliverable.

  **CEILINGS, for completeness.** On the 3 pairs that converged, NW_best sits at median
  **0.87x** the resolution ceiling (taken over the WALKED band, per path) and 0.43x the
  lag-reach ceiling — consistent with the phase axis respecting the resolution criterion while
  the group axis respects the other one (R19). **Three pairs. It remains suggestive and is not
  established**, and this time the obstacle is not sample size but that the picker does not
  converge often enough to build a sample from.

  **R23. *** THE ANCHOR+DRIFT CRITERION ACCEPTS NOISE AT THE SAME RATE AS DATA. THE "85%" IS
  WITHDRAWN. *** ** The replacement for seislib's walk — anchor at the lowest frequency nearest
  the reference, then track by continuity under a 3%-per-step gate on `c/c_ref` — scored
  **17/20 = 85%** against seislib's 4.3%, including a 17,462 km path. Before reporting that as
  corpus coverage it was run against a null: the same pairs, the same criterion, with the
  coherency **phase-scrambled** (`|gamma(f)|` kept, the arrival destroyed). Job 2738282 vs
  2738358, 12 h, NW 20, 150 days, 10–200 s.

      ACCEPT    REAL 17/20 = 85%        NULL 17/20 = 85%

  **Identical.** The criterion is not measuring the data. Two independent defects produce this,
  and the second is the worse one:

  1. **The gate cannot see a skip smaller than its own tolerance.** A wrong branch is displaced
     by `|dc|/c = cT/(2r)`, which at 50 s falls below the 3% step tolerance beyond ~3,300 km.
     Measured branch spacing against the discrimination margin (null minus real `match_long`):

         dist_km   spacing  /gate    margin        REAL / NULL
             826    11.90%   3.97    + 2.2 pp    ACCEPT / ACCEPT
           2,502     3.91%   1.30    **+18.2 pp**  ACCEPT / REJECT
           3,751     2.70%   0.90    **+13.5 pp**  ACCEPT / REJECT
           3,948     2.52%   0.84    - 2.2 pp    ACCEPT / ACCEPT
          ...18 pairs below the gate, median margin **+0.1 pp**...
          17,462     0.57%   0.19    + 0.9 pp    ACCEPT / ACCEPT

     The only two pairs that discriminate are the two whose spacing is nearest the gate.
     Spearman(spacing, margin) = **+0.272, p = 0.25** — suggestive at n = 20, **not
     established**, and recorded as such.

  2. **`match_long` IS CIRCULAR.** The anchor is *defined* as the crossing nearest `c_ref` at
     the lowest frequency; `match_long` then scores agreement with `c_ref` at long period. It
     measures how well the track stayed where it was pinned. Any input with crossings satisfies
     it — which is why even 826 km, with 11.9% spacing where a skip should be unmissable,
     accepted the null. This defect is architectural, not statistical, and no sample size fixes
     it.

  > [!WARNING]
  > **A criterion built from the reference cannot be validated against the reference.** The
  > drift gate was designed, tuned and read entirely against `c_ref`. It passed every check it
  > was shown and was wrong from the first line. The null cost one array job and inverted the
  > headline result. Rule 19 says validate the statistic; R16 did it for `band_snr` on the
  > group axis and the phase axis skipped it, and the skip is the whole of this entry.

  **WHAT SURVIVES, AND IT IS A REAL RESULT.** Seeding and tracking fail at opposite ends of the
  band and for different reasons, and separating them turns a failure into a resolution limit:

      SEED, long period     decidable iff branch_spacing > 2*eps(T). Holds across the corpus --
                            3.5x margin even at 17,462 km. **R1 stands, unchanged.**
      TRACK, short period   branch spacing SHRINKS with period. Below the step-to-step scatter
                            of a correct track, no step-based criterion can separate a skip
                            from scatter -- *which is the result above*.

  Setting `cT/(2r) = scatter` gives the shortest trackable period, **`T_min = 2*r*scatter/c`**,
  now `S9R.trackable_period_min` and compiled as selftest check 24 (**24/24**), which asserts it
  inverts `branch_spacing` exactly at every distance so the two cannot drift apart. This is the
  short-period bound `usable_period_window` never had: it bounded the seed and then set
  `T_lo = t_lo` unconditionally.

  > [!CAUTION]
  > **`scatter` CANNOT BE MEASURED FROM A TRACKED CURVE, AND THE FIRST ATTEMPT TO DO SO WAS
  > CENSORED BY THE TRACKER ITSELF.** `stats` was extended to record `median_excess` per track
  > to put a measured number into `T_min`. It returns 0.13–1.17% — which would give `T_min` of
  > 16 s rather than 175 s at 17,462 km and erase the whole effect. **It is not a scatter
  > measurement.** A nearest-neighbour tracker *selects* the closest rung, so its step size is
  > bounded by half a branch spacing by construction. Measured against that ceiling:
  >
  >     dist_km        826     3,751     9,252    13,598    17,462
  >     excess/half-gap  **0.19**      0.25      0.34      0.38      **0.49**
  >
  > A fixed fraction of the gap at every distance — the selector's own bound rescaled, not a
  > property of the data. **So `T_min` is bracketed, not pinned**: at 0.2% scatter it is ~17 s
  > at 17,462 km, at 2% it is ~175 s, and nothing here decides between them. The formula and
  > its compiled invariant stand; the number does not, and is not quoted as one.

  **AN ATTEMPT TO RESCUE THE CENSORED QUANTITY, AND ITS WITHDRAWAL — THE SECOND STATISTIC THE
  SAME NULL KILLED IN ONE SITTING.** A tracker choosing uniformly within ±half a gap has median
  displacement exactly 0.5 of the half-gap, so the ratio above looked like a *decidability
  margin* with a chance value fixed by construction rather than assumed:
  `D = median_excess_free / half_branch_gap`. On real data it rises monotonically 0.19 -> 0.49
  over 826 -> 17,462 km, which reads beautifully as "saturating at chance on the longest path".
  **It does not survive its null** (job 2738605):

      dist_km        826     6,646     9,477    13,598    17,462    median
      D real       0.194     0.299     0.395     0.379     0.492     0.354
      D null       0.227     0.197     0.176     0.154     0.139     **0.179**

  **The noise scores BETTER than the data on 19 of 20 pairs** (Wilcoxon p = 1e-5), and
  `Spearman(distance, D_null) = -0.988` — a near-deterministic function of distance, which is
  the signature of an analytic quantity rather than a measurement. The cause is R24's own
  result read backwards: the scramble delivers ~4,094 crossings at every distance, so
  consecutive crossings are packed in frequency, the ladder barely shifts between them, and the
  nearest rung is always close. **`D` measures crossing density, not decidability.** Withdrawn.

  > [!CAUTION]
  > **Two statistics, both built to judge the phase axis, both withdrawn by the same one-line
  > null in the same session.** The drift gate and `D` were each constructed from a quantity
  > the tracker itself controls, and each looked monotone, physical and well-behaved on real
  > data alone. Neither was wrong in a subtle way — the scramble separated them from the data
  > by *less than zero*. The cost of the test was one array job each. **No phase-axis statistic
  > from this stage may be reported without its null**, which is rule 19 applied to the axis
  > that skipped it.

  So decidability at range remains **open**: the drift gate cannot measure it, `D` cannot
  measure it, and `T_min`'s scatter cannot be read off a tracked curve. What `T_min` gives is
  the *form* of the bound and a compiled invariant tying it to `branch_spacing`; pinning it
  needs a scatter estimated without a tracker in the loop — for instance from the residual of
  observed crossing frequencies against the reference's predicted Bessel zeros, which selects
  nothing. That is a Stage 10 item, not a Stage 9 gap left unnamed.

  **So the phase axis is not failing at long range — it is being asked for periods it cannot
  resolve there.** That is a different claim from R22's, it is quantitative, and it points at
  the same remedy by a second independent route: a method with no discrete walk. AkiEstimate
  fits the Bessel continuously and has no branch to step, so `T_min` does not bind it.

  **R24. *** CROSSING DENSITY SEPARATES DATA FROM NOISE COMPLETELY — 20/20 AND 20/20, NO
  OVERLAP — AND IT IS THE FIRST PHASE STATISTIC HERE THAT IS NOT CIRCULAR. *** ** R23 left the
  phase axis with no working quality statistic. The replacement consults no picked branch and
  no reference velocity, only a count. Zeros of `J_0` are asymptotically `pi`-spaced in their
  argument `x(f) = 2*pi*f*r/c(f)`, so the number of crossings between `f_lo` and `f_hi` is
  fixed by the GEOMETRY:

      N_pred = [x(f_hi) - x(f_lo)] / pi = 2r * ( f_hi/c(f_hi) - f_lo/c(f_lo) )

  A phase scramble keeps `|gamma(f)|` and therefore the bandwidth, but its crossing rate is
  Rice's — set by the spectrum's second moment and **carrying no `r` at all**. Same 20 pairs,
  10–200 s, jobs 2738455 / 2738456:

      dist_km    N_pred    N_obs REAL    N_obs NULL    ratio REAL    ratio NULL
          826        49           101          4,080         2.073        83.736
        3,751       229           262          4,068         1.146        17.788
        9,252       482           306          4,132         0.634         8.565
       17,462       910           342          4,101         0.376         4.507

      REAL  ratio range 0.354 - 2.073        NULL  ratio range 4.51 - 83.74
      OVERLAP: NONE.   threshold `N_obs/N_pred < 3.29` -> **20/20 kept, 20/20 rejected,
      100% balanced accuracy.**   Wilcoxon p = 1e-5.

  **The null's own behaviour is the proof that the statistic is reading geometry.** Its count
  is **4,094 ± 49 across a 21x distance range** — flat, Spearman(distance, N_null) = +0.114,
  **p = 0.63**. The real count tracks the prediction instead: Spearman(distance, N_real) =
  **+0.601, p = 0.005**. Noise cannot know `r`; the data does.

  **AND THE SHORTFALL IS ITSELF A MEASUREMENT.** The real ratio falls from 2.07 at 826 km to
  0.38 at 17,462 km — long paths deliver *fewer* crossings than the geometry predicts over
  10–200 s, because the short-period end of the band has stopped being coherent. Inverting
  `N(f) = N_obs` for `f*` gives a reference-free DETECTION period:

      826 - 6,646 km    T_detect = **10 s**  (the band edge: nothing is missing)
      7,925 - 11,287 km T_detect = 12 - 16 s
      15,136 - 17,462 km T_detect = **20 - 23 s**
      Spearman(distance, T_detect) = **+0.897, p < 1e-4**

  > [!IMPORTANT]
  > **DETECTION AND TRACKABILITY ARE DIFFERENT THRESHOLDS.** At 17,462 km the Bessel pattern is
  > *present* down to ~23 s — that is measured, reference-free, and null-tested. Whether the
  > branch is *decidable* that far down is a separate question, and R23's caution is that
  > `T_min` there is bracketed between ~17 s and ~175 s because the scatter feeding it cannot
  > be measured from a tracked curve, and the one attempt to measure it another way was
  > withdrawn by its own null. **So the size of the gap is open**, and the case for a
  > continuous Bessel fit rests for now on R22's 4.3% and R23's demonstration that step-based
  > criteria are unmeasurable at range — not on an octave count, which is not yet earned.

  **COMPILED, both ways, on a synthetic with a known answer** — selftest check 25, **25/25**.
  At 4,000 km over 20–200 s the geometry predicts 103 crossings, the synthetic delivers **104
  (ratio 1.01)**, and its phase scramble delivers 2,904 (ratio 28.11, **27.9x higher**). The
  statistic cannot now be read again without its null having been run.

  > [!NOTE]
  > **The first version of that check FAILED, and the reason is worth keeping.** It built the
  > known-good with `noise=0.05` per frequency bin and scored **18.55** — indistinguishable
  > from a scramble. `J_0(x) ~ sqrt(2/(pi x))` has amplitude 0.042 at 4,000 km and 20 s, so the
  > noise exceeded the signal and manufactured a crossing every few bins. A stacked
  > `coh_sum/coh_num` is smooth in frequency and does nothing of the kind — which is precisely
  > why real pairs score 0.35–2.07. The synthetic's noise model was wrong for this corpus, not
  > the statistic.

  **Status: a detection test, not an accuracy test.** It establishes that an arrival with this
  path's geometry is present. It says nothing about whether a picked branch is the right one —
  that is what R23 shows no step-based criterion can do at range. Both belong in the Stage 10
  package: `crossing_density` as the phase-axis gate, `trackable_period_min` as the bound on
  what the gate's output may then be used for. **n = 20 pairs**; the separation is wide enough
  that it is unlikely to be a sampling accident, but it has not been run on the corpus.

  **R25. THE ILLUMINATION TABLE — which cells DEPEND on long paths, per period band.**
  *(scoped 2026-12-21. **RUN AND ANSWERED 2026-12-21** — results after the scope.)*

  *** THIS EXISTS BECAUSE THIS DOCUMENT CONFLATED LONG PERIOD WITH LONG DISTANCE. *** (PI,
  2026-12-20: *"don't conflate long period with long-distance. Long-distance is hard to
  interpret for obvious reasons, and so should only be interpreted when it adds value to
  global illumination."*) They are separate axes. Distance is an **interpretability** problem
  — multipathing, off-great-circle propagation, 3-D effects, stationary-phase violation — not
  a measurement-feasibility one. A 17,462 km path measures fine; whether to believe what it
  says about a particular piece of Earth is a different question.

  **So the criterion for interpreting a long path is MARGINAL ILLUMINATION, not whether the
  measurement succeeded.** Stage 5 already answered "is every cell lit" — yes, 3,000 of 3,000,
  minimum 710 paths. That is the wrong question. The right one is:

  > Which cells go dark, or lose azimuthal coverage, if every path beyond `X` km is dropped —
  > **evaluated per period band**?

  A cell that still resolves without long paths never needs a long-distance interpretation. A
  cell that only lights up when long paths are included is exactly where the interpretive
  difficulty is worth accepting, and that set is the honest scope for long-distance
  measurement.

  > [!CAUTION]
  > **AND STAGE 5's "EVERY CELL IS LIT" IS A LONG-PERIOD STATEMENT. PERIOD WAS NEVER A
  > VARIABLE IN IT.** It was computed at one reference wavelength — 100 km, T ~ 25 s — and the
  > lighting is done by paths of 9,463 km median length. R24 measured directly that such paths
  > carry nothing short: `T_detect` rises **10 s at 826 km -> 23 s at 17,462 km** (Spearman
  > +0.897), because attenuation removes the short periods before arrival. So at 5–20 s the
  > cells that `axon-2:~/global-tomography/docs/GAP_ANALYSIS.md` lists as absent — oceans,
  > Antarctica, South Asia, South America outside Brazil, Africa outside ADAMA — **are absent
  > for us too, and Stage 5 cannot see it.** An earlier version of this section generalised
  > Stage 5's single-wavelength result across period and used it to contradict the PI. The
  > contradiction was wrong; the two results are about different bands.
  >
  > Note the sibling project's question 4 — *"what network design closes the remaining gap,
  > and at what expected resolution"* — names THIS project's ~2,000-station programme as its
  > answer. R25 is that answer computed from our own corpus rather than from a literature
  > survey.

  **Output:** a `(period band) x (max-separation cut)` table on Stage 5's 412 km / 3,000-cell
  equal-area grid, with per-cell maps, each path gated by the MEASURED `T_detect(r)` rather
  than by a flat far-field criterion. **It is never a build filter** — it produces per-pair,
  per-band illumination flags carried as COLUMNS, per the settled rule that every floor is a
  query filter and `dist_km` is a parameter selector, not a scheduling key.

  **Why it is worth running before Stage 12 and not after:** AkiEstimate costs ~282,000 CPU-h
  per component ungated, about 24x the entire correlation programme. Gating it to the pairs
  whose measurements will actually be interpreted is the single largest cost lever in the
  project. R25 does not gate Stage 11 — we correlate everything regardless, because
  correlation is cheap and is the only step expensive to redo.

  ───────────────────────────────────────────────────────────────────────────────
  R25 RESULTS — run 2026-12-21, `production/stage9_illumination.py`
  output `/scratch/tolugboj_lab/wavenet_ncf/run/stage9/r25/`
  ───────────────────────────────────────────────────────────────────────────────

  **The gate is `T_detect(r)`, and it is fitted, not assumed.** R24's bracket inversion over
  20 pairs gives

      T_detect(r) = 0.3234 * r_km ^ 0.4256        1-sigma scatter x1.19
                    6.1 s @ 1,000 km   16.0 s @ 9,509 km (median)   21.9 s @ 20,000 km

  Spearman(dist, T_detect) = **+0.898** — reproducing R24's +0.897 from an independent code
  path, which is the only check available on a 20-pair fit.

  > [!CAUTION]
  > **THE FIT IS CLAMPED AT 10 s, AND BANDS BELOW IT ARE REPORTED "UNMEASURED", NOT "DARK".**
  > The raw power law extrapolates to 6.1 s at 1,000 km — below the 10 s short edge of the
  > band R24 actually measured in. Letting it run would have declared the 5–10 s band
  > *illuminated by short paths*, from a region of the fit where there is no data. It is
  > clamped at `fit["r24_band_s"][0] = 10 s`, and the 5–10 s row reads **unmeasured for all
  > 3,000 cells** — an honest absence of evidence rather than a manufactured result in either
  > direction. `n = 20`; recompute from real per-pair detection once Stage 11 lands.

  **The walk.** 282,481 paths x 1,493 stations x 3,000 cells @ 412.3 km, stride 2, walked
  **once** into `crossings.parquet`; every (band, cut) pair is then a query over it. Six bands
  x 18 cuts from 1,000 to 20,100 km.

  **The classification** (`robust` = resolves using paths <= 4,000 km only; `resolved` is
  Stage 5's own test, `n>=10 AND A>=0.6 AND gap<=60 deg`):

  | band | robust | long-dependent | dark | unmeasured |
  |---|---:|---:|---:|---:|
  | 5–10 s | 0 | 0 | 0 | **3,000** |
  | 10–20 s | 575 | 0 | 2,425 | 0 |
  | 20–40 s | 676 | 1,532 | 792 | 0 |
  | 40–80 s | 676 | 1,640 | 684 | 0 |
  | 80–150 s | 676 | 1,640 | 684 | 0 |
  | 150–200 s | 676 | 1,640 | 684 | 0 |

  **Four findings, in order of how much they change what we do.**

  **1. Stage 5's "3,000 of 3,000 lit" is purchased entirely with long paths.** At 20–40 s the
  resolved count runs 464 (4,000 km cut) -> 1,113 (9,000) -> 1,567 (12,000) -> 1,689 (16,000);
  full illumination arrives only at cut >= 9,000 km and only once every band above 40 s is
  included. **1,532 of 3,000 cells at 20–40 s exist on the map only because of paths longer
  than 4,000 km.** That is the answer to the PI's question, and it is the opposite of a
  licence to discard long paths: more than half the map is made of them.

  **2. At 10–20 s there are no long-dependent cells at all — 2,425 cells are simply dark.**
  Long paths do not rescue the short band, because `T_detect(r)` has already removed it. The
  575 that survive are the dense continental networks. This is the band where the sibling
  project's gap analysis and ours agree, and it is period, not distance, that closes it.

  **3. Above 40 s illumination becomes period-independent** — 676 / 1,640 / 684, identical
  across 40–80, 80–150 and 150–200 s, because every path in the corpus carries every one of
  those bands. **All of the band-dependence in this corpus lives below 40 s.**

  **4. 684 cells never resolve at any cut, in any measurable band.** Not a gating decision —
  a map of where a ~2,000-station global network still cannot see, which is precisely what the
  sibling project's question 4 asked for.

  **The AkiEstimate cost lever — a NON-RESULT, recorded as one.** The obvious gate, *"keep
  pairs crossing at least one interpretable cell"*, keeps **92.6%** of pairs at 20–40 s and
  **99.93%** above 40 s. It is not a lever; it is a tautology on a global network. Reporting
  "99.9% of pairs are interpretable" as though it were a finding would have been a proxy for
  a cost decision it does not make (principle A, rule 19). The real lever is **redundancy** —
  a per-cell quota K, keeping the K best-weighted pairs per target cell:

  | K | pairs kept | % of corpus | target cells still covered |
  |---:|---:|---:|---:|
  | 10 | 1,916 | 0.68% | 28.8% |
  | 50 | 8,125 | 2.88% | 58.1% |
  | 100 | 15,524 | 5.5% | 64.9% |
  | **200** | **30,273** | **10.7%** | **71.7%** |
  | 500 | 74,610 | 26.4% | 79.5% |
  | 1000 | 145,305 | 51.4% | 84.2% |

  At 40–80 s, K=200 buys 72% of the target cells for 11% of the pairs. **This is the quantity
  to set with the PI**, and it is now a dial with a measured curve behind it rather than an
  argument. See also Stage 12A: the per-pair AkiEstimate cost measured there is ~19x lower
  than the figure this gate was being justified against, which weakens the case for gating at
  all.

  **Carried as columns, never as a filter.** `pair_illumination_flags.parquet` holds the
  per-pair, per-band flags; `cell_class.parquet` and `cell_band_cut.parquet` hold the cell
  side; `illumination_table.csv` is the (band x cut) summary. Nothing in Stage 11 reads any
  of them.

  **Maps** (regenerated 2026-12-21 on an equal-area projection with coastlines, after the
  first equirectangular pass was judged unreadable):

  | file | what it shows |
  |---|---|
  | `illumination_classes.png` | the four classes, one panel per band |
  | `illumination_xmin.png` | `X_min` per cell — the continuous quantity the classes threshold |
  | `illumination_cutseq.png` | 20–40 s at seven cuts: the map losing cells as `X` is cut back |

  > The projection is **Mollweide**, chosen because the grid is equal-area and Mollweide is
  > too — so one constant marker size is correct at every latitude and a 412 km square tiles
  > the sphere uniformly. The first pass was plotted equirectangular, which stretched polar
  > cells ~10x in longitude and made the Southern Ocean look several times its true share of
  > the planet. Since the entire claim is *how much of the Earth depends on long paths*, the
  > projection was distorting the result, not merely its presentation. Coastlines are Natural
  > Earth 110m drawn over the opaque cell layer; finer detail would imply a precision a
  > 412 km cell does not have.

---

WHERE THIS STAGE STANDS — assessment, 2026-12-10 (PI asked for it explicitly)

  ─────────────────────────────────────────────────────────────────────────────────
  AGAINST THE EXIT CONDITION
  ─────────────────────────────────────────────────────────────────────────────────

  | the exit condition asks for | status |
  |---|---|
  | a written protocol | **DONE** — PART "THE PROTOCOL", implemented in `stage9_quality.py` |
  | instruments passing known-good AND known-bad | **DONE** — `selftest` **25/25**; plus GDM52 exact against the author's own sample, and the engine's own 18/18 re-verified after the fix |
  | a widened FTAN grid | **DONE**, and then widened again in velocity and restricted per path |
  | the window-length experiment | **DONE, AND IT FOUND A DEFECT INSTEAD OF AN ANSWER** (R6). 24 h is unbuildable from one day; the question collapsed rather than resolved |
  | a measured `(distance regime, n, NW)` table | **DONE** — R17, 2,260 units, on an objective validated at Spearman **+0.859** against the verified instrument (R16) |
  | a position on cross-day windows | **DONE, and it is now a fact rather than a preference** — see below |
  | a position on band-limiting | **DONE, 2026-12-20** — the *storage* band is the **FULL PASSBAND, 2.5–200 s**, and 40–80 s is a benchmark band rather than a protocol limit (PI; see the R20 amendment). Band-limiting storage would foreclose every short-period product |
  | *(not asked for, but found)* | **the phase axis yields a pick for 4.3% of the corpus** (R22), and the reference is not what limits it |
  | *(not asked for, but found)* | **the phase axis has a computable short-period limit**, `T_min = 2r·scatter/c` (R23) — and the criterion built to beat seislib's 4.3% accepted a phase-scrambled null at the same rate as the data, so it was withdrawn rather than reported |
  | *(not asked for, but found)* | **a phase statistic that is not circular** — crossing density against the Bessel count, **20/20 vs 20/20 with no overlap** (R24), and it measures detection, never branch correctness |

  **So: everything the exit condition names is now done except a position on the storage
  band.** The measurement was restarted three times — twice because an instrument was
  measuring the wrong thing, once to put the verified instrument's reading on every row — and
  the third run is the one the table is built from.

  **What the table is NOT: settled constants.** Two pairs per decile, one decile failing the
  accuracy constraint, and up to 52.6% of the objective lost when a decile's two pairs are
  forced onto one shared setting. These are per-regime recommendations from **two pairs each**.

  ─────────────────────────────────────────────────────────────────────────────────
  WHAT IS SAFE TO CARRY FORWARD
  ─────────────────────────────────────────────────────────────────────────────────

  These survived every revision and are independent of the objective-function history:

  * **GDM52 per-path, phase and group, verified exactly** against the author's distribution.
  * **The phase axis is admissible across the corpus** (150–20,075 km) once `eps` is the
    measured path spread rather than an end-member contrast.
  * **A cycle skip is a tilt**, and the tilt test has 1.7–5.0x margin at every distance.
  * **`build_windows_day` refuses an impossible window** instead of emitting a constant.
  * **Group velocity agrees with the continued global model to 3–6%** in 20–40 s. The data is
    good; it was the scoring that was broken.
  * **`dv/v ~ k(alpha)*T*U/r` with a dispersion floor**, and the three-way separation of
    DETECTION / ACCURACY / RESOLUTION that it forces.
  * **`n = 12 h`, `alpha = 5`, `NW` at 1-3x `NW_high`** — the table's own consensus, and 12 h
    is independently forced by R-31.
  * **40-80 s is the best measurement band at every distance** (R18), and the group axis is
    good to 1.3-2.4% out to 6,600 km and ~13% beyond when it is used.
  * **`T_min = 2*r*scatter/c`, the short-period end of the phase band** (R23), compiled as
    selftest check 24 against `branch_spacing` so the two cannot diverge. It explains the
    long-range phase failure as a resolution limit rather than a data-quality one.
  * **`crossing_density` as the phase-axis detection gate** (R24) — validated against a
    phase-scrambled null with **no overlap at all**, the only phase statistic here that
    survived that test, and the one to carry into Stage 10.
  * ~~**the decidability margin `D`**~~ — **WITHDRAWN in the same session it was proposed**
    (R23). The null scored *better* than the data on 19/20 pairs; `D` reads crossing density,
    not decidability.

  And one that does NOT survive, recorded here because it was nearly reported as a headline:

  * ~~**the anchor+drift criterion recovers 85% of the corpus**~~ — **WITHDRAWN** (R23). The
    same 17/20 on phase-scrambled noise. A criterion assembled from the reference and then
    scored against the reference, which is why it passed everything it was shown.

  ─────────────────────────────────────────────────────────────────────────────────
  CROSS-DAY WINDOWS — the position, and it is no longer a judgement call
  ─────────────────────────────────────────────────────────────────────────────────

  **12 h is the longest window that can be built from one day.** Not a preference: under the
  reference's own `n = hours*3600 + 1`, 24 h needs 86,401 samples and a day has 86,400.
  Anything at or beyond 24 h is a **cross-day change to the engine**, with a straddling window
  needing both days present — answerable in advance from `day_jobs.fill`, but a real
  extension, not a parameter. **Recommended: freeze 12 h for the corpus** (PI's own
  instruction, now independently forced), and treat cross-day as a separate, costed proposal
  if the long-distance regime turns out to need it.

  ─────────────────────────────────────────────────────────────────────────────────
  THE FULL-CORPUS SWEEP — costed, since the PI tilted toward it
  ─────────────────────────────────────────────────────────────────────────────────

  `alpha` nests free inside a stack (it filters a finished coherency), so the cost is the
  `(n, NW)` grid only: 3 windows x ~11 NW = **33 points**, against Stage 8's measured
  **1,485 CPU-h** for the whole corpus at one setting.

      full corpus, 33 points      **49,005 CPU-h**  = 33x one production run
        at  96 tasks x 8 threads    63.8 h wall  (2.7 days)
        at 192 tasks x 8 threads    31.9 h wall  (1.3 days)

      a SAMPLE instead
        20 pairs                      3.5 CPU-h
        100 pairs                    17.3 CPU-h
        200 pairs                    34.7 CPU-h

  **It is affordable in wall-clock and it is 33x a production run in CPU.** The question is
  not cost, it is what it buys: a full sweep gives a **per-pair** optimum, a sample gives a
  **per-regime** one. Those differ only if the optimum varies *within* a distance regime —
  which the 20-pair sample can answer directly, since each decile holds two independent pairs.
  **Recommendation: read that off the sample first.** If the two pairs in a decile prefer the
  same `(n, NW, alpha)`, a full-corpus sweep buys nothing and 34.7 CPU-h at 200 pairs settles
  it; if they disagree, the full sweep is justified and 2.7 days is a fair price.

  ─────────────────────────────────────────────────────────────────────────────────
  THE ONE THING THAT SHOULD CHANGE A DOWNSTREAM PLAN
  ─────────────────────────────────────────────────────────────────────────────────

  **The group axis is a corpus-wide product. The phase axis, as implemented, is not.**

      group   measures on essentially every pair; accuracy 1.3-2.4% to 6,600 km, ~13% beyond
      phase   yields a pick on ~4.3% of pairs; 0% beyond 6,600 km

  Nothing in `(n, NW, alpha)` fixes that — window length moves convergence by 2 percentage
  points and a per-path reference by 0.2 (R22). Any plan that treats "phase and group
  dispersion picks" as two comparable deliverables should be costed with this in front of it,
  and the identified route to a phase product at distance is a continuous Bessel fit
  (AkiEstimate) rather than a crossing walk.

  ─────────────────────────────────────────────────────────────────────────────────
  THE HONEST RISK
  ─────────────────────────────────────────────────────────────────────────────────

  Three objective functions in a row were wrong, and **none of them was caught by review** —
  they were caught by (a) comparing against an already-verified instrument, (b) a measured
  noise null, and (c) plotting the image. The protocol's own instruments are now validated
  against all three, which is why `selftest` grew from 17 to 23 checks. But the pattern is
  the stage's main lesson and it belongs in `PIPELINE_PRINCIPLES.md`:

  > **A summary statistic must be validated against something external before it is optimised.
  > Internal consistency is not evidence.** Every one of these failures was a statistic that
  > was self-consistent, monotone, and measuring the wrong thing.

  That risk is now closed for `band_snr`: Spearman **+0.859** over 2,176 units, positive in
  every distance band, and **the check is compiled into `stage9_table.py`**, which exits
  non-zero rather than printing a table from an unvalidated objective. Every rule that held on
  this project was compiled into tooling; this one now is.

  **The remaining risk is the sample, not the instruments.** Two pairs per decile is thin
  enough that a 52.6% within-regime spread in the objective cannot be distinguished from
  genuine path-to-path variation. That is exactly the question a wider sample settles cheaply
  — 200 pairs is 34.7 CPU-h — and it should be answered before any per-pair tuning is
  contemplated at 33x a production run.

---

WHAT THIS STAGE MUST NOT DO

  * Not revive the barcode scanner. The picking branch superseded it (PI, 2026-12-09).
  * Not re-open the algorithm. FastMSPEC is settled (PI, 2026-12-07, reaffirmed 2026-12-09).
  * Not re-open the station selection. Stage 0 is fixed.
  * Not launch the full Stage 8 run before PART E is met.
  * Not pick a number and defend it afterwards. The exit condition is a measurement.
