#!/bin/bash
#SBATCH -J s9self
#SBATCH -A tolugboj_lab
#SBATCH -p debug
#SBATCH -n 8
#SBATCH --mem=48G
#SBATCH -t 00:40:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage9/s9self_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage9/s9self_%j.err
#
# Stage 9's instruments, validated known-good AND known-bad before use (rule 14 / clause T4).
# 48G keeps this inside legacy BlueHive's 63 GB debug ceiling so it runs on either cluster;
# BH3's debug is ONE node and was down* for a day in December, legacy has 12.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=${S9_OUT:-/scratch/tolugboj_lab/wavenet_ncf/run/stage9/selftest}
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786
export WAVENET_FFT_THREADS=8
mkdir -p "$OUT"
python3 "$CODE/stage9_quality.py" selftest --out "$OUT"
