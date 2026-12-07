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

---

## Status at a glance

| # | Stage | Status | Where the truth is |
|---|---|---|---|
| 0 | Station & pair pre-analysis (spatial) | **CLOSED, canonical** | `stage_0_station_pair_preanalysis.md` |
| 1 | Data availability, size & cost | **CLOSED** | `stage_1_data_availability_cost_analysis.md` |
| 2 | Download strategy & execution | **RAN AT SCALE; doc stale** | `CAMPAIGN_ISSUES.md`, not the stage doc |
| 3 | Preprocessing | **RAN AT SCALE; doc stale, decision never recorded** | `production/orchestrator.py` |
| 4 | Packaging | **RAN AT SCALE; doc stale, decision never recorded** | `hdf5_schema.md`, `CAMPAIGN_ISSUES.md` |
| 5 | *Delivered network coverage* | **OPEN — decision field is still an unfilled template** | `stage_5_delivered_network_coverage.md` |
| 5 | *Cross-correlation (NCF)* — **the originally planned Stage 5** | **NEVER BUILT** | nothing exists |
| 6 | Consolidation & archive | **6A ✓ 6B ✓ 6C in flight, 6D/6E pending** | `STAGE6_HANDOFF.md` |

`PROGRESS.md`'s checklist table has not been updated since 2026-09-29 and stops at Stage 5.
It still shows Stages 2–4 as "in progress" and Stage 5 as "Cross-Correlation — not started".
It does not know Stage 6 exists. **Do not use it to judge status**; use this file.

---

## Two structural problems, both worth fixing before adding anything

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
stage docs: the stage docs stopped tracking reality in September.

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

**Stage 5 (as built) — delivered network coverage.** Measures what was actually delivered
from the packaged HDF5 rather than what was planned, and whether ray-path geometry supports
global surface-wave tomography. **Its DECISION field is still the unfilled template**, so
nothing here is canonical yet — including whether the 90-day gate stands and what grid
resolution the data supports.

**Stage 6 — consolidation & archive.** Merge the three campaigns into one shard per station,
index it, ship it, retire the old archive.
- **6A ✓** consolidation tail closed — 1,712 products, 0 failures, every exclusion carries a reason.
- **6B ✓** master index — `stations.parquet` + `station_days.parquet`, proven by rebuilding it twice from the same shards to identical digests.
- **6C ⟳** shipped 2.1 TB to atos; per-file verification at rest in progress. Archive is **incremental**: the index ships with the shards and is the baseline for later syncs.
- **6D** retire the stale 2026-09-30 archive. Gated on 6C *verifying*, and on PI approval.
- **6E** deferred repairs (R-19 units, R-22 location collisions, no-vertical recovery, D-6 zero-byte downloads).

---

## The corpus, as it stands

| | |
|---|---|
| consolidated products | **1,712** stations, 2.05 TiB |
| channel-days | 7,250,261 |
| station-days, 3-component (`days_3c`) | **1,725,724** ← quote this |
| station-days, vertical (`days_Z`) | 1,788,040 |
| stations with no vertical day | 215 |
| R-22 location collisions | 210 |
| retired (will not be retried) | 218 |

Do **not** quote the older figures 2,330,075 / 2,762,232 / 346. Those summed one row per
*(campaign, station)* and counted the 1,074 two-campaign stations twice — overstating the
three-component total by ~35%.

---

## Adding a new stage

The convention is one `stage_N_<topic>.md` per stage, with HYPOTHESIS / SETUP / WHAT WAS
TRIED / RESULTS / DECISION / OPEN QUESTIONS FOR PI, plus a row in `PROGRESS.md`. A stage
ends at a **verifiable condition**, not at a feeling of doneness.

**Before adding one, resolve the collision above.** Two documents cannot both be Stage 5.
The recommended fix, which costs nothing and loses no history:

- keep `stage_5_delivered_network_coverage.md` **as Stage 5** (it exists, it has results);
- give **cross-correlation its own number — Stage 7** — rather than reviving a contested 5;
- update `PROGRESS.md`'s table to match reality, including Stage 6, and mark Stages 2–4 as
  superseded-by-production with a pointer to `CAMPAIGN_ISSUES.md`.

**Stage 7 — cross-correlation (NCF computation)** is the natural next stage and the one the
project is named for. Its inputs are ready and verified: a consolidated shard per station on
a shared absolute day grid, with `station_days.parquet` giving exactly which station-channel-
days are admissible, and `fps_pairs.csv` giving the pair network from Stage 0. Open questions
it would have to answer up front: which pairs (the delivered network is smaller than the
planned one — Stage 5), minimum shared days per pair, whether to correlate Z-Z only or the
full tensor, normalization scheme, and where it runs.

Numbers are append-only here for the same reason rules are: things cite them.
