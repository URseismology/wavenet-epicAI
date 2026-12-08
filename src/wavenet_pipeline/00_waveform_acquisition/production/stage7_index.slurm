#!/bin/bash
#SBATCH -J s7idx
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 4
#SBATCH --mem=64G
#SBATCH -t 02:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/s7idx_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/s7idx_%j.err
#
# Stage 7: build `pairs.parquet` + `day_jobs.parquet`.
#
# BH3 `standard`, not `debug`: this is a BUILD of the index everything downstream reads,
# the same call Addendum 4 made for the schema-2 index rebuild. `debug` is for the isolated
# single-change tests (stage7_mtm.slurm), and its 1 h cap is not a place to put a build.
#
# 64G: the two parquet reads dominate -- station_days is 7.2M rows and the fill table is
# 7.25M. The matrices themselves are small (a 1,494 x 20,787 float32 presence matrix is
# 124 MB and `B @ B.T` is a 1,494 x 1,494 result), which is the whole reason this stage is
# minutes rather than hours. Sized to match `s6reduce.slurm`, which walks a 7.3M-row digest
# in the same env; an earlier 96G ask simply sat PD (Resources) for memory it never used.
#
# PASS=a|b selects the output directory, so the determinism check is two independent runs
# compared afterwards -- exactly 6B's bar, and the one Stage 7 is held to.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
RUN=/scratch/tolugboj_lab/wavenet_ncf/run
FILL="$RUN/stage7_fill"
OUT="$RUN/stage7_index/index_${PASS}"

# preflight's `bounded_window` is a real bound here, not a formality: the build refuses if
# this window does not cover the corpus's own day span, so a truncated index cannot be
# produced by forgetting to widen it. 20,787 is the day-grid length from the 6B index,
# anchored at 1970-01-01.
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786

mkdir -p "$OUT"
python3 "$CODE/stage7_index.py" \
    --fill  "$FILL/station_day_fill.parquet" \
    --pairs "$FILL/pairs_effective.parquet" \
    --out   "$OUT" \
    --tasks "${TASKS:-24}"
