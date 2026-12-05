#!/bin/bash
#SBATCH -J s6repair
#SBATCH -A tolugboj_lab
#SBATCH -n 1
#SBATCH --mem=24G
#SBATCH -t 08:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6repair_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6repair_%A_%a.err
#
# Stage 6A repair: re-run normalise -> merge -> verify for the stations that failed the
# 2026-12-04 build, using the damage-tolerant merge and the corrected verifier.
#
# Same task driver as the full build, pointed at a SHORT worklist. One station per array
# task rather than a stride: there are 15 of them and the point is to see each outcome
# separately, not to balance load.
set -u
export PATH="${PATH:-/usr/bin:/bin}"
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

ROOT=/scratch/tolugboj_lab/wavenet_ncf_production_v2
S6=$ROOT/stage6
CODE=${CODE:-/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production}
LOCAL=/local_scratch/${SLURM_JOB_ID}
mkdir -p "$LOCAL" 2>/dev/null || true

python3 "$CODE/stage6_task.py" \
    --worklist "${REPAIRLIST}" \
    --shard "$SLURM_ARRAY_TASK_ID" --of "${NSHARD}" \
    --out "$S6/consolidated" \
    --results "$S6/results" \
    --lock-root "$ROOT" \
    --local-build "$LOCAL" \
    --local-limit-gb 50
