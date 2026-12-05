#!/bin/bash
#SBATCH -J s6scan
#SBATCH -A tolugboj_lab
#SBATCH -n 1
#SBATCH --mem=16G
#SBATCH -t 04:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6scan_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6scan_%A_%a.err
#
# Read-only corruption scan of the SOURCE shards for one station per array task.
# No provider contact and no writes to the sources, so this is as wide as the partition
# allows. Each task reads its station's channels day by day in a child process so an
# uncatchable HDF5 segfault costs one day, not the station.
set -u
export PATH="${PATH:-/usr/bin:/bin}"
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

ROOT=/scratch/tolugboj_lab/wavenet_ncf_production_v2
S6=$ROOT/stage6
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
export TMPDIR=/local_scratch/${SLURM_JOB_ID}
mkdir -p "$TMPDIR" 2>/dev/null || true

LINE=$(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" "${SCANLIST}")
STA=$(echo "$LINE" | awk '{print $1}')
SPEC=$(echo "$LINE" | awk '{print $2}')
echo "[scan] ${STA}"

python3 "$CODE/scan_shard_corruption.py" \
    --station "$STA" --sources "$SPEC" --out "${SCANOUT}"
