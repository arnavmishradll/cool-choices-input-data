"""City settings for the SOLWEIG input data pipeline.

Each entry in CITIES describes one city: where its boundary is, which public datasets cover it and a few
quirks of its lidar. get_city_data.py reads this file; you only edit it to add a city or change a source.
docs/ADD_A_CITY.md explains every field with an example.

Fields
    boundary         GeoJSON file in boundaries/, in the city's UTM zone (NAD83, EPSG:269xx). The rasters
                     cover the boundary's bounding box plus 500 m, so shade from just outside still counts.
    center           (lat, lon, "name"): the middle of the 2 x 2 km --test area and of the preview zoom.
    dem              USGS 3DEP 1 m DEM projects, best first. Later ones only fill holes in earlier ones.
    lidar            Lidar point clouds: {"type": "ept", "name": <USGS project>} or
                     {"type": "noaa_copc", "id": <NOAA dataset id>, "minmax": <NOAA index file>, "name": ...}.
    landcover        Land cover sources, best first; each pixel takes the first source that has it.
                     urbanwatch (1 m, a Google Drive folder id), ccap_refined / ccap_initial (NOAA C-CAP 1 m),
                     worldcover (ESA 10 m, everywhere, always last).
    landcover_year   Year of the first land cover source. Dynamic World checks what changed since then.
    max_height       Optional. Tallest plausible building above ground (m); higher lidar returns are noise.
    keep_high_noise  Optional. True if the survey filed real tower roofs as "high noise" (class 18).
    veg_roofs_above_m  Optional. Vegetation-class returns above this height are treated as roofs.
    lidar_spacing, detail  Optional. Read the lidar more coarsely citywide (m), and at full density near tall
                     buildings, to save downloads in very large cities (Houston).
    roofs_under_canopy  Optional. True to recover roofs the survey filed as vegetation (Atlanta).
    naip_year        Optional. Use NAIP photos from this year for NDVI (the lidar canopy cleanup and the land cover
                     update). Default: the newest NAIP photo, so results can shift a little when a new year is
                     published. Pin it to reproduce an earlier run exactly.
"""

CCAP = "https://ocmgeodatastor1.blob.core.windows.net/ccap/bulk_download/C-CAP_High-Resolution_Data"

CITIES = {
    "dallas": {
        "center": (32.781, -96.8, "downtown"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2016,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "keep_high_noise": True,  # the 2019 Dallas lidar puts real tower roofs in class 18
        "max_height": 320.0,  # cap on building height above ground; higher returns are noise
        "boundary": "dallas.geojson",
        "dem": ["TX_Pecos_Dallas_2018_D19", "TX_2022NorthCentral_ContributedProcessing_D25"],
        "lidar": [{"type": "ept", "name": "TX_Pecos_Dallas_B3_2018"},
                  {"type": "ept", "name": "TX_Pecos_Dallas_B2a_2018"}],
        "landcover": [{"type": "urbanwatch", "name": "Dallas 2016", "folder": "1PUdwW3lhGzIQhpFar2NhPN8GnaKaFVt8"},
                      {"type": "urbanwatch", "name": "Denton County 2020", "folder": "1BhoZzvwokjbpAg6n8Wdva-szX7a8JOJs"},
                      {"type": "worldcover"}],
    },
    "houston": {
        "center": (29.758, -95.367, "downtown"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2020,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 320.0,  # cap on building height above ground; higher returns are noise
        "boundary": "houston.geojson",
        "lidar_spacing": 1.45,  # ~1.3 m EPT level citywide ...
        "detail": {"min_height": 25.0, "buffer_m": 200.0, "spacing": 0.3},  # ... full density around taller buildings
        "dem": ["TX_Houston_B24", "TX_CoastalRegion_2018_A18"],
        "lidar": [{"type": "ept", "name": "TX_Coastal_B1_2018"},
                  {"type": "ept", "name": "TX_Coastal_B2_Z15_2018"},
                  {"type": "ept", "name": "TX_Coastal_B3_2018"}],
        "landcover": [{"type": "ccap_refined", "name": "C-CAP Houston 2020",
                       "url": f"{CCAP}/Refined_C-CAP_High-Resolution_Land_Cover_Classification/CONUS/tx_houston_2020_ccap_v2_hires_landcover.tif"},
                      # C-CAP 2020 covers the whole Houston grid; UrbanWatch Houston 2016 (Drive folder
                      # 1FD4G-TomS_QJG9oIKa1f_QbNOoEBmE7d) would add ~13 GB of downloads for no extra coverage.
                      {"type": "worldcover"}],
    },
    "miami": {
        "center": (25.766, -80.193, "downtown/Brickell"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2017,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 300.0,  # cap on building height above ground; higher returns are noise
        "boundary": "miami.geojson",
        "dem": ["FL_MiamiDade_D23", "FL_Southeast_B2_2018", "FL_Southeast_B1_2018"],
        "lidar": [{"type": "noaa_copc", "name": "2021 Miami-Dade (NOAA 10338)", "id": 10338,
                   "minmax": "minmax_fl2021_miami_dade_m10338.csv"}],
        "landcover": [{"type": "urbanwatch", "name": "Miami 2017", "folder": "1s04aFdWUhko2QLu75PQhfOVWZR9W1253"},
                      {"type": "ccap_initial", "name": "C-CAP Florida 2022", "prefix": "fl_2022"},
                      {"type": "worldcover"}],
    },
    "los_angeles": {
        "center": (34.05, -118.255, "downtown"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2016,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 360.0,  # cap on building height above ground; higher returns are noise
        "boundary": "los_angeles.geojson",
        # SoCal Wildfires B3 fills the Ventura County strip west of the city that the LA lidar misses
        "dem": ["CA_LosAngeles_B23", "CA_LosAngeles_2016", "CA_SoCal_Wildfires_B3_2018"],
        "lidar": [{"type": "ept", "name": "CA_LosAngeles_1_B23"}],
        "landcover": [{"type": "urbanwatch", "name": "Los Angeles 2014", "folder": "1I_kXpNvqZwWf7W6vLDUaX8ZAi3uUzfok"},
                      {"type": "ccap_initial", "name": "C-CAP California 2021", "prefix": "ca_2021"},
                      {"type": "worldcover"}],
    },
    "nyc": {
        "center": (40.758, -73.98, "Midtown Manhattan"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2017,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "boundary": "nyc.geojson",
        # newest first; the 2013 post-Sandy coastal project is the only 1 m DEM for parts of
        # Manhattan, Brooklyn and Staten Island
        "dem": ["NY_LongIsland_A24", "NJ_NE6County_B23", "NY_SouthEast4County_A22", "NY_FEMAR2_Central_2018_D19",
                "NY_CMPG_2013", "NJ_SdL5_2014", "NY_LongIsland_Z18_2014", "NJ_NW_New_Jersey_6_County_Lidar_2017_B17"],
        "lidar": [{"type": "noaa_copc", "name": "2017 NYC Topobathy (NOAA 9306)", "id": 9306,
                   "minmax": "minmax_2017_nyc_topobathy_m9306.csv"}],
        "landcover": [{"type": "urbanwatch", "name": "New York City 2017", "folder": "1ObtQr5qPsfJXE0cOXFru20gXD5mBSi2t"},
                      {"type": "ccap_initial", "name": "C-CAP New York 2021", "prefix": "ny_2021"},
                      {"type": "ccap_initial", "name": "C-CAP New Jersey 2020", "prefix": "nj_2020"},
                      {"type": "worldcover"}],
        "max_height": 600.0,  # One WTC spire 541 m, Central Park Tower 472 m
    },
    "san_francisco": {
        "center": (37.79, -122.398, "Financial District"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2016,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 360.0,  # Salesforce Tower 326 m
        "boundary": "san_francisco.geojson",
        "dem": ["CA_SanFrancisco_B23", "CA_AlamedaCounty_2021_B21", "CA_CaliforniaGaps_B23",
                "CA_NoCAL_3DEP_Supp_Funding_2018_D18"],
        "lidar": [{"type": "ept", "name": "CA_SanFrancisco_1_B23"},
                  {"type": "ept", "name": "CA_AlamedaCo_1_2021"},
                  {"type": "ept", "name": "CA_AlamedaCo_2_2021"},
                  {"type": "ept", "name": "CA_AlamedaCo_3_2021"}],
        "landcover": [{"type": "urbanwatch", "name": "San Francisco 2014", "folder": "1VWFPQsw9yC3IyUTqsdi_qILr1KaRwxld"},
                      {"type": "ccap_initial", "name": "C-CAP California 2021", "prefix": "ca_2021"},
                      {"type": "worldcover"}],
    },
    "philadelphia": {
        "center": (39.953, -75.167, "Center City"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2017,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 380.0,  # Comcast Technology Center 342 m
        "boundary": "philadelphia.geojson",
        "dem": ["DE_DelawareValley_HD_2015", "DE_DelawareValleyHD_5A_2015"],
        "lidar": [{"type": "noaa_copc", "name": "2022 Philadelphia (NOAA 9848)", "id": 9848,
                   "minmax": "minmax_pa2022_phil_m9848.csv"}],
        "landcover": [{"type": "urbanwatch", "name": "Philadelphia 2017", "folder": "10NjOzjCBBJdOkJbclEPTbI0LIFTsW4oY"},
                      {"type": "ccap_initial", "name": "C-CAP Pennsylvania 2020", "prefix": "pa_2020"},
                      {"type": "ccap_initial", "name": "C-CAP New Jersey 2020", "prefix": "nj_2020"},
                      {"type": "worldcover"}],
    },
    "tucson": {
        "center": (32.222, -110.97, "downtown"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2021,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "keep_high_noise": True,  # the 2021 Pima County lidar puts everything above ~75 m (tower tops) in class 18
        "max_height": 150.0,  # cap on building height above ground; higher returns are noise
        "boundary": "tucson.geojson",
        "dem": ["AZ_PimaCounty_2021_B21", "AZ_Eastern_PimaCO_2015", "AZ_BrawleyRillito_2018_D19"],
        "lidar": [{"type": "ept", "name": "AZ_PimaCo_2_2021"}],
        # no public 1 m land cover for Tucson: 10 m WorldCover, with 1 m buildings from footprints
        "landcover": [{"type": "worldcover"}],
    },
    "atlanta": {
        "center": (33.76, -84.388, "downtown / Midtown"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2017,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "roofs_under_canopy": True,  # the 2018 Georgia lidar files roofs under trees as vegetation; see docs/HOW_IT_WORKS.md
        "max_height": 360.0,  # Bank of America Plaza 312 m
        "veg_roofs_above_m": 38.0,  # the 2018 Georgia lidar puts most tower roof returns in class 5
        "boundary": "atlanta.geojson",
        # the 2018 statewide DEM matches the 2018 lidar; 2019 Central is a fallback
        "dem": ["GA_Statewide_2018_B18_DRRA", "GA_Central_2019_B19"],
        "lidar": [{"type": "ept", "name": "GA_Statewide_B2_2018"},
                  {"type": "ept", "name": "GA_Statewide_B3_2018"},
                  {"type": "ept", "name": "GA_Central_5_2018"},
                  {"type": "ept", "name": "GA_Central_6_2018"}],
        "landcover": [{"type": "urbanwatch", "name": "Atlanta 2017", "folder": "16v6xrYUTtVIz-AatV9GemWBz64u3Jg7c"},
                      {"type": "ccap_initial", "name": "C-CAP Georgia 2021", "prefix": "ga_2021"},
                      {"type": "worldcover"}],
    },
    "seattle": {
        "center": (47.606, -122.333, "downtown"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2017,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 330.0,  # Columbia Center 284 m
        "boundary": "seattle.geojson",  # supplied with the wrong coordinate system label; this copy is fixed (UTM 10N)
        "dem": ["WA_KingCounty_2021_B21"],
        "lidar": [{"type": "ept", "name": "WA_KingCo_1_2021"}],
        "landcover": [{"type": "urbanwatch", "name": "Seattle 2017", "folder": "19EzZbsMuZncf5GvCKv0GEC3gcpT6ZX_4"},
                      {"type": "ccap_initial", "name": "C-CAP Washington 2021", "prefix": "wa_2021"},
                      {"type": "worldcover"}],
    },
    "denver": {
        "center": (39.745, -104.993, "downtown"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2017,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 260.0,  # Republic Plaza 218 m
        "boundary": "denver.geojson",
        "dem": ["CO_DRCOG_2020_B20", "CO_SoPlatteRiver_Lot5_2013", "CO_EasternColorado_2018_A18"],
        "lidar": [{"type": "ept", "name": "CO_DRCOG_2_2020"}],
        # no C-CAP high-resolution layers for Colorado
        "landcover": [{"type": "urbanwatch", "name": "Denver 2017", "folder": "1pAuYr2OZGfRl6iBTVBNBjyCz261AZU3f"},
                      {"type": "worldcover"}],
    },
    "austin": {
        "center": (30.268, -97.743, "downtown"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2021,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 260.0,  # Austonian 208 m (the lidar is from 2017)
        "boundary": "austin.geojson",
        "dem": ["TX_Central_B1_2017", "TX_Hurricane_2018_D18_SUPPLEMENTAL_DRRA"],
        "lidar": [{"type": "ept", "name": "USGS_LPC_TX_Central_B1_2017_LAS_2019"}],
        # no UrbanWatch or C-CAP high-resolution layers for Austin: 10 m WorldCover, 1 m buildings from footprints
        "landcover": [{"type": "worldcover"}],
    },
    "boulder": {
        "center": (40.016, -105.279, "downtown / Pearl Street"),  # zoom box in the preview, and the middle of the --test area
        "landcover_year": 2021,  # year of the main 1 m land cover source (Dynamic World compares against it)
        "max_height": 120.0,  # no building above ~50 m; the cap is height above ground, so the foothills don't matter
        "boundary": "boulder.geojson",
        "dem": ["CO_DRCOG_2020_B20", "CO_SoPlatteRiver_Lot5_2013", "CO_SoPlatteRiver_Lot2a_2013",
                "CO_ArapahoRooseveltPikeNF_D23"],
        "lidar": [{"type": "ept", "name": "CO_DRCOG_1_2020"},
                  {"type": "ept", "name": "CO_DRCOG_2_2020"}],
        # UrbanWatch Denver tiles are used where they reach Boulder, WorldCover elsewhere
        "landcover": [{"type": "urbanwatch", "name": "Denver 2017", "folder": "1pAuYr2OZGfRl6iBTVBNBjyCz261AZU3f"},
                      {"type": "worldcover"}],
    },
    "chicago": {  # added by add_city.py: check the lists below (docs/ADD_A_CITY.md)
        "center": (41.8789, -87.6359, "center"),
        "landcover_year": 2021,  # year of the first land cover source below
        "boundary": "chicago.geojson",
        "max_height": 480.0,  # Willis Tower roof 442 m
        "keep_high_noise": True,  # the 2017 Cook County lidar files the tops of the tallest towers as high noise (class 18)
        "dem": ["IL_MidNorth_D22", "IN_Indiana_Statewide_LiDAR_2017_B17", "IL_4_County_QL1_LiDAR_2016_B16"],
        # newest survey first; drop old surveys that overlap a newer one (an old survey can keep demolished buildings)
        "lidar": [{"type": "ept", "name": "IL_MidNorth_4_D22"}, {"type": "ept", "name": "IN_Statewide_Opt2_B1_2017"}, {"type": "ept", "name": "USGS_LPC_IL_4County_Cook_2017_LAS_2019"}],
        "landcover": [{"type": "ccap_initial", "name": "C-CAP IL 2021", "prefix": "il_2021"},
                      {"type": "ccap_initial", "name": "C-CAP IN 2020", "prefix": "in_2020"},
                      {"type": "ccap_initial", "name": "C-CAP MI 2020", "prefix": "mi_2020"},
                      {"type": "worldcover"}],
    },
}


# Short names you can type instead of the full ones.
ALIASES = {"la": "los_angeles", "losangeles": "los_angeles", "sf": "san_francisco", "philly": "philadelphia", "phl": "philadelphia", "sanfrancisco": "san_francisco", "new_york": "nyc", "nyc_boroughs": "nyc"}


def add_test_areas():
    """Register "<city>_test": a 2 x 2 km square around the city's center, for trying the pipeline quickly.
    It uses the same settings and sources as the city. Its boundary file is written on first use."""
    for city, cfg in list(CITIES.items()):
        if "center" in cfg and not city.endswith("_test"):
            CITIES[f"{city}_test"] = {**cfg, "boundary": None, "test_of": city}


add_test_areas()
