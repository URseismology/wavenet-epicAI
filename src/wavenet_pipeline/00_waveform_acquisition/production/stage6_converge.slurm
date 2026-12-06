#!/bin/bash
#SBATCH -J s6conv
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 1
#SBATCH --mem=24G
#SBATCH -t 08:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6conv_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6conv_%A_%a.err
#
# 6B CONVERGENCE. An EXPLICIT, TERMINATING list -- the pattern the §1 release gate names,
# never a cron. It merges exactly the stations a staleness sweep listed at 06:23 on
# 2026-12-06: 25 whose source was rewritten under the 6A build, plus 40 the worklist had
# never seen (the corpus grew 1,712 -> 1,752 while the campaign drained). It ends when
# those 63 are done.
#
# WHY NOT JUST WAIT FOR s6close. s6close (2659918) does the same three steps but is
# dependency-blocked behind repack_t1 task 56 (KZ.OTUK), and then runs SERIALLY
# (--shard 0 --of 1). Measured from the stations' own prior result JSONs, the serial cost
# is 1.2 h on top of however long KZ.OTUK still takes. This is the same work, in parallel,
# now. s6close remains queued and is harmless: the merge is idempotent by sha256 and
# stage6_task skips a station whose result is newer than its sources.
#
# TWO STATIONS ARE DELIBERATELY ABSENT: AI.ORCD and KZ.OTUK hold packaging locks. A locked
# station is NOT YET, not failed -- see mk_converge.py for why merging one would both read
# a shard mid-write and write a spurious _FAILED_ record.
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

python3 "$CODE/stage6_task.py" \
    --worklist "$S6/worklist_6b_converge.txt" \
    --shard "$SLURM_ARRAY_TASK_ID" --of "${NSHARD}" \
    --out "$S6/consolidated" \
    --results "$S6/results" \
    --lock-root "$ROOT" \
    --local-build "$LOCAL" \
    --local-limit-gb 50
