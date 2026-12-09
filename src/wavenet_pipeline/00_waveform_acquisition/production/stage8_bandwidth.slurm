#!/bin/bash
#SBATCH -J s8bw
#SBATCH -A tolugboj_lab
#SBATCH -p debug
#SBATCH --qos debug
#SBATCH -n 8
#SBATCH --mem=96G
#SBATCH -t 01:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8bw_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8bw_%j.err
#
# Does FastMSPEC's smoothing bandwidth reach our arrival lags? One isolated question, four
# pairs, a few tens of days each -- `debug` is exactly its home. bhd0090 checked idle first.
#
# 96G: the 12 h variant holds (days x 3 x 43,201) float64 for two stations plus the per-taper
# intermediates inside `fast_spectrum_batch`, which materialises (N, traces, r).
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=/scratch/tolugboj_lab/wavenet_ncf/run/stage8/bandwidth

export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786

mkdir -p "$OUT"
python3 "$CODE/stage8_bandwidth.py" --out "$OUT" --days "${DAYS:-40}" --hours ${HOURS:-6}
