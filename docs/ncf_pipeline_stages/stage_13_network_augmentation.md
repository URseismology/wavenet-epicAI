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

---

# RESULTS — the metadata scan, 2026-12-21

Run on BlueHive3 `urseismo`, job 2901088, from the pinned tree
`tree_20261013_r20`. Preflight 4 passed / 0 crossed. Output under
`run/stage13/band_10_20/`, never a production root. No waveform bytes were
fetched: the only network call in the whole stage is one FDSN `station` query,
94,160 channel rows in 3.2 s on one connection (job 2900558).

## R-32 — "resolved" is NOT monotone in path count, and R25 reports two numbers for it

Measuring marginal gain needs a baseline. R25 publishes two, for the same band,
and they differ by 160 cells:

| | 10–20 s | where |
|---|---|---|
| resolved using **every** path that carries the band | **415** | `illumination_table.csv`, every cut ≥ 4,000 km |
| `robust` class — resolved at **some** cut, i.e. finite `X_min` | **575** | `cell_class_summary.csv`, and this is what **Figure 4** paints green |

Neither is wrong; they answer different questions. The scan's baseline
reproduces **415 exactly** from R25's own `crossings.parquet` — the
reconciliation is printed at run time and asserted against
`illumination_table.csv`, so the two can never drift apart silently again.

**Why the 160 differ, measured on R25's own per-cell table:**

```
cut   1000 km -> 226      1000 -> 2000 : lost 67, gained 179
cut   2000 km -> 338      2000 -> 3000 : lost 90, gained 155
cut   3000 km -> 403      3000 -> 4000 : lost 23, gained  35
cut  >=4000 km -> 415     (the band gate caps path length at ~3,174 km,
                           so wider cuts add nothing)
resolved at ANY cut: 575   lost by the widest cut: 160
```

For all **160 of 160** the failing gate at the full-path state is **`A < 0.6`**
— azimuthal isotropy. Not `n` (median 148 paths, threshold 10) and not the gap
(zero violations). At their own `X_min` cut those cells had `n = 37` and
`A = 0.706`; adding the longer paths took `A` to **0.497**.

Adding paths can only raise `n` and can only shrink the largest gap. `A` is the
one gate that moves both ways, because the long paths arrive bunched in one
azimuth family and drag the weighted resultant up.

**Two consequences, both now compiled into the scan rather than written down:**

1. **A candidate is scored on its NET effect — cells won *minus* cells broken.**
   A new station adds paths, and paths can un-resolve a cell. Scoring wins
   alone would have ranked stations that quietly cost coverage. `ranking.csv`
   carries `cells_won` and `cells_broken` as separate columns.
2. **The 160 stay in the target set.** They are not path-starved, they are
   azimuth-starved, which is exactly the lever a new station pulls. Excluding
   them as "already green on Figure 4" would have discarded the 160 cells most
   cheaply fixed.

> [!WARNING]
> **Figure 4's green means "resolvable at the right distance cut", not
> "resolved".** 160 of its 575 green cells at 10–20 s are not resolved by the
> corpus as it stands. The figure is correct and its caption says `X_min`; this
> note is here because the two readings sit one column apart in the same file
> and the first use of them got it wrong.

## Defects found and fixed in the scan itself

| | |
|---|---|
| **`_walk` passed a chord where a bearing was wanted** | `S9.local_azimuth(p, b)` takes two arrays of unit vectors *on the sphere* and returns the initial bearing from each `p` to each `b`. The scan handed it `pb - pa`, a chord. It raised `ValueError` on a broadcast shape — the crash was the symptom, the wrong quantity was the defect. Now mirrors R25's `cmd_crossings` exactly: the reference is the endpoint `pb`. |
| **cell dedup by consecutive change** | counted a cell twice when a path re-entered it. Now first-occurrence over the whole path, as R25 does. |
| **`--land-only-score` was a flag that did nothing** | it guarded on `"on_land" in cells.columns`, and `cells.parquet` carries only `cell/lat/lon`. The mask is now computed in the scan from the same cartopy `LAND` union `stage13_map.py` paints with, so the candidate filter, the cell split and the map agree by construction. |
| **`station_days` column names** | the day grid column is `day_index`, not `day`, and a row counts only when `admitted` and `day_index_known`. Corpus bitmap now reproduces the overview's **1,782,660** station-days exactly. |
| **greedy cost** | the original copied the full `(3000, 36)` board per candidate per step — 20k × 25 × 2 copies. A candidate only touches the cells its own paths cross, so the scatter addresses are precomputed once and each trial works on a `(len(cu), 36)` slice. |

## THE RANKING — 10–20 s, σ = 0, budget 25

**Exit condition met.** The greedy curve separates from the null by a factor of
**46**:

```
greedy  [24, 40, 52, 64, 73, 87, 93, 99, 107, 113, 118, 123, 129, 137,
         143, 146, 150, 153, 157, 161, 165, 168, 171, 177, 183]
null    [ 0,  0,  0,  0,  0,  0,  1,   1,   1,   2,   2,   2,   2,   2,
           2,   2,   3,   3,   3,   3,   3,   3,   4,   4,   4]
```

25 stations take the band from **415 resolved cells to 598** — past Figure 4's
575 `robust` count, so they close the 160-cell azimuth gap *and* add new
coverage. Scored over 19,543 candidates drawn from 20,476 that survive C1+C2,
out of 24,825 distinct stations in the EarthScope inventory.

| | 10–20 s |
|---|---|
| cells in the target (unresolved with every band-carrying path) | 2,585 — **600 land, 1,985 offshore** |
| cells on land, of 3,000 | 858 |
| net gain, 25 stations | **+183** (greedy) vs **+4** (random, same size) |
| station-days to fetch | **222,559** — 12.5% on top of the corpus's 1,782,660 |
| cost per cell | ~1,216 station-days |

Top of the list, with its own cost:

| # | station | partners | concurrent pair-days | won | **broken** | station-days | cells / 1,000 sta-days |
|---|---|---|---|---|---|---|---|
| 1 | CN.FCC (Fort Churchill) | 252 | 334,057 | 24 | 4 | 12,112 | 2.0 |
| 2 | G.NOUC (Nouméa) | 84 | 87,030 | 16 | 1 | 13,719 | 1.2 |
| 3 | CN.ULM (Lac du Bonnet) | 246 | 316,296 | 14 | 3 | 11,680 | 1.2 |
| 4 | AF.SOE (South Africa) | 77 | 47,547 | 12 | 1 | 6,636 | 1.8 |
| 5 | OV.HATI (Costa Rica) | 152 | 159,939 | 9 | 0 | 9,829 | 0.9 |
| 6 | RU.KLMR (NW Russia) | 125 | 195,617 | 14 | **5** | 8,405 | 1.7 |

Full list with `cells_won`, `cells_won_land`, `cells_broken` and the epoch
window for each: `run/stage13/band_10_20/ranking.csv`.

**Every pick breaks cells as well as winning them** — RU.KLMR wins 14 and
breaks 5 — which is R-32 showing up in the ranking, not an artefact. The
ordering is on the net.

**The gain is not land-only, and that is a result, not a leak.** The 25
stations win **118 land cells and 65 offshore**. Offshore cells sit under
continental paths; a continental station lights them for free. Scoring land
only (`--land-only-score`) would discard that, so the default scores the whole
target and reports the split per pick.

## OPEN QUESTION ADDED — rank by cost, not by cells

The greedy maximises cells per *station*, and the cheapest stations are not the
highest-ranked ones:

| | cells / 1,000 station-days |
|---|---|
| 2A.BBS05 (Antarctica, 240-day epoch) | **12.5** |
| 5A.BUKA (Bougainville, 642 days) | **7.8** |
| CN.FCC (rank 1) | 2.0 |
| II.MSVF (rank 21) | 0.3 |

A 40× spread. If the budget is download wall-clock rather than station count,
the order should be by **cells per station-day**, and the list changes. This is
the same ordering question SPT packaging settled by cost rather than count. It
needs the PI's answer to open question 2 before it can be chosen.

---

# R-33 — THE MACHINERY WORKS; THE STATION LIST DOES NOT SURVIVE ITS OWN GATE

The `T_detect(r)` gate is fitted on **20 pairs** (R24). `--sigma` shifts that fit
by its own 1σ residual factor, which turns the standing caveat into a
measurement. Three runs, same band, same candidates, same code:

| σ | usable path radius | baseline resolved | greedy @25 | null @25 | separation |
|---|---|---|---|---|---|
| **−1** | 4,806 km | 540 | **+219** | +28 | 7.8× |
| **0** | 3,174 km | 415 | **+183** | +4 | **46×** |
| **+1** | 2,096 km | 346 | **+149** | +11 | 13.5× |

**The method is sound at every σ.** The greedy beats a same-size random set by
8–46×, and the exit condition for the stage is met three times over.

**The station list is not.** Pairwise overlap of the ranked 25:

| | top-5 | top-10 | top-25 |
|---|---|---|---|
| σ −1 vs 0 | 1/5 | 2/10 | 6/25 |
| σ −1 vs +1 | 1/5 | 2/10 | 3/25 |
| σ 0 vs +1 | 1/5 | 1/10 | 7/25 |

**Only 2 stations of 25 appear in all three lists — `AF.SOE` and `CN.FCC`.** The
three runs name **61 distinct stations for 25 slots.**

The reason is not instability in the optimiser; it is that σ moves the usable
path radius from 2,096 km to 4,806 km — a factor of **2.3 in radius, 5.3 in
area**. Which station is worth buying depends almost entirely on how far a path
can reach, and that is the one number the 20-pair fit is least sure of.

> [!CAUTION]
> **DO NOT BUY STATIONS FROM THIS LIST.** The CAUTION written into this
> document when the stage was scoped is now measured rather than asserted: at
> 1σ on a 20-pair fit, 23 of 25 picks change. Stage 11 returns real per-pair
> detection over 282,481 pairs. Re-run `stage13_scan.py` against that
> `T_detect` and the list is worth acting on; before it, it is worth exactly
> the method it demonstrates.

What **is** safe to act on now, because it holds at every σ:

1. The method separates from its null by 8–46×, so densification near existing
   stations genuinely converts dark cells. The premise of the stage is proven.
2. `AF.SOE` and `CN.FCC` are robust picks under every gate tested.
3. The cost scale is stable: ~1,200 station-days per cell, ~12% corpus growth
   for the first 25 stations.
4. The target is continental but the *gain* is not — 118 land and 65 offshore
   cells at σ = 0. Scoring land only would bias against coastal networks.

## 20–40 s is not computable this way, and that is a result

Job 2901291 was launched for 20–40 s and **cancelled after 6 minutes** rather
than left to time out. At that band `T_detect` admits paths out to
**16,177 km**, so every one of the 1,494 corpus stations is a partner for every
one of the 20,476 candidates: 30.6 M great-circle walks against 0.1 M at
10–20 s, and a greedy whose per-candidate cell set covers most of the grid,
which destroys the slice optimisation the fast path depends on.

This is not a tuning problem. At 20–40 s the corpus already resolves **1,689 of
3,000** cells and only **208** dark cells are on land. Long paths carry that
band, and long paths need no new stations. **10–20 s is where new stations buy
anything**, which is what open question 3 asked and this answers.

A 20–40 s ranking, if wanted, needs an explicit partner-radius cap — and that
cap would be a second definition of "usable path", so it has to be declared,
not chosen quietly.
