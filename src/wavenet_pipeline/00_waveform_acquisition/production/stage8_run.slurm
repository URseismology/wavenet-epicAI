#!/bin/bash
#SBATCH -J s8run
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 8
#SBATCH --mem=96G
#SBATCH -t 12:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8run_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8run_%A_%a.err
#
# Stage 8: one chunk of the day-major correlation -> one partial stack.
#
# BH3 `standard`, not `debug`: this is production-shaped compute, and `debug`'s 1 h cap plus
# its single node make it the wrong home (CLAUDE.md). `--qos` must match `-p` by name here.
#
# 96G: the accumulator is (pairs touched by this chunk) x (m/2+1) complex128. Measured per
# chunk by stage8_probe.py -- worst chunk 49,047 pairs; at m = 32,768 that is 49,047 x 16,385
# x 16 B = 12.9 GB, plus the day's hoisted transforms (262 stations x nwin x (m/2+1) x r x
# 16 B) which is the larger term on the densest day. Sized with real headroom rather than
# tuned, because an OOM here loses a chunk's worth of work.
#
# SLURM_ARRAY_TASK_ID is the chunk. `--array=10` runs the single dense-era pilot chunk.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=${S8_OUT:-/scratch/tolugboj_lab/wavenet_ncf/run/stage8/pilot}

# preflight's bounded_window is a real bound: the engine walks the day grid and refuses if
# this window does not cover the corpus's own span.
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786

mkdir -p "$OUT"
python3 "$CODE/stage8_engine.py" run \
    --chunk "${SLURM_ARRAY_TASK_ID:-${CHUNK:-10}}" \
    --out "$OUT" \
    --n "${N:-21601}" \
    ${NW:+--nw "$NW"} \
    --pad "${PAD:-pow2}" \
    --max-days "${MAX_DAYS:-0}"
