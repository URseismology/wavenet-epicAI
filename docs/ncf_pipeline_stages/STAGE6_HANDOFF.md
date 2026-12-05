━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STAGE 6 — ROLLING HANDOFF
Consolidation and archive of the NCF packaged corpus
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

PURPOSE OF THIS FILE

  This is the file to read FIRST when picking up Stage 6, and the file to UPDATE before
  putting it down. It exists so the work can be done in stages across separate sessions:
  finish a stage, write its handoff block, clear the conversation, start the next stage
  from this file alone.

  It is deliberately self-contained. A reader with no memory of the preceding sessions
  should be able to act from it without reconstructing anything.

  Design rationale lives in `stage_6_consolidation_and_archive.md`. Defect history lives
  in `CAMPAIGN_ISSUES.md`. Rules that override judgement live in `PIPELINE_PRINCIPLES.md`
  and `CLAUDE.md`. This file carries STATE and NEXT ACTION only.

───────────────────────────────────────────────────────────────
1. WHERE THINGS ARE
───────────────────────────────────────────────────────────────

  consolidated products   /scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6/consolidated/<NET>.<STA>.h5
  per-station results     .../stage6/results/<NET>.<STA>.json       (ok / excluded)
                          .../stage6/results/_FAILED_<NET>.<STA>.json
  work list               .../stage6/worklist.txt                   (size-sorted ascending)
  audit outputs           .../stage6/corpus_inventory.csv
                          .../stage6/usable_days.csv
                          .../stage6/missing_validation.csv
  code (pinned tree)      /scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production/
  sources                 v1 /scratch/tolugboj_lab/wavenet_ncf_production/packaged_h5
                          v2 /scratch/tolugboj_lab/wavenet_ncf_production_v2/packaged_h5
  destination             atos:/volume1   (2.5 GbE, 42 TB free, 613 GB used)

  CLUSTERS. Packaging and consolidation run on either; `/scratch/tolugboj_lab` is shared.
  BlueHive3 `standard` is the right home for Stage 6 work (wide, no provider contact).
  `urseismo` (15 d cap) is for anything long. Legacy BlueHive is equally usable and was
  the campaign's home while BH3's scheduler was broken in November.

───────────────────────────────────────────────────────────────
2. STATE AS OF 2026-12-05
───────────────────────────────────────────────────────────────

  CONSOLIDATION BUILD -- COMPLETE, with a tail to close

    full build ran 2026-12-04 13:52:59 -> 15:02:06, 69 minutes, 200/200 tasks COMPLETED

    verified consolidated shards        1,693
    excluded, no admissible channels       30   legitimate; recorded with reasons
    failing                                19
    total stations                      1,712

  THE CORPUS, MEASURED (not estimated)

    source shards            2,786   (v1 1,090 + v2 1,696), 3.15 TB
    stations                 1,712   of which 1,074 appear in BOTH campaigns
    days_any                 2,762,232
    days_Z   (Z-Z NCF)       2,391,321   86.6%
    days_3c  (3-component)   2,330,075   84.4%   <- THE HEADLINE NUMBER
    stations with NO vertical day  346

    Use days_3c or days_Z externally. Do NOT quote a per-shard maximum over channels --
    the older figure of 1,299,727 was exactly that and describes a dataset nobody can
    cross-correlate.

  ADMISSION COSTS LITTLE

    2,648 of 2,786 shards are pure metres; 77 mixed; 61 with no metre channel at all.
    Bounded at 7.2% of station-days.

  STORAGE NEEDS NO WORK

    Shards are already gzip-compressed with one-day chunks: a 17.6 GB nominal array
    occupies 0.28 GB. Node-local build area on BH3 compute nodes is 175 GB at 536 MB/s.

───────────────────────────────────────────────────────────────
3. OPEN DEFECTS, IN PRIORITY ORDER
───────────────────────────────────────────────────────────────

  D-1  COVERAGE CLAIMING DAYS THE FILE DOES NOT HOLD        *** blocks the index ***
       A `_coverage` bit whose day lies beyond the end of its channel array asserts data
       that is not there. Found via PS.TGY (BHZ days=31, both campaigns contributed 0).
       The merge marked such days taken without copying samples; fixed in consolidate.py
       so they are left unclaimed and recorded as exclusions.
       UNRESOLVED QUESTION: does the defect originate in the SOURCE shards? If v1/v2
       carry out-of-bounds coverage bits then it predates Stage 6 and may sit inside
       products that passed verification, because verify samples ~8 days per channel.
       Scan: `check_coverage_bounds.py <consolidated> <v1> <v2>`  (job 2655375)
       >>> RECORD THE RESULT HERE BEFORE PROCEEDING <<<

  D-2  19 FAILING STATIONS
         11  merge rc=1 (traceback truncated in the record; re-run one to see it).
                 largest CI.CIA 13.4 GB, then S1.AUHPC / AUALC / AUMAZ ~5-6 GB
          4  task died with neither merge nor verify recorded (NU.BILN, AT.MID,
                 II.RPN, PQ.NAB2) -- check for OOM; merge decompresses into memory
          4  verify FAIL -- expected to clear once D-1's fix is applied (PS.TGY, XA.S16,
                 AK.J26L, XA.S14)

  D-3  R-19, UNITS=COUNTS, SCOPE UNKNOWN
       138 shards are affected. The design assumed ~77% repairable offline from embedded
       responses. Four stations re-packaged END TO END from raw came back in counts
       anyway (5C.IL17, 5G.D10, 6K.BRIO, YD.3H07) -- 4 of 4 against a claim of 77%,
       measured on the real repair path. Re-measure on ~30 stations before planning any
       repair campaign.

  D-4  R-22 LOCATION COLLISIONS, ~53 STATIONS
       Confirmed live, not theoretical: CU.GRTK holds BH1;BH2;BHE;BHN;BHZ across two
       location codes, DK.NEEM eight channels across four. CANNOT be repaired after the
       fact -- packaged shards have no location dimension, which is the defect itself.
       Needs re-packaging from raw with (band, location) keying, which was written and
       unit-tested on 2026-10-15 and has never been deployed.

  D-5  346 STATIONS WITH NO VERTICAL DAY
       PI decision 2026-12-04: record as known gaps in the index, do not repair before
       shipping. The worklist for a later recovery pass is already written.

  D-6  85 STATIONS THAT DOWNLOAD NOTHING
       Of 126 re-downloads, 41 produced data and 85 returned 0 bytes while the pipeline's
       own contradiction detector fired: discovery routes real channel-epochs, the
       download acquires 0 MiniSEED AND 0 StationXML. Two hypotheses eliminated --
       channel patterns (CHANNELS and CHANNEL_PRIORITIES are the same list) and the date
       window (1970->now). Cause unknown. PI deferred this; do not reopen before the
       archive ships.

───────────────────────────────────────────────────────────────
4. STAGES — each ends at a VERIFIABLE condition; clear the conversation there
───────────────────────────────────────────────────────────────

  STAGE 6A — CLOSE THE CONSOLIDATION TAIL
    goal      every one of the 1,712 stations is either verified or recorded as excluded
              with a reason; zero unexplained failures
    entry     D-1's corpus scan has returned and its result is written into §3
    do        1. if the scan shows source-side out-of-bounds coverage, decide whether the
                 fix belongs in the merge (already there) or also needs the sources
                 re-packaged -- record the decision, do not assume
              2. re-run one `merge rc=1` station by hand to get the full traceback
              3. check the 4 dead tasks for OOM (`sacct -o MaxRSS`), raise --mem if so
              4. clear affected products+results, relaunch `stage6.slurm`
    exit      `ls results/ | grep -c _FAILED_` returns 0, and
              verified + excluded == 1,712
    est       2-4 hours including diagnosis
    trap      do NOT delete a product without clearing its result JSON too; the merge's
              idempotence will otherwise skip the rebuild

  STAGE 6B — MASTER INDEX
    goal      `stations.parquet` + `station_days.parquet`, rebuildable from the shards,
              authoritative for nothing
    entry     6A exits clean
    do        one row per station: lat/lon, date range, days_any/days_Z/days_3c, bands,
              component slots, contributing campaigns, bytes, sha256, in_fps_manifest.
              one row per station-channel-day: source campaign, admitted/excluded, reason.
              MUST carry: the 346 no-vertical stations, the ~53 R-22 collisions, every
              exclusion with its reason, and the D-1 population once known.
    exit      index regenerated twice from the same shards produces identical checksums,
              and station/day totals reconcile against §2's measured numbers
    est       1-2 hours
    trap      this is the `MANIFEST.md` the 2026-09-30 atos archive promised and never
              wrote. Verify the artifact exists, not that the README says it does.

  STAGE 6C — SHIP AND VERIFY AT REST
    goal      the product is on atos and proven intact there
    entry     6B exits clean
    do        ship to atos:/volume1 (NOT terravibranium -- single 1 GbE port, saturates
              at 117 MB/s regardless of stream count; atos is 2.5 GbE)
              transfer whole files; never random-write HDF5 across the network
    exit      per-file sha256 computed ON ATOS matches the value recorded in the index,
              for every file; count and bytes reconcile
    est       ~1.7 TB at ~300 MB/s -> under 2 hours plus checksum time
    trap      uploaded is not verified. Do not retire the old archive at upload time.

  STAGE 6D — RETIRE THE STALE ARCHIVE
    goal      `/volume1/NetBackup/wavenet_archive/packaged_h5_ncf/` (1,013 shards, 451 GB,
              2026-09-30) is retired with a note recording why
    entry     6C exits clean -- verification passed, not merely transferred
    exit      a dated note exists beside the new archive explaining what the old one was
              and why it was superseded
    est       minutes
    trap      PI approval required before deleting; it is the only other copy on atos

  STAGE 6E — DEFERRED REPAIRS (do not start before 6D)
    D-3 re-measure R-19 repairability on ~30 stations
    D-4 re-package the ~53 R-22 stations from raw with (band, location) keying
    D-5 recovery pass for the 346 no-vertical stations
    D-6 diagnose the 85 zero-byte downloads
    Each is independently schedulable. Raw SEED must NOT be purged from scratch until
    D-3 and D-4 are resolved -- raw is their only input.

───────────────────────────────────────────────────────────────
5. HANDOFF PROTOCOL — write this block at the end of every stage
───────────────────────────────────────────────────────────────

  ## <STAGE ID> — <done | blocked> — <date>
  what changed on disk     paths and counts
  what was measured        numbers, with how they were obtained
  what was decided         and by whom
  what is still open       moved into §3 if it outlives the stage
  exit condition           the literal command run and its output
  next stage entry         anything the next stage needs that is not already in §1

  Then update §2, update §3, and clear the conversation. The next session reads this
  file and nothing else.

───────────────────────────────────────────────────────────────
6. TRAPS THAT HAVE ALREADY COST TIME IN THIS WORK
───────────────────────────────────────────────────────────────

  * A JOB THAT EXITS 0 MAY HAVE DONE NOTHING. The quota guard no-ops cleanly, so sacct
    recorded COMPLETED for 73 tasks that packaged nothing and the re-queue sweep went
    blind for a week. Count artifacts on disk, never exit codes (R-25, principle 17).

  * THE SAME TRAP INVERTED. The first Stage 6 run reported 208 failures with 299 correct
    products already written -- the merge died on its own status line after succeeding.
    Ask the artifact in both directions.

  * VALIDATORS STRICTER THAN WHAT THEY VALIDATE. Three false findings so far: "ragged
    coverage" (ragged is by design), "526 shards missing components" (~55% were epoch,
    location and N/E-vs-1/2 naming artefacts), and "1,667 of 1,667 mislabelled" (the real
    number was 16). Validate the validator against a known-good AND a known-bad case
    before believing a failing result (principle 14).

  * HORIZONTALS ARE NAMED N/E **OR** 1/2. Treating BH1 as different from BHN has produced
    a wrong completeness number on this project more than once. Map to slots Z/H1/H2.

  * NEVER SLICE A WHOLE CHANNEL DATASET. One channel can exceed a billion samples.
    Read `_coverage` first, then slice only the days you need.

  * ONE WRITER PER SHARD. `lockutil.acquire_station_lock()` enforces it; 106 stations were
    once packaged by 2-3 orchestrators at once and one shard was destroyed mid-write
    (R-26). Any new driver must also match ITS OWN job names in liveness checks -- that
    one-word mismatch is what caused it.

  * MEASURE THE LINK BEFORE PLANNING A TRANSFER. terravibranium has one live 1 GbE port
    and saturates at 117 MB/s however many parallel streams you add; a day was lost to
    assuming otherwise.

  * EARTHSCOPE: 5 CONCURRENT CONNECTIONS. obspy opens 3 per task by default, so an array
    at %23 is 69 connections. Set WAVENET_DOWNLOAD_THREADS=1 and cap the array at 5.
    Do not split downloads across clusters to evade it.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
