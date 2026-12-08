#!/bin/bash
#SBATCH -J s6index
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 1
#SBATCH --mem=16G
#SBATCH -t 04:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6index_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/s6index_%A_%a.err
#
# STAGE 6B, phase 1: per-station index rows, in parallel.
#
# --no-cache is deliberate and is the whole point. The exit condition is that the index
# regenerated TWICE from the same shards produces identical digests, and a cached hash
# would make pass 2 a replay of pass 1 rather than a rebuild. Each pass therefore re-reads
# and re-hashes every product and every source: ~4.9 TB per pass.
#
# PASS is passed in so the two passes write to separate part directories and can be
# compared afterwards rather than overwriting each other.
#
# NOCACHE=0 seeds from a previous pass's hash cache instead. That is right ONLY for a
# production REBUILD -- an index regenerated because the manifest or the products changed,
# where determinism is already established and re-hashing 2 TB buys nothing (Addendum 4,
# 2026-12-07, did exactly this). It is WRONG for the determinism test itself, which is why
# the default stays --no-cache: a cached pass 2 is a replay of pass 1, not a rebuild.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6/index_parts_${PASS}

CACHEFLAG="--no-cache"
if [ "${NOCACHE:-1}" = "0" ]; then CACHEFLAG=""; fi

python3 "$CODE/stage6_index.py" part \
    --shard "$SLURM_ARRAY_TASK_ID" --of "${NSHARD}" \
    --out "$OUT" $CACHEFLAG
