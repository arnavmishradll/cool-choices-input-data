# SOLWEIG input data (NO-HEAT VIP, Cool Choices)

This repository has two parts:

## 1. The pipeline: get the input data for a city → [`pipeline/`](pipeline/)

One command builds the rasters SOLWEIG needs for a US city from free public data: DEM, DSM, land cover (1 m, updated with Dynamic World) and tree canopy (lidar and Meta), all on one 1 m grid.

```
python get_city_data.py atlanta
```

**New students start here: [pipeline/README.md](pipeline/README.md)**. It covers setup, a 2 × 2 km test run, a whole city, and adding a new city.

## 2. The findings website

Slides on how the data for 13 cities was built and checked: sources, fixes, validation against landmarks, the Dynamic World comparison, the Cool Routes prototype, and the final presentation.

Site: https://arnavmishradll.github.io/cool-choices-input-data/

The page is a slideshow: use the arrows in the top right or the arrow keys. The source maps, 3D blocks (with a sun and shadow simulator) and validation sheets are interactive. The site's files are `index.html`, `route.html` and `data/`.

Data sources: USGS 3DEP, NOAA Digital Coast, UrbanWatch, NOAA C-CAP, ESA WorldCover, Google Dynamic World, Meta / WRI canopy height v2, NAIP, Overture Maps, Microsoft building footprints. Landmark photos are from Wikimedia Commons, credited on each validation sheet.
