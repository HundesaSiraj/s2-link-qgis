"""Time animation on the map, synced with the time-series chart.

ONE layer ("Animation · <index> · <date>") in the plugin's group; its source is swapped per frame (the layer tree
does not fill up). Live mode: Earth Engine XYZ tiles, addresses fetched in the background (4 at a time) and cached
(they expire after some hours: refetched after MAX_AGE). Offline mode: UInt8 COGs in frames/<run_id>/.

Privacy: an Earth Engine tile address contains the user's Cloud project ID. It is never logged or printed, and when
the QGIS project is saved, the animation layer's address is blanked in the saved file (``_scrub``).
"""

import re
import time

from qgis.core import QgsDataProvider, QgsDataSourceUri, QgsProject, QgsRasterLayer
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

from ..core import animation as an
from ..core import ee_env, indices
from ..qgis_io import layers, settings, task

ROLE = 'animation'
MAX_AGE = 3 * 3600                  # s: Earth Engine map IDs expire after some hours
SPEEDS = (('Slow (2 s)', 2000), ('Normal (1 s)', 1000), ('Fast (0.5 s)', 500))
_MAP_ID = re.compile(r'maps/([^/]+)/tiles')


class _Relay(QObject):
    url = pyqtSignal(str, str, str, float)          # key, date, url, time  (queued to the GUI thread)


def _label(text, name='hint'):
    lbl = QLabel(text)
    lbl.setObjectName(name)
    lbl.setWordWrap(True)
    return lbl


class Animator(QWidget):
    frameShown = pyqtSignal(str)                    # date now on the map (the chart moves its cursor)
    zoomRequested = pyqtSignal()

    def __init__(self, project_fn, parent=None):
        super().__init__(parent)
        self.project_fn = project_fn                # () -> the Cloud project ID the user typed (never stored here)
        self.cfg, self.key, self.points, self.i = None, None, [], -1
        self.cache = {}                             # (key, date) -> (url, time)
        self.offline = {}                           # (key, date) -> path
        self._map_ids = set()
        self._fetch_task = self._dl_task = None
        self._layer_id = None
        self._provider = None
        self.relay = _Relay()
        self.relay.url.connect(self._url_ready)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(_label('Animation on the map', 'subTitle'))
        row = QHBoxLayout()
        self.btn_prev = QPushButton('◀')
        self.btn_play = QPushButton('▶ Play')
        self.btn_next = QPushButton('▶')
        self.btn_play.setObjectName('primary')
        for b in (self.btn_prev, self.btn_next):
            b.setObjectName('secondary')
            b.setFixedWidth(42)
        self.btn_prev.setToolTip('Previous date')
        self.btn_next.setToolTip('Next date')
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setToolTip('Drag to move through the dates')
        row.addWidget(self.btn_prev)
        row.addWidget(self.btn_play)
        row.addWidget(self.btn_next)
        row.addWidget(self.slider, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.date_lbl = QLabel('')
        self.date_lbl.setObjectName('cardTitle')
        row.addWidget(self.date_lbl, 1)
        self.speed = QComboBox()
        for text, ms in SPEEDS:
            self.speed.addItem(text, ms)
        i = self.speed.findData(int(settings.get('anim_ms', 1000)))
        self.speed.setCurrentIndex(i if i >= 0 else 1)
        self.speed.setToolTip('Time per date while playing')
        row.addWidget(self.speed)
        lay.addLayout(row)
        self.status = _label('')
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.btn_frames = QPushButton('Save frames (offline)')
        self.btn_frames.setObjectName('secondary')
        self.btn_frames.setToolTip('Download every frame of this index as a small GeoTIFF into the area folder '
                                   '(frames/). The animation then runs from your disk, also without internet.')
        self.btn_zoom = QPushButton('Zoom to area')
        self.btn_zoom.setObjectName('secondary')
        row.addWidget(self.btn_frames)
        row.addWidget(self.btn_zoom)
        row.addStretch(1)
        lay.addLayout(row)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_prev.clicked.connect(lambda: self.show_frame(self.i - 1))
        self.btn_next.clicked.connect(lambda: self.show_frame(self.i + 1))
        self.slider.valueChanged.connect(self.show_frame)
        self.speed.currentIndexChanged.connect(self._speed_changed)
        self.btn_frames.clicked.connect(self.download_frames)
        self.btn_zoom.clicked.connect(self.zoomRequested)
        QgsProject.instance().writeProject.connect(self._scrub)
        QgsProject.instance().writeMapLayer.connect(self._scrub_layer)
        QgsProject.instance().layerWillBeRemoved.connect(self._layer_removed)

    # ---- series ----------------------------------------------------------------------------------------------
    def set_series(self, cfg, rows, key):
        """cfg: the time-series run settings; rows: its rows; key: the index to animate."""
        self.pause()
        self.cfg = cfg
        self.rows = rows
        self.set_key(key)

    def set_key(self, key):
        if self.cfg is None or key not in indices.BY_KEY:
            return
        self.pause()
        self.key = key
        self.points = [{'date': r['date'], 'days': r.get('days') or [r['date']]} for r in self.rows
                       if r['index'] == key and r['used'] and r.get('mean') is not None]
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, len(self.points) - 1))
        self.slider.setValue(0)
        self.slider.blockSignals(False)
        self.i = -1
        for w in (self.btn_prev, self.btn_play, self.btn_next, self.slider, self.btn_frames):
            w.setEnabled(bool(self.points))
        if not self.points:
            self.status.setText(f'{key}: no date with values to animate.')
            return
        self._fetch_missing()
        self.show_frame(0)

    def date_index(self, date):
        for i, p in enumerate(self.points):
            if p['date'] == date:
                return i
        return -1

    # ---- live tile addresses (background) --------------------------------------------------------------------
    def _fetch_missing(self, force=False):
        now = time.time()
        if force:
            self.cache = {k: v for k, v in self.cache.items() if k[0] != self.key}
        todo = [p for p in self.points
                if (self.key, p['date']) not in self.offline
                and ((self.key, p['date']) not in self.cache or now - self.cache[(self.key, p['date'])][1] > MAX_AGE)]
        if not todo:
            self._status_ready()
            return
        if self._fetch_task is not None:
            self._fetch_task.cancel()
        cfg, key, project, relay = dict(self.cfg), self.key, self.project_fn(), self.relay
        self.status.setText(f'Preparing {len(todo)} frame(s) of {key} in Earth Engine…')

        def work(t):
            ee = ee_env.load_ee(settings.ee_extlibs_candidates())
            ee_env.initialise(ee, project)
            return an.tile_urls(ee, cfg, key, todo, lambda d, u: relay.url.emit(key, d, u, time.time()),
                                t.check_cancel)

        def done(r):
            if sip.isdeleted(self):
                return
            if self._fetch_task is task_ref[0]:
                self._fetch_task = None
            if not r['ok'] and r['error'] != 'Cancelled.':
                self.status.setText('Could not prepare the frames: ' + r['error'])
            elif r['ok']:
                self._status_ready()
        task_ref = [None]
        task_ref[0] = self._fetch_task = task.run_in_background(f'Animation frames {key}', work, done)

    def _url_ready(self, key, date, url, t):
        self.cache[(key, date)] = (url, t)
        m = _MAP_ID.search(url)
        if m:
            self._map_ids.add(m.group(1))
        if key == self.key and 0 <= self.i < len(self.points) and self.points[self.i]['date'] == date:
            self._apply(self.i)                     # the frame the user is waiting for has arrived
        n = sum(1 for p in self.points if (self.key, p['date']) in self.cache)
        if n < len(self.points):
            self.status.setText(f'Preparing frames of {self.key}: {n} of {len(self.points)} ready…')

    def _status_ready(self):
        off = sum(1 for p in self.points if (self.key, p['date']) in self.offline)
        src = ('from your disk (frames/)' if off == len(self.points) else 'live from Earth Engine')
        self.status.setText(f'{len(self.points)} frame(s) of {self.key}, {src}. A click on the chart shows that '
                            'date.')

    # ---- frames ----------------------------------------------------------------------------------------------
    def show_frame(self, i):
        if not self.points:
            return
        i = max(0, min(int(i), len(self.points) - 1))
        self.i = i
        if self.slider.value() != i:
            self.slider.blockSignals(True)
            self.slider.setValue(i)
            self.slider.blockSignals(False)
        p = self.points[i]
        n_days = len(p['days'])
        self.date_lbl.setText(f"{self.key} · {p['date'][:7] if n_days > 1 else p['date']}"
                              + (f' (median of {n_days} dates)' if n_days > 1 else '')
                              + f'  ·  {i + 1} / {len(self.points)}')
        self.btn_prev.setEnabled(i > 0)
        self.btn_next.setEnabled(i < len(self.points) - 1)
        self.frameShown.emit(p['date'])
        hit = self.cache.get((self.key, p['date']))
        if hit and time.time() - hit[1] > MAX_AGE:
            self._fetch_missing(force=True)
            return
        self._apply(i)

    def _apply(self, i):
        p = self.points[i]
        name = f"Animation · {self.key} · {p['date'][:7] if len(p['days']) > 1 else p['date']}"
        path = self.offline.get((self.key, p['date']))
        if path:
            self._set_source(path, name, 'gdal')
            return
        hit = self.cache.get((self.key, p['date']))
        if not hit:
            return                                  # shown when its address arrives
        uri = QgsDataSourceUri()
        uri.setParam('type', 'xyz')
        uri.setParam('url', hit[0])
        uri.setParam('zmin', '0')
        uri.setParam('zmax', '20')
        self._set_source(bytes(uri.encodedUri()).decode(), name, 'wms')

    def layer(self):
        return QgsProject.instance().mapLayer(self._layer_id) if self._layer_id else None

    def _set_source(self, source, name, provider):
        lyr = self.layer()
        if lyr is not None and self._provider == provider and lyr.customProperty(layers.AREA) == self.cfg['area_name']:
            lyr.setDataSource(source, name, provider, QgsDataProvider.ProviderOptions())
            if provider == 'gdal':
                layers.index_renderer(lyr, indices.BY_KEY[self.key])
            lyr.triggerRepaint()
            return
        self.remove_layer()
        lyr = QgsRasterLayer(source, name, provider)
        if not lyr.isValid():
            self.status.setText('The frame could not be shown on the map.')
            return
        if provider == 'gdal':
            layers.index_renderer(lyr, indices.BY_KEY[self.key])
        layers.add_own_layer(lyr, self.cfg['area_name'], ROLE, below_outline=True)
        self._layer_id, self._provider = lyr.id(), provider

    def remove_layer(self):
        lyr = QgsProject.instance().mapLayer(self._layer_id) if self._layer_id else None
        self._layer_id = None
        if lyr is not None:
            QgsProject.instance().removeMapLayer(lyr.id())

    def _layer_removed(self, layer_id):
        if layer_id == self._layer_id:              # the user removed it: stop, make a new one on the next frame
            self._layer_id = None
            self.pause()

    # ---- play --------------------------------------------------------------------------------------------------
    def toggle_play(self):
        if self.timer.isActive():
            self.pause()
        else:
            if self.i >= len(self.points) - 1:
                self.show_frame(0)
            self.timer.start(self.speed.currentData())
            self.btn_play.setText('❚❚ Pause')

    def pause(self):
        self.timer.stop()
        self.btn_play.setText('▶ Play')

    def _speed_changed(self, _i):
        settings.set('anim_ms', self.speed.currentData())
        if self.timer.isActive():
            self.timer.start(self.speed.currentData())

    def _tick(self):
        if not self.points:
            self.pause()
            return
        nxt = (self.i + 1) % len(self.points)
        p = self.points[nxt]
        if (self.key, p['date']) not in self.cache and (self.key, p['date']) not in self.offline:
            return                                  # wait for its address
        self.show_frame(nxt)

    # ---- offline frames --------------------------------------------------------------------------------------
    def download_frames(self):
        if not self.points or self._dl_task is not None:
            return
        self.pause()
        cfg, key, points, project = dict(self.cfg), self.key, list(self.points), self.project_fn()
        self.btn_frames.setEnabled(False)
        self.status.setText(f'Saving {len(points)} frame(s) of {key} to frames/…')
        msgs = []

        def work(t):
            ee = ee_env.load_ee(settings.ee_extlibs_candidates())
            ee_env.initialise(ee, project)
            return an.download_frames(ee, cfg, key, points, t.check_cancel, t.setProgress, msgs.append)

        def done(r):
            self._dl_task = None
            if sip.isdeleted(self):
                return
            self.btn_frames.setEnabled(True)
            if not r['ok']:
                self.status.setText('Frames not saved: ' + r['error'])
                return
            for d, path in r['value'].items():
                self.offline[(key, d)] = path
            if key == self.key:
                self._provider = None               # switch the layer to the local files
                self.show_frame(max(self.i, 0))
                self._status_ready()
                if msgs:
                    self.status.setText(msgs[-1] + ' The animation now runs from them.')
        self._dl_task = task.run_in_background(f'Save frames {key}', work, done)
        self._dl_task.progressChanged.connect(
            lambda v: not sip.isdeleted(self) and self.status.setText(f'Saving frames of {key}: {v:.0f} %…'))

    # ---- privacy: no Earth Engine address in saved projects ---------------------------------------------------
    def _scrub(self, doc):
        """QgsProject.writeProject: blank our tile addresses (they carry the Cloud project ID) in the layer tree."""
        self._scrub_node(doc.documentElement())

    def _scrub_layer(self, lyr, elem, _doc):
        """QgsProject.writeMapLayer: the <maplayer> elements are written AFTER writeProject, so scrub each one
        of ours here (its <datasource>)."""
        if lyr is not None and lyr.customProperty(layers.ROLE) == ROLE:
            self._scrub_node(elem)

    def _scrub_node(self, root):
        if not self._map_ids or root.isNull():
            return
        ids = '|'.join(re.escape(m) for m in self._map_ids)
        pat = re.compile(r'projects(/|%2F|%252F)[^/%&"\s]+((?:/|%2F|%252F)maps(?:/|%2F|%252F))(' + ids + ')',
                         re.IGNORECASE)

        def fix(s):
            return pat.sub(r'projects\1removed\2removed', s) if s and 'maps' in s else s
        stack = [root]
        while stack:
            node = stack.pop()
            if node.isElement():
                el = node.toElement()
                attrs = el.attributes()
                for k in range(attrs.count()):
                    a = attrs.item(k).toAttr()
                    v = a.value()
                    nv = fix(v)
                    if nv != v:
                        a.setValue(nv)
            elif node.isText():
                tx = node.toText()
                v = tx.data()
                nv = fix(v)
                if nv != v:
                    tx.setData(nv)
            child = node.firstChild()
            while not child.isNull():
                stack.append(child)
                child = child.nextSibling()

    # ---- end -------------------------------------------------------------------------------------------------
    def shutdown(self, remove_layer=True):
        self.pause()
        for t in (self._fetch_task, self._dl_task):
            if t is not None:
                t.cancel()
        try:
            QgsProject.instance().writeProject.disconnect(self._scrub)
            QgsProject.instance().writeMapLayer.disconnect(self._scrub_layer)
            QgsProject.instance().layerWillBeRemoved.disconnect(self._layer_removed)
        except TypeError:
            pass
        if remove_layer:
            self.remove_layer()
