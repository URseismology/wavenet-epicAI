#!/bin/bash
#SBATCH -J repack_t1
#SBATCH -A tolugboj_lab
#SBATCH -n 1
#SBATCH --mem=24G
#SBATCH -t 1-00:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/repack_t1_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf_production_v2/logs/repack_t1_%A_%a.err
#
# Tier-1 targeted re-package, 2026-12-05. 64 stations, two populations:
#   5 rate-jitter stations whose refusals the deployed admission policy now clears
#     (II.KAPI 5,839 days, XA.S14 1,733, XA.S16 1,541, BL.TRMB 423, YS.PL70 286)
#  59 stations never packaged at all, whose raw is on scratch -- pure new coverage
#
# NOT the hourly sweep. That is still held (QUIESCED_FOR_STAGE6.txt) because it re-queues
# 228 finished stations for ever (R-28); this is an explicit list that terminates.
#
# WAVENET_SKIP_DOWNLOAD=1 -- packages from raw already on scratch, never contacts the
# provider, so EarthScope's 5-connection limit does not apply and the array can be wider
# than %5. Capped at %16 for scratch I/O, not for the provider.
#
# --mem=24G, not the campaign's 7G/cpu: II.KAPI has 35,370 channel-epochs and ~2.6 h of
# preprocessing, and 182 campaign tasks were OOM-killed once already (R-11).
set -u
export PATH="${PATH:-/usr/bin:/bin}"
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
export MPLCONFIGDIR=/scratch/tolugboj_lab/wavenet_ncf_production_v2/.cache/mpl
export XDG_CACHE_HOME=/scratch/tolugboj_lab/wavenet_ncf_production_v2/.cache
export CONDA_PKGS_DIRS=/scratch/tolugboj_lab/wavenet_ncf_production_v2/.cache/conda
export WAVENET_PROD_ROOT=/scratch/tolugboj_lab/wavenet_ncf_production_v2
export WAVENET_DISCOVERY_MANIFEST=/scratch/tolugboj_lab/delivered_network_analysis/discovery_ALL_1999.csv
export WAVENET_QUOTA_STOP_PCT=97
export WAVENET_DOWNLOAD_THREADS=1
export WAVENET_SKIP_DOWNLOAD=1
# PI 2026-10-08: admission is units only; sampling-rate jitter is accepted and recorded.
# 0.1 admits the SEED rate-factor artifacts (53/56 = 5.4%, 125/124 = 0.8%) onto each
# channel's own existing grid, and still refuses a real band difference such as 1.0 vs 0.01.
export WAVENET_RATE_REL_TOL=0.1

IDX=$(sed -n "$((SLURM_ARRAY_TASK_ID+1))p" \
    /scratch/tolugboj_lab/wavenet_ncf_production_v2/repack_tier1_idx.txt)
echo "[repack_t1] manifest idx $IDX  (rate_rel_tol=$WAVENET_RATE_REL_TOL)"
python3 /scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production/orchestrator.py "$IDX"
