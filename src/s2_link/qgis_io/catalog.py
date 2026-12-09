"""Run catalogue inside the area GeoPackage (DESIGN §5): tables runs / rasters / dates / timeseries, plus run_<id>.json.

Plain OGR (no layers are added to the project). Paths in the tables are relative to the area folder.
"""

import datetime as dt
import json
import os

from osgeo import ogr

ogr.UseExceptions()

TABLES = {
    'runs': [('run_id', 'str'), ('created', 'str'), ('mode', 'str'), ('indices', 'str'), ('start', 'str'),
             ('end', 'str'), ('date', 'str'), ('statistic', 'str'), ('months', 'str'), ('per_year', 'int'),
             ('cloud_thr', 'float'),
             ('scl', 'str'),
             ('max_cloud', 'float'), ('ts_step', 'str'), ('min_clear', 'float'), ('pixel', 'str'),
             ('precision', 'str'), ('n_images', 'int'), ('plugin_version', 'str'), ('status', 'str')],
    'rasters': [('run_id', 'str'), ('idx', 'str'), ('tag', 'str'), ('path', 'str'), ('dtype', 'str'),
                ('scale', 'float'), ('offset', 'float'), ('nodata', 'float'), ('pixel_m', 'int'),
                ('n_images', 'int'), ('size_kb', 'float'), ('vmin', 'float'), ('vmax', 'float'),
                ('vmean', 'float')],
    'dates': [('date', 'str'), ('n_tiles', 'int'), ('data_pct', 'float'), ('cloud_pct', 'float'),
              ('clear_pct', 'float'), ('tile_cloud', 'float'), ('image_ids', 'str'), ('cloud_thr', 'float'),
              ('mask', 'str'),
              ('checked', 'str')],
    'timeseries': [('run_id', 'str'), ('date', 'str'), ('idx', 'str'), ('used', 'int'), ('mean', 'float'),
                   ('median', 'float'), ('std', 'float'), ('p10', 'float'), ('p90', 'float'), ('n_px', 'int'),
                   ('clear_pct', 'float'), ('cloud_pct', 'float'), ('data_pct', 'float'), ('n_days', 'int'),
                   ('scale_m', 'int')],
}
_OGR_TYPES = {'str': ogr.OFTString, 'int': ogr.OFTInteger, 'float': ogr.OFTReal}


def new_run_id():
    return dt.datetime.now().strftime('%Y%m%d_%H%M%S')


def _open(gpkg):
    ds = ogr.Open(gpkg, 1)
    if ds is None:
        raise RuntimeError(f'Cannot open {gpkg} for writing.')
    return ds


def _table(ds, name):
    lyr = ds.GetLayerByName(name)
    if lyr is None:
        lyr = ds.CreateLayer(name, geom_type=ogr.wkbNone)
    defn = lyr.GetLayerDefn()
    for fname, kind in TABLES[name]:                  # also adds columns that older plugin versions did not have
        if defn.GetFieldIndex(fname) < 0:
            lyr.CreateField(ogr.FieldDefn(fname, _OGR_TYPES[kind]))
    return lyr


def _insert(lyr, row):
    f = ogr.Feature(lyr.GetLayerDefn())
    for k, v in row.items():
        if v is not None and lyr.GetLayerDefn().GetFieldIndex(k) >= 0:
            f.SetField(k, v)
    lyr.CreateFeature(f)
    f = None


def add_run(gpkg, row):
    ds = _open(gpkg)
    try:
        _insert(_table(ds, 'runs'), row)
    finally:
        ds = None


def set_run_status(gpkg, run_id, status, n_images=None):
    ds = _open(gpkg)
    try:
        lyr = _table(ds, 'runs')
        lyr.SetAttributeFilter(f"run_id = '{run_id}'")
        for f in lyr:
            f.SetField('status', status)
            if n_images is not None:
                f.SetField('n_images', int(n_images))
            lyr.SetFeature(f)
        lyr.SetAttributeFilter(None)
    finally:
        ds = None


def add_raster(gpkg, row):
    ds = _open(gpkg)
    try:
        _insert(_table(ds, 'rasters'), row)
    finally:
        ds = None


def save_dates(gpkg, rows, cloud_thr, mask_text=''):
    """Upsert the date list (one row per date and cloud mask)."""
    now = dt.datetime.now().isoformat(timespec='seconds')
    ds = _open(gpkg)
    try:
        lyr = _table(ds, 'dates')
        existing = {}
        for f in lyr:
            existing[(f.GetField('date'), f.GetField('mask') or '', round(f.GetField('cloud_thr') or 0, 3))] = \
                f.GetFID()
        ds.StartTransaction()
        for r in rows:
            fid = existing.get((r['date'], mask_text, round(cloud_thr, 3)))
            if fid is not None:
                lyr.DeleteFeature(fid)
            row = {k: v for k, v in r.items() if k not in ('ids', 'short_id')}
            _insert(lyr, {**row, 'image_ids': ' '.join(r.get('ids') or []), 'cloud_thr': cloud_thr,
                          'mask': mask_text, 'checked': now})
        ds.CommitTransaction()
    finally:
        ds = None


def save_timeseries(gpkg, run_id, rows):
    """rows: core.timeseries.table_rows() output (key 'index' is stored as 'idx')."""
    ds = _open(gpkg)
    try:
        lyr = _table(ds, 'timeseries')
        ds.StartTransaction()
        for r in rows:
            row = {k: v for k, v in r.items() if k != 'index'}
            _insert(lyr, {'run_id': run_id, 'idx': r['index'], **row})
        ds.CommitTransaction()
    finally:
        ds = None


def write_run_json(folder, run_id, cfg):
    path = os.path.join(folder, f'run_{run_id}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=2, default=str)
    return path
