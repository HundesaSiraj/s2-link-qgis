"""Period composites and single-acquisition images of an index. No qgis imports.

The index is computed per scene and THEN reduced over time (median of NDVI, not NDVI of median bands).
"""

from . import sentinel2 as s2

STATISTICS = {
    'median': 'Median',
    'mean': 'Mean',
    'min': 'Minimum',
    'max': 'Maximum',
    'p10': '10th percentile',
    'p90': '90th percentile',
}


class NoImages(Exception):
    """No clear Sentinel-2 observation for the request."""


def _reducer(ee, stat):
    return {
        'median': ee.Reducer.median(),
        'mean': ee.Reducer.mean(),
        'min': ee.Reducer.min(),
        'max': ee.Reducer.max(),
        'p10': ee.Reducer.percentile([10]),
        'p90': ee.Reducer.percentile([90]),
    }[stat]


def index_image(ee, idx, img, water_only=None):
    """The index of one masked reflectance image; NDTI/NDCI are masked to water (MNDWI > 0) by default."""
    out = idx.compute(img)
    if water_only if water_only is not None else idx.water_only:
        out = out.updateMask(s2.water_mask(ee, img))
    return out


def period_composite(ee, idx, region, start, end, stat='median', mask=None, water_only=None, dates=None):
    """(index image, count image, daily collection) for a period composite. Nothing is fetched here.
    The index is computed per acquisition DAY (same-day mosaic), then reduced over time.
    ``dates`` limits the composite to those days (the days under the cloud-cover limit)."""
    daily, _scenes = s2.daily_collection(ee, region, start, end, mask, dates)
    per_day = daily.map(lambda i: index_image(ee, idx, i, water_only))
    comp = per_day.reduce(_reducer(ee, stat)).rename(idx.key).clip(region)
    count = per_day.map(lambda i: i.mask().rename('n')).sum().toUint16().rename('count').clip(region)
    return comp, count, daily


def single_date(ee, idx, region, date, mask=None, water_only=None):
    """(index image, scene collection) for one acquisition day (same-day mosaic), or for several days merged
    when ``date`` is a list: the first day is used first, the next ones only fill its gaps and clouds."""
    dates = list(date) if isinstance(date, (list, tuple)) else [date]
    mosaics, cols = [], []
    for d in dates:
        m, col = s2.day_mosaic(ee, region, d, mask)
        mosaics.append(m)
        cols.append(col)
    if len(mosaics) == 1:
        img = mosaics[0]
    else:   # ImageCollection.mosaic() puts the LAST image on top: reverse so the first date wins
        img = ee.ImageCollection(mosaics[::-1]).mosaic().set('system:time_start',
                                                             mosaics[0].get('system:time_start'))
    col = cols[0]
    for extra in cols[1:]:
        col = col.merge(extra)
    return index_image(ee, idx, img, water_only).clip(region), col


def tag_for(mode, start, end, stat=None, date=None):
    """File-name tag (DESIGN §4): median_20240101-20240331 or 20240714."""
    if mode == 'single':
        dates = list(date) if isinstance(date, (list, tuple)) else [date]
        return '+'.join(d.replace('-', '') for d in dates)
    return f'{stat}_{start.replace("-", "")}-{end.replace("-", "")}'


def clear_count(ee, region, start, end, mask=None, dates=None):
    """Number of clear acquisition DAYS per pixel in the period (UInt16)."""
    daily, _scenes = s2.daily_collection(ee, region, start, end, mask, dates)
    return daily.map(lambda i: i.select('B4').mask().rename('n')).sum().toUint16().rename('count').clip(region)
