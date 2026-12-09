"""One processing run (period / seasonal composite, single acquisition, or time series) for one or more indices.
No qgis imports.

``run(ee, cfg, check_cancel, progress, log)`` does all Earth Engine work and writes the COG files; it returns plain
data for the GUI thread (catalogue rows and layers are written there).

A run is a list of JOBS (one image each: the period, one season-year, the pooled season, or the ticked dates);
every job makes one map per index (+ the clear-day count for composites).

cfg keys: run_id, area_name, folder, geojson, epsg, bbox_utm, mode ('period' | 'seasonal' | 'single' |
'timeseries'), start, end,
date/dates, stat, months, per_year, skip_partial, indices [keys], cloud_thr (Cloud Score+), scl [classes],
max_cloud (%), pixel ('native' | metres), precision, count_band, plugin_version; time series: ts_step
('date' | 'month'), min_clear (%).
The Earth Engine project is NOT part of cfg (it is never written to run files).
"""

import datetime as dt
import os
import shutil
import time

from . import composite, export, indices
from . import seasons as ss
from .indices import PRECISIONS


def raster_path(cfg, key, tag):
    return os.path.join(cfg['folder'], 'rasters', f"{cfg['area_name']}_{key}_{tag}.tif")


def single_dates(cfg):
    return list(cfg.get('dates') or ([cfg['date']] if cfg.get('date') else []))


def pixel_for(cfg, idx):
    return idx.native_px if cfg['pixel'] == 'native' else int(cfg['pixel'])


def mask_of(cfg):
    return {'cs': cfg['cloud_thr'], 'scl': list(cfg.get('scl') or [])}


def _years_text(y0, y1):
    return str(y0) if y0 == y1 else f'{y0}-{y1}'


# ---- jobs ------------------------------------------------------------------------------------------------------
def season_windows(cfg):
    """The season windows this run uses (complete ones only when skip_partial)."""
    ws = ss.seasons(cfg['start'], cfg['end'], cfg['months'])
    return [w for w in ws if w['complete'] or not cfg.get('skip_partial', True)]


def plan_jobs(cfg):
    """Jobs without Earth Engine (names and windows only). Each job: tag, start, end, kind, text, years, window."""
    m = cfg['mode']
    if m == 'single':
        ds = single_dates(cfg)
        return [{'kind': 'single', 'tag': composite.tag_for('single', None, None, None, ds), 'dates': ds,
                 'text': ', '.join(ds), 'years': _years_text(min(ds)[:4], max(ds)[:4])}]
    if m == 'period':
        return [{'kind': 'period', 'tag': composite.tag_for('period', cfg['start'], cfg['end'], cfg['stat']),
                 'start': cfg['start'], 'end': cfg['end'], 'text': f"{cfg['start']} to {cfg['end']}",
                 'years': _years_text(cfg['start'][:4], cfg['end'][:4])}]
    ws = season_windows(cfg)
    if not ws:
        return []
    lab = ss.label(cfg['months'])
    if cfg.get('per_year', True):
        return [{'kind': 'season', 'tag': f"{cfg['stat']}_{ss.tag(cfg['months'], w['year'])}",
                 'start': w['first'].isoformat(), 'end': w['last'].isoformat(), 'window': w,
                 'text': f"season {lab} {w['year']} ({ss.window_text(w)})",
                 'years': _years_text(w['first'].year, w['last'].year)} for w in ws]
    years = [w['year'] for w in ws]
    return [{'kind': 'pooled', 'tag': f"{cfg['stat']}_{ss.tag(cfg['months'], years, per_year=False)}",
             'start': ws[0]['first'].isoformat(), 'end': ws[-1]['last'].isoformat(), 'windows': ws,
             'text': f"season {lab} pooled over {_years_text(min(years), max(years))}",
             'years': _years_text(ws[0]['first'].year, ws[-1]['last'].year)}]


def planned_paths(cfg):
    """Every file this run will write (the GUI removes loaded layers on these paths first)."""
    if cfg['mode'] == 'timeseries':
        return []
    paths = []
    for job in plan_jobs(cfg):
        paths += [raster_path(cfg, k, job['tag']) for k in cfg['indices']]
        if job['kind'] != 'single' and cfg.get('count_band'):
            paths.append(raster_path(cfg, 'COUNT', job['tag']))
    return paths


def table_path(cfg, ext):
    return os.path.join(cfg['folder'], 'tables', f"{cfg['area_name']}_timeseries_{cfg['run_id']}.{ext}")


def run_tag(cfg):
    if cfg['mode'] == 'timeseries':
        return 'timeseries'
    jobs = plan_jobs(cfg)
    return jobs[0]['tag'] if len(jobs) == 1 else (jobs[0]['tag'] + '…' if jobs else '')


def _job_days(job, cfg, days):
    if job['kind'] == 'period':
        return list(days)
    if job['kind'] == 'season':
        return ss.days_for(job['window'], cfg['months'], days)
    out = []
    for w in job['windows']:
        out += ss.days_for(w, cfg['months'], days)
    return out


# ---- run -------------------------------------------------------------------------------------------------------
def run(ee, cfg, check_cancel, progress, log, results=None):
    """``results`` (optional list) is filled as maps finish, so a cancelled run keeps what it made."""
    from . import sentinel2 as s2
    region = ee.Geometry(cfg['geojson'])
    os.makedirs(os.path.join(cfg['folder'], 'rasters'), exist_ok=True)
    workdir = os.path.join(cfg['folder'], 'rasters', f'_tmp_{cfg["run_id"]}')
    keys = list(cfg['indices'])
    results = [] if results is None else results
    if cfg['mode'] == 'timeseries':
        return _run_timeseries(ee, cfg, check_cancel, progress, log)
    mask = mask_of(cfg)
    jobs = plan_jobs(cfg)
    if not jobs:
        raise composite.NoImages('No complete season lies inside the period. Extend the period, or untick '
                                 '"Skip incomplete seasons".')

    # 1. Which days can be used?
    if cfg['mode'] == 'single':
        dates = single_dates(cfg)
        sizes = ee.List([s2.masked_collection(ee, region, d, d, mask).size() for d in dates]).getInfo()
        jobs[0]['n'] = int(sum(sizes))
        if len(dates) == 1:
            log(f'{jobs[0]["n"]} Sentinel-2 scene(s) on {dates[0]} (same-day mosaic).')
        else:
            log('Merging ' + ' + '.join(f'{d} ({n} scene(s))' for d, n in zip(dates, sizes))
                + f': {dates[0]} first, the others fill its gaps and clouds.')
        if jobs[0]['n'] == 0:
            raise composite.NoImages('No Sentinel-2 images on the ticked date(s). Click "Find dates" again.')
    else:
        log('Measuring the cloud cover of every acquisition day over the area…')
        scale = s2.stats_scale(cfg.get('km2', 0))
        if cfg['mode'] == 'period':
            rows = s2.fetch_dates(ee, region, cfg['start'], cfg['end'], mask, scale, check_cancel)
        else:                         # only inside the season windows (not the months in between)
            rows = []
            for w in season_windows(cfg):
                rows += s2.fetch_dates(ee, region, w['first'].isoformat(), w['last'].isoformat(), mask, scale,
                                       check_cancel)
        max_cloud = cfg.get('max_cloud', 100)
        usable = s2.usable_dates(rows, max_cloud)
        for job in jobs:
            job['days'] = _job_days(job, cfg, usable)
            job['n'] = len(job['days'])
        if cfg['mode'] == 'period':
            log(f"{len(rows)} acquisition days from {cfg['start']} to {cfg['end']}; {len(usable)} with at most "
                f"{max_cloud:g} % cloud over the area are used.")
        else:
            log(f"{len(usable)} of {len(rows)} acquisition days have at most {max_cloud:g} % cloud over the area.")
            for job in jobs:
                log(f"  {job['text']}: {job['n']} usable day(s).")
            skipped = [w for w in ss.seasons(cfg['start'], cfg['end'], cfg['months']) if not w['complete']]
            if skipped and cfg.get('skip_partial', True):
                log('  Skipped (incomplete inside the period): '
                    + ', '.join(f"{w['year']} ({ss.window_text(w)})" for w in skipped) + '.')
        empty = [j for j in jobs if j['n'] == 0]
        for j in empty:
            log(f"  {j['text']}: no day with at most {max_cloud:g} % cloud: no map for it.")
        jobs = [j for j in jobs if j['n'] > 0]
        if not jobs:
            raise composite.NoImages(f'No day has {max_cloud:g} % cloud or less over the area in the chosen '
                                     'months. Raise "Max cloud cover" in Advanced settings, or choose other dates.')

    with_count = cfg['mode'] != 'single' and cfg.get('count_band')
    steps = len(jobs) * (len(keys) + (1 if with_count else 0))
    step = 0

    def step_progress(done, total):
        progress(100.0 * (step + done / max(total, 1) * 0.9) / steps)

    try:
        for job in jobs:
            for key in keys:
                check_cancel()
                idx = indices.BY_KEY[key]
                px = pixel_for(cfg, idx)
                prec = cfg['precision']
                if prec == 'uint8' and not idx.uint8_ok:
                    prec = 'int16'
                    log(f'{key}: its range does not fit UInt8, saved as Int16 instead.')
                t0 = time.time()
                if job['kind'] == 'single':
                    img, _col = composite.single_date(ee, idx, region, job['dates'], mask)
                else:
                    img, _cnt, _col = composite.period_composite(ee, idx, region, job['start'], job['end'],
                                                                 cfg['stat'], mask, dates=job['days'])
                enc = export.encode(ee, img, idx, prec)
                tiles, (w, h) = export.plan_tiles(cfg['bbox_utm'], px, PRECISIONS[prec]['bytes'])
                prefix = f"{key} · {job['text']}" if len(jobs) > 1 else key
                log(f'{prefix}: {w} × {h} px at {px} m, {len(tiles)} download tile(s)…')
                paths = export.download(ee, enc, cfg['epsg'], px, cfg['bbox_utm'], PRECISIONS[prec]['bytes'],
                                        workdir, check_cancel, step_progress)
                dst = raster_path(cfg, key, job['tag'])
                meta = _metadata(cfg, job, idx, key, px, prec, mask)
                size = export.write_cog(paths, dst, prec, key, meta)
                for t in paths:
                    os.remove(t)
                vmin, vmax, vmean, valid = export.raster_stats(dst)
                results.append({'key': key, 'path': dst, 'tag': job['tag'], 'px': px, 'precision': prec,
                                'dtype': PRECISIONS[prec]['dtype'], 'scale': PRECISIONS[prec]['scale'],
                                'offset': PRECISIONS[prec]['offset'], 'nodata': PRECISIONS[prec]['nodata'],
                                'size_kb': size / 1024.0, 'vmin': vmin, 'vmax': vmax, 'vmean': vmean,
                                'valid': valid, 'n_images': job['n']})
                if valid is not None and valid < 0.01:
                    log(f'{prefix}: almost no clear pixels (all cloudy or masked).')
                log(f'{prefix}: saved {os.path.basename(dst)} ({size / 1024:.0f} KB, {time.time() - t0:.0f} s); '
                    f'values {vmin:.3f} … {vmax:.3f}, mean {vmean:.3f}.')
                step += 1
                progress(100.0 * step / steps)

            if with_count:
                check_cancel()
                px = min(pixel_for(cfg, indices.BY_KEY[k]) for k in keys)
                cnt = export.encode_count(ee, composite.clear_count(ee, region, job['start'], job['end'], mask,
                                                                    job['days']))
                paths = export.download(ee, cnt, cfg['epsg'], px, cfg['bbox_utm'], 2, workdir, check_cancel)
                dst = raster_path(cfg, 'COUNT', job['tag'])
                size = export.write_cog(paths, dst, None, 'COUNT',
                                        {'CONTENT': 'number of clear Sentinel-2 acquisition days per pixel',
                                         'PERIOD': job['text'], 'N_DAYS': job['n']}, is_count=True)
                for t in paths:
                    os.remove(t)
                vmin, vmax, vmean, valid = export.raster_stats(dst)
                results.append({'key': 'COUNT', 'path': dst, 'tag': job['tag'], 'px': px, 'precision': 'count',
                                'dtype': 'UInt16', 'scale': 1.0, 'offset': 0.0, 'nodata': 65535,
                                'size_kb': size / 1024.0, 'vmin': vmin, 'vmax': vmax, 'vmean': vmean,
                                'valid': valid, 'n_images': job['n']})
                log(f'Clear-day count ({job["text"]}): {os.path.basename(dst)} ({size / 1024:.0f} KB), '
                    f'{vmin:.0f}–{vmax:.0f}.')
                step += 1
                progress(100.0 * step / steps)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return {'results': results, 'n_scenes': sum(j['n'] for j in jobs), 'tag': run_tag(cfg)}


def _run_timeseries(ee, cfg, check_cancel, progress, log):
    from . import sentinel2 as s2
    from . import timeseries as ts
    out = ts.compute(ee, cfg, check_cancel, progress, log)
    used = [r for r in out['rows'] if r['used']]
    empty = sorted({r['index'] for r in used} - {r['index'] for r in used if r['mean'] is not None})
    for k in empty:
        why = ' (it is computed over water only, MNDWI > 0).' if indices.BY_KEY[k].water_only else '.'
        log(f'{k}: no valid pixel on any date{why}')
    step = 'monthly median of the usable dates' if cfg.get('ts_step') == 'month' else 'every usable date'
    header = [f"S2 Link {cfg.get('plugin_version', '')} time series of {cfg['area_name']}",
              f"Period {cfg['start']} to {cfg['end']}; {step}; dates with at least {cfg.get('min_clear')} % of "
              'the area usable',
              f"Cloud mask: {s2.describe_mask(mask_of(cfg))}; statistics at {out['scale_m']} m over the area",
              'used = 0: date skipped (too little of the area usable); values are index units',
              f"Contains modified Copernicus Sentinel data {ts.year_span(out['rows']) or cfg['start'][:4]}; "
              'processed in Google Earth Engine']
    csv_path = ts.write_csv(table_path(cfg, 'csv'), out['rows'], header)
    log(f'Table saved: tables/{os.path.basename(csv_path)} ({len(used)} value row(s)).')
    progress(100)
    return {'results': [], 'n_scenes': out['n_used'], 'tag': 'timeseries', 'timeseries': out, 'csv': csv_path,
            'header': header}


def _metadata(cfg, job, idx, key, px, prec, mask):
    from . import sentinel2 as s2
    kind = job['kind']
    mode = {'period': 'period composite',
            'season': 'seasonal composite (one season-year)',
            'pooled': 'seasonal composite (pooled over years)',
            'single': ('single acquisition' if len(job.get('dates', [])) == 1
                       else 'merged acquisitions (first date first, the others fill gaps)')}[kind]
    meta = {
        'INDEX': key, 'LABEL': idx.label, 'FORMULA': idx.formula, 'REFERENCE': idx.reference,
        'MODE': mode,
        'PERIOD': (', '.join(job['dates']) if kind == 'single' else f"{job['start']}/{job['end']}"),
        'STATISTIC': cfg.get('stat') if kind != 'single' else '',
        'CLOUD_MASK': s2.describe_mask(mask),
        'PIXEL_M': px, 'PRECISION': PRECISIONS[prec]['label'],
        'SOURCE': f"Contains modified Copernicus Sentinel data {job['years']}; processed in Google Earth Engine",
        'PRODUCER': f"S2 Link {cfg.get('plugin_version', '')}".strip(),
        'CREATED': dt.datetime.now().isoformat(timespec='seconds'),
    }
    if kind == 'single':
        meta['N_SCENES'] = job['n']
    else:
        meta['N_DAYS'] = job['n']
        meta['MAX_CLOUD_PCT'] = cfg.get('max_cloud', '')
    if kind in ('season', 'pooled'):
        meta['SEASON_MONTHS'] = ss.long_label(cfg['months'])
        meta['SEASON_RULE'] = 'a season that crosses New Year belongs to the year in which it starts'
        meta['SEASON'] = (job['text'] if kind == 'season'
                          else '; '.join(f"{w['year']}: {ss.window_text(w)}" for w in job['windows']))
    return meta


# ---- small background helpers ----------------------------------------------------------------------------------
def fetch_coverage(ee, cfg, dates, check_cancel):
    """{date: {'covered', 'clear'}} for the ticked dates (one request each)."""
    from . import sentinel2 as s2
    region = ee.Geometry(cfg['geojson'])
    scale = s2.coverage_scale(cfg.get('km2', 0))
    out = {}
    for d in dates:
        check_cancel()
        out[d] = s2.fetch_coverage(ee, region, d, mask_of(cfg), scale, cfg['epsg'])
    return out


def fetch_dates(ee, cfg, check_cancel):
    from . import sentinel2 as s2
    region = ee.Geometry(cfg['geojson'])
    scale = s2.stats_scale(cfg.get('km2', 0))
    return s2.fetch_dates(ee, region, cfg['start'], cfg['end'], mask_of(cfg), scale, check_cancel)
