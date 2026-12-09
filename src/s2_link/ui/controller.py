"""Glue between the pages and the background work: Find dates and Run (QgsTasks), catalogue, layers."""

import os

from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, pyqtSignal

from ..core import ee_env, indices, runner
from ..core import timeseries as tsc
from ..core import sentinel2 as s2
from ..core.indices import PRECISIONS
from ..qgis_io import aoi, catalog, layers, settings, tables, task
from .coverage import CoverageView


class _LogRelay(QObject):
    """Created on the GUI thread; emitting from a worker thread is delivered (queued) on the GUI thread."""
    line = pyqtSignal(str)


class Controller(QObject):
    def __init__(self, dock, iface, version):
        super().__init__(dock)
        self.dock = dock
        self.iface = iface
        self.version = version
        self.run_task = None
        self.coverage_view = CoverageView(iface.mapCanvas())
        self._cov_wanted = []
        self._cov_busy = False
        self.relay = _LogRelay()
        self.relay.line.connect(lambda s: self._page_alive() and self.dock.page_run.add_log(s))

    def _page_alive(self):
        return self.dock is not None and not sip.isdeleted(self.dock)

    # ---- inputs ----------------------------------------------------------------------------------------------
    def area_cfg(self):
        r = self.dock.area
        if not r:
            return None
        a = r['area']
        utm = QgsGeometry(a.geom)
        utm.transform(QgsCoordinateTransform(aoi.WGS84, QgsCoordinateReferenceSystem(f'EPSG:{a.utm_epsg}'),
                                             QgsProject.instance()))
        bb = utm.boundingBox()
        return {'area_name': a.name, 'folder': r['folder'], 'gpkg': r['gpkg'], 'geojson': a.ee_geojson,
                'epsg': a.utm_epsg, 'bbox_utm': (bb.xMinimum(), bb.yMinimum(), bb.xMaximum(), bb.yMaximum()),
                'km2': a.area_km2}

    def project(self):
        return self.dock.connect_panel.project_id

    # ---- summary on the Run page -----------------------------------------------------------------------------
    def refresh_summary(self):
        d = self.dock
        ac = self.area_cfg()
        keys = d.page_indices.selected()
        problem = None
        if not d.connect_panel.is_connected:
            problem = 'Connect to Earth Engine first (top of the panel).'
        elif not ac:
            problem = 'Step 1: choose the area and click Continue.'
        elif not keys:
            problem = 'Step 2: select at least one index.'
        else:
            problem = d.page_mode.validate()
            if problem:
                problem = 'Step 3: ' + problem
        out_dir = 'tables' if d.page_mode.mode() == 'timeseries' else 'rasters'
        area_txt = (f"<b>{ac['area_name']}</b> · {aoi.format_area(ac['km2'])}" if ac else '<i>no area yet</i>')
        html = (f'Area: {area_txt}<br>'
                f"Indices: <b>{', '.join(keys) if keys else '–'}</b><br>"
                f'Mode: {d.page_mode.summary()}'
                + (f"<br>Saved in: {style_path(os.path.join(ac['folder'], out_dir))}" if ac else ''))
        d.page_run.set_summary(html, problem)
        if ac:
            d.page_run.set_folder(ac['folder'])

    # ---- coverage of the ticked dates on the map -------------------------------------------------------------
    def area_changed(self):
        a = self.dock.area['area'] if self.dock.area else None
        self.coverage_view.set_area(a.geom if a else None, a.utm_epsg if a else None)

    def _mask_key(self):
        return s2.describe_mask(runner.mask_of(self.dock.page_mode.config()))

    def coverage(self, dates):
        """Show which part of the area each ticked date covers; fetch what is not cached (background)."""
        pm = self.dock.page_mode
        self._cov_wanted = list(dates)
        draw = pm.show_map.isChecked() and self.dock.pages.currentIndex() == 2
        if not dates or self.coverage_view.area is None:
            self.coverage_view.clear()
            pm.set_coverage_html('')
            return
        key = self._mask_key()
        html, _pct = self.coverage_view.show(dates, key, draw=draw)
        pm.set_coverage_html(html)
        missing = [d for d in dates if not self.coverage_view.has((d, key))]
        if not missing or self._cov_busy:
            return
        ac = self.area_cfg()
        cfg = {**ac, **pm.config()}
        project = self.project()
        self._cov_busy = True

        def work(t):
            ee = ee_env.load_ee(settings.ee_extlibs_candidates())
            ee_env.initialise(ee, project)
            return runner.fetch_coverage(ee, cfg, missing, t.check_cancel)

        def done(r):
            self._cov_busy = False
            if not self._page_alive():
                return
            if r['ok']:
                for d, pair in r['value'].items():
                    self.coverage_view.store((d, key), pair)
                self.coverage(self._cov_wanted)          # redraw with what is wanted NOW (fetches the rest)
            else:
                pm.set_coverage_html(f'<span style="color:{style_red()}">Could not measure the coverage: '
                                     f"{r['error']}</span>")
        task.run_in_background('Coverage of the ticked dates', work, done)

    def leave_mode_page(self):
        self.coverage_view.clear()

    # ---- Find dates ------------------------------------------------------------------------------------------
    def find_dates(self, mode_cfg):
        ac = self.area_cfg()
        if not ac:
            self.dock.page_mode.set_dates([], 'Choose the area first (step 1, Continue).')
            return
        cfg = {**ac, **mode_cfg}
        project = self.project()

        def work(t):
            ee = ee_env.load_ee(settings.ee_extlibs_candidates())
            ee_env.initialise(ee, project)
            return runner.fetch_dates(ee, cfg, t.check_cancel)

        def done(r):
            if not self._page_alive():
                return
            if r['ok']:
                try:
                    catalog.save_dates(ac['gpkg'], r['value'], cfg['cloud_thr'],
                                       s2.describe_mask(runner.mask_of(cfg)))
                except Exception as e:  # noqa: BLE001 (the list is still useful)
                    task.log(f'Could not save the date list: {e}')
                self.dock.page_mode.set_dates(r['value'])
            else:
                self.dock.page_mode.set_dates([], r['error'])
        task.run_in_background('Find dates', work, done)

    # ---- Run -------------------------------------------------------------------------------------------------
    def run(self):
        self.refresh_summary()
        d = self.dock
        if not d.page_run.btn_run.isEnabled():
            return
        ac = self.area_cfg()
        cfg = {**ac, **d.page_mode.config(), 'indices': d.page_indices.selected(),
               'run_id': catalog.new_run_id(), 'plugin_version': self.version}
        layers.remove_layers_on_paths(runner.planned_paths(cfg))
        catalog.add_run(ac['gpkg'], {
            'run_id': cfg['run_id'], 'created': _now(), 'mode': cfg['mode'], 'indices': ','.join(cfg['indices']),
            'start': cfg['start'] if cfg['mode'] != 'single' else None,
            'end': cfg['end'] if cfg['mode'] != 'single' else None,
            'months': ','.join(map(str, cfg.get('months') or [])) or None,
            'per_year': (1 if cfg.get('per_year') else 0) if cfg['mode'] == 'seasonal' else None,
            'date': ','.join(cfg.get('dates') or []) or cfg.get('date'), 'statistic': cfg.get('stat'),
            'cloud_thr': cfg['cloud_thr'],
            'pixel': str(cfg['pixel']), 'scl': ','.join(map(str, cfg.get('scl') or [])),
            'max_cloud': cfg.get('max_cloud') if cfg['mode'] != 'timeseries' else None,
            'ts_step': cfg.get('ts_step'), 'min_clear': cfg.get('min_clear'), 'precision': cfg['precision'],
            'plugin_version': self.version,
            'status': 'running'})
        public = {k: v for k, v in cfg.items() if k not in ('gpkg',)}
        catalog.write_run_json(ac['folder'], cfg['run_id'], public)       # no project ID in run files
        d.page_run.set_running(True)
        if cfg['mode'] != 'timeseries':
            d.page_run.hide_timeseries()
        d.page_run.add_log(f"Run {cfg['run_id']}: {', '.join(cfg['indices'])} · {d.page_mode.summary()}")
        project = self.project()
        relay = self.relay
        partial = []                                      # maps finished so far (kept on cancel / failure)

        def work(t):
            ee = ee_env.load_ee(settings.ee_extlibs_candidates())
            ee_env.initialise(ee, project)
            return runner.run(ee, cfg, t.check_cancel, t.setProgress, relay.line.emit, partial)

        def done(r):
            self.run_task = None
            if not self._page_alive():
                return
            self._finished(cfg, ac, r, partial)
        self.run_task = task.run_in_background(f"Run {cfg['area_name']}", work, done)
        self.run_task.progressChanged.connect(lambda v: self._page_alive() and d.page_run.set_progress(v))

    def cancel(self):
        if self.run_task is not None:
            self.dock.page_run.add_log('Cancelling after the current step…')
            self.run_task.cancel()

    def _finished(self, cfg, ac, r, partial):
        page = self.dock.page_run
        page.set_running(False)
        if cfg['mode'] == 'timeseries':
            self._finished_timeseries(cfg, ac, r)
            return
        results = r['value']['results'] if r['ok'] else list(partial)
        added = self._load_results(cfg, ac, results)
        if not r['ok']:
            status = 'cancelled' if r['error'] == 'Cancelled.' else 'failed'
            catalog.set_run_status(ac['gpkg'], cfg['run_id'], status)
            page.add_log(('Cancelled.' if status == 'cancelled' else 'Failed: ' + r['error'])
                         + (f' The {added} map(s) finished before that were kept and loaded.' if added else ''))
            if added:
                layers.update_map_theme(ac['area_name'], self.iface)
            self.refresh_summary()
            return
        v = r['value']
        catalog.set_run_status(ac['gpkg'], cfg['run_id'], 'done', v['n_scenes'])
        theme = layers.update_map_theme(ac['area_name'], self.iface)
        total = sum(x['size_kb'] for x in v['results'])
        page.add_log(f'Done: {added} map(s), {total:.0f} KB in total. Map theme "{theme}" updated.')
        page.set_progress(100)

    def _finished_timeseries(self, cfg, ac, r):
        page = self.dock.page_run
        if not r['ok']:
            status = 'cancelled' if r['error'] == 'Cancelled.' else 'failed'
            catalog.set_run_status(ac['gpkg'], cfg['run_id'], status)
            page.add_log('Cancelled.' if status == 'cancelled' else 'Failed: ' + r['error'])
            self.refresh_summary()
            return
        v = r['value']
        out = v['timeseries']
        rows = tsc.table_rows(out['rows'])
        try:
            catalog.save_timeseries(ac['gpkg'], cfg['run_id'], rows)
        except Exception as e:  # noqa: BLE001 (the files are still written)
            page.add_log(f'Could not add the table to the GeoPackage: {e}')
        xlsx = runner.table_path(cfg, 'xlsx')
        try:
            tables.write_xlsx(xlsx, rows, tsc.CSV_COLUMNS, TS_KINDS)
            page.add_log(f'Excel copy: tables/{os.path.basename(xlsx)}.')
        except Exception as e:  # noqa: BLE001
            page.add_log(f'No Excel copy ({e}); the CSV has the same table.')
            xlsx = None
        catalog.set_run_status(ac['gpkg'], cfg['run_id'], 'done', out['n_used'])
        keys = list(cfg['indices'])
        step = 'monthly' if cfg.get('ts_step') == 'month' else 'per date'
        title = f"{ac['area_name']} · {', '.join(keys)} · {cfg['start']} to {cfg['end']} ({step})"
        n_skip = len(out['skipped'])
        unit = 'month(s)' if cfg.get('ts_step') == 'month' else 'date(s)'
        info = (f"<b>{out['n_used']}</b> {unit} with values · {out['n_dates']} acquisition dates in the period"
                + (f", <b>{n_skip}</b> skipped (less than {cfg['min_clear']} % of the area usable"
                   + ('; grey ticks)' if cfg.get('ts_step') != 'month' else ')')
                   if n_skip else '')
                + f" · statistics at {out['scale_m']} m.")
        folder = os.path.join(ac['folder'], 'tables')
        png = f"{ac['area_name']}_timeseries_{cfg['run_id']}.png"
        page.show_timeseries(out['rows'], keys, title, info, xlsx or v['csv'], folder, png, cfg=cfg,
                             project_fn=self.project)
        page.set_folder(ac['folder'])
        page.add_log(f"Done: time series of {len(keys)} index(es), {out['n_used']} {unit}.")
        page.set_progress(100)

    def _load_results(self, cfg, ac, results):
        """Catalogue the finished maps and load them into our group. Returns how many were added."""
        page = self.dock.page_run
        added = 0
        page.prune(lambda lid: QgsProject.instance().mapLayer(lid) is not None)
        if results:                                       # earlier maps off, so the new one is not hidden under them
            root = QgsProject.instance().layerTreeRoot()
            for lyr in layers.own_layers(ac['area_name'], 'raster'):
                node = root.findLayer(lyr.id())
                if node is not None:
                    node.setItemVisibilityChecked(False)
            page.uncheck_all()
        first_index = next((x['key'] for x in results if x['key'] in indices.BY_KEY), None)
        # one map visible: the first index of the LAST job (the most recent season); the others are a tick away
        show_path = next((x['path'] for x in reversed(results) if x['key'] == first_index), None)
        # add in reverse, so the first index ends on top of the group and of the results list
        for res in reversed(results):
            rel = os.path.relpath(res['path'], ac['folder']).replace('\\', '/')
            catalog.add_raster(ac['gpkg'], {
                'run_id': cfg['run_id'], 'idx': res['key'], 'tag': res['tag'], 'path': rel, 'dtype': res['dtype'],
                'scale': res['scale'], 'offset': res['offset'], 'nodata': res['nodata'], 'pixel_m': res['px'],
                'n_images': res['n_images'], 'size_kb': round(res['size_kb'], 1), 'vmin': res['vmin'],
                'vmax': res['vmax'], 'vmean': res['vmean']})
            idx = indices.BY_KEY.get(res['key'])
            name = f"{res['key']} · {res['tag']}"
            visible = res['path'] == show_path
            try:
                lyr = layers.add_raster(res['path'], ac['area_name'], name, idx=idx, count_max=res['vmax'],
                                        visible=visible)
            except RuntimeError as e:
                page.add_log(str(e))
                continue
            prec_label = PRECISIONS.get(res['precision'], {}).get('label', '')
            tip = (f"{os.path.basename(res['path'])}\n{res['dtype']} ({prec_label})"
                   f", {res['px']} m, {res['size_kb']:.0f} KB\nvalues {res['vmin']:.3f} … {res['vmax']:.3f}")
            page.add_result(lyr.id(), res['key'], _pretty_tag(res['tag']), res['size_kb'], tip, checked=visible)
            added += 1
        return added

    # ---- results list ----------------------------------------------------------------------------------------
    def toggle_layer(self, layer_id, visible):
        node = QgsProject.instance().layerTreeRoot().findLayer(layer_id)
        if node is not None:
            node.setItemVisibilityChecked(visible)

    def zoom(self):
        if self.dock.area:
            layers.zoom_to(self.iface.mapCanvas(), self.dock.area['area'].geom)

    def shutdown(self):
        if self.run_task is not None:
            self.run_task.cancel()
        if self._page_alive():
            self.dock.page_run.stop_animation(final=True)
        self.coverage_view.clear()


TS_KINDS = {'date': str, 'index': str, 'used': int, 'mean': float, 'median': float, 'std': float, 'p10': float,
            'p90': float, 'n_px': int, 'clear_pct': float, 'cloud_pct': float, 'data_pct': float, 'n_days': int,
            'scale_m': int}


def _pretty_tag(tag):
    """median_20240601-20240731 -> 'Median · 2024-06-01 → 2024-07-31'; 20240604 -> '2024-06-04';
    median_season-JJA_2024 -> 'Median · season JJA 2024'; median_season-JJA_2023-2024 -> '… JJA 2023–2024 pooled'."""
    def d(s):
        return f'{s[:4]}-{s[4:6]}-{s[6:8]}'
    if '_season-' in tag:
        stat, rest = tag.split('_season-', 1)
        lab, _, yrs = rest.rpartition('_')
        pooled = '-' in yrs
        return f"{stat.capitalize()} · season {lab} {yrs.replace('-', '–')}" + (' pooled' if pooled else '')
    if '+' in tag and '_' not in tag:
        return ' + '.join(d(x) for x in tag.split('+'))
    if '_' in tag:
        stat, rng = tag.split('_', 1)
        a, _, b = rng.partition('-')
        return f'{stat.capitalize()} · {d(a)} → {d(b)}'
    return d(tag)


def style_red():
    from . import style
    return style.RED


def _now():
    import datetime as dt
    return dt.datetime.now().isoformat(timespec='seconds')


def style_path(p):
    from . import style
    return style.wrap_path(p)
