#!/bin/bash
#SBATCH -J s8thr
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 8
#SBATCH --mem=64G
#SBATCH -t 01:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8thr_%j.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage8/s8thr_%j.err
#
# Is the 1e-9 day-major-vs-serial difference a THREAD-COUNT artefact? The chunk ran on 8
# cores and the verify on 4, and Stage 7 ROUND 8 already paid for this exact shape of defect
# (a float32 BLAS reduction that was not reproducible across thread counts). Same verify,
# same merged stack, two thread settings -- if the two verdicts differ, threads are the cause.
set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u
CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
PILOT=/scratch/tolugboj_lab/wavenet_ncf/run/stage8/pilot2d
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786

for T in 8 1; do
  echo "================ OMP/MKL/OPENBLAS threads = $T ================"
  OMP_NUM_THREADS=$T MKL_NUM_THREADS=$T OPENBLAS_NUM_THREADS=$T NUMEXPR_NUM_THREADS=$T \
  python3 "$CODE/stage8_engine.py" verify --out "$PILOT/verify_t$T" --merged "$PILOT/merged" \
      --pairs "CI.ISA,CI.VTV" "G.DRV,PS.SYO" --allow-offrate
done
