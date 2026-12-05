# Assessment: do the principles help, or do they cause stuttering?

**Asked by the PI, 2026-12-05**, after the list reached eighteen items: can they be
distilled, do any contradict, what is the difference between a rule and a principle, and
*have they actually helped* — or have they produced stuttered progress?

This is the assessment, not the restructure. The restructure it recommends is
[`PRINCIPLES.md`](PRINCIPLES.md); the detailed rules stay in
[`PIPELINE_PRINCIPLES.md`](PIPELINE_PRINCIPLES.md) with their numbers intact.

---

## 1. Can they be distilled? Yes — eighteen to four

Every item maps to one of four invariants, with nothing left over:

| Principle | Absorbs | Theme |
|---|---|---|
| **A** Judge the artifact, never a proxy | 1, 2, 7, 8, 14, 17 | what counts as evidence |
| **B** A change exists only where something forces it to run | 3, 4, 9, 10, 12 | what counts as deployed |
| **C** Preserve what you cannot reconstruct | 5, 6, 11, 15, 16 | irreversibility |
| **D** Bound the work; every loop terminates | 13, 18 | convergence |

D is the thinnest — rule 18 is arguably a special case of A, since a retry with no terminal
state is a queue whose "pending" status lies about progress. The honest floor is **three or
four**. Four is kept because convergence is a distinct failure mode in practice and people
look for it under its own heading.

**The numbers must not change.** `grep` finds ~106 citations of specific rule numbers across
`src/` and `docs/` — `principle 12`, `(§7)`, `PIPELINE_PRINCIPLES 4`. Renumbering would break
every one, which is rule 12's own failure mode applied to our documentation. So the rules keep
their numbers permanently and are *grouped* under the four principles rather than replaced by
them.

---

## 2. Do they contradict? Five tensions, one of which was expensive

Resolution clauses T1–T5 in [`PRINCIPLES.md`](PRINCIPLES.md) address these. Summarised:

| | Tension | Resolution |
|---|---|---|
| **T1** | 5 (fail the unit) vs 2 (exhaust retrieval) — "the unit" unstated | fail the **smallest** unit that isolates the defect |
| **T2** | 10 (isolate) vs 4 (force it to run) — both satisfied = ship nothing | isolation is **staging with an expiry**; an undeployed verified fix is an open defect |
| **T3** | 6 (keep raw) vs a finite filesystem | keep until verified **and** a second copy exists; purge only ≥2-copy holdings |
| **T4** | 14 (distrust bad news) vs 1 (distrust good news) | validate the instrument **once per instrument**, not per reading |
| **T5** | a policy adopted in one layer, contradicted in another | a decision **binds every layer that can enforce it** |

**T1 is the expensive one.** Stage 6's plan proposed, for 15 stations with corrupt gzip
blocks, "merge from the other campaign alone" or "exclude and record" — rule 5 applied at
campaign granularity. Measured, the corruption was **141 channel-days of 179,804 (0.078%)**.
Campaign-level write-off would have discarded ~99.9% good data to avoid 0.1% bad; for
`AI.BELA` it meant dropping v2's 20,000+ days to avoid three. Repairing at day level kept
**183,449 channel-days**. The rules as written did not say which reading was right.

**T5 was found the same day and cost more.** "Admission is units only; sampling-rate jitter is
accepted and recorded" (PI, 2026-10-08) was implemented in `consolidate.py` and silently
contradicted by `write_channel_day`, which refused any rate disagreement. **9,877 station-days**
sat behind that for two months. A policy recorded in one layer's docstring is not a policy the
system holds.

---

## 3. Rules versus principles

The list mixed three genres under one numbering, and that is most of why eighteen felt heavy:

- **Rule 1** ("silence is not success") is a principle — an invariant about evidence.
- **Rule 6** ("the inspector is off by default") is a rule — atomic, precise, checkable.
- **Rule 9** is **neither**. It is a list of environment facts: `--export=NONE` is
  load-bearing, `sbatch --wrap` runs under `sh`, `MaxArraySize = 1001`. That is reference
  material, and filing it as a principle means you cannot skim the list.

You cannot read a list at a glance when some entries are philosophy and others are flags. The
split into principle / rule / fact is the fix, and it is why four reads faster than eighteen
without losing anything: nothing was deleted, it was filed.

---

## 4. Have they helped? Yes, and the drag is real and locatable

Both halves are true, and the discriminator is sharp.

**Where they helped, on 2026-12-05 alone:**

| Rule | What it prevented |
|---|---|
| 14 | A false "31 source days LOST" finding. The verifier was stricter than physical reality; without 14 I would have "fixed" a correct merge. |
| 15, 16 | Patching `orchestrator.py` mid-campaign on a plausible-but-unverified hypothesis. |
| 12 | A second copy of `canonical_sampling_rate` instead of one shared definition. |
| 9 | Testing R-27 in a file rather than against the deployed artifact in the real env. |
| 17 | Reading `sacct` instead of counting shards, which would have hidden R-28 entirely. |

**Where they cost:**

- Validating every checker before trusting it. Correct, and slow — T4 now bounds it.
- Holding R-27 for hours under 10 and 16 while the data stayed lost — T2 now bounds it.
- **They did not prevent the violation they exist to prevent.** The testing policy says a test
  never runs inside production. This session wrote 5.8 GB of test output into
  `wavenet_ncf_production_v2/stage6/` — hours after citing that policy. Not from
  disagreement; it simply was not in the path of anything that ran.

### The finding that matters

> **Every rule that held was compiled into tooling. Every rule that was violated lived only in
> prose.**

`lockutil.acquire_station_lock()` enforces one writer per shard, so R-26 has not recurred.
`--export=NONE` is in the submit scripts, so the activation trap does not recur. The staleness
sweep exits non-zero, so a release can gate on it mechanically. Meanwhile the testing policy,
a paragraph in markdown, was broken by a reader who had quoted it the same day.

This is rule 4 turned on the rule-set itself: *a fix is not deployed until something forces it
to run*, and **a document is not a forcing function**. The stuttering is largely the cost of
re-deriving by hand what ought to be a precondition in code — and it scales with the number of
prose items, which is exactly why eighteen felt heavy while the four underlying invariants do
not.

**So the answer to "have they helped" is: in proportion to how much of each one is
executable.** The prose is necessary — it is how the reasoning survives a context reset — but
it is the specification, not the enforcement.

---

## 5. What this recommends

1. **Four principles, rules keep their numbers forever.** Done — [`PRINCIPLES.md`](PRINCIPLES.md).
2. **Split principle / rule / fact.** Done. Rule 9's environment list is reference material and
   is labelled as such.
3. **Write the resolution clauses.** Done — T1–T5. T1 and T5 would each have saved real data.
4. **Make the top items executable.** Started 2026-12-05 with `preflight.py`, which refuses
   rather than advises and is verified against the exact violation this session committed:
   - `test_outside_production` refuses when an output path resolves under a production root.
     Tested against `.../wavenet_ncf_production_v2/stage6/test6a` — the literal path used
     wrongly today — and it refuses, having resolved the symlink first;
   - `bounded_window` (rule 13) and the rule 9 environment assertions;
   - crossings must be NAMED (`WAVENET_PREFLIGHT_ALLOW=...`) and are recorded in the report,
     because a silent bypass is prose with extra steps;
   - roughly half the rules cannot be mechanised — 11, 16's five conditions, T1's
     granularity judgement — and saying so is better than implying cover that is not there.
   Still outstanding:
   - `stage6_staleness.py` already gates releases mechanically — more of that shape;
   - the review checklist as a script, not a list to remember.
5. **Load the four principles every session, link the rest.** The four are inline in
   `CLAUDE.md`; this assessment and the detailed rules are one link away. Making all three
   mandatory reading would rebuild the bloat this assessment exists to remove.

---

## 6. Honest limits of this assessment

It is written from one session's evidence plus the incident record, by the agent whose work it
assesses — so it is biased toward finding the rules useful, and toward reading its own
violations as instructive rather than careless. The counter-evidence is in
`CAMPAIGN_ISSUES.md`, which is the better source for how often a rule was in place and the
defect happened anyway. Two of the five tensions (T1, T5) were found only because they cost
something measurable on the same day; there is no reason to think the other three are the last
of them.
