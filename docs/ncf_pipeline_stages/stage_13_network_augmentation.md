# Stage 13 — network augmentation: which NEW stations to download

**SCOPED 2026-12-21 (PI). NOT STARTED. No download is authorised by this document.**

PI, 2026-12-21: *"a metadata analysis for which new stations to identify for download such
that we improve the left-portion of 6B (pair great-circle distance) and pushes as many cells
in Figure 4 to green."*

## SCOPE — fixed by the PI, same day, and it narrows the stage considerably

> *"new stations to improve green on continent (so new stations concurrently operating with
> existing stations to improve coverage — don't retrieve data that doesn't improve
> coverage).. oceans are not improvable by design because very little stations are placed in
> oceans"*

Three hard constraints and one closed question:

| | |
|---|---|
| **C1 — continental only** | The candidate pool is **stations on land**. No OBS, no island-chain hunting as an objective. |
| **C2 — concurrency is a PRE-FILTER, not a tiebreak** | A candidate must have operating epochs that **overlap the existing corpus's days**. A station with no concurrent days yields no pairs whatever its position, so it is screened out before any geometry is computed. |
| **C3 — fetch nothing that does not improve coverage** | The download is gated by marginal gain, and **bounded by epoch as well as by station**: pull only the days on which the candidate actually overlaps enough neighbours inside the short-pair radius. |
| **Q4 CLOSED** | Ocean interior is **out of scope by design**, not a deferred sub-project. The earlier "scope OBS separately?" question is withdrawn. |

### What C1 does NOT mean, and this is measured, not argued

Constraining the *stations* to land does not constrain the *cells* that improve. A path
between two continental stations crosses whatever lies between them, including shelf and
marginal-sea cells. In the current corpus at 10–20 s:

| | |
|---|---|
| cells on land | **858** of 3,000 |
| land cells that are DARK at 10–20 s — **the primary target set** | **503** (58.6% of land cells) |
| land cells already robust | 355 |
| robust cells **not** on land, lit by continental pairs | **220 of 575 — 38.3%** |

**Better than a third of the currently-robust cells at 10–20 s are already offshore**, lit by
pairs of continental stations. So the optimiser should **constrain candidates to land and
score every cell that improves**, reporting continental and offshore gain separately — not
mask offshore cells out of the objective, which would undercount real coverage the same
stations deliver and bias the ranking toward continental interiors.

> The honest headline number for "improve green on continent" is therefore
> **503 continental dark cells at 10–20 s**, with offshore gain as a measured by-product —
> not the 2,425 figure, which includes ~600 ocean-interior cells that C1 puts out of reach
> and ~1,300 more that only partly are.

### C3 has an implementation gap — the mechanism exists at the wrong granularity

`orchestrator.py` already honours `WAVENET_DAY_START` / `WAVENET_DAY_END` (PATCH 6,
"parallel date-range chunks") — but they are **process-global environment variables, not a
per-station window**, and every candidate's useful overlap is different. C3 needs either a
per-station epoch window carried in the manifest, or one array per epoch group. Cheap
either way; it must not be assumed to work as-is.

> C3 costs nothing in principle and is reversible, which is worth saying because this
> project's retention clause normally pushes the other way: EarthScope data is
> **re-downloadable**, so declining to fetch a day now is not destroying it. The binding
> reason to obey C3 is `/scratch`, which is at **90.8% of the group's hard quota** with
> Stage 11 about to write ~2.5 TB of partials.

---

## HYPOTHESIS

The corpus is short-pair-starved, and that — not station count, and not station
placement — is what leaves 2,425 cells dark at 10–20 s and 1,532 cells
long-dependent at 20–40 s. A targeted, **clustered** addition of stations can
convert a large fraction of those cells, at a download cost of hours and a
correlation cost well under one Stage 11 arm.

---

## THE MEASUREMENT THAT MOTIVATES IT (run 2026-12-21, `r25/addressable.py`, job 2900433)

### 1. The thin left tail of Figure 6B is THE SPHERE, not a defect in our network

For points spread evenly on a sphere the pairwise distance density is `p(Δ) ∝ sin Δ`, so the
fraction within range `r` is `(1 − cos(r/R))/2` and the median is a quarter circumference,
**10,008 km**. Our median is **9,509 km**. We are not short-pair-poor relative to a uniform
sphere — we are **richer**, because real networks clump:

| r | observed | uniform sphere | ratio |
|---|---|---|---|
| 1,000 km | 2.45% | 0.61% | **3.99×** |
| 2,000 km | 5.76% | 2.44% | 2.36× |
| 3,000 km | 9.29% | 5.44% | 1.71× |
| 4,000 km | 13.52% | 9.54% | 1.42× |
| 6,000 km | 23.86% | 20.58% | 1.16× |

> [!IMPORTANT]
> **THE HISTOGRAM'S SHAPE CANNOT BE "IMPROVED" AND IS THE WRONG TARGET.** Farthest-point
> sampling is as close to uniform as a station set gets, so 6B is already near the sine law
> — and adding stations *spread globally* would push it TOWARD the sine law, i.e. make the
> left tail relatively **worse**. What can be raised is the ABSOLUTE COUNT of short pairs,
> and that count is **quadratic in LOCAL density, not in global N**. The objective is
> cell-level, not histogram-level. 6B is a symptom; Figure 4 is the target.

### 2. The dark cells are NOT station-starved — they are PAIR-starved

Distance from each cell centre to the nearest station in the corpus:

| band, dark cells | n | on land | within 1,000 km of land | median to nearest station | nothing within 1,000 km | nothing within 2,000 km |
|---|---|---|---|---|---|---|
| 10–20 s | 2,425 | 503 | 1,329 | **636 km** | 605 | **25** |
| 20–40 s | 792 | 208 | 434 | 547 km | 157 | 5 |
| 40–80 s | 684 | 204 | 372 | 526 km | 115 | 4 |

All cells: median to nearest station **500 km**; 858 of 3,000 are on land (Earth is 29%
land, so the grid is unbiased).

> **Three quarters of the 10–20 s dark cells already have a station within 1,000 km, and
> only 25 of 2,425 have nothing within 2,000 km.** The stations are there. The *pairs* are
> not, because FPS gave each station ~584 km nominal spacing and then connected it mostly to
> other continents. At 10–20 s the band gate `T_detect(r) ≤ 10 s` admits only paths
> **r ≲ 3,177 km** — 9.3% of the corpus — and that thin slice is the entire budget lighting
> 3,000 cells.

### 3. The addressable ceiling

~1,830 of the 2,425 dark cells at 10–20 s are on land or within 1,000 km of it; the
remaining ~600 are ocean interior and are not reachable by any land station.

**Under C1 the primary target is the 503 that are ON land**, with the 1,329 land-adjacent
cells reachable in part — a continental pair's path crosses the shelf, which is exactly how
220 offshore cells are already robust today. The ~600 interior cells are permanently dark
for this programme and are not counted in any gain figure.

---

## SETUP — what the analysis is, and what it is not

**It is a query, not a new instrument.** `crossings.parquet` already exists;
`resolve_cells()` already implements the resolution test; `stage9_reference.py` already
gives `T_detect(r)`. The marginal-gain computation reuses all three. Candidate paths are a
second walk of the same code over (candidate × existing) station pairs.

**It needs nothing from Stage 10.** Correlation, packaging and this are mutually
independent. It can run beside Stage 11 exactly as Stage 12A and R25 did.

### The objective, and the four ways it goes wrong

Maximise, over candidate stations, the number of **currently unresolved** cells that become
resolved — per period band, under the real test (`n ≥ 10` AND `A ≥ 0.6` AND `gap ≤ 60°`),
with every candidate path gated by the measured `T_detect(r)`.

| trap | why it bites | the guard |
|---|---|---|
| **scoring on cells, not on cells that need it** | a station dropped into a dense network adds many short pairs, nearly all crossing cells that are already robust | score **marginal** gain on the currently-unresolved set only |
| **scoring on path COUNT** | a cell with 50 paths from one azimuth is still unresolved; `A` and `gap` are what bind | score with `resolve_cells()`, never with a count |
| **scoring on STATION EXISTENCE** | a station in the inventory with 30 days, or with no days concurrent with its neighbours, yields zero pairs | the candidate key is **concurrent station-days with the existing corpus**, read from channel epochs, not coordinates |
| **greedy without a null** | a ranked list always looks like a result | **a greedy set must beat a RANDOM candidate set of the same size.** Two phase statistics died to their nulls in one day (R23); this one gets a null before anyone acts on it |

### Cost, so the ask is concrete

For ~100 new stations at the corpus mean of ~1,150 days each:

    download        ~115,000 station-days, ~1 s/station-day, capped at 5 concurrent
                    connections (PROVIDER_LIMITS.md)             ~6.4 h wall
    new pairs       ~100 x 1,494 + 4,950                         ~154,000
    new pair-days   at the corpus mean of 536 shared days/pair   ~83 M
    correlation     3 NW arms at 0.0332 s/pair-day               ~2,300 task-h  (64% of one full Stage 11)

---

## DECISION REQUIRED BEFORE ANY OF THIS RUNS

**This revisits the one locked decision in the project.** `CLAUDE.md`: *"a
farthest-point-sampled global network is locked — later stages may relax pair
distance/duration parameters, never the station selection itself."*

The proposal does not *relax* FPS. It adds a **second tier with a different objective** —
FPS maximises global spread, this maximises local short-pair density, and they are opposites
by construction. The two should not be mixed into one ranking.

**Recommended form:** keep the 1,994-station FPS backbone exactly as it is, and add
augmentation stations as an appended tier with their own ranks, through the same amendment
machinery the two off-world deletions used (`amend_manifest_not_earth.py`'s schema —
superseded copy kept, every change recorded in a changes CSV, **ranks never renumbered**).
The backbone then stays auditable and any later paper can state the two selections
separately.

---

## SEQUENCING — build now, decide after Stage 11

> [!CAUTION]
> **DO NOT CHOOSE STATIONS ON A 20-PAIR `T_detect`.** The gate that decides which band every
> candidate path carries is currently fitted on **20 pairs** (R24). Every band boundary in
> Figure 3, Figure 4 and this objective moves with it. Stage 11 returns real per-pair
> detection across 282,481 pairs in ~56 h. Building the analysis now and running it on the
> real `T_detect` costs two days and removes the largest single source of error in the
> answer; buying stations before then is choosing with the wrong map.

1. **Now, in parallel with Stage 11** — build the candidate screen: EarthScope inventory
   metadata, channel epochs, concurrent-day counts against the existing corpus. Pure
   metadata; no waveform bytes.
2. **When the arms merge** — recompute `T_detect(r)` from real per-pair detection, then run
   the marginal-gain optimiser against it, with its null.
3. **Then, and only then** — put a ranked, costed station list to the PI.

---

## EXIT CONDITION

A ranked candidate list with, for each station: concurrent station-days against the existing
corpus, marginal cells-resolved per period band, the cumulative curve, and **the same curve
for a random candidate set of equal size**. The stage is finished when the greedy curve
separates from the null curve, or when it does not and that is recorded.

## OPEN QUESTIONS FOR PI

1. **Is the locked selection open to a second tier?** Nothing proceeds without this.
2. **What is the augmentation budget** — stations, or download wall-clock, or neither
   (take whatever the curve says is worth it)?
3. **Target band.** 10–20 s is where the gain is largest (503 continental dark cells, and
   **zero** long-dependent cells anywhere in the band, so long paths provably cannot help)
   and it is the band ADAMA is the comparator for. 20–40 s has 208 continental dark cells
   but 1,532 long-dependent ones, which is the set Figure 4 is about. These give different
   station lists, and the ranking should be produced for both so the choice is made on the
   curves rather than in advance.
4. ~~Ocean interior~~ — **CLOSED 2026-12-21 by C1.** Out of scope by design.
