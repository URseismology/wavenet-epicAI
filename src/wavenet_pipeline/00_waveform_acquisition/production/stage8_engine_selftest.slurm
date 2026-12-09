#!/bin/bash
#SBATCH -J s8self
#SBATCH -A tolugboj_lab
#SBATCH -p debug
#SBATCH -n 4
#SBATCH --mem=32G
#SBATCH -t 00:40:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8self_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8self_%j.err
#
# Validate the engine's hoisted, grid-parameterised transform against the SHIPPED library
# before any of it is used on real data. Known-good AND known-bad (rule 14 / clause T4).
# Legacy BlueHive `debug`: 12 nodes, and this is the short isolated test that belongs there.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=/scratch/tolugboj_lab/wavenet_ncf/run/stage8/selftest
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786
mkdir -p "$OUT"
python3 "$CODE/stage8_engine.py" selftest --out "$OUT" --n "${N:-21601}"
