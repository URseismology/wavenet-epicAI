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
| 5 | Delivered network coverage | **CLOSEABLE** — 3 of its 4 questions answered by Stage 7; only ray-path density left | `stage_5_delivered_network_coverage.md` |
| 6 | Consolidation & archive | **6A ✓ 6B ✓ 6C ✓ · 6D/6E pending** | `STAGE6_HANDOFF.md` |
| 7 | Pair job index & correlation scheduling | **designed 2026-12-07, nothing built** | `stage_7_pair_job_index.md` |
| 8 | NCF production run (FastMSPEC) | **not written** — the product the project is named for | — |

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

**RESOLVED 2026-12-07 (PI).** Two documents cannot both be Stage 5. The resolution keeps
every number that anything already cites:

- `stage_5_delivered_network_coverage.md` **stays Stage 5**. It exists and has results.
- Cross-correlation work takes **new numbers, 7 and 8**, rather than reviving a contested 5.
- `PROGRESS.md`'s phantom "Stage 5 — Cross-Correlation (not started)" row is wrong and
  should point at 7/8 instead.

**Numbers are append-only here, for the same reason the pipeline rules are: things cite
them.** Renumbering an existing stage would break every citation to buy nothing.

### STAGE 5 IS NOT RETIRED — IT IS NOW CLOSEABLE

Stage 5's DECISION field is an unfilled template asking four questions. Stage 7's research
answered three of them with measurement:

| Stage 5's question | answer, from Stage 7 |
|---|---|
| delivered pair count as a floor | **282,498** pairs ever concurrent; 273,516 ≥7 d; 212,606 ≥90 d |
| whether the 90-day gate stands | measured — a 7-day floor costs **+1.8% compute for +28.6% pairs** |
| whether a maximum-separation limit is needed | median viable path **9,463 km**; 97,435 pairs >10,000 km; **zero** below 100 km |
| what grid resolution the data supports | **still open — genuinely Stage 5's own work** |

So Stage 5 needs one measurement nobody else will do: **ray-path density on a grid**. That
is now cheap, because the pair index gives 282,498 great-circle paths with their shared-day
weights — bin them and the answer falls out. Then test a few pairs, as the PI asked, and
fill in the DECISION.

**Do Stage 5 before Stage 8.** The correlation production run should not start before the
delivered network's geometry is signed off; otherwise the first thing anyone asks of the
NCFs is a question Stage 5 was supposed to have answered.

### The two new stages

- **Stage 7 — pair job index and correlation scheduling.** Research and design DONE
  (`stage_7_pair_job_index.md`); nothing built. Algorithm fixed as FastMSPEC, iteration
  day-major, ranking by time-to-completeness only.
- **Stage 8 — NCF production run.** Not written. Starts after 7 is built and 5 is closed.

The convention for a new stage: one `stage_N_<topic>.md` with HYPOTHESIS / SETUP / WHAT WAS
TRIED / RESULTS / DECISION / OPEN QUESTIONS FOR PI, a row in `PROGRESS.md`, and an exit
condition that is **verifiable**, not a feeling of doneness.
