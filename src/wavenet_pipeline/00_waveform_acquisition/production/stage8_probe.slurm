#!/bin/bash
#SBATCH -J s8probe
#SBATCH -A tolugboj_lab
#SBATCH -p debug
#SBATCH --qos debug
#SBATCH -n 4
#SBATCH --mem=48G
#SBATCH -t 01:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8probe_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8probe_%j.err
#
# The four facts the Stage 8 engine's shape depends on. `debug` is the right home: one
# isolated read-only question, minutes, no production root touched. BH3's debug node
# (bhd0090, 56 CPU / 493 GB) was checked idle before submitting -- it is ONE node and has
# been down before, so the check is not a formality (CLAUDE.md, clause T2's release).
#
# 48G: the two parquet reads dominate (day_jobs is 1.78M rows, pairs 282k x 40), plus a
# 1,494^2 int32 pair lookup (8.9 MB) and one bool array per chunk.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=/scratch/tolugboj_lab/wavenet_ncf/run/stage8/probe

# preflight's bounded_window is a real bound: the probe walks the day grid, and the window
# is the corpus's own span from the 6B index, not a guess.
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786

mkdir -p "$OUT"
python3 "$CODE/stage8_probe.py" --out "$OUT"
