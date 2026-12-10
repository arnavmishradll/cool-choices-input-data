"""Last step: make the finished rasters easy to open and check.

  1. overviews   adds zoomed-out copies inside each GeoTIFF so QGIS draws a whole city quickly
  2. compact     rewrites rasters that earlier steps patched in place (patching leaves dead space in the file);
                 every copy is compared block by block with the original before it replaces it
  3. styles      writes a QGIS colour style (.qml) next to each raster; QGIS loads it automatically
  4. preview     <city>_preview.png: every layer for the whole grid and a 1.4 km zoom, to eyeball problems
  5. FILES.txt   lists which files to give SOLWEIG

Run by hand:  python steps/finish.py atlanta
"""
import json
import os
import sys

import matplotlib
import numpy as np
import rasterio
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch, Rectangle
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.shutil import copy as rcopy
from rasterio.windows import from_bounds

import build_solweig_inputs as B

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# layer name -> how to shrink it for overviews (nearest keeps land cover classes whole numbers)
LAYERS = {"DEM": Resampling.average, "DSM": Resampling.average, "landcover": Resampling.nearest,
          "landcover_fused": Resampling.nearest, "CDSM": Resampling.average, "CDSM_lidar": Resampling.average}
PATCHED = ("DSM", "landcover", "CDSM", "CDSM_lidar")  # rasters the fix-up steps edit in place
LC = {1: ("#9e9e9e", "Paved"), 2: ("#d7301f", "Building"), 5: ("#78c679", "Grass / ground under trees"),
      6: ("#d9b38c", "Bare soil"), 7: ("#2b8cbe", "Water")}


def path(city, layer):
    return os.path.join(B.city_dir(city), f"{city}_{layer}.tif")


# ---- 1. overviews ---------------------------------------------------------------------------------------
def overviews(city):
    for layer, rs in LAYERS.items():
        p = path(city, layer)
        if not os.path.exists(p):
            continue
        with rasterio.open(p) as ds:
            if ds.overviews(1):
                continue
            size = max(ds.width, ds.height)
        factors, f = [], 2
        while size / f >= 256:
            factors.append(f)
            f *= 2
        if not factors:
            continue
        with rasterio.Env(COMPRESS_OVERVIEW="DEFLATE", PREDICTOR_OVERVIEW=2 if "landcover" in layer else 3,
                          BIGTIFF_OVERVIEW="YES", GDAL_NUM_THREADS="ALL_CPUS", GDAL_CACHEMAX=2048):
            with rasterio.open(p, "r+") as ds:
                ds.build_overviews(factors, rs)
                ds.update_tags(ns="rio_overview", resampling=rs.name)
        B.log(f"  {layer}: overviews added")


# ---- 2. compact -----------------------------------------------------------------------------------------
def compact(p):
    tmp = p[:-4] + "_compact.tif"
    with rasterio.open(p) as src:
        pred = 3 if src.dtypes[0] == "float32" else 2
    with rasterio.Env(GDAL_NUM_THREADS="ALL_CPUS", GDAL_CACHEMAX=2048):
        rcopy(p, tmp, driver="GTiff", tiled=True, blockxsize=512, blockysize=512, compress="deflate",
              predictor=pred, BIGTIFF="YES", COPY_SRC_OVERVIEWS="YES", NUM_THREADS="ALL_CPUS")
        with rasterio.open(p) as a, rasterio.open(tmp) as b:
            assert a.shape == b.shape and a.overviews(1) == b.overviews(1)
            for _, win in a.block_windows(1):
                if not np.array_equal(a.read(1, window=win), b.read(1, window=win), equal_nan=True):
                    raise RuntimeError(f"compacted copy differs from {p} at {win}")
    before, after = os.path.getsize(p), os.path.getsize(tmp)
    os.replace(tmp, p)
    B.log(f"  {os.path.basename(p)}: {before / 1e9:.2f} -> {after / 1e9:.2f} GB")


# ---- 3. QGIS styles -------------------------------------------------------------------------------------
def ramp(lo, hi, colors, unit):
    items = "".join(f'<item value="{lo + (hi - lo) * i / (len(colors) - 1):.2f}" color="{c}" alpha="255" '
                    f'label="{lo + (hi - lo) * i / (len(colors) - 1):.0f} {unit}"/>' for i, c in enumerate(colors))
    return (f'<rasterrenderer type="singlebandpseudocolor" band="1" opacity="1" classificationMin="{lo:.2f}" '
            f'classificationMax="{hi:.2f}"><rastershader><colorrampshader colorRampType="INTERPOLATED" '
            f'classificationMode="1" clip="0">{items}</colorrampshader></rastershader></rasterrenderer>')


def styles(city):
    terrain = ["#2b83ba", "#abdda4", "#ffffbf", "#fdae61", "#d7191c", "#7f3b08"]
    greens = ["#f7fcf5", "#c7e9c0", "#74c476", "#238b45", "#00441b"]
    with rasterio.open(path(city, "DEM")) as d:
        f = max(1, min(d.width, d.height) // 2000)
        a = d.read(1, out_shape=(d.height // f, d.width // f), masked=True).compressed()
    lo, hi = np.percentile(a[np.isfinite(a)], [1, 99.5])
    pal = "".join(f'<paletteEntry value="{v}" color="{c}" alpha="255" label="{l}"/>' for v, (c, l) in LC.items())
    renderers = {"DEM": ramp(lo, hi, terrain, "m"), "DSM": ramp(lo, hi + 60, terrain, "m"),
                 "CDSM": ramp(0, 30, greens, "m"), "CDSM_lidar": ramp(0, 30, greens, "m"),
                 "landcover": f'<rasterrenderer type="paletted" band="1" opacity="1"><colorPalette>{pal}</colorPalette></rasterrenderer>'}
    renderers["landcover_fused"] = renderers["landcover"]
    for layer, r in renderers.items():
        if os.path.exists(path(city, layer)):
            with open(path(city, layer)[:-4] + ".qml", "w", encoding="utf-8") as fh:
                fh.write(f'<!DOCTYPE qgis><qgis version="3.28"><pipe>{r}</pipe></qgis>\n')


# ---- 4. preview -----------------------------------------------------------------------------------------
def preview(city):
    cfg = B.CITIES[city]
    geom = json.load(open(B.boundary_path(city)))["features"][0]["geometry"]
    rings = ([np.array(p[0]) for p in geom["coordinates"]] if geom["type"] == "MultiPolygon"
             else [np.array(geom["coordinates"][0])])
    cols = ["#000000"] * 8
    for k, (c, _) in LC.items():
        cols[k] = c
    lc_cmap, lc_norm = ListedColormap(cols), BoundaryNorm(np.arange(-0.5, 8.5), 8)
    lc_layer = "landcover_fused" if os.path.exists(path(city, "landcover_fused")) else "landcover"
    panels = [("DEM", "DEM (bare earth)"), ("DSM", "DSM: building height above ground"),
              (lc_layer, "Land cover" + (" (Dynamic World update)" if lc_layer == "landcover_fused" else "")),
              ("CDSM_lidar", "Tree canopy height: lidar"), ("CDSM", "Tree canopy height: Meta")]
    panels = [p for p in panels if os.path.exists(path(city, p[0]))]
    with rasterio.open(path(city, "DEM")) as d:
        f = max(1, d.width // 1000)
        epsg = d.crs.to_epsg()
        dem_o = d.read(1, out_shape=(d.height // f, d.width // f), resampling=Resampling.average)
    lo, hi = np.percentile(dem_o, [1, 99])
    lat, lon, zname = cfg["center"]
    x, y = Transformer.from_crs(4326, epsg, always_xy=True).transform(lon, lat)
    half = 700
    with rasterio.open(path(city, "DEM")) as d:
        dem_zoom = d.read(1, window=from_bounds(x - half, y - half, x + half, y + half, d.transform))
    fig, ax = plt.subplots(2, len(panels), figsize=(5.4 * len(panels), 11.5), squeeze=False)
    for i, (layer, title) in enumerate(panels):
        with rasterio.open(path(city, layer)) as d:
            rs = Resampling.nearest if "landcover" in layer else Resampling.average
            o = d.read(1, out_shape=(d.height // f, d.width // f), resampling=rs)
            ext = (d.bounds.left, d.bounds.right, d.bounds.bottom, d.bounds.top)
            a = d.read(1, window=from_bounds(x - half, y - half, x + half, y + half, d.transform))
            shape = d.shape
        if "landcover" in layer:
            kw, label = dict(cmap=lc_cmap, norm=lc_norm, interpolation="nearest"), None
            full_kw = zoom_kw = kw
        elif layer == "DEM":
            full_kw = zoom_kw = dict(cmap="terrain", vmin=lo, vmax=hi)
            label = "Elevation (m)"
        elif layer == "DSM":  # show height above ground so the skyline is readable
            o, a = o - dem_o, a - dem_zoom
            full_kw = dict(cmap="magma", vmin=0, vmax=40)
            zoom_kw = dict(cmap="magma", vmin=0, vmax=max(50, float(np.percentile(a, 99.9))))
            label = "Height above ground (m)"
        else:
            full_kw = zoom_kw = dict(cmap="Greens", vmin=0, vmax=20)
            label = "Tree height (m)"
        ax[0, i].imshow(o, extent=ext, **full_kw)
        for r in rings:
            ax[0, i].plot(r[:, 0], r[:, 1], color="white" if layer == "DSM" else "black", lw=0.7)
        ax[0, i].add_patch(Rectangle((x - half, y - half), 2 * half, 2 * half, fill=False, ec="cyan", lw=1.5))
        ax[0, i].set_title(f"{title}\nwhole grid", fontsize=11)
        im = ax[1, i].imshow(a, extent=(x - half, x + half, y - half, y + half), **zoom_kw)
        ax[1, i].set_title(f"{title}\n{zname}, 1.4 km", fontsize=11)
        for a_ in ax[:, i]:
            a_.set_xticks([]); a_.set_yticks([])
        if label is None:
            ax[1, i].legend(handles=[Patch(color=c, label=f"{k} {l}") for k, (c, l) in LC.items()],
                            loc="lower left", fontsize=8, framealpha=0.9)
        else:
            plt.colorbar(im, ax=ax[1, i], fraction=0.046, label=label)
    fig.suptitle(f"{city.replace('_', ' ').title()}: SOLWEIG inputs at 1 m, EPSG:{epsg}, {shape[1]:,} x {shape[0]:,} px "
                 "(line = boundary, cyan box = zoom below)", fontsize=14)
    plt.tight_layout()
    out = os.path.join(B.city_dir(city), f"{city}_preview.png")
    plt.savefig(out, dpi=70)
    plt.close(fig)
    B.log(f"  preview: {out}")


# ---- 5. FILES.txt ---------------------------------------------------------------------------------------
FILES = """Files for SOLWEIG in this folder (all on the same 1 m grid, EPSG:{epsg}, {w:,} x {h:,} pixels)

  {c}_DEM.tif               DEM: bare-earth elevation (m)
  {c}_DSM.tif               DSM: ground plus buildings, no trees (m)
  {c}_landcover_fused.tif   land cover to use: 1 m sources updated with Dynamic World 2024-25
                            (1 paved, 2 building, 5 grass and ground under trees, 6 bare soil, 7 water)
  {c}_CDSM_lidar.tif        tree canopy height above ground (m), measured by lidar  <- default canopy
  {c}_CDSM.tif              tree canopy height above ground (m), Meta's model from imagery (for comparison)

Other files
  {c}_landcover.tif         land cover before the Dynamic World update
  {c}_ndvi.tif              NAIP vegetation index (NDVI x 100 + 100; 0 = no photo), used to clean the canopy
  {c}_preview.png           picture of every layer: look at it first
  *.qml                     QGIS colour styles (loaded automatically)
  summary.json              what every step did (sources, pixel counts, fixes)
  dynamic_world/            Dynamic World composites and change map
  raw/                      downloaded source data (safe to delete once you are happy with the rasters)
"""


def files_txt(city):
    g = B.city_grid(city)
    with open(os.path.join(B.city_dir(city), "FILES.txt"), "w", encoding="utf-8") as f:
        f.write(FILES.format(c=city, epsg=g.epsg, w=g.width, h=g.height))


def run(city):
    B.log(f"--- {city}: overviews"); overviews(city)
    B.log(f"--- {city}: compact patched rasters")
    for layer in PATCHED:
        if os.path.exists(path(city, layer)):
            compact(path(city, layer))
    B.log(f"--- {city}: QGIS styles"); styles(city)
    B.log(f"--- {city}: preview"); preview(city)
    files_txt(city)


if __name__ == "__main__":
    for c in sys.argv[1:]:
        run(B.ALIASES.get(c, c))
