<p align="center"><img src="docs/images/icon.png" width="96" alt="S2 Link icon"></p>

<h1 align="center">S2 Link</h1>

<p align="center"><b>Sentinel-2 spectral indices from Google Earth Engine, in QGIS</b><br>
Period and seasonal composites · single acquisitions · area time series with chart, map animation and Excel/CSV</p>

<p align="center">
<img alt="QGIS" src="https://img.shields.io/badge/QGIS-3.34%2B-589632">
<img alt="Licence" src="https://img.shields.io/badge/licence-GPL--2.0--or--later-1565C0">
<img alt="Version" src="https://img.shields.io/badge/version-1.0.3-F7941D">
</p>

S2 Link computes Sentinel-2 spectral indices in **Google Earth Engine** and brings the results into QGIS as light
Cloud-Optimised GeoTIFFs, interactive charts and tables, ready for water-resource, vegetation, drought and land
monitoring. Everything happens in one docked panel, in four steps: **area → indices → mode and period → run**.

<p align="center">
<img src="docs/images/map_mndwi_composite.png" width="48%" alt="MNDWI median composite, summer 2024">
<img src="docs/images/map_ndvi_composite.png" width="48%" alt="NDVI median composite, summer 2024">
</p>
<p align="center"><sub>MNDWI (left) and NDVI (right) median composites of June–August 2024 over the south shore of
Lake Garda, northern Italy (Sirmione, Peschiera del Garda and the Mincio river). Contains modified Copernicus Sentinel
data 2024, processed in Google Earth Engine.</sub></p>

## Features

- **Area of interest** from a layer (or its selected features), a file (Shapefile, GeoPackage, GeoJSON, KML, …)
  or drawn on the map. Its area is measured in km² in the area's UTM zone. Each area gets its own folder and
  GeoPackage catalogue.
- **16 indices** in five groups, with presets for water management and vegetation (see the
  [index catalogue](docs/USER_GUIDE.md#index-catalogue)).
- **Period composite**: median, mean, minimum, maximum, 10th or 90th percentile of the clear days of a period,
  with an optional clear-day count map.
- **Seasonal composite**: any months (presets DJF, MAM, JJA, SON); one map per year or one pooled over all years.
  A season that crosses New Year belongs to the year in which it starts, and incomplete seasons are skipped unless
  you ask for them.
- **Single acquisition**: a date table with area cover, cloud and usable share per date; merge two or three
  dates when one does not cover the area, and see on the map which part each date covers.
- **Time series**: mean, median, standard deviation, 10th and 90th percentile of the area per date (or per month),
  as an interactive chart (hover values, zoom, pan, PNG) and Excel/CSV tables.
- **Map animation** synced with the chart: play, step or click a date on the chart. Live Earth Engine tiles,
  or frames saved for offline use.
- **Cloud masking** with Cloud Score+ (Scene Classification fallback, optional SCL classes) and a maximum cloud
  cover measured over *your area*, not the whole satellite tile.
- **Light outputs**: compressed Cloud-Optimised GeoTIFFs (Int16 scaled by default, UInt8 or Float32 on request)
  with a QGIS style file, metadata (index, formula, period, mask, data credit) and a run catalogue.
- Runs in the background (cancellable), with a progress bar and plain-language error messages.

## Requirements

1. **QGIS 3.34 or newer** (Windows, Linux, macOS).
2. The official **[Google Earth Engine](https://plugins.qgis.org/plugins/ee_plugin/)** QGIS plugin, which provides
   the Earth Engine Python library. The QGIS Plugin Manager offers to install it with S2 Link.
3. A Google account with **Earth Engine access** and your **own Google Cloud project** registered for Earth Engine
   ([how to get access](https://developers.google.com/earth-engine/guides/access)). Earth Engine is free for
   non-commercial use.

## Installation

- **From QGIS:** *Plugins → Manage and Install Plugins…*, search for **S2 Link**, then *Install*.
- **From a zip:** download `s2_link-1.0.3.zip` from the [releases](https://github.com/HundesaSiraj/s2-link-qgis/releases),
  then *Plugins → Manage and Install Plugins… → Install from ZIP*.

## Quick start

1. Click the **S2 Link** toolbar button. At the top of the panel, type your Cloud project ID and click
   **Connect** (the first time, **Sign in with Google**).
2. **Area:** pick a layer, a file or draw a polygon, then **Continue**.
3. **Indices:** tick the indices (or a preset).
4. **Mode and period:** choose the dates and what to make.
5. **Run:** the maps are added to the panel's own layer group, or the chart and animation appear.

The [user guide](docs/USER_GUIDE.md) explains every step and option.

<p align="center">
<img src="docs/images/step3_seasonal.png" width="32%" alt="Seasonal composite options">
<img src="docs/images/step3_single_dates.png" width="32%" alt="Date table of single acquisitions">
<img src="docs/images/step4_timeseries.png" width="32%" alt="Time-series chart and animation">
</p>

## Outputs

```
<output folder>/<Area>/
  <Area>.gpkg           area outline + catalogue tables: runs, rasters, dates, timeseries
  rasters/              <Area>_<INDEX>_<tag>.tif (Cloud-Optimised GeoTIFF) + .qml style
  tables/               <Area>_timeseries_<run>.xlsx / .csv
  frames/<run>/         animation frames, if you save them for offline use
  run_<run>.json        the settings of each run (reproducibility)
```

Integer outputs carry a GDAL scale and offset, so QGIS and GDAL read the real index values. Int16 stores
`value × 10000` (step 0.0001, about half the size of Float32).

## Privacy

You type your own Cloud project ID. It is kept only if you tick *Remember on this computer* (QGIS settings), and it
is never written to output files, run files or tables. The animation's Earth Engine tile address contains it, so
S2 Link blanks that address when you save a QGIS project. All processing runs under your own Google account and
quota.

## Limitations

- Sentinel-2 Level-2A surface reflectance (harmonized collection) from 2017-03-28 onwards.
- Cloud masking is good but not perfect: haze, thin cloud, shadows, snow and sun glint over water may remain or
  be masked.
- NDTI and NDCI are relative water-quality indicators, computed over water only; they are not concentrations.
- A per-date time series can alternate between the two Sentinel-2 orbits (different view angle and glint),
  especially over water. The monthly option smooths this.
- Earth Engine limits the work per request: very long periods, very large areas or fine pixels can time out.
  Prefer short windows and small areas, or a coarser pixel.

## Terms and data credits

- Earth Engine is free for non-commercial use (research, education, non-profit) only, unless your Cloud project is
  registered for commercial use. See the [Earth Engine terms](https://earthengine.google.com/terms/).
- **Contains modified Copernicus Sentinel data [year], processed in Google Earth Engine.** This credit is written
  into every output's metadata. Cloud masks: Google Cloud Score+.

## Contributing and support

Bug reports and ideas are welcome in the [issue tracker](https://github.com/HundesaSiraj/s2-link-qgis/issues).
Please include your QGIS version, the step and the message shown. **Never post your Cloud project ID or
screenshots that show it.**

## Licence

S2 Link is free software under the **GNU General Public License v2.0 or later**: see [LICENSE](LICENSE).

## Author

**Hundesa Siraj Mohammed**: Remote Sensing Specialist, Climate Data Analyst, Hydrogeologist and WebGIS Expert.
S2 Link is a companion of the [DSS Link](https://github.com/HundesaSiraj/dss-link-qgis) QGIS plugin.
