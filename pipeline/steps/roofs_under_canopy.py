"""Step 5 of the pipeline (only for cities with "roofs_under_canopy": True in cities.py).
Roof heights for buildings under tree canopy, from lidar returns the vendor classified as vegetation.

Some surveys (2018 Georgia statewide) put the returns that reach a roof under trees in the medium / high
vegetation classes, so the DSM step finds no roof there: roof cells get the nearest roof point of the same
footprint, and footprints with no roof point at all get a default height or become paved (fix_flat_footprints).

This re-reads the point cloud under the footprints and keeps, per 1 m cell, the highest non-vegetation return
(as the DSM step) and the lowest vegetation-class last return more than LOW_MIN_M above the DEM. Under a canopy
that last return is the roof. Then, on the final rasters:
  1. roof cells with no non-vegetation return take the low return where it is within CELL_TOL_M of the
     current (nearest-filled) roof;
  2. footprints that are flat in the lidar (fewer than 20 % of cells with a non-vegetation return > 1 m) take
     their roof from the low returns if enough cells have one (MIN_SHARE) and they form one level
     (interquartile range <= IQR_MAX_M) and the footprint is at most MAX_AREA_M2: DSM = DEM + height,
     land cover = building, CDSM = 0.
The rasters before the change are kept in <city>/before_roof_fix/; a re-run starts again from them. Statistics go to <city>/summary.json.
Run by hand (from the pipeline folder):  python steps/roofs_under_canopy.py atlanta [--workers=12]
"""
import io
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import laspy
import numpy as np
import rasterio
import shapely
from rasterio.enums import Resampling

import build_solweig_inputs as B
from build_solweig_inputs import CITIES, Footprints, Grid

HERE = os.path.dirname(os.path.abspath(__file__))
LOW_CLASSES = (4, 5)  # medium and high vegetation; low vegetation (3) is mostly ground cover
LOW_MIN_M, LOW_MAX_M = 1.5, 38.0
CELL_TOL_M = 3.0
FLAT_ROOF_SHARE, MIN_SHARE, MIN_CELLS, IQR_MAX_M, MIN_H = 0.2, 0.4, 4, 2.0, 2.0
# A large building cannot hide under trees: big footprints with no roof in the lidar were built after the flight
# or are not buildings (in Atlanta: warehouses on 2018 scrub, parked trailers), and keep the fix_flat_footprints result
MAX_AREA_M2 = 2000.0
LEVEL_TOL_M = 2.0  # cells of a flat footprint further than this from its median roof take the median


def download(city, cfg, grid, fp, work, workers):
    """Fill roof.f32 (highest non-vegetation return + Z_OFFSET) and low.f32 (lowest qualifying vegetation-class
    last return + Z_OFFSET); 0 means no return. Resumable."""
    dem_path = os.path.join(work, "dem.f32")
    shape = (grid.height, grid.width)
    if not os.path.exists(dem_path):
        B.log("  copying the DEM to a working grid")
        dm = np.memmap(dem_path + ".part", dtype=np.float32, mode="w+", shape=shape)
        with rasterio.open(os.path.join(B.city_dir(city), f"{city}_DEM.tif")) as ds:
            for r0, c0, h, w in grid.blocks():
                dm[r0:r0 + h, c0:c0 + w] = ds.read(1, window=rasterio.windows.Window(c0, r0, w, h))
        dm.flush(); del dm
        os.replace(dem_path + ".part", dem_path)
    flag = os.path.join(work, "roofs_complete")
    if os.path.exists(flag):
        B.log("  point cloud already read"); return
    dem = np.memmap(dem_path, dtype=np.float32, mode="r", shape=(grid.height * grid.width,))
    paths = [os.path.join(work, n) for n in ("roof.f32", "low.f32")]
    roof, low = (np.memmap(p, dtype=np.float32, mode="r+" if os.path.exists(p) else "w+",
                           shape=(grid.height * grid.width,)) for p in paths)
    done_path = os.path.join(work, "roofs_done.txt")
    done = set(open(done_path).read().split()) if os.path.exists(done_path) else set()
    drop = B.DROP_CLASSES[B.DROP_CLASSES != 18] if cfg.get("keep_high_noise") else B.DROP_CLASSES

    jobs = []
    for src in cfg["lidar"]:
        base, src_crs, depth, voxel, nodes = B.ept_nodes(src["name"], grid, 1.0, fp)
        B.log(f"  EPT {src['name']}: {len(nodes)} nodes under buildings, {sum(c for _, c in nodes) / 1e9:.2f} B points")
        pt = B.PointTransformer(src_crs, grid)

        def fetch(k, base=base, pt=pt):
            r = B.http_get(base + f"ept-data/{k}.laz")
            if r.status_code == 404:
                return None
            las = laspy.read(io.BytesIO(r.content))
            x, y, z, c, wh = B.las_arrays(las)
            x, y, z = pt(x, y, z)
            top = B.points_to_cells(grid, x, y, z, c, wh, drop)
            last = np.asarray(las.return_number) == np.asarray(las.number_of_returns)
            m = np.isin(c, LOW_CLASSES) & last
            if wh is not None:
                m &= ~wh
            col = np.floor(x[m] - grid.x0).astype(np.int64)
            row = np.floor(grid.y1 - y[m]).astype(np.int64)
            ok = (col >= 0) & (col < grid.width) & (row >= 0) & (row < grid.height)
            idx, zz = row[ok] * grid.width + col[ok], z[m][ok].astype(np.float32)
            hh = zz - dem[idx]
            keep = (hh > LOW_MIN_M) & (hh < LOW_MAX_M)
            idx, zz = idx[keep], zz[keep] + B.Z_OFFSET
            order = np.lexsort((-zz, idx))  # per cell keep the lowest
            idx, zz = idx[order], zz[order]
            lastc = np.ones(idx.size, bool)
            lastc[:-1] = idx[1:] != idx[:-1]
            return top, (idx[lastc], zz[lastc])
        jobs += [(f"{src['name']}/{k}", lambda k=k, f=fetch: f(k)) for k, _ in nodes]
    todo = [j for j in jobs if j[0] not in done]
    B.log(f"  {len(todo)} lidar chunks to fetch ({len(jobs) - len(todo)} done previously)")
    pending, n = [], 0
    with open(done_path, "a") as dl, ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(f): k for k, f in todo}
        for fut in as_completed(futs):
            k = futs[fut]
            try:
                res = fut.result()
            except Exception as e:  # left out of the done list, a re-run retries it
                B.log(f"    FAILED {k}: {e.__class__.__name__}: {str(e)[:120]}"); continue
            if res is not None:
                (i1, z1), (i2, z2) = res
                if i1.size:
                    roof[i1] = np.maximum(roof[i1], z1)
                if i2.size:
                    cur = low[i2]
                    low[i2] = np.where(cur > 0, np.minimum(cur, z2), z2)
            pending.append(k); n += 1
            if len(pending) >= 200:
                roof.flush(); low.flush()
                dl.write("\n".join(pending) + "\n"); dl.flush(); pending = []
            if n % 1000 == 0:
                B.log(f"    lidar chunks {n}/{len(todo)}")
        roof.flush(); low.flush()
        if pending:
            dl.write("\n".join(pending) + "\n")
    done = set(open(done_path).read().split())
    if all(k in done for k, _ in jobs):
        open(flag, "w").write("ok")
    else:
        sys.exit("some lidar chunks failed; run again to retry them")


def patch(city, grid, fp, work):
    d = B.city_dir(city)
    shape = (grid.height, grid.width)
    roof_mm, low_mm = (np.memmap(os.path.join(work, n), dtype=np.float32, mode="r", shape=shape)
                       for n in ("roof.f32", "low.f32"))
    names = ("DEM", "DSM", "landcover", "CDSM", "CDSM_lidar")
    P = {k: os.path.join(d, f"{city}_{k}.tif") for k in names}
    old = os.path.join(d, "before_roof_fix")
    os.makedirs(old, exist_ok=True)
    for k in names[1:]:
        if os.path.exists(os.path.join(old, os.path.basename(P[k]))):
            B.log(f"  restoring {k} from before_roof_fix/")
            shutil.copy2(os.path.join(old, os.path.basename(P[k])), P[k])
        else:
            B.log(f"  keeping the current {k} in before_roof_fix/")
            shutil.copy2(P[k], os.path.join(old, os.path.basename(P[k])) + ".part")
            os.replace(os.path.join(old, os.path.basename(P[k])) + ".part", os.path.join(old, os.path.basename(P[k])))
    O = {k: os.path.join(old, os.path.basename(P[k])) for k in names[1:]}
    O["DEM"] = P["DEM"]
    n = len(fp.geoms) + 1
    house_h = json.load(open(os.path.join(d, "summary.json")))["flat_footprints_fix"]["house_height_m"]

    def read(r0, c0, h, w):
        win = rasterio.windows.Window(c0, r0, w, h)
        ids = fp.ids(r0, c0, h, w)
        dem = src["DEM"].read(1, window=win)
        top = np.array(roof_mm[r0:r0 + h, c0:c0 + w]) - B.Z_OFFSET
        lo = np.array(low_mm[r0:r0 + h, c0:c0 + w]) - B.Z_OFFSET
        top[top <= -B.Z_OFFSET + 1] = np.nan
        lo[lo <= -B.Z_OFFSET + 1] = np.nan
        return win, ids, dem, top - dem, lo - dem

    src = {k: rasterio.open(O[k]) for k in O}
    B.log("  pass 1/3: lidar roof share per footprint")
    tot, has_roof, paved, hsum = (np.zeros(n) for _ in range(4))
    for r0, c0, h, w in grid.blocks():
        win, ids, dem, th, lh = read(r0, c0, h, w)
        m = ids > 0
        if not m.any():
            continue
        oh = src["DSM"].read(1, window=win) - dem
        lc = src["landcover"].read(1, window=win)
        tot += np.bincount(ids[m], minlength=n)
        has_roof += np.bincount(ids[m & (th > 1)], minlength=n)
        paved += np.bincount(ids[m & (lc == B.PAVED)], minlength=n)
        hsum += np.bincount(ids[m], weights=oh[m], minlength=n)
    flat = (tot > 0) & (has_roof < FLAT_ROOF_SHARE * tot)
    flat[0] = False
    old_mean = hsum / np.maximum(tot, 1)
    ov = np.concatenate([[np.nan], fp.height[1:]]) if len(fp.height) == n else fp.height
    group = np.full(n, "other", dtype=object)
    group[flat & (paved > 0.5 * tot)] = "was_paved"
    group[flat & (group == "other") & (np.abs(old_mean - house_h) < 0.05)] = "was_house_default"
    group[flat & (group == "other") & np.isfinite(ov) & (ov >= 2) & (np.abs(old_mean - ov) < 0.5)] = "was_overture"
    group[flat & (group == "other")] = "was_other"

    B.log(f"  pass 2/3: low returns in {int(flat.sum())} flat footprints")
    cid, ch = [], []
    for r0, c0, h, w in grid.blocks():
        win, ids, dem, th, lh = read(r0, c0, h, w)
        m = (ids > 0) & flat[ids] & np.isfinite(lh)
        if m.any():
            cid.append(ids[m]); ch.append(lh[m])
    cid, ch = np.concatenate(cid), np.concatenate(ch)
    order = np.lexsort((ch, cid))
    cid, ch = cid[order], ch[order]
    ids_u, start, cnt = np.unique(cid, return_index=True, return_counts=True)
    q = lambda p: ch[start + np.floor(p * (cnt - 1)).astype(int)]  # noqa: E731
    med, iqr = np.full(n, np.nan), np.full(n, np.inf)
    med[ids_u], iqr[ids_u] = q(0.5), q(0.75) - q(0.25)
    ncand = np.zeros(n); ncand[ids_u] = cnt
    area = np.concatenate([[0.0], shapely.area(fp.geoms)])
    ok = flat & (ncand >= np.maximum(MIN_CELLS, MIN_SHARE * tot)) & (iqr <= IQR_MAX_M) & (med >= MIN_H) & (area <= MAX_AREA_M2)
    stats = {"flat_footprints": int(flat.sum()), "flat_with_lidar_roof": int(ok.sum()), "by_group": {}}
    for gname in ("was_house_default", "was_paved", "was_overture", "was_other"):
        sel = group == gname
        stats["by_group"][gname] = {
            "footprints": int(sel.sum()), "roof_found": int((sel & ok).sum()),
            "median_new_height_m": round(float(np.median(med[sel & ok])), 2) if (sel & ok).any() else None,
            "median_old_height_m": round(float(np.median(old_mean[sel & ok])), 2) if (sel & ok).any() else None}

    B.log("  pass 3/3: writing")
    for f in src.values():
        f.close()
    src = {"DEM": rasterio.open(P["DEM"])}
    s = {"cells_roof_from_low_returns": 0, "cells_low_return_rejected": 0, "cells_flat_footprints_set": 0,
         "cells_paved_to_building": 0, "cells_canopy_zeroed": 0, "abs_change_m_sum": 0.0}
    with rasterio.open(P["DSM"], "r+") as dsm_ds, rasterio.open(P["landcover"], "r+") as lc_ds, \
            rasterio.open(P["CDSM"], "r+") as cd_ds, rasterio.open(P["CDSM_lidar"], "r+") as cl_ds:
        for r0, c0, h, w in grid.blocks():
            win, ids, dem, th, lh = read(r0, c0, h, w)
            inb = ids > 0
            if not inb.any():
                continue
            dsm, lc = dsm_ds.read(1, window=win), lc_ds.read(1, window=win)
            before = dsm.copy()
            # 1. cells of roofed footprints with no non-vegetation return
            cand = inb & ~flat[ids] & np.isnan(th) & np.isfinite(lh) & (lc == B.BUILDING)
            good = cand & (np.abs(dem + lh - dsm) < CELL_TOL_M)
            dsm[good] = np.maximum(dem[good] + lh[good], dem[good])
            s["cells_roof_from_low_returns"] += int(good.sum())
            s["cells_low_return_rejected"] += int((cand & ~good).sum())
            # 2. flat footprints with a level of low returns
            fm = inb & ok[ids] & (lc != B.WATER)
            if fm.any():
                mh = med[ids]
                hh = np.where(np.isfinite(th) & (th > 1), th,
                              np.where(np.isfinite(lh) & (np.abs(lh - mh) <= LEVEL_TOL_M), lh, mh))
                dsm[fm] = dem[fm] + hh[fm]
                s["cells_paved_to_building"] += int((fm & (lc != B.BUILDING)).sum())
                lc[fm] = B.BUILDING
                s["cells_flat_footprints_set"] += int(fm.sum())
                for ds_ in (cd_ds, cl_ds):
                    cd = ds_.read(1, window=win)
                    s["cells_canopy_zeroed"] += int((cd[fm] > 0).sum()) if ds_ is cl_ds else 0
                    cd[fm] = 0
                    ds_.write(cd, 1, window=win)
                lc_ds.write(lc, 1, window=win)
            ch_ = dsm != before
            if ch_.any():
                s["abs_change_m_sum"] += float(np.abs(dsm[ch_] - before[ch_]).sum())
                dsm_ds.write(dsm, 1, window=win)
    src["DEM"].close()
    changed = s["cells_roof_from_low_returns"] + s["cells_flat_footprints_set"]
    s["mean_abs_change_m"] = round(s.pop("abs_change_m_sum") / max(1, changed), 2)
    stats.update(s)
    for k, rs in (("DSM", Resampling.average), ("landcover", Resampling.nearest), ("CDSM", Resampling.average),
                  ("CDSM_lidar", Resampling.average)):
        with rasterio.Env(COMPRESS_OVERVIEW="DEFLATE", BIGTIFF_OVERVIEW="YES", GDAL_NUM_THREADS="ALL_CPUS"):
            with rasterio.open(P[k], "r+") as ds:
                f = ds.overviews(1)
                if f:
                    ds.build_overviews(f, rs)
    B.log(f"  {city}: {stats}")
    sp = os.path.join(d, "summary.json")
    summ = json.load(open(sp))
    summ["roofs_under_canopy"] = stats
    json.dump(summ, open(sp, "w"), indent=2, default=str)
    return stats


def main():
    workers = next((int(a.split("=")[1]) for a in sys.argv[1:] if a.startswith("--workers=")), 8)
    for city in [a for a in sys.argv[1:] if not a.startswith("--")]:
        cfg = CITIES[city]
        grid = B.city_grid(city)
        fp = Footprints(os.path.join(B.city_dir(city), "raw", "buildings_overture.parquet"), grid)
        work = B.work_dir(B.city_dir(city))
        os.makedirs(work, exist_ok=True)
        B.log(f"=== {city}: roofs under canopy")
        download(city, cfg, grid, fp, work, workers)
        patch(city, grid, fp, work)


if __name__ == "__main__":
    main()
