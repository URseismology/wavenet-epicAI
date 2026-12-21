# Stage 12 — the dispersion products, computed FROM the stored coherence

**Stage 12A (build and validate AkiEstimate) — DONE 2026-12-21.** The rest of Stage 12 is
not started.

The architectural point that reorganises everything downstream: **coherence is the product,
and every dispersion method is a post-process on it.** AkiEstimate, FTAN and seislib all
re-read the same stored `gamma(f)`. None is in the expensive path, so methods can be added
or revised later without recorrelating anything.

    coherence  gamma(f)   FastMSPEC, full band      + single-taper arm for the method claim
    phase      c(T)       AkiEstimate  PRIMARY      + seislib, REFERENCE ONLY
    group      U(T)       FTAN         PRIMARY      + AkiEstimate, a second independent one
    flags                 illumination class per period band (R25) -- a COLUMN, never a filter

---

## 12A — HYPOTHESIS

AkiEstimate (Hawkins & Sambridge 2019) is the identified phase route, reached by two
independent arguments: seislib's picker converges on **4.3%** of the corpus (R22), and R23
showed that no step-based branch criterion is measurable at range. A continuous Bessel fit
never chooses a branch, so `trackable_period_min` does not bind it. It is also **the longest
lead and the largest unknown cost in the project**, so it should be found out about while
Stage 11 burns.

## 12A — SETUP

Build on **legacy BlueHive**, which has the module set `README.bluehive` names —
`gcc/9.1.0 python/2.7.12 fftw3/3.3.7/b1 gsl/2.5/b1`, all four present. BH3 (RHEL9) has
gsl/2.8, fftw3/3.3.10 and no Python 2.7, and `InitialPhase`'s first step is a Python **2**
script. `/scratch` is shared, so porting later costs nothing.

Built in **our own tree** — `/scratch/tolugboj_lab/wavenet_ncf/run/stage12a/AkiEstimate` —
not in `Prj5_HarnomicRFTraces`, which is another project's directory and whose binaries are
the known-good we are checking ourselves against. Every `.o` and ELF binary that came across
in the copy was **deleted before building**, so the build could not quietly succeed by
reusing theirs.

### The known-good, and why there was almost none to choose from

`tutorial/Results/` holds 539 final models at `ResultOf03_03` and 4 at `ResultOf03_02`.
Intersecting them with the inputs that still exist
(`Extra_from_noise/CCF_auto/text_output/`) leaves **three pairs in total**: 536 of the 539
finals have **no surviving input** and cannot be reproduced at all.

Chosen: **`GE-SFS_GE-KMBO`**, 6,128 km, Spain ↔ Kenya. Both stations are global GE
broadbands rather than Africa-regional, so the same pair is a candidate in *our* corpus and
this validation is reusable later as a direct engine-vs-engine comparison.

### The input contract, read off the file rather than from the docs

    line 1   lon1 lat1 lon2 lat2 dist_km        -6.20550 36.46560 37.25230 -1.12680 6128.26059
    line 2   dt n ? ? nfreq                      1.00000 1055 1.00000 2.00000 7200
    rows     f  Re  Im  Re  Im                   7,200 rows, 6.944e-5 Hz spacing, to 0.5 Hz

Note the first line is **lon, lat** — not lat, lon as the overview's summary has it. That is
one transposition away from a silently wrong great-circle distance. Our engine emits a
one-sided grid at `df = 1/86,436` Hz to 0.5 Hz, so the adapter is a resample onto their
7,200-point grid: tens of lines, and the conversion is a post-process on stored coherence,
never a re-correlation.

## 12A — WHAT WAS TRIED

### The build does not build, and the binaries on disk prove nothing

`InitialPhase/optimizer/optimizelove.cpp:71` and `optimizerayleigh.cpp:72` each carry a
stray **Python** line at file scope — `print("Optimize Love")`, no semicolon, outside any
function. They do not compile. The source is **byte-identical** to the copy in
`Prj5_HarnomicRFTraces`, which means the `optimize{love,rayleigh,joint}` binaries sitting
beside it there **cannot be rebuilt from it** — they predate the edit.

> **A binary on disk is not evidence that its source builds.** Principle A, from the
> direction nobody checks. The first build script also reported `[ok]` for that
> subdirectory, because its `make` was piped into `tail` and a pipeline carries `tail`'s
> status; the *binary existence check* is what caught it. Both are now fixed — one stray
> line commented out in our tree, and `$?` read from `make` itself.

### "Rayleigh" in `runCode0{1,2,3}_Ray/` means JOINT Love+Rayleigh

Those drivers call `optimizejoint` with **both** `-i` (Love) and `-I` (Rayleigh). They are a
joint inversion that writes into `_Ray` directories. **This project cannot feed them**: we
have Z-Z only, and Love is gated on the orientation audit. So the validation reproduces the
joint path, because that is what produced the known-good, and then runs the **Rayleigh-only**
binary on the same inputs, because Rayleigh-only is what we will actually use.

## 12A — RESULTS

### R1 — the build is validated end to end, to machine precision

| step | what it is | our build vs the copy on disk |
|---|---|---|
| 1 | initial target phase (`estimate_joint_phase_amplitude.py`, python2) | **BYTEWISE IDENTICAL**, both `.rayleigh` and `.love` |
| 2 | fit initial target phase (`InitialPhase/optimizer/optimizejoint`) | **relative L2 = 0.000e+00** |
| 3 | fit Bessel, joint (`Phase/optimizer/optimizejoint`) | **relative L2 = 4.09e-14**, worst element 3.9e-13 |

All seven binaries build, load and print usage: `mkreference{rayleigh,love}`,
`InitialPhase/optimizer/optimize{rayleigh,love,joint}`,
`Phase/optimizer/optimize{rayleigh,joint}`.

### R2 — step 2 first came out 7.2% off, and the driver scripts are why

The `_Ray` driver's flags (`-R 1e3 -V 1e3 -S 1 -N 30 -T 15`) give **relL2 = 7.19e-02**
against the known-good. Six variants were run rather than argued about:

| variant | Rayleigh input | N | damping | relL2 |
|---|---|---|---|---|
| A | `RayleighResponse_R` | 30 | `_Ray` | 7.19e-02 |
| B | `RayleighResponse` | 30 | `_Ray` | 7.19e-02 |
| C | `RayleighResponse` | 60 | `_Ray` | 7.59e-02 |
| D | `RayleighResponse_R` | 60 | `_Ray` | 7.59e-02 |
| **E** | **`RayleighResponse`** | **60** | **`-R 0.5e3 -V 0.5e3 -S 0.05 -T 20`** | **0.000e+00** |
| **F** | **`RayleighResponse_R`** | **60** | same | **0.000e+00** |

Two findings. **The Rayleigh input directory makes no difference whatsoever** — A = B and
D = C and E = F, exactly. And `Results/ResultOf02_02/` was produced with the **`_03`
driver's damping set at `FMAX = 0.2`**, not with the `_Ray` driver that nominally owns the
`_02` suffix — the `_Ray` scripts write to `ResultOf02_Ray/ResultOf02_02/`, a tree that no
longer exists. **The driver scripts and the artifacts on disk are not a matching pair**, and
anyone who reads the scripts as documentation of how the results were made will be 7% wrong
and will not know it.

### R3 — Rayleigh-only lands within 0.08% of the joint inversion

`Phase/optimizer/optimizerayleigh` on the same inputs, against the **joint** known-good
final model: **relL2 = 8.09e-04**, worst element **0.38%**. Dropping Love changes this
pair's final model by less than a tenth of a percent.

> That is one pair, started from a joint-derived initial model, and it is not a licence to
> skip the orientation audit. It is evidence that the Rayleigh-only route — the only one
> this project can take today — is not obviously degraded, which is what Stage 12A needed to
> know.

### R4 — AkiEstimate is ~19× cheaper per pair than the figure the budget was built on

Measured on this pair, `/usr/bin/time`:

    step 1  initial target phase        32 s
    step 2  fit initial target phase    91 s
    step 3  fit Bessel (joint)          65 s
    step 3R fit Bessel (Rayleigh only)  ~60 s
    ------------------------------------------
    all three stages                   ~3.2 min

> [!WARNING]
> **THE ~282,000 CPU-h FIGURE RESTS ON "20 min per pair per stage", AND THIS PAIR TOOK 3.2
> MINUTES FOR ALL THREE.** At the measured rate the ungated corpus is **~15,000 CPU-h**, not
> 282,000 — about **4×** the correlation programme rather than 24×.
>
> **n = 1.** This pair exited step 3 at iteration 10 of 30 on a prior violation; a pair that
> runs all 30 would be ~3× longer, and a pair that fails to converge longer still. The
> number to act on is a distribution over a few hundred pairs, not this one. But the gap is
> an order of magnitude, and it changes a planning decision — *whether to gate AkiEstimate
> at all* — so it must not sit unmeasured behind an inherited constant.

## 12A — DECISION

AkiEstimate builds on legacy BlueHive and reproduces a known-good ADAMA pair to machine
precision. **It is no longer the project's longest-lead risk.** The Rayleigh-only binary is
the route; the input contract is fixed and belongs in Stage 10's API.

## 12A — OPEN QUESTIONS FOR PI

1. **The per-pair reference model.** ADAMA used per-pair Litho1.0 (`litho1p0_ctrmdl/`,
   154,047 files, built for *its* station pairs). Ours do not exist. GDM52 gives integrated
   dispersion, not the 1-D model AkiEstimate inverts, so this is an open input, not a
   lookup.
2. **The cost, properly.** A few hundred pairs across the distance range, timed, before any
   budget is quoted. ADAMA is Africa-regional against our 9,509 km median, and R22/R23 say
   long is exactly where phase is hard — a pair that does not converge is the expensive case,
   and we have measured only one that converged early.
3. **Job granularity.** 282k individual `sbatch` calls would not survive the scheduler. This
   needs arrays, like everything else here.
4. **The build depends on a personal home directory.** `Phase/optimizer/Makefile` links
   `-L/home/tolugboj/local/lib -lfftw3` and `/home` is **over its soft quota and cannot
   write files**. Reading still works, so the build is fine today. It should move to the
   module's fftw3 before anyone depends on it.
