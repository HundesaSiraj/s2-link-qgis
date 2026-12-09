"""Sentinel-2 L2A (harmonized) with Cloud Score+ and optional SCL masking, same-day mosaics, cloud cover over the
area. No qgis imports.

All functions build Earth Engine objects; only the functions named ``fetch_*`` call getInfo (they block, so call
them from a QgsTask).

A *mask* is a dict ``{'cs': 0.60, 'scl': [1, 3, 8, 9, 10]}`` (a bare number is read as ``{'cs': n, 'scl': []}``):
a pixel is clear when its Cloud Score+ cs_cdf >= cs AND its Scene Classification class is not in scl.
"""

import datetime as dt
import math
import time

S2 = 'COPERNICUS/S2_SR_HARMONIZED'
CSP = 'GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED'
BANDS = ['B2', 'B3', 'B4', 'B5', 'B8', 'B8A', 'B11', 'B12']
FIRST_DATE = dt.date(2017, 3, 28)        # start of the S2 L2A + Cloud Score+ archive used here
DEFAULT_CLOUD_THR = 0.60                 # Cloud Score+ clear score per pixel
CHUNK_DAYS = 183                         # Find dates: days per request (~70 dates = ~140 bands)
BUSY_RETRY = (3, 6, 12)                  # s to wait when Earth Engine answers "too many concurrent ..."
DEFAULT_MAX_CLOUD = 10                   # % of the area: days above this are skipped in composites

# Sentinel-2 L2A Scene Classification (SCL). Classes 4 vegetation, 5 bare soil and 6 water are never masked.
SCL_CLASSES = {
    1: 'Saturated or defective',
    2: 'Dark area / topographic shadow',
    3: 'Cloud shadow',
    7: 'Unclassified',
    8: 'Cloud, medium probability',
    9: 'Cloud, high probability',
    10: 'Thin cirrus',
    11: 'Snow or ice',
}
SCL_CLOUD_FALLBACK = [3, 8, 9, 10]      # used where a scene has no Cloud Score+
DEFAULT_SCL = [1, 3, 8, 9, 10]           # the usual "clean" set: defective, shadow, clouds, cirrus
DEFAULT_MASK = {'cs': DEFAULT_CLOUD_THR, 'scl': list(DEFAULT_SCL)}


def as_mask(m):
    if m is None:
        return dict(DEFAULT_MASK)
    if isinstance(m, (int, float)):
        return {'cs': float(m), 'scl': []}
    return {'cs': float(m.get('cs', DEFAULT_CLOUD_THR)), 'scl': [int(c) for c in (m.get('scl') or [])]}


def describe_mask(m):
    m = as_mask(m)
    txt = f"Cloud Score+ cs_cdf >= {m['cs']:.2f}"
    if m['scl']:
        txt += '; SCL classes masked: ' + ', '.join(str(c) for c in m['scl'])
    return txt


def end_exclusive(end_date):
    """filterDate's end is exclusive: the user's end date is included, so add one day."""
    if isinstance(end_date, str):
        end_date = dt.date.fromisoformat(end_date)
    return (end_date + dt.timedelta(days=1)).isoformat()


def raw_collection(ee, region, start, end):
    """Scenes over the area in [start, end] (dates as 'YYYY-MM-DD', end included), with cs_cdf linked."""
    return (ee.ImageCollection(S2)
            .filterBounds(region)
            .filterDate(start, end_exclusive(end))
            .linkCollection(ee.ImageCollection(CSP), ['cs_cdf']))


def _valid(ee, img):
    """Pixels with data. Uses the Scene Classification's NO_DATA class (0), NOT 'every band > 0': in the
    harmonized collection dark water legitimately has 0 in B4/B8 (offset -1000 clamped at 0), and testing the
    bands dropped shorelines and dark water as if they had no image."""
    scl = img.select('SCL')
    return scl.neq(0).And(scl.mask().gt(0))


def _clear(ee, img, m):
    # Cloud Score+ is missing for some scenes: there, fall back to the SCL cloud classes (shadow, clouds, cirrus)
    scl_ok = img.select('SCL').remap(SCL_CLOUD_FALLBACK, [0] * len(SCL_CLOUD_FALLBACK), 1)
    clear = img.select('cs_cdf').gte(m['cs']).unmask(scl_ok)
    if m['scl']:
        bad = img.select('SCL').remap(m['scl'], [1] * len(m['scl']), 0)
        clear = clear.And(bad.Not())
    return clear


def mask_scene(ee, img, mask=None):
    """Reflectance 0–1 with clouds/shadows (Cloud Score+, optional SCL classes) and empty pixels masked."""
    m = as_mask(mask)
    return (img.select(BANDS).multiply(1e-4)
            .updateMask(_clear(ee, img, m).And(_valid(ee, img)))
            .copyProperties(img, ['system:time_start', 'system:index']))


def masked_collection(ee, region, start, end, mask=None):
    return raw_collection(ee, region, start, end).map(lambda i: mask_scene(ee, i, mask))


def daily_collection(ee, region, start, end, mask=None, dates=None):
    """One masked mosaic per acquisition day, so overlapping tiles of the same pass are not counted twice.
    ``dates`` (list of 'YYYY-MM-DD') limits it to those days (e.g. the days under the cloud-cover limit)."""
    col = masked_collection(ee, region, start, end, mask)

    def mk(d):
        d = ee.Date.parse('YYYY-MM-dd', d)
        return col.filterDate(d, d.advance(1, 'day')).mosaic().set('system:time_start', d.millis())
    days = ee.List(dates) if dates is not None else _date_list(ee, col)
    return ee.ImageCollection(days.map(mk)), col


def stats_scale(area_km2, native=20):
    """Pixel size (m) for area statistics: native for small areas, coarser so a request stays < ~1e7 pixels."""
    need = math.sqrt(max(area_km2, 0.0) * 1e6 / 1e7)
    return int(max(native, math.ceil(need / 10.0) * 10))


def _date_list(ee, col):
    return ee.List(col.aggregate_array('system:time_start')) \
        .map(lambda t: ee.Date(t).format('YYYY-MM-dd')).distinct().sort()


def fetch_dates(ee, region, start, end, mask=None, scale=20, check_cancel=None):
    """Every acquisition date in [start, end] with: data_pct (share of the area with data), cloud_pct (share of
    the covered part that is cloud, shadow or otherwise masked) and clear_pct (share of the whole area usable).

    Returns a list of dicts {date, n_tiles, data_pct, cloud_pct, clear_pct, tile_cloud, ids, short_id} sorted
    by date (ids = Earth Engine image IDs of that day; short_id = their last 4 characters).
    Two getInfo per CHUNK_DAYS (half a year): metadata, then one statistic for all dates. A busy answer from
    Earth Engine ("too many concurrent aggregations") is retried after a pause.
    """
    out = []
    y1 = dt.date.fromisoformat(end)
    chunk_start = dt.date.fromisoformat(start)
    m = as_mask(mask)
    while chunk_start <= y1:
        chunk_end = min(chunk_start + dt.timedelta(days=CHUNK_DAYS - 1), y1)
        for attempt, wait in enumerate(BUSY_RETRY + (None,)):
            if check_cancel:
                check_cancel()
            try:
                out.extend(_fetch_dates_chunk(ee, region, chunk_start.isoformat(), chunk_end.isoformat(), m, scale))
                break
            except Exception as e:  # noqa: BLE001 (Earth Engine raises its own exception class)
                if wait is None or 'too many' not in str(e).lower():
                    raise
                time.sleep(wait)
        chunk_start = chunk_end + dt.timedelta(days=1)
    return out


def _fetch_dates_chunk(ee, region, start, end, m, scale):
    """Two requests: (1) image metadata (no pixels); (2) ONE reduceRegion over an image that has two bands per
    date (data, clear). Much faster than one aggregation per date, and within the concurrency limit."""
    raw = raw_collection(ee, region, start, end)
    meta = raw.reduceColumns(ee.Reducer.toList(3), ['system:time_start', 'system:index',
                                                    'CLOUDY_PIXEL_PERCENTAGE']).get('list').getInfo() or []
    days = {}
    for ms, sid, tile_cloud in meta:
        day = dt.datetime.fromtimestamp(ms / 1000.0, dt.timezone.utc).date().isoformat()
        days.setdefault(day, []).append((str(sid), tile_cloud))
    if not days:
        return []

    def flags(img):
        valid = _valid(ee, img)
        clear = _clear(ee, img, m).And(valid)
        return ee.Image.cat(valid.rename('data'), clear.rename('clear')).updateMask(valid) \
            .copyProperties(img, ['system:time_start'])

    flagged = raw.map(flags)
    dates = sorted(days)
    bands = []
    for day in dates:
        d = ee.Date(day)
        key = day.replace('-', '')
        bands.append(flagged.filterDate(d, d.advance(1, 'day')).max().unmask(0)
                     .rename([f'data_{key}', f'clear_{key}']))
    stats = ee.Image.cat(bands).clip(region).reduceRegion(
        ee.Reducer.mean(), region, scale, tileScale=4, maxPixels=1e10, bestEffort=True).getInfo() or {}

    rows = []
    for day in dates:
        key = day.replace('-', '')
        data = stats.get(f'data_{key}') or 0.0
        clear = min(stats.get(f'clear_{key}') or 0.0, data)
        cloud = 100.0 * (data - clear) / data if data > 0 else 100.0
        ids = sorted(sid for sid, _c in days[day])
        tc = [c for _s, c in days[day] if c is not None]
        rows.append({'date': day, 'n_tiles': len(ids), 'ids': ids, 'short_id': '+'.join(i[-4:] for i in ids),
                     'data_pct': round(100.0 * data, 1), 'cloud_pct': round(cloud, 1),
                     'clear_pct': round(100.0 * clear, 1),
                     'tile_cloud': round(sum(tc) / len(tc), 1) if tc else None})
    return rows


def coverage_scale(area_km2):
    """Pixel size (m) for drawing coverage outlines: about 40 000 pixels over the area, never finer than 20 m."""
    return int(max(20, math.ceil(math.sqrt(max(area_km2, 0.0) * 1e6 / 4e4) / 10.0) * 10))


def fetch_coverage(ee, region, date, mask=None, scale=30, epsg=4326):
    """Where one acquisition day really has data over the area, and where it is clear (pixels, not the tile
    footprint: footprints claim 100 % where the swath edge leaves part of the area empty).

    Returns {'covered': GeoJSON geometry or None, 'clear': GeoJSON geometry or None} in EPSG:4326.
    """
    m = as_mask(mask)
    raw = raw_collection(ee, region, date, date)            # already only that day

    def flags(img):
        valid = _valid(ee, img)
        return valid.add(_clear(ee, img, m).And(valid)).updateMask(valid).toByte().rename('v')

    code = raw.map(flags).max().clip(region)                 # 1 = covered but cloudy, 2 = clear
    vec = code.reduceToVectors(geometry=region, crs=ee.Projection(f'EPSG:{epsg}'), scale=scale,
                               geometryType='polygon', eightConnected=False, labelProperty='v',
                               maxPixels=1e10, bestEffort=True, tileScale=4)

    def geom(fc):
        return ee.Algorithms.If(fc.size().gt(0),
                                fc.union(scale).geometry().transform('EPSG:4326', scale / 4.0).simplify(scale / 2.0),
                                None)
    info = ee.Dictionary({'covered': geom(vec), 'clear': geom(vec.filter(ee.Filter.eq('v', 2)))}).getInfo()
    return {'covered': info.get('covered'), 'clear': info.get('clear')}


def usable_dates(rows, max_cloud):
    """Dates with data over the area and cloud cover (over the covered part) at or below max_cloud %."""
    return [r['date'] for r in rows if r['data_pct'] > 0 and r['cloud_pct'] <= max_cloud]


def day_mosaic(ee, region, date, mask=None):
    """All masked scenes of one UTC day mosaicked (tiles and orbits that cut the area)."""
    d = ee.Date(date)
    col = masked_collection(ee, region, date, date, mask)
    return col.mosaic().set('system:time_start', d.millis()), col


def water_mask(ee, img):
    """MNDWI > 0 on a masked reflectance image (for NDTI / NDCI)."""
    return img.normalizedDifference(['B3', 'B11']).gt(0)
