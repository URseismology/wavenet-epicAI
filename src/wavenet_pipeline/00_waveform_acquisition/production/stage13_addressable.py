"""How much of the dark map is ADDRESSABLE by adding land stations?

A dark cell over mid-ocean cannot be lit by any land station we could download.
A dark cell near land, with no station near it, is a candidate.  The difference
decides whether a station-augmentation campaign is worth scoping at all.
"""
import os, sys
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import cartopy.feature as cfeature
from shapely.geometry import Point
from shapely.ops import unary_union
from shapely.prepared import prep

R25 = "/scratch/tolugboj_lab/wavenet_ncf/run/stage9/r25"
S6  = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
S7  = "/scratch/tolugboj_lab/wavenet_ncf/run/stage7_index/current"
R   = 6371.0

cl = pd.read_parquet(os.path.join(R25, "cell_class.parquet"))
st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
m = st.present_in_corpus & st.has_vertical
if "not_earth" in st.columns:
    m &= ~st.not_earth.astype(bool)
st = st[m]
print("stations:", len(st))

def uv(lon, lat):
    la, lo = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    return np.stack([np.cos(la)*np.cos(lo), np.cos(la)*np.sin(lo), np.sin(la)], -1)

# ---- land mask on the 3,000 cell centres ------------------------------------
land = prep(unary_union(list(cfeature.LAND.geometries())))
xy = cl.drop_duplicates("cell")[["cell", "lon", "lat"]].sort_values("cell")
on_land = np.array([land.contains(Point(a, b)) for a, b in zip(xy.lon, xy.lat)])
print("cells on land: {} of {}".format(int(on_land.sum()), len(xy)))

# ---- great-circle distance from each cell to the NEAREST existing station ----
C, S = uv(xy.lon.values, xy.lat.values), uv(st.longitude.values, st.latitude.values)
cosd = np.clip(C @ S.T, -1, 1)
d_near = R * np.arccos(cosd.max(axis=1))
print("median cell->nearest-station: {:.0f} km".format(np.median(d_near)))

# ---- the dark sets ----------------------------------------------------------
rows = []
for band in [(10.0, 20.0), (20.0, 40.0), (40.0, 80.0)]:
    s = cl[cl.band_lo_s == band[0]].sort_values("cell")
    dark = (s["class"].values == "dark")
    for name, sel in [("dark", dark)]:
        n = int(sel.sum())
        if n == 0:
            continue
        dn = d_near[sel]; ol = on_land[sel]
        rows.append(dict(
            band="{:.0f}-{:.0f}".format(*band), n=n,
            on_land=int(ol.sum()),
            near_land_1000km=int((~ol & (dn <= 1000)).sum()),
            d_near_med=float(np.median(dn)),
            d_near_p90=float(np.percentile(dn, 90)),
            # a cell is "station-starved" if nothing is within 1,000 km of it
            starved_1000=int((dn > 1000).sum()),
            starved_2000=int((dn > 2000).sum())))
print(pd.DataFrame(rows).to_string(index=False))

# ---- long_dependent at 20-40 s: the set we would most like to turn robust ----
s = cl[cl.band_lo_s == 20.0].sort_values("cell")
ld = (s["class"].values == "long_dependent")
print("\n20-40 s long_dependent: {}  on land {}  nearest-station median {:.0f} km"
      .format(int(ld.sum()), int(on_land[ld].sum()), np.median(d_near[ld])))

# ---- the sine law: is the thin left tail OUR network, or the sphere? ---------
pr = pd.read_parquet(os.path.join(S7, "pairs.parquet"), columns=["dist_km"])
d = pr.dist_km.values.astype(float)
print("\n{:>8} {:>12} {:>12} {:>9}".format("r (km)", "observed %", "uniform %", "ratio"))
for cut in (1000, 2000, 3000, 4000, 6000):
    obs = 100.0 * (d <= cut).mean()
    uni = 100.0 * (1 - np.cos(cut / R)) / 2.0     # p(D) ~ sin(D) on a sphere
    print("{:>8,} {:>12.2f} {:>12.2f} {:>9.2f}".format(cut, obs, uni, obs / uni))
print("\nmedian {:,.0f} km   uniform-sphere median would be {:,.0f} km"
      .format(np.median(d), R * np.pi / 2))
