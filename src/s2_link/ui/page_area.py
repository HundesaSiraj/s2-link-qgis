"""Step 1, Area: from a layer, a file or a drawing; the area name; the area folder + GeoPackage."""

import os

from qgis.core import Qgis, QgsMapLayerProxyModel
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QUrl, Qt, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

from . import style
from .draw_tool import DrawAreaTool
from ..qgis_io import aoi, layers, settings, workspace

SRC_LAYER, SRC_FILE, SRC_DRAW = range(3)
FILE_FILTER = 'Vector files (*.shp *.gpkg *.geojson *.json *.kml *.kmz *.fgb *.gml);;All files (*.*)'


def _polygon_filter():
    try:
        return Qgis.LayerFilter.PolygonLayer                     # QGIS 3.34+ and 4
    except AttributeError:
        return QgsMapLayerProxyModel.Filter.PolygonLayer


def _card():
    card = QFrame()
    card.setObjectName('card')
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(8)
    return card, lay


def _label(text, name='hint', wrap=True):
    lbl = QLabel(text)
    lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


class AreaPage(QWidget):
    areaReady = pyqtSignal(object)     # {'area': Area, 'gpkg': path, 'folder': path, 'opened_existing': bool}
    nextRequested = pyqtSignal()

    def __init__(self, iface, version, parent=None):
        super().__init__(parent)
        self.setObjectName('page')
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.version = version
        self._geom = None              # EPSG:4326, cleaned
        self._source = ''
        self._name_auto = True
        self._draw_tool = None
        self._prev_tool = None
        self._watched_layer = None
        self.result = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addWidget(_label('Area of interest', 'pageTitle'))

        # ---- source card ------------------------------------------------------------------------------------
        card, c = _card()
        c.addWidget(_label('1. Choose the area', 'cardTitle'))
        self.src_group = QButtonGroup(self)

        self.rb_layer = QRadioButton('From a layer in the project')
        self.layer_combo = QgsMapLayerComboBox()
        self.layer_combo.setFilters(_polygon_filter())
        self.layer_combo.setAllowEmptyLayer(True)
        self.layer_combo.setLayer(None)
        self.cb_selected = QCheckBox('Selected features only')
        c.addWidget(self.rb_layer)
        c.addWidget(self._indent(self.layer_combo, self.cb_selected))

        self.rb_file = QRadioButton('From a file (Shapefile, GeoPackage, GeoJSON, KML…)')
        self.file_edit = QLineEdit()
        self.file_edit.setReadOnly(True)
        self.file_edit.setPlaceholderText('No file chosen')
        self.btn_browse = QPushButton('Browse…')
        self.btn_browse.setObjectName('secondary')
        file_row = QHBoxLayout()
        file_row.setContentsMargins(0, 0, 0, 0)
        file_row.addWidget(self.file_edit, 1)
        file_row.addWidget(self.btn_browse)
        file_w = QWidget()
        file_w.setLayout(file_row)
        self.sub_combo = QComboBox()
        self.sub_combo.hide()
        c.addWidget(self.rb_file)
        c.addWidget(self._indent(file_w, self.sub_combo))

        self.rb_draw = QRadioButton('Draw on the map')
        self.btn_draw = QPushButton('Start drawing')
        self.btn_draw.setObjectName('secondary')
        draw_hint = _label('Left click = add a point · right or double click = finish · '
                           'Backspace = undo · Esc = cancel')
        c.addWidget(self.rb_draw)
        c.addWidget(self._indent(self.btn_draw, draw_hint))

        for i, rb in enumerate((self.rb_layer, self.rb_file, self.rb_draw)):
            self.src_group.addButton(rb, i)
        self.rb_layer.setChecked(True)
        lay.addWidget(card)

        # ---- name + folder card -----------------------------------------------------------------------------
        card, c = _card()
        c.addWidget(_label('2. Name the area', 'cardTitle'))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText('e.g. Study_area_S2_Indices')
        self.name_edit.setMaxLength(workspace.MAX_NAME)
        c.addWidget(self.name_edit)
        row = QHBoxLayout()
        self.area_value = _label('–', 'keyNumber', wrap=False)
        self.area_hint = _label('Choose an area to see its size.')
        row.addWidget(self.area_value)
        row.addWidget(self.area_hint, 1)
        c.addLayout(row)
        folder_row = QHBoxLayout()
        self.folder_label = _label('')
        self.folder_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.btn_root = QPushButton('Change…')
        self.btn_root.setObjectName('secondary')
        self.btn_root.setToolTip('Choose the folder where S2 Link keeps its area folders')
        folder_row.addWidget(self.folder_label, 1)
        folder_row.addWidget(self.btn_root, 0, Qt.AlignmentFlag.AlignTop)
        c.addLayout(folder_row)
        lay.addWidget(card)

        # ---- continue ---------------------------------------------------------------------------------------
        self.status = _label('')
        self.status.hide()
        lay.addWidget(self.status)
        self.btn_continue = QPushButton('Continue: create the area folder')
        self.btn_continue.setObjectName('primary')
        lay.addWidget(self.btn_continue)

        # ---- ready card -------------------------------------------------------------------------------------
        self.ready_card, c = _card()
        c.addWidget(_label('Area ready', 'cardTitle'))
        self.ready_text = _label('')
        self.ready_text.setTextFormat(Qt.TextFormat.RichText)
        self.ready_text.setOpenExternalLinks(False)
        self.ready_text.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        c.addWidget(self.ready_text)
        row = QHBoxLayout()
        self.btn_zoom = QPushButton('Zoom to area')
        self.btn_zoom.setObjectName('secondary')
        self.btn_folder = QPushButton('Open folder')
        self.btn_folder.setObjectName('secondary')
        self.btn_next = QPushButton('Next: Indices →')
        self.btn_next.setObjectName('primary')
        row.addWidget(self.btn_zoom)
        row.addWidget(self.btn_folder)
        row.addStretch(1)
        row.addWidget(self.btn_next)
        c.addLayout(row)
        self.ready_card.hide()
        lay.addWidget(self.ready_card)

        # ---- signals ----------------------------------------------------------------------------------------
        self.src_group.idClicked.connect(self._source_changed)
        self.layer_combo.layerChanged.connect(self._layer_changed)
        self.cb_selected.toggled.connect(lambda _on: self.refresh())
        self.btn_browse.clicked.connect(self._browse)
        self.sub_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        self.btn_draw.clicked.connect(self._start_drawing)
        self.name_edit.textEdited.connect(self._name_edited)
        self.name_edit.textChanged.connect(lambda _t: self._update_folder_label())
        self.btn_root.clicked.connect(self._choose_root)
        self.btn_continue.clicked.connect(self._continue)
        self.btn_zoom.clicked.connect(self._zoom)
        self.btn_folder.clicked.connect(self._open_folder)
        self.btn_next.clicked.connect(self.nextRequested)

        self._source_changed(SRC_LAYER)
        self._update_folder_label()

    @staticmethod
    def _indent(*widgets):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 0, 0, 4)
        v.setSpacing(4)
        for x in widgets:
            v.addWidget(x)
        return w

    # ---- state helpers ---------------------------------------------------------------------------------------
    def source_id(self):
        return self.src_group.checkedId()

    def _say(self, text, state=None):
        if not text:
            self.status.hide()
            return
        self.status.setText(text)
        self.status.setObjectName('chip' if state else 'hint')
        style.set_state(self.status, state or '')
        self.status.show()

    def _set_geom(self, geom, source, default):
        self._geom = geom
        self._source = source
        if geom is None:
            self.area_value.setText('–')
        else:
            km2, epsg = aoi.measure(geom)
            self.area_value.setText(aoi.format_area(km2))
            self.area_hint.setText(f'measured in {aoi.utm_label(epsg)}')
        if default and (self._name_auto or not self.name_edit.text().strip()):
            self.name_edit.setText(default)
            self._name_auto = True
        self.ready_card.hide()

    def _clear_geom(self, hint='Choose an area to see its size.'):
        self._geom = None
        self.area_value.setText('–')
        self.area_hint.setText(hint)

    def _name_edited(self, _text):
        self._name_auto = False

    def _update_folder_label(self):
        root = settings.output_root()
        name = workspace.sanitize(self.name_edit.text()) if self.name_edit.text().strip() else '<area name>'
        self.folder_label.setText('Saved in: ' + style.wrap_path(os.path.join(root, name)))

    # ---- sources ---------------------------------------------------------------------------------------------
    def _source_changed(self, sid):
        self.layer_combo.setEnabled(sid == SRC_LAYER)
        self.cb_selected.setEnabled(sid == SRC_LAYER)
        self.file_edit.setEnabled(sid == SRC_FILE)
        self.btn_browse.setEnabled(sid == SRC_FILE)
        self.sub_combo.setEnabled(sid == SRC_FILE)
        self.btn_draw.setEnabled(sid == SRC_DRAW)
        if sid != SRC_DRAW:
            self._stop_drawing(clear=True)
        self.refresh()

    def _layer_changed(self, layer):
        if self._watched_layer is not None and not sip.isdeleted(self._watched_layer):
            try:
                self._watched_layer.selectionChanged.disconnect(self._selection_changed)
            except (TypeError, RuntimeError):
                pass
        self._watched_layer = layer
        if layer is not None:
            layer.selectionChanged.connect(self._selection_changed)
        self.refresh()

    def _selection_changed(self, *args):
        if self.source_id() == SRC_LAYER and self.cb_selected.isChecked():
            self.refresh()

    def _browse(self):
        start = os.path.dirname(self.file_edit.text()) if self.file_edit.text() else os.path.expanduser('~')
        path, _ = QFileDialog.getOpenFileName(self, 'Choose the area file', start, FILE_FILTER)
        if path:
            self.set_file(path)

    def set_file(self, path):
        self.rb_file.setChecked(True)
        self._source_changed(SRC_FILE)
        self.file_edit.setText(path)
        subs = aoi.polygon_sublayers(path)
        self.sub_combo.blockSignals(True)
        self.sub_combo.clear()
        for uri, label in subs:
            self.sub_combo.addItem(label, uri)
        self.sub_combo.blockSignals(False)
        self.sub_combo.setVisible(len(subs) > 1)
        if not subs:
            self._clear_geom()
            self._say('This file has no polygon layer.', 'bad')
            return
        self.refresh()

    def refresh(self):
        """Recompute the area preview for the current source (fast; big layers are done on Continue)."""
        self._say('')
        sid = self.source_id()
        try:
            if sid == SRC_LAYER:
                layer = self.layer_combo.currentLayer()
                if layer is None:
                    self._clear_geom('Choose a polygon layer.')
                    return
                g = aoi.geometry_from_layer(layer, self.cb_selected.isChecked(), aoi.PREVIEW_MAX_FEATURES)
                if g is None:
                    self._geom = None
                    self.area_value.setText('…')
                    self.area_hint.setText('Many features: the area is measured when you continue.')
                    if self._name_auto or not self.name_edit.text().strip():
                        self.name_edit.setText(workspace.default_name(layer.name()))
                    return
                self._set_geom(g, f'layer: {layer.name()}', workspace.default_name(layer.name()))
            elif sid == SRC_FILE:
                uri = self.sub_combo.currentData()
                if not uri:
                    self._clear_geom('Choose a file.')
                    return
                g = aoi.geometry_from_layer(aoi.open_file_layer(uri))
                base = os.path.splitext(os.path.basename(self.file_edit.text()))[0]
                if self.sub_combo.count() > 1:
                    base = self.sub_combo.currentText()
                self._set_geom(g, f'file: {self.file_edit.text()}'
                               + (f' ({self.sub_combo.currentText()})' if self.sub_combo.count() > 1 else ''),
                               workspace.default_name(base))
            else:
                if self._geom is None or self._source != 'drawn':
                    self._clear_geom('Click "Start drawing", then draw the area on the map.')
        except aoi.AreaError as e:
            self._clear_geom('')
            self._say(str(e), 'bad')

    # ---- drawing ---------------------------------------------------------------------------------------------
    def _start_drawing(self):
        self._stop_drawing(clear=True)
        self._prev_tool = self.canvas.mapTool()
        self._draw_tool = DrawAreaTool(self.canvas)
        self._draw_tool.finished.connect(self._drawn)
        self._draw_tool.cancelled.connect(self._draw_cancelled)
        self.canvas.setMapTool(self._draw_tool)
        self._clear_geom('Drawing… right or double click to finish.')
        self.btn_draw.setText('Drawing… (Esc = cancel)')

    def _restore_tool(self):
        if self._draw_tool is not None and self.canvas.mapTool() is self._draw_tool:
            if self._prev_tool is not None and not sip.isdeleted(self._prev_tool):
                self.canvas.setMapTool(self._prev_tool)
            else:
                self.canvas.unsetMapTool(self._draw_tool)
        self.btn_draw.setText('Draw again' if self._source == 'drawn' and self._geom is not None
                              else 'Start drawing')

    def _drawn(self, points):
        try:
            g = aoi.geometry_from_points(points, self.canvas.mapSettings().destinationCrs())
        except aoi.AreaError as e:
            self._say(str(e), 'bad')
            return
        self._name_auto = self._name_auto or self._source != 'drawn'
        self._set_geom(g, 'drawn', workspace.default_drawn_name())
        self._restore_tool()

    def _draw_cancelled(self):
        self._restore_tool()
        if self._source != 'drawn':
            self._clear_geom('Drawing cancelled. Click "Start drawing" to try again.')

    def _stop_drawing(self, clear=False, keep_geom=False):
        if self._draw_tool is None:
            return
        tool = self._draw_tool
        try:
            tool.finished.disconnect(self._drawn)
            tool.cancelled.disconnect(self._draw_cancelled)
        except (TypeError, RuntimeError):
            pass
        self._restore_tool()
        if clear:
            tool.clear()
            tool.remove()
            self._draw_tool = None
            if self._source == 'drawn' and not keep_geom:
                self._geom = None
                self._source = ''
        self.btn_draw.setText('Start drawing')

    # ---- folder ----------------------------------------------------------------------------------------------
    def _choose_root(self):
        d = QFileDialog.getExistingDirectory(self, 'Folder for the S2 Link area folders', settings.output_root())
        if d:
            settings.set_output_root(d)
            self._update_folder_label()

    def _continue(self):
        self._say('')
        sid = self.source_id()
        try:
            if sid == SRC_LAYER and self._geom is None and self.layer_combo.currentLayer() is not None:
                layer = self.layer_combo.currentLayer()
                self._say('Merging the features…', 'warn')
                self.repaint()
                g = aoi.geometry_from_layer(layer, self.cb_selected.isChecked())
                self._set_geom(g, f'layer: {layer.name()}', workspace.default_name(layer.name()))
            if self._geom is None:
                raise aoi.AreaError('Choose an area first (a layer, a file or a drawing).')
            name = workspace.sanitize(self.name_edit.text())
            if not self.name_edit.text().strip():
                raise aoi.AreaError('Give the area a name.')
            if name != self.name_edit.text():
                self.name_edit.setText(name)
            root = settings.output_root()
            os.makedirs(root, exist_ok=True)

            opened_existing = False
            if workspace.exists(root, name):
                choice = self._ask_existing(root, name)
                if choice is None:
                    return
                if choice == 'open':
                    area, gpkg = workspace.open_existing(root, name)
                    opened_existing = True
                else:
                    name = choice
                    self.name_edit.setText(name)
            if not opened_existing:
                area = aoi.build_area(name, self._source, self._geom)
                gpkg = workspace.create(area, root, self.version)
        except aoi.AreaError as e:
            self._say(str(e), 'bad')
            return
        except OSError as e:
            self._say(f'Could not create the folder: {e}', 'bad')
            return

        self._stop_drawing(clear=True, keep_geom=True)     # the saved outline layer replaces the drawing
        layers.add_aoi_layer(gpkg, area.name)
        layers.zoom_to(self.canvas, area.geom)
        self.result = {'area': area, 'gpkg': gpkg, 'folder': os.path.dirname(gpkg),
                       'opened_existing': opened_existing}
        self._show_ready()
        self.areaReady.emit(self.result)

    def _ask_existing(self, root, name):
        new = workspace.next_free_name(root, name)
        box = QMessageBox(self)
        box.setWindowTitle(style.BRAND_NAME)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f'An area folder named "{name}" already exists.')
        box.setInformativeText('Open it to keep its earlier results (its saved outline is used), '
                               f'or save this area under a new name ("{new}").')
        b_open = box.addButton('Open existing', QMessageBox.ButtonRole.AcceptRole)
        b_new = box.addButton(f'Use "{new}"', QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is b_open:
            return 'open'
        if box.clickedButton() is b_new:
            return new
        return None

    def _show_ready(self):
        r = self.result
        a = r['area']
        url = QUrl.fromLocalFile(r['folder']).toString()
        extra = ' (opened the existing folder; earlier results are kept)' if r['opened_existing'] else ''
        simp = (f'<br>Outline for Earth Engine simplified at {a.simplify_m:g} m ({a.n_vertices:,} vertices).'
                if a.simplify_m else '')
        self.ready_text.setText(
            f'<b>{a.name}</b>{extra}<br>{aoi.format_area(a.area_km2)} · {aoi.utm_label(a.utm_epsg)}<br>'
            f'<a href="{url}">{style.wrap_path(r["folder"])}</a>{simp}')
        self.ready_card.show()

    def _zoom(self):
        if self.result:
            layers.zoom_to(self.canvas, self.result['area'].geom)

    def _open_folder(self):
        if self.result:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.result['folder']))

    # ---- lifecycle -------------------------------------------------------------------------------------------
    def cleanup(self):
        """Called when the plugin unloads: restore the map tool and remove the drawing."""
        self._stop_drawing(clear=True)
        if self._watched_layer is not None and not sip.isdeleted(self._watched_layer):
            try:
                self._watched_layer.selectionChanged.disconnect(self._selection_changed)
            except (TypeError, RuntimeError):
                pass
        self._watched_layer = None
