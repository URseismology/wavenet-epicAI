# CLAUDE.md — WaveNet-EpicAI
# Claude Code reads this file automatically at the start of every session.
# Keep this file current. It is the single source of truth for all AI agents.
# Last updated: 2026-09-23

---

## What this project does

WaveNet-EpicAI generates synthetic seismic ambient noise cross-correlation
functions (CCFs) from randomized 1D Earth models using the Computer Programs
in Seismology (CPS) package. These CCFs train a PyTorch U-Net to perform
FTAN dispersion analysis.

Full project state: docs/HANDOFF.md (always check this first)

---

## Project goals & related frameworks (added 2026-09-10)

WaveNet-EpicAI is the **classical-baseline** component of a broader Empire AI research
program (project 580, "Planetary Imaging with AI") that also includes two more advanced,
physics-informed frameworks in sibling repos under the same GitHub org:

- **[AkiNet_V1](https://github.com/URseismology/AkiNet_V1)** — a Physics-Informed
  Neural Network (PINN) that inverts phase velocity *directly* from noise
  cross-correlation functions (a paper-submission version already exists).
- **[iRADNet](https://github.com/URseismology/iRADNet)** — a physics-informed,
  algorithm-unrolling network (LISTA-CP) that solves the inverse Radon transform for
  seismic migration / receiver-function imaging.

**Stated goal (PI, 2026-09-10)**: benchmark this repo's classical U-Net
dispersion-curve-extraction approach against the AkiNet/iRADNet physics-informed
framework(s), then extend that framework further. This repo's CPS-generated synthetic
dataset (ground-truth dispersion curves + FTAN images) is the natural shared benchmark
data for that comparison. More detail on the benchmark plan to follow — treat this as
directional intent, not a finalized specification, until then.

---

## Real waveform acquisition (NCF) pipeline (added 2026-09-23)

A **separate workstream** from the CPS-synthetic ML pipeline above: downloading real,
globally-distributed ambient-noise waveforms from EarthScope for cross-correlation (NCF)
analysis. Lives at `src/wavenet_pipeline/00_waveform_acquisition/`. This pipeline doesn't
feed the U-Net ML work; it's upstream real-data acquisition, and fully independent of it.

> [!WARNING]
> **Work on `main`. Corrected 2026-12-08.** This section used to say the pipeline lived on
> an "unmerged branch `add-september-ncf-pipeline` … check that branch out before touching
> this work". That branch was merged long ago: it has **0 commits that `main` does not**,
> and `main` is **126 commits ahead** of it. Following the old instruction would have meant
> working on a tree missing every Stage 5/6/7 commit. Verify with
> `git log --oneline main..add-september-ncf-pipeline` before believing either claim.

**Start here, in this order:**
1. `docs/ncf_pipeline_stages/PIPELINE_STAGES_OVERVIEW.md` — the map of all stages 0–8,
   which are actually finished, and **which per-stage doc to trust**. Several stage docs
   were last touched in September while the campaign ran three more months.
2. `docs/ncf_pipeline_stages/STAGE6_HANDOFF.md` — rolling STATE and NEXT ACTION, newest
   block first. Read it before picking anything up; write a block before putting it down.
3. `docs/ncf_pipeline_stages/CAMPAIGN_ISSUES.md` — defect history, R-1 … R-30.

> [!WARNING]
> **`docs/ncf_pipeline_stages/PROGRESS.md` is STALE — do not judge status from it.** Its
> checklist has not been updated since 2026-09-29, stops at Stage 5, still shows Stages 2–4
> as "in progress", and does not know Stage 6 or 7 exist. Use the overview above.

Key fixed decision, do not revisit without explicit PI approval: a farthest-point-sampled
global network is locked — later stages may relax pair *distance/duration* parameters,
never the station selection itself.

**THE LOCKED MANIFEST IS `metadata3/fps_stations_v2.csv`, and it holds 1,994 stations.**
Not `fps_stations.csv`, which is the raw 2,000-row FPS output and is kept only as the
historical record of what the sampling produced. Two PI-approved deletions have been made
from the selection, both of stations that are **not on Earth**:

| when | what | count |
|---|---|---|
| 2026-09-30 | XB.ELYH0 — InSight, on Mars | 2,000 → 1,999 |
| 2026-12-08 | the five Apollo ALSEP lunar stations (XA.S11/S12/S14/S15/S16) | 1,999 → **1,994** |

Farthest-point sampling ranked Apollo 14 **8th of 2,000** — a point not on this planet is
maximally far from every terrestrial station, and nothing told the sampler which body it
was sampling. `production/not_earth.py` is the single definition; import it, never write a
second list. `master.py init` now **refuses** to deploy a manifest containing an off-world
station. Amendments go through `amend_manifest_not_earth.py`, keep the superseded copy, and
record the deletion in `channel_audit_2026_09_30/manifest_v2_changes.csv`. Ranks are never
renumbered.

Two viable, real (not hypothetical) data-acquisition paths, both confirmed by direct
testing 2026-09-23 — no single path chosen yet:
- **AWS zero-egress** (`docs/containers_docker_vs_apptainer.md`-adjacent architecture,
  see `chrisScripts/AWS_Docker_Pipeline_Guide.md`) — fast, has small real $ cost (S3
  LIST/GET + EC2 + egress).
- **ROVER via plain FDSN** (`service.earthscope.org/fdsnws/dataselect/1/query`,
  zero authentication, zero AWS cost) — confirmed working via ROVER's `download`
  command (not `retrieve`/`list-retrieve`, which are broken today because the
  `fdsnws-availability` service they depend on is retired). Slower, but genuinely free.

PI's framing: "AWS is fast but expensive, ROVER is slow but zero cost." Full comparison,
real numbers, and open questions: `docs/ncf_pipeline_stages/stage_1_data_availability_cost_analysis.md`.

**mothership** (see Infrastructure below) is the machine with live AWS/EarthScope
credentials for this workstream — added 2026-09-23.

---

## Single-machine rule

ALL work originates from axon-1 (10.17.6.243, macOS, urseismoadmin).
- Other machines are accessed via SSH from axon-1 only.
- All code changes are committed from axon-1 and pushed to GitHub.
- Do NOT commit directly from terravibranium, Bluehive, or repovibranium.
- code-server runs on axon-1 at http://10.17.6.243:8080 (lab network only).
- Each team member logs into axon-1 with their own account (wavenet-senior,
  wavenet-junior) and maintains their own clone at ~/wavenet-epicAI/.
- Always `git pull` at the start of a session.
- Always `git push` when your work is complete.
- Coordinate overnight terravibranium jobs in the lab Slack before launching.

## axon-1 accounts

| Account | Role |
|---|---|
| urseismoadmin | Admin, service account, PI access |
| wavenet-senior | Senior researcher — sims, Bluehive, ML |
| wavenet-junior | Junior researcher — monitoring, docs, verification |

---

## Ground-truth files (everything else may be stale)

| File | Role |
|---|---|
| `src/wavenet_pipeline/02_simulation/wvsim_main.py` | **Production simulator — the only simulator** |
| `src/wavenet_pipeline/02_simulation/verify_main.py` | HDF5 verifier + reference schema reader |
| `src/wavenet_pipeline/01_parametrization/model_manifest.parquet` | 10,000 Earth models (master input) |
| `src/wavenet_pipeline/03_machine_learning/` | **ML pipeline (added 2026-09-04) — FTAN group-velocity U-Net.** Staged build in progress; see `docs/ml_pipeline_stages/PROGRESS.md` for status. |
| `src/wavenet_pipeline/00_waveform_acquisition/` | **NCF waveform acquisition pipeline (added 2026-09-23) — real EarthScope data, separate from the CPS-synthetic pipeline above.** Numbered `00` since it's upstream of everything else. On `main` (the `add-september-ncf-pipeline` branch is merged and 126 commits behind — do not check it out). Staged build in progress; status in `docs/ncf_pipeline_stages/PIPELINE_STAGES_OVERVIEW.md` — **not** that directory's stale `PROGRESS.md`. |
| `docs/HANDOFF.md` | Full project state, timelines, infrastructure |
| `CLAUDE.md` | This file — rules for all AI agents |

---

## Stale documents — do not use for current workflows

| Document | Problem |
|---|---|
| `README.md` | Describes old + new pipelines ambiguously |
| `docs/Master_Project_Overview.md` | Describes abandoned Instaseis/MPI architecture |
| `docs/README_WaveSimArchitecture.md` | Describes Bluehive MPI. Superseded. |
| `docs/Collaborative_Roadmap.md` | Phases 1–2 are stale. Phases 3–4 (HDF5/PyTorch) superseded by `src/wavenet_pipeline/03_machine_learning/` (2026-09-04). |
| `src/wavenet_pipeline/01_parametrization/wavenet_training_data.h5` | Legacy Instaseis HDF5 — NOT the CPS dataset |
| `src/machine_learning/U_NET_array.py` | Superseded 2026-09-04 — wrong grid (80,400)/0.5-4.5km/s, old schema reader. See `src/wavenet_pipeline/03_machine_learning/`. |
| `src/data_processing/{h5_wavenet_tools,build_ml_dataset}.py` | Superseded 2026-09-04 — old flat HDF5 schema, incompatible with the real CPS dataset layout. |
| `chrisScripts/julyncf_pipeline/ML_pipeline/` | Superseded 2026-09-04 — the prototype this design came from; kept as reference only, see its README. |

---

## Infrastructure

### Hub (axon-1 — all work starts here)
Address: 10.17.6.243
OS: macOS 15
code-server: http://10.17.6.243:8080

### terravibranium (primary CPU compute)
SSH: `ssh tolugboj@terravibranium.earth.rochester.edu`
Hardware: 48-core Intel Xeon Gold 6136, 251 GB RAM, RHEL 7
Conda env: `/home/tolugboj/miniconda/envs/wavenet/bin/python3`
CPS bins: `/home/tolugboj/PROGRAMS.330/bin/`
Primary output: `/RAID6/wavenet_output/`
**Run intensive jobs overnight only. Always check `uptime` first.**

### terravibranium-gpu (ML training)
SSH: `ssh terravibranium-gpu`
Hardware: RTX 3090, 24 GB VRAM

### Bluehive3 (HPC — PRODUCTION target as of 2026-09-29)
SSH: `ssh bluehive3` (alias on axon-1) | `bluehive3.circ.rochester.edu` | User: `tolugboj`
Account: `tolugboj_lab`. **Duo 2FA fires on EVERY connection** — a human opens one master
connection interactively and everything else reuses it (`ssh -fN bluehive3`, check with
`ssh -O check bluehive3`, close with `ssh -O exit bluehive3`).

**Use BH3 for production/long compute.** The NCF campaign was migrated here 2026-09-29.
Same CPU silicon as the old cluster (Xeon Gold 6126 both), but the newer stack (RHEL9,
SLURM 24.05 vs 16.05.9) measured **2-3x faster on identical floating-point work**, and
delivered far better scheduling throughput in practice (260+ concurrent tasks vs ~46).
`/scratch/tolugboj_lab` is SHARED with the old cluster, so no data migration is needed and
the same conda env runs unchanged.

Partitions (walltime caps): `urseismo` 15d (our 5 dedicated nodes, `bhd[0044,0046-0047,
0053-0054]` — physically DIFFERENT machines from old BH's urseismo nodes), `standard` 5d,
`preempt` 2d, `interactive` 12h, and **`debug` 1h — added 2026-10-14** (sysadmin): ONE node,
**56 CPUs, 493 GB**, confirmed idle. Earlier copies of this file said BH3 had no `debug`
partition and gave that as the reason legacy BH stayed in rotation — that reason is gone,
though the capacity argument below still stands.
`--qos` must match `-p` by name (`-p standard --qos standard`).

> [!TIP]
> `debug` is the right home for the isolated single-change tests the testing policy
> requires. Not for production — the cap makes it useless for anything real.
>
> **ISOLATION RELEASED 2026-12-08. BH3's `debug` is usable again; prefer it.**
> The 2026-12-07 instruction to use LEGACY BlueHive's `debug` was an isolation state with
> a named release condition (clause T2), and **the condition fired**: `sinfo -p debug`
> reports `bhd0090 idle up 0/56/0/56` with no drain reason, checked twice before use.
> Two Stage 7 jobs (2694687 the FastMSPEC hoist test, 2697155 the partition sweep) ran
> there and COMPLETED. This is the clause working as designed — not an override of the PI,
> who named the condition.
>
> | | |
> |---|---|
> | **check first, always** | `ssh bluehive3 'sinfo -p debug -o "%N %t"'`. One node is not a partition, it is a single point of failure, and `bhd0090` was `down*` for a day. If it is `down*`/`drain*` again, fall back to legacy BH — which has **12** debug nodes — and log it as an isolation with this same release condition. |
> | **why BH3 when healthy** | 56 CPU / 493 GB against legacy's 24 CPU / 63 GB. |
>
> **The memory trade is what bites on the fallback.** A `--mem` above ~60 G on legacy BH's
> debug nodes is rejected AT SUBMIT TIME with "Memory specification can not be satisfied /
> Requested node configuration is not available" — which reads like a queue problem and is
> a sizing one. Size to 63 GB there, or say explicitly why it has to be BH3.
>
> `/scratch/tolugboj_lab` is shared and the conda env runs unchanged, so moving a test
> between the two clusters is a partition line, nothing more.

> [!IMPORTANT]
> BH3's login-node banner **forbids running AI coding assistants on it**. Get an allocation
> first (`smux -c 4 --mem=8G -t 08:00:00 -J <name>`, or `salloc`), then work from the
> allocated node. Submitting jobs (`sbatch`/`squeue`) from the login node is fine.
> BH3 is also still flagged "in development, not production" — keep old BH as fallback for
> anything deadline-critical.

### Bluehive (legacy HPC — keep for TESTS and short jobs, not production)
SSH: `ssh bluehive` (alias on axon-1) | `bluehive.circ.rochester.edu` (2FA — ControlMaster)
Partition: `urseismo`, Account: `tolugboj_lab`

**Deliberately kept in rotation, not retired** (PI, 2026-09-29): it is still real, available
compute, and it still has MORE short-job capacity than BH3 — 91 `standard`, 21
`interactive`, and 12 `debug` nodes, versus BH3's 20 / 1 / **1** (BH3 gained a single
56-CPU `debug` node on 2026-10-14; it had none before). Use it for tests, debugging, and
short jobs; use BH3 for long production runs. Do not leave it idle.

**It was the DEFAULT for `debug` from 2026-12-07; that isolation was RELEASED 2026-12-08**
when `bhd0090` came back `idle` — the release condition the PI named. See the TIP under
Bluehive3 for the current rule, which is: check `sinfo -p debug` first and prefer BH3 while
it is healthy, fall back here when it is not. This remains the FALLBACK, and it is the
better one — 12 debug nodes against BH3's one. Legacy BH debug nodes are 24 CPU / 63 GB
each; keep `--mem` at or under 63 G or the job is refused at submit time.

> [!NOTE]
> On axon-2 (the global-tomography machine) `bluehive` is deliberately ALIASED to
> bluehive3, so that project cannot reach the legacy cluster by muscle memory. On axon-1
> the two names remain distinct because this project uses both, for the split above.

### repovibranium (NAS backup — do not compute here)
SSH: `ssh administrator@repovibranium.earth.rochester.edu`
Key: `~/.ssh/id_rsa_nas`
CPS HDF5 backup: `/volume1/ADAMA-Shared/traindatawavenet/`
Note: The 11 GB CPS HDF5 dataset is NOT in any auto-sync path.
It lives only in `/volume1/ADAMA-Shared/traindatawavenet/` on repovibranium
and must be manually rsync'd after each run (see HANDOFF.md §5.5).

### atos (added 2026-10-08 — NAS, PRIMARY archive target for packaged NCF data)
SSH: `ssh atos` (alias in ~/.ssh/config on axon-1) | Address: 10.17.7.230 | User: `urseismoadmin`
Hardware: Synology DS1525+ (hostname `dro-mittal`), Linux 5.10. `rsync`, `tar`, `python3`,
`sha256sum` all present. Passwordless key access, write + delete verified 2026-10-08.

**Use `/volume1` — 42 TB total, 516 GB used, ~42 TB free.** This is the emptiest storage the
group has and the chosen destination for the consolidated packaged-data archive (~1.7 TB).

> [!WARNING]
> The four USB shares (`/volumeUSB{1,2,4,5}/usbshare`, 13 TB each) are at **97–100% full**.
> They are not ours to fill. Everything for this project goes under `/volume1`.

**Reachable from BlueHive3 compute nodes**, not just the login node — verified 2026-10-08 by
TCP check from an allocated node (`bhd0099`). A direct BH3 → atos transfer needs no relay,
unlike the raw-SEED move that went BH3 → terravibranium.

**An archive already exists here**: `/volume1/NetBackup/wavenet_archive/packaged_h5_ncf/`
(1,013 shards, 451 GB, 2026-09-30) plus `wavenet_ncf_v2test/` (474 MB). It is a snapshot of
the then-current union of verified shards and is now **8 days stale** — it predates STEP 4's
293 rebuilt stations (+225,144 days), v2's growth to 1,513 shards, R-1, and the entire
terravibranium/SAmer set. Do not treat it as current.

> [!IMPORTANT]
> Its `README.md` states that per-file campaign provenance lives in a `MANIFEST.md` "in this
> directory". **That file does not exist and never did** (verified by `find`, 2026-10-08). So
> the archive currently records WHICH shards it holds but not WHICH CAMPAIGN produced each —
> exactly the gap the consolidation work's master index is meant to close. Verify the
> artifact, not the label (`docs/PIPELINE_PRINCIPLES.md` §7).

### cerebrum (added 2026-09-04 — role not yet defined)
SSH: `ssh cerebrum` (alias in ~/.ssh/config on axon-1)
Address: 10.17.6.17
User: tolulopeolugboji
OS: macOS
Passwordless SSH key access confirmed working from axon-1.

### axon-2 (added 2026-09-29 — PI's second Mac, mirrors axon-1 for a separate sub-project)
SSH: `ssh axon-2` (alias in ~/.ssh/config on axon-1)
Address: 10.17.6.91 | User: `tolulopeolugboji` | Hostname: `Tolulopes-iMac-2.local` | OS: macOS 26.6.2
Passwordless SSH key access confirmed working from axon-1 (2026-09-29) — axon-1's key was
added to axon-2's `authorized_keys` via a relay through `cerebrum`, which already had
passwordless access; the SSH config's `ProxyJump cerebrum` only relays the network path,
axon-1's own key still had to be separately authorized for the final hop.
**Deliberately isolated from this project**: mirrors axon-1's code-server + Claude Code
environment (Homebrew + launchd, same as axon-1 — not Docker/systemd) for a separate
sub-project (global tomography, different code libraries), with no agent-to-agent contact
between axon-1 and axon-2 sessions by design — see `~/global-tomography/CLAUDE.md` on
axon-2 for that project's own rules; nothing about that project belongs in this file.

### mothership (added 2026-09-23 — AWS/EarthScope credentials host for the NCF pipeline)
SSH: `ssh mothership` (alias in ~/.ssh/config on axon-1)
Address: 10.17.7.237 | User: `olugboji` | OS: macOS (Darwin 24.6.0, x86_64)
Passwordless SSH key access confirmed working from axon-1 (`ssh-copy-id`, 2026-09-23).
**Login shell is tcsh, not bash/zsh** — inline `2>&1`/pipe redirects in a single SSH
command string break with cryptic tcsh errors ("Ambiguous output redirect", "Unmatched
'"'"). Always write a small script file and `scp` + `ssh mothership bash /path/to/script.sh`
instead of complex inline command strings.
Has a **live, verified** AWS IAM identity (`atos-orchestrator`, confirmed via
`boto3 sts get_caller_identity`) and EarthScope login (confirmed via `es user
get-profile`, EarthScope CLI at `~/Library/Python/3.9/bin/es` — not on `$PATH` by
default) — this is the credential host for `docs/ncf_pipeline_stages/` work. No Docker
installed. Two separate Python 3 installs exist (`/usr/bin/python3` — has
boto3/pandas/pyarrow/earthscope_sdk, use this one; `~/anaconda3/bin/python3` — older,
missing boto3). **Never inspect EarthScope/AWS token file contents directly, even
redacted** — Claude Code's own credential-materialization safety classifier blocks this;
use the credential's own safe identity-check command instead (`es user get-profile`,
`boto3 sts.get_caller_identity()`), never `get-aws-credentials` or reading
`~/.earthscope/`/`~/.aws/` files.

### Empire AI (added 2026-09-04, target GPU hardware for ML training)
SSH: `ssh empireai` (alias in ~/.ssh/config; matches `empireai`, `alpha1.empireai.edu`,
`alpha.empire-ai.org`, `alpha1.empire-ai.org` — all resolve to the same host, 67.99.173.2)
Canonical hostname: `alpha1.empireai.edu` | User: `tolugboji`
Project account: **`ro_tolugboji_planetary`** (project 580, "Planetary Imaging with AI")
— required for job submission. **Awarded 3,000 SUs on Beta** (1-year allocation, exact
dates TBD), no limit currently enforced on Alpha or during the Beta pilot. Full award
letter + Coldfront record (SU formula confirmed, project users, description mentioning
"Aki-NET"/"iRAD-NET" — relationship to this repo's pipeline not yet clarified):
`docs/empireai_allocation_award.md`.
**Requires password + 2FA (authenticator code) — cannot be automated.** Access from Claude
Code works via SSH `ControlMaster`/`ControlPersist`: a human logs in once interactively
(`ssh empireai`), which becomes the master connection; Claude Code then reuses that socket
directly with no further prompts for up to 12h of inactivity. `ControlPath` is scoped to
each axon-1 user's own home directory, so **each team account needs its own config entry
and its own manual login** — see `docs/memos/2026-09-04-empireai-persistent-access.md`.
Occasionally refuses the TCP connection on first attempt (load balancer flakiness observed
2026-09-04, not a lockout) — retry once before assuming it's actually down. Support:
support@empireai.edu | https://empireai.freshdesk.com/support/home

**Status/maintenance page**: https://rootly.com/teams/empireai/status-pages/public-system-status-page/public
— check here before assuming a connection problem is on our end (blocks automated
fetching, open in a browser). **Documentation source of truth**: everything under
https://empireai.freshdesk.com/support/solutions — organized into How-tos, New User
Information, FAQs, Troubleshooting (login issues), and Tutorials (the NVIDIA workshop
series we pulled from, 2026-09-10). Our own FAQ/tutorial docs are curated excerpts, not
a replacement — check the source directly for anything not already covered here.

**Two clusters — do not confuse them:**
- **Alpha** (what we connect to via `ssh empireai`) — **224 GPUs across 28 nodes**:
  H100 80GB on `alphagpu01`-`18` (8/node, some sliced into MIG for the 2026-09-10
  workshop — `alphagpu11`/`16` show as `gpu:1g.10gb:56` rather than 8 full GPUs while
  that reservation is active), H200 141GB on `alphagpu19`-`24` (8/node), **and NVIDIA
  RTX PRO 6000 Blackwell on `alphagpu51`-`54` (8/node = 32 total), single-GPU jobs
  only** — confirmed both by the 2026-09-10 workshop Q&A live and independently by
  `sinfo -N -o "%N %G"` directly on Alpha (`gres/gpu:rtx_pro_6000_blackwell:8` — this
  is the newer Blackwell generation, not the older Ampere RTX A6000 a workshop slide's
  shorthand briefly confused people about). The earlier "unconfirmed, might be a
  contradiction" flag on this is now resolved — it's a real, distinct, quantified node
  group. Separate `cpu` (x86_64) and `grace` (**ARM64/aarch64** — needs its own
  environment, doesn't share binaries/venvs with Alpha/cpu) partitions also exist.
  **Starting 2026-09-18, institutional partitions retire** — all Alpha job submissions must
  pair `--account ro_tolugboji_planetary` with an explicit `--qos` (see tiers below), not
  just the account flag alone. Confirmed live in Alpha's own login banner (partition
  retirement notice) and in Empire AI's "current vs future pattern" docs.

  **QoS tiers** (pick deliberately — `test`/`long` are half-price, `priority` is 2x):
  | QoS | Best for | Wall time | GPU limit | SU factor |
  |---|---|---|---|---|
  | `test` | Quick validation | 2h | 8 GPUs | 0.5x |
  | `interactive` | Live GPU debugging | 2h | 4 GPUs | 1.0x |
  | `standard` | Default production | 48h | 32 GPUs | 1.0x |
  | `long` | Longer cost-sensitive runs | 7 days | 32 GPUs | 0.5x |
  | `priority` | Deadline-driven urgent | 24h | 64 GPUs | 2.0x |
  | `burst` | System overflow | 7 days | 32 GPUs | free |

**SU formula, confirmed via Coldfront** (billing starts 2026-10-01, see below):
  `SU = Hrs x SU/hr(cluster base rate) x QoS multiplier`. Base rate: Alpha 1, Beta 2,
  Grace 0.5 (per node-hr per Coldfront's caption; workshop Q&A said "per GPU-hour" —
  likely equivalent since Coldfront's `Hrs` column already appears to be GPU-hours, not
  directly verified with a multi-GPU job yet). QoS multiplier matches the table above
  exactly (priority 2x, standard/interactive 1x, test/long 0.5x, burst free). SU
  balance/award isn't visible via Slurm CLI (`sacctmgr` shows no cap) — check Coldfront
  directly; see `docs/empireai_allocation_award.md`.
  **Containers on Alpha use Apptainer** (`.sif` images, `module load apptainer/1.1.9`,
  `apptainer exec --nv`), a completely different mechanism from Beta's Pyxis/Enroot —
  don't assume one cluster's container recipe works on the other. **Confirmed
  2026-09-10 by direct testing**: (1) `apptainer pull`/`apptainer build` work on the
  login node for small images, but `apptainer exec`/`run` does NOT — it needs an actual
  allocated compute node (login node lacks `squashfuse`, fails FATAL there, not just an
  INFO line as the workshop docs implied); (2) **large images (multi-GB) can get
  OOM-killed pulling/building on the login node too** — a 7.4GB pull from our own
  registry died after an hour (`signal: killed`, no memory-related error, easy to
  mistake for a hang); fix is `srun ... --mem=32G bash -c "apptainer pull ..."`, same
  as running — completed in ~3 min once given a real compute-node allocation; (3)
  building your own container from a `.def` file (`apptainer build --fakeroot`) works
  cleanly, no Docker/registry round-trip needed — a real alternative to our self-hosted
  registry for Alpha-only work; (4) our own registry's `spec2vec` image successfully
  pulls via Apptainer with no `MANIFEST_UNKNOWN` (unlike Beta's Pyxis) and is confirmed
  the real [SPEC2VEC](https://github.com/URseismology/SPEC2VEC) research package —
  `/app` is a genuine git clone matching that repo's structure (possibly ahead of the
  public GitHub state), with dependencies in a dedicated `spec2vec_env` conda
  environment, not the base one. (An earlier check here — `pip list` against the base
  env — wrongly concluded this was a mislabeled placeholder; corrected once the actual
  env was checked.)
  Full FAQ/tutorial: `docs/empireai_alpha_slurm_faq.md`, `docs/empireai_alpha_slurm_tutorial.md`.
  **Confused about Docker vs Apptainer vs registries and where each fits?** See
  `docs/containers_docker_vs_apptainer.md` — ties together our self-hosted registry
  (`urseismogate.earth.rochester.edu`, see the lab wiki's
  `DeployRsrch2PrivateDockerRegistry.md`), Alpha's Apptainer, and Beta's Pyxis/Enroot
  into one picture.
- **Beta** — separate, newer cluster: NVIDIA GB200 NVL72 SuperPOD (Blackwell B200 GPUs,
  4-rack unified NVLink fabric). **Minimum 4 GPUs per job** — not for single-GPU work.
  SSH: `ssh empireai-beta` (canonical hostname `beta.empireai.edu`), same ControlMaster
  pattern as Alpha, same `ro_tolugboji_planetary` project account. Connection confirmed
  2026-09-04. Nodes are DGX-class, `Gres=gpu:b200:4` each — one node = the 4-GPU minimum.

**Job submission — plain Slurm works on both; Beta expects containers going forward.** A
normal `sbatch`/`srun` script with `#SBATCH -A ro_tolugboji_planetary` runs fine on both
clusters (proven directly). But Empire AI's own KB says Beta's nodes have "minimal software
installation" and "all workloads should run within containers" via Pyxis/Enroot — confirms
what sysadmin said informally: Beta is moving away from admin-installed software toward
containers-first. No equivalent language for Alpha. Container mechanism is **Pyxis, not
Docker** — no daemon, just a `--container-image=<registry>/<image>:<tag>` flag on
`srun`/`sbatch`; enroot pulls (any Docker-registry-v2 host, NGC/Docker Hub/private all work
the same way), converts to squashfs, runs ephemeral per-job. Private registry auth via
`~/.config/enroot/.credentials`. Gotcha: a job with no `--qos` can sit `PD (Priority)` with no
ETA — pass `--qos=test` for a quick sanity check instead.

**Self-hosted registry (`urseismogate.earth.rochester.edu`) — confirmed reachable 2026-09-04**
from an actual allocated Beta compute node (DNS + TCP 443 + general internet egress all
succeeded) — unlike Bluehive/terravibranium, **Beta compute nodes have full outbound
internet**, no login-node-relay workaround needed. Note repo path is `spec2vec`, not
`registry/spec2vec` — "registry" is the service name, not a URL path segment.
**Pyxis pull of `spec2vec:latest` failed with `MANIFEST_UNKNOWN` (OCI index)** — the image was
pushed via `docker buildx build --push` with default provenance/SBOM attestations, producing
an OCI multi-platform index enroot can't negotiate. Not an Empire AI or network issue — fix is
re-pushing with `--provenance=false --sbom=false`. Full diagnosis: `docs/HANDOFF.md` §4.4.

Billing (SU charging) for both clusters deferred to **2026-10-01**. Any publication using
these resources must include: *"We gratefully acknowledge use of the research computing
resources of the Empire AI Consortium, Inc, with support from Empire State Development of
the State of New York, the Simons Foundation, and the Secunda Family Foundation."*

### GitHub
Repo: `https://github.com/URseismology/wavenet-epicAI`
Branch: `main`
Push: `GIT_SSH_COMMAND="ssh -i ~/.ssh/id_ed25519" git push`

---

## Principles — SESSION PRECONDITION (restructured 2026-12-05)

Three documents, and **all three must be reachable from every session.** Only this block is
loaded every time; the other two are one link away and read on demand. Loading all three by
default would rebuild the bloat the 2026-12-05 restructure removed.

| | | read when |
|---|---|---|
| `docs/PRINCIPLES.md` | the four principles + resolution clauses T1–T5 | **before any pipeline change or review** |
| `docs/PIPELINE_PRINCIPLES.md` | the detailed rules 1–18, grouped under the four, numbers permanent | when a rule is cited, or before a stage change |
| `docs/PRINCIPLES_ASSESSMENT.md` | why four not eighteen, which rules contradict, and whether any of it has helped | when deciding whether to add or cross a rule |

**A. Judge the artifact, never a proxy for it.** Exit codes, status flags, empty results and
checkers can all be satisfied without the work having happened. (rules 1, 2, 7, 8, 14, 17, 19)

**B. A change exists only where something forces it to run** — at every call site, in the
real environment. (rules 3, 4, 9, 10, 12)

**C. Preserve what you cannot reconstruct** — the data, and the evidence that explains it.
(rules 5, 6, 11, 15, 16)

**D. Bound the work, and make every loop terminate.** (rules 13, 18)

**When two rules pull apart, these decide it** — full text and the incident behind each in
`docs/PRINCIPLES.md`:

- **T1 Granularity** — fail the *smallest* unit that isolates the defect: the day, not the
  channel; the channel, not the station; the station, not the campaign.
- **T2 Deployment** — isolation is staging with an expiry. A verified-but-undeployed fix is
  an OPEN DEFECT; log it with the condition that will release it.
- **T3 Retention** — keep raw until the product is verified *and* a second copy exists;
  purge only what the registry shows held in ≥2 places.
- **T4 Trust** — validate a checker once per checker, not once per reading.
- **T5 Policy consistency** — a decision binds every layer that can enforce it; recording it
  in one module's docstring is not adopting it.

**Rules are append-only and numbers are permanent.** ~106 places cite them by number. New
rules take the next free number; none is ever reused or renumbered. A rule may be *crossed*
when a principle or a T-clause says so, provided the crossing is recorded. A principle may
not be crossed silently.

**And the thing this document cannot do for you:** every rule that has held was compiled into
tooling; every rule that was violated lived only in prose — including the testing policy,
broken on 2026-12-05 by the session that had quoted it hours earlier. When a rule matters,
make something fail without it rather than restating it.

## Data-provider limits (added 2026-10-06) — read before changing download concurrency

EarthScope publishes **no more than 5 concurrent connections** and **10 connections per
second**, enforced by the network equipment denying connections via TCP RESET
(https://ds.iris.edu/ds/nodes/dmc/services/usage/).

**The trap:** obspy's `MassDownloader` opens **`threads_per_client=3`** by default, so the
provider sees `array concurrency x 3`. An array at `%23` is **69 connections**, fourteen times
over the limit. On 2026-10-06 that produced 20x HTTP 503 and 19x 429 on a single station and a
download that delivered 0.70x of what we already held -- very nearly misread as "truncated
days are not recoverable", which would have written off ~1.3M station-days.

Set `WAVENET_DOWNLOAD_THREADS=1` and cap the array at **5**. Full limits, the measured
evidence, how to recognise throttling in the data, and a note on not splitting across
BlueHive/BlueHive3 to evade the cap: `docs/ncf_pipeline_stages/PROVIDER_LIMITS.md`.

---

## Rules — read before every task

### Never do these
1. Do not suggest or use Instaseis, MPI, `.sac` files, or any old-pipeline approach.
2. Do not use `h5_wavenet_tools.py` to read new CPS HDF5 output. Use `verify_main.py` schema only.
3. Do not run intensive jobs on terravibranium during daytime hours.
4. Do not commit from terravibranium, Bluehive, or repovibranium.
   All commits originate from axon-1 (10.17.6.243) only.
5. Do not delete or move files in `/RAID6/wavenet_output/` or `repovibranium:/volume1/ADAMA-Shared/traindatawavenet/` without PI approval.

### Always do these
1. Check terravibranium load before any compute task: `ssh tolugboj@terravibranium.earth.rochester.edu "uptime"`
2. `rsync wvsim_main.py` to terravibranium before every new run (HANDOFF.md §5.1).
3. Run a 2-model sanity check (`--limit 2 --cores 4`) before any overnight job.
4. Back up completed HDF5 files to repovibranium after each run (HANDOFF.md §5.5).
5. Update `docs/HANDOFF.md` after any significant milestone and commit to GitHub.

### Escalate to PI before proceeding
- Any change to physics logic in `wvsim_main.py` (model headers, CPS call order, LUT resolution, halfspace layer, NPT formula)
- Choosing `sep_km` values outside the verified 50–480 km safe range
- Submitting Bluehive array jobs for the first time
- ML architecture decisions (U-Net depth, loss function, training regime)
- Anything that modifies or deletes primary HDF5 datasets

---

## Current dataset status

| File | sep_km | Models | Location | Backed up |
|---|---|---|---|---|
| `wavenetv2_dataset_10k_full.h5` | 127.0 km | 10,000 ✅ | `/RAID6/wavenet_output/` | repovibranium ✅ |
| `wavenetv2_dataset_10k_sep100km.h5` | 100.0 km | 10,000 ✅ | `/RAID6/wavenet_output/` | repovibranium ✅ |

**Next runs needed:** Other sep_km values across 50–297.5 km range (see HANDOFF.md §5)

---

## Next priorities (in order)

1. Additional terravibranium overnight runs at other `sep_km` values
2. Fix CPS_BIN detection in `wvsim_main.py` for Bluehive (HANDOFF.md §6.4) —
   `submit_wvsim_bluehive.sh` itself already exists (`src/simulation_runner/`), this is
   the remaining blocker before it can actually be submitted
3. Verify `pycwt` available on Bluehive (interactive session test)
4. Continue staged ML pipeline build (`src/wavenet_pipeline/03_machine_learning/`) —
   Stage A & B verified locally 2026-09-04; next: terravibranium-gpu tier, then Alpha,
   then Beta. See `docs/ml_pipeline_stages/PROGRESS.md`.

---

## Known non-fatal warning (do not fix)

`RuntimeWarning: divide by zero` at line 369 of the simulator in the velocity
calculation `velocity_kms = np.where(travel_times > 0, sep_km / travel_times, 0.0)`.
This is safely handled by `np.where` and does not affect output. Do not touch this line.
