r"""Set up a new city: prepare its boundary and find which public data covers it.

    python add_city.py chicago path\to\chicago_boundary.geojson

What it does
  1. Reads the boundary (GeoJSON, any coordinate system; WGS84 if none is given), merges it into one shape,
     reprojects it to the city's UTM zone (NAD83) and saves it as boundaries/<city>.geojson.
  2. Searches the public catalogues for data covering the grid:
       - USGS 3DEP 1 m DEM projects        (USGS National Map API)
       - USGS 3DEP lidar point clouds      (index of the public EPT bucket)
       - NOAA C-CAP 1 m land cover layers  (by state)
  3. Adds an entry for the city to cities.py, newest sources first, with notes on what to check.

Then:  python get_city_data.py <city> --estimate,  then  python get_city_data.py <city> --test

Options
    --center LAT,LON          middle of the --test area and the preview zoom (default: middle of the boundary)
    --urbanwatch FOLDER_ID    Google Drive folder id of the city's UrbanWatch 1 m land cover, if it has one
    --urbanwatch-year YEAR    year of that UrbanWatch map
    --dry-run                 only print what it found; don't write any files
"""
import argparse
import json
import math
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "steps"))
os.environ.setdefault("SOLWEIG_OUTPUT", os.path.join(HERE, "output"))

import shapely  # noqa: E402
from pyproj import Transformer  # noqa: E402

import build_solweig_inputs as B  # noqa: E402

TNM = "https://tnmaccess.nationalmap.gov/api/v1/products"
# the same file in two places (some networks block raw.githubusercontent.com)
LIDAR_INDEX = ["https://cdn.jsdelivr.net/gh/hobuinc/usgs-lidar@master/boundaries/resources.geojson",
               "https://raw.githubusercontent.com/hobuinc/usgs-lidar/master/boundaries/resources.geojson"]
STATES = ["al", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "id", "il", "in", "ia", "ks", "ky", "la", "me",
          "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok",
          "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc"]


def year_of(name):
    """Survey year from a project name: the first 4-digit year (GA_Statewide_2018_B18 -> 2018,
    USGS_LPC_TX_Central_B1_2017_LAS_2019 -> 2017), else a B/C/D + 2-digit suffix (IL_19County_D24 -> 2024)."""
    ys = re.findall(r"(?<!\d)(20[0-2]\d|19\d\d)(?!\d)", name)
    if ys:
        return int(ys[0])
    m = re.search(r"_[A-D](\d\d)(?:_|$)", name)
    return 2000 + int(m.group(1)) if m else 0


# ---- 1. boundary ----------------------------------------------------------------------------------------
def prepare_boundary(city, src):
    d = json.load(open(src))
    feats = d["features"] if d.get("type") == "FeatureCollection" else [d]
    geom = shapely.union_all([shapely.geometry.shape(f["geometry"]) for f in feats])
    name = (d.get("crs") or {}).get("properties", {}).get("name", "EPSG:4326")
    m = re.search(r"(\d+)$", name)
    src_epsg = 4326 if "CRS84" in name or not m else int(m.group(1))
    to_ll = Transformer.from_crs(src_epsg, 4326, always_xy=True)
    ll = shapely.transform(geom, lambda xy: __import__("numpy").column_stack(to_ll.transform(xy[:, 0], xy[:, 1])))
    lon, lat = ll.centroid.x, ll.centroid.y
    epsg = 26900 + int((lon + 180) // 6) + 1  # NAD83 / UTM zone
    to_utm = Transformer.from_crs(4326, epsg, always_xy=True)
    utm = shapely.transform(ll, lambda xy: __import__("numpy").column_stack(to_utm.transform(xy[:, 0], xy[:, 1])))
    if utm.geom_type == "Polygon":
        utm = shapely.geometry.MultiPolygon([utm])
    out = {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": f"urn:ogc:def:crs:EPSG::{epsg}"}},
           "features": [{"type": "Feature", "properties": {"name": city},
                         "geometry": json.loads(shapely.to_geojson(shapely.set_precision(utm, 0.01)))}]}
    print(f"Boundary: {utm.area / 1e6:.0f} km2, UTM EPSG:{epsg}, middle at {lat:.4f}, {lon:.4f}")
    return out, (lat, lon)


# ---- 2. sources -----------------------------------------------------------------------------------------
def coverage_share(geom_ll, grid_ll_box, tr):
    """Share of the grid covered by a lon/lat geometry (computed in the grid's UTM coordinates)."""
    import numpy as np
    g = shapely.transform(geom_ll, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1])))
    return shapely.area(shapely.intersection(shapely.make_valid(g), grid_ll_box)) / shapely.area(grid_ll_box)


def find_dem(grid):
    w, s, e, n = grid.lonlat
    items, offset = [], 0
    while True:
        r = B.http_get(TNM, params={"datasets": "Digital Elevation Model (DEM) 1 meter", "bbox": f"{w},{s},{e},{n}",
                                    "max": 500, "offset": offset, "outputFormat": "JSON"}, retries=5).json()
        items += r.get("items", [])
        offset += 500
        if offset >= r.get("total", 0):
            break
    projects = {}
    for it in items:
        m = re.search(r"x\d+y\d+ (\S+)$", it["title"])
        if m:
            p = projects.setdefault(m.group(1), {"tiles": 0, "boxes": []})
            p["tiles"] += 1
            bb = it.get("boundingBox") or {}
            if bb:
                p["boxes"].append(shapely.box(bb["minX"], bb["minY"], bb["maxX"], bb["maxY"]))
    return projects


def lidar_index():
    """Outlines of every USGS 3DEP lidar survey in the public EPT bucket (kept for a week in output/_cache)."""
    cache = os.path.join(os.environ["SOLWEIG_OUTPUT"], "_cache", "lidar_index.geojson")
    import time
    if os.path.exists(cache) and time.time() - os.path.getmtime(cache) < 7 * 86400:
        return json.load(open(cache))
    for url in LIDAR_INDEX:
        try:
            r = B.SESSION.get(url, timeout=180)
            r.raise_for_status()
            idx = r.json()
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache + ".part", "wb") as f:
                f.write(r.content)
            os.replace(cache + ".part", cache)
            return idx
        except Exception as e:
            print(f"  {url.split('/')[2]}: {e.__class__.__name__}, trying the next copy")
    sys.exit("Could not download the lidar index from either copy. Check your internet and run add_city.py again.\n"
             "(Or find the lidar surveys by hand: docs/ADD_A_CITY.md.)")


def find_lidar(grid):
    idx = lidar_index()
    box = shapely.box(*grid.lonlat)
    out = {}
    for f in idx["features"]:
        g = shapely.geometry.shape(f["geometry"])
        if g.intersects(box):
            out[f["properties"]["name"]] = {"geom": g, "points": f["properties"].get("count", 0)}
    return out


def find_ccap(grid):
    base = f"{B.CCAP}/Initial_C-CAP_High-Resolution_Land_Cover_Layers/Impervious/CONUS"
    cands = [f"{st}_{y}" for st in STATES for y in range(2016, 2026)]

    def check(prefix):
        url = f"{base}/{prefix}_ccap_v2_hires_impervious.tif"
        try:
            if B.SESSION.head(url, timeout=30).status_code != 200:
                return None
            crs, b = B.remote_tif_crs_bounds(url)
            from rasterio.warp import transform_bounds
            if crs is not None:
                b = transform_bounds(crs, grid.crs, *b)
            return prefix if B.intersects(b, grid.bounds) else None
        except Exception:
            return None
    with ThreadPoolExecutor(16) as ex:
        return [p for p in ex.map(check, cands) if p]


def greedy(cands, share_of, order=None):
    """Newest first (or by `order`); keep a source only if it adds at least 1% of the grid not yet covered."""
    chosen, covered = [], None
    for name in sorted(cands, key=order or (lambda k: (-year_of(k), k))):
        g = share_of(name)
        if g is None:
            continue
        new = g if covered is None else shapely.difference(g, covered)
        if covered is None or shapely.area(new) > 0.01 * share_of.grid_area:
            chosen.append(name)
            covered = g if covered is None else shapely.union(covered, g)
    return chosen, (shapely.area(covered) / share_of.grid_area if covered is not None else 0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city", help="short name: lowercase, underscores, e.g. washington_dc")
    ap.add_argument("boundary", help="the city's boundary as GeoJSON")
    ap.add_argument("--center", help="LAT,LON for the test area and preview zoom")
    ap.add_argument("--urbanwatch", help="Google Drive folder id of the city's UrbanWatch land cover")
    ap.add_argument("--urbanwatch-year", type=int)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    city = a.city.lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]*", city):
        sys.exit("City name: lowercase letters, digits and underscores only, e.g. washington_dc")
    if city in B.CITIES and not a.dry_run:
        sys.exit(f"{city} is already in cities.py")

    fc, (clat, clon) = prepare_boundary(city, a.boundary)
    # work on a temporary copy; boundaries/<city>.geojson is written only when the city is added
    tmp = os.path.join(os.environ["SOLWEIG_OUTPUT"], "_cache", f"{city}_boundary.geojson")
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    with open(tmp, "w") as f:
        json.dump(fc, f)
    grid = B.Grid(tmp, B.BUFFER_M)
    print(f"Grid: {grid.width:,} x {grid.height:,} px at 1 m ({grid.width * grid.height / 1e6:,.0f} km2)\n")

    import numpy as np
    tr = Transformer.from_crs(4326, grid.epsg, always_xy=True)
    gbox = shapely.box(*grid.bounds)

    def share_fn(geoms):
        def f(name):
            g = geoms.get(name)
            if g is None:
                return None
            u = shapely.transform(g, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1])))
            return shapely.intersection(shapely.make_valid(u), gbox)
        f.grid_area = shapely.area(gbox)
        return f

    print("Searching USGS 3DEP lidar (EPT) projects ...")
    lid = find_lidar(grid)
    lid_pick, lid_cov = greedy(list(lid), share_fn({k: v["geom"] for k, v in lid.items()}))
    for k in sorted(lid, key=lambda k: -year_of(k)):
        print(f"  {'*' if k in lid_pick else ' '} {k:55s} {lid[k]['points'] / 1e9:6.1f} billion points (whole project)")
    print(f"  chosen (*) cover {lid_cov:.0%} of the grid\n")

    # the DEM should come from the same survey year as the lidar, so roofs sit on the same ground
    print("Searching USGS 1 m DEM projects ...")
    lidar_year = max((year_of(k) for k in lid_pick), default=0)
    dem = find_dem(grid)
    dem_geoms = {k: shapely.union_all(v["boxes"]) for k, v in dem.items() if v["boxes"]}
    dem_pick, dem_cov = greedy(list(dem_geoms), share_fn(dem_geoms),
                               order=lambda k: (abs(year_of(k) - lidar_year), -year_of(k), k))
    for k in sorted(dem, key=lambda k: -year_of(k)):
        print(f"  {'*' if k in dem_pick else ' '} {k:55s} {dem[k]['tiles']:4d} tiles")
    print(f"  chosen (*) cover {dem_cov:.0%} of the grid (closest to the lidar year, {lidar_year}, first)\n")

    print("Searching NOAA C-CAP 1 m land cover (checks every state, about a minute) ...")
    ccap = sorted(find_ccap(grid), key=lambda p: -year_of(p))
    print("  " + (", ".join(ccap) if ccap else "none: this state has no C-CAP high-resolution layers") + "\n")

    lat, lon = (float(v) for v in a.center.split(",")) if a.center else (clat, clon)
    lc = []
    if a.urbanwatch:
        uw_name = f"{city.replace('_', ' ').title()} {a.urbanwatch_year or ''}".strip()
        lc.append(f'{{"type": "urbanwatch", "name": "{uw_name}", "folder": "{a.urbanwatch}"}}')
    lc += [f'{{"type": "ccap_initial", "name": "C-CAP {p[:2].upper()} {p[3:]}", "prefix": "{p}"}}' for p in ccap]
    lc.append('{"type": "worldcover"}')
    lc_year = a.urbanwatch_year if a.urbanwatch else (year_of(ccap[0]) if ccap else 2021)
    lc_text = ",\n                      ".join(lc)
    lidar_text = ", ".join(f'{{"type": "ept", "name": "{k}"}}' for k in lid_pick)
    if lid_cov < 0.95:
        print(f"NOTE: the lidar found covers {lid_cov:.0%} of the grid. If the rest is open water (sea, a large lake), "
              "that's fine. If it's land, look for NOAA lidar (docs/ADD_A_CITY.md, 'Cities with no USGS lidar').")
    if not lid_pick:
        sys.exit("No USGS lidar found. This city needs NOAA lidar or another source; see docs/ADD_A_CITY.md.")
    entry = f'''    "{city}": {{  # added by add_city.py: check the lists below (docs/ADD_A_CITY.md)
        "center": ({lat:.4f}, {lon:.4f}, "{'center' if a.center else 'middle of the boundary'}"),
        "landcover_year": {lc_year},  # year of the first land cover source below
        "boundary": "{city}.geojson",
        "max_height": 400.0,  # set to a bit above the tallest building's height
        "dem": {json.dumps(dem_pick)},
        # newest survey first; drop old surveys that overlap a newer one (an old survey can keep demolished buildings)
        "lidar": [{lidar_text}],
        "landcover": [{lc_text}],
    }},
'''
    print("Entry for cities.py:\n" + entry)
    if a.dry_run:
        os.remove(tmp)
        return
    os.replace(tmp, os.path.join(HERE, "boundaries", f"{city}.geojson"))
    p = os.path.join(HERE, "cities.py")
    s = open(p, encoding="utf-8").read()
    i = s.index("\n}\n", s.index("CITIES = {"))
    open(p, "w", encoding="utf-8").write(s[:i + 1] + entry + s[i + 1:])
    print(f"Saved boundaries/{city}.geojson and added {city} to cities.py.\n"
          f"Next:  python get_city_data.py {city} --estimate\n"
          f"then:  python get_city_data.py {city} --test")


if __name__ == "__main__":
    main()
