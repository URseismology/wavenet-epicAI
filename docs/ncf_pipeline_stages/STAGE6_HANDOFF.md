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

  LIVE JOBS -- CHECK BOTH CLUSTERS BEFORE DOING ANYTHING  (added 2026-12-05)

    RUN THIS, from axon-1. Do not hand-roll `squeue` -- see why immediately below.

      python3 src/wavenet_pipeline/00_waveform_acquisition/production/live_jobs.py

    It checks BOTH clusters' queues, BOTH login nodes' PROCESS TABLES, and the station
    locks, and exits non-zero if anything is live OR if any host could not be checked
    ("I could not look" must never be reported as "nothing is there"). Exit 0 is the only
    thing that means quiet.

    *** WHY THE PROCESS TABLE, AND NOT JUST `squeue` (added 2026-12-06) ***
    On 2026-12-06 the `squeue`-only gate below was satisfied and still missed an
    `inspector.py` that had been running **18 days 20 hours** on the BlueHive3 LOGIN NODE,
    started with `setsid nohup ... & disown`. It was archiving raw SEED to terravibranium
    and freeing the local copies the entire time. A detached login-node process is in NO
    scheduler record -- not `squeue`, not `sacct`, not now and not retrospectively -- so
    three separate investigations ruled it out "because no inspector job ran", and R-30
    spent a day concluding 25 stations had lost their only raw copy. They had not.
    PRINCIPLES.md principle A already said it: *read the scheduler to EXPLAIN, never to
    DECIDE*. The scheduler is a proxy; the process table is the artifact.
    Full account: CAMPAIGN_ISSUES.md R-30. The inspector was gracefully stopped 2026-12-06
    via `state/STOP`, which the poll loop checks between passes.

    The raw commands, for when the script cannot run:

      ssh bluehive3 'squeue -u tolugboj'        # Stage 6 work
      ssh bluehive  'squeue -u tolugboj'        # the PACKAGING campaign lives HERE
      ssh bluehive3 'ps -eo pid,etime,args -u $USER | grep -E "inspector|orchestrator"'
      ssh bluehive  'ps -eo pid,etime,args -u $USER | grep -E "inspector|orchestrator"'
      ls .../wavenet_ncf_production_v2/state/station_locks/      # who holds a shard now

    This section exists because the 2026-12-05 session opened with the handoff asserting
    the corpus was a finished measurement, and found an hourly `sweep_cron` on LEGACY
    BlueHive still re-packaging into the very directories Stage 6 reads. Two repair targets
    (XA.S14, XA.S16) were under an active packaging lock at that moment and a third
    (TM.SRDT) was rewritten mid-scan. Nothing in §5 asked "what is still RUNNING, and
    where", and `squeue` on BH3 -- where the file is written -- is empty.

    STATUS 2026-12-05: the campaign is QUIESCED for Stage 6 (PI approved). `sweep_cron`
    job 31675207 is held on legacy BH; already-running tasks were left to finish.
    Full rationale and the one-command reversal: `wavenet_ncf_production_v2/QUIESCED_FOR_STAGE6.txt`.

  ┌─────────────────────────────────────────────────────────────────────────────────┐
  │ DO NOT RELEASE `sweep_cron` — RELEASE GATE, standing until all three are met     │
  └─────────────────────────────────────────────────────────────────────────────────┘

    This is a STANDING rule, not a Stage-6 convenience. Releasing the hold restarts an
    hourly loop that re-queues 228 finished stations for ever (R-28) and consumed all five
    `urseismo` nodes for 24 h while delivering ZERO new stations. Clause T2 says an
    isolation state must name the condition that ends it, so here it is.

    Release ONLY when ALL THREE hold:

      1. R-28 HAS A TERMINAL STATE. `requeue_sweep.py` must stop re-queueing a station
         that fails identically: a retry budget plus a quarantine list, reported as a
         distinct population rather than as pending work. Equivalently, the 228 shards
         that hold data but carry no `package_ok` must be able to satisfy the done-test
         (the flag means "did THIS RUN add a day", not "is the shard complete").
         VERIFY: run `requeue_sweep.py --dry-run` twice an hour apart. If the orphan count
         and the station names are identical, the terminal state is not there yet.
      2. NO RELEASE IS IN FLIGHT. 6C is a tagged snapshot and needs the corpus to hold
         still while it checksums. `stage6_staleness.py` must exit 0 first.
      3. SCRATCH HAS HEADROOM. Below `WAVENET_QUOTA_STOP_PCT` (97) with real margin; it
         was 91.55% on 2026-12-05. Above it the guard no-ops cleanly and every task
         records COMPLETED having done nothing (R-25).

    If a one-off re-package is needed before the gate opens, do NOT release the cron for
    it. Submit an explicit, terminating list — `repack_tier1.slurm` is the worked example:
    64 named stations, builds its own index, ends when they are done.

    Releasing anyway is a CROSSING, not a decision: record it in `CAMPAIGN_ISSUES.md`
    under R-28 with the reason and the date, per PRINCIPLES.md.

───────────────────────────────────────────────────────────────
2. STATE AS OF 2026-12-06 (end of 6B)
───────────────────────────────────────────────────────────────

  CONSOLIDATION TAIL -- CLOSED. Every station is verified or excluded with a reason.

    full build ran 2026-12-04 13:52:59 -> 15:02:06, 69 minutes, 200/200 tasks COMPLETED
    6A repaired the 19 failures 2026-12-05 and re-merged 23 stations the live campaign
    had rewritten underneath the build.
    6B merged a further 63 on 2026-12-06 (job 2677683): 25 stale + 40 the worklist had
    never seen, minus 2 under a packaging lock.

    consolidated products              1,711   counted on disk
    excluded, no admissible channels      40   legitimate; recorded with reasons
    failing                                0   `ls results/ | grep -c _FAILED_`
    in the work list                   1,752   KZ.OTUK is the 1,752nd, still packaging

    channel-days in the product    7,248,371   summed over channels; this is NOT a
                                               station-day count, see the warning below

    1,711 + 40 = 1,751; the missing one is KZ.OTUK, which held a packaging lock through
    the whole of 6B and so was deliberately not merged. The corpus grew 1,712 -> 1,752
    because the tier-1 re-package created stations that had never been packaged at all.

  *** THE DAY TOTALS BELOW WERE DOUBLE-COUNTED. CORRECTED 2026-12-06. ***

    `usable_days.py` writes ONE ROW PER (campaign, station) -- 2,783 rows covering only
    1,709 distinct stations -- and then reports `sum(r["days_any"] for r in rows)`. Every
    one of the 1,074 stations present in both campaigns was therefore counted TWICE, and
    "stations with NO vertical day" counted ROWS, not stations. Re-running that script
    reproduces the old figures exactly, which is how this was confirmed rather than
    guessed.

    Worse, "present in both campaigns" overstates even what it claims: 596 of the 1,056
    two-campaign products are v1 and v2 HARDLINKED TO ONE INODE (verified by `stat`,
    `st_nlink=2`). Those two "contributions" are the same bytes on the same disk -- they
    were counted twice and they carry zero redundancy.

                              old (per-shard sum)   CORRECT (per-station union)
      days_any                        2,762,232              2,019,463
      days_Z   (Z-Z NCF)              2,391,321              1,787,529    88.5%
      days_3c  (3-component)          2,330,075              1,725,222    85.4%  <- QUOTE THIS
      stations with NO vertical day         346                    214

    USE THE RIGHT-HAND COLUMN EXTERNALLY. The old days_3c overstates by 35%. The new
    figures come from `stations.parquet`, which unions each station's coverage on the
    shared absolute day grid, so a day held by both campaigns is one day.

    Still true, and still the reason both columns exist: do NOT quote a per-shard maximum
    over channels -- the older figure of 1,299,727 was exactly that and describes a
    dataset nobody can cross-correlate.

  THE MASTER INDEX -- BUILT AND VERIFIED (6B)

    stage6/stations.parquet        1,999 rows, 913,643 B
                                   sha256 b35922b401fe0d053e11109be1f0c77a7ae9c5c5cb674e69
    stage6/station_days.parquet    7,249,874 rows, 27,078,705 B
                                   sha256 4b8d3251ca20d0447413d2566e817a63db345a946510a099
    stage6/index_manifest.json     row counts, digests and every total above

    Rebuilt from the shards by `stage6_index.py`; authoritative for nothing. 1,999 rows =
    the full manifest, so a station we do NOT hold is a row carrying a reason, not an
    absence the reader has to notice.

  NOT YET A RELEASABLE SNAPSHOT -- the campaign is still draining

    13 `sweep_r1dec_pk` tasks are still running on LEGACY BlueHive with 15-day walltimes,
    only ~2 days elapsed. They APPEND to 13 shards Stage 6 has already consolidated, so
    those products go stale again within ~30 min of any merge. Measured, not assumed: the
    two index passes are 45 min apart and all 14 affected shards GREW (+27.6 MB total), so
    this is real progress, NOT R-28's rewrite loop.

    CONSEQUENCE FOR 6C: `stage6_staleness.py` cannot reach 0 while those 13 tasks run, and
    re-merging them is a loop that does not terminate (principle D) -- each merge is
    overtaken within the hour. 6C's gate is therefore the CAMPAIGN DRAINING, not more
    merging. Either wait for the 13 to end, or ask the PI to cancel them; do not keep
    re-merging in the meantime.

  ADMISSION COSTS LITTLE

    2,648 of 2,786 shards are pure metres; 77 mixed; 61 with no metre channel at all.
    Bounded at 7.2% of station-days.

  STORAGE NEEDS NO WORK

    Shards are already gzip-compressed with one-day chunks: a 17.6 GB nominal array
    occupies 0.28 GB. Node-local build area on BH3 compute nodes is 175 GB at 536 MB/s.

───────────────────────────────────────────────────────────────
3. OPEN DEFECTS, IN PRIORITY ORDER
───────────────────────────────────────────────────────────────

  D-10 THE CORPUS'S OWN COVERAGE NUMBERS ARE OPTIMISTIC IN THREE SEPARATE WAYS
       *** NEW 2026-12-07, all three measured corpus-wide, none of them a merge defect ***

       None of these is wrong in the shards. They are all cases where a number the INDEX
       reports is not the number a CORRELATION can use, and each was found by reading the
       bytes rather than the index. Full write-up: `stage_7_pair_job_index.md` ROUND 5.

       a. PRESENCE IS NOT FILL. `derive_coverage` marks a day present on one nonzero
          sample. 6.07% of vertical days are below 99% full, 1.53% below 10%, and **4,524
          vertical station-days are entirely zero while flagged present** (proved empty,
          not merely unscanned: 0 of 1,788,040 index-present days went unread).
          Shared-day totals are 5.00% optimistic as a result, bracketed to 0.018 pp.
          IMPACT: an AMPLITUDE bias, not an SNR loss -- `coh_num` divides numerator and
          denominator alike. Dispersion picking is unaffected; attenuation and any
          cross-pair amplitude comparison are not. Fix is a `fill` column + an effective
          day count; the table exists at `run/stage7_fill/station_day_fill.parquet`.

       b. *** WITHDRAWN 2026-12-08. THIS WAS NOT A DEFECT. `days_Z` IS CORRECT. ***

          The entry used to read: "`days_Z` unions a station's vertical channels; a
          correlation reads one -- 1,788,040 union vs 1,736,703 best-single = 2.87%
          inflation, and do not quote `days_Z` externally without this."

          The first half is an observation and is true. The second half is an inference
          about the pipeline, and the pipeline already answers it the other way (PI,
          2026-12-08: "lhz and bhz are the same since they've been resampled to the same
          frequency"). Stage 3 decimates every channel to 1 Hz and
          `orchestrator.select_lowest_rate_band` keeps ONE band PER DAY -- "LH, else BH,
          else HH", the PI's rule of 2026-09-30, recorded in R-20. So a station's vertical
          channels are not alternatives competing for the same days; they are
          interchangeable sources for one 1 Hz stream whose days are filed under whichever
          band won that day, and they partly PARTITION the station's record.

          MEASURED BEFORE WITHDRAWING: 52.8% of a multi-channel station's days are held by
          exactly one channel, **51,102 station-days are held ONLY by a non-dominant
          channel**, and where both hold a day they agree -- median correlation 0.98 in the
          20-100 s band, lag exactly 0 on 91% of day-pairs.

          **`days_Z` and every `shared_days` built on it may be quoted as they stand.**
          What a correlation still needs is which dataset to open on a given day, which is
          a per-day fact and is carried by `day_jobs.channel`. Stage 7 ROUND 9.

       c. SAMPLING RATE IS NOT UNIFORM. Nine distinct rates; 99.03% of channel-days at
          exactly 1.0 Hz, but **24 vertical-bearing stations are off by more than 1e-4** --
          22 at 1.008065 Hz (697 samples of drift per day) and XA.S14 / XA.S16 at
          0.946429 Hz with two rates each. FastMSPEC's `prepare_data` refuses a dt
          mismatch outright, so those stations are not pairable with the bulk as they
          stand. A 40-station sample had previously concluded the corpus was uniform.

       STATUS: recorded, not acted on. (b) and (c) are PI questions 6 and 7 in Stage 7;
       (a) is PI question 2. No index was patched and no default was chosen.

  D-9  241 STATIONS CANNOT BE REPAIRED FROM ANYTHING WE HOLD   *** NEW 2026-12-05 ***
       RECORDED, DEFERRED by PI to issue-testing. Do not attempt these locally; no amount
       of compute will fix them, because the input is not on any disk we own.

       > [!WARNING]
       > **THE "WE HOLD NOTHING" CLAIM RESTS ON A REGISTRY THAT UNDERCOUNTS. 2026-12-06.**
       > `raw_seed_terravibranium.csv` lists 516 station directories under the v2 archive;
       > that tree actually holds **541**. The 25 missing rows are real raw -- 21.0 GB,
       > confirmed by opening the directories -- and they are what R-30 spent a day
       > reporting as permanently lost. The CSV was simply written (2026-12-05 06:56)
       > BEFORE the detached inspector archived them (17:42 the same day).
       >
       > So every figure derived from that registry is a LOWER BOUND on what we hold:
       > the 241 blocked, the 627 "manifest stations with no raw anywhere" (§7), and the
       > single-copy counts. Before scheduling ANY re-download campaign -- which recovers
       > only ~0.70x of a held copy and is capped at 5 connections -- re-run
       > `raw_seed_registry.py` against terravibranium and re-check the specific stations
       > by opening their directories, not by reading the CSV. The 25 found this way were
       > free; a re-download of them would not have been.

       Census of all 1,999 manifest stations against the merged raw registry and each
       product's own `_exclusions` (`unrepairable_census.py`, full table at
       `.../stage6/unrepairable_census.csv`):

         nothing needed                1,405
         re-package from raw             353   local compute only, no provider contact
         BLOCKED -- no raw anywhere      241   RE-DOWNLOAD IS THE ONLY ROUTE

       The 241, by what is wrong:
         218  never packaged at all
          16  R-22 location collision
           6  every channel failed admission (no metre data)
           1  R-19 units=counts

       WHY THEY ARE DIFFERENT FROM EVERYTHING ELSE IN §3. Every other repair is a
       re-package: local, free, no provider contact. These need the download half, which
       is capped at 5 concurrent connections (PROVIDER_LIMITS.md) and recovers only ~0.70x
       of what a held copy gives. So they are not "slower to fix", they are a different
       operation with a different throttle and a lossy result. Schedule them as a download
       campaign, never as part of a repair sweep.

       *** CLASSIFIED 2026-12-05. MOST OF THEM ARE NOT DOWNLOADABLE. ***
       Checked against the federated discovery manifest and our own download history
       (`blocked_download_plan.py`, table at `.../stage6/blocked_download_plan.csv`):

           KNOWN_ZERO_BYTE   217   routed, but a download ALREADY returned 0 bytes (D-6)
           ROUTABLE           23   real download targets
           ABSENT              1   no row in discovery at all

       So 217 of the 241 would RE-RUN A KNOWN FAILURE. D-6 is therefore 217 stations, not
       the 85 on record, and it -- not download capacity -- is the thing standing between
       us and this data. 218 are now RETIRED (see below); the 23 are in flight.

       THE 23: mostly GSN permanents with long spans -- IU.KEV, IU.TIXI, IU.MBWA,
       IU.JOHN, IU.MIDW, II.NIL, II.ARTI, IC.HIA, GE.PMG, N4.ABTX, N4.E62A, GB.JSA,
       GB.LRW and 10 others; 1,040 channel-epochs, spans back to 1993.

       *** A DOWNLOAD WAS LAUNCHED AND DID NOTHING. Job 2660376, 23 tasks, all COMPLETED
       in ~44 s each with exit 0, zero bytes fetched. Read the artifact, not the exit
       code (rule 17) -- this is R-25's signature exactly, caught only because the raw
       directories never appeared. ***

       WHY, and it is not a bug. `orchestrator.py:445` skips any station whose prior
       result carries `package_ok: true` -- the idempotent-resume guard that lets a failed
       array range be re-submitted without re-downloading what already succeeded. All 23
       have a successful v1 result carried into v2's results dir, so the skip fires BEFORE
       the download stage and `WAVENET_SKIP_PACKAGE=1` never gets a chance to apply.

       SO THE CORRECTED SEQUENCING -- download and R-22 are NOT independent in practice,
       though they are in principle. STEPS 1 AND 4 ARE DONE; 2 AND 3 ARE READY TO RUN:

         1. DONE 2026-12-05 -- D-4's (band, location) keying deployed and verified against
            both trees (fails on the unpatched one, passes on the patched one).
         4. DONE 2026-12-05 -- scratch relief tier 1, 4,551.3 GB (§8).

         2. STAGE ASIDE, then 3. RE-RUN. Use `stage_aside.py` (dry-run verified: 115
            artifacts -- 23 results and 92 shards across both campaigns and their qc
            sidecars). Then submit with download AND package together, NOT
            `WAVENET_SKIP_PACKAGE=1`, at `%5` with `WAVENET_DOWNLOAD_THREADS=1`.

       MOVE THE SHARD, NOT JUST THE RESULT. Clearing the result alone only defeats the
       idempotent-resume check. `write_channel_day` APPENDS into existing datasets, so for
       an R-22 station the newly-selected single location would be written into a dataset
       that already holds the collided mixture -- the contamination survives with correct
       data layered on top, and the station looks repaired without being repaired.

       ORDER THIS AFTER `s6close`. Staging the shards aside removes them from
       `packaged_h5/`, which is exactly the directory `s6close` rebuilds the worklist from.
       Do it first and those 23 silently drop out of the consolidation, leaving orphaned
       products behind. Wait for `s6close` to report, then stage aside, then submit.

       %5 with `WAVENET_DOWNLOAD_THREADS=1` is exactly the EarthScope cap -- when this is
       re-run, do not widen it and do not start another download campaign anywhere while
       it runs.

  D-10 RETIRED STATIONS -- CLOSED WITH A REASON, DO NOT REOPEN  *** NEW 2026-12-05 ***
       `.../stage6/RETIRED_stations.csv`, 218 rows, written by `retire_217.py`.

       This register exists because the SAME population has now been re-derived from
       scratch three times through three different lenses -- the sweep's "86 with no raw",
       the census's "241 blocked", and the plan's "217 known zero-byte" -- each costing an
       investigation. Every row carries what was tried, what came back, why retrying is
       worthless, and the NAMED CONDITION that would reopen it.

           D6_ZERO_BYTE       217   reopen ONLY when D-6 is diagnosed
           NOT_IN_DISCOVERY     1   reopen only if federated discovery later routes it

       Retirement does NOT mean the data is gone. It means the attempt has been made, the
       outcome is recorded, and repeating it is known to be worthless -- rule 18's terminal
       state applied to an investigation instead of a retry loop. A later audit noticing
       these stations missing is NOT grounds to reopen them; the reopen condition is.

  D-7  THE SAMPLING-RATE JITTER FIX WAS APPLIED AT ONE CALL SITE   *** NEW 2026-12-05 ***
       Full entry: CAMPAIGN_ISSUES.md R-27.
       *** DEPLOYED 2026-12-05 (PI). Verified functionally against the deployed artifact.
       The 8 affected stations still need re-packaging to realise the recovery. ***
       Severity: HIGH -- the single largest recoverable data loss currently known, and
       also half the reason the packaging campaign cannot converge.

       9,877 station-days are refused across 8 stations, EVERY one of them for
       `sampling_rate mismatch`. Split by relative difference:

           <= 5e-06   7,221 channel-days   float epsilon, the SAME rate -> recoverable
            8.0e-03     709 channel-days   genuine rate change -> correctly refused
            5.4e-02   8,245 channel-days   genuine rate change -> correctly refused

       The epsilon class is ~5,900 recoverable station-days, 5,839 of them in II.KAPI (a
       GSN station). Worst: II.KAPI 5,839 · XA.S14 1,733 · XA.S16 1,541 · BL.TRMB 423 ·
       YS.PL70 286 · II.RAYN 31 · RM.DLV 23 · GE.PSZ 1.

       THE FIX ALREADY EXISTED AND WAS INCOMPLETE. Commit 96e2dea (2026-09-28, "Fix silent
       data loss from float32 sampling-rate jitter -- II.NIL lost 591 of 4867 days") added
       `canonical_sampling_rate(sr, rel_tol=1e-4)` and applied it to the INCOMING trace
       only. Its own message named the line it did not fix:

           "write_channel_day's own 1e-6 ABSOLUTE tolerance is tripped by the larger end
            of the same jitter"

       `build_master_h5.py` still compared `abs(stored - new) > 1e-6`. Worse, the STORED
       `ds.attrs["sampling_rate"]` of any shard written before that commit keeps its legacy
       jittered value for ever, so canonicalising only the arriving value cannot help it.
       II.KAPI stores 0.999998664855957; days now arrive canonicalised to 1.0; the delta is
       1.335e-6, just over the threshold; refused, every run, for ever. This is
       PIPELINE_PRINCIPLES 12 for the sixth time.

       FIX (in `tree_20261205_6a`, NOT in the pinned tree): `canonical_sampling_rate` moved
       into `build_master_h5.py` as the SINGLE definition, imported by orchestrator, and
       applied to BOTH SIDES of the comparison. Verified against a table of real and
       synthetic pairs: all four observed jitter cases collapse to 1.0 and are accepted;
       1.008065, 0.946429, 1.0/2.0, 20.0/40.0 and 1.0/1.001 all still correctly refuse.

       DEPLOYED 2026-12-05 on the PI's decision, with the campaign quiesced and no PENDING
       array tasks (the 20 running tasks had already imported their modules, so none could
       pick the change up mid-flight). Rollback copies sit beside the originals as
       `*.pre_r27_20261205`.

         pinned tree BEFORE   build_master_h5.py 610662c8…  orchestrator.py 9a878316…
         pinned tree AFTER    build_master_h5.py a2595458…  orchestrator.py 5cdc489f…

       VERIFIED ON THE DEPLOYED ARTIFACT, not just the file: `test_r27_deployed.py` drives
       the real `write_channel_day` on a real HDF5 through the real import chain in the
       real conda env (principle 9 -- prove the environment, not just the code). All nine
       cases correct: the II.KAPI case and three other observed jitter pairs are now
       WRITTEN, while 0.946429, 1.008065, 1.0/2.0, 20.0/40.0 and 1.0/1.001 are still
       REFUSED.

       STILL OWED: the fix only stops NEW refusals. The ~5,900 already-refused station-days
       are realised only when those 8 stations are re-packaged, which is a campaign action.

  D-8  THE RE-QUEUE SWEEP HAS NO TERMINAL STATE            *** NEW 2026-12-05 ***
       Full entry: CAMPAIGN_ISSUES.md R-28.
       Diagnosed, not fixed. The hourly `sweep_cron` on legacy BH re-queued the same ~46
       `r1dec_pk` + exactly 18 `step4_retry` tasks every hour for 24 h with no downward
       trend, consuming all five `urseismo` nodes. On 2026-12-05 it produced ZERO new
       stations (25 shards written, all re-writes) against ~3.5/day over the preceding 12
       days, decaying.

       TWO CAUSES, both deterministic, neither fixable by retrying:
         a) `orchestrator.py` sets `package_ok = n_days_processed > 0`, i.e. "did THIS RUN
            add a day", not "is the shard complete". Days already packaged are skipped via
            the `done_days` checkpoint, so a FINISHED station reports package_ok=false for
            ever. 228 shards exist on disk with no package_ok result and can never satisfy
            `requeue_sweep.py`'s done-test. Mostly giants (II.KAPI 35,370 channels,
            BL.RCLB 24,796), so they hold the nodes for days each.
         b) 18 stations refuse deterministically with "refusing to package in raw counts:
            NO instrument response available" (the R-19/D-3 family).
       Plus D-7: a refused day is deliberately NOT marked done, so it is retried and
       re-refused every run, at ~2.6 h of preprocessing per attempt for II.KAPI.

       R-25 SAW THIS EXACT HAZARD AND FIXED ONE CAUSE. CAMPAIGN_ISSUES.md:1137 -- "would
       have produced 126 guaranteed failures, re-submitted hourly forever. The sweep now
       checks for raw and reports those separately instead." It needs a retry budget and a
       quarantine list, not a third special case.

       NOT a recurrence of R-26: checked for duplicate array tasks, found none, and the
       sweep's liveness check correctly matches its own `sweep_` job names.

  D-1  COVERAGE CLAIMING DAYS THE FILE DOES NOT HOLD        *** RESOLVED 2026-12-05 ***
       A `_coverage` bit whose day lies beyond the end of its channel array asserts data
       that is not there -- zeros presented as data, which for NCF cross-correlates
       silently rather than failing. Found via PS.TGY (BHZ days=31, both campaigns
       contributing 0).

       MEASURED across all 2,786 source shards (job 2655573):
           5 shards affected, 979 fabricated day-claims, in FOUR stations:
           XA.S14 441 d · XA.S16 351 d · PS.TGY 93 d (both campaigns) · AK.J26L 1 d
       All four were already among the 19 failures. 1,708 stations are unaffected.

       The defect does originate in the SOURCES, not in Stage 6, but it is bounded to
       these four. The merge now admits a day only when its samples were actually copied
       and records the shortfall as an exclusion naming the reason.

       NEAR MISS, recorded because it was worse than the defect. The first version of
       both the fix and the checker used `len // 86400`, which treats every channel's
       final PARTIAL day as out of bounds. 6,851 channels end on a partial day -- real
       truncated data. That fix would have silently deleted it across most of the corpus.
       It never ran (last merge 02:46, bad fix deployed 05:33, verified by sacct). Both
       now use a ceiling and treat a partial day as data.

  D-2  19 FAILING STATIONS                                  *** RESOLVED 2026-12-05 ***
       All 19 now hold a verified product: 183,449 channel-days recovered from stations
       that were total failures. NONE was excluded; every one produced real data.

       WHAT THE DIAGNOSIS BELOW GOT WRONG, measured by a read-only day-by-day scan of all
       15 shards (`scan_shard_corruption.py`, validated against a known-good and a
       known-bad station first, per principle 14):

         * "15 fail with inflate()" -- no. At least two (AT.MID, PQ.NAB2) returned rc=-11,
           a SIGSEGV with EMPTY stderr that no try/except can catch, and AT.MID's damage
           is "wrong B-tree signature", a structural fault, not a bad gzip block.
         * Nobody had seen a real traceback because `stage6_task.py` stored `err[:200]`.
           A Python traceback puts the exception TYPE on its LAST line, so truncating from
           the front kept the banner and discarded the only identifying part. Now `err[-600:]`.
         * THE CORRUPTION IS TINY: 141 bad channel-days out of 179,804 scanned = 0.078%.
           Option (a) as written -- "merge from the other campaign alone" -- would have
           discarded ~99.9% good data to avoid 0.1% bad. For AI.BELA it meant dropping
           v2's 20,000+ days to avoid 3. It was also unavailable far more often than
           assumed: 3 stations are v2-only, and TM.SRDT's "two campaigns" are ONE FILE
           (v1 and v2 are hardlinks, same inode -- so is PS.TGY).
         * THREE STATIONS WERE NOT CORRUPT AT ALL. II.RPN, NU.BILN and PQ.NAB2 looked
           unopenable because only their `_coverage` BITMAPS would not inflate. Every
           sample was intact.

       WHAT WAS ACTUALLY DONE -- option (a) applied at the DAY, not the campaign:
         merge: a run that fails to inflate falls back to the 86,400-sample chunk the shard
                was written with, so damage costs the day that carries it, not the run that
                contains it. Days left unclaimed stay available to the next contribution,
                which gives per-day campaign fallback for free.
         normalise: `--safe-copy` rebuilds a channel day-wise instead of `h5py.copy()`,
                which walks the chunk index and segfaults on a damaged B-tree. Applied
                AUTOMATICALLY as a retry when normalise dies (principle 4), not by hand.
         coverage: an unreadable bitmap is rebuilt FROM THE SAMPLES (a day is present iff
                it holds a nonzero sample -- the array is zero-filled, so "all zero" IS
                "absent" by construction, and a presence test taken from the data cannot
                fabricate a day). Recovered 8,042 channel-days: II.RPN BHE/BHN/BHZ 3,292,
                NU.BILN HHE 2,344, PQ.NAB2 HHZ 2,406.
       Every excluded day is recorded with its DAY INDEX and reason, which 6B needs and
       which the verifier now checks.

       Per-station scan evidence: `.../stage6/scan_d2/<STA>.json`.
       Pre-repair failure records kept at `.../stage6/results_failed_20261204/` (19 files).

       ORIGINAL DIAGNOSIS, 2026-12-05, kept for the record:

       15 of them fail with `OSError: Can't read data (inflate() failed)`. The gzip
       blocks inside the SOURCE shards are corrupt. Not a code defect, not OOM (all 720
       tasks COMPLETED), and not R-26: these stations are not in the concurrent-writer
       set. It is corruption at rest in v1/v2.

       WHY NORMALISE DID NOT CATCH IT. `h5py`'s `copy()` moves compressed chunks without
       inflating them, so a corrupt block passes straight through. The merge inflates and
       dies. This means corruption is INVISIBLE to any step that only copies -- worth
       knowing before trusting a shard that has only ever been copied.

       THESE ARE RECOVERABLE, NOT LOST. We hold the raw SEED (see §7). Re-packaging from
       raw regenerates the shard. Do NOT purge raw for these stations.

       The other 4 (XA.S14, XA.S16, PS.TGY, AK.J26L) are D-1's fabricated-coverage set
       and clear with the corrected merge.

       6A OPTIONS for the 15, in increasing cost:
         a) if only ONE campaign's copy is corrupt, merge from the other alone
         b) re-package from raw SEED (no provider contact; raw is on scratch/terra)
         c) exclude and record with the reason
       Decide per station; (a) is free and may cover most of them.

  D-3  R-19, UNITS=COUNTS, SCOPE UNKNOWN
       138 shards are affected. The design assumed ~77% repairable offline from embedded
       responses. Four stations re-packaged END TO END from raw came back in counts
       anyway (5C.IL17, 5G.D10, 6K.BRIO, YD.3H07) -- 4 of 4 against a claim of 77%,
       measured on the real repair path. Re-measure on ~30 stations before planning any
       repair campaign.

  D-4  R-22 LOCATION COLLISIONS, 210 STATIONS -- NOT ~53   *** RE-RECOUNTED 2026-12-06 ***

       210, not 206: the four extra are among the 63 stations 6B merged. The authoritative
       list is now a query, not a file -- `stations.parquet` carries `r22_collision` per
       station, recomputed on every index rebuild, so this number cannot drift again.


       THE FIX IS SMALL AND ALREADY WRITTEN; THE RE-PACKAGING IS THE JOB.
       Located 2026-12-05 at `terravibranium:/RAID6/lab_archive/brazil_acq/code_r22/`,
       diffed against `code_pre_r22/`: **41 lines, ONE function**. It is Option 2 from
       R-22's own entry (pick one location as the function already picks one band):

           by_group.setdefault((tr.stats.channel[:2], tr.stats.location), []).append(tr)

       Lowest rate wins for location exactly as for band. Deliberately NOT most-days --
       that would select BL.IPNA's loc 01, the one instrument there whose calibration is
       wrong; and choosing on sensitivity would mean judging data quality from metadata,
       which that function does not do.

       EFFORT, honestly split:
         port + verify   SMALL. The diff is 41 lines, but `orchestrator.py` has moved a
                         long way since 2026-10-15 (R-27, rate admission), so port the
                         CHANGE, never the file. Verify on a known collision -- CU.GRTK
                         (BH1;BH2;BHE;BHN;BHZ over two locations) or DK.NEEM (eight
                         channels over four). Hours.
         re-package      LARGE. 206 stations, 190 of them with raw in hand. This is the
                         biggest single repair outstanding and it is ~4x what the plan
                         assumed.
       NOTE Option 2 DISCARDS an instrument rather than keeping both. That is a deliberate
       recorded choice instead of a silent overwrite, which is strictly better than today,
       but it is not lossless -- Option 1 (key by `LOC.CHA`) keeps everything at the cost
       of a schema change every consumer must follow. The choice was made for Brazil, where
       one location was badly calibrated; the global corpus may not be so convenient.
       Re-confirm before deploying at scale.
       The "~53" below was a sample, not a census. Counting the `r22_collision` flag in
       every product's own `_contributions` table gives 206: 190 of them hold raw and can
       be re-packaged locally, 16 have no raw anywhere and are in D-9's blocked set. This
       makes D-4 roughly 4x the job the plan assumed, and it is the largest single
       re-packaging item outstanding. Per-station list: `.../stage6/unrepairable_census.csv`.
       Confirmed live, not theoretical: CU.GRTK holds BH1;BH2;BHE;BHN;BHZ across two
       location codes, DK.NEEM eight channels across four. CANNOT be repaired after the
       fact -- packaged shards have no location dimension, which is the defect itself.
       Needs re-packaging from raw with (band, location) keying, which was written and
       unit-tested on 2026-10-15 and has never been deployed.

  D-5  214 STATIONS WITH NO VERTICAL DAY   *** RECOUNTED 2026-12-06, WAS "346" ***
       PI decision 2026-12-04: record as known gaps in the index, do not repair before
       shipping. DONE -- `stations.parquet` carries `has_vertical`, `slot_Z/H1/H2` and
       `days_Z` per station, so the set is a query rather than a list that goes stale.

       346 was never a station count. It counted ROWS of `usable_days.csv`, which has one
       row per (campaign, station), so a station lacking a vertical in v1 but holding one
       in v2 contributed 1. Collapsing that same file to one row per station gives 184;
       the product-side count is 214, the difference being days the merge legitimately
       removed (units != m at admission, and D-1's fabricated coverage -- PS.TGY lost its
       BHZ entirely and so JOINED this set). 214 is the number to use; it is measured on
       what we actually hold. See §2 for the same error in the headline day totals.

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

  STAGE 6A — CLOSE THE CONSOLIDATION TAIL          *** DONE 2026-12-05, block in §5 ***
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

  STAGE 6B — MASTER INDEX                          *** DONE 2026-12-06, block in §5 ***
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

  STAGE 6C — SHIP AND VERIFY AT REST                    *** DONE 2026-12-07 ***
    RESULT: 1,712 products / 2.1 TB at
    `atos:/volume1/NetBackup/wavenet_ncf_archive/`, every one hashed ON ATOS and matched
    against the index. Release `20261207_v1`. The index is committed INSIDE the archive,
    and a re-plan against it returns 0 to ship -- the incremental baseline is proven, not
    asserted.

    IT PROVED ITSELF ON DAY ONE. The bulk ship ran while `s6close` was re-merging, so by
    the time it finished the corpus had moved (1,711 -> 1,712 products) and one rsync task
    had died reading a file replaced underneath it. Hashing the whole archive found
    **1,707 of 1,712 already byte-identical**; the correction was **5 files / 6.7 GB**,
    not 2 TB. That is the entire argument for shipping an index with the shards.
    goal      the product is on atos, proven intact there, and CAN BE GROWN LATER
    entry     6B exits clean
    tool      `stage6_ship.py plan | send | verify | commit`
    do        ship to atos **inside a share** -- `/volume1/NetBackup/wavenet_ncf_archive`.
              `/volume1` itself is root-owned 0755, so `mkdir /volume1/<x>` is Permission
              denied for our account, and that failure reaches rsync as a server which
              exits instantly: "connection unexpectedly closed (0 bytes received), code
              12". That reads like a network fault and is not one.
              NOT terravibranium -- single 1 GbE port, saturates at 117 MB/s regardless of
              stream count; atos is 2.5 GbE and measured 236 MB/s on one stream.
              SIX parallel tasks, not 48: one stream is already near the link ceiling.
              Transfer whole files; never random-write HDF5 across the network.
    exit      per-file sha256 computed ON ATOS matches the value recorded in the index,
              for every file; count and bytes reconcile
    est       2,101 GB at ~240 MB/s -> ~2.5 h, plus ~1 h to hash on atos
              (measured: atos sha256 runs at ~600 MB/s, Ryzen V1500B has SHA-NI)
    trap      uploaded is not verified. Do not retire the old archive at upload time.

    *** THE ARCHIVE IS INCREMENTAL AND ADDITIVE. Added 2026-12-06 (PI asked for it). ***

      The original 6C above was a one-shot copy, which produces an archive that CANNOT be
      grown: nothing in it records what it already holds, so adding next month's
      re-packaged stations would mean re-shipping all 2 TB. That is precisely how the
      2026-09-30 archive on this same NAS became unusable -- its README promises per-file
      provenance in a `MANIFEST.md` that does not exist, so nobody can say what is in it.

      SO THE INDEX SHIPS WITH THE SHARDS, and is the baseline for every later sync:

        <archive>/shards/<NET>.<STA>.h5
        <archive>/index/{stations.parquet, station_days.parquet, index_manifest.json}
        <archive>/releases/<id>.json      what that sync shipped, and what was stale
        <archive>/README.md

      A later update is: rebuild the index, `plan` (diff `product_sha256` against the
      archive's own index copy), `send` only the differing shards, `verify` on atos,
      `commit` the new index. The first release is just the case where the archive index
      is absent and all 1,711 differ.

      WHY sha256 AND NOT mtime/size: a consolidated product is REBUILT wholesale when its
      sources change (merge writes a tmp and renames), so "changed" is a whole-file
      question and the hash is the only answer a `touch` cannot fake.

      THIS IS WHAT MAKES THE 13 STALE STATIONS RECOVERABLE. They ship now flagged
      `stale=true`. When the legacy packagers finish and those stations re-merge, the next
      `plan` sees 13 differing hashes and ships 13 files -- not 2 TB.

      Do NOT hand-edit `index/stations.parquet` in the archive. It is the baseline.

    *** SHIPPED WITH THE RELEASE GATE OPEN -- a recorded CROSSING, PI 2026-12-06. ***
      `stage6_staleness.py` exits 1 (13 stale, 1 missing) and cannot reach 0 while the 13
      legacy packagers run. Full reasoning in CAMPAIGN_ISSUES.md under R-28.

  STAGE 6D — RETIRE THE STALE ARCHIVE                   *** DONE 2026-12-07 ***
    RESULT: RETIRED, NOT DELETED (PI, 2026-12-07: "retire don't delete"). Nothing was
    removed or moved; both archives are intact at 1,013 and 1,712 shards. Two files were
    ADDED beside the old archive:

      packaged_h5_ncf/MANIFEST.md   1,013 rows: station, bytes, mtime, **sha256 computed
                                    on atos**, and superseded / ONLY-COPY-HERE.
                                    *** This is the file the README has promised since
                                    2026-09-30 and which did not exist. ***
      packaged_h5_ncf/RETIRED.md    the dated note: what it is, what supersedes it, why,
                                    and why it is KEPT rather than deleted.

    MEASURED, by hashing all 450 GB on atos (~40 min, ~200 MB/s):
      shards                 1,013
      bytes                  483,352,698,252
      superseded               990   a consolidated product for that station exists
      ONLY-COPY-HERE            23   it does not
    The 23 reproduce the earlier name-set comparison exactly, now by per-file check.

    WHAT THE MANIFEST DELIBERATELY DOES NOT CLAIM. The README promised per-file CAMPAIGN
    provenance. That is NOT recoverable: the mirror was a flat union of `packaged_h5`
    across campaign roots and the root-of-origin was never recorded at copy time. The
    manifest says so outright rather than implying a cover that does not exist. It records
    what is measurable — size, mtime, sha256, and whether a consolidated product exists.
    Note `superseded` means a product for that STATION exists, NOT byte-identity: the new
    product is a merge and is a different, strictly more complete file by construction.

    Working evidence kept at `wavenet_archive/_6d_work/` (rows.txt, counts.txt, the two
    scripts).

    goal      `/volume1/NetBackup/wavenet_archive/packaged_h5_ncf/` (1,013 shards, 451 GB,
              2026-09-30) is retired with a note recording why
    entry     6C exits clean -- verification passed, not merely transferred
    exit      a dated note exists beside the new archive explaining what the old one was
              and why it was superseded
    est       minutes
    trap      PI approval required before deleting; it is the only other copy on atos

    ┌─────────────────────────────────────────────────────────────────────────────────┐
    │ WHAT IS BEING RETIRED, AND WHY — answering the PI's question, 2026-12-07         │
    │ *** AND WHY IT SHOULD NOT BE A DELETE. 23 STATIONS LIVE ONLY THERE. ***          │
    └─────────────────────────────────────────────────────────────────────────────────┘

    WHAT IT IS. A 2026-09-30 mirror of the then-current PACKAGED shards -- the
    per-campaign, one-file-per-station output of `orchestrator.py`, before consolidation.
    Per its own README: response removed (DISP, water level 60), decimated to 1 Hz,
    high-passed above 1/3600 Hz. Preprocessed single-station waveforms, NOT NCFs.

      old   /volume1/NetBackup/wavenet_archive/packaged_h5_ncf/packaged_h5/
            1,013 shards · 451 GB · 2026-09-30
      new   /volume1/NetBackup/wavenet_ncf_archive/
            1,712 shards · 2.1 TB · release 20261207_v1 · shards/ index/ releases/ README

    WHY IT IS SUPERSEDED. Four reasons, in order of how much they matter:

      1. IT CANNOT SAY WHAT IT HOLDS. Its README promises per-file campaign provenance in
         a `MANIFEST.md` "in this directory". **That file does not exist and never did** --
         re-confirmed by `ls` on 2026-12-07, as it was by `find` on 2026-10-08. So the
         archive records WHICH stations it holds and not WHICH CAMPAIGN produced each, nor
         at what code version, though its README says it does. Closing exactly that gap is
         what the 6B master index was for.
      2. IT IS A UNION OF PER-CAMPAIGN SHARDS, NOT CONSOLIDATED PRODUCTS. A station present
         in both v1 and v2 appears as whichever shard was mirrored, with no merge. The new
         archive holds ONE product per station with both campaigns merged on the shared
         absolute day grid, and `_contributions` recording what went in.
      3. IT CANNOT BE GROWN. Nothing in it records what it already holds, so adding a
         re-packaged station means re-shipping. The new archive ships its index WITH the
         shards, which is what made 6C's correction 5 files / 6.7 GB instead of 2 TB.
      4. IT IS 68 DAYS STALE AND 699 STATIONS SHORT. It predates STEP 4's 293 rebuilt
         stations, v2's growth, R-1, and the whole terravibranium/SAmer set.

    *** THE FINDING THAT CHANGES THE ACTION. Measured 2026-12-07, not assumed. ***

    Comparing the two archives' station lists directly: 722 stations are in the new and not
    the old, as expected -- and **23 are in the OLD and NOT in the new**, holding ~4.5 GB:

      YT.LPLY 1.00 GB · Z7.LA01 519 MB · XA.SA29 337 MB · XI.RIYD 321 MB · XB.CHAZ 308 MB
      XB.PAPL 254 MB · XB.POP2 250 MB · KZ.AB06 248 MB · AF.IFE 227 MB · KS.SH2B 199 MB
      XB.KAPU 185 MB · XU.COVA 100 MB · XF.STC5 97 MB · XG.HUB03 92 MB · XG.SAB01 81 MB
      7B.SB03 63 MB · YD.3H07 61 MB · YC.SBF4 56 MB · 6K.BRIO 22 MB · XF.DN3C 14 MB
      ZR.N1317 5.7 MB · YQ.N002 1.6 MB · 5C.IL17 1.3 MB

    They are absent from the new archive for a legitimate reason -- 20 are
    `excluded_no_admissible_channels` and 3 are `retired D6_ZERO_BYTE` -- so consolidation
    was right to drop them. **But "we chose not to admit it" is not "it does not exist".**
    These shards hold real bytes; admission refused them (R-19 units, typically counts
    rather than metres), and R-19 is an OPEN item in 6E, not a closed one.

    THE THREE THAT MATTER MOST. `YC.SBF4`, `YQ.N002` and `ZR.N1317` are retired as
    D6_ZERO_BYTE, and the index says they have **no source shard on scratch (v1 or v2) and
    raw_copies = 0**. Yet each has a real shard in the old archive -- 56 MB, 1.6 MB and
    5.7 MB. Either the zero-byte classification is wrong for them or their scratch copy was
    removed after 2026-09-30. Either way, **for those three the 2026-09-30 atos archive is
    the only copy we know of**, and clause T3 says never purge a single copy to make room.

    SO THE RECOMMENDATION IS: RETIRE, DO NOT DELETE.
      a. Write the dated note beside the new archive (the stated exit condition). That is
         all 6D actually requires, and it costs minutes.
      b. Before any deletion, COPY the 23 shards into the new archive under a clearly
         separate prefix -- e.g. `shards_unadmitted/` -- with a line in the release JSON
         saying they are not consolidation inputs. ~4.5 GB against 40 TB free.
      c. Then the remaining 990 shards are genuinely redundant and deleting them reclaims
         451 GB on a volume that is 7% full. There is no space pressure forcing (c) at all.
      d. Re-verify (b) landed before doing (c). Uploaded is not verified -- 6C's own trap.

    *** RESOLVED BY THE PI 2026-12-07: "RETIRE DON'T DELETE." Option (a) only. ***
    (a) is done — see the DONE block at the top of 6D. (b), the rescue copy, was
    deliberately NOT done and should not be: its only purpose was to make (c) safe, and
    with no deletion the 23 shards are already safe where they are. Copying
    non-consolidated shards into the new archive's `shards/` would also contaminate the
    very index that makes incremental syncs work — `plan` diffs `product_sha256` against
    it, and a file with no row in the consolidation would show up forever as drift.
    Evidence: `run/stage7_fill/clock_and_archive.json`, and the new `MANIFEST.md` itself.

  STAGE 6E — DEFERRED REPAIRS (do not start before 6D)
    D-3 re-measure R-19 repairability on ~30 stations
    D-4 re-package the ~53 R-22 stations from raw with (band, location) keying
    D-5 recovery pass for the 346 no-vertical stations
    D-6 diagnose the 85 zero-byte downloads
    Each is independently schedulable. Raw SEED must NOT be purged from scratch until
    D-3 and D-4 are resolved -- raw is their only input.

───────────────────────────────────────────────────────────────
7. RAW SEED REGISTRY — where every copy lives
───────────────────────────────────────────────────────────────

  WHY IT MATTERS. Raw SEED is the input to every repair still owed (R-19's response fix,
  R-22's location re-keying, and now D-2's corrupt shards). Re-downloading recovers only
  ~0.70x of what we already hold, because daily windows draw throttling and
  MassDownloader drops the throttled intervals silently (measured 2026-10-06). A copy on
  disk is worth MORE than the provider's copy, so losing track of one is equivalent to
  losing data. DO NOT PURGE until D-2, D-3 and D-4 are resolved.

  MEASURED 2026-12-05 by `raw_seed_registry.py` (read-only, one `find` pass per root):

    host            root                                        stations        size
    bluehive        wavenet_ncf_production_v2/scratch_work            756   17,009.7 GB
    bluehive        wavenet_ncf_production/scratch_work               385        0.1 GB
    terravibranium  lab_archive/wavenet_ncf_raw_seed/{v1,v2}            -   19,651.9 GB
    terravibranium  lab_archive/brazil_acq                             -      966.1 GB
    terravibranium  lab_archive/PrjXX_SAmericaNoise                    -   10,773.3 GB
                                                                      TOTAL ~48.4 TB

  csv: .../stage6/raw_seed_bluehive.csv        (1,141 rows, correct)
       /RAID6/lab_archive/raw_seed_terravibranium.csv

  *** COMPLETE 2026-12-05. All three items done. ***

  > [!WARNING]
  > **EVERY NUMBER BELOW IS A LOWER BOUND. 2026-12-06.** The terravibranium scan lists
  > **516** station directories under `wavenet_ncf_raw_seed/v2`; that tree holds **541**.
  > The 25 missing are real raw (21.0 GB, confirmed by opening the directories) and are
  > exactly the population R-30 reported as permanently lost. Nothing is wrong with
  > `raw_seed_registry.py` -- the CSV was written 2026-12-05 06:56 and a detached
  > inspector archived those 25 at 17:42 the same day, so the registry is simply OLDER
  > than the filesystem it describes.
  >
  > The practical rule, which §8 already states for purging and which applies just as much
  > to planning a download: **re-scan immediately before use, and confirm the specific
  > station by opening its directory.** "627 manifest stations with no raw anywhere" means
  > "627 the last scan did not see". A station wrongly in that set costs a re-download that
  > returns ~0.70x of a copy we already own.

  MERGED REGISTRY: `.../stage6/raw_seed_registry_merged.csv`  (5,230 stations)
  built by `raw_seed_merge.py` from the four per-root inventories.

    stations with raw held somewhere     5,230        47.2 TB
    SINGLE COPY -- irreplaceable         4,675        23.7 TB   <- never purge these
    held on a single HOST                4,759        25.3 TB   <- lost with that host
    2 or more copies                       555

    manifest stations                    1,999
      with raw somewhere                 1,372
      with NO raw anywhere                 627   <- re-download is the only route

  THE 627 IS THE NUMBER THAT MATTERS FOR 6E. About 340 stations have a packaged shard but
  no retained raw (the inspector purges raw for verified stations), so R-19's response fix
  and R-22's location re-keying CANNOT be done offline for those -- they need a
  re-download, at 5 concurrent connections. Decide that before promising a repair date.
  Note the sweep's own "86 stations have NO RAW" counts only BH3 scratch; 627 is the
  figure across every host we hold.

  by root:
    bluehive-scratch  wavenet_ncf_production_v2/scratch_work          756 sta  17,009.7 GB
    terravibranium    lab_archive/wavenet_ncf_raw_seed/v2             516 sta  10,796.0 GB
    terravibranium    lab_archive/PrjXX_SAmericaNoise/2_Data/2_RoverDB 4,061 sta 10,766.1 GB
    terravibranium    lab_archive/wavenet_ncf_raw_seed/v1             464 sta   8,855.9 GB
    terravibranium    lab_archive/brazil_acq/scratch_work              14 sta     885.1 GB
    bluehive-scratch  wavenet_ncf_production/scratch_work             385 sta       0.1 GB

  HOW THE LAYOUT PROBLEM WAS FIXED, generally rather than per tree. `raw_seed_registry.py`
  took the first path component under its root as the station, which is why pointing it at
  `wavenet_ncf_raw_seed` attributed 19.6 TB to "2 stations". It now takes `--depth N`:
  depth 1 for `scratch_work/<STA>` (BlueHive, brazil_acq), depth 2 for
  `2_RoverDB/<NET>/<NET>-<STA>` (SAmerica). Station names normalise `BL_BESB` and `GE-LVC`
  alike to NET.STA, replacing only the FIRST separator.

───────────────────────────────────────────────────────────────
8. SCRATCH IS FINITE — the relief plan, when it starts to bind
───────────────────────────────────────────────────────────────

  STATE 2026-12-05: 95,752 GB of 102,400 soft / 104,448 hard = 91.6%. The guard trips at
  97% (`WAVENET_QUOTA_STOP_PCT`) and when it trips it NO-OPS CLEANLY -- every task records
  COMPLETED having done nothing (R-25). So headroom is not a comfort question.

  Raw SEED on BlueHive scratch is 916 stations / 17,009.7 GB, and most of it is already
  safe to release. Measured by `scratch_relief_plan.py` against the merged registry and
  the verified-product list (table: `.../stage6/scratch_relief_plan.csv`):

      PURGEABLE       456 sta   7,525.3 GB   product verified AND raw held in >=2 places
      MOVE            372 sta   9,343.8 GB   product verified, scratch holds the ONLY copy
      KEEP_REPAIR      24 sta      47.5 GB   product not verified -- raw is repair input
      KEEP_INFLIGHT    64 sta      93.2 GB   a running job is reading it right now

  **7.5 TB can be reclaimed with NO transfer at all**, which more than doubles the current
  6.6 TB of headroom. Do that before contemplating anything that moves bytes.

  The other 9.3 TB requires copying to terravibranium first. Budget it from the LINK, not
  the cluster: terravibranium has one live 1 GbE port and saturates at 117 MB/s however
  many parallel streams are added (measured 2026-10; a day was lost to assuming otherwise).
  That is ~23.8 h for the full 9.3 TB.

  ORDER, and purge is always last:
    1. PURGEABLE -- re-verify the second copy still exists, THEN remove. Never trust the
       registry's copy count without re-checking the specific station.
    2. MOVE -- rsync to terra, checksum ON TERRA, and only then remove from scratch. A
       move with a checksum, never a delete (clause T3; R-29's 241 stations are the bill
       for the last time raw went without one).
    3. Re-run `raw_seed_registry.py` + `raw_seed_merge.py`. A stale registry turns T3 into
       a guess, and T3 is the only thing standing between "reclaim space" and "lose data".

  TIER 1 EXECUTED AND VERIFIED 2026-12-05, PI approved ("purge so long as we know there is
  a backup on Terra"). 324 stations, 4,551.3 GB, of which 202 held real raw under the v2
  root and 122 were v1-root residue worth 0.020 GB between them.

    journal          202 removals, 4,551.3 GB, 0 errors
    ARTIFACT CHECK   0 of 324 tier-1 directories survive (stat'd, not inferred)
    scratch_work     761 entries remaining
    elapsed          2,270 s

  Confirmed from the filesystem rather than the exit status, which is not idle ceremony
  here: the dry-run that preceded this was KILLED at its walltime and still surfaced as
  "completed (exit code 0)" (rule 17, in our own tooling, twice in one day).

  THE GUARD THAT MADE IT SAFE, and it is the part to copy next time. Every one of the 324
  was confirmed to have a copy under `/RAID6` on terravibranium BY OPENING THE DIRECTORY --
  files counted, bytes summed past a 1 MiB floor -- not by reading the registry's copy
  count. That mattered twice:
    * 39 of the original 456 candidates had NO usable second copy in the form the registry
      implied. Trusting the CSV would have deleted their only raw (rule 7).
    * the CHECK ITSELF was wrong first time: it omitted the SAmerica tree's nested
      `<NET>/<NET>-<STA>` layout and returned 39 false MISSINGs -- rule 14's failure mode
      inside the check guarding an irreversible delete. Corrected and re-run before use.
  A pre-execution assertion re-confirms all 324 resolve to a `/RAID6` path and refuses
  otherwise. Journal of every removal, written before it happened:
  `.../stage6/purge_journal.log`.

  TIER 2 (113 stations, 2,899 GB) IS DELIBERATELY HELD. Those products verify cleanly but
  still owe an R-22/R-19/D-2 repair, and verification checks the merge, not the defect
  list. Purging them loses no data -- the terra copy stands -- but it puts their repair
  input behind the 117 MB/s port. Release them only once their repair has been done.

  QUOTA REPORTING LAGS. `/software/circ/share/quota-rep/<gid>` is regenerated DAILY, so
  freed space does not appear there -- or to `scratch_quota()`, or to the 97% guard that
  reads it -- until the next refresh. Do not conclude a purge failed because the number
  did not move, and do not expect the guard to lift the same day.

───────────────────────────────────────────────────────────────
5. HANDOFF PROTOCOL — write this block at the end of every stage
───────────────────────────────────────────────────────────────

  ## <STAGE ID> — <done | blocked> — <date>
  what changed on disk     paths and counts
  what was measured        numbers, with how they were obtained
  what was decided         and by whom
  what is STILL RUNNING    on WHICH cluster, with the squeue line -- added 2026-12-05
                           after a whole packaging campaign went unrecorded because the
                           file was written from the cluster it was not running on
  what is still open       moved into §3 if it outlives the stage
  exit condition           the literal command run and its output
  next stage entry         anything the next stage needs that is not already in §1

  Then update §2, update §3, and clear the conversation. The next session reads this
  file and nothing else.

───────────────────────────────────────────────────────────────

## STAGE 11 — LAUNCHED, THREE ARMS RUNNING · 12A DONE · R25 DONE — 2026-12-21

  ### STILL RUNNING — BH3, check this first

      ssh bluehive3 'squeue -u tolugboj -o "%.11i %.12j %.9P %.2t %.11M %R"'

  | job | arm | `--mem` | out |
  |---|---|---|---|
  | **2899608** | `s11nw3.5` | 58 G | `run/stage11/arm_nw3.5` |
  | **2899609** | `s11nw11.0` | 69 G | `run/stage11/arm_nw11.0` |
  | **2899610** | `s11nw40.0` | 115 G | `run/stage11/arm_nw40.0` |

  All three `-p standard --qos standard --array=0-23 -t 4-23:00:00`. At the time of
  writing 5 tasks of 2899608 were `R` on `bhdrb6x0171`, the rest `PD (Priority)`.
  **Nothing else of ours is running.** `sweep_cron 31675207` is still `PD/JobHeldUser` on
  legacy BH and was NOT released. 6E not started. Tier-2 purge still held. Inspector still
  stopped.

  ### WHAT CHANGED ON DISK

  New in the repo and in the pinned tree `code/tree_20261013_r20/production/`:
  `stage11_arm.slurm`, `stage11_launch.py`, `stage11_probe.py`, `stage11_pack.py`,
  `stage9_illumination.py`. New docs: `stage_11_production_run.md`,
  `stage_12_dispersion_products.md`, the R25 results block in
  `stage_9_window_bandwidth.md`, and `report/` (a 19-page LaTeX progress report,
  Stages 0–12, also delivered to repovibranium at
  `Drive/1.UofR_Seismology/3_Projects/Prj13_GlobalTomography/wavenet_ncf_pipeline/`).

  Our own AkiEstimate tree at `run/stage12a/AkiEstimate` — built, NOT the Prj5 copy, whose
  objects and binaries were deleted before building so a build could not "succeed" by
  reusing them.

  ### WHAT WAS MEASURED

  **NW rule re-derived independently and it reproduces the entry block exactly.** 3.5 →
  9,480–19,989 km, 11.0 → 2,985–7,007, 40.0 → 829–1,996. Nothing changed.

  **Four probes, chunk 10, first 2 days = 53,155 pair-days** (the unit Stage 8 measured),
  all COMPLETED, `preflight 4 passed / 0 crossed`, 0 skipped, 0 off-rate refusals:

  | arm | K | s/pair-day | MaxRSS |
  |---|---|---|---|
  | NW 3.5 | 2 | 0.03611 | 31.2 G |
  | NW 11.0 | 16 | 0.03835 | — |
  | NW 40.0 | 72 | 0.04452 | 35.6 G |
  | control (Stage 8 cfg) | 36 | 0.04627 | 21.3 G |

  Emit confirmed byte-exactly: `partial_chunk010.npz` = **19,486,456,196 bytes** =
  28,179 × 43,219 complex128, plus a manifest with host fingerprint and sha256.

  **Corpus cost 3,589 task-h = 28,712 core-h. Wall ≈ 56 h at 72 concurrent tasks.** The
  entry block's "5.8 h at 96×8" divided by the parallelism TWICE — 0.0332 s/pair-day is
  already an 8-thread wall rate. Hardware factor measured, not assumed: **1.394×**
  (urseismo Xeon 6126 vs standard Xeon 6330).

  ### THREE THINGS THAT WOULD HAVE GONE WRONG SILENTLY

  1. **NW=3.5 probe OOM-killed at 14 G.** The launcher scaled the probe accumulator by
     `max_days/chunk_days`. **Pair coverage saturates**: chunk 10 has 229 days / 43,833
     pairs but its first 2 days already touch 28,179 (64%). Probes are now sized exactly
     like arms.
  2. **All four probes refused by `preflight.environment.squeue`** — `--export=<assignments>`
     strips PATH. Fixed by restoring PATH in `stage11_arm.slurm`, **not** by crossing the
     check. Crossing it buys a green run by disabling the thing that found the problem.
  3. **Three lunar stations were on the first R25 maps.** `present_in_corpus` is a statement
     about the FILESYSTEM and stays true for the retired Apollo products; their coordinates
     are SELENOGRAPHIC, so XA.S12/S14 plot in the South Atlantic and XA.S16 over Angola.
     `_stations()` filtered on `present_in_corpus & has_vertical` → 1,497. Caught by
     comparing against the 1,494 every other document quotes, not by looking at the map.
     The legend also carried a hardcoded "1,493" matching no index on disk; it is now
     computed. **`not_earth` is not optional in any station filter.**

  ### 12A — AkiEstimate VALIDATED END TO END (legacy BH, gsl/2.5, python/2.7.12)

  step 1 **bytewise identical** · step 2 **relL2 = 0.000e+00** · step 3 **4.09e-14**.
  Rayleigh-only vs the joint known-good: **8.09e-04**, worst 0.38%.
  **3.2 min for all three stages on one pair**, against the 20 min/pair/stage the
  ~282,000 CPU-h budget was built on → **~15,000 CPU-h ungated**. n = 1, and that pair
  exited early at iteration 10/30 — needs a few hundred pairs before anyone quotes it.

  Two findings about the precedent, not about us: `InitialPhase/optimizer/optimize{love,
  rayleigh}.cpp` **do not compile** (a stray Python `print` at file scope) and are
  byte-identical to Prj5's, so the binaries beside them there cannot be rebuilt from them;
  and `Results/ResultOf02_02` was made with the `_03` driver's damping at FMAX=0.2, not
  the `_Ray` driver that nominally owns the suffix — read the scripts as documentation and
  you are 7% wrong. Also: `runCode0{1,2,3}_Ray/` are **joint Love+Rayleigh**, which this
  project cannot feed; and only **3 of 539** finals still have their input.

  ### R25 — DONE, mapped, and the gate is NOT the lever

  `T_detect(r) = 0.3234·r^0.4256`, Spearman **+0.898** (reproduces R24's +0.897 from an
  independent path). **Clamped at R24's 10 s edge**; 5–10 s reads **unmeasured**, not dark.
  282,481 paths walked ONCE into `crossings.parquet`; every (band, cut) is a query.

  | band | robust | long-dep | dark | unmeas |
  |---|---|---|---|---|
  | 10–20 s | 575 | **0** | 2,425 | 0 |
  | 20–40 s | 676 | **1,532** | 792 | 0 |
  | ≥40 s | 676 | 1,640 | 684 | 0 |

  **Stage 5's "3,000 of 3,000 lit" is bought entirely with long paths.** Above 40 s
  illumination is period-independent; all band-dependence lives below 40 s.
  The obvious AkiEstimate gate keeps 92.6–99.93% of pairs — a tautology, recorded as a
  non-result. The real lever is a per-cell quota K: **K=200 → 10.7% of pairs, 71.7% of
  target cells.** Flags are COLUMNS; nothing in Stage 11 reads them.

  ### WHAT IS STILL OPEN

  - the arms themselves: merge, verify, `stage11_pack.py` per arm.
  - **scratch**: ~1.9 TB partials + ~0.6 TB merged against **9.6 TB free** (90.8% of the
    group's hard quota). Plan is to delete each arm's partials once its merged stack
    verifies — **needs PI approval, T3 applies.** `/home` is already over quota and cannot
    be written.
  - `T_detect` rests on **20 pairs**. Recompute from real per-pair detection once arms land;
    every R25 boundary moves with it.
  - 12A's build links `-L/home/tolugboj/local/lib -lfftw3`. Reads still work; move it to the
    module's fftw3 before anything depends on it.
  - the per-pair reference model for AkiEstimate does not exist for our pairs.

  ### EXIT CONDITION

  Three merged, verified coherence stacks — one per NW — with `stage11_pack.py --verify`
  passing (worst relative error ≤ 1e-6), and partials retained until that passes.

  ### NEXT ACTION

  Watch 2899608/9/10 to completion (~56 h wall), then merge → verify → pack, arm by arm.
  Do not start 6E. Do not release `sweep_cron`.

  Then, and not before: recompute `T_detect(r)` from real per-pair detection and run
  **Stage 13** (`stage_13_network_augmentation.md`, scoped 2026-12-21) against it. Its
  candidate screen — EarthScope inventory metadata and concurrent-day counts — can be built
  in parallel now; the ranking must wait for the real `T_detect`, because the present one
  rests on 20 pairs and every band boundary in the objective moves with it. **Stage 13
  revisits the locked station selection and does not proceed without explicit PI approval.**

  Its scope was fixed by the PI the same day and is NARROWER than the first draft:
  **continental candidates only; concurrency with the existing corpus is a pre-filter, not a
  tiebreak; fetch nothing that does not improve coverage; oceans are out by design.** The
  target is the **503 continental dark cells at 10–20 s**, not 2,425. Note one implementation
  gap: `orchestrator.py`'s `WAVENET_DAY_START/_DAY_END` is process-global, and bounding the
  fetch by epoch needs it **per station**.

───────────────────────────────────────────────────────────────

## STAGE 11 — ENTRY BLOCK — **not started, approved to start** — 2026-12-21

  Nothing is running. `squeue -u tolugboj` empty on BH3; legacy BH has only `sweep_cron`
  31675207 `PD/JobHeldUser`, still held. Repo at `80afe10`, clean, pushed.

  **PI APPROVED COMMENCING STAGE 11** (2026-12-21) — this is the explicit approval the
  standing constraint required before any full run. *"Prioritize commencing Stage 11 since we
  don't need it for Stage 10 and 12."* Correlation depends on neither.

  THE THREE NW ARMS, and the rule that chose them (not a guess)
    Take the LARGEST arm within `min(3*NW_high, NW_lag)`. R17 puts the optimum at 1-3x
    `NW_high`; R19 says the group axis respects `NW_lag = 2.14 x NW_high` and not `NW_high`;
    Round 2 found no interior optimum, wider monotonically better to the ceiling.

      n = 43,201 (12 h, forced by R-31)      c_min = 3.20 km/s over the FULL passband
      NW = 3.5    r >  9,000 km     K ~ 7     0.96-2.03x NW_high
      NW = 11.0   r 2,500-9,000     K ~ 22    0.95-2.23x
      NW = 40.0   r <  2,500        K ~ 80    0.96-2.31x

    No gaps, nothing over `NW_lag` at its own band. All three sit on Stage 9's measured
    `NW_ABSOLUTE` grid, so the arms compare to the R17 table with NO interpolation.
    **`NW_FLOOR = 3.5` binds before the resolution ceiling beyond ~9,000 km** -- at 20,075 km
    we are at 2.03x because we cannot go lower. Same starvation R23 found; say it, don't hide
    it.

    COST 3 x 1,485 = **4,455 CPU-h, 5.8 h wall at 96x8**.

  WHAT ELSE STAGE 11 CARRIES (see PIPELINE_STAGES_OVERVIEW.md, revised 2026-12-21)
    * FULL PASSBAND storage, 2.5-200 s. NOT 40-80 s -- that was a benchmark band (R20 amended).
    * A SINGLE-TAPER arm, phase only, half-width set EQUAL to that arm's `W = NW/n`. Joins
      later; it is a separate arm by construction and must not hold up the other three.
    * Z-Z (Rayleigh) now. T-T (Love) gated on the ORIENTATION AUDIT, not on engine work.
    * `alpha` nests inside a finished stack -- a whole ladder per correlation, free.

  VERIFY BEFORE SCALING. A small chunk at each NW to confirm emit format and per-task timing
  BEFORE committing the full arms.

───────────────────────────────────────────────────────────────

## STAGE 9 — THE QUALITY PROTOCOL — **CLOSED 2026-12-21** — 2026-12-10/21

  Not a Stage 6 sub-stage; written here because §5 is the protocol every stage ends with and
  the next session reads this file first. **Stage 6 itself did not move**: 6E unstarted, the
  tier-2 purge still held, nothing in the atos archive or the 6B index touched.

  *** PROTOCOL, INSTRUMENTS AND THE `(n, NW, alpha)` TABLE ARE DONE. THE PHASE AXIS IS NOT,
  AND IT FAILED ITS NULL TWICE BEFORE A STATISTIC SURVIVED. *** Read
  `stage_9_window_bandwidth.md` RESULTS before trusting any number here. **The table: `n` =
  12 h in 9/10 deciles, `alpha` = 5 in 8/10, `NW` at 1-3x `NW_high`, band 40-80 s.**

  WHAT CHANGED ON DISK
    /scratch/tolugboj_lab/wavenet_ncf/run/stage9/     <- ALL of it, nothing in production
        sample/      the stratified sample: 20 pairs, 40 distinct stations, no reuse
        gdm52/       per-path GDM52 curves for those pairs + the known-good check
        selftest/    **25 checks**
        sweep/       **VOID** -- 2026-12-09, built on two broken instruments
        winlen_d50/  the 50-day depth control
        windiag/     the diagnostic that found R-31
        fig/, res/   the figures that found the structural error in the objective
        sweep2/      the sweep the table is built from
        bandscan/    4-250 s per regime -- why 40-80 s survives a band it did not pick
        anchor_all/  the phase-axis coverage run AND ITS NULL: `score_N.json` (real,
                     jobs 2738282 / 2738455 / 2738561) and `score_N_null.json`
                     (phase-scrambled, jobs 2738358 / 2738456 / 2738605). **The null is
                     the point of this directory -- see R23/R24.**
    repo: src/wavenet_pipeline/00_waveform_acquisition/production/
        stage9_reference.py   NEW -- reference layer, the phase/group coupling, admissibility
        stage9_gdm52.py       NEW -- per-path GDM52 via Ekstrom's own FORTRAN
        stage9_ftan.py        NEW -- the group axis: grid, admissible rows, ridge, band_snr
        stage9_quality.py     NEW -- THE PROTOCOL, with a 23-check selftest
        stage9_sweep.py       NEW -- sample / winlen / sweep / phase
        stage9_table.py       NEW -- the (regime, n, NW) table, re-thresholdable offline
        stage9_windiag.py     NEW -- new instrument vs `stage8_engine._snr_at`
        stage9_figure.py      NEW -- the FTAN image, annotated with what each statistic means
        stage9_resolution.py  NEW -- alpha, velocity resolution, the 20-40 s comparison
        stage9_bandscan.py    NEW -- where in PERIOD the coherence is usable, 4-250 s
        stage9_phasefigure.py NEW -- coherence, the cycle ladder, what convergence means
        stage9_anchortrack.py NEW -- the phase tracker, its `--null`, and `crossing_density`
        stage9_data/          the CPS 1-D reference table + the GDM52 program and models
        stage9_*.slurm        NEW
        **stage8_engine.py    FIXED -- R-31, see below**
        ../03_machine_learning/ftan_grid.py  one line, so Python 3.8 can import it
    docs: stage_9_window_bandwidth.md  PROTOCOL + RESULTS R1-R24 + WHERE THIS STAGE STANDS
          CAMPAIGN_ISSUES.md           **R-31** NEW
          PIPELINE_PRINCIPLES.md       **rule 19** NEW; PRINCIPLES.md + CLAUDE.md map it to A
          PIPELINE_STAGES_OVERVIEW.md  Stage 9 row and section rewritten

    *** NOTHING DELETED, NOTHING SHIPPED, NO PRODUCTION ROOT WRITTEN. *** preflight
    `kind=test` on every job.

  *** R-31 -- A DEFECT IN THE STAGE 8 ENGINE, FOUND BY THIS STAGE AND FIXED ***
    `n = hours*3600 + 1`, so a 24 h window needs 86,401 samples and a day holds 86,400. The
    overrun branch computed `b = -1` and numpy BROADCAST a one-element slice: every 24 h
    window was a CONSTANT. Flat spectrum -> frequency-independent coherency -> a delta at lag
    zero. Stage 9's FTAN scored that as a perfect ridge and ranked 24 h the best window;
    `_snr_at` reads 14.0 against 220.0 at 12 h on the same stacks.
    **No Stage 8 product is affected** (its n is 21,601; its selftest covers 3/4/6/8/12 h).
    FIXED -- the builder refuses now. **Stage 8 selftest re-verified 18/18, job 2730356.**
    CONSEQUENCE: **a 24 h window cannot be cut from one day. 12 h is the longest that exists
    within a day**, which settles the cross-day question outright.

  WHAT WAS MEASURED, AND HOW
    reference        GDM52 per path, phase AND group, via Ekstrom's own `GDM52_dispersion`.
                     Known-good is the author's distributed sample: max |dc| = max |dU| =
                     **0.000e+00** over 100 rows, on axon-1 and BH3.
    admissibility    the phase axis is admissible **150-20,075 km** -- the corpus. An earlier
                     27.14% came from using the 1-D END-MEMBER contrast (3.5%) as a path
                     uncertainty; the measured GDM52 path spread is **0.37% at 200 s**.
    cycle skips      a skip is a **TILT** (`dc ~ cT/2r`, linear in period), and the
                     reference's shape is better known than its level (1.06% vs 1.54%):
                     margins **5.0x / 3.5x / 1.7x** at 6,600 / 9,509 / 19,989 km. Separately,
                     the U-vs-U cross-check is **blind** to a uniform skip (1.4e-04).
    accuracy         group velocity vs the continued global model: **3-6%** in 20-40 s, at
                     every alpha. The data was never the problem.
    resolution       `dv/v ~ k(alpha)*T*U/r` with a dispersion floor; lobe 27%->71% over
                     alpha 5->200 while accuracy stays flat. alpha is a RESOLUTION knob.
    SNR(EGF)=SNR(NCF) 0.94 and 1.06 on the two short pairs -- the same measurement, and the
                     ratio is a free NCF-symmetry diagnostic.
    the table        R17, 2,260 units: **n = 12 h (9/10 deciles), alpha = 5 (8/10), NW at
                     1-3x NW_high**, on an objective validated at **Spearman +0.859** against
                     `stage8_engine._snr_at` -- the check the two retracted statistics failed.
    band             **40-80 s**, and it survives a scan it did not pick: 4-250 s on one grid
                     gives 1.7% |dU|/U at 0-3,000 km and 8.9% at 10,000-25,000 km, while 5-20 s
                     has high SNR and 23-49% error.
    PHASE, null-tested  seislib converges on **4.3%** of the corpus (R22) and a better
                     reference moves it 0.2 pp the WRONG way. A drift-gate replacement scored
                     17/20 = 85% and its phase-scrambled null scored **17/20 too** -- WITHDRAWN
                     (R23). `D = excess/half-gap`, built to repair it, had the null score
                     BETTER than the data on 19/20 -- WITHDRAWN the same day.
                     **Crossing DENSITY survives**: real 0.35-2.07 vs null 4.51-83.7, **20/20
                     and 20/20, no overlap**, Wilcoxon p = 1e-5; the null's count is flat at
                     **4,094 +/- 49** across a 21x distance range (Spearman +0.114, p = 0.63)
                     because noise carries no `r`, while the real count tracks the prediction
                     (+0.601, p = 0.005). **Detection only -- it does not judge a branch.**
    selftest         **25 checks, PASS** on BH3 (job 2738673). Check 24 compiles
                     `trackable_period_min` against `branch_spacing`; check 25 runs
                     `crossing_density` known-good AND known-bad -- 104 crossings against 103
                     predicted (ratio 1.01) and its phase scramble 27.9x higher.

  WHAT WAS DECIDED, AND BY WHOM
    PI 2026-12-09/10  both phase AND group are valid products; separate the work by distance
                      regime; freeze **12 h** for the corpus; compare FTAN with GDM52 only in
                      **20-40 s**; widen the velocity window; reuse the pipeline's own curve
                      extractor; sweep (n, NW, alpha).
    forced by R-31    12 h is not merely preferred -- 24 h is unbuildable within a day.
    PI 2026-12-10     band = **40-80 s**; Stage 10 packages stages 1-9; Stage 11 is the full
                      run AS A SWEEP; replace seislib's "convergence" with *matches the
                      reference at long period and stays continuous at high frequency*; plot
                      linear in frequency with period on top; extend seislib with what is found.
    this session      three objective functions retracted; replaced by DETECTION (`band_snr`),
                      ACCURACY (`|dU|/U` in 20-40 s) and RESOLUTION (recorded, not optimised).
                      **Two further PHASE statistics retracted on their nulls** (R23).
    NOT decided       the full run -- still needs the PI. Whether a per-pair sweep is worth
                      49,005 CPU-h. The storage band.

  THREE THINGS THAT WENT WRONG AND WERE CAUGHT
    1. The ridge `prominence` bar of 2.0 was the MEDIAN OF PURE NOISE. Caught by measuring a
       null, not by review.
    2. Raising it to 8.0 changed NOTHING -- `assess()` shadowed the module constant with its
       own literal default. Rule 12 again, in four characters.
    3. The statistic was then STRUCTURALLY wrong: it measured the peak against a background
       INSIDE the velocity window, and at 826 km that window is 248 s of lag which a 50 s
       wavepacket fills a third of. Both versions came out ANTI-correlated with `_snr_at`.
       Caught by plotting the image. **Rule 19 exists because of this.**

  WHAT IS STILL RUNNING, AND WHERE   (live_jobs.py, both clusters AND both login nodes)
    NOTHING of Stage 9's. `squeue -u tolugboj` was empty at the close; the last jobs were
                2738605 (null rescore) and 2738673 (selftest, PASS 25/25), both COMPLETED.
    legacy BH   13 x `sweep_r1dec_pk` draining, unchanged by this session.
    legacy BH   `sweep_cron` 31675207 PD/JobHeldUser -- **STILL HELD**, gate unmet, not
                released.
    NOWHERE     the detached login-node inspector remains stopped (`state/STOP`).

  WHAT IS STILL OPEN
    THE PHASE AXIS BEYOND DETECTION. `crossing_density` says an arrival with the path's
      geometry is PRESENT. Nothing here decides whether a picked branch is the right one at
      range, and R23 shows why no step-based criterion can: a wrong branch is displaced by
      less than such a criterion's own tolerance. `trackable_period_min` gives the FORM of
      the bound; its `scatter` is **not pinned** (0.2%-2% brackets what has been seen) and
      must come from an estimator with **no tracker in the loop** -- e.g. the residual of
      observed crossing frequencies against the reference's predicted Bessel zeros.
    AKIESTIMATE, now reached by two independent routes (R22's 4.3%, R23's unmeasurability).
      A continuous Bessel fit never chooses a branch. This is the identified phase route.
    WHETHER A FULL-CORPUS SWEEP IS WORTH IT -- costed at **49,005 CPU-h = 33x one production
      run**, 2.7 days wall at 96 tasks. It buys a PER-PAIR optimum over a PER-REGIME one;
      the 20-pair sample shows up to **52.6%** of the objective lost when a decile's two
      pairs are forced onto one shared setting, so they DO disagree. A 200-pair sample costs
      34.7 CPU-h and would settle it before anything larger is launched.
    BAND-LIMITING for storage (the measurement band is settled at 40-80 s; storage is not).
    THE FULL RUN -- still not started, still needs PI approval.

  *** CLOSED 2026-12-21. *** Three PI corrections (2026-12-20/21) retired the one thing that
  was still open here, by moving it rather than solving it:
    1. **40-80 s was a BENCHMARK band, not a protocol limit.** R20 amended; storage is the
       FULL passband 2.5-200 s. R18's 23-49% error at 5-20 s also does not stand -- GDM52
       stops at 25 s, so those rows were scored against a CPS-continued curve and the error is
       largely REFERENCE error read as a verdict on the band.
    2. **Long distance is not long period.** Distance is an INTERPRETABILITY problem, so a
       long path earns interpretation by marginal illumination and nothing else -> R25.
       This also corrected a conflation of mine: Stage 5's "3,000 of 3,000 lit" is a
       LONG-period statement at one wavelength, and R24 shows 9,463 km paths carry nothing
       below ~23 s.
    3. **Rayleigh AND Love.** `shared_days_3C` already carried: 259,068 pairs at >=7 d vs
       273,516 for Z, only -5.3%, no index rebuild. Love gated on the orientation audit.
  **The phase axis is HANDED TO STAGE 12's method, not left open.** seislib is demoted to a
  reference arm; R22's 4.3% becomes the baseline AkiEstimate must beat.

  EXIT CONDITION -- **MET on everything it named, with the phase axis reported as open rather
    than closed.** Protocol: written and implemented. Instruments: **25/25, known-good and
    known-bad**. Window-length experiment: run, and it returned a defect (R-31) rather than an
    answer. Stratified sample: swept. Table: filled. Positions stated on cross-day windows
    (12 h is forced, not preferred) and on band-limiting (measurement 40-80 s; storage open).
    See `stage_9_window_bandwidth.md` "WHERE THIS STAGE STANDS".

  NEXT STAGE ENTRY
    * Read `stage_9_window_bandwidth.md` RESULTS first. Three objective functions, two phase
      statistics and two sweeps in that directory are VOID/WITHDRAWN and are kept only
      because the corrections are the findings.
    * **NO PHASE-AXIS STATISTIC MAY BE REPORTED WITHOUT ITS NULL.** `stage9_anchortrack.py
      --null` phase-scrambles the coherency in four lines and cost one array job each time;
      it inverted the headline result twice in one session. This is rule 19 applied to the
      axis that skipped it.
    * `run/stage9/sweep/` is VOID. Use `sweep2/`.
    * Every unit records per-row `prominence`, `band_snr`, `U` and admissibility, so a
      threshold can be re-chosen with `stage9_table.py --bar` WITHOUT recomputing a
      correlation. That turned a 2 h rerun into a re-read once already.
    * `WAVENET_GDM52_DIR` must point at a built `GDM52_dispersion`; it is compiled on BH3 at
      `.../production/stage9_data/gdm52/`.
    * Do NOT ask the engine for n > 86,400. It refuses, and that refusal is the answer.

───────────────────────────────────────────────────────────────

## STAGE 8 — THE CORRELATION ENGINE — done — 2026-12-09

  Not a Stage 6 sub-stage, written here because §5 is the protocol every stage ends with and
  the next session reads this file first. **Stage 6 itself did not move**: 6E has not
  started, the tier-2 purge is still held, and nothing in the atos archive or the 6B index
  was touched.

  **THIS PIPELINE HAS NOW COMPUTED A CROSS-CORRELATION.** The grep that returned nothing for
  three months returns `production/stage8_engine.py`.

  WHAT CHANGED ON DISK
    /scratch/tolugboj_lab/wavenet_ncf/run/stage8/        <- ALL of it, nothing in production
        probe/            chunk accumulator sizing, off-rate census, the five Stage 5 pairs
        bandwidth_6h/, bandwidth_12h/   the (window, NW, distance) sweep
        dayoffset/        the d*86400 vs native-rate test
        selftest/         18 checks
        ncf_n21601/       the five Stage 5 pairs, stacked through the engine
        pilot2d/, pilot_pinned/   two chunks x 2 days, partials + merged + verify
    repo: src/wavenet_pipeline/00_waveform_acquisition/production/
        stage8_engine.py      NEW -- selftest / run / merge / verify / ncf
        stage8_probe.py       NEW -- the four facts the engine's shape depends on
        stage8_bandwidth.py   NEW -- (window, NW) against distance, vs the single-taper ref
        stage8_dayoffset.py   NEW -- where day d actually starts in an off-rate product
        stage8_pad.py         NEW -- the grid-parameterised transform, validated both ways
        stage8_{run,ncf,probe,bandwidth,dayoffset,engine_selftest,mergeverify,
                threadtest}.slurm + *_legacy.slurm   NEW
        stage7_index.py       `pair_ids()` docstring CORRECTED
    docs: stage_8_ncf_production.md   RESULTS 6-13 + DECISION filled; Q1/Q2 closed
          stage_9_window_bandwidth.md NEW -- the open (n, NW) question
          PIPELINE_STAGES_OVERVIEW.md status table + Stage 8/9 sections
          GLOSSARY.md                 `pair_id` entry CORRECTED

    *** NOTHING DELETED, NOTHING SHIPPED, NO PRODUCTION ROOT WRITTEN. *** preflight
    `kind=test` passed with ZERO crossings on every job.

  WHAT WAS MEASURED, AND HOW
    the engine        **0.0332 s/pair-day** at n=21,601, NW=21.601, m=2^15, 8 pinned
                      threads, on real dense days (chunk 10, 2015-04-10/11, 231 stations,
                      53,155 pair-days). NOT scaled from an aggregate.
                      -> **1,485 CPU-h for the corpus** against the costing's 7,518: 5.1x.
    padding           result 3b's "padding is not available" is WRONG. It raised `l` while
                      pinning `m = n`; `l = m*ceil(2n/m)` is always an exact multiple of m,
                      so the decimation is valid for EVERY m >= n. m = 2^15 is 3.8x cheaper
                      than m = n and deviates from the reference in NOTHING -- it beats
                      dropping the 21,601st sample, which did deviate.
    selftest          **18 checks, PASS.** The hoisted, grid-parameterised transform is
                      BITWISE identical to the shipped `compute_crosscorr_mtc_fastmspec`
                      (relative L2 0.000e+00); a 1e-9 SHAPE perturbation is rejected at
                      1.085e-09 against a 1e-13 bar; the generalised windowing reduces
                      exactly to `prepare_data.build_windows` at 3/4/6/8/12 h.
    STEP 1 exit test  **5/5 Stage 5 pairs** return fundamental-mode Rayleigh, SNR 3-17x
                      Stage 5's whitened NCF. 161 km reproduces lag and velocity exactly.
    merge             partials merge correctly: `coh_num` and `coh_num_effective` exact
                      against a serial re-run (28 vs 28, 28.0 vs 28.0).
    determinism       *** THE STACK IS NOT BITWISE REPRODUCIBLE, AND IT IS THE HARDWARE. ***
                      A thread-count explanation was proposed and was WRONG -- pinning both
                      sides to 8 still left 4.6e-10. Bisected in six steps
                      (`stage8_repro.py`, run on BOTH clusters): the same FFT twice, one
                      pair-day twice, the autospec cache, `_complex_floor`, and chunk-style
                      over 188 stations vs serial over 2 are **ALL exactly 0.000e+00**; the
                      merge's association is 8e-17. What is NOT zero is WHERE it ran: one
                      pair-day's |sum| is **1.246405e+02 on legacy BH and 1.246407e+02 on
                      BH3** from identical code, bytes and pinned threads -- numpy's FFT
                      dispatches on CPU SIMD features. Within a cluster ~6e-10; across
                      clusters ~2.5e-5, which is ~70x BELOW this implementation's own
                      1.76e-3 median distance from the MATLAB it was translated from. So it
                      is a REPRODUCIBILITY property, not a correctness one. Handled by
                      recording: `host_fingerprint()` writes CPU/host/numpy into every
                      manifest, `verify` prints both CPUs and warns on a mismatch, and the
                      bar is 1e-8. Threads are also pinned before numpy is imported -- which
                      turned out to be FASTER too, 0.0332 vs 0.0459 s/pair-day, because the
                      unpinned run oversubscribed the node's 56 cores from 8 tasks.
    STEP 2 exit       job 2720722, both sides on one Xeon Gold 6330 at 8 pinned threads:
                      coh_num 28 vs 28 and coh_num_effective 28.0 vs 28.0 EXACT on all three
                      pairs; relative L2 3.99e-10 / 1.62e-09 / 7.48e-10 against a 1e-8 bar.
                      **VERDICT: PASS.**
    the day offset    `consolidate.py`'s hardcoded `d*86400` is CORRECT for every station,
                      including the 22 at 125/124 Hz -- measured from the last non-zero
                      sample, error **0** against -8.75 MILLION for the native-rate rule.
                      Those datasets are merely allocated longer than their data.
                      `needs_resample` is about the slot's CONTENT: 86,400 slots span
                      85,709 s, so an exact `resample_poly(x, 124, 125)` is applied ON READ.
    bandwidth         a predicted hard cutoff at `tau_max ~ N/(2NW)` is **REFUTED** -- the
                      3,590 km arrival survives at 2.7x it. What is real: FastMSPEC's SNR
                      advantage over single-taper declines 19.7x -> 1.4x from 161 km to
                      18,348 km, and 12 h beats 6 h by 3x at 3,590 km and 2x at 18,348 km.
    corpus geometry   median pair separation **9,509 km**. At the hard NW>=3 taper floor a
                      6 h window serves **25.5%** of pairs, 12 h 72.3%, 24 h 100%.

  WHAT WAS DECIDED, AND BY WHOM
    PI 2026-12-09   FastMSPEC confirmed. Padding at the FFT level, because "choice of n is a
                    data constraint and padding just interpolates spectrum doesn't add data".
                    **Deployment before the (n, NW) choice**, with the choice to come from
                    informed empirical tests -- which is why Stage 9 exists and does not gate
                    Stage 8.
    this session    MATLAB/Octave confirmation DROPPED on the merits, not for lack of a
                    tool: MATLAB r2024b runs on BH3, but the reference reflects on the wrong
                    parity and is broken at 21,600 (21,600 mod 4 = 0), and its complex-floor
                    on SXY is an intentional divergence the port fixed. The bar used instead
                    is the 5% Cosine Single-Taper path, verified to 4.8e-9 against MATLAB.
    this session    threads pinned at 8 by default and recorded; `merge` refuses to mix.
    NOT decided     (n, NW) for the global dataset -- Stage 9. The full run -- needs the PI.

  TWO THINGS THAT WENT WRONG AND WERE CAUGHT
    1. THE KNOWN-BAD CHECK WAS BLIND, AND THE CHECK WAS WRONG, NOT THE ENGINE. The first
       selftest perturbed one trace by (1 + 1e-9) and the comparison did NOT reject it
       (relative L2 4.7e-16). That is correct: the coherency is `sxy/(sqrt(sxx)*sqrt(syy))`,
       so a per-trace scalar cancels exactly. A known-bad case the quantity is INVARIANT to
       proves nothing about the comparison. Replaced with additive noise; the invariance is
       now asserted in its own right so the next person does not write the same broken check.
    2. THE FIRST MERGE-VERIFY "FAILED" AT 1e-9 AND IT WAS A SCHEDULING ARTEFACT. The chunk
       ran on 8 cores and the verify on 4. Diagnosed by running the same verify at both
       thread counts in one job: matched gives 7.9e-17, mismatched 1.4e-9. Exactly Stage 7
       ROUND 8's defect in a different library. Nothing was wrong; a stack that cannot be
       reproduced cannot tell a real change from a scheduling artefact, so the fix is to pin.

  WHAT IS STILL RUNNING, AND WHERE   (live_jobs.py, both clusters AND both login-node
                                      process tables)
    BlueHive3   NOTHING OF OURS. Every job this session submitted has ended: the probe
                (2714453), the pinned pilot (2717151_[10-11]), the merge+verify (2720722,
                the STEP 2 PASS) and the reproducibility bisection (2720692) all COMPLETED.
                On legacy BlueHive the same is true of 31686380/81 (bandwidth), 31686844
                (day offset), 31686849/31687546 (selftest), 31686850 (the five pairs),
                31687352 (padding) and 31687516/27/29 (the bisection).
    legacy BH   13 x `sweep_r1dec_pk`, 4d15h to 7d23h elapsed of a 15-DAY walltime, on
                bhd0048 / bhd0055. Progressing, not stuck. Unchanged by this session, and
                still the reason 6C's staleness cannot reach 0.
    legacy BH   `sweep_cron` 31675207 PD/JobHeldUser -- **STILL HELD.** The release gate's
                three conditions are unchanged and unmet. Not released.
    BlueHive3   the PI's `rterg` soundscape_rtergpy array was NOT present on any check this
                session. Not ours either way; left alone.
    NOWHERE     the detached login-node inspector remains stopped (`state/STOP`), as
                instructed. Both login-node process tables were readable on every check.

  WHAT IS STILL OPEN
    STAGE 9 -- (n, NW) for a 9,509 km-median network, cross-day windows, band-limiting.
    THE FULL RUN -- not started, needs PI approval. 1,485 CPU-h, 15.5 h wall at 96 tasks.
    6E deferred repairs; tier-2 scratch purge (113 stations) stays HELD.
    The 13 stale stations still need one incremental sync once the packagers drain --
    ~13 files, not 2 TB. Rebuild the 6B index, then Stage 7, immediately before that sync.

  EXIT CONDITION
    $ stage8_engine.py selftest        -> VERDICT: PASS (18 checks)
         hoisted == shipped library (m = n)   relative L2 0.000e+00, BITWISE
         a 1e-9 SHAPE perturbation is REJECTED  1.085e-09 vs a 1e-13 bar
    $ stage8_engine.py ncf --pairs stage5 --days 200
         -> VERDICT: PASS -- 5/5 pairs return a plausible Rayleigh group velocity
    $ stage8_engine.py run --chunk 10 ... ; merge ; verify      (job 2720722)
         -> coh_num 28 vs 28, coh_num_effective 28.0 vs 28.0 EXACT
            relative L2 3.99e-10 / 1.62e-09 / 7.48e-10 vs a 1e-8 bar   VERDICT: PASS

  NEXT STAGE ENTRY
    * The engine takes `(n, NW, m)` as PARAMETERS and records them in every manifest. Do not
      hardcode them back; `NW` defaults to `n/1000`, the production `wband = 0.001`, not the
      22.21 the costing used.
    * **Pin `WAVENET_FFT_THREADS` and keep it the same across run, merge and verify.** The
      engine sets the library variables before numpy is imported, which is the only point at
      which they are read.
    * **Pin the CLUSTER too if a byte-identical rebuild matters.** A 24-chunk stack whose
      tasks land on different CPUs cannot be rebuilt bitwise; the spread is ~6e-10 within a
      cluster and ~2.5e-5 across them. Stage 7's determinism bar does NOT transfer to this
      product, and `host_fingerprint()` in every manifest is what makes a difference
      explainable instead of alarming.
    * `pair_id` is a NAME, not an address. Index the stack by row position in
      `pairs.parquet`. Both documents that said otherwise are corrected.
    * Read `stage_8_ncf_production.md` RESULTS 6-13, not 1-5, where they disagree.

───────────────────────────────────────────────────────────────

## STAGE 7 — PAIR JOB INDEX — done — 2026-12-08

  Not a Stage 6 sub-stage, but written here because §5 is the protocol every stage ends
  with and the next session reads this file first. **Stage 6 itself did not move**: 6E has
  not started, and nothing in the atos archive or the 6B index was touched.

  WHAT CHANGED ON DISK
    /scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/     <- ALL of it, nothing in production
        current/pairs.parquet        282,481 rows, 40 cols, 20,442,370 B
                                     sha256 32c597961a96c59d4258b5861b5995a6b31f1f1761…
        current/day_jobs.parquet   1,782,295 rows,  9 cols,  3,082,051 B
                                     sha256 3dfced3f33a8663d0cc091f9af66186266660ab48ef…
        current/stage7_manifest.json totals, digests, chunk boundaries, STAGE 8's requirements
        index_a/, index_b/           the two independent determinism passes
        chunk_sweep.json             the partition sweep (ROUND 7 point 5)
        mtm_hoist_verification.json  the FastMSPEC hoist test (ROUND 7 point 7)
    repo: src/wavenet_pipeline/00_waveform_acquisition/production/
        stage7_index.py       NEW -- builds both tables
        stage7_compare.py     NEW -- determinism + reconciliation, exits non-zero
        stage7_mtm_verify.py  NEW -- the Round 3 hoist test, known-good AND known-bad
        stage7_chunksweep.py  NEW -- equal-days vs equal-pair-days, measured
        stage7_index.slurm, stage7_mtm.slurm   NEW
    docs: stage_7_pair_job_index.md   ROUND 7 added; header + PROPOSED DESIGN marked built
          PIPELINE_STAGES_OVERVIEW.md status table and Stage 7/8 sections rewritten
          CLAUDE.md                   the `debug` isolation RELEASED, see below

    *** NOTHING DELETED, NOTHING SHIPPED, NO PRODUCTION ROOT WRITTEN. *** preflight
    `kind=test` passed with ZERO crossings on the build (`test_outside_production`,
    `bounded_window`, `environment.squeue`, `environment.h5py`).

  WHAT WAS MEASURED, AND HOW
    build cost        **20.1 s**, 4 cores / 64 GB, BH3 `standard`, no HDF5 file opened.
                      An earlier 96 GB ask sat PD (Resources) for memory it never used;
                      resized to match `s6reduce.slurm`, which walks a bigger digest.
    determinism       two independent builds (jobs 2696870, 2696871) agree on the
                      **file sha256 and byte count** of both tables, not merely on the
                      content digest. `stage7_compare.py`: 24 checks, 0 failed.
    reconciliation    1,709 products · 1,494 vertical stations · 282,481 pairs ·
                      days_Z 1,782,660, all recovered FROM THE TABLES. The real evidence
                      is **pair-days = 151,456,025 by two independent routes** -- a
                      matrix product and an ascending walk of the day grid. Set membership
                      asserted both ways: 0 pairs active-but-absent, 0 table-but-inactive.
                      day_jobs 1,782,295 rows + 365 station-days on days with <2 active
                      = 1,782,660.
    promoted, then    `pairs_effective.parquet` was PROMOTED rather than recomputed, then
    checked           checked against a fresh `C = B @ B.T` on all 282,481 rows. Agreed
                      exactly. Promoting a file is trusting one (principle A).
    fill: a real      the research table initialised fill to ZERO, so "never scanned" and
    distinction       "scanned and empty" were one value. Rebuilt with NaN: **0 unmeasured,
                      4,331 measured exactly zero**, and `fill_known` is True on all
                      1,782,295 job rows. ROUND 5 point 2 survives the lunar removal.
    partition         equal-DAY chunks (what Round 2A actually measured) have a **323%
                      load spread** at T=24 -- one task 20.4M pair-days, another 1,841.
                      Equal-PAIR-DAY chunks hold it to 0.54% and cost contiguity: 34.6%
                      of pairs finish in one chunk, not 52.2%. At MATCHED cost equal
                      pair-days still wins: T=12 gives a 1.6x shorter longest task for the
                      same partial memory. Built at T=24; `stage7_chunksweep.py` job
                      2697155 recomputes any other T without a rebuild.
    hoist             FastMSPEC's per-station multitaper transform, hoisted out of the
                      pair loop, is **BITWISE IDENTICAL** to the inline one -- worst
                      relative L2 0.000e+00 over 15 pairs, against a ~1e-15 bar. 34x
                      faster at six stations (189.7 s -> 5.5 s). The test also REJECTS a
                      1e-9 perturbation (rule 14). **r = 14 transition tapers, K = 36** at
                      N = 21,601 -- the number Round 3 asked for and did not have; the
                      densest day's working set is 4.4 GB. Job 2694687.
    corpus facts      corpus spans 1972-06-29 .. 2026-11-29; 18,271 of 20,787 days carry a
                      job; active stations mean 97.6 / median 72 / max 262 (2014-12-01,
                      34,191 pairs = C(262,2)). **SR.MAIO is the one vertical station with
                      no partner at all** -- 90 days in 1975-76, when fewer than ten
                      stations were ever concurrent. Broadband 1,462 of 1,494 (97.9%);
                      Round 4's "7 MH-only" is now 4, and the three that left are the
                      Apollo stations (ALSEP long-period is the MH band).

  WHAT WAS DECIDED, AND BY WHOM
    PI 2026-12-07   the three answers this build implements: 7 windows/day at 6 h with 50%
                    overlap; no build-time fill gate (track `amplitude_bias`, filter by
                    `shared_days_ge_<theta>`); pre-patch clocks do not arise.
    this session    built at T=24 and shipped the partition WITH the table, because
                    `n_chunks_spanned` is the one column that is relative to a partition.
                    Partial memory is not the binding constraint it was assumed to be:
                    78.9 GB over 24 tasks is 3.3 GB per task.
    this session    **the clause-T2 `debug` isolation is RELEASED.** The PI's 2026-12-07
                    instruction to prefer legacy BlueHive's `debug` named its own release
                    condition. Checked before submitting: `bhd0090 idle up 0/56/0/56`, no
                    drain reason, two readings. CLAUDE.md updated. This is the condition
                    firing as designed, not an override.
    NOT decided     the three items for the PI below. No default was picked for any.

  WHAT IS STILL RUNNING, AND WHERE   (live_jobs.py, both clusters AND both login-node
                                      process tables, re-run at the end of this session,
                                      exit 1)
    legacy BH   13 x `sweep_r1dec_pk`, 3d08h to 6d16h elapsed of a 15-DAY walltime, on
                bhd0048 / bhd0055. Progressing, not stuck; they still append to 13
                consolidated stations, so staleness stays non-zero.
                  job 31674197_700   sweep_r1dec_pk   R   3-08:32:31  bhd0055
                  job 31670651_*     sweep_r1dec_pk   R   4-05:51:4x  bhd0048/0055  (x11)
                  job 31656505_660   sweep_r1dec_pk   R   6-16:54:01  bhd0055
    legacy BH   `sweep_cron` 31675207 PD/JobHeldUser -- **STILL HELD.** The release gate's
                three conditions are unchanged and unmet. Not released.
    BlueHive3   NOTHING. Every job this session submitted has ended: 2694686 (cancelled,
                oversized), 2694687, 2696870, 2696871, 2697155 all COMPLETED.
    NOWHERE     the detached login-node inspector remains stopped (`state/STOP`). Left
                stopped, as instructed. Both login-node process tables were readable on
                every check, so "nothing detached" is a verdict and not an assumption.

  WHAT IS STILL OPEN
    THREE ITEMS FOR THE PI, none acted on -- see the block after this one.
    Q6  key the pair index on (station, CHANNEL)? Unchanged and still cheap: one line in
        the matmul. 2.87% corpus-wide; CH.SLE claims 14,445 vertical days against a real
        7,917. It gets expensive once Stage 8 has quoted the optimistic figure.
    6E  deferred repairs (D-3 R-19 units, D-4 R-22 location collisions, D-5 no-vertical
        recovery, D-6 zero-byte downloads). Not started.
    Tier-2 scratch purge (113 stations, 2,899 GB) stays HELD until their repairs are done.
    The 13 stale stations still need one incremental sync once the packagers drain --
    ~13 files, not 2 TB. Rebuild the index immediately before that sync.

  EXIT CONDITION
    $ python3 stage7_compare.py --a index_a --b index_b
      pairs_file_sha256                              PASS
      day_jobs_file_sha256                           PASS
      pair-days: day-major == pair-major             PASS   151,456,025 vs 151,456,025
      products 1709 / vertical 1494 / pairs 282481 / days_Z 1782660   all PASS
      24 checks, 0 failed
      COMPARE_RC=0
    $ stage7_mtm_verify.py            -> "verdict": "PASS", worst_rel_l2 0.0,
                                         bitwise_identical_pairs 15 of 15,
                                         known_bad 5 of 5 rejected
    $ sacct 2696870,2696871,2694687,2697155   -> COMPLETED

  NEXT STAGE ENTRY (STAGE 8)
    * **Do not start Stage 8 from this block alone.** Read `stage_7_pair_job_index.md`
      ROUND 7 and the `stage8_requirements` object inside `stage7_manifest.json`, which is
      machine-readable and sits beside the two tables the engine opens. That placement is
      clause T5 on purpose: a requirement recorded only in a document is not a requirement
      the system takes.
    * FOUR THINGS STAGE 8 IS BOUND TO, all recorded in that object:
        - write `coh_num_effective` beside FastMSPEC's raw `coh_num`. Two integers per
          pair. `day_jobs.parquet` carries `fill` per (day, station) so nothing reopens a
          shard to compute it.
        - resample the 22 off-rate stations ON READ via `needs_resample`. Do NOT rewrite
          the shards -- that would put a lossy transform into the only copy (principle C).
        - give the 4 stations off by <=20 ppm a dt TOLERANCE, not a resample.
        - fix the day order within a chunk and the chunk order in the merge. Both are
          already determined by the tables: `day_jobs` is sorted by (day_index, station)
          and `chunk` is a pure function of the corpus.
    * The hoist is verified and may be used. It is bitwise identical, not merely within
      tolerance, and the verification is re-runnable in ~5 minutes on `debug`.
    * `not_earth.py` is the single definition of non-terrestrial stations. Import it.
      Never write a second list -- that is exactly how the Moon survived the Mars fix.
    * The tables are research output under `run/`. They are NOT in the 6B index and NOT in
      the atos archive. Putting them there is an index-schema change and a rebuild, not a
      copy, and the archive index must be rebuilt before the next sync regardless.
    * Rebuild rather than trust: both tables regenerate in 20 s. Once the 13 legacy
      packagers drain and those stations re-merge, rebuild the 6B index and then these.

  ┌─────────────────────────────────────────────────────────────────────────────────┐
  │ *** ALL THREE DECIDED AND DONE, PI 2026-12-08. See the block below for what was  │
  │ actually executed; the text that follows is kept as the question that was put.   │
  └─────────────────────────────────────────────────────────────────────────────────┘

## STAGE 7 — THE CHANNEL KEYING WAS WRONG, AND IS REVERTED — done — 2026-12-08

  PI: *"lhz and bhz are the same since they've been resampled to the same frequency.
  Connect and evaluate."* They are. The block below this one describes a per-pair channel
  keying; **it was built in the morning and withdrawn the same day.** This block supersedes
  its points 1-6. Points 7-9 of that block (the manifest, the Mars hole, the archive index)
  stand unchanged.

  WHY IT WAS WRONG, AND THE ANSWER WAS ALREADY IN THE REPO
    `orchestrator.select_lowest_rate_band` (called at `orchestrator.py:810`) keeps exactly
    ONE band **PER DAY** -- "LH, else BH, else HH", the PI's own rule of 2026-09-30,
    recorded in CAMPAIGN_ISSUES R-20 -- and Stage 3 then decimates whatever survived to
    1 Hz. So a shard holding BHZ and LHZ is not holding two versions of the same days. It
    holds ONE 1 Hz vertical stream whose days are filed under whichever band won that day.
    The channels partly PARTITION the record; they do not duplicate it.

    Keying on a single channel therefore discarded real data, not phantom data.

  WHAT WAS MEASURED BEFORE REVERTING (the PI said "evaluate")
    day structure   of the 508 multi-channel stations' 986,694 station-days:
                      held by exactly ONE channel   521,244   52.8%
                      held by TWO OR MORE           465,450   47.2%
                      held ONLY by a NON-DOMINANT channel   **51,102 station-days**
                    13 stations have a minority channel that solely holds >1,000 days.
    agreement       `stage7_chanpair_eval.py`, legacy BH `debug`, job 31684399. 40 clean
                    stations + 13 R-22 collisions sampled SEPARATELY (their two channels
                    may be two instruments), 8 days each, 421 usable comparisons, read
                    from the bytes:
                      correlation 20-100 s band   median **0.979**, p95 0.99996
                      lag at max correlation      **exactly 0 on 91.3%** of day-pairs
                      r > 0.95                    78.4%
                    The R-22 group looks the same (median 0.983), so this is not a
                    sensor-identity effect.
    splicing        union of non-zero samples beats the better single channel by a median
                    **0.001%** of a day. No case for sample-level merging.
    honest limit    8.4% of day-pairs correlate below 0.5. The band-pass runs on the
                    contiguous day including gap zeros, so differing gap structure rings
                    and decorrelates -- an artefact of the measurement. The decision does
                    not rest on this test alone.

  WHAT CHANGED ON DISK
    production/stage7_index.py        Stage 7 schema 3: `*_chan` columns REMOVED;
                                      `day_jobs` gains `channel` + `n_channels_that_day`
    production/stage7_chanpair_eval.py  NEW -- the equivalence test
    production/stage7_compare.py      checks the reversal landed
    run/stage7_index/current/         pairs + day_jobs, schema 3
    run/stage7_index/archive_schema2_withdrawn_20261208/   the withdrawn tables, kept
    *** NOTHING ELSE TOUCHED. The 6B index, the manifest amendment and the atos archive
    index are all unaffected -- this was a Stage 7 table defect, not a corpus one. ***

  THE CHECK THAT MAKES THE REVERT CREDIBLE
    `pairs.parquet` now hashes to `32c597961a96c59d4258b5861b5995a6b31f1f1761...`, which is
    **byte-for-byte the table the first build produced before any keying**. The revert is
    exact, not approximately undone. Only `day_jobs` differs, and only by gaining the
    channel columns.

  WHAT REPLACED IT -- THE CHANNEL BELONGS PER DAY, NOT PER PAIR
    A reader does still need to know which dataset to open: 47.2% of a multi-channel
    station's days carry two, and reading both would double-count the same ground motion.
    But that is a per-DAY fact -- the same station can legitimately be read on LHZ one day
    and BHZ the next, which a single per-pair choice cannot express at all.

      day_jobs.channel               the dataset to open that day; 1,782,295 of 1,782,295
                                     rows carry one, 6 distinct vertical channels corpus-wide
      day_jobs.n_channels_that_day   1 for 73.9% of rows, 2+ for 26.1%

    Chosen as the day's HIGHEST-FILL channel, tie-broken by the packager's own preference
    L > B > H > M > S > E. Fill first because every channel is already 1 Hz by the time it
    reaches the product, so the cost argument behind "lowest rate" no longer applies; and
    choosing on fill keeps `channel` consistent with `fill`, which is the max over that
    day's channels. The build asserts both.

  WHAT IT RESTORES
      shared days Stage 8 will use    **151,456,025**   (union, restored)
      what the keying would have used  147,524,045
      restored                           3,931,980 pair-days

    Round 8's "CH.SLE - G.SSB overstated by 42%" is WITHDRAWN. 13,068 is right for that
    pair. D-10(b) in section 3 is withdrawn as a defect for the same reason.

  EXIT CONDITION
    $ stage7_compare.py --a index_s3a --b index_s3b
      pairs_file_sha256 / day_jobs_file_sha256      PASS  (byte-identical rebuilds)
      schema-2 per-pair channel columns are gone    PASS
      every day_jobs row names a channel to open    PASS
      named channels are all vertical               PASS  6 distinct channels
      per-day channel count is recorded             PASS  465,450 rows (26.1%) have a choice
      pair-days: day-major == pair-major            PASS  151,456,025
      31 checks, 0 failed · COMPARE_RC=0

  THE LESSON, AND IT IS NOT "READ MORE CAREFULLY"
    The keying measured its quantity precisely, asserted its invariants correctly, and
    verified its own determinism -- and was wrong, because the quantity was not the one the
    pipeline needed. **Nothing in the determinism bar or the 31-check comparator could have
    caught it: they all verify internal consistency, and the error was in the premise.**
    What would have caught it was reading the code that WROTE the field before keying an
    index on that field. `select_lowest_rate_band` is three calls upstream of the data the
    index is built from, and its docstring states the rule in the first line.

───────────────────────────────────────────────────────────────

## STAGE 7 — THE THREE PI DECISIONS — done — 2026-12-08
   *** points 1-6 on channel keying are SUPERSEDED by the block above ***

  PI: *"make manifest and corpus agree, make schema consistent and recent, go for cheaper
  index."* All three executed the same day. Stage 6 itself did not move; 6E has not started.

  WHAT CHANGED ON DISK
    repo  metadata3/fps_stations_v2.csv            1,999 -> 1,994 rows (THE LOCKED MANIFEST)
          metadata3/fps_stations_v2.csv.pre_not_earth_20261208   superseded copy, kept
          metadata3/channel_audit_2026_09_30/manifest_v2_changes.csv  +5 DELETED rows
          production/amend_manifest_not_earth.py   NEW
          production/master.py                     default manifest fixed + fails closed
          production/not_earth.py                  station-code fallback + its self-test
          production/stage6_index.py               schema 3, `not_earth_source`
          production/stage7_index.py               schema 2, channel keying
          production/stage7_compare.py             +7 checks
    scratch  ROOT/manifest/fps_stations.csv        1,999 -> 1,994 (the copy 11 scripts read)
          ROOT/manifest/fps_stations.csv.pre_not_earth_20261208  superseded copy, kept
          stage6/{stations,station_days}.parquet   REBUILT, schema 3
          stage6/index_archive_20261208_pre_manifest_amend/   the superseded index, kept
          stage6/index_parts_{e,f,g}/, index_{e,f,g}/         the builds
          run/stage7_index/current/               pairs + day_jobs, schema 2
          run/stage7_index/archive_schema1_20261208/          the schema-1 tables, kept
    atos  wavenet_ncf_archive/index/              schema 3 committed; release 20261208_v2
    *** NOTHING DELETED ANYWHERE. All 1,712 shards untouched on scratch and on atos,
    including the three lunar ones. ***

  WHAT WAS MEASURED, AND HOW
    manifest        1,999 -> 1,994. Identified BY POSITION through `not_earth.py`, never a
                    typed list; superseded copies kept; deletions recorded in the Mars
                    deletion's own `action,rank,old,new,band,dist_deg,note` schema. Ranks
                    NOT renumbered -- things cite them.
    the Mars hole   `master.py init` defaulted to `metadata3/fps_stations.csv`, the
                    2,000-row RAW FPS output, which still carries XB.ELYH0 (InSight, on
                    Mars, rank 693) and all five Apollo. A re-init with default arguments
                    would have put Mars back into the manifest eleven production scripts
                    read. Nothing had re-run init since September, so it never fired.
                    Default repointed AND `_refuse_off_world` added. Verified both ways:
                    refuses the 1,999-row file naming all five, accepts the 1,994-row one.
    archive         `plan` -> TO SHIP **0** (the amendment changed no product bytes).
                    Index committed; sha256 computed ON ATOS matches the local index; the
                    archive copy now reads schema 3 / in_fps_manifest 1,994 / products 1,709.
    channel keying  151,456,025 union pair-days -> **147,524,045**, i.e. **2.60%** were
                    never jobs. **Pair count unchanged at 282,481** -- a union shared day
                    implies some channel pair covers it, so the per-pair maximum is >= 1;
                    asserted, not assumed. 88.2% of pairs unaffected; the other 33,457 lose
                    a median 2.9%, p90 30.3%, max 68.9%. Chosen PER PAIR (2,082 vertical
                    channels, 685,198 combinations, 2.43 per pair), because each station's
                    own longest channel can miss the overlap entirely.
    the cost of     **CH.SLE - G.SSB**, one of Stage 5's five published NCF test pairs,
    not doing it    drops 13,068 -> 7,638 shared days, **-41.6%**. The SNR stands (that
                    test stacked 200 days); the overlap figure beside it never described a
                    runnable job.
    floors          barely move: -461 pairs at a 90-day floor, -23 at 7. The schedulable
                    population is the same; what changed is what each job is worth.

  WHAT WAS DECIDED, AND BY WHOM
    PI 2026-12-08   all three of the above.
    this session    key per PAIR rather than per station -- the exact maximum costs one
                    more channel-resolution matmul and the corpus makes it cheap.
    this session    ADD the `*_chan` columns beside the union ones rather than replacing
                    them, so Rounds 1-7 and Stage 5 still reconcile, and declare the
                    primary set in `stage7_manifest.json.channel_keying`.
    this session    leave `shared_days_3C` union-keyed. A 3-component job reads one channel
                    per COMPONENT; it is not scheduled, so it was left undone rather than
                    done carelessly.

  TWO THINGS THAT WENT WRONG AND WERE CAUGHT
    1. REMOVING THE MANIFEST ROWS UN-FLAGGED TWO STATIONS. XA.S11 and XA.S15 were never
       delivered, so the manifest held their ONLY coordinates; the positional test -- the
       only test ROUND 6 said works -- then had nothing to work with, and both reverted to
       looking like any other retired/absent station. The manifest and the corpus agreed
       and the REASON stopped being answerable from the index. Fixed with
       `NON_TERRESTRIAL_STATION_CODES`, consulted only when no position exists anywhere,
       plus `not_earth_source` recording which test fired (index schema 3). Position still
       wins where there is one: the three held products read `product_position`, the two
       undelivered ones `station_code_fallback`.
    2. THE FIRST CHANNEL-KEYED BUILD FAILED ITS OWN DETERMINISM CHECK. Two runs differed on
       214,264 rows of `shared_days_effective_chan` by up to 0.054 of a day. `Fc @ Fc.T`
       sums NON-INTEGER fills and BLAS chooses its accumulation order at runtime. The
       integer columns were bit-identical because a sum of 1.0s below 2^24 is exact
       whatever the order. Replaced by an explicit float64 row-wise reduction over only the
       chosen channel pairs -- order fixed by the day count alone, and less work than the
       matmul it replaced. **The determinism bar earned its keep: no number was wrong, but
       a table that cannot be rebuilt cannot tell a real change from a scheduling artefact.**

  WHAT IS STILL RUNNING, AND WHERE   (live_jobs.py, both clusters AND both login-node
                                      process tables, exit 1)
    legacy BH   13 x `sweep_r1dec_pk`, 3d10h to 6d19h elapsed of a 15-DAY walltime, on
                bhd0048 / bhd0055. Progressing, not stuck.
    legacy BH   `sweep_cron` 31675207 PD/JobHeldUser -- **STILL HELD**, gate unchanged.
    BlueHive3   *** `rterg` 2698347, a 100-task array throttled at %8 on `urseismo`,
                bhd0044, submitted 12:03 today from
                `/scratch/tolugboj_lab/soundscape_rtergpy/run_array.sh`. **NOT THIS
                PIPELINE and not submitted by this session** -- a different workstream on
                the shared `tolugboj_lab` account. Recorded because `live_jobs.py` will
                keep returning non-zero while it runs, and anyone gating on that needs to
                know it is not NCF work. Left alone. ***
    BlueHive3   nothing of ours. 2697473, 2697569, 2697669, 2697740, 2697778, 2697852,
                2697979/80, 2698369/70 all COMPLETED.
    NOWHERE     the detached login-node inspector remains stopped (`state/STOP`).

  EXIT CONDITION
    $ stage7_compare.py --a index_s2c --b index_s2d
      pairs_file_sha256 / day_jobs_file_sha256            PASS   (byte-identical rebuilds)
      channel keying keeps EVERY pair                     PASS   282,481
      the union is an upper bound                         PASS
      days_lost_to_union is exactly the difference        PASS   3,931,980 = 2.60%
      manifest carries no off-world station               PASS   in_fps_manifest = 1,994
      all five Apollo rows still ANSWERED by the index    PASS   not_earth = 5, 3 held
      no station is both off-world and in the manifest    PASS
      31 checks, 0 failed · COMPARE_RC=0
    $ stage6_ship.py plan      -> TO SHIP 0
    $ sha256sum on atos        -> matches the local index; schema 3, in_fps_manifest 1,994

  NEXT STAGE ENTRY
    * Stage 8 reads the **`*_chan`** columns and opens `chan_a` / `chan_b`. The union
      columns are retained ONLY so earlier documents reconcile. Quoting them overstates
      the corpus by 2.60%.
    * Do NOT re-run `master.py init` against a root that already has a manifest; if you
      must, it now refuses an off-world manifest rather than deploying one.
    * `shared_days_3C` is still union-keyed. Key it before any 3-component job is
      scheduled, not after.
    * Everything else from the ROUND 7 handoff block below still stands.

───────────────────────────────────────────────────────────────

  ┌─────────────────────────────────────────────────────────────────────────────────┐
  │ THE THREE QUESTIONS AS THEY WERE PUT, 2026-12-08 — kept for the record.          │
  │ All three are now DECIDED AND DONE; see the block above.                         │
  └─────────────────────────────────────────────────────────────────────────────────┘

  1. THE LOCKED MANIFEST STILL LISTS FIVE APOLLO STATIONS, TWO OF WHICH NEVER EXISTED HERE.

     The index is clean: the three delivered lunar products are `retired_not_earth`,
     excluded from every total, and absent from the pair table (`pairs_not_earth = 0`,
     re-asserted by this build). The bytes are untouched on disk and on atos.

     But `fps_stations.csv`'s 1,999 rows still carry XA.S11, XA.S12, XA.S14, XA.S15 and
     XA.S16, and **XA.S11 and XA.S15 were never delivered at all** (retired / absent).
     Amending it is the SAME operation the Mars deletion performed in September -- that
     single `DELETED,693,XB.ELYH0,,,,InSight lander on Mars` is what took the manifest from
     2,000 to 1,999 -- and Stage 0's station set is FIXED by PI instruction, so it needs
     the same explicit approval.

     THE COST OF LEAVING IT: nothing operational. The index excludes them regardless. What
     it costs is that the manifest and the corpus disagree about five rows, and the next
     person to count stations rediscovers why from scratch. Stage 7 question 8.

  2. THE ATOS ARCHIVE'S `index/` COPY IS STILL SCHEMA 1.

     It shipped with release `20261207_v1`, which predates the schema-2 rebuild that added
     `not_earth` / `not_earth_site`. `RETIRED_not_earth.md` beside it says so. The schema-2
     index should be committed with the next sync -- which is already owed anyway, for the
     13 stale stations once the legacy packagers drain.

     Do NOT hand-edit `index/stations.parquet` inside the archive. It is the baseline that
     makes incremental syncs possible: `plan` diffs `product_sha256` against it, and a
     hand-edit makes every later plan unreliable in a way nothing would catch. Rebuild the
     index, then `commit` it (6C's own next-stage note).

  3. *** SHOULD THE PAIR INDEX KEY ON (station, CHANNEL)? CHEAPEST NOW, DEAREST AFTER
     STAGE 8 HAS QUOTED THE OPTIMISTIC FIGURE. *** Stage 7 question 6.

     Every shared-day count in the built table unions a station's vertical channels, and a
     correlation reads ONE of them. Corpus-wide that is 2.87% -- 51,337 station-days over
     195 stations -- and it is very unevenly spread:

       days_Z, union of a station's Z channels     1,788,040   (1,782,660 post-lunar)
       days_Z, best single channel                 1,736,703
       CH.SLE claims                                  14,445
       CH.SLE's best single channel holds              7,917

     CH.SLE is one of this stage's own named test pairs, cited as "longest overlap in the
     corpus". **It is one line in the matmul.** The build already reduces fill per
     (station, day) by taking the BEST vertical channel, so half the machinery is there;
     what is not there is keying the presence matrix the same way.

     THE REASON IT IS URGENT-ISH RATHER THAN URGENT: it changes `shared_days_Z` downward by
     ~2.9%, so every figure Stage 8 publishes before the change would need restating after
     it. `PIPELINE_STAGES_OVERVIEW.md` and STAGE6_HANDOFF §3 D-10(b) already carry the
     caveat; nobody reads a caveat out of a number they have already quoted.

───────────────────────────────────────────────────────────────

## STAGE 5 CLOSURE + CORPUS-WIDE FILL SCAN — done — 2026-12-07

  Not a Stage 6 sub-stage, but written here because §5 is the protocol every stage ends
  with and the next session reads this file first. Stage 6 itself did not move: 6D is still
  waiting on PI approval and 6E has not started.

  WHAT CHANGED ON DISK
    /scratch/tolugboj_lab/wavenet_ncf/run/stage7_fill/      <- ALL of it, nothing in production
        station_day_fill.parquet     7,250,261 rows, 18,866,796 B
                                     digest eb5ebab95fde0c4de1d9d5d384e3013f12713f59...
        fill_manifest.json           totals, percentiles, the nine sampling rates
        fill_scan_summary.parquet    one row per product; 1,712 scanned, 0 errors
        pairs_effective.parquet      282,498 rows: raw / 3C / effective / min-bound / theta
        effective_summary.json       the per-floor pair tables
        raypath_resolution.json      the grid ladder, 6 levels x 3 day floors
        cells_floor{1,7,90}_n3000.parquet   per-cell n / weight / A / kappa / gap / Fresnel
        pair_test.json, pair_test_stacks.npz   the five NCFs and their measurements
        fill_verification.json       the three cross-checks
        parts/ (96 files), logs/, probe/
    repo: src/wavenet_pipeline/00_waveform_acquisition/production/
        stage7_fill.py       NEW -- corpus-wide fill, part|reduce
        stage7_effective.py  NEW -- shared_days_effective, one matmul
        stage5_raypaths.py   NEW -- ray-path density on an equal-area grid ladder
        stage5_pair_test.py  NEW -- the five-pair NCF test
    docs: stage_5_delivered_network_coverage.md   DECISION filled, D1-D6; stage CLOSED
          stage_7_pair_job_index.md               ROUND 5 added; Round 4 points 1-2 marked
                                                  superseded/withdrawn; OPEN QUESTIONS reworked
          PIPELINE_STAGES_OVERVIEW.md             status table + Stage 5 section rewritten

  WHAT WAS MEASURED, AND HOW
    fill, whole corpus    7,250,261 channel-days, 2,333 GB decompressed, 48 tasks, ~8 min.
                          `_coverage` read first; only present days sliced, in contiguous
                          runs capped at 32 days. Reconciles EXACTLY with the 6B index
                          (7,250,261 channel-days; 1,788,040 vertical station-days).
                          mean fill 0.9676 · 6.07% of vertical days below 99% full ·
                          1.53% below 10% · 4,524 vertical station-days ENTIRELY ZERO
                          (proved empty, not missing: 0 of 1,788,040 went unscanned).
    dilution              shared_days_Z 151,461,932 -> effective 143,885,184 = **-5.00%**.
                          The min(fa,fb) bound gives -4.98%, so the bracket is 0.018 pp
                          wide and the gap-independence assumption does not matter.
    sampling rate         NINE distinct rates. 99.03% of channel-days at exactly 1.0 Hz,
                          but 24 vertical-bearing stations off by >1e-4 -- 22 at 1.008065
                          (697 samples drift/day) and XA.S14/XA.S16 at 0.946429.
    channel union         days_Z unions a station's vertical channels; a correlation reads
                          one. 1,788,040 union vs 1,736,703 best-single = 2.87% inflation
                          across 195 stations. CH.SLE: 14,445 claimed, 7,917 real.
    ray-path density      282,498 great-circle paths at 25 km spacing onto equal-area
                          Fibonacci grids, 750 -> 24,000 cells. On the 412 km reference
                          grid: 3,000 of 3,000 cells lit, min 710 paths, median 2,210,
                          median azimuth gap 5 deg. n>=10 and gap<=60 fail NOWHERE;
                          A>=0.6 fails in 1,051 cells -- the entire shortfall.
                          Median min Fresnel half-width 224 km at lambda=100 km.
    five-pair NCF         161 km SNR 93.2 · 409 km 59.2 · 3,751 km 36.1 · 3,590 km 7.9 ·
                          18,348 km 3.0, all fundamental-mode Rayleigh at 3.73-4.05 km/s
                          (40-150 s), from 200 of ~9,500 available days.

  WHAT WAS DECIDED, AND BY WHOM
    this session   Stage 5 D1-D6 (see its DECISION field). The load-bearing ones:
                   resolution is ~450 km at 25 s and Fresnel-limited, not coverage-limited;
                   no maximum-separation cap; the 90-day gate does not stand as a build
                   parameter; the network is good enough to do science with NOW.
    this session   the fill scan, the effective-days recompute and the five-pair test all
                   run under `wavenet_ncf/run/`, never a production root, and preflight
                   `kind=test` passed with ZERO crossings on every job.
    NOT decided    the three PI questions blocking Stage 7's index build. No defaults were
                   picked. See "WHAT IS STILL OPEN".

  WHAT IS STILL RUNNING, AND WHERE   (live_jobs.py, both clusters + both login nodes,
                                      re-run at the end of this session, exit 1)
    legacy BH   13 x `sweep_r1dec_pk`, 2d08h to 5d17h elapsed of a 15-DAY walltime, on
                bhd0048 / bhd0055. Progressing, not stuck. They still append to 13
                consolidated stations, so staleness stays non-zero.
                  job 31674197_700   sweep_r1dec_pk   R   2-08:37:31  bhd0055
                  job 31670651_*     sweep_r1dec_pk   R   3-05:56:4x  bhd0048/0055  (x11)
                  job 31656505_660   sweep_r1dec_pk   R   5-16:59:01  bhd0055
    legacy BH   `sweep_cron` 31675207 PD/JobHeldUser -- STILL HELD. Release gate unchanged,
                all three conditions still unmet.
    BlueHive3   NOTHING. Every job this session submitted (2686469 cancelled, 2686479,
                2686501, 2686585, 2686635 failed, 2686643) has ended; sacct COMPLETED
                except 2686635, which failed on a `nunique` attribute clash, was fixed,
                and re-ran as 2686643.
    NOWHERE     the detached login-node inspector remains stopped (`state/STOP`). Left
                stopped, as instructed.

  WHAT IS STILL OPEN
    STAGE 7's INDEX BUILD IS BLOCKED ON THREE PI ANSWERS and no default was chosen:
      Q1 windows per day -- the code gives 7 at 6 h with 50% overlap, not 4
      Q2 minimum fill for a DAY and for a WINDOW -- the cost of every threshold is now
         measured (theta=0.9 removes 2.7% of pairs) and so is what it buys (5.00% amplitude
         bias). ROUND 5 point 4 narrows it: amplitude, not SNR, so dispersion picking is
         unaffected and amplitude-bearing work is not.
      Q3 whether pre-patch clocks are admissible -- `patch_level` still untallied corpus-wide
    TWO NEW QUESTIONS, both from ROUND 5, both cheap now and expensive later:
      Q6 key the pair index on (station, CHANNEL)? The 2.87% union inflation.
      Q7 the 24 stations not at 1.0 Hz -- resample, exclude, or correlate only among
         themselves? `prepare_data` refuses a dt mismatch outright.
    6D  retire the stale 2026-09-30 archive -- STILL NEEDS PI APPROVAL. Entry condition met
        since 6C; nothing was deleted and nothing was staged for deletion.
    BH3's `debug` partition is DOWN -- its one node `bhd0090` shows `down*`. CLAUDE.md
        recommends `debug` for exactly this kind of isolated test. Work moved to `standard`
        with no loss, but the recommendation currently points at no healthy node.

  EXIT CONDITION
    TASK 1 -- corpus-wide fill
      $ sacct -j 2686501 -n -o State | sort | uniq -c   ->  144 COMPLETED  (48 x 3 steps)
      $ grep -h "shard .* done" logs/*.out | awk '{st+=$5; rows+=$7}'
                                                      ->  stations=1712  dayrows=7250261
      index channel-days = 7,250,261 and index days_Z = 1,788,040; the scan reproduces BOTH
      exactly, and `fill_verification.json` records 0 index-present days unscanned.
      `shared_days_effective` recomputed for all 282,498 pairs: -5.00%, bracket 0.018 pp.
    TASK 2 -- Stage 5
      DECISION field filled, D1-D6, no placeholder text left in the document.
      $ python3 -c "...raypath_resolution.json..."     ->  3,000 of 3,000 cells lit at
                                                           412 km; 1,949 resolved; the only
                                                           failing criterion is A>=0.6
      five pairs correlated from the bytes; all five return Rayleigh at 3.73-4.05 km/s.

  ── ADDENDUM, same day: PI answered Q1-Q3; Stage 7's index build is UNBLOCKED ──────────

  WHAT WAS DECIDED, AND BY WHOM
    PI 2026-12-07  Q1 "go with the correct window and overlap" -> 6 h, 50% overlap,
                   **7 windows/day**, the code's own `floor(24/h)*2-1`. The 4-window
                   convention is retired. Round 2B's +28.6%-pairs-for-+1.8%-compute is
                   UNCHANGED (windows/day scales both floors alike); absolute segment
                   counts move 7/4, to 1.041 / 1.061 billion.
    PI 2026-12-07  Q2 "dispersion is the use case but let's track bias and have a way to
                   filter" -> NO build-time fill gate. `amplitude_bias` is now a COLUMN in
                   `pairs_effective.parquet`, and `shared_days_ge_<theta>` is the filter.
                   *** This also binds Stage 8 (clause T5): the production run must write
                   `coh_num_effective` beside FastMSPEC's raw `coh_num`, so the bias is
                   recoverable from the OUTPUT and not merely predicted from the index. ***
    PI 2026-12-07  Q3 "go ahead on clock issues" -> measured; there are none.
    PI 2026-12-07  use LEGACY BlueHive's `debug` rather than BH3's where possible.
                   CLAUDE.md updated in both places. Everything in this addendum ran there.

  WHAT WAS MEASURED (addendum)
    patch_level     1,712 products AND all 2,826 SOURCE shards at level 3, zero
                    `patch_level_mixed`, zero campaign disagreements. 0 of 282,498 pairs
                    has a pre-patch end. Read from the SOURCES because
                    `consolidate.py:371` copies group attrs from `handles[0]` only, so the
                    product attr alone would have been a proxy. `clockscan.py`, job 31682476.
    amplitude bias  per pair, and the aggregate was hiding the shape:
                      shared-day-weighted 5.00% · median 2.20% · mean 8.33%
                      p90 18.01% · p99 93.89% · max 100%
                      45,197 pairs (16.0%) biased >10% · 23,129 (8.2%) biased >25%
                    The 5% is dominated by long-overlap permanents; the worst 1% of pairs
                    have shared days that are ~94% empty. Those are the same low-overlap
                    pairs a 7-day floor adds back, so Q1's floor and Q2's bias interact.
                    `stage7_effective.py`, job 31682493, 122 s on legacy BH `debug`.
    6D archive      the two atos archives' station lists compared directly: 722 in the new
                    only, and **23 in the OLD ONLY, ~4.5 GB**. All 23 are legitimately
                    excluded (20 `excluded_no_admissible_channels`, 3 `retired
                    D6_ZERO_BYTE`) but they hold real bytes, and for YC.SBF4 / YQ.N002 /
                    ZR.N1317 the index shows NO scratch source and raw_copies = 0 -- so the
                    2026-09-30 archive is their only known copy. `MANIFEST.md` re-confirmed
                    absent. Full answer and the retire-don't-delete recommendation: §6, 6D.

  ── ADDENDUM 2, same day: flags, the Moon, and 6D closed ───────────────────────────────

  PI 2026-12-07, four more decisions, all acted on:

    "retire don't delete"  -> 6D DONE. See the 6D block in §6. Nothing deleted; the
                              archive gained the `MANIFEST.md` it promised in September
                              plus a dated `RETIRED.md`. 990 superseded / 23 only-here,
                              established by hashing all 450 GB on atos.
    "is this just an incomplete record? if so create a flag"
                           -> YES, and the flag is `record_class` in
                              `pairs_effective.parquet`: complete 201,020 (71.2%) /
                              partial 58,349 (20.7%) / sparse 23,129 (8.2%), on
                              `amplitude_bias` thresholds 0.05 and 0.25. Nothing is
                              dropped on it; consumers discard or weight.
                              *** AND A FLOOR IS NOT A SUBSTITUTE FOR IT. *** At a 90-day
                              EFFECTIVE floor, 2.92% of surviving pairs are still >25%
                              absent (p99 = 0.73). Quantity and completeness are
                              independent axes. Sparse pairs are not empty either —
                              median 24.1 effective days — so weighting, not discarding,
                              is the right default. ROUND 6 in the Stage 7 doc.
    "downsample the stations to 1 Hz"
                           -> 22 stations, not 24, all at exactly 125/124 Hz (697
                              samples drift/day); a clean rational resample. 3,519 pairs
                              / 694,027 shared days (0.47% of corpus) recovered.
                              RECOMMENDED ON READ, not by rewriting the archive — flagged
                              `needs_resample`. Four further stations are off by <=20 ppm
                              and need a dt TOLERANCE, not resampling.
    "use bh debug until bh3 is available"
                           -> CLAUDE.md now states it as an isolation with a named release
                              condition (clause T2): revert when
                              `ssh bluehive3 'sinfo -p debug -o "%N %t"'` shows bhd0090
                              idle/mix. Every job in both addenda ran on legacy BH debug.

  ── ADDENDUM 3: "did we not remove moon and mars channels?" (PI) ───────────────────────

  MARS: YES, AND IT HELD. One station, 2026-09-30. `channel_audit_2026_09_30/
  finalize_replacements.py` carries `MARS = {("XB","ELYH0")}`; `manifest_v2_changes.csv`
  records `DELETED,693,XB.ELYH0,,,,InSight lander on Mars`. **That deletion is what took
  the locked manifest from 2,000 to 1,999** — a number this project quotes everywhere
  without the reason attached. Verified: the 2,000-row `fps_stations.csv` has it, the
  1,999-row manifest does not, and no InSight station is anywhere in the index.

  MOON: NO. Never considered. **FIVE Apollo stations are in the locked 1,999** — more than
  the three I first reported, because three were delivered and two were not:

    station  ALSEP       FPS rank  status    days_Z   bytes
    XA.S11   Apollo 11         89  retired        0   --
    XA.S12   Apollo 12        304  ok         2,830   2.74 GB
    XA.S14   Apollo 14      ***8***  ok           716   1.47 GB
    XA.S15   Apollo 15         58  absent         0   --
    XA.S16   Apollo 16      1,254  ok         1,834   1.79 GB
                                              5,380   5.99 GB, already shipped to atos

  **Apollo 14 is rank 8 of 2,000.** Farthest-point sampling maximises distance from
  everything already chosen, and a point not on this planet is maximally far from every
  terrestrial station. FPS ranked the Moon among the most valuable sites in the network,
  correctly by its own criterion, because nothing told it which body it was sampling.

  WHY THE MARS FIX DID NOT CATCH THE MOON — both reasons generalise:
    * IT WAS AN INSTANCE, NOT A CLASS. A hardcoded two-tuple in one audit script's
      replacement loop (clause T5: a decision in one layer is not a decision by the system).
    * IT WAS FOUND BY ACCIDENT. The channel audit flagged XB.ELYH0 as
      `no_seismometer_on_station` — InSight's channels are LEA/LEV/LK1/LK2/LKA..., all
      engineering — and someone then read the coordinates. **Apollo carries real
      seismometer channels**, so that check never fires on it. Network code is useless (XA
      is also 17 ordinary terrestrial stations here) and sampling rate catches only two of
      the five — XA.S12 is at exactly 1.0 Hz and is the largest of them.

  THE FIX IS A SHARED MODULE: `production/not_earth.py`, seven known non-terrestrial
  deployments (six ALSEP + InSight), position test, own known-good/known-bad `self_test()`.
  `stage6_index.py` goes to **schema 2** with `not_earth` / `not_earth_site` — checked from
  the MANIFEST position first so a station we do NOT hold is still answered, then refined
  from the product's coordinates. `stage7_effective.py` calls the same module.

  VERIFIED BOTH DIRECTIONS on legacy BH `debug`:
    job 31682843  known-good: shard 0/200, 10 ordinary stations -> 0 flagged
    job 31682844  known-bad : shards 130-134, 60 stations -> exactly 5, all Apollo,
                  **including S11 and S15 whose product coords are NaN** (retired/absent)
                  — caught from the manifest position, which is why the check runs before
                  the missing-product early return.

  NOTHING DELETED. Removing them means amending the locked manifest (Stage 0's set is FIXED
  by PI instruction) and deleting 3 primary HDF5 products — both escalate-to-PI. Open as
  Stage 7 question 8.

  ── ADDENDUM 4: the Moon is OUT of the index, and still on disk ─────────────────────────

  PI 2026-12-07: "Remove moon from index. No need to delete from archive: retire." DONE.

  WHAT CHANGED ON DISK
    stage6/stations.parquet, station_days.parquet, index_manifest.json   REBUILT, schema 2
    stage6/index_archive_20261207_pre_not_earth/   the superseded schema-1 index, kept
    stage6/index_parts_d/, index_d/, logs_idxd/    the build
    atos:/volume1/NetBackup/wavenet_ncf_archive/RETIRED_not_earth.md   NEW
    *** NOTHING DELETED ANYWHERE. All 1,712 shards are still on scratch and still in the
    atos archive, including the three lunar ones. ***

  THE CORPUS NOW
                             before        after
    products in corpus        1,712      **1,709**
    products on disk          1,712        1,712   (unchanged)
    days_Z                1,788,040  **1,782,660**
    days_3c               1,725,724  **1,720,710**
    channel_days          7,250,261  **7,231,163**
    vertical stations         1,497      **1,494**
    pairs                   282,481  (was 282,498)
    off-rate stations            24         **22**

  HOW IT IS EXPRESSED, and the one decision inside it. The three carry
  `status = retired_not_earth` and are dropped from every total in `do_reduce`.
  **`present_in_corpus` stays TRUE**, because it is a statement about the filesystem and
  the file is still there -- setting it false would make them read as permanent drift on
  every future `stage6_ship.py plan`. `stage7_effective.py` drops them BEFORE the matmul so
  they never become pairs; its flag columns are kept as a standing assertion that must read
  zero, and `pairs_not_earth = 0`.

  THE REBUILD WAS SURGICAL, AND IT WAS CHECKED. Old vs new index compared field by field:
  the lunar rows changed and **no other row did**, including every `product_sha256`. The 6C
  incremental baseline therefore still holds. Jobs 2693119 (build, 48 tasks, hash cache
  seeded from `index_parts_c` so 2 TB was not re-hashed), 2693217 (reduce + diff), 2693345
  (promote + regenerate pairs and the Stage 5 ladder). All COMPLETED on BH3 `standard` --
  a production index rebuild, not a test, so it belongs there and not on `debug`.

  STILL OPEN: the LOCKED MANIFEST still lists all five Apollo stations, including S11 and
  S15 which were never delivered. Amending it is the same operation the Mars deletion
  performed (2,000 -> 1,999) and needs the same explicit approval. Stage 7 question 8.

  ALSO STILL OPEN: the atos archive's own `index/` copy is the schema-1 one shipped with
  release 20261207_v1. `RETIRED_not_earth.md` says so. Commit the schema-2 index with the
  next sync.

  STILL RUNNING AFTER ALL THREE ADDENDA: unchanged -- the same 13 `sweep_r1dec_pk` on
  legacy BH and the held `sweep_cron`. Jobs 31682476, 31682493, 31682712, 31682723,
  31682724, 31682838, 31682843, 31682844 all COMPLETED on legacy BH `debug`; BH3 empty.
  Nothing this session started is live.

  NEXT STAGE ENTRY
    * Stage 5 is CLOSED and no longer gates Stage 8. **Stage 7's index build is UNBLOCKED**
      as of the addendum above — Q1, Q2 and Q3 are all answered. It has NOT been started.
    * Two non-blocking questions remain open for the index design: Q6 (key on (station,
      channel) to remove the 2.87% union inflation) and Q7 (the 24 stations not at 1.0 Hz).
    * 6D needs a direction, not just an approval: retire-with-a-note alone, or also rescue
      the 23 old-only shards before deleting. Nothing has been deleted.
    * The fill table is RESEARCH OUTPUT under `run/`, not part of the 6B index and not in
      the atos archive. If it is to become a column of `station_days.parquet`, that is an
      index-schema change and a rebuild, not a patch -- and the archive index must then be
      rebuilt before the next sync, as 6C's handoff already requires.
    * Do NOT quote `shared_days_Z` externally without the 2.87% channel-union caveat, or
      `days_Z` = 1,788,040 without noting 1,736,703 is the single-channel figure.
    * `stage7_fill.py reduce` and the three Stage 5 scripts are deterministic and cheap
      (~8 min for the array, seconds for the rest). Re-run rather than trust these numbers
      once the 13 packagers drain and those stations re-merge.

───────────────────────────────────────────────────────────────

## 6C — done — 2026-12-07

  WHAT CHANGED ON DISK
    atos:/volume1/NetBackup/wavenet_ncf_archive/
        shards/                  1,712 products, 2.1 TB
        index/                   stations.parquet, station_days.parquet,
                                 index_manifest.json  <- THE BASELINE for the next sync
        releases/20261207_v1.json
        README.md
    stage6/index_c/              the index rebuild the release was cut from
    stage6/shiplist*.json, ship_verify.json, release_20261207_v1.json
    code/.../stage6_ship.py      NEW -- plan | send | verify | commit
    stage6_ship.slurm            NEW

  WHAT WAS MEASURED
    verified at rest    all 1,712 hashed ON ATOS and matched to the index
    first ship          1,707 of 1,712 landed correct; the delta was 5 files / 6.7 GB
    atos throughput     236 MB/s one rsync stream (near the 2.5 GbE ceiling) -> 6 tasks
    atos sha256         ~600 MB/s on a cached file; a cold 2 TB pass took OVER AN HOUR
    archive headroom    42 TB volume, 2.7 TB used after this release

  WHAT WAS DECIDED, AND BY WHOM
    PI 2026-12-06   ship with the release gate OPEN. Recorded as a CROSSING in
                    CAMPAIGN_ISSUES.md under R-28; 13 of 1,711 products are a snapshot of
                    a still-growing shard, each flagged `stale=true` in the index.
    PI 2026-12-07   the archive must be GROWABLE. Hence the index ships with the shards
                    and is the baseline for every later sync.
    this session    `plan --baseline atos` added: derive the baseline by HASHING the
                    archive rather than trusting the committed index. The first ship
                    proved why -- one task died and no index had been committed yet.

  WHAT IS STILL RUNNING  (verified by live_jobs.py, both clusters + both login nodes)
    legacy BH   13 x `sweep_r1dec_pk`, 3d05h to 5d16h elapsed of a 15-DAY walltime. They
                still append to 13 consolidated stations, so staleness stays non-zero.
    legacy BH   `sweep_cron` 31675207 PD/JobHeldUser -- still held.
    BlueHive3   nothing. repack_t1 finished naturally at 23:16; s6close ran and COMPLETED.
    NOWHERE     the detached inspector remains stopped (`state/STOP`).

  WHAT IS STILL OPEN
    6D  retire the stale 2026-09-30 archive -- NEEDS PI APPROVAL, it is the only other
        copy on atos. Entry condition (6C verified) is now met.
    The 13 stale stations will need one more incremental sync once the packagers drain.
    That sync is ~13 files, not 2 TB.

  EXIT CONDITION
    $ stage6_ship.py verify   -> MATCH 5 / MISMATCH 0 / MISSING 0   (the delta)
    $ plan --baseline atos    -> 1,707 of 1,712 already byte-identical  (the bulk)
    $ stage6_ship.py plan     -> "archive index found: 1,712 products recorded;
                                  TO SHIP 0"   <- the incremental baseline, proven
    All 1,712 therefore verified at rest against the index.

  NEXT STAGE ENTRY
    * 6D is unblocked but needs PI approval before anything is deleted.
    * REBUILD THE INDEX IMMEDIATELY BEFORE ANY FUTURE SYNC. It is a function of the
      products; any merge invalidates the recorded hashes.
    * Do NOT hand-edit `index/stations.parquet` in the archive. It is the baseline.

───────────────────────────────────────────────────────────────

## 6B — done — 2026-12-06

  WHAT CHANGED ON DISK
    stage6/stations.parquet          1,999 rows, 913,643 B      *** THE DELIVERABLE ***
    stage6/station_days.parquet      7,249,874 rows, 27,078,705 B
    stage6/index_manifest.json       digests, row counts, every total in §2
    stage6/index_{a,b}/              the two independent rebuilds the exit test compares
    stage6/index_parts_{a,b}/        48 shards each, kept as evidence
    stage6/consolidated/             1,674 -> 1,711 products (+37)
    stage6/results/                  1,711 ok + 40 excluded; 0 `_FAILED_`
    stage6/worklist.txt              1,712 -> 1,752 (prev kept as worklist.prev_*.txt)
    stage6/worklist_6b_converge.txt  the 63-station terminating merge list
    code/.../stage6_index.py         NEW -- builds the index, part/reduce
    stage6_index.slurm, s6reduce.slurm, stage6_converge.slurm   NEW
    src/.../production/live_jobs.py  NEW -- the live-jobs gate, in the repo, not on scratch
    state/STOP                       stops the detached inspector; says why and how to undo

  WHAT WAS MEASURED
    index determinism   two FULLY UNCACHED rebuilds (~4.9 TB re-read and re-hashed each).
                        All 56 product-derived columns identical for all 1,999 stations;
                        station_days digest AND file sha256 identical over 7,249,874 rows.
                        12 source-stat columns differ for exactly 14 stations, every one
                        with a shard rewritten between the passes. 0 unexplained.
    DAY TOTALS WERE DOUBLE-COUNTED, 35% high. §2's days_3c 2,330,075 is a sum over
                        per-(campaign, station) rows; 1,074 stations were counted twice.
                        True per-station union: 1,725,222. Confirmed by reproducing all
                        four old numbers exactly from `usable_days.csv`, then collapsing.
    596 of 1,056        two-campaign products have v1 and v2 HARDLINKED to one inode
                        (`st_nlink=2`, re-checked by stat). The handoff knew of 2. Those
                        stations carry ZERO redundancy despite recording 2 contributions.
    no-vertical          346 -> 214 (346 counted rows, not stations)
    R-22 collisions      206 -> 210
    merge cost           the 25 stale stations' own prior results: 1.2 h SERIAL, 12.5 min
                        worst single. An estimate from the 2026-12-04 average had said
                        7 h for BL.TRMB alone -- it is 3 min, because 97 GB of source is
                        only 850 days. Ask the artifact before sizing a job.
    campaign drain      14 shards grew +27.6 MB over the 45 min between index passes --
                        real appends, NOT R-28's rewrite loop.
    terravibranium      /RAID6 160 TB, 95 TB used, 57 TB free (63%). BlueHive scratch
                        holds 12.2 TB of raw over 761 dirs, so archiving ALL of it would
                        reach 67%. No capacity risk.

  WHAT WAS DECIDED, AND BY WHOM
    PI 2026-12-06   stop the detached login-node inspector gracefully. Done via
                    `state/STOP`; it logged "stop file found, exiting" and the process is
                    gone. NOT because it was wrong -- it never deleted a local copy it had
                    not first verified remotely -- but because it was invisible.
    this session    merge the 63 convergent stations as a parallel array now rather than
                    wait for `s6close`, which is blocked behind KZ.OTUK and then runs
                    serially. s6close is left queued; it is idempotent and harmless.
    this session    do NOT merge a station under a packaging lock. `acquire_station_lock`
                    raises SystemExit for a holder on another cluster, which would record
                    a `_FAILED_` for a station that is merely busy, and normalise reads
                    the source with no lock at all.
    this session    do NOT keep re-merging the 13 stale stations. They are overtaken
                    within the hour; that loop does not terminate (principle D).

  WHAT IS STILL RUNNING  (verified 2026-12-06 08:20 by live_jobs.py, BOTH clusters AND
                          both login-node process tables)

    BlueHive3   `repack_t1` 2658907_56 R 15:54:38 bhd0103 -- KZ.OTUK, the last of 64,
                now PAST its 1-day walltime window by elapsed time. Still appending
                (+2.3 MB over 45 min). It is the reason KZ.OTUK has no product.
    BlueHive3   `s6close` 2659918 PD (Dependency) -- fires on afterany when KZ.OTUK ends,
                INCLUDING on a walltime kill. It rebuilds the worklist, re-merges, sweeps.
                Nothing needs a human. 6B already did its work once; this repeats it.
    legacy BH   13 x `sweep_r1dec_pk` R, 1d06h to 4d15h elapsed of a 15-DAY walltime.
                These are what keeps the staleness sweep non-zero. They are progressing.
    legacy BH   `sweep_cron` 31675207 PD/JobHeldUser -- still held, release gate unchanged.
    NOWHERE     the detached inspector is STOPPED. It will not come back unless
                `state/STOP` is deleted.

  WHAT IS STILL OPEN
    R-30 CLOSED -- cause found, no data lost (CAMPAIGN_ISSUES.md). It leaves one thing
         open: the raw registry UNDERCOUNTS terravibranium by at least 25 stations, so
         D-9's 241 and §7's 627 are lower bounds. Re-scan before any download campaign.
    D-7  the 8 jitter stations: 5 of them (II.KAPI, XA.S14, XA.S16, BL.TRMB, YS.PL70)
         were re-packaged and ARE now merged, so that recovery is realised in the index.
    D-8  unchanged -- the sweep still has no terminal state.
    13 stale + 1 missing (KZ.OTUK). Converges only when the legacy campaign drains.

  EXIT CONDITION
    $ python3 compare6b.py
    product-derived index identical across two uncached rebuilds : PASS
    station_days digest identical                                : PASS
    source columns differ only for shards rewritten between runs : PASS
    COMPARE_RC=0

    $ ls stage6/results/ | grep -c _FAILED_
    0
    $ products 1,711 + excluded 40 = 1,751   (worklist 1,752; KZ.OTUK still packaging)

  NEXT STAGE ENTRY (6C)
    * 6C's gate is the CAMPAIGN DRAINING, not more merging. `stage6_staleness.py` returns
      1 with 13 stale + 1 missing and CANNOT reach 0 while the 13 legacy tasks run. Decide
      with the PI: wait, or cancel them. Re-merging in the meantime is a non-terminating
      loop.
    * Ship the PRODUCTS to atos, and verify against `stations.parquet.product_sha256`,
      which is exactly what 6C's exit condition needs and is already recorded per station.
      Note `product_bytes` sums to 2,256,165,855,126 (2.05 TiB), not the ~1.7 TB §4 est.
    * REBUILD THE INDEX IMMEDIATELY BEFORE SHIPPING. It is a function of the products, so
      any merge between now and then invalidates the hashes. One command:
      `sbatch --export=ALL,NSHARD=48,PASS=c --array=0-47 stage6_index.slurm` then
      `sbatch --export=ALL,PASS=c s6reduce.slurm`.
    * Do NOT claim a station is "held twice" from the contribution count. 596 products
      have v1/v2 hardlinked to one inode; use `hardlinked_sources` in the index.

───────────────────────────────────────────────────────────────

## 6A — done — 2026-12-05

  WHAT CHANGED ON DISK
    stage6/consolidated/            1,663 -> 1,674 products (+19 repaired, -8 n/a)
    stage6/results/                 0 `_FAILED_`; 1,674 ok + 38 excluded = 1,712
    stage6/results_failed_20261204/ 19 pre-repair failure records, kept not deleted
    stage6/results/superseded/      23 prior results kept when a station was re-merged
    stage6/scan_d2/                 15 per-station corruption scans (evidence for D-2)
    stage6/raw_seed_registry_merged.csv   5,230 stations, the §7 registry
    stage6/{scan,repair}_*.txt      work lists used
    QUIESCED_FOR_STAGE6.txt         why the campaign is held and how to release it
    code/tree_20261205_6a/          isolated tree; holds the D-7 jitter fix, NOT deployed
    code/tree_20261013_r20/         pinned tree; Stage 6 code updated, packager untouched

  WHAT WAS MEASURED
    corruption          141 bad channel-days of 179,804 scanned = 0.078%, by a read-only
                        day-by-day scan that survives SIGSEGV by reading in a child
                        process and journalling the day it is about to touch
    repair yield        183,449 channel-days recovered across the 19
    coverage rebuild    8,042 channel-days recovered from 3 shards that were NOT corrupt,
                        only their bitmaps were
    jitter loss         9,877 station-days refused over 8 stations, ~5,900 recoverable
    campaign health     0 new stations on 2026-12-05 vs ~3.5/day over the prior 12 days;
                        228 shards on disk can never satisfy the sweep's done-test
    raw holdings        47.2 TB over 5,230 stations; 4,675 single-copy; 627 manifest
                        stations with no raw anywhere
    product total       7,225,367 CHANNEL-days (not station-days -- see §2's warning)

  WHAT WAS DECIDED, AND BY WHOM
    PI 2026-12-05   quiesce the packaging campaign for the duration of Stage 6: hold
                    sweep_cron, let running tasks finish, leave raw untouched.
    this session    repair D-2 at the DAY, not the campaign. The handoff's option (a)
                    would have discarded ~99.9% good data to avoid 0.1% bad.
    this session    do NOT deploy the D-7 jitter fix. It changes orchestrator.py under 20
                    live tasks, and re-packaging the 8 stations is a PI call (§3 D-7).
    this session    gate 1 of the verifier was WRONG, not the merge. Relaxed to what a
                    source can physically deliver, and repaid with a new gate 5.

  WHAT IS STILL RUNNING  (as of 2026-12-06 05:10)

    BlueHive3   `repack_t1` 2658907 -- ONE task left, array index 56 = KZ.OTUK, a
                never-packaged station spanning 2010-2026. Running 12h54m of a 1-day
                walltime. IT IS PROGRESSING, not hung: its shard, daystate and qc sidecar
                were all written within the last minute. Do not judge this from the log,
                which is silent by design between the start line and the final result --
                ask the artifact (rule 17). The other 63 tasks are done.

    BlueHive3   `s6close` 2659918 PENDING on `afterany` of the re-package arrays. It fires
                by itself when KZ.OTUK ends, INCLUDING on a walltime kill, and then
                rebuilds the worklist, re-merges stale and new stations, and runs the
                staleness sweep. Nothing needs a human for this to happen. Read its log
                before starting 6B.

    legacy BH   13 `sweep_r1dec_pk` draining. They write into packaged_h5/, so anything
                they touch goes stale for Stage 6 -- which `s6close` is there to absorb.
    legacy BH   `sweep_cron` 31675207 PENDING/JobHeldUser -- held, see the release gate.

  DONE 2026-12-05/06, no longer running: the tier-1 scratch purge (202 removals,
  4,551.3 GB, verified from the filesystem), the post-purge registry rescan, and 63 of 64
  re-package tasks.

  WHAT IS STILL OPEN
    D-7 (new, high -- the jitter fix, verified but not deployed)
    D-8 (new -- the sweep has no terminal state)
    11 stale stations at 11:04, growing while the packagers drain; converges by re-running
    the worklist, because `stage6_task.py` now re-merges on a newer source.

  EXIT CONDITION
    $ ls stage6/results/ | grep -c _FAILED_
    0
    $ verified 1,674 + excluded 38 = 1,712          (= worklist, = 1,712)
    $ products on disk                                1,674
    Each counted independently; all three reconcile.

  NEXT STAGE ENTRY (6B)
    * Re-run `stage6_staleness.py` FIRST and re-merge anything it lists. It exits non-zero
      while the corpus is not releasable, so gate on it rather than reading it.
    * `_exclusions` now carries `day_index` lists alongside counts, and three reason
      classes: out-of-bounds coverage, unreadable block, and `campaign="*"` for a day no
      contribution could deliver. The per-station-channel-day table 6B specifies can be
      built directly from these; a count-only row means the station predates 6A.
    * `_normalise_report` carries `coverage_rebuilt_from_samples` -- those stations' day
      lists are DERIVED, not authoritative, and the index should say so.
    * TM.SRDT and PS.TGY have v1/v2 HARDLINKED to one inode. They are recorded as two
      contributions but carry zero redundancy; check `n_copies` in the raw registry before
      claiming any station is held twice.
    * PS.TGY now has BHZ with ZERO days (all 31 were fabricated), so it joins D-5's
      no-vertical set. The 346 figure in §2 needs recounting in 6B.

───────────────────────────────────────────────────────────────
6. TRAPS THAT HAVE ALREADY COST TIME IN THIS WORK
───────────────────────────────────────────────────────────────

  * `squeue` DOES NOT ENUMERATE WHAT IS RUNNING. It enumerates what was SCHEDULED. A
    detached login-node process (`setsid nohup ... & disown`) is in no scheduler record at
    all, now or retrospectively. One such `inspector.py` ran for 18 days 20 hours mutating
    the corpus, and R-30 spent a day concluding 25 stations had lost their only raw --
    they were on terravibranium, put there by the invisible process. Run `live_jobs.py`,
    which checks the queues AND both login nodes' process tables (added 2026-12-06).

  * A TOTAL SUMMED OVER THE WRONG ROWS. §2's headline "2,330,075 three-component days"
    was `sum()` over a CSV with one row per (campaign, station); the 1,074 stations in both
    campaigns were counted twice, and the "346 stations with no vertical" counted rows, not
    stations. Overstated by 35%. Before quoting a total, check what one ROW of its source
    is -- and check whether the two "copies" are even distinct files: 596 of them are
    hardlinks to one inode.

  * A COST ESTIMATE FROM AN AVERAGE. Scaling the 2026-12-04 build's aggregate rate said
    BL.TRMB (97 GB) would take 7 hours; its own prior result JSON said 3 minutes, because
    97 GB of source holds only 850 days. The artifact had the answer and did not need
    estimating (principle A).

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
