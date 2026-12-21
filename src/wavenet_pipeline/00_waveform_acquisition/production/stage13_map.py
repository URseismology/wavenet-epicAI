"""Stage 13 target map: WHERE the continental dark cells are.

Under C1 the candidate pool is land stations, so the target is the land cells
that are dark.  But C1 constrains the STATIONS, not the cells that improve --
220 of the 575 cells already robust at 10-20 s are offshore, lit by pairs of
continental stations.  The panel therefore shows four classes, not two.
"""
import os, sys
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap, BoundaryNorm
import cartopy.crs as ccrs, cartopy.feature as cfeature
from shapely.geometry import Point
from shapely.ops import unary_union
from shapely.prepared import prep
from scipy.spatial import cKDTree

R25 = "/scratch/tolugboj_lab/wavenet_ncf/run/stage9/r25"
S6  = "/scratch/tolugboj_lab/wavenet_ncf_production_v2/stage6"
OUT = sys.argv[1]

cl = pd.read_parquet(os.path.join(R25, "cell_class.parquet"))
st = pd.read_parquet(os.path.join(S6, "stations.parquet"))
m = st.present_in_corpus & st.has_vertical
if "not_earth" in st.columns:
    m &= ~st.not_earth.astype(bool)
st = st[m]

xy = cl.drop_duplicates("cell")[["cell", "lon", "lat"]].sort_values("cell")
land = prep(unary_union(list(cfeature.LAND.geometries())))
on_land = np.array([land.contains(Point(a, b)) for a, b in zip(xy.lon, xy.lat)])

def uv(lon, lat):
    la, lo = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    return np.stack([np.cos(la)*np.cos(lo), np.cos(la)*np.sin(lo), np.sin(la)], -1)

def raster(vals, step=0.4):
    tree = cKDTree(uv(xy.lon.values, xy.lat.values))
    glon = np.arange(-180+step/2, 180, step); glat = np.arange(90-step/2, -90, -step)
    LO, LA = np.meshgrid(glon, glat)
    _, i = tree.query(uv(LO.ravel(), LA.ravel()))
    return np.asarray(vals, float)[i].reshape(LA.shape)

# 0 land+dark (TARGET) | 1 land+resolved | 2 ocean+resolved | 3 ocean+dark (out of scope)
HEX = ["#d6302b", "#1b7837", "#7fb7d4", "#4a4a4a"]
LAB = ["land, DARK -- the Stage 13 target",
       "land, resolved",
       "offshore, resolved -- lit by CONTINENTAL pairs",
       "offshore, dark -- out of scope by design (C1)"]
cmap, norm = ListedColormap(HEX), BoundaryNorm([-.5,.5,1.5,2.5,3.5], 4)
proj, pc = ccrs.Mollweide(central_longitude=0), ccrs.PlateCarree()
BANDS = [(10.0, 20.0), (20.0, 40.0)]

fig = plt.figure(figsize=(14.8, 9.2))
for k, (t_lo, t_hi) in enumerate(BANDS):
    s = cl[cl.band_lo_s == t_lo].sort_values("cell")
    dark = (s["class"].values == "dark")
    v = np.where(on_land, np.where(dark, 0, 1), np.where(dark, 3, 2))
    ax = fig.add_subplot(2, 1, k+1, projection=proj)
    ax.set_global()
    ax.imshow(raster(v), origin="upper", extent=[-180,180,-90,90], transform=pc,
              interpolation="nearest", cmap=cmap, norm=norm, zorder=2)
    ax.scatter(st.longitude.values, st.latitude.values, c="#111111", s=1.5,
               marker=".", linewidths=0, alpha=0.8, transform=pc, zorder=8)
    ax.gridlines(crs=pc, draw_labels=False, xlocs=range(-180,181,30),
                 ylocs=range(-60,61,30), linewidth=0.3, color="#ffffff",
                 alpha=0.35, zorder=5)
    ax.add_feature(cfeature.COASTLINE, linewidth=0.5, edgecolor="#101010", zorder=6)
    n = [int((v == j).sum()) for j in range(4)]
    print("{:.0f}-{:.0f}s  land-dark {}  land-res {}  off-res {}  off-dark {}"
          .format(t_lo, t_hi, *n))
    ax.set_title("{:.0f}-{:.0f} s     TARGET: {} continental dark cells      "
                 "(land resolved {}  |  offshore resolved {}  |  offshore dark {})"
                 .format(t_lo, t_hi, n[0], n[1], n[2], n[3]), fontsize=11)
h = [plt.Line2D([], [], marker="s", linestyle="", color=c, markersize=10, label=l)
     for c, l in zip(HEX, LAB)]
h.append(plt.Line2D([], [], marker=".", linestyle="", color="#111111", markersize=9,
                    label="station in the corpus ({:,})".format(len(st))))
fig.legend(handles=h, loc="lower center", ncol=3, frameon=False, fontsize=9.5)
fig.suptitle("Stage 13 -- where the continental dark cells are, and why C1 does not "
             "restrict the GAIN to land\nthe stations are already close: median "
             "636 km from a dark cell at 10-20 s, and only 25 of 2,425 have nothing "
             "within 2,000 km", fontsize=12.5)
fig.subplots_adjust(left=0.012, right=0.988, top=0.90, bottom=0.085, hspace=0.12)
fig.savefig(OUT, dpi=170, facecolor="white")
print("->", OUT)
