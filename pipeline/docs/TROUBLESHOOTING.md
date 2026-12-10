# Troubleshooting

**First, run the same command again.** Most problems are dropped connections or a laptop that went to sleep. Every step continues where it stopped, and failed steps are retried 10 times on their own.

If it still fails, the error is in the last lines of the run and in `output\<city>\log.txt`. Find it below.

---

## Setup

**`py` is not recognized, or "No suitable Python runtime found"**
Install Python 3.12 from python.org (README step 1), ticking "Add python.exe to PATH". Open a **new** PowerShell window and check `py -3.12 --version`. On a Mac, use `python3.12 --version`.

**`pip install -r requirements.txt` fails**
- Upgrade pip first: `.venv\Scripts\python -m pip install --upgrade pip`, then install again.
- Make sure the `.venv` was made with Python 3.12 (`.venv\Scripts\python --version`). If not, delete the `.venv` folder and redo README step 2.
- Every package installs from ready-made "wheels". If pip tries to *compile* something (rasterio, GDAL), your Python version is too new for the pinned versions. Use Python 3.12.

**"Missing Python packages"**
You ran plain `python` instead of the project's environment. Use `.venv\Scripts\python get_city_data.py ...` from the `pipeline` folder.

## Earth Engine

**"No Earth Engine project given"**
Add `--ee-project YOUR-PROJECT-ID` once; it's remembered after that.

**"Earth Engine is not working with project ..."**
Check these in order:
1. Sign in again: `.venv\Scripts\earthengine authenticate`
2. Use the **project ID**, not the project name. The ID is all lowercase and may end in numbers. It's in the Google Cloud console's project picker.
3. The project must be **registered for Earth Engine**. Open https://code.earthengine.google.com/register with the same Google account and register the project for noncommercial use.
4. The **Earth Engine API** must be enabled for the project. In https://console.cloud.google.com, choose the project, go to "APIs & Services", and enable "Google Earth Engine API".

**"Too many requests" or quota errors in step 6**
Earth Engine limits how fast you can download. The step backs off and retries on its own. If it gives up, wait 10 minutes and run the command again; finished years are kept.

## While it runs

**It stopped while I was away**
Run the same command again. Windows is asked not to sleep while it runs, but closing the lid still sleeps the laptop. On a Mac, run it as `caffeinate -i .venv/bin/python get_city_data.py ...` to stay awake.

**HTTP 403, 429, 500 or 503, or "Connection reset"**
These come from the data servers (USGS, NOAA, Google Drive, Planetary Computer) and are retried on their own. Only act if one keeps failing for more than an hour: check your internet, or try `--workers 6`.

**UrbanWatch download fails ("quota exceeded", or a web page instead of a .tif)**
Google Drive limits how often a public file can be downloaded per day. Wait a few hours and run again.

**Out of disk space**
- A whole city needs 50–200 GB; `--estimate` gives the size first.
- To continue on a bigger drive, move the city's folder there, then run with `--output E:\new_folder`. Progress moves with it.
- The lidar working files sit in `~\solweig_work\<city>\` when the output is on another drive, so check that drive's free space too.
- `raw\` can be deleted once a city is finished.

**MemoryError, or the computer becomes very slow**
Run with `--workers 6` (or 4). Close other big programs. 16 GB of RAM is comfortable; 8 GB works with fewer workers.

**"The process cannot access the file because it is being used by another process"**
A raster is open in QGIS (or another program) while a step tries to edit it. Close it in QGIS and run again.

**The lidar step says it has thousands of chunks to fetch**
That's normal for a city: each chunk is a small piece of the point cloud. The count of finished chunks is saved, so a restart doesn't repeat them.

## Results look wrong

Look at `output\<city>\<city>_preview.png` and `summary.json`, then see [ADD_A_CITY.md](ADD_A_CITY.md), "Special cases". It covers towers cut off at one height, missing roofs, roofs under trees and empty canopy.

**The lidar canopy changed between two runs of the same city**
NAIP published a newer photo in between, and the canopy cleanup uses the newest one. Set `"naip_year": 2023` (for example) for the city in `cities.py` to keep the same photo.

## Redoing a step

Finished steps are recorded in `output\<city>\progress\`, and outputs that already exist are skipped.

- **Redo the Dynamic World update** (for example after changing a threshold): delete `progress\6_Dynamic_World.done` and `progress\7_finish.done`, then run again. Downloaded years are kept.
- **Redo the preview and styles:** delete `progress\7_finish.done`.
- **Start a city over:** delete the whole city folder. You can keep `raw\` to save re-downloading the DEM and land cover. The lidar is downloaded again either way.

Steps 2–5 edit the DSM and land cover in place, so don't redo them on their own: start the city over instead.

## Running one step by hand

Every script in `steps\` runs on its own. Read the top of the file for how. For example:

```
.venv\Scripts\python steps\build_solweig_inputs.py atlanta --steps dem --force
```

When run by hand, output goes to `pipeline\output\` unless you first set the folder with `$env:SOLWEIG_OUTPUT = "E:\solweig_data"`.
