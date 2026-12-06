#!/bin/bash
#SBATCH -J s6red
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 1
#SBATCH --mem=64G
#SBATCH -t 02:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6red_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6red_%j.err
#
# Stage 6B phase 2: concatenate the per-shard parts into the two index files and compute
# the digests the exit condition is tested on. 64G because station_days is ~7.3M rows and
# the digest walks every one of them.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
S6=/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6
python3 "$CODE/stage6_index.py" reduce \
    --parts "$S6/index_parts_${PASS}" --out "$S6/index_${PASS}"
