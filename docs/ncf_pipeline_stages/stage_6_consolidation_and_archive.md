━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 6 — CONSOLIDATION AND ARCHIVE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

**This is a DESIGN, not a result.** Nothing here has been implemented. PI direction
2026-10-08: "for now plan. Later test, verify, then deploy."

HYPOTHESIS

  Three independently-produced packaged datasets (v1, v2, and the terravibranium SAmer
  campaign) can be merged into ONE self-describing HDF5 shard per station, plus a
  redundant master index for cheap crawling, without losing a single packaged
  channel-day and without silently admitting a defective one.

  Two claims, and the second is the hard one. Merging is easy; merging while keeping a
  known-bad day out of the product AND on the record is where this can fail.

SETUP

  Measured 2026-10-08, not assumed:

  | source | stations | size | state |
  |---|---:|---:|---|
  | v1  `/scratch/tolugboj_lab/wavenet_ncf_production/packaged_h5`     | 1,090 | 716 GB | quiescent |
  | v2  `/scratch/tolugboj_lab/wavenet_ncf_production_v2/packaged_h5`  | 1,513 | 545 GB | ACTIVELY WRITING |
  | SAmer  terravibranium `/RAID6/lab_archive/packaging_results` + shards | 889 | 424 GB | 7 stragglers |
  | total | | ~1.7 TB | |

  Destination: **atos** `/volume1` — Synology DS1525+, 42 TB total, 516 GB used.
  Write + checksum + delete verified from axon-1. Reachable from BlueHive3 **compute
  nodes**, not only the login node (TCP check from allocated node `bhd0099`), so the
  transfer needs no relay through terravibranium.

  Station-set overlap, measured:
  * SAmer vs the locked 2,000-station FPS manifest: **101 overlap, 788 are new.**
    The SAmer set is therefore not a subset — it is a regional augmentation.
  * v1 vs v2 draw on the same manifest, so most stations exist in both with
    different day sets.

WHAT WAS TRIED (facts established before designing)

  * **An archive already exists on atos** and is stale:
    `/volume1/NetBackup/wavenet_archive/packaged_h5_ncf/` — 1,013 shards, 451 GB,
    2026-09-30. It predates STEP 4's 293 rebuilt stations (+225,144 days), v2's growth
    to 1,513 shards, R-1, and all of SAmer. It must not be treated as current, and the
    consolidated product must not be written over it.
  * **Its promised provenance file was never written.** The README states per-file
    campaign provenance lives in `MANIFEST.md` "in this directory"; `find` returns
    nothing. The archive records WHICH shards it holds, not WHICH CAMPAIGN produced
    each. This is the gap the master index closes, and it is a worked example of
    §7 — verify the artifact, not the label.
  * atos's four USB shares (13 TB each) are 97–100% full and are not ours. `/volume1`
    only.

DESIGN

  ── Ordering principle (REVISED 2026-10-08 after PI direction + measurement) ──────

  **The archive carries only clean, usable data** (PI). It is a curated product, not a
  dump. Earlier drafts of this document said "archive the originals first", which
  conflated two different requirements:

    RETAIN   keep a recoverable copy of the inputs until the merged product verifies.
             Satisfied on scratch/RAID6. Costs nothing, ships nothing.
    ARCHIVE  write a curated artifact to atos for other people and agents to use.
             Must be clean.

  Only RETAIN is needed for reversibility. So: **originals are retained in place, never
  deleted until P7 passes; only the clean consolidated product is archived.** Scratch has
  553 TB free against our 1.7 TB, so retention is not under pressure.

  ── Phase ordering, with the issue work interleaved ───────────────────────────────

    P0  Diagnose R-19's call site. Free, no compute, no contention -- START HERE.
    P0b Let STEP 4 (18 in flight) and R-1 (~8 d) run to completion. Do not race them;
        R-1's kept raw SEED makes the later repair cheaper.
    P1  Issue fixes: isolated test per issue.            <- see CAMPAIGN_ISSUES.md
        Runs in PARALLEL with P0b -- it is code work, zero compute contention.
    P2  ONE integration test of the combined fix set, against the 45 ground-truth
        channels and a known-good station.
    P3  ONE deploy + completeness campaign.
    P4  Consistency check on the 101 overlap stations (diagnostic only).
    P4b R-19 END-TO-END REPAIR: 84 stations repackaged from raw already on scratch,
        8 re-downloaded. Writes to a SEPARATE tree, never over v1/v2.
    P5  Consolidation (test -> verify -> deploy).
    P6  Master index.
    P7  Verify consolidated against the RETAINED originals.
    P8  Archive the clean product to atos; rebuild JSONs from it.
    P9  Retire the 2026-09-30 atos archive, with a note recording why.
    P10 Hand to the delivered-network analysis agent (Stage 5 re-run).

  The old P0 (archive originals immediately) is **deleted**. Consolidation stays after
  the completeness campaign: doing it before means doing it twice, and only the second
  pass would count.

  P9 retires the old archive **after P7 verification passes, not at upload time**.
  Uploaded is not verified, and the old archive is the only other copy on atos.

  ── The merge rule ────────────────────────────────────────────────────────────────

  Unit of merge is the **channel-day**, not the station and not the file. The absolute
  1970-anchored day grid already shared by the v2 schema makes this an index operation
  rather than a time alignment.

  Precedence, per channel-day present in more than one source:

    1. **Quality first, campaign second.** Prefer the copy that passes the admission
       predicate. Only if both copies are equally clean does campaign order decide.
       The earlier draft said flatly "v2 over v1" on the assumption that v1 was the
       pre-fix campaign. **The measurement says otherwise: v1 is 97.23% clean and v2
       is 95.51%, with `patch_level` 3 on every shard in both.** A blanket v2>v1 rule
       would systematically prefer the dirtier copy.
    2. **SAmer contributes its 788 non-manifest stations ONLY** (PI, 2026-10-08: same
       directory, "no overlaps with original manifest"). The 101 stations SAmer shares
       with the FPS manifest are dropped from the SAmer side entirely — FPS is
       authoritative for them. There is therefore NO day-level merge between SAmer and
       the FPS campaigns, which removes a whole class of merge risk. The P4 consistency
       check survives only as a cheap diagnostic on those 101, no longer as a gate.
    3. A source contributes a day only if NOTHING else holds it.

  ── Admission predicate (PI, 2026-10-08) ──────────────────────────────────────────

  **Clean means UNITS only.** A channel-day is admitted iff `units == "m"`, after the
  P4b repair pass.

  Explicitly NOT grounds for exclusion:
  * **Sampling-rate jitter** (R-7) — 1.00806 Hz vs 1.0, 60 channels in v1 and 71 in v2.
    PI: "little jitters in sampling rate are okay since they can be corrected easily in
    post processing." Admitted; the true rate is recorded per channel in the shard so
    post-processing can correct it.
  * **QC flags** (R-6) — the per-day sidecar records `dead`, `railed`, `saturated`,
    `n_segments`, `rms`, `ptp`, `robust_sigma` per channel-day. These are ADVISORY
    metadata, not a verdict: the day is packaged either way. They travel INTO the
    consolidated shard so the analysis agent can apply its own standard, and they never
    gate admission here.

  ── The part that is easy to get wrong ────────────────────────────────────────────

  "Buggy" is **not a property of a campaign**. It is a property of individual
  channel-days, and it totals 209,867 of 5,608,243 — **3.74%** across both campaigns.
  Treating v1 as the buggy campaign and discarding it would throw away 2.36M clean
  channel-days to avoid 67k dirty ones.

  **Most of the dirty days are repairable with no provider contact** (R-19). Sampling 40
  affected stations per campaign and parsing each shard's own embedded
  `_stationxml_raw`: ~77% of non-metre channel-days have a usable response sitting
  inside the very file that was written in counts. They are fixable offline.

  So the cleanup is **repair-then-admit, not delete**:

    repairable        -> P4b fixes them offline; they enter the product as clean days.
    unrepairable      -> response genuinely absent from the embedded XML. This is
                         R-12's population; excluded from the product, recorded with
                         the reason, re-fetched later.

  ── P4b: END-TO-END repair (PI decision, 2026-10-08) ──────────────────────────────

  **Decision: repair R-19 end-to-end — re-download and re-package — not by offline
  deconvolution of the already-packaged counts data.**

  The reasoning is the operation-order caveat. The packaged counts data has ALREADY been
  decimated to 1 Hz and filtered. Deconvolving afterwards is not order-identical to
  deconvolving before: the operations are linear and commute in principle, but
  decimation's anti-alias stage and the water-level stabilisation are where that breaks
  down. For the NCF band (10-40 s) it sits far inside Nyquist and below the 0.4 Hz
  lowpass, so it probably would have been fine — but "probably fine" is not a property
  you want underneath an archive that other people will treat as correct.

  **What "end-to-end" costs, measured — and it is mostly NOT a download.** The decision
  is about the PROCESSING CHAIN, not about the bytes being stale. Re-packaging from raw
  SEED we already hold runs the identical correct chain (deconvolve -> decimate ->
  filter), so it satisfies the decision in full without touching a provider.

    affected stations, either campaign              93   (v1 51, v2 70, 28 in both)
    genuinely needing repair                        82
    dirty channel-days needing repair          240,050
    rescued by cross-campaign selection          4,080

  **CORRECTED 2026-10-09.** An earlier revision of this section reported three tiers
  with 29 v1 stations to be pulled back from terravibranium. That was wrong: the scope
  script checked each campaign's OWN `scratch_work`, and v1's mseed had been moved to
  terravibranium, so v1-affected stations looked raw-less. Checking the UNION instead —
  v2 downloaded most of the same stations — collapses the tiering:

    1. REPACKAGE-SCRATCH   **84 of 93 stations.** Raw is already in v2's `scratch_work/`.
                           STEP 4's existing, tested `WAVENET_SKIP_DOWNLOAD=1` path --
                           no new code, no network, and this is nearly the whole job.
    2. REPACKAGE-TERRA     effectively EMPTY. Kept only as a fallback if a station in
                           tier 1 turns out to have incomplete raw.
    3. RE-DOWNLOAD         **8 stations**, and R-1 will not touch any of them:
                           7B.SB03, AF.IFE, BL.CANB, XA.SA29, XI.RIYD, YT.LPLY,
                           Z7.LA01, ZB.MLKN.

  **Cross-campaign selection does NOT shrink the repair set.** An earlier revision hoped
  it would — a day dirty in v1 but clean in v2 needs no repair. Measured, it rescues
  4,080 days of 244,130 (1.7%), and 82 of 93 stations still need repair. The reason is
  structural: the same channel is dirty in BOTH campaigns, because the same response was
  unapplied for the same reason. Do not plan around this reduction.

  ── Sequencing: the running jobs are reproducing R-19 right now ───────────────────

    R-19 stations also in STEP 4's parked set : 65
    R-19 stations also in R-1's wave lists    : 38   (36 still need repair)

  STEP 4 is repackaging 65 of the 93 with the UNFIXED code as this is written, and R-1
  will re-download and re-package 36 more over the following week. So **no repackaging
  for R-19 should start before the fix exists** — it would be a third pass over the same
  stations, still producing counts.

  **This is not an argument to patch mid-campaign** (PI, 2026-10-05; §15). Two reasons to
  let both jobs run to completion instead:
    * STEP 4 is recovering 225,144 days and is nearly done (18 in flight). R-19 is a
      pre-existing defect it neither caused nor worsens.
    * **R-1's downloads are not wasted even though its packaging is wrong.** It keeps raw
      SEED (`raw_seed_kept_at` in every result), so every station it touches becomes a
      cheap local repackage afterwards. Letting it finish makes the repair cheaper, not
      more expensive.

  ── Where the repair writes ───────────────────────────────────────────────────────

  **To a separate tree, never in place over v1/v2** (PI question, 2026-10-09: "only shard
  updates?"). Overwriting the source shards would destroy the retained original at the
  moment the repair is least proven. Consolidation then selects from {v1, v2, repair},
  and a bad repair is discarded by deleting one directory.

  ── Validation: ground truth exists, 45 channels ──────────────────────────────────

  Across the 1,006 stations present in both campaigns there are 45 station-channels
  packaged as COUNTS in one campaign and as properly-deconvolved METRES in the other,
  with overlapping days:

    KZ.MAKZ  BHE   v1 counts 1,229 d  |  v2 m 3,364 d
    KZ.MAKZ  BHN   v1 counts   670 d  |  v2 m 2,627 d
    X5.CTSN  BHE   v1 counts   179 d  |  v2 m   769 d
    S1.AUCAR BHZ   v1 m        307 d  |  v2 counts 1,963 d   (it runs both ways)

  These remain the validation gate even though the repair is now end-to-end: re-package
  the counts copy and compare against the metres copy on the shared days. It is a
  known-good answer to check against rather than a plausibility argument (§14), and it
  also independently confirms that the repackage path reproduces the correct chain.

  The comparator must VOID on an empty comparison — a bit-exactness checker on this
  project once reported BIT-IDENTICAL having compared zero channel-days.

  Deleting non-metre days outright would destroy ~133k recoverable channel-days to
  reclaim roughly 60 GB against 42 TB of free archive space. That trade is strictly
  bad (§5 — never discard data you can correct).

  The merge remains **qualification-gated, not union-by-default**: a day is admitted
  only if it passes an explicit predicate (units, sampling rate, response, patch level),
  evaluated per channel-day AFTER the repair pass.

  **A day that fails is NOT silently dropped.** It is recorded in the master index as
  present in source X, excluded, with the reason — §1, silence is not success. The index
  must answer "what do we hold that we chose not to use, and why": that is the input to
  a later repair and the only honest basis for a completeness number.

  ── Artifact 1: the consolidated shard (the product) ──────────────────────────────

  One HDF5 per station, `<NET>.<STA>.h5`. **All metadata lives inside the file** (PI):
  the shard must be independently interpretable with no sidecar and no index.

    station attrs   network, station, latitude, longitude, elevation
    provenance      consolidation code commit + version, build timestamp, and the
                    source campaign + producing commit for each contributing shard
                    -- this closes R-8, which is why several issues were hard to attribute
    schema          schema_version, patch_level, day-grid epoch (1970-01-01), units
    per channel     units, sampling_rate, response metadata, _stationxml_raw
    per channel-day _coverage bitmap, QC flags, and SOURCE (which campaign gave this day)
    exclusions      days held in some source but not admitted, with reason codes

  Written per station as `.tmp` then `os.replace` — atomic, so a killed job leaves no
  half-shard. Never written in place over a source.

  ── Artifact 2: the master index (the redundancy) ─────────────────────────────────

  Parquet, rebuildable from the shards at any time — it is a crawling convenience, not
  a source of truth, and nothing may depend on it that cannot be recomputed.

    stations.parquet      one row per station: lat/lon, date range, total days, bands,
                          component slots, contributing sources, bytes, checksum
    station_days.parquet  one row per station-channel-day: source, admitted/excluded,
                          reason code, QC flags

  This is also the `MANIFEST.md` the 2026-09-30 archive promised and never had.

  ── Verification (P7), and what makes it real ─────────────────────────────────────

  The check compares the consolidated shard against the archived originals on
  **day-sets and sample data**, not on counts. Counts agreeing is not evidence; two
  wrong numbers agree all the time, and a bit-exactness checker on this project once
  reported BIT-IDENTICAL having compared zero channel-days.

  So the comparator must **VOID on an empty comparison** rather than pass, and must be
  validated against a known-good and a known-bad case before any failing result from it
  is believed (§14).

  Gate to proceed: every admitted day in the product is byte-identical to its source
  day, and every source day is either admitted or carries an exclusion reason. No
  silent difference in either direction.

  ── Where each phase runs ─────────────────────────────────────────────────────────

  Consolidate where the data already is; moving 1.7 TB twice is the thing to avoid.

    v1 + v2 merge    BlueHive3 (both on the same scratch filesystem)
    SAmer side       terravibranium (its own RAID6; now idle at load 6.6)
    final join       whichever side ships second, at the destination
    master index     axon-1 or cerebrum, from the shipped shards -- cheap, metadata only
    archive          atos /volume1

DESIGN REVISION — 2026-12-04 (PI directives: freeze-agnostic, normalise-then-merge,
all issues addressed, raw movement evaluated)

  Everything above stands. This section revises HOW it runs, on four PI directives, and
  corrects three facts that have changed since 2026-10-09.

  ── D1. The merge must work BEFORE and AFTER the freeze ───────────────────────────

  The earlier plan put consolidation after the campaign finished. That makes the archive
  hostage to the last straggler, and it is unnecessary. Split the two things that were
  conflated:

    MERGE    continuous, incremental, idempotent. Runs against whatever exists now.
    RELEASE  a tagged, checksummed snapshot of the merged product. The ONLY thing that
             needs a quiescent input, and it needs it for about as long as it takes to
             checksum.

  Three properties make MERGE safe to run on a live campaign:

    * **Absolute 1970-anchored day grid.** A day lands at a fixed index regardless of
      arrival order, so a later contribution is an O(1) insert, never a reflow. This is
      already the v2 schema; the merge inherits it rather than inventing anything.
    * **`_contributions` table inside each consolidated shard**, one row per
      (campaign, source path, source sha256, incorporated_at, channel-days taken). The
      merge incorporates a contribution iff its sha256 is absent from that table. So
      re-running over unchanged inputs is a **no-op**, and re-running after v2 gains 300
      stations incorporates exactly those 300.
    * **Append-only semantics.** A day already admitted is never rewritten. A better copy
      arriving later is recorded as a supersession row, not an in-place overwrite, so the
      product's history is reconstructable and a bad merge is reversible.

  Consequence: **no freeze is required for correctness.** A freeze is a release ritual,
  not a merge precondition. This supersedes "Consolidation happens AFTER the single
  issue-fix deploy and completeness campaign" in DECISION above — that constraint existed
  to avoid doing the merge twice, and idempotency removes the cost of doing it twice.

  ── D2. Normalise each campaign individually, THEN merge ──────────────────────────

  PI: package individually before merge, because it makes the design simpler. It does,
  and for a concrete reason: the three campaigns differ in schema version, band-selection
  rule, location handling and patch level. Resolving those differences *inside* the merge
  means the merge carries three code paths and three sets of exceptions, and every future
  campaign adds a fourth. Resolving them *before* means the merge sees one shape.

    PHASE N — NORMALISE   per (campaign, station) -> one contribution shard in the
                          canonical schema: absolute day grid, units='m', one band per
                          (band, location) slot, admission predicate applied, exclusions
                          recorded with reasons, source sha256 stamped.
                          Embarrassingly parallel. Restartable. One writer per output.

    PHASE M — MERGE       per station -> union the contribution shards on the shared
                          grid. Pure index arithmetic: no unit conversion, no resampling,
                          no campaign-specific branching. Precedence (quality-first, then
                          campaign order) is evaluated on normalised metadata only.

  Phase N is also where every campaign-specific defect is handled ONCE, which is what
  makes the issue list below tractable.

  ── D3. Every outstanding issue, and where it is handled ──────────────────────────

  This document predates R-21 through R-26. All of them land on this design.

    R-17  result JSON day count != shard day count
          -> Phase N counts days from `_coverage`, never from the result JSON. The JSON
             is a report; the bitmap is the artifact (§7).
    R-18  not every packaged day has a full 3-component set
          -> advisory. Recorded per station-day in the index as the component slots
             actually present. Not an exclusion: "clean means units only" (PI).
    R-19  channels packaged in COUNTS
          -> exclusion with reason, after the repair pass. **See the correction below:
             the repairable fraction is now in doubt.**
    R-22  multiple location codes collide, silently discarding instruments
          -> Phase N keys band selection by **(band, location)**, not band alone. This
             fix was written and unit-tested on 2026-10-15 and **never landed in any
             deployed tree** (verified 2026-11-17: `by_band` is still keyed on
             `channel[:2]`). Phase N is the right place for it, and it must be the
             deployed copy, not the tested-and-shelved copy (§4).
    R-23  merging inventories across providers duplicates channels
          -> Phase N deduplicates on (network, station, location, channel, epoch) and
             records which provider supplied each, rather than relying on obspy
             "returning the first".
    R-24  a station can package perfectly and still be physically impossible
          -> the median-daily-RMS blunder guard (1e-10..1e-3 m) runs in Phase N over the
             whole corpus, which has never been checked. Per PI's "clean means units
             only", a trip **flags and records**, it does not exclude -- but an archive
             that silently contains 0.08 m of ground displacement is not usable, so the
             flag must be prominent in the index and in the shard.
    R-25  a task that no-ops records COMPLETED
          -> the build's own progress is counted from **contribution shards on disk**,
             never from sacct. Applies to the merge driver exactly as it applied to the
             sweep.
    R-26  concurrent writers corrupt a shard
          -> both phases take `lockutil.acquire_station_lock()` on their output station.
             The merge driver must additionally match its own job names in any liveness
             check -- that one-word mismatch is what caused R-26, and a merge driver is
             the same shape of program as the sweep.

  ── D3b. THREE CORRECTIONS to facts asserted above ────────────────────────────────

  1. **"Scratch has 553 TB free, so retention costs nothing" is wrong.** The group quota
     is what binds, not the filesystem: **93,370 GB used of 104,448 GB hard (89.4%),
     11,078 GB free.** Retention is still affordable, but it is not free, and the
     orchestrator's own guard stops all work at 97%.

  2. **The R-19 repairability estimate needs re-measuring.** This document states ~77% of
     non-metre channel-days are fixable offline from the embedded response. On
     2026-12-04 four such stations (`5C.IL17`, `5G.D10`, `6K.BRIO`, `YD.3H07`) were
     re-packaged **end-to-end from raw already on scratch** -- the strongest form of
     repair available, stronger than offline deconvolution -- and **all four came back
     `units=counts`**. Four is a small sample, but it is 4 of 4 against a claim of 77%,
     and it was measured on the real repair path rather than inferred from metadata. The
     repair scope must be re-measured before P4b is planned around that number.

  3. **atos is 2.5 GbE, not an unknown.** Measured 2026-12-04: `eth0` at 2500 Mb/s,
     42 TB total with 613 GB used. So ~300 MB/s ceiling and ~1.7 TB ships in under two
     hours. This matters because the same assumption went unmeasured for terravibranium
     and cost a day: terra has a single live **1 GbE** port and saturates at 117 MB/s
     regardless of how many parallel streams are thrown at it. **Ship to atos, not terra.**

  ── D4. Does raw SEED have to move off scratch first? No ──────────────────────────

  Evaluated, since the answer drives whether a 988-station raw migration blocks the merge.

    raw on scratch now              988 stations
    v2 tree excluding raw           2.7 TB
    group quota free                11.1 TB
    consolidated product (est.)     ~1.7-2.0 TB

  Three ways the merge could consume space, and only one of them is a problem:

    (a) Phase N writes contribution shards to scratch      +~2 TB  -> fits in 11.1 TB,
                                                                     but takes us to ~91%
    (b) Phase N builds in node-local `/local_scratch/$SLURM_JOB_ID`
        and ships the finished shard to atos               +0      -> RECOMMENDED
    (c) merge writes directly to atos over the network     +0      but random HDF5 writes
                                                                     to a NAS are slow and
                                                                     failure-prone

  **Recommendation (b): build node-local, ship whole files to atos.** Scratch does not
  grow, the NAS only ever sees sequential whole-file writes, and a killed job leaves
  nothing behind because node-local scratch is reclaimed with the job.

  So: **raw does not need to move for the merge.** It must NOT be moved yet for a
  different reason -- raw is the input to the R-19 repair, and correction (2) above means
  the repair scope is not yet known. Moving raw to atos is a sensible long-term action
  (42 TB free, 2.5 GbE) but it is a separate decision, after the repair scope is measured,
  and it is not on this critical path.

  Verify before relying on (b): `/local_scratch/$SLURM_JOB_ID` exists on BH3 compute
  nodes per CIRC's docs but has not been tested by us, and a per-node capacity of less
  than the largest station's shard would break it. The largest v2 shard is ~25 GB.

HARDWARE TIER LOG

  | Tier            | Status | Date | Job ID | Log link |
  |------------------|--------|------|--------|----------|
  | axon-1 (local)    | atos access verified | 2026-10-08 | n/a | — |
  | terravibranium      | not started |  |  |  |
  | Bluehive3            | atos reachability verified | 2026-10-08 | 2091798 | — |
  | atos                  | write/checksum/delete verified | 2026-10-08 | n/a | — |

DECISION

  Accepted as canonical going forward:
  * **The archive carries only clean, usable data** (PI). Buggy originals are not
    archived.
  * **Retain is not archive.** Originals stay in place until P7 verifies; nothing is
    deleted before that. Scratch has 553 TB free, so retention costs nothing.
  * **Repair before exclusion.** ~77% of non-metre channel-days are fixable offline from
    responses already embedded in the shards (R-19). Repair them; do not delete them.
  * One consolidated shard per station, fully self-describing (PI).
  * Master index is redundant and rebuildable, never authoritative (PI).
  * Merge at channel-day granularity, qualification-gated, exclusions recorded with
    reasons rather than dropped.
  * Precedence is **quality-first**, campaign order only as a tie-break — v1 measured
    cleaner than v2, so a blanket v2>v1 rule would prefer the dirtier copy.
    FPS > SAmer on the 101 overlaps, after the P4 consistency check.
  * Destination atos `/volume1` (PI). The 2026-09-30 archive is retired **after P7
    passes**, not at upload time, with a note recording why (PI).
  * Consolidation happens AFTER the single issue-fix deploy and completeness campaign.
    **SUPERSEDED 2026-12-04 (D1).** The merge is incremental and idempotent, so running
    it early costs nothing and running it twice is a no-op. MERGE runs continuously
    against a live campaign; only RELEASE needs a quiescent input, and only for as long
    as it takes to checksum.

  ADDED 2026-12-04 (PI directives)

  * **Normalise per campaign, then merge** (D2). Phase N resolves every campaign-specific
    difference so Phase M sees one shape and contains no per-campaign branching.
  * **Build node-local, ship whole files to atos** (D4). Scratch does not grow, the NAS
    sees only sequential whole-file writes, and a killed job leaves nothing behind.
  * **Raw SEED does not move for the merge**, and must not move yet: it is the input to
    the R-19 repair whose scope is now in question (D3b.2).
  * **Ship to atos, never terravibranium**: 2.5 GbE vs a measured 1 GbE ceiling.
  * Every issue R-17..R-26 is assigned to a phase (D3). R-22's fix exists, was
    unit-tested, and was never deployed — Phase N is where it must finally land.

  ANSWERED 2026-10-08 (PI)

  1. "Clean" means **units only**. Sampling-rate jitter is accepted and corrected in
     post-processing. QC flags are advisory metadata and travel with the data.
  2. The 788 non-manifest SAmer stations go in the **same directory**, with **no
     overlaps** against the original manifest — the 101 shared stations come from FPS.
  3. The R-19 repair is **not** blocked by the raw-SEED migration: it needs no raw SEED
     and no provider, only the shard's own embedded response.

OPEN QUESTIONS FOR PI

  1. **Scope of the R-19 offline repair**: run it across everything before consolidation
     (cleanest product on the first pass, more work up front), or admit repairable days
     flagged and repair in a later pass (faster to a usable archive)? Recommend the
     former — the repair needs no provider, so it will never get cheaper than now.
  2. **If P4b's 45-channel validation FAILS** — i.e. deconvolving post-decimation does
     not reproduce the correctly-processed copy within tolerance in the target band —
     the ~133k repairable days become re-download work instead, and that DOES depend on
     raw SEED and provider rate limits. Worth deciding in advance whether that outcome
     means "re-download them" or "exclude them and record it", because it changes the
     completeness campaign's scope.

  DECIDED 2026-12-04 (PI): **BUILD THE ARCHIVE FIRST. Shipping is crucial.**

  The ~289 stations short a component (measured, see the validation below) and the ~53
  with R-22 location collisions are **recorded as known gaps in the index, not repaired
  before shipping**. The index must therefore state the gap honestly and specifically --
  which station, which component slot, which window, and why we believe it is absent --
  so that a later recovery pass has its worklist already written and no downstream user
  mistakes a gap for an absence of signal (§1).

  Measured basis for those numbers (2026-12-04, 60 flagged + 30 control sampled):
  TRUE_MISSING 33 / EPOCH 18 / LOCATION 6 / NAMING 3 -- so ~55% of the 526 first-pass
  flags survive scrutiny, scaling to ~289 stations, and the first-pass figure of 18.9%
  was inflated roughly 2x by epoch, location and N/E-vs-1/2 naming artefacts.

  **R-22 cannot be repaired in Phase N for already-packaged data.** The packaged shards
  key channels by code alone (`BHZ`), with no location dimension -- that IS the R-22
  defect -- so a shard holding `BH1;BH2;BHE;BHN;BHZ` across two location codes cannot
  have its days re-attributed after the fact. Phase N therefore DETECTS and RECORDS the
  collision and marks the station as needing re-packaging from raw. It must not pretend
  to resolve it.

  ADDED 2026-12-04

  3. **The R-19 repair scope is no longer known.** Four stations re-packaged end-to-end
     from raw came back in counts anyway (D3b.2), against a documented estimate that 77%
     of such days are repairable. Before P4b is scoped, the repairability figure needs
     re-measuring on the real repair path. If it is close to zero, R-19 becomes an
     exclusion-and-record population rather than a repair campaign, and the archive ships
     sooner but smaller. **Recommend measuring on ~30 stations before committing either
     way** — it is read-mostly work and it changes the plan materially.
  4. **Does the release include SAmer's 788 non-manifest stations in v1 of the archive,
     or ship FPS-only first?** FPS-only is simpler to verify and matches the locked
     manifest; including SAmer makes the archive a superset of the manifest and needs the
     index to carry a `in_fps_manifest` flag so downstream work can filter. Either is
     defensible; it should be decided before the index schema is fixed, not after.

APPROVAL LOG
  [ ] Reviewed by PI (tolulope.olugboji@rochester.edu) — date, verdict
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
