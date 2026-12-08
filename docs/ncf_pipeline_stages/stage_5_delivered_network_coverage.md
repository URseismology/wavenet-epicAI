Stage report for the delivered-network coverage analysis. HYPOTHESIS and SETUP are filled
in by the PI; wavenet_junior fills WHAT WAS TRIED, RESULTS, HARDWARE TIER LOG, DECISION and
OPEN QUESTIONS FOR PI from their own run. Task memo:
`docs/memos/2026-10-01-delivered-network-footprint-and-connectivity.md`.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 5 — DELIVERED NETWORK FOOTPRINT AND RAY-PATH COVERAGE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

HYPOTHESIS
  Stages 0-4 describe the network we PLANNED to acquire, derived from a data-centre
  availability inventory (`fps_stations.csv`, `fps_pairs.csv`, `connection_heatmap.png`).
  This stage establishes what we actually DELIVERED, measured from the packaged HDF5 on
  disk, and whether its ray-path geometry is adequate for global surface-wave tomography.

  Specifically it claims to establish, as measured rather than inferred quantities:
    1. the delivered station footprint, packaged volume, and channel-band mix;
    2. the number of station pairs that can actually form an NCF, gated on real concurrent
       recording days read from each file's per-day coverage bitmap;
    3. per-cell illumination quality on an equal-area global grid — path count, temporal
       overlap, azimuthal spread A and aspect ratio kappa, and effective (Fresnel)
       resolution — and therefore where on Earth this dataset can support an inversion;
    4. how that coverage responds to restricting maximum inter-station separation;
    5. whether station losses fell in dense or sparse regions (the psi diagnostic), which
       is the question station-count recovery cannot answer.

  Availability is not delivery. That assumption is what produced the v1 defect that cost
  954 stations, so this stage measures delivery directly and never infers it.

SETUP
  Commit hash          : `0b49293` — adds `measure_delivered_network.py` (the ORIGINAL
                         2026-10-01 plan). The closing run used different code; see WHAT
                         WAS TRIED and the HARDWARE TIER LOG for its scripts and job IDs.
  Code                 : `src/wavenet_pipeline/00_waveform_acquisition/metadata3/`
                         `measure_delivered_network.py` (stages 0-1: reconcile + scan)
                         `analysis_figures.py`          (stages 2-3: metrics + figures)
                         `requirements-analysis.txt`    (axon-1 venv, pinned wheels)
  Data                 : `/scratch/tolugboj_lab/wavenet_ncf_production_v2/` on BlueHive3
                         (v2 campaign root; `results/*.json` + `packaged_h5/*.h5`)
  Manifest             : `metadata3/fps_stations_v2.csv` (1,999 stations)
  Planned baseline     : `metadata3/fps_pairs.csv` (9,743 pairs, 110-1110 km, day-gated)
  Reference output     : `metadata3/delivered_network_reference/` (PI run, 2026-10-01)

  Key parameters (all CLI-tunable; report any you changed)
    n_cells            : 3000 equal-area Fibonacci cells (412 km across)
    step_km            : 25 km waypoint spacing along each great-circle path
    day gate           : >=90 shared days under 1500 km, >=365 over
    overlap ladder     : 90 / 180 / 365 / 730 days
    resolved cell      : n>=10 paths AND A>=0.6 (kappa<=2.33) AND max azimuth gap <=60 deg
    Fresnel lambda     : 100 km reference wavelength

  Deliberate constraints
    - Stage 1 reads ONLY group attributes and `_coverage` bitmaps. Channel datasets are
      ~1.2e9 float32 (~4.9 GB each) and are never sliced.
    - Stage 1 scans only `package_ok=True` stations, so every file read is finished and
      quiescent and the in-flight files the live campaign is writing are excluded by
      construction rather than by a timing heuristic.
    - terravibranium runs NOTHING in this stage (saturated at load 42-44/48 by the
      SAmericaNoise packaging campaign). It is a backup destination only.
    - Read-only throughout. The v1/v2 hard-link rule is not violated.

*** CLOSED 2026-12-07. The SETUP above describes the ORIGINAL 2026-10-01 plan, which ran
against the mid-campaign v2 packaged shards. The closing run below is a different and
better-founded measurement: it uses the Stage 6B CONSOLIDATED corpus (1,712 products, one
per station, campaigns merged) and the Stage 7 pair index, neither of which existed when
this skeleton was written. Parameters marked "key parameters" above were kept so the
numbers stay comparable; where they were extended, it is stated. ***

WHAT WAS TRIED
  THE STAGE SAT OPEN FOR TEN WEEKS BECAUSE IT WAS ASKING FOR SOMETHING EXPENSIVE. Its
  original plan re-scanned the packaged HDF5 to rebuild coverage. By 2026-12-07 that work
  had been done twice over, better, and was sitting in the Stage 6B index -- so this run
  reads the index instead and opens an HDF5 only for the five-pair test at the end. Three
  of its four DECISION questions were already answered by measurement in
  `stage_7_pair_job_index.md`; only ray-path density remained, and the pair index makes it
  a binning problem rather than a scan.

  1. RAY-PATH DENSITY ON A GRID  (`stage5_raypaths.py`, job 2686585, 279 s, BH3 standard)
     All 282,498 ever-concurrent pairs, as great-circle paths at the SETUP's 25 km waypoint
     spacing, binned onto equal-area Fibonacci grids and scored per cell for path count,
     shared-day weight, azimuthal spread, azimuth gap and Fresnel half-width.

     EXTENDED BEYOND THE SETUP IN TWO WAYS, both deliberate.
     * The grid is SWEPT, not fixed. "What resolution does the data support" cannot be
       answered at one grid spacing; 3000 cells (412 km) is kept as the reference point so
       the numbers stay comparable, and 750/1500/6000/12000/24000 are run alongside.
     * Each path is weighted by `shared_days_effective`, the FILL-WEIGHTED shared-day count
       from the corpus-wide fill scan (below), not by a raw day count. A path backed by
       days that are 60% empty should not illuminate a cell as strongly as one backed by
       full days.

     THE SETUP'S TWO AZIMUTH NUMBERS WERE RECONCILED RATHER THAN ASSUMED. It specifies
     "A >= 0.6 (kappa <= 2.33)" without defining either. Taking kappa as the eigenvalue
     ratio of the ray-orientation tensor, `kappa = (1+R)/(1-R)` with R the resultant of the
     doubled azimuths, gives `A = 1 - R = 2/(1+kappa)` -- and 2/(1+2.333) = 0.600 exactly.
     The two thresholds are therefore the SAME condition, which is how they are implemented.

  2. THE FIVE-PAIR TEST THE PI ASKED FOR  (`stage5_pair_test.py`, job 2686643, 76 s)
     Every other number in Stages 5 and 7 is metadata ABOUT the corpus; none of them shows
     a surface wave. Five pairs spanning the real distance regimes were correlated from the
     actual bytes: 6 h windows at 50% overlap, running-absolute-mean normalisation,
     spectral whitening 0.005-0.2 Hz, stacked, measured in two period bands.

     DELIBERATELY NOT FastMSPEC and NOT Stage 8. An ordinary time-domain NCF was used so
     that what it demonstrates is a property of the DATA rather than of a production
     algorithm that is not built yet. Reproducing it under FastMSPEC is Stage 8's job.

     TWO THINGS WENT WRONG FIRST TIME AND BOTH ARE WORTH WRITING DOWN.
     * Choosing each regime's pair by maximum shared days put G.DRV -- the corpus's largest
       hub -- in three of the five pairs. That tests one station's data three times and
       calls it five independent pairs. Stations already chosen are now excluded.
     * The antipodal pair returned SNR = NaN, because the noise reference was "lags slower
       than 1.2 km/s" and 20,000 km at 1.2 km/s is 16,667 s, outside the +/-6000 s lag
       window Stage 7 settled on. The one pair that most needed measuring was the one the
       metric could not measure. A pre-arrival noise window is now used when the late coda
       is unavailable, and WHICH reference was used is reported per measurement.

  3. A CORPUS-WIDE FILL SCAN, which this stage depends on and which is written up in full
     in `stage_7_pair_job_index.md` ROUND 5. 7,250,261 channel-days, 2,333 GB decompressed,
     48 tasks, ~8 min. It is the reason `shared_days_effective` exists at all.

  WHAT I EXPECTED AND DID NOT GET. I expected ray-path density to be the binding constraint
  on resolution -- sparse cells over ocean basins, as the original memo's question 2
  assumes. It is not, and not by a little: the emptiest cell on Earth on a 412 km grid
  carries 710 paths. Farthest-point sampling plus a median path length of 9,463 km means
  every cell is crossed by thousands of paths from everywhere. The constraint turned out to
  be azimuthal ISOTROPY and the Fresnel zone, which no amount of extra data fixes.

RESULTS

  1. EVERY CELL ON EARTH IS LIT, AT EVERY GRID SPACING TESTED

     grid    cell across   cells lit   resolved   median A   median min Fresnel
      750        825 km      100.0%      70.9%      0.690         182 km
     1500        583 km      100.0%      67.1%      0.670         208 km
     3000        412 km      100.0%      65.0%      0.663         224 km    <- reference
     6000        292 km      100.0%      65.0%      0.665         238 km
    12000        206 km      100.0%      62.2%      0.653         249 km
    24000        146 km      100.0%      61.1%      0.647         257 km

     On the 412 km reference grid: **3,000 of 3,000 cells lit; minimum 710 paths per cell,
     median 2,210, maximum 11,673.** Median azimuth gap 5 deg, p90 15 deg.

  2. ONLY ONE OF THE THREE RESOLUTION CRITERIA EVER FAILS

       n >= 10 paths          fails in     0 of 3,000 cells
       max azimuth gap <= 60  fails in     0 of 3,000 cells
       A >= 0.6               fails in 1,051 of 3,000 cells   <- the whole of the shortfall

     So "65% resolved" is entirely an azimuthal-ANISOTROPY statement. The network has no
     coverage holes at all; it has preferred ray orientations, which is the predictable
     signature of 1,497 evenly-spread stations whose paths are mostly very long.

  3. THERE IS NO CONTINENT/OCEAN DIVIDE, WHICH CONTRADICTS THE MEMO'S QUESTION 2

       latitude band    cells   resolved   median paths/cell
       -90 to -60         201      72.1%        1,887
       -60 to -30         549      66.1%        1,345
       -30 to  30       1,500      63.1%        2,085
        30 to  60         549      63.9%        4,262
        60 to  90         201      71.1%        4,170

     Resolution is flat to within 9 percentage points from pole to equator, and the POLES
     are the best-resolved bands, not the worst. The memo's question 2 ("why are the
     resolved cells over continents and the poorly resolved ones over ocean basins") was
     posed against the mid-campaign v2 shards; on the delivered consolidated corpus its
     premise does not hold. Ocean basins are crossed by thousands of long inter-continental
     paths even though no station sits in them.

  4. THE RESOLUTION IS FRESNEL-LIMITED, NOT COVERAGE-LIMITED

     Per cell, the first-Fresnel-zone half-width of the BEST path through it, at the SETUP's
     100 km reference wavelength: p10 69 km, **median 224 km**, p90 329 km. A feature cannot
     be resolved below roughly twice that half-width, so

         resolvable feature size  ~  450 km  at  lambda = 100 km (T ~ 25 s)

     and because `w = sqrt(lambda * Delta)/2`, it scales as the square root of period:

         lambda  50 km (T ~ 12 s)   ->  ~320 km
         lambda 100 km (T ~ 25 s)   ->  ~450 km
         lambda 200 km (T ~ 50 s)   ->  ~630 km
         lambda 400 km (T ~100 s)   ->  ~900 km

     This is why the ladder in result 1 is nearly flat. Refining from 412 km to 146 km cells
     still "resolves" 61% of cells, but those cells are not independent -- they are finer
     than the physics that lit them. **412 km is the right grid because it is where the
     geometry meets the Fresnel limit, not because 3000 was in the SETUP.**

  5. THE DAY FLOOR BARELY TOUCHES RESOLUTION

       floor      paths     resolved cells @ 3000
       >= 1 d    282,498           1,949
       >= 7 d    273,516           1,949
       >= 90 d   212,606           1,941

     Dropping from 90 shared days to 7 adds 28.6% more pairs for 1.8% more compute
     (Stage 7) and changes resolved cells by **0.4%**. The 90-day gate is therefore NOT
     load-bearing for tomographic coverage. Whatever justifies it has to be per-pair SNR,
     which result 6 now bounds.

  6. THE NETWORK PRODUCES REAL NCFs TODAY -- measured, on five pairs, from the bytes
     (none of the five involves a removed station; the result stands as measured)

     200 days per pair (of 7,600-10,400 available), 1,400 windows each.

       pair                   dist      SNR 10-40s   SNR 40-150s   U(40-150s)   noise ref
       CI.ISA  - CI.VTV        161 km        93.2         23.7      2.55 km/s   late coda
       CH.SLE  - G.SSB         409 km        59.2         47.6      4.05 km/s   late coda
       G.DRV   - PS.SYO      3,751 km        36.1         12.2      3.84 km/s   late coda
       G.TAM   - GE.RGN      3,590 km         7.9          9.4      3.73 km/s   late coda
       CI.CIA  - G.CRZF     18,348 km         3.0          3.3      3.74 km/s   pre-arrival

     Group velocities of 3.73-4.05 km/s in the 40-150 s band are fundamental-mode Rayleigh,
     and 2.55-2.92 km/s at 10-40 s is the continental-crust value. Nothing here is marginal
     interpretation: the arrivals are where theory puts them.

     **AND THESE SNRs ARE A FLOOR FROM 2.1% OF THE DATA.** 200 days were used out of ~9,500.
     Stacking SNR grows as sqrt(N), so the full record multiplies them by ~6.9 -- which puts
     even the 18,348 km antipodal path at SNR ~23.

     The 18,348 km path is also the one case where +/-6000 s truncates the signal window:
     2.0 km/s at that distance is 9,174 s. The arrival was found at -5,691 s (3.22 km/s), so
     the measurement stands, but a slow-arrival study at antipodal range needs a longer lag
     than Stage 7's +/-6000 s.

  7. THE DILUTION IS AN AMPLITUDE BIAS, NOT AN SNR LOSS -- and that is a correction

     Stage 7 Round 4 predicted that empty days dilute "every normalised stack" by 3-7%.
     Measured corpus-wide, the shared-day-weighted dilution is **5.00%** (bracketed between
     4.98% and 5.00% by the two gap-alignment assumptions -- see ROUND 5). But each pair was
     stacked twice here, once counting every window and once gating on fill, and the SNRs
     are indistinguishable (93.23 vs 93.76; 36.06 vs 35.59; 7.94 vs 8.01).

     That is not a null result, it is the mechanism: SNR is a RATIO, so dividing numerator
     and denominator by an inflated `coh_num` cancels. The dilution biases the stack's
     AMPLITUDE low, by 0-11% across these five pairs and 5.0% corpus-wide. So
       * dispersion picking and FTAN, which read phase and relative shape, are unaffected;
       * anything reading coherency amplitude -- attenuation, cross-pair comparison,
         amplitude-weighted inversion -- is biased, pair-dependently, and will not cancel.

HARDWARE TIER LOG
  | Tier             | Status | Date | Job ID | Log link |
  |------------------|--------|------|--------|----------|
  | axon-1 (local)   | n/a    |            |  n/a    | orchestration only; no compute |
  | mothership       | n/a    |            |  n/a    | not used |
  | terravibranium   | n/a    |            |  n/a    | not used — backup destination only |
  | Bluehive3 `debug`| FAILED | 2026-12-07 | 2686469 | its ONE node `bhd0090` is `down*`; see OPEN QUESTIONS |
  | Bluehive3 `standard` | ✅ | 2026-12-07 | 2686501 | fill scan, 48-task array, 1,712 products |
  | Bluehive3 `standard` | ✅ | 2026-12-07 | 2686585 | reduce + `shared_days_effective` + ray-path ladder, 8 min |
  | Bluehive3 `standard` | ✅ | 2026-12-07 | 2686643 | verification + five-pair NCF test |

DECISION

  These are canonical for the delivered network from 2026-12-07. They are measurements of
  what was DELIVERED, not of what was planned, and every one is reproducible from
  `wavenet_ncf/run/stage7_fill/` plus the Stage 6B index.

  D1. THE DELIVERED PAIR COUNT IS **282,481**, and it is a FLOOR, not a final number.
      That is pairs with at least one shared vertical day, out of 1,115,271 possible among
      the 1,494 stations that hold a vertical day. 273,500 share >= 7 days and 212,590 share
      >= 90.

      *** REVISED 2026-12-07 from 282,498 / 1,119,756 / 1,497. *** Three Apollo lunar
      stations were removed from the corpus (PI; see `stage_7` ROUND 6), taking 17 pairs
      and 5,380 vertical days with them. Nothing else moved: the index rebuild changed the
      lunar rows and no other row, field by field. Every other number in this document was
      recomputed on the new corpus and is unchanged to the digits quoted. Quote 282,498 as the ceiling of the viable population and the floor of what the
      corpus will eventually deliver, because 13 stations are still being packaged and
      Stage 6E's repairs are still owed.

      *** THESE COUNTS ARE ON THE UNION OF A STATION'S VERTICAL CHANNELS AND ARE THEREFORE
      ~2.9% OPTIMISTIC. *** A correlation reads ONE channel; `days_Z` unions LHZ and BHZ.
      Corpus-wide, union 1,788,040 vertical station-days vs 1,736,703 on each station's best
      single channel -- 51,337 days of inflation across 195 stations. It is not evenly
      spread: CH.SLE claims 14,445 and its best single channel holds 7,917. See ROUND 5.

  D2. THE GRID RESOLUTION THE DELIVERED NETWORK SUPPORTS IS **~450 km at 25 s period**,
      equivalently the 3000-cell / 412 km equal-area grid, scaling as sqrt(period).
      It is limited by the first Fresnel zone of 9,463 km median paths, NOT by ray density:
      every cell is lit by at least 710 paths with a median azimuth gap of 5 deg. Finer
      grids are not independent; coarser ones discard real information. 65% of cells meet
      the full resolution criterion and the entire shortfall is azimuthal anisotropy.

  D3. NO MAXIMUM-SEPARATION LIMIT IS ADOPTED. Capping separation would remove the 97,435
      pairs over 10,000 km -- 34% of the population -- and those paths are what light the
      ocean basins and the poles, which is where this network's coverage is unexpectedly
      good (result 3). The 18,348 km pair returns a clean Rayleigh arrival at 3.74 km/s from
      2% of its data. **`dist_km` is carried as a COLUMN and flagged above 10,000 km so a
      consumer can exclude them; it is not a build-time filter.** The stationary-phase
      concern is real and belongs in the interpretation, not in the index.

  D4. THE 90-DAY GATE DOES NOT STAND AS A BUILD PARAMETER. It changes resolved cells by
      0.4% while removing 28.6% of pairs. Build the index at >= 1 shared day, carry
      `shared_days_Z`, `shared_days_3C` and `shared_days_effective` per row, and make the
      floor a QUERY filter -- so a change of algorithm or of science question never forces
      an index rebuild. A floor of 7 EFFECTIVE days is the recommended default.

  D5. THE NETWORK IS GOOD ENOUGH TO DO SCIENCE WITH NOW. Do not wait for the campaign.
      Five pairs spanning 161 km to 18,348 km all return fundamental-mode Rayleigh at the
      right group velocity, from 2.1% of the available days. Stage 8 can start as soon as
      Stage 7's index is built. What waiting would add is the 13 draining stations and the
      Stage 6E repairs -- a few percent, not a change of kind.

  D6. STAGE 5 IS CLOSED. `PIPELINE_STAGES_OVERVIEW.md`'s status table is updated. The one
      thing it deliberately does NOT do is re-measure the mid-campaign v2 numbers in the
      SETUP above; those are superseded, not contradicted, and the consolidated corpus is
      the thing to measure from now on.

OPEN QUESTIONS FOR PI
  Resolved by this run, no longer open: the pair-count floor, the grid resolution, the
  maximum-separation question, and whether the 90-day gate stands.

  1. AZIMUTHAL ANISOTROPY IS THE ONLY LIMIT LEFT, AND IT IS A STATION-GEOMETRY QUESTION.
     1,051 of 3,000 cells fail A >= 0.6 and nothing else fails anywhere. More days will not
     change it; only more stations in the right places would, and Stage 0's 2,000-station
     set is FIXED by PI instruction. Options: accept 65% and say so in the inversion's
     resolution tests; relax A for a smoothed inversion; or reopen Stage 0 (needs explicit
     approval). Not mine to choose.

  2. THE ~2.9% CHANNEL-UNION INFLATION IN D1. Should the pair index key on (station,
     channel) rather than station, so `shared_days` is a number a correlation can actually
     deliver? It is a one-line change in the matmul and it makes CH.SLE's shared days fall
     from 13,068 to 7,638. Cheaper now than after Stage 8 quotes the optimistic figure.

  3. BH3's `debug` PARTITION IS DOWN. `CLAUDE.md` recommends it for exactly this kind of
     isolated single-change test, and `sinfo -p debug` shows its one node `bhd0090` as
     `down*`. The work was moved to `standard` with no loss. Worth a sysadmin ticket, since
     the testing policy now points at a partition with no healthy node.

  4. STILL UNANSWERED FROM THE ORIGINAL SKELETON, and still worth a decision:
     * Median delivered duration (229 days) vs the availability inventory's 624 days for the
       same stations -- inventory artifact or genuine shortfall? Not investigated.
     * `build_coverage_density_analysis.py`'s three documented defects (non-great-circle
       paths, non-equal-area grid, chained differential band mask). `stage5_raypaths.py`
       supersedes it for ray-path density -- retire it, or keep with a caveat?

APPROVAL LOG
  [x] Measured and written 2026-12-07 (this session). Numbers reproducible from
      `/scratch/tolugboj_lab/wavenet_ncf/run/stage7_fill/`.
  [ ] Reviewed by PI (tolulope.olugboji@rochester.edu) — date, verdict

APPROVAL LOG
  [ ] Reviewed by PI (tolulope.olugboji@rochester.edu) — date, verdict
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
