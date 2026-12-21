#!/bin/bash
set -uo pipefail
export PATH=/sfw/rhel9-x86_64/slurm/24.05.0.b1/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}
# The module file only prepends this; call it directly so the build does not
# depend on `module` working in a non-interactive shell.
export PATH=/sfw/rhel9-x86_64/texlive/2026/bin/x86_64-linux:$PATH
cd /scratch/tolugboj_lab/wavenet_ncf/run/report
which pdflatex || { echo "NO PDFLATEX"; exit 1; }
for i in 1 2 3; do
  echo "=== pass $i ==="
  pdflatex -interaction=nonstopmode -halt-on-error report.tex > pass$i.log 2>&1
  rc=$?
  echo "rc=$rc"
  if [ $rc -ne 0 ]; then
    echo "---- errors ----"
    grep -n -A4 "^!" pass$i.log | head -60
    exit 1
  fi
done
echo "=== warnings worth seeing ==="
grep -n "LaTeX Warning: Reference\|Overfull \\\\hbox (1[0-9][0-9]\|undefined" pass3.log | head -20
ls -la report.pdf
pdfinfo report.pdf 2>/dev/null | head -8
