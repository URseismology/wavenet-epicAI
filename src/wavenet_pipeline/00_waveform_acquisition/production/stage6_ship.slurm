#!/bin/bash
#SBATCH -J s6ship
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 1
#SBATCH --mem=8G
#SBATCH -t 08:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6ship_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6ship_%A_%a.err
#
# STAGE 6C: ship the consolidated corpus to atos.
#
# SIX TASKS, NOT FORTY-EIGHT. atos is 2.5 GbE and a single stream already measured
# 236 MB/s, i.e. close to the ~300 MB/s the link can give. More streams would not move
# more bytes, they would just contend -- the same lesson terravibranium's 1 GbE port
# taught at a cost of a day (§6: measure the link before planning a transfer).
#
# Each task rsyncs its stride of the shiplist. The shiplist is sorted ASCENDING by bytes
# and the stride is i % N, so every task gets a mix of small and large rather than one
# task inheriting all the giants.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
S6=/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6
python3 "$CODE/stage6_ship.py" send --shiplist "$S6/shiplist.json" \
    --shard "$SLURM_ARRAY_TASK_ID" --of "${NSHARD}"
