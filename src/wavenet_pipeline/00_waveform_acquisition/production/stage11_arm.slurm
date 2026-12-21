#!/bin/bash
#SBATCH -J s11arm
#SBATCH -A tolugboj_lab
#SBATCH -p standard
#SBATCH --qos standard
#SBATCH -n 8
#SBATCH -t 48:00:00
#SBATCH -o /scratch/tolugboj_lab/wavenet_ncf/run/stage11/log/%x_%A_%a.out
#SBATCH -e /scratch/tolugboj_lab/wavenet_ncf/run/stage11/log/%x_%A_%a.err
#
# STAGE 11 -- one NW arm of the full production correlation, one chunk per array task.
#
# THE SAME SCRIPT RUNS THE PROBE AND THE ARM. That is deliberate (principle B): a timing
# measured by a script that is not the one that will run at scale measures the wrong thing.
# The probe is this script with MAX_DAYS set; the arm is this script with MAX_DAYS=0.
#
# Everything that changes between arms is an environment variable, and every one of them is
# recorded by the engine in `partial_chunk<NNN>.json`:
#
#   NW        3.5 | 11.0 | 40.0     the arm. NOT defaulted -- an unset NW would silently
#                                   fall back to n/1000 = 43.2, which is a FOURTH arm.
#   N         43201                 12 h. The longest window a day contains (R-31); a 24 h
#                                   window needs 86,401 samples and a day holds 86,400, so
#                                   the engine refuses it rather than broadcasting a constant.
#   PAD       composite-linear      m = 86,436 >= 2n, so the inverse transform is the LINEAR
#                                   correlation and lag content beyond +/-n/2 does not fold
#                                   back onto the acausal side. Measured by stage8_pad.py:
#                                   SNR 302 -> 423 at 161 km and 4.89 -> 7.52 at 18,348 km.
#   MAX_DAYS  0 = the whole chunk   >0 truncates to the first MAX_DAYS days (the probe).
#   S11_OUT   output directory      one per arm.
#
# MEMORY IS AN ARM PROPERTY, because K ~ 2*NW tapers and the hoisted per-station transform
# is (m/2+1, nwin, K) complex128 = 2.1 MB x K per station, held for every station active on
# the day. At the densest day (262 stations) that is 3.8 GB at NW=3.5 and 43.5 GB at NW=40,
# on top of a worst-chunk accumulator of 33.9 GB. So --mem is passed at submit time by
# stage11_launch.sh rather than fixed here.
# *** PATH IS RESTORED EXPLICITLY, AND preflight IS NOT CROSSED TO AVOID IT. ***
# This script is submitted with an explicit `--export=` assignment list, which is how the
# arm's NW is kept from arriving out of the submitting shell. The cost is that the job
# starts with SLURM's minimal environment and no SLURM bin directory, so `squeue` is not on
# PATH -- and `preflight.environment.squeue` REFUSED all four probe jobs on 2026-12-21 for
# exactly that reason (rule 9: a liveness check that cannot look must not report "nothing
# there"). The check was right and the job was wrong. The fix is to give the job the PATH
# it needs, not `WAVENET_PREFLIGHT_ALLOW=environment.squeue`, which would have bought a
# green run by disabling the thing that found the problem.
export PATH=/sfw/rhel9-x86_64/slurm/24.05.0.b1/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}
command -v squeue > /dev/null || export PATH=/software/slurm/current/bin:$PATH   # legacy BH

set +u
source /scratch/tolugboj_lab/softwares/anaconda/anaconda3/2021.05/etc/profile.d/conda.sh
conda activate instaseis
set -u

CODE=/scratch/tolugboj_lab/wavenet_ncf/code/tree_20261013_r20/production
OUT=${S11_OUT:?S11_OUT must be set -- one directory per arm}

# preflight's bounded_window is a real bound: the engine walks the day grid and refuses if
# this window does not cover the corpus's own span.
export WAVENET_DAY_START=0
export WAVENET_DAY_END=20786
# Pinned, and the SAME value for run, merge and verify. The FFT's reduction order depends on
# the thread count: matched gives 7.9e-17, mismatched 1.4e-9 (Stage 8, job 2716860).
export WAVENET_FFT_THREADS=${WAVENET_FFT_THREADS:-8}

mkdir -p "$OUT" /scratch/tolugboj_lab/wavenet_ncf/run/stage11/log

echo "[s11] arm NW=${NW:?NW must be set explicitly} n=${N:-43201} pad=${PAD:-composite-linear}"
echo "[s11] chunk=${SLURM_ARRAY_TASK_ID:-${CHUNK:-10}} max_days=${MAX_DAYS:-0} out=$OUT"
echo "[s11] host=$(hostname) threads=$WAVENET_FFT_THREADS"

python3 "$CODE/stage8_engine.py" run \
    --chunk "${SLURM_ARRAY_TASK_ID:-${CHUNK:-10}}" \
    --out "$OUT" \
    --n "${N:-43201}" \
    --nw "$NW" \
    --pad "${PAD:-composite-linear}" \
    --max-days "${MAX_DAYS:-0}"
rc=$?

# The artifact, not the exit code (principle A). `sacct` is read here to EXPLAIN the cost,
# never to decide whether the chunk is done -- that is the .npz and its manifest.
echo "[s11] engine rc=$rc"
sacct -j "${SLURM_JOB_ID}" --format=JobID,Elapsed,MaxRSS,MaxVMSize,State%20 2>/dev/null || true
exit $rc
