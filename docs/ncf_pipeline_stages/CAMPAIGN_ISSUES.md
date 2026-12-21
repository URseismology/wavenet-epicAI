# NCF campaign (BlueHive3) — issue log and repair plan

**Authoritative copy: this file (versioned in the repo). Mirrored to
`/scratch/tolugboj_lab/wavenet_ncf/ISSUES.md` so it is readable at the point of work.**

**Scope: the BlueHive3 global FPS campaign only** — `wavenet_ncf_production` (v1) and
`wavenet_ncf_production_v2`, past and current. The South America noise packaging on
terravibranium is a different pipeline with a different codebase, different storage and a
different station set; its issues live in `TERRAVIBRANIUM_ISSUES.md` and must not be mixed in
here. Two logs, because a repair plan that spans two pipelines is a repair plan nobody can
execute.

Every issue that affects **packaged data** and therefore the eventual re-download /
re-packaging campaign. Each entry states when it was identified, what is wrong, how to
identify exactly which stations are affected, the code fix, and the repair action —
specifically whether that repair needs a **re-download** or only a **re-package**.

That last distinction is the whole point of this document: re-downloading is expensive and
re-packaging is nearly free, because raw SEED is retained. Getting the order wrong means
doing the expensive step twice.

---

## REPAIR ORDER — do this once, in this sequence

Several issues share a repair step. Running them in the wrong order means re-packaging a
station twice, or re-downloading it and *then* discovering its response was incomplete.

```
STEP 1   Re-fetch ALL station metadata with the fixed fetcher          fixes R-3, R-4
         No waveform data moves. Cheap. Must be FIRST, because steps 3
         and 4 both bake the response into the shard.
         -> gate on coverage_complete, NOT on "a file exists" (see R-3)

STEP 2   Re-verify coverage. Any station still missing channels is a
         genuine metadata gap -> R-5 decision, not a repair.

STEP 3   RE-DOWNLOAD + package the stations that are missing DATA       fixes R-1, R-2
         (truncated history, or never downloaded at all).
         One pass fixes both: daily windows AND pinning are now in the
         same code path.

STEP 4   RE-PACKAGE ONLY (WAVENET_SKIP_DOWNLOAD=1) the stations whose   fixes R-3, R-6, R-7
         raw SEED is already complete but whose SHARD is wrong
         (raw-counts channels, dead channels, rate drift).
         No network traffic. Reads retained raw SEED from scratch_work/.
```

**Do not merge steps 3 and 4 into "re-run everything".** Step 3 is bandwidth-bound and
days long; step 4 is CPU-bound and hours. Step 4 applied to a station already in step 3 is
pure waste, because step 3 re-packages as it goes.

---

## R-1 · Year-wide download windows silently truncate history

**Identified** 2026-10-02 · **Status** FIXED in code (`9844584`), data repair OUTSTANDING
· **Severity** high — affects almost every shard packaged before 2026-10-05

**Symptom.** Shards hold far fewer days than the station recorded. No error anywhere; every
result JSON reports success.

**Root cause.** The orchestrator requested a whole year per `MassDownloader.download()` call.
EarthScope returns **HTTP 502/504** on large requests (`Error: 502 : while resolving
source_ids`, service 1.1.80); MassDownloader logs these at ERROR level and continues, so the
affected intervals are simply absent. `chunklength_in_sec=86400` does not help — it chunks the
download, but the query still spans the whole window.

**Evidence** (JM.YHJB, independently proven to hold data; only window length varied):

| window | expected files | delivered | fraction |
|---|---|---|---|
| 1 day | 3 | 3 | 100% |
| 1 week | 21 | 3 | 14% |
| 1 month | 93 | 24 | 26% |
| 3 months | 276 | 60 | 22% |
| 6 months | 549 | 59 | 11% |
| 1 year | 1095 | 474 | 43% |

Measured across all shards: median depth **203 days** pre-fix. The same defect existed in v1,
worse — one call spanning decades. `2b74f3a` narrowed it to a year and was credited as a fix;
the loss merely got smaller.

**Fix.** `WINDOW_DAYS=1`, bounded to discovery's real channel epochs (`9844584`).

**Affected set.** Any shard whose station finished before 2026-10-05 ~12:11 UTC-4.
```
# stations whose result JSON predates the fix
find $ROOT/results -name '*.json' ! -newermt '2026-10-05 12:11'
```

**Repair.** STEP 3 — **RE-DOWNLOAD required.** The missing days were never fetched, so no
amount of re-packaging recovers them.

---

## R-2 · The campaign ran with no provider pinning

**Identified** 2026-10-05 · **Status** FIXED (`b615f4a` + slurm repoint), repair IN PROGRESS
(jobs `2062581`/`2062582`) · **Severity** high

**Symptom.** 557 of 1,999 stations produced no shard at all. 536 of them returned **zero bytes
with no error and no warning**.

**Root cause.** The root's `orchestrator.slurm` was generated 2026-09-30 with the code path
baked in, pointing at `wavenet_ncf_framework` — a tree containing **0 occurrences** of
`discovery_lookup` and **0** of `WINDOW_DAYS`. It also never exported
`WAVENET_DISCOVERY_MANIFEST`. `orchestrator.py` defaults that to `""` and `discovery_lookup()`
then returns `None`, so no station was ever pinned. The contradiction guard is
`if disco and download_bytes == 0`, so with `disco` always `None` it **could not fire** —
which is why the failures were silent.

**Evidence.** 0 of 2,042 job logs contained a `[discovery] pinned` line. After the fix: 296
stations pinned and 144 contradictions flagged within the first hour.

**Fix.** `master.py` bakes `CODE_ROOT` (the stable `wavenet_ncf/code/CURRENT` symlink) instead
of wherever `master.py` happened to sit at `init` time; slurm repointed and the manifest
exported.

**Affected set.** The 557 with no shard. Of those, **410 are ROUTED** (recoverable) and 147 are
not (see R-5).

**Repair.** STEP 3 — **RE-DOWNLOAD required.** Verified first: a 40-station randomised test
recovered **51%** of previously-zero-byte stations, with 40/40 logging pinning.

---

## R-3 · Incomplete responses → channels packaged in raw counts

**Identified** 2026-10-05 · **Status** FIXED in code; RESPONSES NOW IN PLACE; data repair OUTSTANDING (STEP 4 only)
· **Severity** high — silently mixes displacement and raw counts

**Symptom.** A shard contains some channels with `units='m'` and others with `units='counts'`.
Amplitudes differ by orders of magnitude. The result JSON records it honestly
(`response_ok: False`, per-channel `response_failures`), so it is detectable — but a consumer
that does not filter on `units == 'm'` will mix them.

**Root cause — two independent defects, both "two places compute the same thing and nothing
checks they agree":**

1. `fetch_station_metadata.py` **`break`'d at the first provider** that returned any channel
   with a response, and never checked that the inventory covered the channels the download
   would obtain. The download is pinned to the provider holding the waveforms and takes every
   band; the metadata fetch took whatever the first reachable provider had.
2. The metadata **time window came from a different source** than the download window —
   `metadata3/key_index_summary/station_summary.csv` rather than the discovery manifest.

And the Stage 1.5 gate counted **response files present**, not **channels covered**, so it
reported 82% healthy while 19% of packaged stations held uncorrectable channels.

**Evidence.**

| Station | StationXML had | Shard had | Failed |
|---|---|---|---|
| `TM.PANO` | BHE/BHN/BHZ | BH + HH | HHE, HHN, HHZ |
| `XL.HD25` | LHE/LHN/LHZ | HHE | HHE |
| `BL.NUPA` | BHZ only, one 7-week epoch | SHE/SHN/SHZ | all three |

**240 of 1,264 packaged stations, 410 channels.**

**Fix.** Merge inventories across **all** providers in the chain, stopping early only when the
merged set provably covers discovery's own channel list; take the window from the discovery
manifest; record `channels_wanted` / `channels_missing` / `coverage_complete` so the gate can
check coverage. Atomic XML write, since a re-fetch may run while a campaign reads the file.

**Verified** on the three stations above: all now `coverage_complete=True`, `missing=[]`.
`BL.NUPA` required merging **two** providers — direct proof the `break` was the defect.

**Affected set.**
```
# stations with at least one channel lacking a response
python3 -c "import glob,json;
print([ (json.load(open(f))['network']+'.'+json.load(open(f))['station'])
        for f in glob.glob('$ROOT/results/*.json')
        if (json.load(open(f)).get('response_failures') or {}) ])"
```

**STEP 1 IS DONE (2026-10-05).** A forced re-fetch of all 1,999 stations completed on legacy
BlueHive's `debug` partition:

| | |
|---|---|
| Re-fetched with the fixed fetcher | **1,612** (81%) |
| Got a response | 1,612 |
| **With COMPLETE channel coverage** | **1,609 — 100% of those with a response** |

Responses live in `<root>/station_metadata/` as `<NET>.<STA>.xml` plus a `<NET>.<STA>.json`
status record carrying `channels_wanted` / `channels_missing` / `coverage_complete`.

The `--force` flag had to be added first: the fetcher's resumability guard skipped any station
that already had a response, so the first re-fetch did nothing for exactly the 1,641 stations
holding the narrow XMLs it was launched to replace (790 of 1,001 tasks logged "already had a
response"). A second defect compounded it — `WAVENET_IDX_OFFSET` was applied in BOTH the slurm
wrapper and the Python, so one whole chunk asked for stations 2002-2999, found none, and
exited reporting "0 fetched, 0 already had a response". Same defect class as everything else
here: one value computed in two places with nothing checking they agree.

**Remaining repair.** STEP 4 ONLY — **NO re-download.** Raw SEED is retained and the responses
are now correct, so re-packaging alone fixes these stations.

**Live campaign:** `orchestrator.py:681` reads `station_metadata/` at the START of packaging,
so any task reaching that point after the re-fetch picks the new responses up automatically.
Stations packaged BEFORE it have the old response baked into the shard and still need STEP 4.

---

## R-4 · 358 stations have no StationXML at all

**Identified** 2026-10-05 · **Status** OPEN · **Severity** high

**Symptom.** `station_metadata/<KEY>.json` exists (a failure record) but `<KEY>.xml` does not.
Those stations can only package in raw counts, and the raw-counts guard refuses them outright
— so they produce **no shard**, or a shard entirely in counts if the guard was bypassed.

**Root cause.** Every provider in the chain failed, compounded by the same first-provider logic
and narrow window as R-3. Not yet established how many are genuine (the provider truly has no
response) versus artefacts of R-3's defects.

**Affected set.** `station_metadata/*.json` with no matching `*.xml` — 358 stations.

**Repair.** STEP 1 re-fetch will recover an unknown fraction. Whatever remains after that is a
genuine metadata gap and becomes an R-5-style decision: keep as raw counts (clearly labelled)
or exclude. **Re-count after STEP 1 before deciding.**

---

## R-5 · 147 stations are not routable at all

**Identified** 2026-10-05 · **Status** OPEN, needs a decision not a fix · **Severity** medium

Of the 557 stations with no shard, only **410** appear as `ROUTED` in the complete
1,999-station discovery manifest. The other 147 are not routed by the federator to any
provider, so no amount of pinning reaches them. Best-case recovery is 410, not 557.

**Options:** query providers directly outside the federator; accept as unavailable and record
in the delivered-network footprint; or revisit if they matter for coverage. **Not a repair.**

---

## R-6 · Dead / railed channels packaged before detection existed

**Identified** 2026-10-01 · **Status** FIXED in code, data repair OUTSTANDING · **Severity**
medium

Channels that are flat (`ptp == 0`) or pinned at a digitiser rail (2²¹/2²²/2³/2³¹−1) carry no
signal but occupy a full channel slot and will corrupt any NCF stacked from them. Detection was
added to `_raw_qc` on 2026-10-01; shards packaged before that may contain them.

**Repair.** STEP 4 — **NO re-download.** Re-packaging applies the current QC.

---

## R-7 · Off-nominal sampling rates / resample guard

**Identified** 2026-10-01 · **Status** FIXED in code, verification OUTSTANDING · **Severity**
low

Stations delivering off-nominal rates are resampled to 1 Hz; the call needed
`window='hann'` (ObsPy 1.2.2's default `'hanning'` was removed in scipy ≥1.10). Current
measurement shows **all** channels at exactly 1.0 Hz across both v1 and v2, so this may already
be fully clean.

**Repair.** Verify during STEP 4; no separate action expected.

---

## R-8 · Shards do not record which code produced them

**Identified** 2026-10-05 · **Status** OPEN · **Severity** medium — this is why several of the
issues above took days to attribute

BH3 shards carry `patch_level`, which is partial provenance. Terravibranium shards carry **empty
group attributes** — no `patch_level`, no StationXML, no coordinates — so "which script version
produced this shard" cannot be answered from the data at all, only inferred from mtimes against
script mtimes, and not at all for a shard whose packaging spanned a code edit.

**Fix (proposed).** The orchestrator should record its own resolved path and md5 into every
result JSON and as an HDF5 attribute. This is a **backstop**, not the primary control — the
directory structure should make the wrong-code mistake impossible first (see `SCRATCH_LAYOUT.md`).

---

## R-14 · Daily windows are rate-limited at scale — R-1 BLOCKED

**Identified** 2026-10-06 · **Status** DIAGNOSED 2026-10-06, compliant config verified ·
**Severity** was high

> **RESOLVED — and it was never the window.** EarthScope publishes a limit of **5 concurrent
> connections** (<https://ds.iris.edu/ds/nodes/dmc/services/usage/>). obspy's
> `MassDownloader` opens **3 per task** by default, so `--array=...%23` was **69 connections**,
> fourteen times over. The window was fine throughout.
>
> | Configuration | Connections | Outcome |
> |---|---|---|
> | `%23` x 3 threads | 69 | 20x 503, 19x 429, delivered 0.70x |
> | `%1` x 3 threads | 3 | 97% of span, 3 errors total |
> | **`%5` x 1 thread** | **5** | **zero throttling**, ~26 days/min per station |
>
> R-1 is therefore VIABLE at ~30 hours for 452 stations, not blocked. Full limits, the
> `threads_per_client` trap and how to recognise throttling in the data:
> **`PROVIDER_LIMITS.md`**.
>
> Nearly misread as "truncated days are not recoverable", which would have written off ~1.3M
> station-days on the strength of a self-inflicted configuration error.

**The R-1 validation test FAILED its own pre-committed threshold.** 20 of 20 stations
finished, 20 of 20 logged `[discovery] pinned`, so the test is valid. Median
`test_days / production_days` = **0.70x**, against a rule fixed before any result existed:
`>= 2.0 run the full repair, < 1.2 DO NOT`.

Re-downloading truncated stations with daily windows obtained LESS data than the year-window
campaign already holds.

**Root cause.** Daily windows make ~1,300 requests per station instead of ~20, and providers
throttle. `ZT.WTBG` swept 1,344 days and obtained 20; its log carries **20x HTTP 503 and 19x
HTTP 429 (Too Many Requests)** alongside 1,390 "No data available". MassDownloader logs each
rejection and continues — the same silent-loss mechanism as the original year-window defect,
reached from the opposite direction.

**So the window fix is correct in isolation and wrong at scale.** The 2026-10-02 measurement
(1 day delivers 3/3 files, 1 year 474/1095) was right about a SINGLE window and said nothing
about request RATE. Both facts are true; neither alone is actionable.

**What this invalidates.** The 1,316,822-day R-1 projection assumed truncated days are
recoverable by re-download. On this evidence they are not — at least not at daily granularity.
Do not quote that figure until a window/rate strategy is validated.

**Next step — find the window that is both complete and unthrottled.** The two measurements
bracket it: 1 day is complete but throttled; 1 year is unthrottled but 43% complete. A sweep
of intermediate windows (1, 3, 7, 14, 30 days) measuring BOTH delivered-fraction and HTTP
429/503 rate, with inter-request pacing as a second variable, is the bounded test that would
settle it. Until then R-1 stays blocked.

---

## R-16 · Some stations re-package far slower than others

**Identified** 2026-10-06 · **Status** OPEN, not investigated · **Severity** low — a slow
station is not a failed station

During the controlled STEP 4 batch, `DK.DBG` packaged ~0.5 days/min (12 of 3,700 days in 25
minutes) while the R-11 probe packaged `G.PAF` at ~53 days/min. Roughly 100x apart.

**Two candidate explanations, NEITHER verified:**

1. **Per-day cost.** `DK.DBG` carries 15 channels against `G.PAF`'s 9, so each day is simply
   more work.
2. **Response-cache thrashing.** The 512 MB LRU cap documents its own tradeoff — "the hot
   full-day nfft stays resident; only the long tail of one-off partial days is recomputed". A
   15-channel station with many distinct `nfft` values could be evicting and recomputing
   constantly. `WAVENET_RESP_CACHE_MB` is tunable if so.

**These are distinguishable by measurement:** thrashing gives a steady slow rate independent
of station size; per-day cost gives a rate proportional to channel count and sampling rate.

**Deliberately NOT fixed now** (PI, 2026-10-06). Making a production change to chase a slow
outlier mid-campaign is the behaviour principle 16 exists to prevent — there is an observed
symptom but no verified diagnosis, and the correct response to that is to log and measure
later, not to tune. Investigate with a bounded isolated test: two stations of differing
channel count at several `WAVENET_RESP_CACHE_MB` values, measuring days/min.

**It does not block STEP 4.** Correctness is unaffected: completed stations show zero
raw-counts channels and preserved day counts, and `YT.WAIS` went from 54 to 125 days because
days previously REFUSED for lacking a response now package.

---

## R-15 · Fragmented days merge non-deterministically

**Identified** 2026-10-06 · **Status** OPEN · **Severity** low — a few days per station

Two runs of IDENTICAL code on IDENTICAL raw data can produce different samples for a day
assembled from many overlapping fragments. Found while verifying the R-11 cache fix was
behaviour-preserving: 21 of 24 channels were bit-identical, and `II.ALE`'s three BH channels
differed on exactly one day index (7696 = 1991-01-21) by 0.2% relative — four orders above
float32 rounding, so real.

**Cause.** `mseed_files` comes from `os.listdir()`, which is unsorted; `files_by_day[day].append()`
preserves that arbitrary order; the day loop merges in that order. Day 7696 has **12 overlapping
fragments**, and ObsPy's overlap resolution depends on the order segments are added.

Eliminated first: partial final-day write (7696 is not last in either run), changed raw input
(zero files added in 12 h), and float32 rounding.

**Scope is small** — only days assembled from multiple overlapping fragments, a few per station.

**Fix.** Sort `mseed_files` before grouping. One line, deterministic by construction. It changes
which samples win on overlapping fragments, so it is a processing change and wants its own
isolated test, not a drive-by edit.

---

## R-13 · Stations silently skipped by the scratch-quota guard

**Identified** 2026-10-05 · **Status** OPEN, stations captured, need re-running · **Severity**
high — the failure leaves NO record

**Symptom.** `[orchestrator] REFUSING to start <KEY>: scratch at 95.2% of hard limit`. The task
exits in ~45 s having done nothing, and **writes no result JSON**. All 14 confirmed cases have
zero result records, so the station is not a "failed station" anyone can find later — it is
invisible, traceable only by grepping a log file. Same shape as R-2: produces nothing, leaves
no evidence it was attempted.

**Blocked stations** (captured to `<root>/quota_blocked_stations.txt` before logs roll):

```
AI.BELA  AK.DCPH  AT.SMY   CA.CARA  CI.CIA   CI.ISA   CI.PDM
DK.NEEM  G.CCD    G.SSB    TT.TAMR  TT.THTN  X5.CTSN  X5.NOTN
```

**Root cause — a stale calibration, not a wrong idea.** The guard refuses rather than risk a
half-written shard, which is correct. But the threshold is a PERCENTAGE of quota, and the code
comment still reads `/scratch here is quota-limited (10 TB soft / 11 TB hard)`. At 11 TB, 5%
was ~550 GB and refusing was prudent. **The real quota is 102/104 TB, so the same 5% is 4.9
TB** — far more than any station needs. A sensible guard became obstructive purely because the
filesystem grew 10x underneath it.

**Two defects, worth separating:**

1. *Calibration* — fix by configuration: `WAVENET_QUOTA_STOP_PCT` (default 95). PI, 2026-10-05:
   there is ample headroom now, and **future campaigns should be configured so this is
   non-blocking**. Raised on the R-1 rerun; the current campaign is unblocked by reclaiming
   space instead.
2. *Silence* — the guard should record the refusal where the pipeline looks for outcomes, not
   only in a log. A station that is skipped must leave a result record saying so, or it cannot
   be counted, reported or retried. This is the more important of the two and is **not yet
   fixed**.

**Space reclaimed 2026-10-05:** 1.1 TB of raw SEED from `archive/test_roots/*/scratch_work`
(superseded canary runs). Packaged shards in those roots were preserved.

**Repair.** Re-run the 14 once the threshold is raised. They need a full download — nothing of
theirs exists.

---

## R-12 · 240 ROUTED stations return no response from any provider

**Identified** 2026-10-05 · **Status** OPEN, not yet investigated · **Severity** medium

After the forced re-fetch of all 1,999 stations, **387 have no obtainable response**:

| Discovery status | Count | Reading |
|---|---|---|
| `NO_WANTED_BAND` | 145 | no channel in our bands — nothing to get, **not a defect** |
| `NO_DATA_AT_SERVICE` | 2 | same |
| **`ROUTED`** | **240** | **the real gap** — the federator says data is there, no provider returns a response |

The 240 are the only ones worth pursuing. The shape is familiar from R-2: "routed but nothing
comes back" turned out then to be our own routing, not the archive. Known contributors already
observed in the error signatures, none yet quantified for this set:

* `ValueError: The FDSN service shortcut 'nan' is unknown` — a NaN provider field is being
  formatted into a client constructor (147 manifest rows have no provider and no URL).
* `FDSNException: No FDSN services could be discovered at 'http...'` — an endpoint that is not
  a valid FDSN root.
* `ValueError: The current client does not have a station service` — an endpoint serving
  waveforms but not metadata (obspy's `USP` entry is a known case).

**Do not conclude these stations lack metadata until those three are separated out.** By
network type the overall response rate was temporary 84% / permanent 75%, so there is no
evidence operators withhold responses — the PI's hypothesis held everywhere it could be
tested (1,609 of 1,612 complete).

**Repair.** A bounded investigation on `debug`: take a sample of the 240, record which
endpoint each was tried against and why it failed, and separate our routing errors from
genuine absence. Only what survives that is a real decision about excluding stations.

---

## R-11 · Tasks OOM-killed during packaging, cause NOT established

**Identified** 2026-10-05 · **Status** SOLVED 2026-10-06 — cause found and fix verified ·
**Severity** was high, 182 stations failed

> **RESOLVED.** Cause: the same unbounded evalresp cache that OOM-killed 76 stations on
> terravibranium on 2026-09-30, never propagated to BH3. `_RESPONSE_CACHE` is a plain dict at
> `orchestrator.py:234`, keyed on `nfft` which derives from each file's own sample count, so
> partial and gap-filled days mint near-but-not-equal entries of 39-79 MB each that are never
> evicted (349 distinct `nfft` for `G.CRZF`).
>
> Verified by isolated before/after on the same three stations: `G.PAF` went from **7,163 MB
> at 2,902 days to 1,406 MB at 2,894 days** — same work, 5.1x less memory. `G.CRZF` reached
> MORE days (2,153 vs 1,910) at 1,545 MB against 7,174 MB.
>
> Output verified bit-identical on 21 of 24 channels; the 3 that differ are R-15, a separate
> pre-existing nondeterminism unrelated to the cache.
>
> The fix (byte-capped LRU, 512 MB, `WAVENET_RESP_CACHE_MB`) is ported from terravibranium's
> live script and NOT yet deployed to production.

**Symptom.** 182 tasks of the 2026-10-05 relaunch killed with `OUT_OF_MEMORY`, MaxRSS
**6.8-7.2 GB against a 7 GB limit**, after 1.5-2.3 h. The slurm wrapper then treated the kill
as a transient import race and retried the whole station four times, compounding it.

### What is VERIFIED

| | |
|---|---|
| Phase | **Packaging**, not download. 91 of 92 checkable OOM tasks wrote a day-state checkpoint **during their own run**. |
| Scales with | **History length.** 0% OOM below 500 target days · 5% at 500-1,500 · **16% at 1,500-4,000**. Median target 1,924 days for killed tasks vs 728 for completed. |
| Does NOT scale with | **Per-day cost.** OOM is *higher* for low-rate stations (15%) than 100 Hz HH/EH ones (6%) — the opposite of what response-removal cost predicts. |

So memory grows with the NUMBER OF DAYS packaged, not with the size of any one day.

### What is DISPROVEN — including my own reasoning

1. *"It dies in the download loop."* No. Checkpoints written during the run prove packaging.
2. *"Response removal on 100 Hz days."* No. Rejected by the sampling-rate test above.
3. *"The HDF5 handle is held open and its chunk cache accumulates."* No. `with h5py.File(h5_path, "a")`
   sits INSIDE the per-day loop and is opened and closed every day, deliberately, to bound
   crash damage.

**The cause is not established.** Memory grows with days packaged and nothing yet identifies
what grows.

### Measurement is CONFOUNDED by my own changes — read this before evaluating

Two speculative changes were deployed to `orchestrator.py` on 2026-10-05 **while the campaign
was running**, both resting on hypotheses since weakened:

* `RECYCLE_EVERY=365` — rebuild the MassDownloader every 365 windows.
* `del mdl` + `gc.collect()` before packaging begins.

Neither is validated. Neither can corrupt data (freeing an unused object; rebuilding a
*pinned* downloader via the factory), but both change the memory profile, so **any RSS
measurement must be split by whether the task started before or after that deploy.** Tasks in
jobs `2062581`/`2062582` span both. This is exactly why speculative fixes during production
are expensive: they cost the ability to measure cleanly.

### Why no test caught it

Every verification run used short windows or small stations, so none ever executed thousands
of day iterations in one process. The failure needs ~1,500+ days of history to appear at all,
and no test had that shape. Same family as R-1: the test and production differed in the one
dimension that mattered.

### RESOLVED: speculative changes REVERTED, baseline is clean

The two speculative changes (`RECYCLE_EVERY`, `del mdl`) were **reverted on 2026-10-05** and
the revert deployed, so repo and deployed tree now match exactly (md5 `0ed15903...`). The
verified fixes are untouched: `WINDOW_DAYS` (daily windows), `discovery_lookup` (pinning) and
epoch bounding all remain.

PI's reason, and it is the right one: the code must sit in the state that PRODUCED this
failure, or the eventual measurement has nothing clean to measure against. The earlier
confound — tasks within one job spanning two code states — ends here. Anything starting after
the revert runs the verified code.

**Known consequence, accepted deliberately:** long-history stations will keep OOMing, because
nothing now mitigates it. Those failures join the existing 182 and are re-run together. A
clean baseline was judged worth more than a speculative patch.

**If the bleeding needs stopping before the diagnosis**, use a CONFIGURATION mitigation that
leaves code untouched — raise `--mem-per-cpu` above 7G in `orchestrator.slurm`, or lower
concurrency. Configuration is trivially reversible and does not confound the measurement.
See `docs/PIPELINE_PRINCIPLES.md` §15.

### Repair

1. The 182 stations need re-running; they are failures, not partial successes.
2. **Diagnosis, after the campaign:** run one reliably-OOMing long-history station with RSS
   sampled per day and identify what grows. One job, not a campaign.
3. **Mitigation available regardless of cause:** raise `--mem-per-cpu` for long-history
   stations. Treats the symptom knowingly; the ceiling is 7 GB and consumption scales with
   days.

---

## R-10 · 108 manifest rows have no usable target

**Identified** 2026-10-05 · **Status** OPEN · **Severity** low, but it corrupts every ratio

`manifest/fps_stations.csv` has `days = NaN` for 108 of 1,999 rows. Those stations cannot be
scored for completeness, so `campaign_report.py` excludes them from every ratio and reports
them separately rather than scoring them as zero.

Found only because the denominator check was made explicit: the first version tested
`days <= 0`, and `NaN <= 0` is False, so NaN passed straight through. Exactly the shape of
error the check exists to prevent — the same family as dividing by an open-ended 2599 epoch.

**Repair.** Recompute `days` for those rows from the key index, or mark them explicitly
unknown. Until then they are counted as stations but never as a target.

---

## R-17 · Result JSON reports a different day count than the shard holds

**Identified** 2026-10-08 · **Status** OPEN · **Severity** minor · **Deferred to the
completion campaign** (PI, 2026-10-08)

`XE.ES31` reports 49 days in its result JSON and carries 47 in `_coverage`. The JSON is a
summary written by the packaging loop; `_coverage` is the data. They are two counts of the
same quantity computed in two places, which is the shape of defect this pipeline keeps
producing (see `docs/PIPELINE_PRINCIPLES.md` §12).

Not yet measured at scale — one station, found while verifying the R-1 test downloads. The
disagreement is small and in the direction of the JSON over-reporting, so any ratio built on
JSONs is slightly optimistic.

**This is resolvable** (PI): the shard is authoritative and the JSON is derived, so the fix is
to write the summary FROM `_coverage` after the shard is closed rather than from the loop's
own running tally. Until then, every completeness number must come from the HDF5 — which is
already the standing rule in "How these numbers must be produced" below.

**Repair, during the completion campaign.**
1. Measure the gap across all shards: JSON `days` vs `len(_coverage)` non-zero, per station.
2. Make the JSON a read-back of the shard, not a parallel count.
3. Re-emit JSONs for existing shards from their `_coverage` — no re-download needed.

---

## R-18 · Not every packaged day carries a full 3-component set

**Identified** 2026-10-08 · **Status** OPEN · **Severity** minor · **Deferred to the
completion campaign** (PI, 2026-10-08) · **May be irreducible**

Measured across 1,049 stations / 1,485 three-component bands / 1,128,622 operating
channel-days, with horizontal naming collapsed to slots (`1`→H1, `2`→H2, so BH1/BH2/BHZ counts
as a complete set — see the measurement note below):

| | days | share |
|---|---:|---:|
| 3 of 3 slots | 918,828 | 81.41% |
| 2 of 3 slots | 92,438 | 8.19% |
| 1 of 3 slots | 117,356 | 10.40% |

**It is not a packaging defect.** The per-station distribution is bimodal — median 0.996,
mean 0.785:

| fraction of operating days complete | stations | share |
|---|---:|---:|
| 100% | 487 | 46.4% |
| 95–100% | 116 | 11.1% |
| 80–95% | 92 | 8.8% |
| 50–80% | 142 | 13.5% |
| <50% | 212 | 20.2% |

A bug in the packaging loop would impose a roughly constant per-day failure rate on every
station and would move the median. Instead 487 stations are untouched at 100% and a distinct
~20% sub-population is chronically incomplete. That is a per-station property, upstream of
packaging — i.e. what the provider actually held.

**Two unexplained signals, not yet investigated:**
* The absent slot is most often **Z (56.9%)**, not a horizontal (H1 30.5%, H2 12.6%). That is
  seismologically backwards and does not fit "the provider is missing a horizontal". It fits a
  channel dropped at packaging for a RESPONSE reason better than for a data reason — candidate
  link to **R-12** (240 routed stations with no response) and **R-3**. Untested.
* **LH is 93.0% complete while BH is 74.2%** across 4× fewer operating days, on the same
  stations and the same download path. Again points at per-channel availability rather than
  the packaging loop.

Separately, 533 bands were excluded from the denominator entirely because they never had 3
slots packaged at all (314 one-slot, 219 two-slot). Those are stations that never had a
3-component set — a different class from a day losing one, and they must not be folded into
the same number.

**PI's framing (2026-10-08):** the day-count gap (R-17) is resolvable; this one "may or may
not be, based on provider availability". Both are reviewed during issue resolution, not now.

### Measurement note — how to get this number wrong

The first attempt grouped channels by band prefix and counted raw channels, giving 86.71%. It
was wrong in a way worth recording. Horizontals are named `N`/`E` on some instruments and
`1`/`2` on others, and a station that changed convention between epochs has **five or six**
channels in one band (BH1, BH2, BHE, BHN, BHZ). No day can carry all of them, so every one of
that station's days scored as a deficit. Collapse to the three physical SLOTS first. The
corrected figure is lower (81.41%) because the slot collapse also unions multi-epoch channels
into one row and widens the operating-day denominator — the first number was not merely
noisier, it was measuring a different thing.

Measurement script: `comp_completeness.py` (scratch run, 2026-10-08). The rule from
"How these numbers must be produced" applies: read `_coverage`, never the result JSONs.

---

## R-19 · Channels packaged in COUNTS although the response was already in the shard

**Identified** 2026-10-08 · **Status** OPEN · **Severity** medium · **Cheap to repair, and
the repair needs no provider**

Measured across all packaged shards:

| | stations | channel-days | clean (`units == m`) | not clean |
|---|---:|---:|---:|---:|
| v1 | 1,090 | 2,427,774 | 97.23% | 67,179 |
| v2 | 1,514 | 3,180,469 | 95.51% | 142,688 |

**v1 is CLEANER than v2.** That contradicts the working assumption that v1 is the buggy
campaign and v2 the fixed one. It is not a code-version effect: `patch_level` is 3 on every
shard in both. "counts" tracks RESPONSE AVAILABILITY, and v2 simply reaches more hard
stations, inheriting more of R-12's routed-but-no-response population.

### The actual defect

Sampling 40 affected stations per campaign and parsing each shard's own
`_stationxml_raw`:

| | repairable offline | channel absent from XML | in XML, no response stages |
|---|---:|---:|---:|
| v1 | 110 ch / **54,723 days** | 6 ch / 5,711 d | 1 ch / 612 d |
| v2 | 54 ch / **78,626 days** | 59 ch / 33,176 d | 4 ch / 818 d |

**~77% of non-metre channel-days have a usable response embedded in the very file that was
written in counts.** The packager had what it needed and did not apply it.

This is NOT R-12. R-12 is "no provider holds a response for this channel". This is "we held
the response and packaged raw counts anyway" — a different mechanism with a much cheaper fix,
and it was hidden inside R-12's population because both surface as `units != m`.

### Why this matters beyond the unit label

These days are **recoverable offline** — no provider contact, no re-download, no rate limit.
Any cleanup that DELETES non-metre days as "buggy" would destroy ~133k recoverable
channel-days across the two campaigns to reclaim roughly 60 GB against 42 TB of free archive
space. Repair, do not delete (`docs/PIPELINE_PRINCIPLES.md` §5).

### Repair — END-TO-END, by PI decision 2026-10-08

Offline deconvolution of the already-packaged counts data was considered and **rejected**:
that data has already been decimated and filtered, so deconvolving afterwards is not
operation-order-identical. It would probably be fine in the NCF band, and "probably fine" is
not a property to put underneath an archive others treat as correct.

**End-to-end does not mean "download everything again."** The decision is about the
processing chain, and re-packaging from raw SEED already in hand runs the identical correct
chain. Measured scope:

Scope, corrected 2026-10-09 (an earlier version checked each campaign's OWN `scratch_work`
and so wrongly reported 29 v1 stations needing a pull-back from terravibranium; v2 had
downloaded most of the same stations):

| | count |
|---|---:|
| affected stations, either campaign | 93 (v1 51, v2 70, 28 in both) |
| genuinely needing repair | **82** |
| dirty channel-days needing repair | 240,050 |
| **raw already on v2 scratch** | **84 of 93 stations** |
| needing a true re-download | **8** |

**Cross-campaign selection does not help.** It rescues 4,080 days of 244,130 (1.7%) — the
same channel is dirty in both campaigns because the same response went unapplied for the same
reason. Do not plan around that reduction.

**The running jobs are reproducing this defect right now:** 65 of the 93 are in STEP 4's
parked set and 38 are in R-1's wave lists, all being rebuilt with the unfixed code. That is
*not* a reason to patch mid-campaign (§15) — STEP 4 is recovering 225,144 days and is nearly
done, and **R-1's downloads are not wasted** because it keeps raw SEED, which turns each
station it touches into a cheap local repackage afterwards.

1. Find the call site where a response is present but not applied — grep the packaging path
   first, per §11, before theorising about provider behaviour. **This is free and should
   happen now**, in parallel with the running jobs.
2. Let STEP 4 and R-1 finish. Do not race them.
3. **Repackage 84 stations** from raw already in v2 `scratch_work/`, via STEP 4's tested
   `WAVENET_SKIP_DOWNLOAD=1` path — no new code, no network.
4. **Re-download 8 stations** R-1 will not touch: 7B.SB03, AF.IFE, BL.CANB, XA.SA29,
   XI.RIYD, YT.LPLY, Z7.LA01, ZB.MLKN.
5. Write repaired shards to a **separate tree**, never over v1/v2, so the originals stay
   retained and a bad repair is undone by deleting one directory.
6. Validation gate: the 45 station-channels packaged as counts in one campaign and correct
   metres in the other (see `stage_6_consolidation_and_archive.md`). Known-good answer, not a
   plausibility argument (§14).
7. The channels genuinely absent from the embedded XML are R-12's population and need a
   response re-fetch regardless.

**Likely connected to R-18.** A channel whose response is missing or unapplied is a candidate
mechanism for the Z-dominant per-day component gaps. Work R-12, R-18 and R-19 together;
confirming or killing that link resolves them as a set.

---

## R-21 · `aftercorr` releases array tasks IN INDEX ORDER, so one slow task idles the rest

**Identified** 2026-10-14 · **Status** **RESOLVED 2026-10-14 — impact eliminated, behaviour
unchanged** · **Severity** was low for correctness, high for throughput

> [!IMPORTANT]
> **Resolved, not fixed.** SLURM's `aftercorr` still releases in index order; that is its
> behaviour and we do not control it. What was removed is its *impact*, by restructuring the
> submission — **no code was edited anywhere**. See "How this was closed" at the end.

### What was observed

The decoupled R-1 (`r1_decoupled_launch.py`) chains packaging to downloading with
`--dependency=aftercorr:<phase1>`, so task *i* of phase 2 starts when task *i* of phase 1
succeeds. Measured 23 h into the campaign:

| | |
|---|---|
| phase 1 (download) | **377 COMPLETED**, exit 0, no failures |
| phase 2 (package) | tasks **0–197 only**, contiguous, no gaps |
| phase 2 running | **10** slots of the **50** allowed |
| phase 2 pending | **549, every one `(Dependency)`** — zero waiting on resources |
| spot check | phase 1 task 198/250/300/360 COMPLETED, phase 2 same indices `(Dependency)` |

So ~357 tasks whose dependency was provably satisfied hours earlier never ran. SLURM
advanced the pending array record `[198-736%50]` in index order rather than releasing each
task the moment its own counterpart finished. Documented `aftercorr` semantics are per-task;
observed behaviour is sequential. **Not a correctness bug — nothing was lost or
double-written — purely a throughput one.**

### Why the head of the queue was slow

The blocked tasks sat behind ten 100 Hz stations:

```
task 49   6H.FUNH  target=242  daystate=158  raw=['BH','HH']  running 21:40
task 66   YR.ED15  target=274  daystate=143  raw=['HH']       running 21:17
task 108  8W.CBHM  target=332  daystate= 48  raw=['HH']       running 18:22
task 187  YI.GROG  target=403  daystate= 81  raw=['HH']       running 13:26
```

All progressing (daystates touched within 20 min), none hung. But `8W.CBHM` managed **48
days in 18.4 h = 1,378 s/day**. The planning estimate for HH was ~50 s/day — **~25x
optimistic**. Response removal over 8.64M samples per channel-day is simply that expensive,
and these are the 13.4% of the network with no band below 100 Hz (R-20).

`6H.FUNH` also shows the second cost: its raw holds BOTH BH and HH, left over from the
pre-fix R-1 download. The R-20 port correctly packages only BH, but every day still reads
and merges both bands, so old multi-band raw stays expensive after the fix.

### The resource waste, measured — and it is far larger than the array throttle

~179 stations had finished downloading and were waiting to be packaged while 40 of 50
packaging slots sat idle for most of a day. But the array throttle was never the real
ceiling. Idle CPUs at the same moment (`sinfo -o '%P|%l|%D|%t|%C'`, 2026-10-14):

| partition | walltime | idle CPUs BH3 | idle CPUs legacy BH |
|---|---|---:|---:|
| `preempt` | 2 d | **1,805** | **807** |
| `standard` | 5 d | 396 | **1,330** |
| `interactive` | 12 h | 87 | 380 |
| `debug` | 1 h | 56 | 264 |
| **`urseismo` (OURS)** | 15 d | **99** | **73** |
| | | **~2,443** | **~2,854** |

**~5,300 idle CPUs across the two clusters while this campaign ran ~35 tasks.** Including
**172 CPUs on the five urseismo nodes we own outright**, which were 80%+ idle. CLAUDE.md says
of legacy BlueHive, in as many words, *"Do not leave it idle"* — it had 1,330 idle CPUs on
`standard` alone.

**`preempt` is the natural home for this workload and was never considered.** 2,612 idle CPUs
across both clusters, a 2-day cap that comfortably covers even the 13–21 h HH stations — and
decisively, **the orchestrator checkpoints per day**: `save_day_state()` writes the daystate
atomically after every day, so a preempted task resumes where it stopped and loses at most
one day of work. This pipeline is preemption-tolerant by construction, which is exactly the
property that makes free preemptible capacity usable, and we never exploited it.

The launcher hard-codes a single `--partition`, so even the obvious remedy was not reachable
without editing it.

**The ordering was chosen for the wrong variable.** `r1_launch.py` sorts SMALLEST TARGET
FIRST so progress is visible early — sensible when cost tracked day count. After R-20 it does
not: packaging cost is driven by BAND, not by days. LH is ~0.55 s/day and HH ~1,378 s/day, a
factor of 2,500. A 242-day HH station costs vastly more than a 4,000-day LH one, so
smallest-target-first actively front-loads the queue with the most expensive work.

**What to do next time, in preference order:**

1. **Segregate by band into separate arrays.** The selected band is KNOWN BEFORE LAUNCH —
   `station_metadata/<NET>.<STA>.json` records `channels`, and R-20's rule picks
   deterministically from it. Submit LH, BH and HH as three arrays with their own throttles
   and their own chains. An expensive HH station then blocks only other HH stations, and the
   LH array (53% of the network) drains at full width.
2. **Order within an array by ESTIMATED COST**, `days x per-day cost of the selected band`,
   not by days. Cheap stations finish early for visible progress AND stop blocking.
3. **Do not rely on `aftercorr` to parallelise.** Treat it as "roughly in order", because
   that is what it does. Where overlap matters, chunk the arrays and chain chunk-to-chunk.
4. **Spread across partitions, and default the bulk to `preempt`.** The launcher takes one
   `--partition`; it should submit the same index file to several. Packaging needs no
   network and is per-day checkpointed, so `preempt` costs nothing but a possible restart
   of one day. Reserve `urseismo` (15 d, ours) for the few stations that genuinely exceed
   preempt's 2-day cap, and use legacy BH's `standard` rather than leaving it idle.
5. **Size the ask against measured idle capacity, not against a throttle picked up front.**
   `%50` looked generous; ~5,300 CPUs were free. The throttle was chosen without ever
   looking at what was available.

**Explicitly rejected (PI, 2026-10-14):** submitting a second, dependency-free packaging
array over the already-downloaded stations. It would recover the idle slots but introduces a
second writer path over the same shards, and two writers on one station is the hazard the
whole dependency design exists to prevent. Not worth a race condition to reclaim throughput
on a campaign that will finish anyway.

**Interaction with the new BH3 `debug` partition** (56 CPUs, 1 h cap, added 2026-10-14): it
cannot absorb this work. The idle capacity here is needed by stations that run many hours
each, beyond a 1 h cap. `debug` remains a testing resource, not a packaging one.

### Correction to the cost model used above

The first analysis priced HH at **1,378 s/day**, taken from a single station (`8W.CBHM`).
Measured across **961 completed packagings**, that is a tail outlier and the median is
**18.89 s/day — a 73x overestimate**. Full distribution:

| band | n | median s/day | mean | max |
|---|---:|---:|---:|---:|
| LH | 192 | 0.44 | 1.16 | 16.97 |
| BH | 661 | 7.23 | 36.44 | **1,398.47** |
| HH | 83 | **18.89** | 107.63 | 2,474.71 |
| EH | 12 | 12.54 | 77.09 | 601.69 |

Acting on the bad figure would have been expensive: it projected one station at 3,512 h
(146 days), which no partition can hold, and would have driven a pointless redesign around
splitting stations by date range. **BH's max is 1,398 s/day**, so the expensive tail is not a
band property at all — within-band variance dwarfs between-band. Band predicts the MEDIAN
well and says nothing about the tail. Cause of the tail is unknown; a plausible candidate is
the evalresp cache keying on `nfft` (derived per-file from `npts`), which a gappy station
would miss on every day, but that is **not verified**.

### How this was closed

Four arrays, all submitted with `sbatch` parameters against the **existing**
`r1dec_pk.slurm` — it already sets `WAVENET_SKIP_DOWNLOAD=1` and resolves its station from
`sed -n "$((SLURM_ARRAY_TASK_ID+1))p" r1dec_idx.txt`, so `--array=<explicit id list>`
selects any subset. **No code edits.**

| job | array | tasks | partition | dependency | why |
|---|---|---:|---|---|---|
| 2120032 | `r1dec_dl` | 352 left | standard | none, `%5` | phase 1; the 5-connection cap lives here |
| 2140549 | `pk_X_cheap` | 227 | `preempt` | **none** | downloads already COMPLETED — the dependency protects nothing |
| 2140550 | `pk_X_exp` | 43 | `urseismo` | **none** | same, but HH/EH need the 15 d cap |
| 2140551 | `pk_Y_cheap` | 308 | `preempt` | `aftercorr:2120032` | not yet downloaded — chain retained |
| 2140552 | `pk_Y_exp` | 45 | `urseismo` | `aftercorr:2120032` | same, long walltime |

Three properties make it safe and complete:

* **One writer per station, always.** The chained phase 2 (`2120033`) was cancelled BEFORE
  any of these was submitted, and the planner asserts no task id appears in two arrays. The
  10 tasks killed mid-flight resume from their daystates, losing at most the day in hand —
  the checkpointing built for crash recovery, finally spent on purpose.
* **Nothing is orphaned.** Cancelling the chain would have left every future download
  unpackaged, waiting on a sweep somebody had to remember. The `Y_*` arrays keep the
  dependency for exactly those stations, so the campaign stays self-completing (§4).
* **Band is predicted BEFORE launch** for the `Y_*` arrays, from
  `station_metadata/<NET>.<STA>.json`, which is lesson 1 of this issue applied to itself.

**Measured effect, 5 minutes after submission:**

| | before | after |
|---|---:|---:|
| packaging tasks running | 10 | **165** |
| delivered | 1,578 days/h | **~10,400 days/h** |
| nodes in use | 1–2 | 8 |

Caveat recorded honestly: of the first 113 completed tasks only 11 produced data, because
`X_cheap` includes ~70 no-data stations (the contradiction set) that exit instantly with
nothing to package. The 11 real ones delivered 2,600 days in 15 minutes.

**Residual, deliberately not chased:** a `Y_cheap` task whose true cost exceeds preempt's
2-day cap will TIMEOUT and stop, since nothing re-queues it. The daystate survives, so the
planned completeness campaign picks it up. Accepting a known, bounded, recoverable gap
rather than adding machinery to a campaign already in flight.

---

## R-22 · Multiple location codes COLLIDE in the shard, silently discarding instruments

**Identified** 2026-10-15 · **Status** OPEN · **Severity** HIGH for the affected stations —
the product is wrong, not merely redundant

### What happens

`write_channel_day(grp, channel, ...)` keys the HDF5 dataset by **channel code alone**. A
station with the same channel at several location codes therefore writes every instrument
into the SAME dataset at the SAME absolute day index. Last writer wins, per day, silently.
The `_coverage` bitmap marks the day present either way, so nothing downstream can tell.

`BL.IPNA` is the worked example. Four location codes were downloaded — 954 raw files:

| loc | rate | sensitivity |
|---|---:|---:|
| 01 | 100 Hz | **5,296 M/S** |
| 02 | 200 Hz | 2.777e9 M/S |
| 10 | 10 Hz | 2.777e9 M/S |
| 50 | 50 Hz | 2.777e9 M/S |

A **524,000x** sensitivity spread. The packaged shard holds a single `SHZ`/`SHN`/`SHE`, and
its 87 days have a uniform RMS of 0.053-0.153 m — no bimodal signature, so one location won
consistently rather than days alternating. Against a physical ambient-noise level near
1e-6 m, the shard reads ~80,000x too large, which identifies the winner as the
badly-calibrated loc `01`. **The other three instruments' data was silently overwritten.**

### Why this exists: we introduced it deliberately

`PIPELINE_PRINCIPLES` §3 records that `location_priorities = ["", "00", "10"]` was
discarding real instruments at codes 01/02/30/31/32, so it was widened to `"*"`. That fixed
a real data-loss bug. The DOWNLOAD redundancy was an accepted trade; the SHARD-LEVEL
collision appears never to have been noticed. So the answer to "how did we fix this before"
is that we did not — we caused it while fixing something worse.

### Scope, measured

**10 of 146** Brazil stations have more than one location code on their selected band:
`BL.IPNA` (4), `BL.BSFB` (3), and `BL.PMNA`, `BL.BSCB`, `BL.IGAB`, `BL.PCBA`, `NB.SBBR`,
`BL.CS6B`, `BL.PACB`, `BL.GNSB` (2 each). The other 136 are single-location and unaffected.
The same question should be asked of the FPS global corpus, where it has not been measured.

### Options, none free

1. **Key the dataset by `LOC.CHA`** when location is non-empty. Removes the collision,
   keeps every instrument, costs a schema change that every consumer must follow.
2. **Extend `select_lowest_rate_band` to pick ONE location** as it already picks one band —
   by component count, then days, then code. Removes collision AND download redundancy,
   discards an instrument, but as a deliberate recorded choice rather than a silent
   overwrite. Smallest change, consistent with the function's existing design.
3. **Per-station `WAVENET_LOCATION_PRIORITIES`.** Not supported — the variable is global,
   and a fixed global list is exactly what caused §3's data loss.

Option 2 is the recommendation. Whatever is chosen, the 10 stations above need repackaging,
and `BL.IPNA`'s current shard must not be used.

### Related

`BL.IPNA`'s sensor is an **L4C — a 1 Hz short-period geophone**, so even correctly
deconvolved it cannot contribute to 10-40 s ambient noise: its response rolls off as f^2
below 1 Hz and our chain highpasses at 1/3600 Hz. Band code is also an unreliable proxy for
rate here — its `SH` channels run at 10, 50, 100 and 200 Hz, where SEED reserves `S` for
10-80 Hz. **Sensor class and true sample rate belong in the shard metadata** (PI,
2026-10-15), so a consumer can exclude short-period instruments without re-reading
StationXML.

---

## R-23 · Merging inventories across providers duplicates channels; obspy "returns first"

**Identified** 2026-10-15 · **Status** OPEN, latent · **Severity** medium — no harm proven
yet, but the failure mode is silent

R-3's fix merges StationXML from every provider in the chain until coverage is complete.
It never DE-DUPLICATES, so a channel held by several centres appears several times.

`BL.IPNA`, fetched from four providers (`rsbr.iag.usp.br`, `seisrequest.iag.usp.br`,
`service.earthscope.org`, `IRIS`), carries **48 channel entries for 21 distinct channels**.
obspy then warns on every lookup:

```
UserWarning: Found more than one matching response. Returning first.
UserWarning: Found more than one matching channel metadata. Returning first.
```

**3 of 12 duplicate groups carry DIFFERENT stage counts** — the same channel, same location,
same epoch, described with 3 stages by one provider and 2 by another. Here all copies agree
on overall sensitivity so nothing was mis-deconvolved, but "returning first" means the
provider that happened to be merged first silently decides the response. Where centres
genuinely disagree, that is a correctness bug with no symptom.

**Repair.** De-duplicate on `(network, station, location, channel, start_date, end_date)`
after merging, and when copies conflict prefer the most complete response rather than the
first seen. Until then the warning is the only signal, and it is not recorded anywhere.

---

## R-24 · A station can package perfectly and still be physically impossible

**Identified** 2026-10-15 · **Status** GUARD DEPLOYED (Brazil driver), orchestrator
unchanged · **Severity** high — it defeats every structural check we had

`BL.IPNA` packaged with `units='m'`, 1 Hz, correct epoch, full schema attrs, single band,
92 days, `response_ok` true — and reads **0.08 m of ground displacement**, where ambient
noise at 10-40 s is around 1e-6 m.

**Cause, and it is NOT ours.** Its StationXML declares the digitiser stage as
`gain=1 V -> COUNTS`, where a real 24-bit digitiser is ~4e5 counts/V:

```
stage 0  PolesZeros    gain=165.5  M/S -> V     (L4C geophone)
stage 1  PolesZeros    gain=32     V   -> V     (amplifier)
stage 2  Coefficients  gain=1      V   -> COUNTS   <- wrong by ~5 orders
                            overall = 5,296 M/S
```

Against 2.777e9 M/S at the same station's other locations. Deconvolution divides by 5,296
instead of ~2e9, so amplitudes come out ~400,000x too large. **No location choice, re-fetch
or re-download corrects this** — the metadata is wrong at source.

**Why it matters beyond one station.** Every check this pipeline had asks whether the
PROCESS succeeded. None asked whether the ANSWER was physical. A calibration defect passes
all of them, and would have entered the archive as ordinary data.

**Guard.** The Brazil driver's verify step now computes the median daily RMS over 7 days
spread across the record and refuses the station if it falls outside **1e-10 .. 1e-3 m**.
Deliberately wide: a blunder detector, not a quality metric. Tripping it **RETAINS the raw**
rather than failing the station, because the waveforms are fine and only the calibration is
not — a later re-package with corrected metadata can still recover it.

Verified against the driver's own extracted verify block: `BL.IPNA` -> `AMPLITUDE:0.0736`,
`BL.BB22B`/`BL.CAPB`/`BL.BEB9A` -> `OK`, and the R-22-fixed copy of `BL.IPNA` still
`AMPLITUDE:0.0722`, confirming the guard is independent of the location fix.

**Outstanding:** the guard lives in the Brazil driver only. The BH3 orchestrator has no
equivalent, so the global corpus has never been checked for physically impossible stations.

---

## R-25 · A task that no-ops on the quota guard records COMPLETED, and the re-queue sweep believes it

**Identified** 2026-11-18 · **Status** FIXED and deployed · **Severity** high — the campaign
reported itself finished with 302 stations unpackaged

`requeue_sweep.py` selected work by each task's last `sacct` state, re-queueing anything in
TIMEOUT/FAILED/NODE_FAIL/PREEMPTED/CANCELLED. On **2026-11-17 ~09:24**, 73 re-queued tasks
started while scratch sat above `WAVENET_QUOTA_STOP_PCT`. Each orchestrator did exactly what
it was designed to do — stopped itself in ~30 s — and **exited 0**. SLURM recorded
`COMPLETED` for all 73.

From that moment the sweep was blind. It ran hourly through the night, correctly under the
96% threshold from 10:41 onward, and reported **"nothing to re-queue"** every time. Counting
shards on disk instead:

| index file | tasks | packaged | unfinished |
|---|---:|---:|---:|
| `r1dec_idx.txt` | 737 | 469 | 268 |
| `step4_retry_idx.txt` | 52 | 19 | 33 |
| `step4_refetch_idx.txt` | 12 | 11 | 1 |
| | | | **302** |

**Why it is worse than an ordinary bug.** This is the tool written to enforce §4 ("a fix is
not deployed until something forces it to run") failing in exactly that way. A clean exit
having done nothing is indistinguishable from success in the scheduler's record, so the
scheduler's record cannot be the authority on whether work happened. The guard that prevents
the no-op and the selector that detects it were reasoned about separately; the no-op's
*footprint in sacct* was never considered.

**Fix.** Selection now reads the product: a task is unfinished **iff its station has no shard
on disk**. `sacct` is still queried, but only to report how many of the re-queued tasks it
believed had COMPLETED — the size of the false-success population. Validated by an
independent census written from the opposite direction: both found exactly 302.

**Second defect found while fixing the first.** All three launches the sweep manages run
`WAVENET_SKIP_DOWNLOAD=1` — they package from raw on scratch and never contact the provider.
Only **176 of the 302** still had raw; the drain had not touched them (the inspector purges
only verified stations), they had simply never downloaded. Queueing the other 126 as
packaging tasks would have produced 126 guaranteed failures, re-submitted hourly forever. The
sweep now checks for raw and reports those separately instead.

**Resolution, 2026-11-18:** 176 packaging tasks launched on legacy BH (`31558286-8`,
confirmed doing real discovery/pinning, not guard no-ops); the 126 needing raw launched as
the download half on BH3 `urseismo` (`2477761`, `%5` per `PROVIDER_LIMITS.md`, 15-day cap —
`standard`/`preempt` would kill multi-day transfers). No dependency chain between them: the
raw-aware sweep queues each station for packaging as soon as its raw appears, which survives
a download task dying.

**Generalisation for the principles doc:** *the scheduler's exit status describes the
process, never the product.* Any check that asks "did the job finish?" instead of "does the
artifact exist?" will eventually be satisfied by a job that finished without doing anything.

---

## R-26 · The re-queue sweep did not recognise its own job names, and 106 stations were packaged concurrently

**Identified** 2026-11-20 · **Status** FIXED (cause) + GUARDED (structurally) · **Severity**
critical — the only confirmed shard corruption of the campaign

`requeue_sweep.py` submits under `-J sweep_<script stem>`, e.g. `sweep_r1dec_pk`. Its
liveness check tested live job names against the ORIGINAL launch prefixes (`pk_`,
`r1dec_pk`, `s4_retry`). **`"sweep_r1dec_pk".startswith("r1dec_pk")` is False**, so every
hourly pass re-queued tasks that were already queued.

Three overlapping arrays accumulated (`31558288`, `31558466`, `31560940`): **286 queued
tasks covering 101 distinct task IDs**, and among those actually RUNNING, 79 tasks for **32
distinct stations** — up to 3 orchestrators writing one shard at once. Across all three
arrays, **106 stations** had concurrent writers.

**Why nothing caught it.** The schema has always assumed one writer per shard —
`inspector.py` says so outright: *"the only writer of a shard is that station's own
orchestrator."* Nothing enforced it. `orchestrator.py` imported only `scratch_quota` from
`lockutil`; there was no per-station lock.

**Damage, measured by opening every affected shard:**

| | n |
|---|---:|
| structurally fine | 82 |
| never completed (no shard) | 19 |
| `units=counts` | 4 |
| **unreadable** | **1** |

`AC.VLO` — `RuntimeError: Unable to get group info (bad symbol table node signature)`. An
HDF5 structure destroyed mid-write.

> An earlier pass of this check also reported ~20 shards with "RAGGED coverage". That was a
> **false finding**: per-channel `_coverage` lengths are ragged BY DESIGN in schema v2.
> Principle 14 inside the damage check itself.

**Fix 1 — the cause.** `sweep_job_name()` is now a single function used by both the liveness
check and the `sbatch -J`, so the two cannot drift apart again. Verified by running the
sweep twice back-to-back: the second pass correctly found nothing to do.

**Fix 2 — the invariant.** `lockutil.acquire_station_lock()` makes concurrent writers
impossible at the point of the write, whatever submitted the job. Not PID-based:
`acquire_singleton_lock` compares PIDs, and PIDs are per-node, so a lock written on
`bhd0045` collides with unrelated PIDs elsewhere. Identity is `SLURM_JOB_ID|cluster|host|pid`,
and a lock is stale only when `squeue` says its job is gone.

Two failure modes were found and closed during testing rather than in production:
- **Cross-cluster false reclaim.** Downloads run on BH3, packaging on legacy BH, sharing one
  filesystem. A BH task looking up a BH3 job id finds nothing and would "reclaim" a live
  holder. A holder on another cluster is now always treated as alive.
- **`squeue` not on PATH.** Under `--export=NONE` a job can start without the SLURM bin dir.
  The first LIVE test died with `FileNotFoundError` instead of refusing. Unable-to-verify now
  means REFUSE. *This patch reached production only on 2026-12-04 — the crash-prone version
  ran for two weeks.*

Verified: 10/10 isolated cases pass, plus a live two-task test on one station (`31570768`
acquired and ran, `31570769` was stopped).

**Resolution of the 5 bad shards.** Quarantined (moved, never deleted) to
`packaged_h5/_quarantine_r26_*`, with raw SEED present for all five so no re-download was
needed. On rebuild:
- `AC.VLO` → **repaired**: readable, 9 channels, `units='m'`, 2.6 GB.
- `5C.IL17`, `5G.D10`, `6K.BRIO`, `YD.3H07` → **still `units=counts` after a clean rebuild
  from raw.** So these were never R-26 damage: re-packaging cannot fix them, which confirms
  them as genuine **R-19** cases needing the response repair. They remain open under R-19,
  not closed here.

---

## R-27 · The sampling-rate jitter fix was applied to the incoming trace and not to the comparison

**Identified** 2026-12-05 · **Status** FIXED, VERIFIED, and **DEPLOYED 2026-12-05** (PI) ·
**Severity** high — the largest recoverable data loss currently known, and half the reason the
packaging campaign cannot converge

**9,877 station-days are refused across 8 stations, every one for `sampling_rate mismatch`.**

| relative difference | channel-days | verdict |
|---|---:|---|
| ≤ 5e-06 | **7,221** | float epsilon, the SAME rate — recoverable |
| 8.0e-03 | 709 | genuine rate change — correctly refused |
| 5.4e-02 | 8,245 | genuine rate change — correctly refused |

Worst: `II.KAPI` 5,839 · `XA.S14` 1,733 · `XA.S16` 1,541 · `BL.TRMB` 423 · `YS.PL70` 286 ·
`II.RAYN` 31 · `RM.DLV` 23 · `GE.PSZ` 1. The epsilon class is ~5,900 recoverable station-days,
almost all in `II.KAPI`, a GSN station.

**The fix already existed.** Commit `96e2dea` (2026-09-28, *"Fix silent data loss from float32
sampling-rate jitter — II.NIL lost 591 of 4867 days"*) added `canonical_sampling_rate(sr,
rel_tol=1e-4)` and applied it to the incoming trace. Its own commit message named the line it
did not fix:

> write_channel_day's own **1e-6 ABSOLUTE tolerance** is tripped by the larger end of the same
> jitter.

`build_master_h5.py` still compared `abs(ds.attrs["sampling_rate"] - sampling_rate) > 1e-6`.

**Why canonicalising the input alone cannot work.** The *stored* `ds.attrs["sampling_rate"]` of
any shard written before the fix keeps its legacy jittered value for ever. `II.KAPI` stores
`0.999998664855957`; days now arrive canonicalised to `1.0`; `|Δ| = 1.335e-6`, just over the
threshold. Refused, every run, permanently — and because a refused day is deliberately **not**
marked done (PATCH 2, so a resubmit retries it), the same ~2.6 h of preprocessing is repeated
every hour to produce the same refusal. This is the direct cause of half of R-28.

**Fix.** `canonical_sampling_rate` moved into `build_master_h5.py` as the single definition,
imported by `orchestrator.py`, and applied to **both sides** of the comparison — the same
shape as R-26's `sweep_job_name()`. Verified against real and synthetic pairs: all four
observed jitter cases collapse to `1.0` and are accepted, while `1.008065`, `0.946429`,
`1.0/2.0`, `20.0/40.0` and `1.0/1.001` all still correctly refuse.

**Deployed 2026-12-05** on the PI's decision, with the campaign quiesced and **no PENDING array
tasks** — the 20 running tasks had already imported their modules, so none could pick the
change up mid-flight. Rollback copies kept as `*.pre_r27_20261205`.

| file | before | after |
|---|---|---|
| `rover_download/build_master_h5.py` | `610662c8…` | `a2595458…` |
| `production/orchestrator.py` | `9a878316…` | `5cdc489f…` |

**Verified on the deployed artifact, not the file.** `test_r27_deployed.py` drives the real
`write_channel_day` on a real HDF5 through the real import chain in the real conda env
(principle 9). Nine cases, all correct: the `II.KAPI` pair and three other observed jitter
pairs are now written; `0.946429`, `1.008065`, `1.0/2.0`, `20.0/40.0`, `1.0/1.001` still
refused.

**Still owed.** The fix stops NEW refusals only. The ~5,900 already-refused station-days are
realised only by re-packaging those 8 stations, which is a campaign action and is deferred to
issue-testing with R-28.

---

## R-29 · 241 stations cannot be repaired from anything we hold

**Identified** 2026-12-05 · **Status** RECORDED, deferred by PI to issue-testing · **Severity**
medium — bounded and known, but it is the hard floor on what local compute can deliver

Every outstanding repair (R-19, R-22, R-27, D-2) is a **re-package**, and a re-package needs
raw SEED. A census of all 1,999 manifest stations against the merged raw registry and each
product's own `_exclusions` (`unrepairable_census.py`, table at
`stage6/unrepairable_census.csv`):

| | n | route |
|---|---:|---|
| nothing needed | 1,405 | — |
| re-package from raw | 353 | local compute only, no provider contact |
| **BLOCKED — no raw anywhere** | **241** | **re-download is the only route** |

The 241, by what is wrong: **218** never packaged · **16** R-22 location collision · **6**
every channel failed admission · **1** R-19 `units=counts`.

**Why these are categorically different.** They are not "slower to fix". Re-downloading is
capped at 5 concurrent connections (`PROVIDER_LIMITS.md`) and recovers only ~0.70x of what a
held copy gives, because daily windows draw throttling and `MassDownloader` drops the
throttled intervals silently. So this is a different operation, with a different throttle and
a lossy result, and it must be scheduled as a download campaign rather than swept up in a
repair pass. Queueing them for packaging buys guaranteed failures — the mistake R-25 caught
once already.

**Corrected while counting.** R-22 affects **206** stations, not the "~53" the Stage 6 plan
assumed — 190 repairable from raw, 16 in the blocked set. That makes the R-22 re-packaging
roughly 4x the job it was scoped as, and the largest outstanding repair item.

**Generalisation:** this is **principle 12** for the sixth time — *a fix applied at one call
site is not applied*. Canonicalisation is a property of the COMPARISON, not of the input; a
normaliser applied on only one side of an equality test normalises nothing.

---

## R-28 · The re-queue sweep has no terminal state, and re-packages 228 finished stations for ever

**Identified** 2026-12-05 · **Status** DIAGNOSED, not fixed · **Severity** high — consumed all
five `urseismo` nodes and delivered zero new stations

Measured on 2026-12-05: the hourly `sweep_cron` re-queued **45–47 `r1dec_pk` and exactly 18
`step4_retry` tasks every hour for 24 hours with no downward trend**, and the same station
names each time. **0 new stations completed that day** (25 shards written, all re-writes)
against ~3.5/day over the preceding 12 days, decaying. Scratch rose 89.39% → 91.55% of hard.

**Cause (a) — the done-test reads a flag that means something else.** `orchestrator.py` sets
`package_ok = n_days_processed > 0` — *"did this run add a day"*, not *"is the shard
complete"*. Days already packaged are skipped via the `done_days` checkpoint, so a **finished**
station reports `package_ok: false` on every later run. `requeue_sweep.py` defines done as
`package_ok AND shard on disk`, so **228 shards exist on disk with no `package_ok` result and
can never satisfy it**. They are mostly giants (`II.KAPI` 35,370 channels, `BL.RCLB` 24,796),
so they hold nodes for days each and starve the 288 genuinely unpackaged stations.

The sweep guarded the *opposite* direction explicitly — its comment reads *"a result can claim
success while the shard is absent"* — and not this one.

**Cause (b) — deterministic refusals retried for ever.** 18 stations fail with `refusing to
package … in raw counts: NO instrument response available` (R-19 family), plus R-27's refused
days. Retrying cannot change either outcome.

**R-25 saw this exact hazard and fixed one cause of it.** From that entry:

> Queueing the other 126 as packaging tasks would have produced 126 guaranteed failures,
> **re-submitted hourly forever**. The sweep now checks for raw and reports those separately.

It needs a **retry budget and a quarantine list**, not a third special case.

**Not R-26 recurring.** Checked for duplicate array tasks — none — and `sweep_job_name()`
correctly matches the sweep's own `sweep_` names.

**Action taken 2026-12-05 (PI approved):** campaign quiesced for Stage 6 — `sweep_cron`
`31675207` held on legacy BlueHive, running tasks left to finish, raw untouched. Reversal in
`wavenet_ncf_production_v2/QUIESCED_FOR_STAGE6.txt`.

### CROSSING RECORDED — 2026-12-06, PI decision: ship with the gate open

The Stage 6 release gate (STAGE6_HANDOFF §1) names three conditions, and **condition 2 is
NOT met**: `stage6_staleness.py` exits **1**, with 13 stale stations and 1 missing
(KZ.OTUK). The PI chose to ship 6C anyway. Per PRINCIPLES.md a rule may be crossed when the
crossing is recorded, so this is the record.

**What is being crossed, exactly.** Condition 2 exists because 6C is a tagged snapshot and
wants the corpus to hold still while it checksums. It cannot be met here: 13
`sweep_r1dec_pk` tasks on legacy BlueHive hold **15-day** walltimes with only 2–5 days
elapsed, and they append to 13 consolidated stations continuously. Waiting is unbounded —
the measured rate (KZ.OTUK: 322 checkpointed days in 22 h) suggests they could run to
~2026-12-18.

**Why this is safe to cross, and it is not a shrug.** The exposure is bounded, recorded,
and self-correcting:

- **13 of 1,711 products (0.76%)** are a snapshot of a shard that is still growing. No data
  is wrong; those stations simply hold fewer days than they eventually will.
- Every one is flagged `stale = true` in `stations.parquet`, with `src_*_mtime` and
  `product_mtime` recorded, so a consumer can see exactly which stations are behind and by
  how long. The gap is published, not hidden.
- The archive is built **incremental and additive** (see §4 6C). The next sync diffs
  `product_sha256` against the archive's own index copy and re-ships only what changed, so
  these 13 are corrected by replacing 13 files — not by re-shipping 2.05 TiB.

**What is NOT crossed:** conditions 1 and 3 are untouched, and `sweep_cron` stays HELD.
This crossing authorises a release with a known, published staleness set. It does not
release the cron, and R-28 still has no terminal state.

---

## R-30 · 22 stations lost their ONLY raw copy today, by an unidentified mechanism

**Identified** 2026-12-05 · **CLOSED 2026-12-06, cause identified, NO DATA WAS LOST** ·
**Severity, revised** low — the raw was archived, not destroyed; the defect was in the
MEASUREMENT, not in the pipeline

> [!IMPORTANT]
> **RESOLUTION 2026-12-06 — read this before the original entry below.**
>
> **All 25 stations' raw is intact on terravibranium**, at
> `/RAID6/lab_archive/wavenet_ncf_raw_seed/v2/<NET>.<STA>`, totalling **21.0 GB** against
> the 20.96 GB this entry recorded as lost. Verified by opening the directories and
> counting files and bytes, not by reading a registry (principle A). `XO.WD54` holds 42
> files / 0.47 GB on terra against the 42 files / 509,067,264 B its own repack log read
> from scratch — the same data, moved.
>
> **It is 25 stations, not 22.** `ON.RIB01`, `ON.VAS01` and `OV.CCOL` belong to the same
> population and were missed because they were not single-copy by the registry's reckoning.
>
> **WHAT DID IT: a detached `inspector.py` running on the BlueHive3 LOGIN NODE for 18 days
> 20 hours**, started 2026-11-17 as
> `setsid nohup ... inspector.py --poll-interval 300 --archive-host tolugboj@terravibranium
> --archive-root /RAID6/lab_archive/wavenet_ncf_raw_seed/v2 ... & disown`. It did exactly
> what it is built to do, and did it correctly: rsync the station's raw to terravibranium,
> verify the remote copy by file count AND byte total, and only then free the local copy —
> clause T3, enforced in code. Its own log says so per station:
>
> ```
> [inspector] XO.WD54 -> archived to tolugboj@terravibranium...:/RAID6/.../v2/XO.WD54 and freed locally
> [inspector] XO.WD54 -> verified (patch_level=3) + purged
> ```
>
> Log: `wavenet_ncf_production_v2/logs/inspector_poll.log`. **Gracefully stopped 2026-12-06**
> (PI instruction) by placing `state/STOP`, which the poll loop checks BETWEEN passes so an
> in-flight rsync always completes; the file records why and how to restart it.
>
> **THE ENTRY BELOW EXONERATES THE INSPECTOR. THAT WAS WRONG**, and the reason it was wrong
> is the lesson: the check was `sacct` by job name, and **a detached login-node process is
> in no scheduler's records at all**. It never appeared in `squeue` or `sacct` on either
> cluster, which is why three separate investigations ruled it out.
>
> **HOW THE "LOSS" WAS MANUFACTURED — two snapshots, different times, differenced as if
> they were one.** `raw_seed_terravibranium.csv` was written **2026-12-05 06:56**. The
> inspector added these 25 directories to terra at **17:42 the same day** (the parent
> directory's own mtime says so; `rsync -a` preserved the inner files' original
> 2026-09-30/10-02 timestamps, which is why they look older than they are). The diff
> therefore compared a BlueHive scan taken AFTER the archive against a terravibranium scan
> taken BEFORE it, and read the gap as destruction. Terra's v2 tree holds **541** station
> directories; the registry credits it with **516**. The 25 missing rows are exactly this
> population.
>
> **PRINCIPLE VIOLATED: A — "judge the artifact, never a proxy for it", including its own
> clause "read the scheduler to EXPLAIN, never to DECIDE".** Both halves were broken in one
> finding: raw holdings were decided from a stored CSV instead of from the hosts, and "what
> is running" was decided from `sacct` instead of from the process table. This entry's own
> closing note had already guessed the first half ("these 22 may well have been gone before
> the purge ran, with the stale CSV simply still listing them") — the guess was right and
> was filed under "also", beneath a conclusion already written as fact.
>
> **WHAT CHANGED SO IT CANNOT RECUR**, because a lesson in prose is not a forcing function:
> `live_jobs.py` now enumerates BOTH clusters' queues AND both login nodes' process tables,
> and the Stage 6 handoff's live-jobs gate calls it instead of naming `squeue`.
>
> **Consequence for R-29/D-9:** these 25 are NOT in the blocked population. They hold raw
> and can be re-packaged offline. More generally the registry UNDERCOUNTS terra, so other
> stations currently filed as "no raw anywhere" may also be holdable — re-scan before
> planning any download campaign.

### Original entry, 2026-12-05 — kept because the reasoning is the lesson

**Identified** 2026-12-05 · **Status** OPEN, cause unknown · **Severity** medium — no data
lost (all 22 are packaged), but 21 GB of single-copy raw is gone and those stations can
never be re-packaged offline

Found by diffing the raw registry before and after the tier-1 purge. 22 manifest stations
that held raw on BlueHive scratch hold none anywhere now:

`1D.FOWL` `3H.G08` `3H.G27` `3K.NIKI` `5A.KIMBE` `8A.KONI` `DT.SWU` `GB.LAWE` `KW.MIB`
`M8.MOGAR` `MM.MDY` `NJ.TORO` `PM.PMOZ` `XA.S14` `XA.S16` `XL.HD68` `XL.HD72` `XO.WD54`
`XO.WD67` `YT.MA06` `YT.MRTP` `ZU.GGIL` — 20.96 GB, every one of them single-copy.

**The purge is exonerated, and this is how that was established** rather than assumed:

- none of the 22 appears in `purge_candidates.txt`, `purge_tier1.txt` or either purge
  journal; `KW.MIB` was classified `KEEP_INFLIGHT` precisely because the re-package was
  touching it;
- the purge journal records exactly 202 removals totalling 4,551.3 GB with 0 errors;
- an artifact check confirmed 0 of 324 tier-1 directories survive and nothing else was
  touched.

**What is NOT known:** what removed them. Ruled out by inspection — `orchestrator.py`
contains no removal code at all (`rmtree`/`os.remove`/`rmdir` do not appear);
`step4_repackage.py` parks shards and results, never raw; `inspector.py` does remove raw
but only after rsyncing to terravibranium and verifying file count and byte total remotely,
and **no inspector job ran on either cluster today** (`sacct` by job name).

**Consequences, and they are not symmetric:**

- No data is lost *today*: all 22 have a packaged shard. That is rule 6's intended end
  state — purge after the product is verified.
- But the inspector's ARCHIVE step was skipped, so unlike a proper inspector purge there is
  no terravibranium copy. These 22 are now in R-29's blocked population: any future R-19 or
  R-22 repair on them needs a re-download, not a re-package.

**A second lesson, cheap and worth keeping.** `raw_seed_kept_at` in a result JSON is
`result["raw_seed_kept_at"] = work_dir` — a path string assigned unconditionally, never an
existence check. It reads like evidence that raw was retained and is not. It misled the
II.NIL diagnosis earlier the same day before misleading this one.

**Also:** the relief plan was built from a `raw_seed_bluehive.csv` scanned in a PREVIOUS
session. These 22 may well have been gone before the purge ran, with the stale CSV simply
still listing them. Re-scan the registry immediately before planning any purge, not merely
after executing one — clause T3 depends on the registry being current, and a plan built on
a stale one is a guess wearing a number.

---

## R-31 · A 24 h window is ONE SAMPLE longer than a day, and `build_windows_day` silently returned a CONSTANT

**Found** 2026-12-10, by Stage 9 — the first thing on this project to ask for `n = 86,401`.
**Severity** latent for every shipped product, fatal for anything that asks for 24 h.
**Status** FIXED. `stage8_engine.build_windows_day` now refuses. Stage 8 selftest 18/18
(job 2730356). No Stage 8 product is affected: its production `n` is 21,601.

The reference convention is `n = hours*3600 + 1` (`prepare_data.build_windows` uses an
inclusive `pts_begin:pts_end`). So a "24 h" window asks for **86,401 samples and a day holds
86,400**. The overrun branch

```
if e > spd:
    b, e = spd - n, spd        # b = 86400 - 86401 = -1
out[i] = x[b:e]                # x[-1:86400] is ONE element
```

assigns a single element into an 86,401-sample slot, and numpy **broadcasts** it. Every 24 h
window was a constant equal to the day's last sample.

**Why it is worse than an empty result.** A constant has a flat, real, positive spectrum, so
the coherency comes out frequency-independent and its inverse transform is a **delta at lag
zero** — an EGF with no wavetrain at all. Stage 9's FTAN read those near-delta rows as a
*perfectly sharp ridge* and its objective ranked 24 h as the best window in the corpus. The
verified instrument disagreed by a factor of 15 on the same stacks:

| pair | engine `_snr_at`, 12 h | 24 h |
|---|---|---|
| CH.SLE–GE.RGN, 826 km | **220.0** | 14.0 |
| G.SSB–G.TAM, 2,502 km | **144.8** | 6.2 |

**Why nothing caught it.** Stage 8's selftest asserts this function against the reference at
**3/4/6/8/12 h only** — `n` = 10,801 / 14,401 / 21,601 / 28,801 / 43,201, all comfortably
inside a day. The guard that existed (`win <= spd`) tests `win = n - 1`, which is exactly
86,400 at the failing `n`: the off-by-one was in the guard as well as in the slice.

**The fix refuses rather than repairs**, because the right answer is not a shorter window —
it is that **24 h is already a cross-day window** and cannot be built from one day at all.
That is now a stated consequence rather than a silent one, and it decided Stage 9's
cross-day question outright.

**The general lesson, and it is rule 19.** The defect was found by comparing a new instrument
against an already-verified one, after the new instrument produced a *spectacular* result.
A result that is surprisingly good deserves the same scrutiny as one that is surprisingly
bad — more, because nobody goes looking.

---

## R-32 · "Resolved" is not monotone in path count, so R25 publishes two different cell counts for the same band

**Found** 2026-12-21, by Stage 13 — the first thing to need an R25 baseline to measure a
*marginal* gain against.
**Severity** no corrupt data; a wrong baseline would have mis-ranked every candidate station,
and the gap is 160 cells on 415 — 39%.
**Status** EXPLAINED and COMPILED. `stage13_scan._reconcile` reproduces R25's number from
R25's own `crossings.parquet` and asserts it against `illumination_table.csv` at run time
(job 2901088: "this MATCHES R25's illumination_table.csv at the widest cut (415)"). The two
can no longer drift apart silently.

At 10–20 s, R25 reports **415** resolved cells in `illumination_table.csv` and **575**
`robust` in `cell_class_summary.csv`. Both are correct and they answer different questions:
415 is "resolved using every path that carries the band"; 575 is "has a finite `X_min`" —
resolved at *some* distance cut. Figure 4 paints the second.

The 160 cells in between resolve at a short cut and **lose it when the long paths return**:

```
cut 1000 km -> 226    1000->2000: lost 67, gained 179
cut 2000 km -> 338    2000->3000: lost 90, gained 155
cut 3000 km -> 403    3000->4000: lost 23, gained  35
cut>=4000 km -> 415   resolved at ANY cut: 575
```

Measured on R25's own per-cell table, the failing gate at the full-path state is
**`A < 0.6` for 160 of 160** — never `n` (median **148** paths against a threshold of 10),
never the gap (zero violations). At their own `X_min` cut those cells had `n = 37` and
`A = 0.706`; the long paths took `A` to **0.497**.

The mechanism is structural, not a bug: adding paths can only raise `n` and can only shrink
the largest gap, so **`A` is the only gate that moves both ways**. Long paths arrive bunched
in one azimuth family and raise the weighted resultant.

**What it changes.** A new station adds paths, and paths can *un-resolve* a cell, so a
candidate must be scored on cells won **minus** cells broken. It is not hypothetical: in the
first 25 picks every one breaks cells (RU.KLMR wins 14 and breaks 5). `ranking.csv` carries
`cells_won` and `cells_broken` as separate columns and the greedy orders on the net.

**And a caveat on a figure already delivered.** Figure 4's green means "resolvable at the
right distance cut", not "resolved". 160 of its 575 green cells at 10–20 s are not resolved
by the corpus as it stands. The figure is right and its caption says `X_min`; this is logged
because the two readings sit one column apart in the same directory and the first use of
them took the wrong one.

---

## Closed



**I-2 · the window-truncation measurement itself** — see R-1, fixed `9844584`.
**I-5 · `CHANNELS` duplicated across `orchestrator.py` and `fetch_station_metadata.py`** — still
duplicated, but both now carry the same six bands and the coverage check in R-3 makes a
divergence detectable rather than silent. Reclassified from OPEN to monitored.

---

## How these numbers must be produced

Use `campaign_health.py` and read the **HDF5 files**. Never judge from result JSONs: they
reported success on truncated stations (R-1) and hid 536 silent zero-byte failures behind a
guard that could not fire (R-2). On 2026-10-02 a healthy campaign was declared a near-total
failure and cancelled on three compounding measurement errors — a span ratio whose denominator
came from open-ended 2599 epochs, a population narrowed to the residual tail and then reported
as the whole, and a verdict reached without opening a single data file.
