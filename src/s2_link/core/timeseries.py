"""Area statistics of the indices over time (per usable acquisition day, or monthly median). No qgis imports.

Statistics per date and index over the area: mean, median, std, p10, p90, n_px (DESIGN §5/§6).
Every date found is kept in the result; dates with less usable area than ``min_clear`` are flagged (used=False)
so the user can see why they are missing.

Speed: like Find dates, a chunk of dates becomes ONE image (one band per date × index) and ONE reduceRegion, instead
of one aggregation per date (which is slow and hits "Too many concurrent aggregations").
"""

import math
import time

from . import composite, indices
from . import sentinel2 as s2

STATS = ('mean', 'median', 'std', 'p10', 'p90', 'n_px')
MAX_BANDS_PER_REQUEST = 60
MAX_PIXELS_PER_REQUEST = 1e7
DEFAULT_MIN_CLEAR = 60


def stats_scale(area_km2, keys):
    """Native pixel of the finest index for small areas; coarser for big ones (each band < ~1e7 pixels)."""
    native = min(indices.BY_KEY[k].native_px for k in keys)
    need = math.sqrt(max(area_km2, 0.0) * 1e6 / MAX_PIXELS_PER_REQUEST)
    return int(max(native, math.ceil(need / 10.0) * 10))


def _reducer(ee):
    return (ee.Reducer.mean()
            .combine(ee.Reducer.median(), sharedInputs=True)
            .combine(ee.Reducer.stdDev(), sharedInputs=True)
            .combine(ee.Reducer.percentile([10, 90]), sharedInputs=True)
            .combine(ee.Reducer.count(), sharedInputs=True))


def _point_bands(ee, region, keys, days, mask, tag):
    """One band per index for one point, named '<KEY>_<tag>': the day mosaic's index, or for a month the median
    of its days' indices (each day mosaic is built once and shared by all indices)."""
    mosaics = [s2.day_mosaic(ee, region, d, mask)[0] for d in days]
    out = []
    for k in keys:
        idx = indices.BY_KEY[k]
        if len(mosaics) == 1:
            img = composite.index_image(ee, idx, mosaics[0])
        else:
            img = ee.ImageCollection([composite.index_image(ee, idx, m) for m in mosaics]).median()
        out.append(img.rename(f'{k}_{tag}'))
    return out


def _reduce_chunk(ee, region, images, scale, crs, check_cancel, busy_retry=(3, 6, 12)):
    """images: list of single-band images with unique names -> dict of stats (one getInfo, retried when busy).
    crs = the area's UTM zone: without it a mosaic is reduced in EPSG:4326, whose "10 m" pixels are not square
    (about 8 × 10 m at 36° N), so pixel counts were wrong."""
    img = ee.Image.cat(images).clip(region)
    req = img.reduceRegion(_reducer(ee), region, scale, crs, tileScale=4, maxPixels=1e10, bestEffort=False)
    for wait in busy_retry + (None,):
        check_cancel()
        try:
            return req.getInfo() or {}
        except Exception as e:  # noqa: BLE001 (Earth Engine raises its own exception class)
            if wait is None or 'too many' not in str(e).lower():
                raise
            time.sleep(wait)
    return {}


def _row(stats, band, base):
    g = stats.get
    n = g(f'{band}_count')
    return {**base,
            'mean': g(f'{band}_mean'), 'median': g(f'{band}_median'), 'std': g(f'{band}_stdDev'),
            'p10': g(f'{band}_p10'), 'p90': g(f'{band}_p90'), 'n_px': int(n) if n is not None else 0}


def compute(ee, cfg, check_cancel, progress, log):
    """cfg: geojson, km2, start, end, indices, cloud_thr, scl, ts_step ('date' | 'month'), min_clear.

    Returns {'rows': [...], 'scale_m': int, 'n_dates': int, 'n_used': int}; rows have date, index, used, mean, median,
    std, p10, p90, n_px, data_pct, cloud_pct, clear_pct, n_days, scale_m.
    """
    region = ee.Geometry(cfg['geojson'])
    keys = list(cfg['indices'])
    mask = {'cs': cfg['cloud_thr'], 'scl': list(cfg.get('scl') or [])}
    min_clear = float(cfg.get('min_clear', DEFAULT_MIN_CLEAR))
    scale = stats_scale(cfg.get('km2', 0), keys)

    log('Measuring cover and cloud of every acquisition day over the area…')
    days = s2.fetch_dates(ee, region, cfg['start'], cfg['end'], mask, s2.stats_scale(cfg.get('km2', 0)),
                          check_cancel)
    used = [d for d in days if d['clear_pct'] >= min_clear]
    log(f'{len(days)} acquisition days; {len(used)} have at least {min_clear:g} % of the area usable.')
    if not used:
        raise composite.NoImages(f'No date has {min_clear:g} % of the area usable in this period. Lower '
                                 '"Minimum usable share", or choose another period.')
    progress(10)

    # one "point" per usable day, or per month (median of that month's usable days)
    if cfg.get('ts_step', 'date') == 'month':
        months = {}
        for d in used:
            months.setdefault(d['date'][:7], []).append(d)
        points = []
        for ym in sorted(months):
            ds = months[ym]
            points.append({'date': f'{ym}-15', 'days': [x['date'] for x in ds], 'n_days': len(ds),
                           'data_pct': None, 'cloud_pct': None,
                           'clear_pct': round(sum(x['clear_pct'] for x in ds) / len(ds), 1)})
        log(f'{len(points)} months with usable days (monthly median of the usable days).')
    else:
        points = [{'date': d['date'], 'days': [d['date']], 'n_days': 1, 'data_pct': d['data_pct'],
                   'cloud_pct': d['cloud_pct'], 'clear_pct': d['clear_pct']} for d in used]

    per_chunk = max(2, MAX_BANDS_PER_REQUEST // len(keys))
    log(f'Statistics at {scale} m, {len(points)} point(s) × {len(keys)} index(es), '
        f'{math.ceil(len(points) / per_chunk)} request(s)…')
    rows = []
    for c0 in range(0, len(points), per_chunk):
        check_cancel()
        chunk = points[c0:c0 + per_chunk]
        images = []
        for p in chunk:
            images += _point_bands(ee, region, keys, p['days'], mask, p['date'].replace('-', ''))
        stats = _reduce_chunk(ee, region, images, scale, f"EPSG:{cfg['epsg']}", check_cancel)
        for p in chunk:
            tag = p['date'].replace('-', '')
            base = {'date': p['date'], 'used': True, 'data_pct': p['data_pct'], 'cloud_pct': p['cloud_pct'],
                    'clear_pct': p['clear_pct'], 'n_days': p['n_days'], 'scale_m': scale,
                    'step': cfg.get('ts_step', 'date'), 'days': list(p['days'])}
            for k in keys:
                rows.append(_row(stats, f'{k}_{tag}', {**base, 'index': k}))
        progress(10 + 85 * min(1.0, (c0 + len(chunk)) / len(points)))

    # skipped days are kept (flagged) so the table shows why they are missing
    if cfg.get('ts_step', 'date') == 'date':
        for d in days:
            if d['clear_pct'] < min_clear:
                for k in keys:
                    rows.append({'date': d['date'], 'index': k, 'used': False, 'mean': None, 'median': None,
                                 'std': None, 'p10': None, 'p90': None, 'n_px': 0, 'data_pct': d['data_pct'],
                                 'cloud_pct': d['cloud_pct'], 'clear_pct': d['clear_pct'], 'n_days': 0,
                                 'scale_m': scale})
    rows.sort(key=lambda r: (r['date'], keys.index(r['index'])))
    return {'rows': rows, 'scale_m': scale, 'n_dates': len(days), 'n_used': len(points),
            'skipped': [d for d in days if d['clear_pct'] < min_clear]}


CSV_COLUMNS = ('date', 'index', 'used', 'mean', 'median', 'std', 'p10', 'p90', 'n_px', 'clear_pct', 'cloud_pct',
               'data_pct', 'n_days', 'scale_m')


def table_rows(rows):
    """Rows rounded for the CSV / Excel / GeoPackage (index values 4 decimals, shares 1 decimal)."""
    out = []
    for r in rows:
        o = {}
        for c in CSV_COLUMNS:
            v = r.get(c)
            if c in ('mean', 'median', 'std', 'p10', 'p90') and v is not None:
                v = round(float(v), 4)
            elif c in ('clear_pct', 'cloud_pct', 'data_pct') and v is not None:
                v = round(float(v), 1)
            elif c == 'used':
                v = 1 if v else 0
            o[c] = v
        out.append(o)
    return out


def write_csv(path, rows, header_lines=()):
    """UTF-8 with BOM (Excel opens it correctly); '#' lines on top describe the run."""
    import csv
    import os
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        for line in header_lines:
            f.write(f'# {line}\n')
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for r in table_rows(rows):
            w.writerow({k: ('' if v is None else v) for k, v in r.items()})
    return path


def year_span(rows):
    ys = sorted({r['date'][:4] for r in rows if r.get('used')})
    if not ys:
        return ''
    return ys[0] if len(ys) == 1 else f'{ys[0]}-{ys[-1]}'
