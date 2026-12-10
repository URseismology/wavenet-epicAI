# Pipeline rules — the detailed list, grouped under the four principles

These are not style preferences. Each was learned from a defect that silently destroyed or
withheld real data in this project, and each cost days to find because the pipeline reported
success while doing the wrong thing. Source incidents are named so the reasoning can be
re-checked rather than taken on trust.

> **Read [`PRINCIPLES.md`](PRINCIPLES.md) first.** It holds the four principles these are
> grouped under, and the resolution clauses T1–T5 for the cases where two rules below pull
> in opposite directions. This file is the detail; that file is the decision procedure.

**Numbering is permanent.** Around 106 places in `src/` and `docs/` cite these by number.
Rules are therefore append-only: new ones take the next free number, and no number is ever
reused or reassigned. The 2026-12-05 restructure moved sections under headings and changed
no number and no rule text.

**Genre matters.** Most entries below are *rules* — atomic, checkable, specific to this
pipeline. Rule 9 is mostly *facts* about the environment and is marked as such. The
distinction, and why conflating it caused the list to feel unreadable, is in
[`PRINCIPLES_ASSESSMENT.md`](PRINCIPLES_ASSESSMENT.md).

---

# A. Judge the artifact, never a proxy for it

Exit codes, status flags, empty results and checkers can every one of them be satisfied without the work having happened.

Rules: 1, 2, 7, 8, 14, 17

---
## 1. Silence is not success. A clean return proves nothing.

The most expensive defects here all reported *no error*.

- 910 stations recorded `download_ok=False, download_bytes=0`, no exception, no retry.
  763 of them had real, retrievable data. ObsPy's MassDownloader had failed to initialise
  the client holding it and reported "no data available", which the pipeline recorded as
  truth (2026-10-01).
- A `set -eo pipefail` test script exited silently mid-run because a `grep` matched
  nothing. Same class of bug, in the test written to catch the bug.

**Apply:** a stage that produces nothing must distinguish *"the service said no"* from
*"we failed to ask"*. Never let the second decay into the first. Where a precondition
asserts data exists, a zero result is a **contradiction** to record and retry, not an
answer to accept.

## 2. No case is benign until retrieval has been exhausted.

PI, 2026-10-01: *"always pursue getting as much data and metadata as possible. no case is
benign until we've exhausted possibility of retrieving data and metadata."*

The coverage gate classified 360 stations as "benign — no response and also no waveform
data". Running federated discovery over them showed **213 were routable with real data**.
All 13 stations marked "unknown" were routable too. 226 stations were one step from being
written off.

**Apply:** "nothing there" is a measurement, not a default. Before recording a station,
channel or epoch as unavailable, exhaust: a different provider, a different channel band,
a different time window, and the federator's own routing.

## 7. Verify on the real artifact, not the label.

`units='counts'` could have been a mislabelling. It was not: sampling mid-coverage days
showed `units='m'` stations at RMS 1.68e-06 and `units='counts'` at 1.62e+02 — **eight
orders of magnitude** apart. The tag was telling the truth.

Equally, a station's success record can belong to a different campaign: 646 of v2's
"successes" are v1 results carried forward, their shards **hard links to v1's files** (same
inode). v2's own response-correction rate was 3%, not 64%.

**Apply:** check the data, the inode, the amplitude — not the flag. When a number looks
good, ask which run actually produced it.

## 8. Test, then keep testing after production.

PI, 2026-10-01: *"perfect case of making sure you test, test, test... and afterwards
continue to test even post production."*

Every defect above was found *after* the campaign was running and reporting healthy. The
36.9% raw-counts rate was measured once, fixed, and then recurred at 36.2% in the next
campaign because nothing re-measured it.

**Apply:** the coverage gate (`fetch_station_metadata.py --report`) and an amplitude spot
check are **post-production** checks, not pre-flight only. Re-run them against a live
campaign periodically. A number that was right once is not right forever.

## 14. A check that cannot fail cleanly will produce false findings.

The hour-one sampler reported 14 of 14 stations with findings. Two of its checks were wrong:

- It flagged an "all-zero day" on every station because it inspected only the first hour of
  each covered day, and first days often start late. `N4.V58A` day 0 has 15,900 nonzero
  samples of 86,400; days 1-4 have 86,399.
- It compared packaged components against a station's **all-time** channel availability
  rather than the window actually downloaded, which would have been wrong had epochs
  differed.

The real defect was buried among the false ones, which delayed recognising it.

**Apply:** validate the validator against a known-good case before trusting a failing
result. A checker that reports 100% failure is more likely broken than the pipeline is.

## 17. The scheduler's exit status describes the PROCESS, never the PRODUCT.

A job that exits 0 having done nothing is indistinguishable, in `sacct`, from a job that did
the work. So any check asking *"did the task finish?"* rather than *"does the artifact
exist?"* will eventually be satisfied by a task that finished without producing anything.

**The incident (R-25).** The orchestrator's quota guard is correct: above
`WAVENET_QUOTA_STOP_PCT` it stops in ~30 s rather than writing into a full filesystem. It
exits cleanly, because stopping deliberately is not an error. On 2026-11-17 that ran for 73
re-queued tasks, and SLURM recorded `COMPLETED` for every one.

`requeue_sweep.py` — the tool written to enforce principle 4 — selected work by last `sacct`
state. Those 73 were now `COMPLETED`, so it saw no orphans and reported **"nothing to
re-queue"** hourly through the night while **302 stations sat unpackaged**. The guard and
the selector were each correct in isolation; nobody asked what footprint the guard's own
success left in the scheduler's record.

**The rule.** Completion is a property of the output, not of the exit code. Decide from the
artifact — the shard, its bytes, its contents. Read the scheduler to *explain* what happened,
never to *decide* what remains.

**The tell.** Any clean state whose cause includes a deliberate early exit. Guards, skips,
dry-runs, `--limit`, idempotent "already done" short-circuits: each produces exit 0 with no
product, and each will be misread as success by anything counting exit codes. If a code path
can succeed at doing nothing, nothing downstream may infer success from it.


# B. A change exists only where something forces it to run

At every call site, in the real environment. Code that is correct, committed and unreferenced does nothing.

Rules: 3, 4, 9, 10, 12

---
## 3. A fixed list of providers, channels or endpoints will be wrong.

Three separate incidents, all the same shape:

- `location_priorities = ["", "00", "10"]` discarded real instruments at codes 01/02/30/31/32.
- `CHANNELS = "BH?,LH?"` was widened on the download side and **not** in
  `fetch_station_metadata.py`. All 77 stations the gate flagged as "has data but no
  response" carried only HH/EH/SH/MH and zero BH/LH — the fetcher could never match them.
- `PROVIDER_CHAIN` omits AUSPASS (38 stations), USPSC (37), ICGC, SED, BATS, UIB-NORSAR.
  Worse, obspy's registry entry for `USP` points at a host with **no dataselect service**,
  so a name that *is* in the list can still be the wrong endpoint.

**Apply:** prefer an authoritative lookup (the FDSN federator) over a hardcoded list, and
keep the list as a fallback. When a list must exist, it is a single source shared by every
stage that depends on it — never copied.

## 4. A fix is not deployed until something forces it to run.

`fetch_station_metadata.py` (Stage 1.5) was created, documented and correct from
2026-09-25. `orchestrator.py` was taught to read from it. But no version of `master.py`
ever referenced it — 18 commits, zero mentions — and `init` did not even create the
directory it writes into. v1 had responses only because someone ran the stage by hand; all
1,479 of its StationXML were written in a single hour, minutes after the commit landed.
v2 was a new root, so it had none, and packaged 36.2% of its stations in raw counts.

**Apply:** a stage that must run is created by `init` and **gated** by `submit`. If a
human has to remember it, it will be skipped, and the skip will be silent. Review question:
*what would happen if nobody ran this?*

## 9. Prove the environment, not just the code.

> *Genre: mostly FACTS, not a rule.* The list below is environment reference —
> true of this cluster and this stack, not an invariant. It is kept at this number
> because it is cited, but read it as a lookup table.

Verified-correct code still failed repeatedly for environmental reasons that produced
confusing errors:

- `--export=NONE` is load-bearing: submitting from an activated conda env causes a double
  activation that breaks `pkg_resources` with `ImportError: cannot import name '_manylinux'`.
- `sbatch --wrap` runs under `sh`, where `conda activate` silently does nothing.
- `set -u` kills the job inside conda's own `gdal-activate.sh`.
- `MaxArraySize = 1001`, so indices above that need `WAVENET_IDX_OFFSET` blocking.
- Indices are rows in `<root>/manifest/fps_stations.csv`, the **size-sorted** copy — not
  `metadata3/fps_stations_v2.csv`. Using the wrong one writes into the wrong station.

**Apply:** when a stage "works by hand but not in production", suspect the environment
before the logic, and record the finding here rather than re-deriving it.

## 10. Isolate changed code so drift is a diff, not an argument.

The live framework and the patched recovery framework are separate trees with checksums
recorded in `VERSIONS.txt`. Exactly one file differs. That made "did a bad patch cause
this?" answerable in seconds — the answer was no, and the audit proved it rather than
asserting it.

**Apply:** deploy changed pipeline code beside the running one, not over it, and record
checksums of both.

---

## 12. A fix applied at one call site is not applied.

This is principle 3's sibling and it recurred five separate times in one day:

- `CHANNELS` widened in `orchestrator.py`, not in `fetch_station_metadata.py` → 77 stations
  could never obtain a response.
- Stage 1.5 built and consumed, never produced by `master.py` → 36.2% raw counts.
- The non-integer-rate `resample` guard present in terravibranium's packager, absent in
  BH3's orchestrator → 54 channels on a wrong time grid.
- Provider pinning applied at construction, not at retry → the campaign above.
- `resample(1.0)` ported verbatim across a different obspy/scipy pair → crashed every day
  of every affected station.

**Apply:** when changing a constant, a client construction, or a selection rule, grep the
whole acquisition tree for other uses *before* committing. Prefer one shared definition
over a correct copy.


# C. Preserve what you cannot reconstruct

The data, and the evidence that explains it. Raw you discard may be unavailable at any price; a baseline you overwrite cannot be recovered at all.

Rules: 5, 6, 11, 15, 16

---
## 5. Never package data you cannot correct.

PI, 2026-10-01: *"data that is not correct is not useful data. raw packaged SEED is useless.
it has to be packaged correctly."*

Raw counts are not amplitude-comparable across stations, so they cannot be cross-correlated.
Recording the degradation (`response_ok=False`) was not enough — it filled the archive with
unusable shards marked complete, and by the time it was noticed the inspector had purged
the raw they came from, so repair meant re-downloading.

**Apply:** fail the unit of work rather than writing a product that is known-bad. An
explicit failure stays visible and re-runnable; a recorded degradation does not.

## 6. Keep the raw until the product is verified.

The inspector purges verified raw SEED to reclaim scratch. That is only safe once packaging
is trusted. It was not, and the purge turned a re-packaging job into a re-download.

**Apply:** the inspector is **off by default**. Turn it on per-campaign, once that
campaign's packaging has been verified end to end. Be aware some delivered data is no
longer retrievable at all — `BL.CDCB` holds 20 days from 1992 that no provider now serves —
so never discard packaged output until a verified replacement exists.

## 11. When a defect appears right after you changed something, audit your own change first.

The costliest hour of 2026-10-01 was spent here. The corrected campaign launched at 01:33
and by 02:30 its output was 3.6% complete, with 75% of stations missing components. Four
mechanisms were hypothesised and tested in turn — `location_priorities=["*"]`, reuse of one
`MassDownloader` across the year loop, provider throttling at 48-way concurrency, and
scratch quota. **All four were wrong**, and each cost a download cycle to disprove.

The actual cause was a one-line gap in a change made six hours earlier. Pinning the
downloader to the federator's endpoint was applied to the initial construction and **not to
the rebuild inside the retry loop**, 130 lines further down:

```python
mdl = MassDownloader()          # retry path -- no providers, falls back to federated discovery
```

106 of 110 stations hit a retry, so nearly all of them silently finished on the unpinned
path. `TA.N49A` downloaded 39 files in 78 s and reported `package_ok=True`; the pinned path
fetches 3,696 files across all six channels.

**Apply:** before theorising about ObsPy, the provider, or the cluster, `grep` every call
site of whatever you most recently touched. A plausible external mechanism is far more
expensive to disprove than your own diff is to re-read.

## 15. Measure and log before you patch. A speculative fix destroys the baseline.

When production breaks, the first move is to MEASURE and LOG, never to patch. A fix deployed
into a running campaign without a hypothesis, a test and a verification trail is bad form even
when it is harmless, because it removes the clean baseline needed to find the real cause.

**Incident, 2026-10-05.** 182 campaign tasks were OOM-killed. Within minutes two changes went
into `orchestrator.py` mid-campaign (`RECYCLE_EVERY=365`, `del mdl`) on a hypothesis that was
then disproved by its author's own tests. Neither could corrupt data, but both changed the
memory profile, so every future RSS measurement must be split by whether a task started before
or after that deploy — and tasks within one job span both. The cause is still unknown and is
now harder to establish than before the "fix".

**Mid-campaign is not the problem; unverified is.** The same day, two other mid-campaign
changes were legitimate because each carried a trail: the slurm repoint was proven by a
six-station canary showing `[discovery] pinned` before the full launch, and the response
fetcher fix was verified on three known-bad stations before deploy.

**If the bleeding must be stopped now**, prefer a CONFIGURATION mitigation that leaves code
untouched — more memory, fewer concurrent tasks — because configuration is trivially
reversible and does not confound the diagnosis. And once speculative changes are already in,
resist adding a corrective: a third code state makes the measurement worse, not better.
Record the confound with its deploy time instead.

## 16. Production changes only on a verified diagnosis — the five conditions

The premise, PI 2026-10-05: *"Code always works, until a bug is found. There are always bugs.
Just bugs that haven't yet been found. They will be found, code will be fixed. Code will work,
until..."*

So these rules are not an attempt to prevent bugs. That is not on offer. They govern the
RESPONSE to a bug, because the response is where you either keep or destroy your ability to
understand the system. The year-window defect sat in this pipeline from v1 through two
campaigns that were each credited as fixes; it surfaced eventually, as it always would. What
mattered was that the response preserved enough evidence to find it.

### The rule

A production change requires ALL FIVE:

| | |
|---|---|
| **a** | an **observed failure in production** — not a suspicion, not a code smell |
| **b** | a **falsifiable hypothesis naming the mechanism**, written down BEFORE the fix |
| **c** | that hypothesis **verified against evidence**, with the obvious alternatives ruled out |
| **d** | a fix **verified in isolation** against the failing case, exercising the dimension that failed |
| **e** | **scope limited** to what the hypothesis implicates |

Missing any one: **log it**, and if the bleeding must be stopped, **mitigate by configuration**.

This refines the earlier "production changes only on a FAILED test", which made a failure
SUFFICIENT. It is not. On 2026-10-05 a genuine failure (182 OOM-killed tasks) was treated as
licence to patch; the failure was real and everything after it was not.

### Corollaries

1. **A failure authorizes an INVESTIGATION, not a change.** This is the condition that was
   missing and the one that was violated.
2. **Plausible is not verified.** PI: there is no such thing as plausibility — only correct
   logic or incorrect data. Three plausible explanations for the OOM were offered and all
   three were disproved by their own author's tests.
3. **If the cause cannot be established, mitigate by CONFIGURATION, never by code.** Memory,
   concurrency, walltime: reversible, and they do not confound the diagnosis.
4. **Preserve the failing state until it is measured.** A fix deployed before measurement
   destroys the baseline. This is why the speculative OOM changes were reverted rather than
   kept (R-11).
5. **Verify in the dimension that failed.** R-1 and R-11 both hid because every test differed
   from production in exactly the dimension that mattered — short windows, small stations.
6. **Verified at one call site is not verified everywhere.** Grep the diff's call sites; this
   recurred five times in a single day (principle 12).
7. **A revert needs less justification than a patch.** Reverting restores a verified state;
   patching creates an unverified one. Let the asymmetry bias you toward reverting.

### Scope

This is the rule DURING AN ACTIVE CAMPAIGN. Between campaigns, ordinary development applies:
changes go through the normal isolated-test cycle and do not need a production failure to
justify them.

---


# D. Bound the work, and make every loop terminate

A test with no window and a retry with no terminal state both consume without converging, and both look like progress from outside.

Rules: 13, 18

---
## 13. Bound the test, not the dataset.

`orchestrator.py` has `WAVENET_START`/`WAVENET_END` and `WAVENET_DAY_START`/`DAY_END`
precisely so a test can cover a week. They went unused for most of a day: canaries
downloaded entire multi-year station histories to answer questions five days would settle —
`3D.MM05` pulled 32 GB to demonstrate it returns three components, and `7B.SA01` fetched
104 days to show `units='m'`. Bounded, the same checks ran in minutes.

Related: pick test windows **from the discovery manifest's real epochs**. Guessing a year
produced three separate zero-byte runs that looked like failures and were not.

**Apply:** every verification run gets an explicit window. If a test needs a station's whole
history, say why.

## 18. A retry without a terminal state is not a retry, it is a leak.

A retry loop assumes failure is transient. When the failure is deterministic, retrying does
not converge — it burns the same capacity on the same work for ever, and the longer it runs
the more confidently the queue looks busy.

**The incident (R-28).** The hourly `sweep_cron` re-queued 45–47 `r1dec_pk` and exactly 18
`step4_retry` tasks every hour for 24 hours, same station names each time, consuming all five
`urseismo` nodes and producing **zero new stations** on 2026-12-05. Two deterministic causes:
18 stations refuse without an instrument response, and 228 shards exist on disk whose
`package_ok` flag can never become true because the packager defines it as *"did this run add
a day"*. Neither can be changed by trying again.

The sweep had already met this exact hazard once. R-25's entry reads: *"would have produced
126 guaranteed failures, re-submitted hourly forever. The sweep now checks for raw and reports
those separately instead."* That fixed one cause. The loop needed a **general** terminal
state, and got a special case.

**The rule.** Every retry needs a budget and a quarantine. After N attempts producing the same
outcome, stop retrying, record the station and the reason, and report it as a distinct
population — not as pending work. "Still queued" and "will never succeed" must never look the
same from outside. And when you find yourself adding a second special case to a retry
selector, the selector needs a terminal state, not a third one.


---
## 19. A summary statistic must be validated against something external before it is optimised.

*Added 2026-12-10, after Stage 9 built three objective functions in a row that were
self-consistent, monotone, and measuring the wrong thing.*

Internal consistency is not evidence. A statistic can be scale-free, reference-free,
reproducible and still answer a different question from the one being asked — and if it is
then used to *rank* parameters, every conclusion drawn from it inherits the error silently.

What this cost, in one stage:

| the statistic | why it looked fine | what it actually did |
|---|---|---|
| ridge `prominence`, bar 2.0 | "the peak stands twice the typical level" | 2.0 is the **median of pure noise**; a noise input outscored a noisy signal |
| the same, bar 8.0 | derived from a measured noise null | the fix never reached the call site — `assess()` shadowed the constant with its own literal (rule 12, again) |
| the same, lobe found adaptively | tracked noise monotonically on synthetics | still **anti-correlated** with the verified instrument on real data: 1.2 where `_snr_at` read SNR 220 |

The third is the instructive one. It passed a noise ladder, it passed a known-good and a
known-bad, and it was still wrong — because at short distance the whole 2–5 km/s velocity
window is `0.3 r` seconds of lag and a wavepacket fills a third of it, so there is no
background *inside* the window and the statistic was measuring the signal against itself.
No amount of internal testing finds that. Three things did:

1. **Compare against an instrument that is already verified.** `stage8_engine._snr_at` had
   passed Stage 8's 5/5 exit test against Stage 5's published numbers. Correlating the new
   statistic against it is one line and it is decisive.
2. **Measure a null.** Run the statistic on pure noise and look at the distribution, not at
   one number. That is what exposed the bar sitting at the noise median.
3. **Plot the thing.** The defect in R-31 and the structural error above were both visible
   in one figure and invisible in two days of argument about the scalar derived from it.

And the corollary, which is where this rule earns its place beside rule 1 ("silence is not
success"): **a surprisingly GOOD result deserves more scrutiny than a surprisingly bad one**,
because nobody goes looking. R-31 was found only because a 24 h window scored 850x better
than a 12 h one and that was too good to accept.

> Separate what a statistic is for. Stage 9 ended up needing three, which one number had been
> conflating: **DETECTION** (is there an arrival — validate against SNR), **ACCURACY** (is it
> in the right place — validate against a model, in a band where the comparison is legitimate)
> and **RESOLUTION** (how sharply is it localised — a property of the instrument and the path,
> to be *recorded*, never optimised).

---

## Review checklist for any acquisition-stage change

- [ ] If this produces nothing, can the caller tell "service said no" from "we failed to ask"?
- [ ] Does anything **force** this to run, or does a human have to remember?
- [ ] **Has this already been half-fixed?** `git log --oneline --all | grep -i <symptom>` and
      grep `CAMPAIGN_ISSUES.md` BEFORE diagnosing. A prior partial fix is the likeliest prior
      art, and its commit message often names the gap it left (R-27: the fix was three months
      old and its own message identified the line it did not touch).
- [ ] **Does this retry have a terminal state?** If the failure recurs identically, does
      anything stop it, or does it re-queue for ever? (18)
- [ ] **Is the completion flag asking what you think it asks?** `package_ok` means "this run
      added a day", not "the shard is complete". Check both directions: artifact present but
      flag false is as wrong as flag true but artifact absent (17, R-28).
- [ ] **Does a truncated diagnostic keep the part that identifies the failure?** A Python
      traceback puts the exception type on its LAST line; `err[:200]` kept the banner and
      discarded the cause for all 19 Stage 6 failures.
- [ ] Is any provider/channel/endpoint list hardcoded, and duplicated in another stage?
- [ ] Can this write a product that is known-bad? Does it fail instead?
- [ ] Is there a post-production check that would catch this recurring?
- [ ] Has it been verified against the artifact (amplitude, inode, bytes) or only the flag?
- [ ] Is the changed code isolated from the running code, with checksums recorded?
- [ ] Have you grepped **every** call site of what you changed, not just the one you edited?
- [ ] Does your verification run have an explicit bounded window, with the epoch taken from
      the discovery manifest rather than guessed?
- [ ] If a check reports everything failing, have you validated the check itself first?

## How long this took, and why

Recorded because the time cost is the argument for the checklist above.

| | |
|---|---|
| Measuring the delivered network, finding 910 "no data" stations | ~1 h |
| Diagnosing it (obspy's `http://` vs `https://`, federator routing) | ~1 h |
| Finding the raw-counts defect and that Stage 1.5 was never wired | ~1.5 h |
| Dead channels, sampling rates, guards, canaries | ~2 h |
| **Diagnosing a one-line gap in my own change** | **~2 h, four wrong hypotheses** |

The last row is the outlier, and it is the cheapest one to have avoided: the answer was a
`grep` of the function I had edited that morning. Every other defect that day was someone
else's unwired fix or a genuine external surprise; that one was self-inflicted and then
self-obscured by looking outward first.

The second largest avoidable cost was unbounded test downloads — hours of wall-clock spent
fetching multi-year histories to answer questions that five days of data settle.

