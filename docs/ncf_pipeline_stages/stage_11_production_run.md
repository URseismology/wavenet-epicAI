# Stage 11 — the full production correlation run, as a sweep

**Commenced 2026-12-21.** PI approval to start is recorded in the Stage 11 entry block of
`STAGE6_HANDOFF.md` (*"prioritize commencing Stage 11 since we don't need it for Stage 10
and 12"*) and is the explicit approval the standing constraint required before any full run.

Scope: three FastMSPEC NW arms over the whole corpus at `n = 43,201` (12 h), Z-Z (Rayleigh),
full passband stored. The single-taper arm is a separate arm by construction and joins when
built; T-T (Love) is gated on the orientation audit, not on engine work.

---

## HYPOTHESIS

The correlation is the only step in the programme that is expensive to redo and cheap to
run, so it should be run first, at full fidelity, and over the whole corpus — with every
later choice (band, NW, alpha, dispersion method, distance scope) left as a post-process on
the stored coherence rather than baked into it.

---

## SETUP

### The three arms, re-derived before anything was changed

The entry block states the rule — *take the largest arm within `min(3·NW_high, NW_lag)`* —
and three NW values. Re-deriving it reproduces the entry block's own ratio spans to two
decimals, which is the check that the rule and the numbers are the same statement:

    NW_high(r) = n·c_min / (4r)       n = 43,201, c_min = 3.20 km/s over the FULL passband
    NW_lag(r)  = n·U / (2r) = (2U/c_min)·NW_high ≈ 2.36·NW_high

| arm | ratio `NW/NW_high` across its band | distance span that implies | entry block's label |
|---|---|---|---|
| **NW = 40.0** | 0.96 → 2.31 | 829 → 1,996 km | "r < 2,500 km" |
| **NW = 11.0** | 0.95 → 2.23 | 2,985 → 7,007 km | "2,500–9,000 km" |
| **NW = 3.5** | 0.96 → 2.02 | 9,480 → 19,989 km (= corpus max) | "r > 9,000 km" |

`NW_lag ≈ 2.36·NW_high` is what binds, never `3·NW_high`, because `2U/c_min ≈ 2.36 < 3` for
Rayleigh — so the upper end of each arm's span is the group axis's lag-reach ceiling (R19),
not the resolution ceiling. **Nothing was changed.**

> [!NOTE]
> **Two gaps exist between the arms' spans, and they do not matter here.** 1,996–2,985 km and
> 7,007–9,480 km fall outside every arm's `[0.95, 2.36]` window; the nearest arm there sits
> at 0.64–0.80× or 2.86–3.02× `NW_high`. Because **every arm runs the full corpus**, this is
> a question of which arm a pair is *read from*, which is a downstream and revisable choice,
> not a question of what is computed. Restricting each arm to its own band would have been
> ~3× cheaper and would have foreclosed exactly that choice — and the PI asked for Stage 11
> *as a sweep*.

> [!IMPORTANT]
> **`NW = 3.5` GETS TWO TAPERS, NOT SEVEN.** The entry block estimates `K ~ 7` from the
> textbook `2·NW − 1`. The engine reports the real count, and it is lower throughout,
> proportionally most at small NW, because `FastMultitaper` keeps only tapers above its
> `CUTOFF = 1 − 1e-5` concentration:
>
> | NW | 3.5 | 11.0 | 21.601 | 40.0 |
> |---|---|---|---|---|
> | `2·NW − 1` | 6 | 21 | 42.2 | 79 |
> | **K measured** | **2** | **16** | 36 | **72** |
>
> This is a property of the arm that covers **54% of the corpus** (every path beyond
> 9,000 km, our median 9,509 km path included), and it belongs on the record: that arm's
> per-day coherency is a 2-taper estimate, recovered only by stacking over ~500 days. It
> does not change the arm — NW is set by the resolution and lag ceilings, not by K — but it
> sets the expected variance, and the three arms' near-equal cost below is a consequence.

### The grid: `composite-linear`, m = 86,436

The engine's own documented default, and the choice matters physically rather than tidily.
`m ≥ 2n` makes the inverse transform the **linear** correlation; at `m < 2n` it is circular
and lag content beyond ±m/2 folds back onto the acausal side. Measured by `stage8_pad.py`:
SNR **302 → 423** at 161 km and **4.89 → 7.52** at 18,348 km. `composite-linear` (7-smooth,
86,436) is also cheaper than `pow2-linear` (131,072) and stores 98 GB per arm instead of
148 GB. Stage 8's *pilot* used `pow2` (circular) — that was a pilot setting, not a verdict.

### Everything else

| | |
|---|---|
| `n` | **43,201** = 12 h. Forced by R-31: a 24 h window needs 86,401 samples and a day holds 86,400, so the engine refuses it. 12 h is the longest window that exists within a day. |
| band stored | **the FULL passband, 2.5–200 s.** 40–80 s is a benchmark band, not a protocol limit (PI, 2026-12-20; R20 amendment). |
| `alpha` | not an arm. It filters a finished stack, so a whole ladder nests inside one correlation. |
| component | **Z-Z** only. T-T gated on the orientation audit. |
| partition | BH3 `standard`, 24 array tasks per arm (Stage 7's equal-pair-day chunking), 8 pinned FFT threads. |
| provenance | `preflight kind=test` on every task, **4 passed / 0 crossed**; `host_fingerprint()` and the full parameter set recorded in each `partial_chunk<NNN>.json`. |

---

## WHAT WAS TRIED — the verification before scaling

Four probe tasks on **chunk 10, first 2 days (2015-04-10/11, 53,155 pair-days)** — the exact
unit Stage 8 measured its production rate on, so the comparison is like for like. Three arms
plus a **control reproducing Stage 8's own configuration** (`n = 21,601`, `NW = 21.601`,
`pow2`), which is what makes the hardware factor measurable instead of assumed (clause T4:
validate the instrument, once).

### Three things the probes found before the arms were committed

**1. `preflight` refused all four, and it was right.** The arms are submitted with an explicit
`--export=<assignments>` list so the arm's NW cannot arrive out of the submitting shell — an
unset `NW` falls back to `n/1000 = 43.2`, a silent fourth arm that would look like a
successful run. The cost is that the job starts with SLURM's minimal environment and no
SLURM bin directory, so `squeue` is not on `PATH`, and `preflight.environment.squeue`
refused (rule 9: a liveness check that cannot look must not report "nothing there"). **The
fix was to give the job its `PATH`, not `WAVENET_PREFLIGHT_ALLOW=environment.squeue`** —
crossing the check would have bought a green run by disabling the thing that found the
problem.

**2. The probe memory model was wrong, and the OOM is what said so.** `stage11_launch.py`
first scaled a probe's accumulator by `max_days / chunk_days`, reasoning that a truncated
chunk touches proportionally fewer pairs. **Pair coverage saturates.** Chunk 10 holds 229
days and 43,833 pairs, and its first **two** days already touch **28,179** — 64%, not 0.9%.
The NW = 3.5 probe got 14 GB against a 19.5 GB accumulator and was OOM-killed (job 2899293,
rc = 137). A day of ~250 stations is ~31,000 pairs on its own. The launcher now sizes a
probe exactly as it sizes an arm.

**3. The probes landed on different silicon from the arms, which is why the control exists.**
BH3's `urseismo` nodes are **Xeon Gold 6126**; its `standard` nodes are **Xeon Gold 6330**.
A per-task timing measured on one does not transfer to the other, and Stage 8 already paid
for that lesson in a different currency (its stack is not bitwise reproducible across CPUs).
The control measures the factor directly rather than leaving it as a caveat.

---

## RESULTS

### R1 — the three arms cost almost the same, and all three are cheaper than Stage 8's configuration

| probe | K | windows/day | m | s/pair-day on 6126 | implied on 6330 |
|---|---|---|---|---|---|
| **NW = 3.5** | 2 | 3 | 86,436 | **0.03611** | 0.0259 |
| **NW = 11.0** | 16 | 3 | 86,436 | **0.03835** | 0.0275 |
| **NW = 40.0** | 72 | 3 | 86,436 | **0.04452** | 0.0319 |
| control = Stage 8 production | 36 | 7 | 32,768 | **0.04627** | 0.0332 ← Stage 8's measured value |

**The hardware factor is 0.04627 / 0.0332 = 1.394×**, measured, not assumed: the control
reproduces Stage 8's own number on 6330 and is 1.39× slower on 6126.

Two things follow, and both were surprises:

- **The arms span only 1.23× in cost** (0.0361 → 0.0445) although K spans **36×** (2 → 72).
  The eigen-sum over tapers is not the dominant term; the cost is the FFTs on the
  `m = 86,436` grid, which is identical for all three. **An NW sweep is nearly free in a way
  the costing did not anticipate.**
- **Every 12 h arm is cheaper than the 6 h production configuration**, including the
  80-taper one, because 12 h gives **3** windows per day against 6 h's **7**. Doubling the
  window more than pays for the larger grid.

### R2 — the corpus cost, and the correction to "5.8 h wall at 96×8"

    NW = 3.5      1,090 task-hours       NW = 11.0  1,157        NW = 40.0  1,342
    three arms    3,589 task-hours   =   28,712 core-hours at 8 threads

> [!WARNING]
> **THE "4,455 CPU-h → 5.8 h at 96×8" LINE DIVIDED BY THE PARALLELISM TWICE.** Stage 8's
> `0.0332 s/pair-day` is a **wall-clock rate for an 8-thread task**, not a core-second. The
> 8× speedup is already inside it, so dividing `4,455` by `96 × 8 = 768` counts it again.
>
> | | as written | measured |
> |---|---|---|
> | three arms | 4,455 "CPU-h" | **3,589 task-hours** (28,712 core-hours) |
> | wall | 5.8 h at 96×8 | **~56 h** at 72 tasks × 8 (24 chunks × 3 arms, all concurrent) |
>
> The *work* estimate was close. The *wall* was out by ~10×. 56 h for the whole three-arm
> sweep is still cheap for the only step that is expensive to redo — but it is 2.3 days, and
> a plan that expected an afternoon should know that.

Per chunk (Stage 7's partition is equal-pair-day, ~6.3M each): 45 h at NW = 3.5, ~48 h at
NW = 11, **56 h at NW = 40**. Walltime requested 4 d 23 h, inside `standard`'s 5-day cap.

### R3 — the emit format, confirmed on the artifact

`partial_chunk010.npz` — **19,486,456,196 bytes**, exactly the predicted
28,179 × 43,219 × complex128 accumulator — plus `partial_chunk010.json` carrying `n`, `nw`,
`m`, `bins`, `K`, `r`, `windows_per_day`, `linear_not_circular`, `wband`, the day list, the
preflight report, `host_fingerprint()` and the partial's own sha256. **0 unreadable,
0 no-partner, 0 stations refused as off-rate.**

Measured peak RSS, which the next run should size from rather than from the launcher's
formula: **35.6 GB** (NW = 40), **31.2 GB** (NW = 3.5), **21.3 GB** (control) on the 2-day
probes. Adding the full chunk's larger accumulator (+14.4 GB at the worst chunk) puts the
arms near **50 GB**, against the 58 / 69 / 115 GB requested. The NW = 40 request is ~2.3×
over — safe, and it costs node packing, not correctness.

### R4 — the shipped product is not the working stack

`stage11_pack.py` converts a merged complex128 stack into the shipped coherence:

    gamma[i,k] = coh_sum[i,k] / coh_num[i]        one-sided complex64, full passband
    195 GB per arm (working)  ->  97.7 GB per arm (shipped)

complex128 is necessary **during** accumulation — ~1,500 daily values whose phases partly
cancel — and unnecessary after, because `|gamma| ≤ 1` by construction. `--verify` re-reads
the written file and refuses to ship if the worst relative error exceeds 1e-6; for scale,
the engine's own determinism bar is 1e-8 and its cross-cluster spread 2.5e-5.

---

## DECISION

| | |
|---|---|
| arms | NW = **3.5 / 11.0 / 40.0**, all three over the **full corpus**, `n = 43,201`, Z-Z |
| grid | `composite-linear`, `m = 86,436`, **linear** not circular |
| storage | full passband 2.5–200 s; one-sided complex64 as the shipped product |
| threads | 8, pinned before numpy is imported, identical for run / merge / verify |
| cluster | BH3 `standard` throughout, so the stack is not assembled across CPU families |

---

## OPEN QUESTIONS FOR PI

1. **The single-taper arm.** Phase only, half-width set EQUAL to that arm's `W = NW/n`. Not
   built. One arm ≈ 1,100–1,350 task-hours since single taper has no NW axis. Which arm's
   `W` should it match — or one per arm?
2. **Scratch.** The three arms produce ~1.9 TB of partials plus ~0.6 TB of merged stacks
   against **9.6 TB free to the hard quota** (94,862 of 104,448 GB used; `/home` is already
   **over soft and cannot write**). The plan is to delete an arm's partials once its merged
   stack verifies. Confirm, or ship partials to atos first.
3. **Over-determination.** R25 measures the corpus at ~220× redundancy per cell at long
   period. Nothing here is gated on that — every arm runs everything — but it is the number
   that decides Stage 12's budget.
