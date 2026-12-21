# WaveNet-EpicAI — NCF acquisition pipeline, stage-by-stage progress report

**`WaveNet_NCF_Progress_Report.pdf` is the deliverable.** 19 pages, Stages 0–12.
Built 2026-12-21.

## What this is, and what it is NOT

This folder belongs to **`URseismology/wavenet-epicAI`** — the real-waveform
ambient-noise correlation (NCF) pipeline, worked from **axon-1**.

It is **not** part of the `global-tomography` project that owns the rest of
`Prj13_GlobalTomography/`. It is placed here because the PI reviews work in this
folder and the two projects share a scientific question. Nothing here reads from
or writes to `global-tomography/`.

> **The gtomo live mirror never touches this folder.** That mirror runs
> `rsync --delete` against the `global-tomography/` subfolder only; files at the
> top level of `Prj13_GlobalTomography/` are left alone by design (see that
> project's `CLAUDE.md`, "repovibranium live mirror"). This folder is therefore
> safe here, and it is also **not** kept in sync automatically — it is a dated
> snapshot. Re-copy it to refresh.

## Contents

| | |
|---|---|
| `WaveNet_NCF_Progress_Report.pdf` | the report |
| `tex/` | full LaTeX source, eight fragments plus a preamble |
| `tex/figures/` | the six figures, as produced |
| `tex/build_pdf.sh` | rebuilds the PDF on BlueHive3 |
| `tex/split_pages.sh` | renders one PDF per page, for proof-reading |

## Rebuilding

There is no LaTeX on axon-1. The build runs on BlueHive3:

```
rsync -a tex/ bluehive3:/scratch/tolugboj_lab/wavenet_ncf/run/report/
ssh bluehive3 'bash /scratch/tolugboj_lab/wavenet_ncf/run/report/build_pdf.sh'
scp bluehive3:/scratch/tolugboj_lab/wavenet_ncf/run/report/report.pdf .
```

BH3's `texlive/2026` module only prepends a `PATH`, and `module` does not work
reliably in a non-interactive shell, so `build_pdf.sh` sets that path directly.

## Where the report's numbers come from

The documents of record live in the repository at
`docs/ncf_pipeline_stages/` — start with `PIPELINE_STAGES_OVERVIEW.md`, then
`STAGE6_HANDOFF.md` (rolling state, newest first) and `CAMPAIGN_ISSUES.md`
(defect history, R-1 … R-31). The report's appendix lists the exact job id and
input table behind every figure.

**State at the time of writing:** the Stage 11 production correlation run is
RUNNING on BlueHive3 (`standard`, jobs 2899608 / 2899609 / 2899610, three NW
arms, 24-task arrays). Its results are not in this report.
