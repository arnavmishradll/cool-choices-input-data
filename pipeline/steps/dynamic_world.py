"""Update the 1 m land cover with Google Dynamic World, so it shows the ground as it is now.

Why: the 1 m land cover sources (UrbanWatch, C-CAP) are from 2014-2021. Dynamic World is current (2024-25) but
only 10 m, too coarse for SOLWEIG on its own. So the two are combined:

  1. download   Dynamic World yearly composites on the city's grid at 10 m, for the year of the city's 1 m
                land cover ("landcover_year" in cities.py) and for 2024 and 2025. A composite is the mean of
                every clear Sentinel-2 view's class probabilities, which is far less noisy than one image.
  2. change     A 10 m cell counts as changed only if 2024 and 2025 agree on a new class AND that class's
                probability rose by at least 15 points since the land cover year. One-year comparisons
                flicker too much to trust.
  3. fuse       Inside changed cells only, each 1 m pixel takes the new class if newer 1 m evidence agrees
                (NAIP NDVI below 0.2 = paved, above 0.3 = green; C-CAP 2020-22 impervious / water layers).
                Where there is no 1 m evidence, Dynamic World decides only if it is at least 60% confident.
                Building pixels never change: they come from the footprints and match the DSM.

Output in <output>/<city>/:
    <city>_landcover_fused.tif   the updated land cover (same classes and grid as <city>_landcover.tif)
    dynamic_world/dw_<year>.tif  the composites: bands 1-9 = probability x 100 for water, trees, grass,
                                 flooded vegetation, crops, shrub and scrub, built, bare, snow and ice;
                                 band 10 = number of clear views
    dynamic_world/dw_change.tif  band 1 = new class + 1 where changed (1 built, 2 tree, 3 low vegetation,
                                 4 bare, 5 water; 0 = unchanged), bands 2-6 = mean 2024/25 probability per class
    dynamic_world/fuse.json      how many pixels changed and why

Needs a Google Earth Engine account and Cloud project (README, step 3).
Run by hand:  python steps/dynamic_world.py atlanta --ee-project YOUR-PROJECT-ID
"""
import argparse
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import Affine

import build_solweig_inputs as B

# ---- settings -------------------------------------------------------------------------------------------
RECENT = [2024, 2025]  # the two "now" years; both must agree for a cell to count as changed
FIRST_YEAR = 2016      # Dynamic World starts mid-2015, so older land cover is compared with 2016
CHANGE_MIN = 15        # probability points the new class must gain
CONFIDENT = 60         # Dynamic World probability needed to change a pixel that has no 1 m evidence
RES = 10               # Dynamic World pixel size (m)
TILE = 1024            # pixels per Earth Engine request side
STEP = 4000            # 1 m block size when fusing (multiple of 10, so blocks line up with the 10 m grid)

DW_BANDS = ["water", "trees", "grass", "flooded_vegetation", "crops", "shrub_and_scrub", "built", "bare",
            "snow_and_ice"]
CLS = ["built", "tree", "low_veg", "bare", "water"]
GROUP = {"built": [6], "tree": [1], "low_veg": [2, 3, 4, 5], "bare": [7], "water": [0]}  # DW band indexes
PAVED, BUILDING, GRASS, BARE, WATER = B.PAVED, B.BUILDING, B.GRASS, B.BARE, B.WATER


def years(city):
    return sorted({max(FIRST_YEAR, B.CITIES[city]["landcover_year"]), *RECENT})


def grid_profile(grid, count):
    W, H = math.ceil(grid.width / RES), math.ceil(grid.height / RES)
    return dict(driver="GTiff", width=W, height=H, count=count, dtype="uint8", crs=grid.crs,
                transform=Affine(RES, 0, grid.x0, 0, -RES, grid.y1), tiled=True, blockxsize=256, blockysize=256,
                compress="deflate", predictor=2)


# ---- 1. download ----------------------------------------------------------------------------------------
def composite(ee, year, region):
    col = (ee.ImageCollection("GOOGLE/DYNAMICWORLD/V1").filterBounds(region)
           .filterDate(f"{year}-01-01", f"{year + 1}-01-01"))
    probs = col.select(DW_BANDS).mean().multiply(100).round()
    n = col.select("label").count().min(255)
    return probs.addBands(n.rename("n")).unmask(0).toUint8()


def fetch(ee, img, crs, x0, y0top, w, h):
    last = ""
    for attempt in range(6):
        try:
            if attempt and "memory" in last and w > 128:
                # too many overlapping scenes for one request: fetch the four quarters separately
                hw, hh = w // 2, h // 2
                out = np.zeros((len(DW_BANDS) + 1, h, w), np.uint8)
                for r, c, ww, hh_ in ((0, 0, hw, hh), (0, hw, w - hw, hh), (hh, 0, hw, h - hh), (hh, hw, w - hw, h - hh)):
                    out[:, r:r + hh_, c:c + ww] = fetch(ee, img, crs, x0 + c * RES, y0top - r * RES, ww, hh_)
                return out
            data = ee.data.computePixels({
                "expression": img, "fileFormat": "GEO_TIFF",
                "grid": {"dimensions": {"width": w, "height": h}, "crsCode": crs,
                         "affineTransform": {"scaleX": RES, "shearX": 0, "translateX": x0,
                                             "shearY": 0, "scaleY": -RES, "translateY": y0top}}})
            with MemoryFile(data) as mf, mf.open() as ds:
                return ds.read()
        except Exception as e:  # quota or dropped connection: back off and retry
            if attempt == 5:
                raise
            last = str(e)
            B.log(f"    retry ({e.__class__.__name__}: {last[:80]})")
            if "memory" not in last:
                time.sleep(15 * (attempt + 1))


def download(ee, city, year, out):
    g = B.city_grid(city)
    prof = grid_profile(g, len(DW_BANDS) + 1)
    W, H = prof["width"], prof["height"]
    region = ee.Geometry.Rectangle(list(g.lonlat), "EPSG:4326", False)
    img = composite(ee, year, region)
    tiles = [(r, c, min(TILE, H - r), min(TILE, W - c)) for r in range(0, H, TILE) for c in range(0, W, TILE)]
    arr = np.zeros((len(DW_BANDS) + 1, H, W), np.uint8)

    def one(t):
        r, c, h, w = t
        arr[:, r:r + h, c:c + w] = fetch(ee, img, f"EPSG:{g.epsg}", g.x0 + c * RES, g.y1 - r * RES, w, h)
    t0 = time.time()
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(one, tiles))
    with rasterio.open(out + ".part", "w", **prof) as ds:
        ds.write(arr)
        for i, b in enumerate(DW_BANDS + ["observations"], 1):
            ds.set_band_description(i, b)
    os.replace(out + ".part", out)
    seen = arr[-1][arr[-1] > 0]
    B.log(f"  Dynamic World {year}: {W} x {H} cells, median {int(np.median(seen)) if seen.size else 0} clear views, "
          f"{time.time() - t0:.0f} s")


# ---- 2. change ------------------------------------------------------------------------------------------
def dw_groups(path):
    """Grouped probabilities (5 classes), the most likely class, and which cells had any clear view."""
    with rasterio.open(path) as ds:
        a = ds.read().astype(np.int16)
    g = np.stack([a[GROUP[c]].sum(0) for c in CLS])
    return g, g.argmax(0), a[9] > 0


def change_map(city):
    d = os.path.join(B.city_dir(city), "dynamic_world")
    y0 = years(city)[0]
    p0, l0, ok0 = dw_groups(os.path.join(d, f"dw_{y0}.tif"))
    p1, l1, ok1 = dw_groups(os.path.join(d, f"dw_{RECENT[0]}.tif"))
    p2, l2, ok2 = dw_groups(os.path.join(d, f"dw_{RECENT[1]}.tif"))
    v = ok0 & ok1 & ok2
    new = l1
    rise = ((np.take_along_axis(p1, new[None], 0)[0] + np.take_along_axis(p2, new[None], 0)[0]) / 2
            - np.take_along_axis(p0, new[None], 0)[0])
    changed = v & (l1 == l2) & (l1 != l0) & (rise >= CHANGE_MIN)
    with rasterio.open(os.path.join(d, "dw_change.tif"), "w", **grid_profile(B.city_grid(city), 6)) as ds:
        ds.write(np.where(changed, l1 + 1, 0).astype(np.uint8), 1)
        ds.write(((p1 + p2) // 2).clip(0, 100).astype(np.uint8), [2, 3, 4, 5, 6])
    B.log(f"  change since {y0}: {changed.sum() / 1e4:.2f} km2 of 10 m cells flagged "
          f"({changed.sum() / max(1, v.sum()):.1%} of the grid)")


# ---- 3. fuse --------------------------------------------------------------------------------------------
def ccap_sources(city, grid):
    raw = os.path.join(B.city_dir(city), "raw", "landcover")
    out = []
    for spec in B.CITIES[city]["landcover"]:
        if spec["type"] == "ccap_initial":
            imp = os.path.join(raw, f"{spec['prefix']}_ccap_v2_hires_impervious.tif")
            wat = os.path.join(raw, f"{spec['prefix']}_ccap_v2_hires_water.tif")
            if os.path.exists(imp) and os.path.exists(wat):
                out.append(B.CcapInitialSource(imp, wat, grid, spec["name"]))
    return out


def fuse(city):
    t0 = time.time()
    cd = B.city_dir(city)
    d = os.path.join(cd, "dynamic_world")
    grid = B.city_grid(city)
    base = os.path.join(cd, f"{city}_landcover.tif")
    ndvi_path = os.path.join(cd, f"{city}_ndvi.tif")
    has_ndvi = os.path.exists(ndvi_path)
    ccap = ccap_sources(city, grid)
    with rasterio.open(os.path.join(d, "dw_change.tif")) as ds:
        ch = ds.read()
    out_path = os.path.join(cd, f"{city}_landcover_fused.tif")
    n = {"to_paved_evidence": 0, "to_paved_dw": 0, "to_grass_evidence": 0, "to_grass_dw": 0, "to_bare": 0,
         "to_water": 0, "pixels_in_changed_cells": 0}
    with rasterio.open(base) as src:
        prof = src.profile
    with rasterio.open(base) as src, rasterio.open(out_path + ".part", "w", **prof) as dst:
        for r0 in range(0, grid.height, STEP):
            for c0 in range(0, grid.width, STEP):
                h, w = min(STEP, grid.height - r0), min(STEP, grid.width - c0)
                win = rasterio.windows.Window(c0, r0, w, h)
                lc = src.read(1, window=win)
                sub = ch[:, r0 // 10:r0 // 10 + -(-h // 10), c0 // 10:c0 // 10 + -(-w // 10)]
                up = np.repeat(np.repeat(sub, 10, 1), 10, 2)[:, :h, :w]
                new, pb, pt, pl, pr, pw = up
                if new.any():
                    ev = np.zeros((h, w), np.uint8)
                    for s in ccap:
                        a = s.read(r0, c0, h, w)
                        if a is not None:
                            m = ev == 0
                            ev[m] = a[m]
                    paved_ev, green_ev = ev == PAVED, ev == GRASS
                    if has_ndvi:  # stored as NDVI x 100 + 100, 0 = no imagery
                        with rasterio.open(ndvi_path) as nds:
                            raw = nds.read(1, window=win).astype(np.int16)
                        paved_ev |= (raw > 0) & (raw - 100 < 20)
                        green_ev |= raw - 100 >= 30
                        ndvi_missing = raw == 0
                    free = lc != BUILDING
                    n["pixels_in_changed_cells"] += int((new > 0).sum())

                    # to built or bare: Dynamic World often calls new bright concrete "bare", so the two are
                    # handled together. 1 m evidence decides where it exists (pixels it shows as still green
                    # stay green); elsewhere the more likely of built / bare is used if together confident.
                    m = (np.isin(new, (1, 4)) & free & (lc == GRASS)) | ((new == 1) & free & (lc == BARE))
                    a = m & paved_ev
                    no_ev = m & ~paved_ev & ~green_ev & (ev == 0)
                    if has_ndvi:
                        no_ev &= ndvi_missing
                    b = no_ev & (pb + pr >= CONFIDENT) & (pb >= pr)
                    c = no_ev & (pb + pr >= CONFIDENT) & (pb < pr) & (lc == GRASS)
                    n["to_paved_evidence"] += int(a.sum()); n["to_paved_dw"] += int(b.sum()); n["to_bare"] += int(c.sum())
                    lc[a | b] = PAVED
                    lc[c] = BARE

                    # to vegetation
                    m = np.isin(new, (2, 3)) & free & np.isin(lc, (PAVED, BARE))
                    no_ev = m & ~paved_ev & ~green_ev & (ev == 0)
                    if has_ndvi:
                        no_ev &= ndvi_missing
                    a, b = m & green_ev, no_ev & (pt + pl >= CONFIDENT)
                    n["to_grass_evidence"] += int(a.sum()); n["to_grass_dw"] += int(b.sum())
                    lc[a | b] = GRASS

                    # to water
                    m = (new == 5) & free & (lc != WATER) & (pw >= CONFIDENT) & ((ev == WATER) | (ev == 0))
                    n["to_water"] += int(m.sum())
                    lc[m] = WATER
                dst.write(lc, 1, window=win)
    os.replace(out_path + ".part", out_path)
    total = sum(v for k, v in n.items() if k.startswith("to_"))
    res = {"city": city, "compared_with_year": years(city)[0], "recent_years": RECENT, **n,
           "pixels_changed": total, "km2_changed": round(total / 1e6, 3),
           "share_of_grid": round(total / (grid.width * grid.height), 5), "ndvi": has_ndvi,
           "ccap": [s.name for s in ccap]}
    json.dump(res, open(os.path.join(d, "fuse.json"), "w"), indent=1)
    B.log(f"  {city}: {total / 1e6:.2f} km2 of 1 m land cover updated ({res['share_of_grid']:.2%} of the grid), "
          f"{time.time() - t0:.0f} s -> {os.path.basename(out_path)}")
    return res


def run(city, project):
    import ee
    ee.Initialize(project=project)
    ee.data.setDeadline(300_000)  # a request stuck on a dropped connection fails and is retried
    d = os.path.join(B.city_dir(city), "dynamic_world")
    os.makedirs(d, exist_ok=True)
    for year in years(city):
        out = os.path.join(d, f"dw_{year}.tif")
        if os.path.exists(out):
            B.log(f"  Dynamic World {year} exists, skipping")
        else:
            B.log(f"  downloading Dynamic World {year}")
            download(ee, city, year, out)
    change_map(city)
    return fuse(city)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city")
    ap.add_argument("--ee-project", required=True, help="your Google Cloud project registered for Earth Engine")
    a = ap.parse_args()
    run(B.ALIASES.get(a.city, a.city), a.ee_project)
