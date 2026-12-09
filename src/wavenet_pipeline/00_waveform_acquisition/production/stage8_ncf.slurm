#!/bin/bash
#SBATCH -J s8ncf
#SBATCH -A tolugboj_lab
#SBATCH -p debug
#SBATCH -n 8
#SBATCH --mem=48G
#SBATCH -t 01:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8ncf_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8ncf_%j.err
#
# STEP 1's exit test: the five Stage 5 pairs, stacked through the ENGINE's own transform.
# Correctness is the exit test, not "it ran" -- the bar is a coherent fundamental-mode
# Rayleigh arrival at Stage 5's lag and a plausible group velocity. It is NOT Stage 5's SNR
# number: that run read one channel for a station's whole record (`best_vertical`), which
# ROUND 9 superseded, so it stacked a different day set.
#
# 48G keeps this inside legacy BlueHive's 63 GB debug ceiling, so it can run on either
# cluster; legacy has 12 debug nodes against BH3's one.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=${S8_OUT:-/scratch/tolugboj_lab/wavenet_ncf/run/stage8/ncf_n${N:-21601}}
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786
mkdir -p "$OUT"
python3 "$CODE/stage8_engine.py" ncf --out "$OUT" \
    --n "${N:-21601}" ${NW:+--nw "$NW"} --pad "${PAD:-pow2}" \
    --days "${DAYS:-200}" --allow-offrate
