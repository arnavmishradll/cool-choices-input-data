# How the pipeline works

This page explains what each step does and why, so you can trust the output, fix problems and change things. For setup and running, see the [README](../README.md).

## The big picture

SOLWEIG computes shade and heat at street level. It needs four rasters on one grid:

| Raster | Question it answers | Our source |
|---|---|---|
| **DEM** | How high is the ground? | USGS 3DEP 1 m DEM |
| **DSM** | How high are the ground plus buildings? | DEM + lidar roofs inside building footprints |
| **Land cover** | Is each pixel paved, building, grass, bare soil or water? | 1 m UrbanWatch / NOAA C-CAP, updated with Dynamic World |
| **CDSM** | How tall are the trees? | Lidar (default) or Meta's canopy model |

**One grid for everything.** All rasters use 1 m pixels in the city's UTM zone (NAD83). The grid covers the boundary's bounding box plus 500 m, so shade from just outside the city still counts. 1 m matters: street trees are a few metres wide. In our San Francisco test, a 10 m tree map lost a third of the street trees' cooling and a 30 m map lost 89%.

**Everything is resumable.** Every download and output is written to a temporary name and renamed only when complete. Every step skips work that already exists, and the lidar step records which pieces it has finished. That's why you can stop and restart at any time.

---

## Step 1: build (`steps/build_solweig_inputs.py`)

Step 1 has several parts, run in this order.

### DEM: bare ground

- **Source:** USGS 3DEP 1 m DEM tiles, read from the public USGS bucket. Each city lists its DEM projects in `cities.py`, best first.
- Each 10 km tile comes from the first project that has it. Holes are then filled from the other projects.
- Any remaining holes are filled from the USGS ~10 m seamless DEM, which is exactly 0 m over open water. Anything still empty (open ocean) is set to 0 m, so SOLWEIG never sees a hole.

### Building footprints

- **Source:** [Overture Maps](https://overturemaps.org/) buildings (newest release), queried with DuckDB straight from Overture's public cloud storage.
- Overture merges OpenStreetMap with Microsoft's and Google's machine-learned footprints. Some footprints also have a height or a floor count.
- Saved as `raw/buildings_overture.parquet`. Footprints decide where buildings are in both the DSM and the land cover, so the two always agree.

### Lidar: measured heights

- **Source:** USGS 3DEP lidar point clouds (EPT format), or NOAA lidar (COPC format) for Miami, New York and Philadelphia.
- The pipeline streams only the parts of the point cloud that cover the grid, at about 1 m point spacing. It never downloads whole survey files.
- For every 1 m cell it keeps three things in working files:
  - the **highest non-vegetation return**, which is the roof;
  - the **highest vegetation return**, which is the tree canopy;
  - whether the cell had **any return at all**, i.e. it's inside the survey.
- Returns dropped: vegetation (classes 3–5) for roofs; noise (7, 18); bathymetry (40–45). Anything higher above ground than the city's `max_height` is treated as noise.
- These working files are large (about 9 bytes per pixel). If the output folder is on a different drive from your home folder, they go to `~/solweig_work/<city>/` on the faster internal drive. They are deleted after step 4.

### DSM: ground plus buildings

- Outside footprints, DSM = DEM.
- Inside footprints, DSM = the lidar roof.
- A roof cell with no lidar point takes the nearest roof point of the same footprint, up to 30 m away.
- **Cleaning:**
  - roof cells more than 20 m above all their neighbours are spikes and are removed;
  - narrow features less than 5 m wide that rise more than 15 m (birds, cranes, masts) are removed.

### Land cover (1 m)

- **Sources**, in the order listed for the city: each pixel takes the first source that has data.
  - [UrbanWatch](https://urbanwatch.charlotte.edu/): 1 m, 2014–2017, 22 US cities, downloaded from its public Google Drive folders;
  - NOAA C-CAP high-resolution: 1 m, 2020–2022, by state;
  - ESA WorldCover: 10 m, 2021, worldwide, always last.
- **Classes** (UMEP / SOLWEIG codes): 1 paved, 2 building, 5 grass, 6 bare soil, 7 water.
  - **Trees become 5 (grass):** the ground under a tree is a surface, and the tree itself is in the CDSM. This is the usual UMEP practice. To change it, edit `TREE_CLASS` at the top of the build script.
- **Adjustments:**
  - buildings are exactly the footprints, and "building" pixels in the source outside any footprint become paved, so land cover always matches the DSM;
  - pixels where the DEM is exactly 0 m become water;
  - anything still empty becomes grass.

### Meta canopy (`<city>_CDSM.tif`)

- **Source:** Meta / WRI Global Canopy Height v2, about 1 m, a model trained on satellite and aerial imagery.
- Resampled to the grid and set to 0 on buildings and water.

### NDVI (`<city>_ndvi.tif`)

- **Source:** the newest NAIP aerial photo (0.3–0.6 m, red and near-infrared), from Microsoft's Planetary Computer. No account is needed.
- When NAIP publishes a new year, a re-run uses the new photo, so the lidar canopy can shift a little. To keep a city on one photo year, set `"naip_year"` in `cities.py`.
- NDVI is high on living plants and low on roofs, roads and poles. Step 4 and step 6 use it.
- Stored as NDVI × 100 + 100, with 0 meaning no photo.

---

## Step 2: extra buildings (`steps/extra_buildings.py`)

Overture misses some buildings that [Microsoft's Global ML Building Footprints](https://github.com/microsoft/GlobalMLBuildingFootprints) has. A Microsoft footprint is added if all three hold:
- it is at least 40 m²;
- less than 20% of it overlaps Overture;
- it has Microsoft's estimated height.

The height requirement is there because, in photo checks, height-less ones were mostly construction sites and parking lots.

Where an added building has no building in the DSM yet: DSM = DEM + Microsoft's height, land cover = building, Meta canopy = 0.

## Step 3: flat footprints (`steps/fix_flat_footprints.py`)

**Problem:** some footprints have no roof in the lidar. Usually they were built after the lidar flight (lidar is from 2017–2023). Sometimes the footprint is wrong.

A footprint counts as **flat** if at least 80% of its pixels are less than 1 m above ground. A flat footprint gets a height from, in order:
1. Overture's height (or 3 m per floor);
2. the height of overlapping Microsoft footprints;
3. for house-sized footprints (40–2,000 m²), the city's typical house height: the median lidar height of 100–400 m² buildings. In Houston photo checks, 18 of 20 such footprints were real houses in new subdivisions.

Flat footprints with no height source (slivers, empty lots) become paved. `summary.json` records how many of each.

## Step 4: lidar canopy (`<city>_CDSM_lidar.tif`)

Tree height = highest vegetation return − DEM, then cleaned:
- kept only where NAIP shows living vegetation (NDVI above 0.12). This removes most poles, wires and roof edges the survey filed as vegetation;
- removed:
  - buildings plus 2 m around them;
  - water;
  - anything above 35 m;
  - spikes more than 4 m above their neighbours;
  - features thinner than 3 m (wires, poles, wall edges);
  - crowns smaller than 6 m²;
- gaps inside crowns are closed and the surface is lightly smoothed;
- where there's no lidar within 15 m (outside the survey), Meta's canopy fills in.

This runs after steps 2 and 3 on purpose, so the canopy is cleared from every building those steps added.

**Known limit:** lidar crowns look about 1 m too narrow. In NAIP, the first metre around a crown is mostly vegetation. The Cool Routes prototype has an option to grow crowns by 1 m.

## Step 5: roofs under trees (`steps/roofs_under_canopy.py`)

Only for cities with `"roofs_under_canopy": True` in `cities.py`, which is just Atlanta today.

- **Problem:** the 2018 Georgia survey filed laser returns that went through trees and hit a roof as *vegetation*. Step 1 ignores vegetation inside footprints, so those roofs vanished. In Atlanta, 71,693 footprints looked flat, and 107 of 120 sampled were under trees.
- **Fix:** under a canopy, the lowest vegetation-class last return is usually the roof.
  - Roof cells take that return if it is within 3 m of their filled height.
  - A flat footprint takes it as its roof if three things hold:
    - the returns cover at least 40% of it;
    - they sit at one level (interquartile range up to 2 m);
    - the footprint is at most 2,000 m².
- **Result in Atlanta:** 21,220 buildings recovered. On 2.2 million test cells, the median error against real roof returns was +0.11 m.
- The rasters from before this step are kept in `before_roof_fix/`.

**Should another city use it?** Probably, if that city's QA shows many flat footprints under trees. Look at the preview, or count flat footprints in `summary.json`. It re-downloads the lidar under footprints, so it adds time.

## Step 6: Dynamic World (`steps/dynamic_world.py`)

**Problem:** the 1 m land cover is old. UrbanWatch is from 2014–17, and cities have built a lot since. [Google Dynamic World](https://dynamicworld.app/) is current, but only 10 m. That's too coarse to use on its own: it calls yards, sidewalks and street trees "built".

So the two are combined:

1. **Download.** Dynamic World yearly composites at 10 m on the city's grid, for the land cover year (`landcover_year` in `cities.py`, at least 2016) and for 2024 and 2025. A composite is the mean of every clear Sentinel-2 view's class probabilities, which is much steadier than one image. This step uses Earth Engine.
2. **Where did the ground change?** A 10 m cell counts as changed only if two things hold:
   - 2024 and 2025 agree on a new class;
   - that class's probability rose at least 15 points.

   One-year comparisons flicker too much to trust.
3. **Which 1 m pixels change?** Only inside changed cells:
   - a pixel takes the new class if **newer 1 m evidence agrees**: NAIP NDVI below 0.2 means paved and above 0.3 means green, and C-CAP 2020–22 impervious and water layers are used where they exist;
   - it keeps its class if the evidence disagrees;
   - where there's no 1 m evidence, Dynamic World decides only if it is at least 60% confident;
   - building pixels never change, because they come from footprints and must match the DSM.

Output: `<city>_landcover_fused.tif`. Across our 13 cities this updated 241 km², almost all decided pixel by pixel where NAIP NDVI exists. The 15-point and 60% thresholds are sensible defaults, not tuned. They're set at the top of `dynamic_world.py`.

## Step 7: finish (`steps/finish.py`)

- **Overviews:** zoomed-out copies inside each GeoTIFF so QGIS draws a city quickly.
- **Compact:** rewrites rasters the fix-up steps patched in place. Patching leaves dead space in compressed files. Every copy is compared block by block before it replaces the original.
- **QGIS styles:** a `.qml` file next to each raster.
- **Preview** (`<city>_preview.png`) and **FILES.txt**.

---

## Data sources

| Data | Provider | Resolution, date | Access |
|---|---|---|---|
| DEM | USGS 3DEP | 1 m, survey years vary | public bucket |
| Lidar | USGS 3DEP (EPT), NOAA Digital Coast (COPC) | 0.5–1.3 m spacing, 2017–2023 | public buckets |
| Building footprints | Overture Maps | newest release | public bucket (DuckDB) |
| Extra footprints | Microsoft Global ML Building Footprints | — | public download |
| Land cover | UrbanWatch | 1 m, 2014–2017 | public Google Drive |
| Land cover | NOAA C-CAP high-resolution | 1 m, 2020–2022 | public bucket |
| Land cover | ESA WorldCover | 10 m, 2021 | public bucket |
| Land cover update | Google Dynamic World | 10 m, 2016–2025 | Earth Engine (account) |
| Canopy model | Meta / WRI Canopy Height v2 | ~1 m | public bucket |
| Aerial photos (NDVI) | USDA NAIP via Microsoft Planetary Computer | 0.3–0.6 m, newest | public API |

Each city's exact projects are in `cities.py`. What was used for a run is recorded in `output/<city>/summary.json`.

## Known limitations

- **Dates differ between layers.** Lidar is 2017–2023, footprints are current, and land cover is 2014–2025. Buildings built after the lidar flight get estimated heights (step 3).
- **Cities with no 1 m land cover:** Tucson, Austin and most of Boulder use WorldCover at 10 m, with 1 m buildings from footprints. In those cities the land cover edges are blocky.
- **Lidar canopy is about 1 m narrow** at crown edges (step 4).
- **Dynamic World thresholds** were chosen, not tuned against hand labels (step 6).
- **No weather.** SOLWEIG's weather file is made separately.

The slideshow documents the checks behind all this: 55 landmarks, 172 tall buildings, canopy comparisons and the Dynamic World analysis. https://arnavmishradll.github.io/cool-choices-input-data/
