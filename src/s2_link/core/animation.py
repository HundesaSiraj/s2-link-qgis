"""Animation frames of a time series (no qgis imports).

A frame = the index image of one time-series point (a day mosaic, or the median of a month's days), clipped to the
area. Two ways to show it:
- live: ``tile_url`` -> an Earth Engine XYZ tile address (contains the user's Cloud project ID and expires after some
  hours: never written to files or logs; the GUI blanks it in saved QGIS projects),
- offline: ``download_frame`` -> a UInt8 COG in frames/ (Int16 for indices whose range does not fit UInt8).
"""

import concurrent.futures as cf
import os
import shutil

from . import composite, export, indices
from . import sentinel2 as s2
from .indices import PRECISIONS

MAX_PARALLEL = 4


def frame_image(ee, region, key, days, mask):
    """Index image of one point (one day, or the median of several days), clipped to the area."""
    idx = indices.BY_KEY[key]
    mosaics = [s2.day_mosaic(ee, region, d, mask)[0] for d in days]
    if len(mosaics) == 1:
        img = composite.index_image(ee, idx, mosaics[0])
    else:
        img = ee.ImageCollection([composite.index_image(ee, idx, m) for m in mosaics]).median()
    return img.rename(key).clip(region)


def vis_params(idx):
    return {'min': idx.vis[0], 'max': idx.vis[1], 'palette': [c.lstrip('#') for c in idx.palette]}


def tile_url(ee, region, key, days, mask):
    img = frame_image(ee, region, key, days, mask)
    return img.getMapId(vis_params(indices.BY_KEY[key]))['tile_fetcher'].url_format


def tile_urls(ee, cfg, key, points, on_ready, check_cancel):
    """points: [{'date', 'days'}]; calls on_ready(date, url) as each address arrives (4 in parallel)."""
    region = ee.Geometry(cfg['geojson'])
    mask = {'cs': cfg['cloud_thr'], 'scl': list(cfg.get('scl') or [])}

    def one(p):
        check_cancel()
        url = tile_url(ee, region, key, p['days'], mask)
        on_ready(p['date'], url)
        return p['date']

    with cf.ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        futs = [pool.submit(one, p) for p in points]
        for f in cf.as_completed(futs):
            f.result()                     # re-raise the first error (and Cancelled)
    return len(points)


def frame_precision(key):
    return 'uint8' if indices.BY_KEY[key].uint8_ok else 'int16'


def frame_path(cfg, key, date):
    return os.path.join(cfg['folder'], 'frames', cfg['run_id'], f"{cfg['area_name']}_{key}_{date.replace('-', '')}.tif")


def download_frames(ee, cfg, key, points, check_cancel, progress, log):
    """UInt8 (or Int16) COG per point in frames/<run_id>/. Returns {date: path}. Existing files are reused."""
    region = ee.Geometry(cfg['geojson'])
    mask = {'cs': cfg['cloud_thr'], 'scl': list(cfg.get('scl') or [])}
    idx = indices.BY_KEY[key]
    prec = frame_precision(key)
    px = idx.native_px
    out = {}
    workdir = os.path.join(cfg['folder'], 'frames', cfg['run_id'], '_tmp')
    try:
        for i, p in enumerate(points):
            check_cancel()
            dst = frame_path(cfg, key, p['date'])
            if not os.path.exists(dst):
                enc = export.encode(ee, frame_image(ee, region, key, p['days'], mask), idx, prec)
                tiles = export.download(ee, enc, cfg['epsg'], px, cfg['bbox_utm'], PRECISIONS[prec]['bytes'],
                                        workdir, check_cancel)
                meta = {'INDEX': key, 'LABEL': idx.label, 'DATE': p['date'],
                        'DAYS': ', '.join(p['days']), 'CLOUD_MASK': s2.describe_mask(mask), 'PIXEL_M': px,
                        'PRECISION': PRECISIONS[prec]['label'],
                        'SOURCE': f"Contains modified Copernicus Sentinel data {p['date'][:4]}; processed in "
                                  'Google Earth Engine',
                        'PRODUCER': f"S2 Link {cfg.get('plugin_version', '')}".strip()}
                export.write_cog(tiles, dst, prec, key, meta)
                for t in tiles:
                    if os.path.exists(t):
                        os.remove(t)
            out[p['date']] = dst
            progress(100.0 * (i + 1) / len(points))
        log(f'{len(out)} frame(s) of {key} saved in frames/{cfg["run_id"]}/ ({PRECISIONS[prec]["label"]}).')
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return out
