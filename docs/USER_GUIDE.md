# S2 Link user guide (version 1.0.1)

S2 Link works in one docked panel. At the top you connect to Earth Engine; below it, four steps lead from an area
to finished maps, charts and tables. You can go back to any step at any time.

- [Before you start](#before-you-start)
- [Connect to Earth Engine](#connect-to-earth-engine)
- [Step 1: Area](#step-1-area)
- [Step 2: Indices](#step-2-indices)
- [Step 3: Mode and period](#step-3-mode-and-period)
- [Step 4: Run and results](#step-4-run-and-results)
- [Output files](#output-files)
- [Index catalogue](#index-catalogue)
- [Tips and troubleshooting](#tips-and-troubleshooting)

## Before you start

1. Install the official **Google Earth Engine** QGIS plugin (the Plugin Manager offers it together with S2 Link).
   S2 Link uses the Earth Engine Python library that comes with it.
2. Have a Google account with Earth Engine access and a Google Cloud project registered for Earth Engine
   ([how to get access](https://developers.google.com/earth-engine/guides/access)). Use is free for
   non-commercial purposes.

## Connect to Earth Engine

- Type your **Cloud project ID** (the ID, not the project name) and click **Connect**. If you have never signed
  in on this computer, click **Sign in with Google** first; a browser window opens.
- Tick **Remember on this computer** only if you want S2 Link to fill the ID next time. Nothing is pre-filled
  otherwise, and the ID is never written to any output.
- The steps unlock once the connection is confirmed.

## Step 1: Area

![Step 1](images/step1_area.png)

- **From a layer in the project**: any polygon layer, or only its selected features.
- **From a file**: Shapefile, GeoPackage, GeoJSON, KML/KMZ, FlatGeobuf or GML.
- **Draw on the map**: left click adds a point; right or double click finishes; Backspace undoes; Esc cancels.

The area is measured in km² (hectares below 1 km²) in its UTM zone. Give it a name and click **Continue**: S2 Link
creates the area folder and its GeoPackage. If the folder already exists you can open it (earlier results are
kept) or start a new one. **Change…** sets the main output folder.

## Step 2: Indices

![Step 2](images/step2_indices.png)

Tick one or more indices, or use a preset (**Water management**, **Vegetation**). Each index shows a one-line
description; the formulas are in the [index catalogue](#index-catalogue). Your selection is remembered.

## Step 3: Mode and period

Choose the period (Sentinel-2 Level-2A data start on 2017-03-28), then what to make.

### Period composite

One map per index for the whole period. **Statistic**: median (default, robust to left-over clouds), mean,
minimum, maximum, 10th or 90th percentile of each pixel's clear observations. The index is computed per acquisition
day (same-day tiles are mosaicked first) and then combined, and days with more cloud over the area than the
limit in Advanced settings are skipped.

### Seasonal composite

![Seasonal](images/step3_seasonal.png)

- Tick the months, or use a preset: **DJF**, **MAM**, **JJA**, **SON**. Any combination works (e.g. Jan + Jul).
- **One map per year** or **one map pooled over all the years**.
- A season that crosses New Year belongs to the year in which it starts (Dec 2023 – Feb 2024 = season 2023).
- **Skip seasons cut off by the start or end of the period** (on by default): an incomplete season is not
  comparable with complete ones. The preview lists every season: ✔ complete, ◐ incomplete but used, ✖ skipped.

### Single acquisition

![Single](images/step3_single_dates.png)

Click **Find dates**: S2 Link measures every acquisition date over *your area*: **Covers** (share of the area
inside the image), **Cloud** (share of the covered part that is cloudy or masked) and **Usable** (share of the
whole area that is clear). ★ marks dates under the cloud limit with full cover; grey dates are over the limit.

- Tick one date. If no single date covers the whole area (it lies across the edge of the satellite passes),
  tick a second or third date to **merge** them: the first date is used first, the others only fill its gaps.
- **Show on the map which part of the area each ticked date covers**: filled = the part each date gives,
  outline = where its image is, red = still missing.
- The **Image** column shows the last characters of the Sentinel-2 tile IDs of that day.

### Time series

![Time series](images/step3_timeseries.png)

- **One point per**: every usable date, or monthly (the median of the month's usable dates).
- **Use a date when at least … of the area is usable** (default 60 %): dates with less usable area would bias the
  area statistics. They are kept in the table (marked `used = 0`) and drawn as grey ticks, so you can see the gaps.
- For each point: mean, median, standard deviation, 10th and 90th percentile and pixel count over the area,
  computed in the area's UTM zone at the finest pixel of the selected indices (coarser for very large areas).

### Advanced settings

![Advanced](images/step3_period_advanced.png)

- **Max cloud cover over the area** (default 10 %): composites use only days at or below it.
- **Pixel clear score (Cloud Score+) ≥** (default 0.60): higher is stricter.
- **Also mask with the Scene Classification (SCL)**: the standard classes are 1 (saturated/defective), 3 (cloud
  shadow), 8, 9 (cloud) and 10 (thin cirrus). Where Cloud Score+ is missing, the SCL cloud classes are used
  automatically.
- **Pixel size**: native (10 m or 20 m per index) or 10, 20, 30 or 60 m.
- **Output precision**: Compact Int16 (step 0.0001, recommended), Smallest UInt8 (step 0.01, for indices within
  −1…1.54) or Full Float32.
- **Also save the number of clear days per pixel** (composites).

## Step 4: Run and results

![Run](images/step4_run_maps.png)

Check the summary and click **Run in Earth Engine**. The work runs in the background; **Cancel** stops after the
current step and keeps the maps finished so far. The log tells you what happens (days used, sizes, values).

- **Maps**: every map is added to the panel's own layer group (*S2 Link · <Area>*) below the area outline, with
  the index palette. Tick or untick a map in the list to show or hide it. A map theme with the same name is
  updated so a print layout can follow it.
- **Time series**: the chart and the animation appear instead of the map list.

![Time series results](images/step4_timeseries.png)

- **Chart**: point at a date for its values; Ctrl + wheel zooms in time (the plain wheel scrolls the panel);
  drag pans; double-click resets. Choose one index to see its p10–p90 spread. **Larger chart…** opens a big
  window; **Save PNG…** saves the chart at 200 dpi; **Open table** opens the Excel file.
- **Animation on the map**: ◀ ▶ step through the dates, **Play** runs them at the chosen speed, the slider
  jumps, and a click on the chart shows that date. One layer, *Animation · <index> · <date>*, changes in place.
  Frames come live from Earth Engine; **Save frames (offline)** downloads them as small GeoTIFFs so the animation
  also works without internet.

## Output files

```
<output folder>/<Area>/
  <Area>.gpkg           aoi (outline) + tables: runs, rasters, dates, timeseries
  rasters/              <Area>_<INDEX>_<tag>.tif  + <same name>.qml (style, loaded automatically by QGIS)
  tables/               <Area>_timeseries_<run>.xlsx and .csv
  frames/<run>/         saved animation frames (UInt8, or Int16 for wide-range indices)
  run_<run>.json        all settings of the run (without your project ID)
```

- **Tags**: `median_20240601-20240831` (period), `median_season-JJA_2024` (one season-year),
  `median_season-JJA_2023-2024` (pooled), `20240604` or `20240604+20240607` (single or merged dates).
- **GeoTIFFs** are Cloud-Optimised, DEFLATE-compressed, in the area's UTM zone, with a GDAL scale/offset for
  integer types (QGIS shows the real values) and NoData −32768 (Int16), 255 (UInt8) or −9999 (Float32).
- **Metadata** in each file: index, formula, reference, mode, period, statistic, cloud mask, pixel size, precision,
  number of days or scenes, and the data credit.
- **CSV** files are UTF-8 with a short header (lines starting with `#`) describing the run.

## Index catalogue

Reflectance = DN × 0.0001 (Sentinel-2 L2A, harmonized). Values are computed per acquisition day.

| Index | Group | Formula (Sentinel-2 bands) | Native pixel | Reference |
|---|---|---|---|---|
| NDWI | Water | `(B3 − B8) / (B3 + B8)` | 10 m | McFeeters 1996 |
| MNDWI | Water | `(B3 − B11) / (B3 + B11)` | 20 m | Xu 2006 |
| AWEInsh | Water | `4·(B3 − B11) − (0.25·B8 + 2.75·B12)` | 20 m | Feyisa et al. 2014 |
| AWEIsh | Water | `B2 + 2.5·B3 − 1.5·(B8 + B11) − 0.25·B12` | 20 m | Feyisa et al. 2014 |
| NDVI | Vegetation | `(B8 − B4) / (B8 + B4)` | 10 m | Rouse et al. 1974 |
| SAVI | Vegetation | `1.5·(B8 − B4) / (B8 + B4 + 0.5)` | 10 m | Huete 1988 |
| MSAVI2 | Vegetation | `(2·B8 + 1 − √((2·B8 + 1)² − 8·(B8 − B4))) / 2` | 10 m | Qi et al. 1994 |
| EVI | Vegetation | `2.5·(B8 − B4) / (B8 + 6·B4 − 7.5·B2 + 1)` | 10 m | Huete et al. 2002 |
| GNDVI | Vegetation | `(B8 − B3) / (B8 + B3)` | 10 m | Gitelson et al. 1996 |
| NDRE | Vegetation | `(B8A − B5) / (B8A + B5)` | 20 m | Barnes et al. 2000 |
| NDTI | Water quality (relative, water only) | `(B4 − B3) / (B4 + B3)` | 10 m | Lacaux et al. 2007 |
| NDCI | Water quality (relative, water only) | `(B5 − B4) / (B5 + B4)` | 20 m | Mishra & Mishra 2012 |
| NDMI | Moisture & drought | `(B8 − B11) / (B8 + B11)` | 20 m | Gao 1996 |
| NBR | Land & fire | `(B8 − B12) / (B8 + B12)` | 20 m | Key & Benson 2006 |
| NDBI | Land & fire | `(B11 − B8) / (B11 + B8)` | 20 m | Zha et al. 2003 |
| BSI | Land & fire | `((B11 + B4) − (B8 + B2)) / ((B11 + B4) + (B8 + B2))` | 20 m | Rikimaru et al. 2002 |

NDTI and NDCI are masked to water (MNDWI > 0) and are relative indicators, not concentrations.

## Tips and troubleshooting

- **Start small**: a 2–3 month window over a small area runs in seconds. Long periods and very large areas take
  longer and can reach Earth Engine's limits.
- **"Earth Engine is busy"**: too many requests at once from your project. Wait a minute and run again.
- **"The calculation took too long" / "memory limit"**: shorten the period, use a smaller area or a coarser pixel.
- **"This Cloud project is not registered for Earth Engine"**: register it (free for non-commercial use) and try
  again.
- **Your sign-in expired**: click **Sign in with Google** again.
- **A per-date time series zigzags over water**: the two Sentinel-2 orbits see the water at different angles (sun
  glint). Use the monthly option, or compare dates of the same orbit.
- **Save your QGIS project** yourself after a run if you want to keep the layers; S2 Link never saves it for you.

When you report a problem in the [issue tracker](https://github.com/HundesaSiraj/s2-link-qgis/issues), include
the QGIS version, the step and the message, but **never your Cloud project ID**.

---

Contains modified Copernicus Sentinel data, processed in Google Earth Engine. S2 Link is licensed under the
GNU General Public License v2.0 or later.
