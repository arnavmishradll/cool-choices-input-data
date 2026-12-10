# SOLWEIG input data pipeline (Cool Routes)

This folder makes the input rasters SOLWEIG needs for a US city, from free public data, with one command:

```
python get_city_data.py atlanta
```

You get these files, all on the same 1 m grid:

| File | What it is | Made from |
|---|---|---|
| `atlanta_DEM.tif` | Bare-earth elevation (m) | USGS 3DEP 1 m DEM |
| `atlanta_DSM.tif` | Ground plus buildings, no trees (m) | DEM + lidar roof heights inside building footprints |
| `atlanta_landcover_fused.tif` | Land cover: 1 paved, 2 building, 5 grass, 6 bare soil, 7 water | 1 m UrbanWatch / NOAA C-CAP, updated to 2024–25 with Google Dynamic World |
| `atlanta_CDSM_lidar.tif` | Tree canopy height above ground (m), **measured** | Lidar vegetation returns, cleaned with NAIP aerial photos |
| `atlanta_CDSM.tif` | Tree canopy height above ground (m), **modelled** | Meta / WRI Canopy Height v2 (for comparison) |

13 cities are already set up and were built in full: Atlanta, Austin, Boulder, Dallas, Denver, Houston, Los Angeles, Miami, New York, Philadelphia, San Francisco, Seattle, Tucson. Chicago is also set up, as a worked example of adding a city; so far only its 2 × 2 km test area has been run. To add another city, `add_city.py` finds the data for you; see [docs/ADD_A_CITY.md](docs/ADD_A_CITY.md).

> **New here? Do the setup once (about 30 minutes), run the 2 × 2 km test (about 5–15 minutes), then run a whole city.**

---

## Before you start

- **A computer with space.** The test needs about 2 GB. A whole city needs 50–200 GB (Houston is the largest) and takes from a few hours to a day, mostly downloading lidar. An external drive is fine for the output.
- **A Google account** for Earth Engine (free for research and teaching). It's used for the Dynamic World land cover update.
- **No other accounts.** Everything else downloads anonymously.

Commands below are for **Windows PowerShell**. On a Mac or Linux, use `python3.12` instead of `py -3.12`, and `.venv/bin/` instead of `.venv\Scripts\`.

---

## Setup (once)

### Step 1: Install Python and Git

- **Python 3.12**: https://www.python.org/downloads/release/python-31210/ (scroll down to "Windows installer (64-bit)"). Tick **"Add python.exe to PATH"** in the installer. Use 3.12 even if you have a newer Python: it's the version the packages are tested with. Several versions can live side by side.
- **Git**: https://git-scm.com/downloads

Check both in a new PowerShell window:

```
py -3.12 --version
git --version
```

### Step 2: Get the code and install the packages

```
git clone --depth 1 https://github.com/arnavmishradll/cool-choices-input-data.git
cd cool-choices-input-data\pipeline
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

The clone takes a few minutes (the repository also holds the presentation website). `.venv` is a private Python environment for this project, so nothing clashes with other projects. **From now on, always run commands from the `pipeline` folder.**

### Step 3: Set up Google Earth Engine

1. Go to https://code.earthengine.google.com/register and sign in with your Google account.
2. Choose **unpaid / noncommercial use** (academic research), then **create a new Google Cloud project**. Give it a name such as `noheat-yourname`.
3. Write down the **project ID** it shows (for example `noheat-yourname` or `noheat-yourname-123456`).
4. Sign in from your computer. This opens a browser window; allow access:
   ```
   .venv\Scripts\earthengine authenticate
   ```

Google changes the wording of these pages now and then. If you get stuck, see "Earth Engine" in [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

---

## Get the data for a city

### First, the 2 × 2 km test (about 5–15 minutes)

```
.venv\Scripts\python get_city_data.py atlanta --test --ee-project YOUR-PROJECT-ID
```

This runs every step on a small square around downtown. When it finishes, open `output\atlanta_test\atlanta_test_preview.png`. You should see terrain, buildings, land cover and trees like the [example below](#what-the-preview-should-look-like). If it works, your setup is right.

Your project ID is remembered (in `my_settings.json`), so you only type `--ee-project` the first time.

### Then a whole city

```
.venv\Scripts\python get_city_data.py atlanta
```

To put the output on an external drive (remembered after the first time):

```
.venv\Scripts\python get_city_data.py houston --output E:\solweig_data
```

To see how big a city is before starting:

```
.venv\Scripts\python get_city_data.py houston --estimate
```

**You can stop it any time.** Ctrl+C, closing the laptop and losing Wi-Fi are all fine. Run the same command again: finished steps are skipped and downloads pick up where they stopped. Network errors are retried automatically. While it runs, Windows is told not to go to sleep on its own.

Other useful options: `--list` shows every city, and `--workers 6` uses fewer parallel downloads on slow Wi-Fi.

---

## What you get

Everything for a city goes in `output\<city>\`:

```
output\atlanta\
  atlanta_DEM.tif               <- give these five to SOLWEIG
  atlanta_DSM.tif
  atlanta_landcover_fused.tif
  atlanta_CDSM_lidar.tif        <- default tree canopy
  atlanta_CDSM.tif              <- Meta canopy, to compare with
  atlanta_preview.png           <- look at this first
  FILES.txt                     <- which file is which
  summary.json                  <- what each step did (sources used, pixel counts, fixes)
  log.txt                       <- everything printed during the run
  atlanta_landcover.tif         <- land cover before the Dynamic World update
  atlanta_ndvi.tif              <- NAIP vegetation index, used to clean the canopy
  dynamic_world\                <- Dynamic World downloads and change map
  raw\                          <- downloaded source data (delete it once you're happy)
  progress\                     <- which steps are finished
```

**Grid:** every raster is a GeoTIFF with 1 m pixels in the city's UTM zone (NAD83, for example EPSG:26916 for Atlanta). It covers the city boundary's bounding box plus 500 m, so buildings and trees just outside the city still cast shade. The rasters are not clipped to the boundary.

**Which canopy?** Use `CDSM_lidar` by default: it's measured. Meta's `CDSM` is a model from imagery; it's useful for comparison and fills places the lidar doesn't cover.

**Opening in QGIS:** drag the `.tif` files into QGIS. Colour styles load automatically, and zoomed-out views are built in so whole cities draw quickly.

**Weather is not included.** SOLWEIG also needs a weather file for the day you model. That comes from the modelling step, not this pipeline.

### What the preview should look like

The top row is the whole grid; the bottom row zooms into 1.4 km downtown. Check that buildings show up in the DSM, the land cover has buildings (red), roads (grey) and green space, and the lidar canopy shows individual trees.

![Preview of the Atlanta test area](docs/example_preview.png)

---

## How it works

`get_city_data.py` runs seven steps in order. Each step's script is in `steps\`:

| # | Step | Script | What it does |
|---|---|---|---|
| 1 | build | `build_solweig_inputs.py` | Downloads the DEM, Overture building footprints, lidar, land cover and Meta canopy; builds the DSM and the 1 m land cover |
| 2 | extra buildings | `extra_buildings.py` | Adds buildings Overture is missing, from Microsoft's footprints |
| 3 | flat footprints | `fix_flat_footprints.py` | Gives a height to footprints the lidar shows as flat (built after the lidar flight) |
| 4 | lidar canopy | `build_solweig_inputs.py` | Tree heights from lidar, kept only where NAIP shows living vegetation |
| 5 | roofs under trees | `roofs_under_canopy.py` | Only for cities that need it (Atlanta): recovers roofs hidden under tree canopy |
| 6 | Dynamic World | `dynamic_world.py` | Updates the land cover to 2024–25 where the ground has changed |
| 7 | finish | `finish.py` | QGIS overviews and styles, preview picture, FILES.txt |

[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) explains each step, the data sources and the choices behind them.

## Folder map

```
pipeline\
  README.md            this guide
  get_city_data.py     the one command you run
  add_city.py          set up a new city (finds its DEM, lidar and land cover)
  cities.py            settings for each city (edit to add a city)
  requirements.txt     Python packages
  boundaries\          city boundary files (GeoJSON, UTM)
  steps\               the seven steps
  docs\
    HOW_IT_WORKS.md    every step and data source explained
    ADD_A_CITY.md      set up a new city
    TROUBLESHOOTING.md common problems and fixes
  output\              your results (not saved to git)
```

## Help

- Something went wrong: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md). The last lines of `output\<city>\log.txt` usually say what happened.
- Results for all 13 cities, with validation against 55 landmarks and 172 tall buildings, are in the slideshow: https://arnavmishradll.github.io/cool-choices-input-data/
