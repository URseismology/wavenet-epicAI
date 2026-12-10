#!/bin/bash
#SBATCH -J s9sweep
#SBATCH -A tolugboj_lab
#SBATCH -p urseismo
#SBATCH --qos urseismo
#SBATCH -n 8
#SBATCH --mem=96G
#SBATCH -t 12:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage9/%x_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage9/%x_%j.err
#
# STEP 3 (winlen) / STEP 4 (sweep). `urseismo` on BH3 -- our own five nodes, 15 d cap -- not
# `debug` and not `standard`. debug's 1 h cap is a hard stop for a 24 h window at high NW,
# and `standard` had 1,088 of 1,376 CPUs busy when this was sized while four urseismo nodes
# sat idle. CLAUDE.md: do not leave dedicated capacity idle.
#
# `--qos` must match `-p` by name on BH3. Nodes are 24 CPU / 181 GB, so --mem=96G fits.
#
# *** THREADS AND CLUSTER ARE PINNED AND RECORDED. *** Stage 8 RESULT 14 bisected this: the
# same pair-day gives |sum| 1.246405e+02 on legacy BlueHive and 1.246407e+02 on BH3 from
# identical code and bytes, because numpy's FFT dispatches on CPU SIMD features. ~6e-10
# within a cluster, ~2.5e-5 across. Harmless for a quality number and fatal for comparing
# two sweep points, so the whole sweep runs in one place.
#
#   SWEEP_CMD=sample|winlen|sweep   S9_SAMPLE=<sample.json>   S9_DAYS=200   S9_ONLY="8 9"
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
ROOT=/scratch/tolugboj_lab/wavenet_ncf/run/stage9
OUT=${S9_OUT:-$ROOT/${SWEEP_CMD:-sweep}}
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786
export WAVENET_FFT_THREADS=8
mkdir -p "$OUT"
case "${SWEEP_CMD:-sweep}" in
  sample)
    python3 "$CODE/stage9_sweep.py" sample --out "$OUT" \
        --per-decile "${S9_PER_DECILE:-2}" --min-days "${S9_MIN_DAYS:-300}" \
        --max-bias "${S9_MAX_BIAS:-0.10}"
    ;;
  *)
    python3 "$CODE/stage9_sweep.py" "${SWEEP_CMD:-sweep}" --out "$OUT" \
        --sample "${S9_SAMPLE:?set S9_SAMPLE to the sample.json}" \
        --days "${S9_DAYS:-200}" ${S9_ONLY:+--only $S9_ONLY}
    ;;
esac
