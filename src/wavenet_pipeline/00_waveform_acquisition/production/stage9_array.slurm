#!/bin/bash
#SBATCH -J s9arr
#SBATCH -A tolugboj_lab
#SBATCH -p urseismo
#SBATCH --qos urseismo
#SBATCH -n 8
#SBATCH --mem=64G
#SBATCH -t 12:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage9/%x_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage9/%x_%A_%a.err
#
# STEP 4: one SLURM array task per SAMPLE ROW. The sweep is embarrassingly parallel across
# pairs (each reads its own two shards) and strictly serial within one (the day arrays are
# read once and reused across the whole (n, NW) grid), so the pair is the right unit.
#
# EACH PAIR'S WHOLE GRID RUNS IN ONE TASK ON ONE NODE, deliberately. Stage 8 RESULT 14: the
# same pair-day differs at ~6e-10 between BH3 nodes and ~2.5e-5 across clusters. That is far
# below anything this stage measures, but a within-pair comparison of grid points is the
# measurement, so it is kept on one CPU rather than relying on the margin.
#
#   SWEEP_CMD=sweep|winlen   S9_SAMPLE=<sample.json>   S9_DAYS=150
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
ROOT=/scratch/tolugboj_lab/wavenet_ncf/run/stage9
OUT=${S9_OUT:-$ROOT/${SWEEP_CMD:-sweep}}
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786
export WAVENET_FFT_THREADS=8
mkdir -p "$OUT"
python3 "$CODE/stage9_sweep.py" "${SWEEP_CMD:-sweep}" --out "$OUT" \
    --sample "${S9_SAMPLE:?set S9_SAMPLE}" \
    --days "${S9_DAYS:-150}" \
    --index "$SLURM_ARRAY_TASK_ID"
