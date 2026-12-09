#!/bin/bash
#SBATCH -J s8repro
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 8
#SBATCH --mem=48G
#SBATCH -t 01:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8repro_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8repro_%j.err
#
# Padding IS available in FastMSPEC -- result 3b padded the wrong variable. This validates a
# grid-parameterised `fast_spectrum_batch` against the shipped one (known-good AND known-bad)
# before using it, then times every candidate grid and checks the NCF on a short and a long
# pair. 48G keeps it inside legacy BlueHive's 63 GB debug ceiling.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=/scratch/tolugboj_lab/wavenet_ncf/run/stage8/repro
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786
mkdir -p "$OUT"
export WAVENET_PARTIAL=${WAVENET_PARTIAL:-/scratch/tolugboj_lab/wavenet_ncf/run/stage8/pilot_pinned/partial_chunk010.npz}
python3 "$CODE/stage8_repro.py" --out "$OUT" --pair "${PAIR:-CI.ISA,CI.VTV}"
