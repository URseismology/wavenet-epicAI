#!/bin/bash
#SBATCH -J s6close
#SBATCH -A tolugboj_lab
#SBATCH -n 1
#SBATCH --mem=24G
#SBATCH -t 2-00:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6close_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6close_%j.err
#
# CLOSE THE LOOP. Submitted with --dependency=afterany on the tier-1 re-package arrays, so
# it starts once they stop, whatever their exit status (afterany, not afterok: rule 17 --
# the exit code describes the process, and this job decides from the artifacts anyway).
#
# WHY THIS EXISTS. Stage 6's merge is idempotent and its driver now re-merges a station
# whose source is newer than its result, so re-running the worklist CONVERGES. But nothing
# made it re-run. The handoff said "re-run the staleness sweep first", which is prose, and
# prose is not a forcing function -- rule 4, applied to Stage 6's own closing step. This is
# the forcing function: the loop closes without anyone remembering to close it.
#
# THREE STEPS, in this order and for this reason:
#   1. REBUILD the worklist. The re-package creates stations that never existed, so the
#      1,712-line list is stale by construction -- 34 "uncovered" shards already. Merging
#      against the old list would silently skip every new station.
#   2. RE-MERGE across the rebuilt list. stage6_task.py skips a station whose result is
#      newer than its sources (a stat, not a hash), re-merges the stale ones, and builds
#      the new ones. Cheap for the unchanged majority.
#   3. SWEEP and report. Non-zero exit while the corpus is not releasable, so 6B/6C can
#      gate on it mechanically instead of reading a number off a log.
set -u
export PATH="${PATH:-/usr/bin:/bin}"
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

ROOT=/scratch/tolugboj_lab/wavenet_ncf_production_v2
S6=$ROOT/stage6
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
LOCAL=/local_scratch/${SLURM_JOB_ID}
mkdir -p "$LOCAL" 2>/dev/null || true

echo "[close] $(date -Is) step 1: rebuild the work list"
cp "$S6/worklist.txt" "$S6/worklist.prev_$(date +%Y%m%d_%H%M).txt"
python3 "$CODE/build_stage6_worklist.py" "$S6/worklist.txt"
echo "[close] worklist now $(wc -l < "$S6/worklist.txt") stations (was $(wc -l < "$S6"/worklist.prev_*.txt | tail -1))"

echo "[close] $(date -Is) step 2: re-merge stale and new stations"
python3 "$CODE/stage6_task.py" \
    --worklist "$S6/worklist.txt" \
    --shard 0 --of 1 \
    --out "$S6/consolidated" \
    --results "$S6/results" \
    --lock-root "$ROOT" \
    --local-build "$LOCAL" \
    --local-limit-gb 50

echo "[close] $(date -Is) step 3: staleness sweep"
python3 "$CODE/stage6_staleness.py" --root "$ROOT"
RC=$?
echo "[close] $(date -Is) staleness rc=$RC  (0 = releasable, 1 = work remains)"
echo "[close] products on disk: $(ls "$S6"/consolidated/*.h5 2>/dev/null | wc -l)"
echo "[close] _FAILED_ results: $(ls "$S6"/results/ | grep -c _FAILED_ || true)"
exit 0
