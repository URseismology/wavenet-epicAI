#!/bin/bash
# Split report.pdf into one PDF per page using pdfpages -- pure LaTeX, so it
# needs no ghostscript/poppler, neither of which exists on this cluster.
set -uo pipefail
export PATH=/sfw/rhel9-x86_64/texlive/2026/bin/x86_64-linux:/usr/bin:/bin
cd /scratch/tolugboj_lab/wavenet_ncf/run/report
rm -rf pages && mkdir -p pages
N=$(grep -o "Output written on report.pdf ([0-9]* pages" pass3.log | grep -o "[0-9]*")
echo "pages: $N"
for i in $(seq 1 "$N"); do
  cat > pages/p$i.tex <<TEX
\\documentclass{article}
\\usepackage[final]{pdfpages}
\\usepackage{xcolor}
% An OPAQUE white page.  Without it the raster step composites the PDF's
% transparent background onto black and black body text vanishes -- which
% looks exactly like a missing caption.
\\pagecolor{white}
\\begin{document}\\includepdf[pages={$i},fitpaper=true]{../report.pdf}\\end{document}
TEX
  (cd pages && pdflatex -interaction=batchmode p$i.tex >/dev/null 2>&1)
done
ls pages/*.pdf | wc -l
