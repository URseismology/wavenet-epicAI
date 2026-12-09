# Glossary — the vocabulary this pipeline's documents assume

Written 2026-12-08, because the Stage 5/6/7 documents use ~40 terms that are either
invented here or used in a narrower sense than the field uses them, and every reader so far
has had to reconstruct them from context.

Seismology terms used in their ordinary sense (Rayleigh wave, group velocity, dispersion,
FTAN, Slepian taper, instrument response) are **not** listed. These are the ones that are
specific to this pipeline.

---

## 1. The data, from the bottom up

**channel** — one physical recording stream, named with a 3-letter SEED code: band +
instrument + component. `BHZ` = Broadband, High-gain, Vertical. The first letter encodes
the sample rate and corner period (`B`/`H` broadband, `L` long-period, `V`/`U` very/ultra
long, `M` mid, `S`/`E` short). **A station may hold several vertical channels at once** —
e.g. `LHZ` at 1 Hz and `BHZ` at 20 Hz. After Stage 3 they are all at 1 Hz and are the same
ground motion, so they are interchangeable rather than alternative (see *why the union over
a station's channels is correct*).

**slot** — `Z` / `H1` / `H2`, this pipeline's normalisation of component naming. Horizontals
are called N/E *or* 1/2 depending on the operator; treating `BH1` as different from `BHN`
has produced a wrong completeness number here more than once, so everything maps to slots.

**station** — `NET.STA`, e.g. `II.KAPI`. The unit the manifest selects and the unit one
shard holds.

**shard** — one HDF5 file holding one station's preprocessed waveforms, as written by the
packaging campaign. There were ~2,786 of them across three campaigns.

**consolidated product** (or just **product**) — one HDF5 file per station, merging every
campaign's shard for that station onto the shared day grid. **1,709** of them are the
corpus; 1,712 exist on disk (the difference is the Moon — retired, not deleted).

**day grid / `day_index`** — the absolute time axis. Day 0 is **1970-01-01**; every day a
station recorded is stored at its own fixed index. This is the single most consequential
design choice in the pipeline: because the grid is absolute rather than relative to
whatever arrived first, a late-arriving day is an O(1) insert at a known index, never a
reflow. Consolidation and incremental archiving are only possible because of it.

**coverage / presence** — the per-channel bitmap saying which days the file holds. A day is
marked present if it holds **at least one nonzero sample**. That is exactly right for
refusing to fabricate data and far too weak to gate a correlation — hence *fill*.

**fill** — the fraction of a day that is actually nonzero, measured by reading the bytes.
Median 0.99998; 6.1% of vertical days are below 99% full; **4,331 vertical station-days are
flagged present and are entirely zero**. The distribution is bimodal: a day is either
essentially full or badly broken, with little in between.

**`fill_known`** — whether a day's fill was measured at all. "Never scanned" and "scanned
and measured empty" are different facts and were conflated in the research table (both
appeared as 0.0). They are now distinguishable.

### Counting units — these are routinely confused and the differences are large

| unit | what one is | corpus total |
|---|---|---|
| **channel-day** | one channel, one day | 7,231,163 |
| **station-day** | one station, one day, any vertical channel (`days_Z`) | 1,782,660 |
| **station-day, 3C** | one station, one day, all three slots present | 1,720,710 |
| **pair-day** | one *pair* of stations, one day both recorded | 151,456,025 |

A total summed over the wrong unit overstated the corpus by **35%** once already
(per-(campaign, station) rows summed as if per-station). Before quoting a total, check what
one row of its source is.

---

## 2. Pairs and scheduling

**pair** — two stations that recorded on at least one common day. Of 1,115,271 possible
pairs among 1,494 vertical stations, **282,481** are pairs; the other 837,258 never
recorded on the same day and are not jobs.

**shared days** — the number of days both ends of a pair recorded. The whole set is one
boolean matrix product `C = B · Bᵀ`, where `B[s,d] = 1` iff station *s* holds day *d*:
0.4 s under BLAS for all 1.1M pairs, exactly, with no sampling.

**why the union over a station's channels is correct** — and why this looked like a bug.
A station often holds `BHZ` *and* `LHZ`, so counting a shared day when either is present
looks optimistic. It is not. Stage 3 decimates **every** channel to 1 Hz and removes the
response, and `orchestrator.select_lowest_rate_band` keeps exactly **one band per day**
("LH, else BH, else HH" — PI rule, 2026-09-30, R-20). So the two codes are not two versions
of the same days; they are **one 1 Hz stream filed under whichever band won each day**.

> Worked example. A station runs LHZ 1995–2008 and BHZ 2008–2020. Its `days_Z` is the union
> — the whole 25 years — and that is right: every one of those days exists exactly once, as
> real data. Picking "the best single channel" would throw away whichever half is shorter.
> Corpus-wide, **51,102 station-days are held only by a channel that is not the station's
> dominant one.**

Measured: 52.8% of a multi-channel station's days are held by exactly one channel; on the
47.2% that carry two, the two agree — median correlation **0.98** in the 20–100 s band, lag
exactly zero on **91%** of day-pairs, and splicing them gains a median 0.001%.

A per-pair channel keying was built on 2026-12-08 and **withdrawn the same day** (Stage 7
ROUNDS 8–9). What survives of it is the real need underneath: a reader must open **one**
channel per station-day, and may open a different one the next day — so the channel is named
per day in `day_jobs.channel`, never per pair.

**`pair_id`** — a pair's position in the upper-triangle enumeration over **all** 1,494
vertical stations. It is a stable, rebuild-invariant *name* for a pair.

> **It is not a dense address, and this entry used to say it was** ("what lets the correlation
> engine hold one contiguous `float32[n_pairs, n_lags]` array and write `stack[pid] += ccf`").
> The triu space is C(1494,2) = **1,115,271** slots and only **282,481** are pairs, so
> `stack[pair_id]` needs **3.95×** the memory — 96.4 GB against 24.4 GB — and raises
> `IndexError` against an array sized to the pair count. Stage 8 hit exactly that on its first
> dense day (2026-12-09). **The dense address is the ROW POSITION in `pairs.parquet`**, which
> is sorted by `pair_id`; `stage8_engine.py` builds `row_of[idx_a, idx_b]` once and uses that.
> `stage7_index.pair_ids()`'s docstring carried the same error and is corrected too. Third
> time this shape of defect has cost something here — see Stage 7 ROUND 9.

**day-major vs pair-major** — the iteration order, and the single biggest performance
decision in the pipeline.
- *Pair-major*: for each pair, read both stations' shared days → **86,433 GB**.
- *Day-major*: for each day, read every active station **once**, then correlate every
  wanted pair of that day → **518 GB**, the vertical corpus read exactly once.

**read amplification** — the ratio between those: **167×**. At 500 MB/s that is 48 hours of
pure I/O against 17 minutes. The arithmetic is identical; only the loop order differs. A
whole day of the corpus is at most 262 stations × 86,400 samples × 4 bytes = **90 MB**, so
day-major needs no tiling or cache strategy — just load the day.

**active / concurrent** — how many stations hold a given day. Mean 97.6 on days that carry
a job, median 72, **max 262** (2014-12-01, which is C(262,2) = 34,191 pairs in one day).

**chunk / task** — the day grid is split into *T* contiguous ranges, one SLURM array task
each. Split at **equal pair-days**, not equal days: the corpus is near-empty before 1990
(1.8–7 concurrent stations) and dense 2005–2025, so equal-day chunks differ in real work by
**323%** — one task gets 20.4M pair-days, another 1,841. Equal pair-days holds the spread to
0.54%, at the cost of contiguity (chunk 0 spans 27 years; chunk 3 spans 16 months).

**partial / merge** — a pair whose days span more than one chunk emerges from each task as a
*partial* stack, and the partials are summed. Correct because stacking is associative and
addition commutes. At T=24, 34.6% of pairs finish inside one chunk and the rest need a
merge; the partials total 78.9 GB, i.e. 3.3 GB per task.

**time to completeness** — the only scheduling metric that means anything here. A pair is
complete when its last shared day-window has been accumulated. Under day-major the I/O is
identical whatever order pairs sit in, so a proximity rank buys nothing — **`dist_km` is a
column, never a key.**

---

## 3. The correlation itself

**NCF** — noise cross-correlation function. The product this project is named for.
**It has not been computed yet**; everything built so far produces its *input*.

**FastMSPEC** — the chosen correlation engine
([URseismology/FastMSPEC](https://github.com/URseismology/FastMSPEC)). Computes, stacks and
saves in the **frequency domain** using Slepian multitapers via Karnik's Fast Slepian
Transform.

**window** — correlations are computed on sub-daily windows, not whole days: **6 hours at
50% overlap = 7 windows/day**, which is what FastMSPEC's own `build_windows` computes
(`nwin = floor(24/hours)·2 − 1`). Windowing costs slightly *less* compute than one
whole-day FFT (four FFTs of N/4 cost `N log N − N log 4`), and it enables per-window outlier
rejection against earthquake contamination, which single-day stacking cannot do.

**`coh_sum` / `coh_num`** — what FastMSPEC keeps per pair: a complex **sum** of
per-window coherencies, and an integer **count** of windows stacked. The normalised result
is `coh_sum / coh_num`. Because the coherency normalisation happens *per window before the
sum*, day-major accumulation is **exactly** equivalent to any other order, not an
approximation — partial sums over any partition of days simply add.

**`coh_num_effective`** — a Stage 8 requirement, and the reason *amplitude_bias* exists.
An all-zero day gives `sxx ≈ syy ≈ 0`, so `coh = sxy/(√sxx·√syy)` → NaN → set to 0: it
contributes **nothing to `coh_sum`** but still **increments `coh_num`**, because `coh_num`
is the raw trace count. The normalised stack is therefore diluted by the empty fraction.
Stage 8 must write the fill-weighted count beside the raw one so the bias is recoverable
from the *output*, not merely predicted from the input.

**hoisting** — the optimisation verified on 2026-12-08. FastMSPEC recomputes each station's
multitaper transform inside the per-pair function, so under day-major a hub station with
1,310 partners has its transform recomputed 1,310 times in a single day. Hoisting
transforms each active station **once per day**; every pair is then a cheap
`mmatx · conj(mmaty)` summed over tapers. Verified **bitwise identical** to the inline path
(relative L2 exactly 0.0 against a ~1e-15 bar), 34× faster at only six stations.

**r / K** — the taper counts of the fast Slepian transform. Measured at N = 21,601 samples:
**r = 14** transition tapers, K = 36. The densest day's hoisted working set is 262 × 7 ×
10,801 × 14 × 16 B = **4.4 GB**.

**band-limiting** — storing only a frequency band rather than the full spectrum. The only
*lossy* reduction available, and **deliberately deferred**: the useful band depends on
inter-station distance *and* source excitation, and excitation is not knowable in advance.
One-sided storage + complex64 are lossless and already bring the full-band stack to 24.4 GB,
which is RAM-resident. Run full band first, measure SNR(f) from the results, band-limit later
if more concurrency is needed — so the band becomes an *output* of the pilot rather than an
assumption in it.

---

## 4. Quality and bias

**`amplitude_bias`** — `1 − effective_days/raw_days` per pair: the fraction by which a stack
normalised on the raw window count sits low. Corpus-wide **5.00%**, but the aggregate hides
the shape: median 2.20%, p90 18.0%, **p99 93.9%**. 8.2% of pairs are more than a quarter
absent.

> **It biases amplitude, not SNR.** SNR is a ratio, so an inflated `coh_num` divides
> numerator and denominator alike and cancels. Dispersion picking and FTAN are therefore
> unaffected. Attenuation, cross-pair amplitude comparison and amplitude-weighted inversion
> are not, and the bias does **not** cancel between pairs.

**`record_class`** — a label, not a filter: `complete` (bias ≤ 0.05, 71.2%), `partial`
(≤ 0.25, 20.7%), `sparse` (> 0.25, 8.2%). Nothing is dropped on it; a consumer discards,
weights by `1 − amplitude_bias`, or ignores it.

**two independent axes** — *how much* data a pair has (`shared_days_effective`, which a
floor controls) and *how complete* it is (`amplitude_bias`, which a floor does **not**
control). A pair with 500 shared days each 20% full has 100 effective days: it passes any
floor you care to set and is four-fifths missing. Even at a 90-day effective floor, 2.92% of
surviving pairs are more than a quarter absent.

**floor as a query filter** — every threshold (shared days, fill θ, distance) is a filter on
a **column**, never a build parameter. The index is built at ≥1 shared day so that no later
change of algorithm or threshold ever forces a rebuild.

**`needs_resample`** — exactly one end of the pair is off 1.0 Hz. 22 terrestrial stations
sample at exactly **125/124 Hz** (697 samples of drift per day) — a clean rational resample,
applied **on read**, never by rewriting the shards. Four further stations are off by ≤20 ppm
(<2 samples/day); those need a *tolerance* in the dt check, not a transformation.

---

## 5. Process vocabulary

**manifest** — the locked station selection, `metadata3/fps_stations_v2.csv`, **1,994**
stations after two PI-approved off-world deletions. Fixed by PI instruction: later stages
may relax pair distance/duration, never the selection.

**index** — `stations.parquet` + `station_days.parquet`: one row per station and per
station-channel-day, rebuilt from the products. **"Authoritative for nothing"** is the
standing contract — anything that can drift from the shards must be cheap to regenerate
rather than trusted. Rebuild it; never patch it.

**schema N** — a version number on a derived table, bumped when columns change. The 6B
station index is at schema 3; the Stage 7 pair index at schema 2.

**digest vs file hash** — a *content digest* hashes the sorted values, so the verdict does
not depend on parquet's internal layout; a *file sha256* hashes the bytes. Both are
recorded. Equal digests mean "same index"; equal file hashes mean "same bytes", which is
strictly stronger.

**the determinism bar** — a derived table must rebuild **twice, independently, to identical
digests**. It caught a real defect on 2026-12-08: a float32 BLAS matmul over non-integer
fills is not reproducible across thread counts, so 214,264 rows differed by up to 0.054 of a
day. No number was *wrong*, but a table that cannot be rebuilt cannot distinguish a real
change from a scheduling artefact later.

**`preflight.py`** — preconditions that **refuse** rather than advise: test output must sit
outside production roots, a test must have an explicit bounded window, the environment must
import. It fails closed and a crossing must be *named*
(`WAVENET_PREFLIGHT_ALLOW=...`), which is then recorded in the result.

**`live_jobs.py`** — answers "what is running" from **both clusters' queues and both login
nodes' process tables**, and exits non-zero if anything is live *or if any host could not be
checked*. It exists because a detached `inspector.py` ran for **18 days 20 hours** on a
login node, mutating the corpus, invisible to `squeue` and `sacct` — and three separate
investigations ruled it out "because no inspector job ran".

**`not_earth.py`** — the single definition of non-terrestrial stations, tested by
**position**, with a station-code fallback for stations whose coordinates we no longer hold.
Every layer imports it. Farthest-point sampling ranked Apollo 14 **8th of 2,000**, because a
point not on this planet is maximally far from every terrestrial station and nothing told
the sampler which body it was sampling.

**retired, not deleted** — an artifact kept on disk with a dated note recording what it was
and why it was superseded. Applies to the old 2026-09-30 archive and to the three lunar
products. Nothing in this pipeline is deleted to make room.

### The principles and resolution clauses, in one line each

Full text in [`../PRINCIPLES.md`](../PRINCIPLES.md); the numbered rules 1–18 in
[`../PIPELINE_PRINCIPLES.md`](../PIPELINE_PRINCIPLES.md).

| | |
|---|---|
| **A** | Judge the artifact, never a proxy. Read the scheduler to *explain*, never to *decide*. |
| **B** | A change exists only where something forces it to run — at every call site, in the real environment. |
| **C** | Preserve what you cannot reconstruct: the data, and the evidence that explains it. |
| **D** | Bound the work, and make every loop terminate. |
| **T1** | Fail the *smallest* unit that isolates the defect — the day, not the campaign. |
| **T2** | Isolation is staging with an expiry. A verified-but-undeployed fix is an OPEN DEFECT; name the condition that releases it. |
| **T3** | Keep raw until the product is verified *and* a second copy exists. Never purge a single copy to make room. |
| **T4** | Validate a checker once per checker (known-good *and* known-bad), not once per reading. |
| **T5** | A decision binds every layer that can enforce it. Recording it in one module is not adopting it. |

> The one that keeps earning its keep is **T5**. The September deletion of the Mars station
> amended one CSV and not the script that regenerates it, so a default-argument re-init
> would have put Mars back three months later. The same shape of error is why the Moon was
> never excluded in the first place.
