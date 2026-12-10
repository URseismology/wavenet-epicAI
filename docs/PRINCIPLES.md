# Principles — the four, and how to resolve them when they conflict

Read this one. It is short on purpose.

The detailed rules are in [`PIPELINE_PRINCIPLES.md`](PIPELINE_PRINCIPLES.md), grouped under
these four and keeping their original numbers so existing citations stay valid. Why there
are four rather than eighteen, and whether any of it has helped, is in
[`PRINCIPLES_ASSESSMENT.md`](PRINCIPLES_ASSESSMENT.md).

---

## Three genres, which the old list conflated

Most of the bloat was a taxonomy error. The eighteen numbered items were never eighteen
principles — they were four principles, about twelve rules, and two reference facts.

| | what it is | how it behaves |
|---|---|---|
| **Principle** `A–D` | an invariant about the world. Explains *why*. | Few. Stable. Should almost never change. |
| **Rule** `1–18…` | atomic, precise, checkable, specific to this pipeline. | Many. Append-only; **numbers are never reused or renumbered**, because ~106 places cite them. |
| **Fact** | environment or provider reference — `MaxArraySize = 1001`, the 5-connection cap. | Not a rule at all. Lives in the facts section and in `PROVIDER_LIMITS.md`. |

A rule can be **crossed** when a principle or a resolution clause says so, provided the
crossing is recorded. A principle cannot be crossed silently; if one is genuinely wrong,
change it here and say what changed.

---

## The four principles

**A. Judge the artifact, never a proxy for it.**
Exit codes, status flags, empty results, and checkers can every one of them be satisfied
without the work having happened. Decide from the thing itself — the bytes, the amplitude,
the inode, the day count. Read the scheduler to *explain*, never to *decide*.
*A summary statistic is a proxy too* (rule 19, 2026-12-10): validate it against something
external before optimising anything with it, and look at the image before arguing about the
number derived from it.
→ rules 1, 2, 7, 8, 14, 17, 19

**B. A change exists only where something forces it to run — at every call site, in the real
environment.**
Code that is correct, committed and unreferenced does nothing. So does a fix applied to one
of five call sites, or one that dies on activation under `--export=NONE`.
→ rules 3, 4, 9, 10, 12

**C. Preserve what you cannot reconstruct: the data, and the evidence that explains it.**
Raw SEED you discard may be unavailable at any price. A baseline you overwrite with a
speculative fix cannot be recovered at all. Both are irreversible; treat them the same way.
→ rules 5, 6, 11, 15, 16

**D. Bound the work, and make every loop terminate.**
A test with no window, and a retry with no terminal state, both consume without converging
and both look like progress from outside.
→ rules 13, 18

---

## Resolution clauses — what to do when two of them pull apart

These exist because the old list stated rules that contradict each other in practice and
left the reader to pick. Each clause below was written after a specific conflict cost us
something.

**T1 · Granularity.** *Rule 5 ("never package data you cannot correct — fail the unit of
work") against rule 2 ("no case is benign until retrieval is exhausted").* They conflict only
because "the unit" is unstated.
> **Fail the smallest unit that isolates the defect** — the day, not the channel; the
> channel, not the station; the station, not the campaign. Exhaust retrieval at every larger
> unit before writing any of it off.

*Cost of not having this:* Stage 6's plan proposed discarding a whole campaign's contribution
to avoid corrupt blocks. Measured, the corruption was 141 channel-days in 179,804 — 0.078%.
Day-level repair kept 183,449 channel-days that campaign-level repair would have discarded.

**T2 · Deployment.** *Rule 10 ("isolate changed code beside the running copy") against rule 4
("a fix is not deployed until something forces it to run").* Isolation delays; forcing
demands. Both satisfied at once can mean shipping nothing.
> **Isolation is a staging state with an expiry, not a destination.** A verified fix that is
> not deployed is an OPEN DEFECT and must be logged as one, naming the condition that will
> release it.

*Worked example:* R-27 was verified and deliberately held — correctly, but only because the
release condition was named ("campaign quiesced, no PENDING array tasks"), and it was then
deployed the moment that condition was met.

**T3 · Retention.** *Rule 6 ("keep the raw until the product is verified") against a finite
filesystem.* Rule 6 cannot be obeyed forever, and says nothing about how to choose, so it
gets broken silently rather than deliberately.
> **Keep raw until the product is verified AND a second copy exists.** When space forces a
> choice, purge only what the registry shows held in **two or more places**, and record the
> decision. Never purge a single copy to make room.

*Cost of not having this:* 241 stations (R-29) now have a defect and no raw anywhere, so
their only route is a re-download that returns ~0.70x of a held copy. The merged raw registry
(`stage6/raw_seed_registry_merged.csv`) makes "how many copies" answerable; before it, the
question could not even be asked.

**T4 · Trust.** *Rule 14 ("a check that cannot fail cleanly will produce false findings")
against rule 1 ("silence is not success").* One says distrust bad news, the other distrust
good news. Applied literally, you re-validate the instrument before every reading.
> **Validate the instrument once per instrument, not once per reading.** A checker earns
> trust with a known-good and a known-bad case when it is written or changed; after that its
> verdicts stand until the checker itself changes.

**T5 · Policy consistency.** *New, 2026-12-05.* A decision recorded in one layer is not a
decision taken by the system.
> **A policy decision binds every layer that can enforce it.** Recording it in one module's
> docstring is not adopting it. When a decision is made, grep every layer that could
> contradict it — the same discipline rule 12 demands of a code fix.

*Cost of not having this:* "Admission is units only; sampling-rate jitter is accepted and
recorded" (PI, 2026-10-08) was implemented in `consolidate.py` and contradicted in
`write_channel_day`, which refused rate jitter outright. 9,877 station-days sat behind that
inconsistency for two months.

---

## The one thing that actually makes any of this work

Every rule that held was **compiled into tooling**. `lockutil` enforces one writer per shard;
`--export=NONE` is in the submit scripts; the staleness sweep exits non-zero. Every rule that
was violated lived **only in prose** — including, on 2026-12-05, the testing policy, violated
by the same session that had quoted it hours earlier.

That is rule 4 applied to this document: *a fix is not deployed until something forces it to
run*, and a document is not a forcing function. When a rule matters, the next step is not to
restate it more firmly. It is to make something fail without it.

### `preflight.py` — the first of those

`src/wavenet_pipeline/00_waveform_acquisition/production/preflight.py` refuses, rather than
advises. It runs in the entry point, so it applies to every invocation including by someone
who never read this file, and it returns the same verdict regardless of how the caller reads
a directory name — the 2026-12-05 violation happened because `stage6/` was interpreted as a
working area, and a path check has no interpretation. It resolves symlinks first, so a path
that reaches production without naming it is still caught.

| check | rule |
|---|---|
| `test_outside_production` | testing policy rule 1 |
| `bounded_window` | 13 |
| `environment.squeue`, `environment.h5py` | 9 |
| `code_provenance` (stamps, never refuses) | 10, R-8 |

**It fails closed, and a crossing must be named:**
`WAVENET_PREFLIGHT_ALLOW=bounded_window`. The crossing is then written into the report and
from there into the result — recorded, not skipped. A bypass that leaves no trace would put
us back to prose with extra steps.

### `live_jobs.py` — the second, and it exists because A was stated and still broken

`src/wavenet_pipeline/00_waveform_acquisition/production/live_jobs.py` answers "what is
running" from **both clusters' queues and both login nodes' process tables**, and exits
non-zero if anything is live *or if any host could not be checked* — because "I could not
look" reported as "nothing is there" is the whole failure mode.

*Cost of not having this (2026-12-06).* Principle A already said, in this file, *read the
scheduler to explain, never to decide*. The Stage 6 handoff's live-jobs gate nonetheless
spelled "what is running" as `squeue -u tolugboj`. A `squeue` enumerates what was
**scheduled**; it does not enumerate **processes**. An `inspector.py` started with
`setsid nohup … & disown` ran on the BlueHive3 login node for **18 days 20 hours**,
archiving raw SEED to terravibranium and freeing the local copies, and appeared in no
`squeue` and no `sacct` — not live, and not retrospectively. Three investigations ruled it
out "because no inspector job ran". R-30 then spent a day establishing that 25 stations had
lost their only raw copy. They had not: the data was on terravibranium, exactly where the
invisible process had put it, verified by file count and byte total before anything local
was freed.

Two proxies, one finding, same principle: holdings were decided from a stored registry CSV
instead of from the hosts, and liveness was decided from the scheduler instead of from the
process table. **The registry was not even wrong — it was older than the filesystem it
described**, written at 06:56 while the archive happened at 17:42 the same day. A snapshot
differenced against a later snapshot reads as destruction.

The lesson is not "be more careful with `squeue`". It is the one this section already
makes: a principle that lives only in prose is the one that gets violated, including by
people who have read it. So the gate now calls a program that looks at both, and the
handoff cites the program instead of naming a command.

**About half the rules cannot be mechanised at all** — 11 (audit your own diff), 16's five
conditions, T1's granularity judgement. Those stay prose, and it is better to say so than to
imply a cover that does not exist.
