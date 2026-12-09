#!/bin/bash
#SBATCH -J s8mv
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 4
#SBATCH --mem=64G
#SBATCH -t 02:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8mv_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8mv_%j.err
#
# STEP 2's exit condition: the chunk's partials merge to the SAME stack as a serial re-run
# of a few pairs. Day-major accumulation sums the same per-day values in the same ascending
# order as a pair-major re-run, so the bar is BITWISE, not a tolerance.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
PILOT=${PILOT:-/scratch/tolugboj_lab/wavenet_ncf/run/stage8/pilot2d}
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786
python3 "$CODE/stage8_engine.py" merge --out "$PILOT/merged" --partials "$PILOT"/partial_chunk*.npz
python3 "$CODE/stage8_engine.py" verify --out "$PILOT/verify" --merged "$PILOT/merged" \
    --pairs ${VPAIRS:-"CI.ISA,CI.VTV" "G.DRV,PS.SYO" "CI.CIA,G.CRZF"} --allow-offrate
