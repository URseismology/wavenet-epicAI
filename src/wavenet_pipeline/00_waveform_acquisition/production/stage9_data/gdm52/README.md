# GDM52 — global Love and Rayleigh dispersion, 25–250 s

Third-party data and source, vendored here so Stage 9's per-path reference is reproducible
from the repository alone.

**Provenance.** Downloaded 2026-12-09 from Ekström's own distribution,
`https://www.ldeo.columbia.edu/~ekstrom/Projects/SWP/GDM52/`, per the PI's instruction to go
and find the maps. Cite as:

> Ekström, G. (2011). A global model of Love and Rayleigh surface wave dispersion and
> anisotropy, 25–250 s. *Geophysical Journal International*, 187(3), 1668–1686.
> doi:10.1111/j.1365-246X.2011.05225.x

| file | what it is |
|---|---|
| `GDM52_dispersion.f` | the author's FORTRAN: dispersion at a point, **for a path**, or azimuthal anisotropy |
| `RAYL_320_80_32000_8000.disp` | Rayleigh model coefficients |
| `LOVE_400_100.disp` | Love model coefficients |
| `GDM52_dispersion_sample2.out` | the author's own output for the Fig. 19 path — **this is the known-good** |
| `compile.s`, `sample2.s`, `explain_GDM52_program.txt` | as distributed |

## Why the program and not the `.pix` maps

The distribution also ships per-period maps (`R025`–`R250_1_GDM52.pix.gz`), and a per-path
curve could be built by sampling them along a great circle and slowness-averaging — which is
what `hybrid_reference_curve.py` does for ADAMA. The program is used instead because it does
the path integral **the author's way**, it covers 25–250 s in one call at 100 frequencies, and
it returns **phase and group velocity together**. Stage 9 needs both: the Bessel/phase axis and
the FTAN/group axis each want a per-path prior, and deriving one from the other would couple
two measurements that the protocol exists to keep independent.

## Build

```
gfortran -ffixed-line-length-132 -std=legacy -w GDM52_dispersion.f -o GDM52_dispersion
```

The compiled binary is **not committed** (`.gitignore`) — build it where you run it.
`stage9_gdm52.py check` verifies the build against `GDM52_dispersion_sample2.out`: on axon-1
and on BlueHive3 the `c` and `U` columns match **exactly** (max |dc| = max |dU| = 0.000e+00
over 100 rows). One derived percentage column differs in its last digit on one row
(−8.237 vs −8.236, i.e. 1e-5 relative, a compiler rounding difference); that column is not
read.

## Running it concurrently

The FORTRAN reads its model files from the **current directory** and writes
`GDM52_dispersion.out` there, overwriting per session. `stage9_gdm52.py` therefore runs every
invocation in a private temporary directory with the model files symlinked in — otherwise two
SLURM array tasks would overwrite each other's output. Same one-writer discipline `lockutil`
enforces for shards, applied to a 2011 program that has no idea it is being called from a job
array.
