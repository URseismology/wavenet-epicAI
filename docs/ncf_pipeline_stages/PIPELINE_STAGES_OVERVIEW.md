# NCF acquisition pipeline — all stages, one page

Written 2026-12-07. This is the map: what each stage established, whether it is actually
finished, and where its live truth lives. It exists because the per-stage docs were written
as they happened and several have not been touched since September, while the production
campaign carried on for three more months. **Read this first to find out which document to
trust, then go there.**

Scope: the EarthScope ambient-noise waveform pipeline
(`src/wavenet_pipeline/00_waveform_acquisition/`). Independent of
`docs/ml_pipeline_stages/` (the CPS-synthetic FTAN/U-Net work), which shares no data with
it.

**New to these documents?** [`GLOSSARY.md`](GLOSSARY.md) defines the ~40 terms they assume —
shard, product, day grid, fill, pair-day, union vs channel-keyed, day-major, chunk,
`coh_num`, hoisting, amplitude bias, the determinism bar, and the A–D / T1–T5 clauses.

---

## Status at a glance

| # | Stage | Status | Where the truth is |
|---|---|---|---|
| 0 | Station & pair pre-analysis (spatial) | **CLOSED, canonical** | `stage_0_station_pair_preanalysis.md` |
| 1 | Data availability, size & cost | **CLOSED** | `stage_1_data_availability_cost_analysis.md` |
| 2 | Download strategy & execution | **RAN AT SCALE; doc stale** | `CAMPAIGN_ISSUES.md`, not the stage doc |
| 3 | Preprocessing | **RAN AT SCALE; doc stale, decision never recorded** | `production/orchestrator.py` |
| 4 | Packaging | **RAN AT SCALE; doc stale, decision never recorded** | `hdf5_schema.md`, `CAMPAIGN_ISSUES.md` |
| 5 | Delivered network coverage | **CLOSED 2026-12-07** — DECISION filled, D1–D6; awaiting PI review only | `stage_5_delivered_network_coverage.md` |
| 6 | Consolidation & archive | **6A ✓ 6B ✓ 6C ✓ 6D ✓ · 6E pending** | `STAGE6_HANDOFF.md` |
| 7 | Pair job index & correlation scheduling | **BUILT 2026-12-08** (Stage 7 schema 3) — both tables exist, rebuild to identical file hashes, reconcile against the corpus. Questions 6 and 8 CLOSED | `stage_7_pair_job_index.md` ROUNDS 7–9 |
| 8 | NCF production run (FastMSPEC) | **ENGINE BUILT AND VERIFIED 2026-12-09** — 18-check selftest PASS, transform **bitwise** vs the shipped library, 5/5 Stage 5 pairs. Full run NOT started (needs PI). Cost **1,485 CPU-h**, not 7,500 | `stage_8_ncf_production.md` RESULTS 6–13 |
| 9 | Correlation-quality protocol, then (n, NW, alpha) | **PROTOCOL AND INSTRUMENTS DONE AND VERIFIED 2026-12-10** (selftest **23/23**); **the measurement is NOT** — swept twice, voided twice. Found **R-31**, a defect in the Stage 8 engine: a 24 h window is one sample longer than a day and silently became a CONSTANT | `stage_9_window_bandwidth.md` |
| 10 | The pipeline as a package | **NOT STARTED** | — |
| 11 | Full production run (the sweep) | **LAUNCHED 2026-12-21** — three FastMSPEC NW arms (3.5 / 11.0 / 40.0), n = 43,201, full corpus. BH3 `standard`, jobs 2899608/9/10, `--array=0-23`. Cost **3,589 task-h = 28,712 core-h**, wall **≈56 h at 72 concurrent tasks** — NOT the 5.8 h the entry block said, which divided by the parallelism twice | `stage_11_production_run.md` |
| 12 | Dispersion products from stored coherence | **12A DONE 2026-12-21** — AkiEstimate builds on legacy BH and reproduces a known-good ADAMA pair to **4.09e-14**; measured per-pair cost **~19x below** the figure the ~282,000 CPU-h budget assumed. Rest not started | `stage_12_dispersion_products.md` |
| 13 | Network augmentation — which NEW stations to download | **SCOPED 2026-12-21, not started.** Measured first: the thin left tail of the pair-distance histogram is the SINE LAW, not a defect, and the dark cells are **pair**-starved, not station-starved — 2,400 of 2,425 dark cells at 10–20 s already have a station within 2,000 km. **Scope fixed by PI the same day: continental candidates only, concurrency with the existing corpus as a pre-filter, fetch nothing that does not improve coverage, oceans out by design.** Primary target is the **503 continental dark cells at 10-20 s**. Revisits the locked station selection, so it needs explicit PI approval | `stage_13_network_augmentation.md` |

A **stage-by-stage progress report** (PDF, Stages 0–12, 19 pages) is built from
`report/` and delivered to repovibranium at
`Drive/1.UofR_Seismology/3_Projects/Prj13_GlobalTomography/wavenet_ncf_pipeline/`.
It is a dated snapshot, not a live mirror — rebuild and re-copy to refresh.

`PROGRESS.md`'s checklist table has not been updated since 2026-09-29 and stops at Stage 5.
It still shows Stages 2–4 as "in progress" and Stage 5 as "Cross-Correlation — not started".
It does not know Stage 6 exists. **Do not use it to judge status**; use this file.

---

## Two structural problems, both worth fixing before adding anything

> [!NOTE]
> **The grep below is now out of date, and that is the point of this stage.** As of
> 2026-12-09 `production/stage8_engine.py` exists and **this pipeline has computed a
> cross-correlation**: all five Stage 5 pairs return fundamental-mode Rayleigh through it,
> at SNR 3–17× the whitened time-domain NCF Stage 5 used. The paragraph is kept as written
> because it is what was true until that day, and because the gap it names is the one the
> engine closes.

### 1. The number 5 is used twice, and the real Stage 5 was never built

`PROGRESS.md` defines Stage 5 as **"Cross-Correlation (NCF computation)"**. No document by
that name was ever written. Instead `stage_5_delivered_network_coverage.md` was created on
2026-10-01 for a different question — *what network did we actually deliver, and is its
ray-path geometry adequate for tomography* — and took the slot.

The consequence is not cosmetic. **This pipeline has never computed a cross-correlation.**
A grep for correlation code across the whole acquisition tree returns nothing:

```
grep -rliE "cross_correl|crosscorrel|xcorr|def .*ncf" \
    src/wavenet_pipeline/00_waveform_acquisition/      ->  no matches
```

Everything built so far — 2,000-station selection, download, preprocessing, packaging,
consolidation, archive — produces **preprocessed single-station waveforms on a shared day
grid**. That is the *input* to an NCF, not an NCF. The pipeline is named for a product it
does not yet make.

This was never hidden; Stage 4's own scope note (PI, 2026-09-23) says the intermediate file
holds "only preprocessed, pre-correlation waveforms". It simply got lost when the slot was
reused.

### 2. Stages 2–4's docs describe a prototype that was superseded within days

Those three docs describe `rover_download/pipeline_test.py` at small scale, and their
decision fields still read "not yet made" / "needs a larger test". Meanwhile
`production/` (master / orchestrator / logger / inspector) ran the real campaign to
~2,786 shards across three campaigns, and settled every one of those open questions in
practice — gzip with one-day chunks, one HDF5 per station, response removal, admission on
units. **The decisions were made by the code and never written down.**

That is why defect history lives in `CAMPAIGN_ISSUES.md` (R-1 … R-30) rather than in the
stage docs: the stage docs stopped tracking reality in September. (R-1 … R-31 as of 2026-12-10.)

---

## What each stage established

**Stage 0 — station & pair pre-analysis.** Farthest-point sampling reduces EarthScope's
~50,000 stations to **2,000** with even global coverage instead of clustering bias.
`metadata3/fps_stations.csv`. **The selection is FIXED by PI instruction** — later stages
may relax pair distance/duration, never the station set.

**Stage 1 — availability, size, cost.** Compared AWS zero-egress against plain-FDSN/ROVER
on real measurements. **Outcome: ROVER retired** (its `retrieve`/`list-retrieve` depend on
the withdrawn `fdsnws-availability` service); **obspy `MassDownloader` chosen**; **BlueHive
prioritized** over AWS as the execution environment. AWS remains documented as a real
alternative, not a planned one.

**Stage 2 — download.** Executed at scale by `production/orchestrator.py`, one SLURM array
task per station, idempotent on `package_ok`. The binding constraint is the provider, not
us: **EarthScope allows 5 concurrent connections**, and obspy opens 3 per task by default,
so array width × 3 is what the provider sees (`PROVIDER_LIMITS.md`). Violating it produced
503/429 storms and a download that returned 0.70× of a copy we already held.

**Stage 3 — preprocessing.** Detrend, anti-alias lowpass, long-period highpass, decimate,
and instrument-response removal. Fast enough never to be the bottleneck (~0.03 s/station-day
against ~1 s/station-day for download). Its stage doc's "no response removal yet"
simplification no longer describes production.

**Stage 4 — packaging.** One HDF5 shard per station, written directly from numpy with no
SAC round-trip, gzip-compressed with 86,400-sample (one-day) chunks, on a **day grid
anchored at 1970-01-01**. That absolute anchor is the single most consequential design
choice in the pipeline: a late-arriving day is an O(1) insert at a fixed index, never a
reflow, which is what makes consolidation and incremental archiving possible at all.

**Stage 5 (as built) — delivered network coverage. CLOSED 2026-12-07.** Measures what was
actually delivered from the consolidated corpus rather than what was planned, and whether
ray-path geometry supports global surface-wave tomography. Its DECISION field is filled:

- **D1** delivered pair floor **282,498** (282,481 after the lunar removal). The "~2.9%
  optimistic, because shared-day counts union a station's vertical channels" caveat once
  attached here is **WITHDRAWN** — those channels are the same 1 Hz stream and the union is
  correct. Stage 7 ROUND 9.
- **D2** the network supports **~450 km resolution at 25 s period**, scaling as
  sqrt(period). Every one of 3,000 cells on a 412 km grid is lit by ≥710 paths with a
  median 5° azimuth gap; the limit is the Fresnel zone of 9,463 km median paths, and the
  only failing criterion anywhere is azimuthal anisotropy (1,051 of 3,000 cells).
- **D3** no maximum-separation cap; `dist_km` is a column and a flag.
- **D4** the 90-day gate does not stand as a build parameter — it moves resolved cells by
  0.4% while removing 28.6% of pairs. Build at ≥1 day, filter by query.
- **D5** the network is good enough to do science with now: five pairs from 161 km to
  18,348 km all return fundamental-mode Rayleigh at the right group velocity from 2.1% of
  the available days.

**Stage 5 no longer gates Stage 8.** What remains is PI review and one geometry question
(azimuthal anisotropy) that only a change to Stage 0's fixed station set could address.

**Stage 6 — consolidation & archive.** Merge the three campaigns into one shard per station,
index it, ship it, retire the old archive.
- **6A ✓** consolidation tail closed — 1,712 products, 0 failures, every exclusion carries a reason.
- **6B ✓** master index — `stations.parquet` + `station_days.parquet`, proven by rebuilding it twice from the same shards to identical digests.
- **6C ⟳** shipped 2.1 TB to atos; per-file verification at rest in progress. Archive is **incremental**: the index ships with the shards and is the baseline for later syncs.
- **6D ✓** the stale 2026-09-30 archive is **retired, not deleted** (PI, 2026-12-07). It
  finally has the `MANIFEST.md` its README promised in September — 1,013 rows with sha256
  computed on atos — and a dated `RETIRED.md`. 990 of its shards are superseded; **23 are
  the only copy** (3 of those have no raw and no scratch source anywhere), which is why it
  is kept.
- **6E** deferred repairs (R-19 units, R-22 location collisions, no-vertical recovery, D-6 zero-byte downloads).

---

## The corpus, as it stands — **updated 2026-12-07, index schema 2**

| | |
|---|---|
| consolidated products **in the corpus** | **1,709** stations |
| consolidated products **on disk / in the atos archive** | 1,712, 2.05 TiB |
| channel-days | **7,231,163** |
| station-days, 3-component (`days_3c`) | **1,720,710** ← quote this |
| station-days, vertical (`days_Z`) | **1,782,660** |
| stations with a vertical day (the pair population) | **1,494** |
| stations with no vertical day | 215 |
| R-22 location collisions | 210 |
| retired (will not be retried) | 218 |
| **retired as NOT ON EARTH** | **3** (Apollo 12/14/16), 5,380 days, 5.99 GB |

**The difference between 1,709 and 1,712 is the Moon.** Three Apollo ALSEP lunar
seismometers were held as products until 2026-12-07; they are now `status =
retired_not_earth`, excluded from every total above, and **not deleted** — the bytes are
still on disk and still in the atos archive (PI, 2026-12-07). `present_in_corpus` stays
true for them because it is a statement about the filesystem; the exclusion is carried by
`not_earth`. See `stage_7_pair_job_index.md` ROUND 6 and `not_earth.py`.

The previous figures (1,712 / 7,250,261 / 1,725,724 / 1,788,040) were correct for the
corpus as then defined and differ only by those three stations.

Do **not** quote the older figures 2,330,075 / 2,762,232 / 346. Those summed one row per
*(campaign, station)* and counted the 1,074 two-campaign stations twice — overstating the
three-component total by ~35%.

---

## Adding a new stage

The convention is one `stage_N_<topic>.md` per stage, with HYPOTHESIS / SETUP / WHAT WAS
TRIED / RESULTS / DECISION / OPEN QUESTIONS FOR PI, plus a row in `PROGRESS.md`. A stage
ends at a **verifiable condition**, not at a feeling of doneness.

**RESOLVED 2026-12-07 (PI).** Two documents cannot both be Stage 5. The resolution keeps
every number that anything already cites:

- `stage_5_delivered_network_coverage.md` **stays Stage 5**. It exists and has results.
- Cross-correlation work takes **new numbers, 7 and 8**, rather than reviving a contested 5.
- `PROGRESS.md`'s phantom "Stage 5 — Cross-Correlation (not started)" row is wrong and
  should point at 7/8 instead.

**Numbers are append-only here, for the same reason the pipeline rules are: things cite
them.** Renumbering an existing stage would break every citation to buy nothing.

### STAGE 5 IS CLOSED — 2026-12-07

Its DECISION field asked four questions. Stage 7's research answered three; the fourth was
measured on 2026-12-07 and the DECISION is now filled.

| Stage 5's question | answer |
|---|---|
| delivered pair count as a floor | **282,498** pairs ever concurrent; 273,516 ≥7 d; 212,606 ≥90 d — and ~2.9% optimistic (channel union) |
| whether the 90-day gate stands | **it does not** — a 7-day floor costs +1.8% compute for +28.6% pairs and moves resolved cells by 0.4% |
| whether a maximum-separation limit is needed | **no** — long paths are what light the oceans and poles; an 18,348 km pair returns clean Rayleigh |
| what grid resolution the data supports | **~450 km at 25 s period**, scaling as sqrt(period); Fresnel-limited, not coverage-limited |

**Stage 5 no longer gates Stage 8.** Neither does Stage 7 as of 2026-12-08: the three PI
answers (windows per day, minimum fill, pre-patch clocks) came in on 2026-12-07 and the
index was built the next day. Nothing now stands between the corpus and the correlation run.

### The two new stages

- **Stage 7 — pair job index and correlation scheduling. BUILT 2026-12-08.** Research ran
  through ROUND 6 (`stage_7_pair_job_index.md`); ROUND 7 is the build. Algorithm FastMSPEC,
  iteration day-major, ranking by time-to-completeness only.

  | | |
  |---|---|
  | `pairs.parquet` | 282,481 rows, 40 columns (Stage 7 schema 3) — one row per pair with ≥1 shared vertical day |
  | `day_jobs.parquet` | 1,782,295 rows, 11 columns — one row per (day, station), naming the **channel** to open; **this is the scheduler's work list** |
  | where | `/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current/` |
  | cost | **20.1 s**, 4 cores / 64 GB, BH3 `standard`, no HDF5 file opened |

  Built at **≥1 shared day with every floor a query filter**, so no later change of
  algorithm or threshold forces a rebuild. Same contract as the 6B index: a function of the
  products, **authoritative for nothing**, rebuild rather than patch. Two independent builds
  produce identical *file* sha256, not merely identical content digests, and the four
  corpus figures (1,709 / 1,494 / 282,481 / 1,782,660) are recovered from the tables.
  The check that is real evidence: pair-days counted day-major (a grid walk) and
  pair-major (a matrix product) both give **151,456,025**.

  Three things the build found that the research had not: the research fill table could not
  distinguish "never scanned" from "scanned and empty" (they are all 4,331 genuinely empty);
  Round 2A's "52.2% of pairs finished by one task" was measured on an equal-**day**
  partition whose load spread is **323%**, and the equal-**pair-day** partition it
  recommended in the same paragraph trades contiguity for balance; and FastMSPEC's hoisted
  per-station multitaper transform is **bitwise identical** to the inline one, 34x faster
  at only six stations.

  **ROUND 8, same day — three PI decisions, Q6 and Q8 now CLOSED:**

  | decision | result |
  |---|---|
  | "make manifest and corpus agree" | locked manifest **1,999 → 1,994**; all five Apollo rows removed in the Mars deletion's own changes schema. Found a live hole: `master.py init` defaulted to the raw 2,000-row FPS file and would have re-deployed **Mars**. Now defaults to the amended manifest *and* fails closed on any off-world station. |
  | "make schema consistent and recent" | atos archive index rebuilt and committed, release **`20261208_v2`**, **schema 3**. `plan` shipped 0 shards — the amendment changed no product bytes. Verified at rest by sha256 computed on atos. |
  | "go for cheaper index" | tried per-pair channel keying — **and ROUND 9 withdrew it the same day**, see below. |

  Two things the work itself turned up. Removing the manifest rows removed the only
  coordinates for XA.S11/S15 and silently un-flagged them — fixed with a station-code
  fallback and `not_earth_source` (index schema 3). And the first channel-keyed build
  **failed its own determinism check**: a float32 `Fc @ Fc.T` over non-integer fills is not
  reproducible across BLAS thread counts; replaced by an explicit float64 reduction.

  **ROUND 9 — the channel keying was wrong and was reverted (PI correction, same day).**
  *"lhz and bhz are the same since they've been resampled to the same frequency."* They
  are: Stage 3 brings every channel to 1 Hz, and `orchestrator.select_lowest_rate_band`
  has kept **one band per day** since 2026-09-30 (R-20). So a station's vertical channels
  are not alternatives — they are interchangeable sources for one stream that partly
  *partition* its days. Measured: 52.8% of a multi-channel station's days are held by
  exactly one channel, and **51,102 station-days are held only by a non-dominant channel**,
  every one of which the keying discarded. Where both channels hold a day they agree —
  median correlation **0.98** in the 20–100 s band, lag exactly zero on **91%** of
  day-pairs.

  Reverted exactly: `pairs.parquet` hashes back to its pre-keying bytes. The channel moved
  to **`day_jobs.channel`**, per (day, station), which is where it belongs — 26.1% of job
  rows have a choice of channel and the same station can legitimately be read on LHZ one
  day and BHZ the next, which a per-pair choice cannot express.

  > The lesson is not "read more carefully". Round 8 measured precisely, asserted its
  > invariants correctly and verified its determinism — and was wrong, because the quantity
  > it computed was not the one the pipeline needed. **A derived table cannot be validated
  > against itself.** Before keying an index on a field, read the code that wrote it.

  Still open: `shared_days_3C` — union-keyed, and now known to be correctly so.
- **Stage 8 — NCF production run. ENGINE BUILT AND VERIFIED 2026-12-09.**
  `production/stage8_engine.py` (`selftest` / `run` / `merge` / `verify` / `ncf`), with all
  six `stage8_requirements` implemented as checks rather than comments.

  | | |
  |---|---|
  | selftest | **PASS, 18 checks** — the hoisted, grid-parameterised transform is **bitwise identical** to the shipped `compute_crosscorr_mtc_fastmspec`; a 1e-9 shape perturbation is rejected |
  | STEP 1 exit test | **5/5** Stage 5 pairs return fundamental-mode Rayleigh, SNR 3–17× Stage 5's |
  | measured cost | **0.0332 s/pair-day** → **1,485 CPU-h** for the corpus, **5.1×** under the 7,518 CPU-h costing |
  | the lever | **padding, not the window length.** Result 3b's "padding is not available" was wrong — it moved `l` while pinning `m = n`, and `m` is the free variable |

  Four things it corrected in documents that asserted them: `pair_id` is **not** a dense stack
  address (1,115,271 triu slots vs 282,481 rows — 96.4 GB against 24.4 GB); `NW = 22.21` is
  one example pair's swept value from another study, not ADAMA's production `wband = 0.001`;
  ADAMA's Python-vs-MATLAB spread is the port's *intentional* complex-floor divergence, not a
  noise floor; and the off-rate day offset is `d*86400` for every station after all, so
  `needs_resample` is about the slot's content, not its position.

- **Stage 9 — a quality protocol, then (n, NW). CLOSED 2026-12-21. It no longer gates the
  full run** — the PI approved commencing Stage 11 directly (2026-12-21), and the phase axis
  is handed to **Stage 12's method** rather than left open here. Two amendments made on close:
  R20's band (a benchmark band, not a protocol limit) and R25 (long distance is an
  interpretation scope, not a measurement filter).

  **One stack, two readings.** The engine produces one coherency `gamma(f)` per pair, and the
  two quality axes are two different physical quantities pulled out of the same array:

  | | | |
  |---|---|---|
  | **frequency** | `Re gamma(f) ~ J_0(2πfr/c(f))`, zero crossings matched to `J_0` zeros | **PHASE** velocity `c(f)` |
  | **time** | `ifft(gamma)` → EGF → band-pass → envelope peak at lag `r/U` | **GROUP** velocity `U(T)` |

  They are derivative-coupled, `U(T) = c(T)/[1 + (T/c)·dc/dT]`, so `U < c` under normal
  dispersion and group velocity is the noisier, more sensitive one. **They fail differently** —
  phase by discrete cycle-skipping, FTAN by the ridge continuously breaking up — which is why
  both are carried, and their mutual consistency is a quality signal that needs **no reference
  curve**.

  **The coherence barcode is ABANDONED** (PI, 2026-12-09). The phase-dispersion picking branch
  superseded the scanner, and that branch's own design document says so. What Stage 9 builds on
  is what that branch *found* — `round2_hypothesis_evaluation.tex`, which lives on BH3 and not
  in the repo:

  - **No interior optimum in bandwidth.** Wider was monotonically better out to 1.5× the
    resolution ceiling, on convergence *and* both quality scalars. Sweep **above** `NW_high`.
  - **A real existence cliff at distance**: their farthest quartile, 780–1,538 km, returned
    **zero** converged units from 75 attempts. **Our median path is 9,509 km** — the whole
    corpus sits an order of magnitude beyond where every multitaper technique they tested
    returned nothing. That is this stage's central risk.
  - **`NW_high` is exactly a sample count**: `n_bins = 2·NW_high` independent DFT bins per
    zero-crossing interval. A first-principles floor, prior to any variance argument.
  - **The picker's `bad_quality_fraction` is contaminated by the reference curve** — two of its
    three criteria use `c_ref(f)/(2r)`. Same 376 crossings, same picker, reference offset by
    1.5 km/s: flags went 119 → 210.
  - **"Did not converge" ≠ "bad correlation."** Over the full band their failing quartile had a
    strong multi-lobed envelope; the picker's cropped view misled. Two mechanistic explanations
    were tested and both came back negative.
  - **The window-length fix was tested once, negative, and confounded**: splicing collapsed
    `coh_num` 1,605 → 107. **At 24 h windows we would still have 9,364 traces — 5.8× their
    uncollapsed baseline** — so the experiment they could not afford is affordable here.

  And bandwidth depends on **period as well as distance**: `c_min` is taken over the *analysis
  band*, while the far-field condition `r ≳ 2λ` decides which band a path carries at all. At
  127 km even 20 s is outside the far field; at 9,509 km the band holds ~214 Bessel crossings
  against ~3 at 127 km. **The two axes do not peak at the same place.**

  **WHAT THE PROTOCOL FOUND, 2026-12-09 → 10.** `production/stage9_quality.py`, on
  `stage9_reference.py`, `stage9_gdm52.py` and `stage9_ftan.py`. `selftest`: **PASS, 25
  checks**. Three findings survived every revision, and the stage corrected itself three times
  getting to them.

  - **The reference is GDM52, per path, giving BOTH phase and group.** `stage9_gdm52.py`
    drives Ekström's own distributed FORTRAN (`GDM52_dispersion`, "dispersion for a path"),
    which integrates along the great circle, 250–25 s, with azimuthal anisotropy. Known-good
    is the author's own sample output: **max |dc| = max |dU| = 0.000e+00** over 100 rows.
  - **The phase axis is admissible across the corpus** — 150–20,075 km. An earlier version of
    this section said 27.14%, from using the continental-vs-oceanic 1-D **end-member
    contrast** (3.5%) as if it were a path uncertainty. The measured GDM52 path-to-path spread
    is **0.37% at 200 s**, 9× smaller, and the earlier conclusion was an artefact of that one
    input.
  - **A cycle skip is a TILT, not a level shift**, which is how the group axis bounds the
    phase axis (PI). A uniform branch error displaces `c` by `cT/(2r)` — linear in period —
    and the reference's *shape* is better known than its level (1.06% vs 1.54%). Margins are
    **5.0× / 3.5× / 1.7×** at 6,600 / 9,509 / 19,989 km. Separately, and not in conflict: the
    U-vs-U cross-check is exactly **blind** to a uniform skip (group moves 1.4e-04).
  - **Group velocity agrees with the continued global model to 3–6%** in the 20–40 s band —
    the band where an ambient-noise FTAN may legitimately be compared with an
    earthquake-derived model at all (PI). The data was never the problem.

  > [!WARNING]
  > **R-31 — THE 24 h WINDOW WAS A CONSTANT, AND IT IS A DEFECT IN THE STAGE 8 ENGINE.**
  > Under the reference convention `n = hours*3600 + 1`, a 24 h window needs **86,401 samples
  > and a day holds 86,400**. `build_windows_day`'s overrun branch computed `b = -1`, and
  > `x[-1:86400]` is one element, which numpy broadcast across the window. A constant has a
  > flat spectrum, so the coherency came out frequency-independent and its transform is a
  > **delta at lag zero**. Stage 9's FTAN scored that as a perfect ridge and ranked 24 h best;
  > `_snr_at` on the same stacks reads **14.0 against 220.0** (826 km).
  >
  > Stage 8's selftest covers 3/4/6/8/12 h only and its production `n` is 21,601, so **no
  > Stage 8 product is affected** and nothing it tested could have caught it. FIXED — the
  > builder now refuses; Stage 8's 18/18 re-verified (job 2730356).
  >
  > **The consequence is physical, not just a bug fix: a 24 h window cannot be cut from one
  > day. 12 h is the longest window that exists within a day**, which settles the cross-day
  > question outright.

  **THE OBJECTIVE FUNCTION WAS WRONG THREE TIMES** — and none was caught by review (rule 19,
  added for this). Each was self-consistent and measuring the wrong thing; they were caught by
  comparing against an already-verified instrument, by measuring a noise null, and by plotting
  the image. The stage now separates three quantities one number had conflated: **DETECTION**
  (`band_snr`, reference-free, the engine's question per period), **ACCURACY** (`|dU|/U`, only
  in 20–40 s) and **RESOLUTION** (`dv/v ~ k(alpha)·T·U/r`, a property of the instrument and
  the path — recorded, never optimised).

  **The table is FILLED** (R17, 2,260 units, on an objective validated at Spearman **+0.859**
  against the already-verified instrument): **`n` = 12 h in 9/10 deciles, `alpha` = 5 in 8/10,
  `NW` at 1–3× `NW_high`**, measurement band **40–80 s** (R18/R20). Two pairs per decile, so
  these are per-regime recommendations and not settled constants.

  > [!WARNING]
  > **THE PHASE AXIS IS THE PART THAT DID NOT CLOSE, AND IT FAILED ITS NULL TWICE.** seislib's
  > picker converges on **4.3%** of the corpus (R22), and the better reference buys 0.2 pp *in
  > the wrong direction* — so reference accuracy is not the limit. A replacement criterion
  > (anchor at the reference, track under a drift gate) scored **17/20 = 85%** and was
  > **withdrawn**: a phase-scrambled coherency scored **17/20 too** (R23). A second statistic
  > built to repair it, `D = excess/half-gap`, was withdrawn the same day when the null scored
  > *better* than the data on 19/20 pairs. Both were built from quantities the tracker itself
  > controls.
  >
  > **What replaced them does survive its null, with no overlap at all**: crossing **density**
  > against the geometric Bessel count `N_pred = 2r(f_hi/c_hi − f_lo/c_lo)` (R24). Real pairs
  > score 0.35–2.07, phase scrambles 4.51–83.7 — **20/20 kept, 20/20 rejected**, and the
  > scramble's count is flat at 4,094 ± 49 across a 21× distance range because noise carries no
  > `r`. Compiled as selftest check 25 (**25/25**), known-good *and* known-bad on a synthetic.
  > It is a **detection** test only; whether a picked branch is correct at range remains open,
  > and `trackable_period_min` gives the form of that bound but not its constant.

### Stages 10 and 11 — defined by the PI, 2026-12-10, before either is started

- **Stage 10 — the pipeline as a package.** *"Clean up code end to end into a package that
  can be used and documented with correct names for verified stages 1 to 9: download,
  package, consolidate, day-major FastMSPEC for phase and group, Ekström reference curve,
  evaluation."*

  It is a stage and not a tidy-up for three reasons, all of which are hazards rather than
  preferences. **(1) There is live state** — `master.py`/`orchestrator.py` are the running
  campaign's code and BlueHive runs from a *pinned tree* (`tree_20261013_r20`) that is not the
  repository; renaming modules without first reconciling the two is how R-8 happens again.
  **(2) Numbers here are append-only** — ~106 citations to stage numbers and `R-nn` defect
  IDs. A package may rename *modules*; it may not renumber *stages*, and every cross-reference
  has to be migrated with the code. **(3) Two stages are still moving** — Stage 9's phase axis
  and Stage 8's unlaunched full run — so packaging around them would bake in names that
  change. Renames should be pure moves, so the diff is reviewable.

  **Two additions, 2026-12-21.** (a) Fix the **AkiEstimate input contract** here, so Stage 12
  consumes a named format rather than a moving one. (b) Put a **component axis in the API**
  even while only Z-Z is implemented, so T-T slots in without a re-package. Stage 11 does not
  wait on either.

  > [!CAUTION]
  > **LOVE IS NOT RAYLEIGH PLUS A ROTATION, AND IT MUST NOT BE PUT ON THE SAME TIMELINE.**
  > The engine work — N,E → R,T before correlating T-T — is real but small. The prerequisite
  > is not: T-T needs trustworthy sensor azimuths across 1,994 stations from many operators,
  > and **misorientation leaks Rayleigh into the transverse component and manufactures a Love
  > wave that is not there.** ADAMA treated this as a first-class problem with its own
  > manuscript figure (`fig4_orientationTest.m`, plus `orientation.csv` and
  > `runOrientOfflinepp.py`) on a REGIONAL network. On a global one assembled from this many
  > operators it is a sub-project, not a step.
  >
  > Scope accordingly: component axis in the API from Stage 10, rotation landed when
  > convenient, and **the orientation audit as the actual gate** — with Rayleigh delivered
  > without waiting on it.

- **Stage 11 — the full production run, AS A SWEEP.** *"Full production run for all paths and
  as a sweep for prescribed N, a few NW values, a few alpha values, with well packaged
  outputs: coherence, FTAN images, phase and group dispersion picks, which can be revised by
  downstream tools out of scope of this project."*

  **It is far cheaper than the full-corpus sweep costed on 2026-12-10, and the reason is
  structural.** That estimate was 49,005 CPU-h because it swept `n` as well. With `n`
  PRESCRIBED (12 h, forced by R-31 as the longest window a day contains) and `alpha` free —
  it filters a finished stack, so a whole alpha ladder nests inside one correlation — the
  compute is the NW axis alone:

      | NW values | CPU-h | wall at 96x8 | wall at 192x8 |
      |---|---|---|---|
      | 1 | 1,485 | 1.9 h | 1.0 h |
      | **3** | **4,455** | **5.8 h** | 2.9 h |
      | 5 | 7,425 | 9.7 h | 4.8 h |

  **And the outputs are affordable**, which is worth stating because it was initially doubted:

      coherence stack, one-sided complex64, full band       24.4 GB per NW
      FTAN images, all 282,481 pairs, 48 x 700 float32      38 GB per (NW, alpha)
                                                            **0.46 TB for 3 NW x 4 alpha**
      per-period arrays (U, band_snr, prominence, admissible)  0.18 GB per (NW, alpha)
      phase + group dispersion picks                        0.11 GB per (NW, alpha)

  Against ~42 TB free on atos, **the whole product is about 0.5 TB.** Full FTAN images for
  every pair are storable, so nothing has to be thrown away or subsampled.

  The design intent to preserve: outputs are **revisable by downstream tools that are out of
  scope here**. So the picks are an artifact, not a verdict — which means the per-period
  arrays the picks were derived from (`U`, `band_snr`, `prominence`, admissibility) must ship
  beside them. Stage 9 learned that the hard way: recording them is what let a broken
  objective be re-thresholded from the artifact instead of recomputing 2,260 correlations.

  > [!IMPORTANT]
  > **REVISED 2026-12-21 (PI). STAGE 11 IS THE ONLY STEP THAT IS EXPENSIVE TO REDO, AND IT IS
  > CHEAP TO RUN. START IT FIRST.** The PI's instruction is explicit: *"prioritize commencing
  > Stage 11 since we don't need it for Stage 10 and 12."* That is right, and it supersedes
  > the earlier sequencing in which the full run waited on packaging. This also **records the
  > PI approval** that the standing constraint required before any full run.
  >
  > Four changes to the definition above, all forced by the 2026-12-20/21 corrections:
  >
  > | | |
  > |---|---|
  > | **the band is NOT 40–80 s** | Store the FULL passband, 2.5–200 s, which is already what "one-sided complex64, full band, 24.4 GB per NW" above means. 40–80 s was a band for benchmarking ambient-noise quality against an earthquake-band reference, never a protocol limit (PI, 2026-12-20) — see the R20 amendment in `stage_9_window_bandwidth.md`. Band-limiting storage would foreclose every short-period product, including the 5–40 s one ADAMA is the comparator for. |
  > | **a SINGLE-TAPER arm is added** | Phase only. Full corpus, evaluated after (PI). Its half-width is set EQUAL to that arm's multitaper `W = NW/n` — unmatched, the comparison measures resolution and reports it as estimator quality. One arm ≈ one NW value ≈ 1,485 CPU-h, because single taper has no NW axis. |
  > | **a COMPONENT axis** | Z-Z (Rayleigh) now; T-T (Love) when the engine and the orientation audit land. Stage 7 already carries `shared_days_3C` — **259,068 pairs at ≥7 d against 273,516 for Z, only −5.3%** — so the Love population needs no index rebuild. |
  > | **it does NOT wait on Stage 10 or 12** | Correlation depends on neither. And the AkiEstimate input contract being unfixed is not a risk, because coherence is STORED at full fidelity: converting stored coherence to AkiEstimate's text format is a cheap post-process, never a re-correlation. |
  >
  > **Launch order within Stage 11:** the 3 FastMSPEC NW arms can go now on the verified
  > engine; the single-taper arm joins when built, since it is a separate arm by construction.

### Stage 12 — the dispersion products, computed FROM the stored coherence

  **The architectural point that reorganises everything downstream: coherence is the product,
  and every dispersion method is a post-process on it.** AkiEstimate, FTAN and seislib all
  re-read the same stored `gamma(f)`. None is in the expensive path, so methods can be added
  or revised later without recorrelating anything.

      coherence  gamma(f)   FastMSPEC, full band      + single-taper arm for the method claim
      phase      c(T)       AkiEstimate  PRIMARY      + seislib, REFERENCE ONLY
      group      U(T)       FTAN         PRIMARY      + AkiEstimate, a second independent one
      flags                 illumination class per period band (R25) -- a COLUMN, never a filter

  **AkiEstimate** is Hawkins & Sambridge (2019), the adjoint method that fits the Bessel
  function *continuously* instead of picking and tracking discrete zero crossings — so it has
  no walk to fail and `trackable_period_min` does not bind it. R22 and R23 reach it by two
  independent routes. **seislib is demoted to a reference arm**: R22's 4.3% convergence stops
  being a blocker and becomes the baseline AkiEstimate must beat.

  **This also replaces the quality statistics R23 withdrew.** AkiEstimate returns phase AND
  group; FTAN returns group independently. `U(T) = c(T)/[1 + (T/c)dc/dT]` then becomes a
  consistency check BETWEEN METHODS, requiring no reference curve — which is what the drift
  gate and `D` were failing to be.

  **THE PRECEDENT IS STRONG AND IT IS OUR OWN GROUP'S.** `URseismology/ADAMA` (SRL 2022,
  Zenodo DOI, an IRIS EMC product) ran this at **150,000 connected pairs** — within 2x of our
  282,481. Siyu Xue's parallelised workflow is live on BH3 at
  `/scratch/tolugboj_lab/Prj5_HarnomicRFTraces/AkiEstimate/tutorial/`: reference → initial
  phase → fit initial → fit Bessel → uncertainty → plots, driven by `stapair_list.txt`, with
  `runCode0{1,2,3}_Ray/` already wired for **Rayleigh**. Input is two header lines
  (`lat1 lon1 lat2 lon2 dist_km`, then `dt n … nfreq`) and `f, Re, Im, Re, Im` to 0.5 Hz —
  which is what our engine already produces, so the adapter is tens of lines.

  **AND IT IS THE ENTIRE BUDGET.** At ADAMA's measured 20 min per pair per stage, 3 stages
  over 282,481 pairs is **~282,000 CPU-h per component — about 24x the whole correlation
  programme.** Correlation is nearly free; this is not.

      correlation, 1 NW arm                      1,485 CPU-h
      3 NW + 1 single-taper, Z-Z                 5,940 CPU-h
      AkiEstimate, one component, ungated     ~282,000 CPU-h

  So **illumination-gating AkiEstimate is the single largest cost lever in the project**, and
  it is what R25 buys. Four deltas from ADAMA to measure in the pilot rather than assume:
  **band** (ADAMA ran 5–40 s at `fmax=0.2`), **distance** (Africa-regional against our
  9,463 km median — ADAMA proves 150K pairs, not 150K *long* pairs, and long is exactly where
  R22/R23 say phase is hard), **reference model** (per-pair Litho1.0; path-averaging a 1-D
  model over 9,500 km is open, since GDM52 gives integrated dispersion and not the model
  AkiEstimate inverts), and **per-pair cost and job granularity** (282k individual `sbatch`
  calls would not survive the scheduler — this needs arrays).

  **Pilot on RAYLEIGH, on our own long pairs, before Stage 11 freezes its emit format.** A
  Rayleigh pilot runs on our Z-Z corpus, so it exercises the adapter and the per-pair
  reference model at the same time as the method; a Love pilot would have tested AkiEstimate
  in isolation and left our integration unexercised.

The convention for a new stage: one `stage_N_<topic>.md` with HYPOTHESIS / SETUP / WHAT WAS
TRIED / RESULTS / DECISION / OPEN QUESTIONS FOR PI, a row in `PROGRESS.md`, and an exit
condition that is **verifiable**, not a feeling of doneness.
