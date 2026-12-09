"""Step 4, Run & results: summary, Run / Cancel, progress, log, list of produced maps, time-series chart."""

import datetime as dt
import os

from qgis.PyQt.QtCore import QUrl, Qt, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit, QProgressBar, QPushButton,
    QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from qgis.PyQt import sip

from . import style


def _label(text, name='hint'):
    lbl = QLabel(text)
    lbl.setObjectName(name)
    lbl.setWordWrap(True)
    return lbl


def _card():
    card = QFrame()
    card.setObjectName('card')
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(8)
    return card, lay


class RunPage(QWidget):
    runRequested = pyqtSignal()
    cancelRequested = pyqtSignal()
    zoomRequested = pyqtSignal()
    layerToggled = pyqtSignal(str, bool)      # layer id, visible

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('page')
        self.folder = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addWidget(_label('Run & results', 'pageTitle'))

        card, c = _card()
        c.addWidget(_label('Summary', 'cardTitle'))
        self.summary = _label('')
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        c.addWidget(self.summary)
        lay.addWidget(card)

        self.problem = _label('')
        lay.addWidget(self.problem)
        row = QHBoxLayout()
        self.btn_run = QPushButton('Run in Earth Engine')
        self.btn_run.setObjectName('primary')
        self.btn_cancel = QPushButton('Cancel')
        self.btn_cancel.setObjectName('secondary')
        self.btn_cancel.setEnabled(False)
        row.addWidget(self.btn_run, 1)
        row.addWidget(self.btn_cancel)
        lay.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.hide()
        lay.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setObjectName('log')
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(110)
        self.log.setMaximumHeight(200)
        self.log.hide()
        lay.addWidget(self.log)

        self.results_card, c = _card()
        c.addWidget(_label('Maps', 'cardTitle'))
        self.results = QTreeWidget()
        self.results.setObjectName('table')
        self.results.setHeaderLabels(('Map', 'Date / period', 'Size'))
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        self.results.setAlternatingRowColors(True)
        self.results.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        h = self.results.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.results.headerItem().setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.results.setFixedHeight(60)
        c.addWidget(self.results)
        self.results_hint = _label('Tick or untick a map to show or hide it. The files are in the area folder '
                                   '(rasters/), catalogued in its GeoPackage.')
        c.addWidget(self.results_hint)
        row = QHBoxLayout()
        self.btn_zoom = QPushButton('Zoom to area')
        self.btn_zoom.setObjectName('secondary')
        self.btn_folder = QPushButton('Open folder')
        self.btn_folder.setObjectName('secondary')
        row.addWidget(self.btn_zoom)
        row.addWidget(self.btn_folder)
        row.addStretch(1)
        c.addLayout(row)
        self.results_card.hide()
        lay.addWidget(self.results_card)

        # time series: chart + table files (built on first use, so matplotlib loads only when needed)
        self.ts_card, c = _card()
        self.ts_title = _label('Time series', 'cardTitle')
        c.addWidget(self.ts_title)
        self.ts_info = _label('')
        self.ts_info.setTextFormat(Qt.TextFormat.RichText)
        c.addWidget(self.ts_info)
        self.ts_holder = QVBoxLayout()
        c.addLayout(self.ts_holder)
        self.chart = None
        self.animator = None
        self.anim_holder = QVBoxLayout()
        row = QHBoxLayout()
        self.btn_large = QPushButton('Larger chart…')
        self.btn_large.setObjectName('secondary')
        self.btn_png = QPushButton('Save PNG…')
        self.btn_png.setObjectName('secondary')
        self.btn_table = QPushButton('Open table')
        self.btn_table.setObjectName('secondary')
        self.btn_table.setToolTip('Open the Excel table (the CSV copy is in the same folder)')
        for b in (self.btn_large, self.btn_png, self.btn_table):
            row.addWidget(b)
        row.addStretch(1)
        c.addLayout(row)
        c.addLayout(self.anim_holder)
        self.ts_card.hide()
        lay.addWidget(self.ts_card)
        self._ts = None
        self.btn_large.clicked.connect(self._open_large)
        self.btn_png.clicked.connect(lambda: self.chart and self.chart.save_png())
        self.btn_table.clicked.connect(self._open_table)

        self.btn_run.clicked.connect(self.runRequested)
        self.btn_cancel.clicked.connect(self.cancelRequested)
        self.btn_zoom.clicked.connect(self.zoomRequested)
        self.btn_folder.clicked.connect(self._open_folder)
        self.results.itemChanged.connect(self._item_changed)

    # ---- state -----------------------------------------------------------------------------------------------
    def set_summary(self, html, problem=None):
        self.summary.setText(html)
        self.problem.setText(problem or '')
        self.problem.setVisible(bool(problem))
        if problem:
            self.problem.setObjectName('chip')
            style.set_state(self.problem, 'warn')
        self.btn_run.setEnabled(problem is None and not self.btn_cancel.isEnabled())

    def set_running(self, running):
        self.btn_run.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        self.progress.setVisible(True)
        self.log.setVisible(True)
        if running:
            self.progress.setValue(0)
            self.log.clear()

    def add_log(self, text):
        self.log.appendPlainText(f'{dt.datetime.now():%H:%M:%S}  {text}')

    def set_progress(self, value):
        self.progress.setValue(int(value))

    def add_result(self, layer_id, name, period, size_kb, tooltip='', checked=True):
        self.results.blockSignals(True)
        item = QTreeWidgetItem([name, period, f'{size_kb:,.0f} KB'])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        item.setData(0, Qt.ItemDataRole.UserRole, layer_id)
        item.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for col in range(3):
            item.setToolTip(col, tooltip)
        self.results.insertTopLevelItem(0, item)
        self.results.blockSignals(False)
        rows = min(self.results.topLevelItemCount(), 8)   # grow with the list, scroll after 8 maps
        self.results.setFixedHeight(self.results.header().sizeHint().height()
                                    + rows * self.results.sizeHintForRow(0) + 2 * self.results.frameWidth() + 2)
        self.results_card.show()

    def prune(self, alive):
        """Drop rows whose layer is gone (replaced by a re-run, or removed by the user)."""
        for i in reversed(range(self.results.topLevelItemCount())):
            if not alive(self.results.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)):
                self.results.takeTopLevelItem(i)

    def uncheck_all(self):
        self.results.blockSignals(True)
        for i in range(self.results.topLevelItemCount()):
            self.results.topLevelItem(i).setCheckState(0, Qt.CheckState.Unchecked)
        self.results.blockSignals(False)

    def set_folder(self, folder):
        self.folder = folder

    def _item_changed(self, item, col=0):
        if col == 0:
            self.layerToggled.emit(item.data(0, Qt.ItemDataRole.UserRole),
                                   item.checkState(0) == Qt.CheckState.Checked)

    # ---- time series ----------------------------------------------------------------------------------------
    def show_timeseries(self, rows, keys, title, info_html, table_path, folder, png_name, cfg=None,
                        project_fn=None):
        from .chart import ALL, TimeSeriesChart
        if self.chart is None:
            self.chart = TimeSeriesChart(self)
            self.ts_holder.addWidget(self.chart)
            self.chart.dateClicked.connect(self._chart_clicked)
            self.chart.pick.currentIndexChanged.connect(lambda _i: self._anim_key_from_chart())
        self._all = ALL
        self._ts = {'rows': rows, 'keys': keys, 'title': title, 'table': table_path, 'folder': folder,
                    'png': png_name}
        self.chart.set_data(rows, keys, title, png_name, folder)
        self.ts_title.setText(title)
        self.ts_info.setText(info_html)
        self.btn_table.setEnabled(bool(table_path) and os.path.exists(table_path))
        self.ts_card.show()
        if cfg is not None and project_fn is not None:
            from .animation import Animator
            if self.animator is None:
                self.animator = Animator(project_fn, self)
                self.anim_holder.addWidget(self.animator)
                self.animator.frameShown.connect(self._frame_shown)
                self.animator.zoomRequested.connect(self.zoomRequested)
            self.animator.set_series(cfg, rows, self._anim_key())

    def _anim_key(self):
        s = self.chart.shown() if self.chart else None
        return self._ts['keys'][0] if (s is None or s == self._all) else s

    def _anim_key_from_chart(self):
        if self.animator is not None and self._ts:
            self.animator.set_key(self._anim_key())

    def _chart_clicked(self, date):
        if self.animator is not None:
            i = self.animator.date_index(date)
            if i >= 0:
                self.animator.pause()
                self.animator.show_frame(i)

    def _frame_shown(self, date):
        for ch in (self.chart, getattr(self, '_large_chart', None)):
            if ch is not None and not sip.isdeleted(ch):
                ch.set_cursor(date)

    def hide_timeseries(self):
        self.stop_animation()
        self.ts_card.hide()

    def stop_animation(self, final=False):
        if self.animator is not None:
            if final:
                self.animator.shutdown()
            else:
                self.animator.pause()
                self.animator.remove_layer()

    def _open_large(self):
        if not self._ts:
            return
        from .chart import ChartDialog
        s = self._ts
        dlg = ChartDialog(self.window(), s['rows'], s['keys'], s['title'], s['png'], s['folder'],
                          show=self.chart.shown() if self.chart else None)
        self._large_chart = dlg.chart
        dlg.chart.dateClicked.connect(self._chart_clicked)
        if self.animator is not None and 0 <= self.animator.i < len(self.animator.points):
            dlg.chart.set_cursor(self.animator.points[self.animator.i]['date'])
        dlg.exec()
        self._large_chart = None

    def _open_table(self):
        if self._ts and self._ts['table'] and os.path.exists(self._ts['table']):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._ts['table']))

    def _open_folder(self):
        if self.folder and os.path.isdir(self.folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder))
