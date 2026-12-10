# Adding a new city

There are four steps: get a boundary file, run `add_city.py`, check what it chose, then test. Most cities take 15–30 minutes before the real run.

## 1. Get the city boundary

You need the city's outline as a **GeoJSON** file. Any of these works:

- the city's open data portal (search "<city> city limits GeoJSON");
- the US Census **TIGER/Line "Places"** shapefile for the state (https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.html). In QGIS, select the city, then **Export → Save Selected Features As → GeoJSON**.

Any coordinate system is fine: `add_city.py` reprojects it. If the file has several pieces (islands, boroughs), they're merged.

## 2. Run `add_city.py`

From the `pipeline` folder:

```
.venv\Scripts\python add_city.py chicago path\to\chicago.geojson
```

The name must be lowercase with underscores, for example `washington_dc`. The helper then:

1. saves `boundaries\chicago.geojson` in the city's UTM zone;
2. searches the public catalogues for:
   - USGS 1 m DEM projects;
   - USGS 3DEP lidar surveys;
   - NOAA C-CAP 1 m land cover;
3. adds a `"chicago"` entry to `cities.py`, picking the newest lidar that covers the grid and the DEM closest to the lidar's year.

Useful options:

| Option | Use |
|---|---|
| `--center 41.8789,-87.6359` | Where the 2 × 2 km test area and the preview zoom go. Pick downtown. Default: the middle of the boundary. |
| `--urbanwatch FOLDER_ID --urbanwatch-year 2017` | If the city has UrbanWatch 1 m land cover (below). |
| `--dry-run` | Only print what it finds; changes no files. |

**Does the city have UrbanWatch?** UrbanWatch has 1 m land cover for 22 US cities: https://urbanwatch.charlotte.edu/. If yours is there, open its Google Drive link. The folder ID is the long code after `/folders/` in the address. UrbanWatch is the best land cover source, so use it when it exists.

## 3. Check the new entry in `cities.py`

Open `cities.py` and find your city at the end of `CITIES`. The top of `cities.py` explains every field. Check these:

- **`lidar`**:
  - Newest survey first.
  - Drop an old survey that overlaps a newer one. Every listed survey is read, and an old survey can bring back demolished buildings or felled trees.
  - Look the surveys up in the USGS Lidar Explorer to see their year and extent: https://apps.nationalmap.gov/lidar-explorer/
- **`dem`**: same year as the lidar if possible, so roofs sit on the right ground.
- **`max_height`**: a bit above the city's tallest building, measured from the ground. Lidar returns above it are treated as noise (birds, clouds).
- **`landcover`**: best source first; `worldcover` always last.
- **`landcover_year`**: the year of the first land cover source. Dynamic World measures change since that year.
- **`center`**: downtown, for the test and the preview.

## 4. Test, then run

```
.venv\Scripts\python get_city_data.py chicago --estimate
.venv\Scripts\python get_city_data.py chicago --test
```

`--estimate` prints the grid size and how much lidar will be downloaded. Then open `output\chicago_test\chicago_test_preview.png` and look for:

- **DSM:** buildings have heights, and towers look right. A tower cut flat at one height means the survey filed tall returns as noise: see `keep_high_noise` below.
- **Land cover:** buildings red, roads grey, parks green. Large blocks of one colour usually mean 10 m WorldCover, so look for a better source.
- **Lidar canopy:** individual trees, not stripes or empty areas. Empty means the lidar doesn't cover that area.
- **`summary.json`:** under `flat_footprints_fix`, a large number of flat footprints means newer buildings than the lidar, or roofs under trees (see below).

If the test looks right, run the whole city:

```
.venv\Scripts\python get_city_data.py chicago
```

### Worked example: Chicago

`add_city.py chicago chicago.geojson --center 41.8789,-87.6359` found:
- the 2017 Cook County, 2017 Indiana and 2022 north Illinois lidar surveys;
- the matching DEMs;
- C-CAP for Illinois, Indiana and Michigan.

It said the lidar covers 87% of the grid; the rest is Lake Michigan, so that's fine.

The `--test` preview looked right, but the DSM put Willis Tower at 362 m against a published roof of 442 m. That's the "towers cut off" case in the table below. Adding `"keep_high_noise": True` and raising `max_height` to 480 m brought it to 460 m: the roof plus rooftop equipment. The Chicago entry in `cities.py` shows the result.

**Always compare the tallest building with its published height.** It's the quickest check that the lidar settings are right.

## Special cases (settings in `cities.py`)

| Problem you see | Setting | Example |
|---|---|---|
| Tall towers cut off at one height (the survey filed tower tops as "high noise") | `"keep_high_noise": True` | Dallas, Tucson |
| Tower roofs missing (the survey filed tall roofs as vegetation) | `"veg_roofs_above_m": 38.0` | Atlanta |
| Many footprints flat under trees | `"roofs_under_canopy": True` | Atlanta |
| Huge city, too much lidar to download | `"lidar_spacing": 1.45` and `"detail": {...}` | Houston |
| You want exactly the same NDVI as an earlier run | `"naip_year": 2023` | (none by default) |

### Cities with no USGS lidar (NOAA lidar instead)

Some coastal cities only have lidar on NOAA Digital Coast (Miami, New York and Philadelphia use it). To use one of these surveys:

1. Find the dataset in the NOAA Data Access Viewer (https://coast.noaa.gov/dataviewer/). Note its **dataset ID** (a number such as `9306`).
2. Open `https://noaa-nos-coastal-lidar-pds.s3.amazonaws.com/index.html#laz/geoid18/<ID>/` and find the file whose name starts with `minmax_` and ends with `.csv`.
3. Add it to `lidar` like the Miami entry:
   ```python
   {"type": "noaa_copc", "name": "2021 Miami-Dade (NOAA 10338)", "id": 10338, "minmax": "minmax_fl2021_miami_dade_m10338.csv"},
   ```
4. The `minmax` file's coordinates must be in the city's UTM zone. If they aren't, the step finds no tiles, and `--estimate` shows 0 points.

### Cities with no 1 m land cover

If a city has neither UrbanWatch nor C-CAP, `worldcover` (10 m) is used, with 1 m buildings from footprints. That's what Tucson and Austin use. The Dynamic World update still runs and uses NAIP to place changes at 1 m.
