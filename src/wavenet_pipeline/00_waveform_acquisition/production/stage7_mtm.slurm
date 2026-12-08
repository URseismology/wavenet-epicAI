#!/bin/bash
#SBATCH -J s7mtm
#SBATCH -A tolugboj_lab
#SBATCH -p debug
#SBATCH --qos debug
#SBATCH -n 8
#SBATCH --mem=48G
#SBATCH -t 01:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/s7mtm_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/s7mtm_%j.err
#
# ROUND 3's correctness test: is the hoisted per-station multitaper transform the same
# arithmetic as the inline one? Isolated, single-change, bounded by construction -- which
# is what `debug` is for (CLAUDE.md), and its 1 h cap bounds the test by itself.
#
# BH3 `debug`, not legacy BH's. The PI's 2026-12-07 instruction to prefer legacy BH named
# its own release condition (clause T2): revert when `sinfo -p debug` shows bhd0090
# idle/mix rather than down*. Checked 2026-12-08 before submitting -- `bhd0090 idle up
# 0/56/0/56`, no drain reason -- so the isolation is released. The difference matters here:
# legacy BH's debug nodes are 24 CPU / 63 GB and a `--mem` above ~60 G is refused AT SUBMIT
# TIME with a message that reads like a queue problem.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index

mkdir -p "$OUT"
python3 "$CODE/stage7_mtm_verify.py" \
    --stations "${STATIONS:-6}" --days "${DAYS:-2}" \
    --window-hours 6 --out "$OUT"
