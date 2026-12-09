# Changelog

## 1.0.3 (2026-12-09)

- Earth Engine downloads go through an opener that can only use https (no `file://`, `ftp://` or plain `http://`).
- The plugin package no longer contains scanner configuration files (`.bandit`, `.flake8`); it passes the
  plugins.qgis.org checks with their standard rules.

## 1.0.2 (2026-12-09)

- Qt6 / QGIS 4 compatibility: two QGIS enums (`QgsVectorFileWriter.WriterError`, the polygon layer filter) are
  written in their fully scoped form, as reported by the plugins.qgis.org Qt6 check.
- Fixed: the time-series chart did not open on QGIS 3.34, whose matplotlib (3.5) has no `set_layout_engine`.

## 1.0.1 (2026-12-09)

- Fixed: in a narrow panel the time-series chart could collapse to a thin strip at the left when its legend was
  wider than the plot. The legend now wraps onto more rows and can no longer squeeze the chart.

## 1.0.0 (2026-12-09)

First public release.

- Area of interest from a layer, a file or drawn on the map; area in km² in its UTM zone; one folder and
  GeoPackage catalogue per area.
- 16 Sentinel-2 indices in five groups (water, vegetation, water quality, moisture and drought, land and fire),
  with presets.
- Period composites (median, mean, min, max, p10, p90) with an optional clear-day count map.
- Seasonal composites: any months, one map per year or pooled; wrap-around seasons belong to the start year;
  incomplete seasons skipped by default.
- Single acquisitions: date table (cover, cloud, usable share), merging of up to three dates, coverage drawn on
  the map.
- Area time series (mean, median, std, p10, p90 per date or per month) with an interactive chart and Excel/CSV
  tables.
- Map animation synced with the chart; live Earth Engine tiles or frames saved for offline use.
- Cloud Score+ masking with Scene Classification fallback and optional SCL classes; maximum cloud cover measured
  over the area.
- Cloud-Optimised GeoTIFF outputs (Int16 scaled by default) with QGIS style files and full metadata.
