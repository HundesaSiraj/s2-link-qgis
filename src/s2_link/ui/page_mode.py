"""Step 3, Mode and period: dates, mode (period composite / seasonal composite / single acquisition / time
series), Find dates (table with area cover, cloud and usable share), advanced settings (max cloud cover,
Cloud Score+ score, SCL classes, pixel size, precision, count band)."""

import datetime as dt

from qgis.PyQt.QtCore import QDate, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QRadioButton, QSpinBox, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from . import style
from ..core import composite, indices
from ..core import timeseries as tsc
from ..core import seasons as ss
from ..core.sentinel2 import CHUNK_DAYS, DEFAULT_CLOUD_THR, DEFAULT_MAX_CLOUD, DEFAULT_SCL, FIRST_DATE, SCL_CLASSES
from ..qgis_io import settings

MODES = ('period', 'seasonal', 'single', 'timeseries')
FULL_COVER = 99.5          # % of the area: "covers the whole area"
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
COLS = ('Date', 'Image', 'Covers', 'Cloud', 'Usable')
MAX_MERGE = 3             # dates that can be merged in one single-acquisition image
VISIBLE_ROWS = 10         # the date table shows about this many dates; longer periods scroll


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


def _qdate(d):
    return QDate(d.year, d.month, d.day)


def _pydate(q):
    return dt.date(q.year(), q.month(), q.day())


def _default_period():
    """The last 3 complete months (short windows by default)."""
    today = dt.date.today()
    end = today.replace(day=1) - dt.timedelta(days=1)
    y, m = end.year, end.month - 2
    while m < 1:
        m += 12
        y -= 1
    return dt.date(y, m, 1), end


def _ints(text, default):
    try:
        return [int(x) for x in str(text).split(',') if x.strip() != '']
    except ValueError:
        return list(default)


class _DateRow(QTreeWidgetItem):
    """Sorts numerically (by SORT_ROLE), not by the shown text."""

    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, SORT_ROLE), other.data(col, SORT_ROLE)
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


class ModePage(QWidget):
    findDatesRequested = pyqtSignal(dict)
    coverageRequested = pyqtSignal(list)      # ticked dates (merge order); [] = clear the map
    zoomRequested = pyqtSignal()
    changed = pyqtSignal()
    nextRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('page')
        self._dates = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addWidget(_label('Mode and period', 'pageTitle'))

        # ---- period -----------------------------------------------------------------------------------------
        card, c = _card()
        c.addWidget(_label('1. Period', 'cardTitle'))
        row = QHBoxLayout()
        d0, d1 = _default_period()
        try:
            d0 = dt.date.fromisoformat(settings.get('last_start', '')) if settings.get('last_start', '') else d0
            d1 = dt.date.fromisoformat(settings.get('last_end', '')) if settings.get('last_end', '') else d1
        except ValueError:
            pass
        self.start = self._date_edit(d0)
        self.end = self._date_edit(d1)
        row.addWidget(_label('From'))
        row.addWidget(self.start, 1)
        row.addWidget(_label('to'))
        row.addWidget(self.end, 1)
        c.addLayout(row)
        self.period_hint = _label('')
        c.addWidget(self.period_hint)
        lay.addWidget(card)

        # ---- mode -------------------------------------------------------------------------------------------
        card, c = _card()
        c.addWidget(_label('2. What to make', 'cardTitle'))
        self.mode_group = QButtonGroup(self)
        self.rb = {}
        texts = {
            'period': 'Period composite: one image for the whole period',
            'seasonal': 'Seasonal composite: chosen months, one map per year or pooled',
            'single': 'Single acquisition: one satellite date',
            'timeseries': 'Time series: the area\'s index values over time, as a chart and a table',
        }
        for i, m in enumerate(MODES):
            rb = QRadioButton(texts[m])
            self.rb[m] = rb
            self.mode_group.addButton(rb, i)
            c.addWidget(rb)
            if m == 'period':
                self.stat = QComboBox()
                for k, v in composite.STATISTICS.items():
                    self.stat.addItem(v, k)
                self.stat.setToolTip('How the clear observations of each pixel are combined. Median is robust to '
                                     'left-over clouds and shadows.')
                self.period_note = _label('')
                self.stat_box = self._indent(self._row(_label('Statistic'), self.stat), self.period_note)
                c.addWidget(self.stat_box)
            if m == 'seasonal':
                self.season_box = self._build_seasonal()
                c.addWidget(self.season_box)
            if m == 'single':
                self.single_box = self._build_single()
                c.addWidget(self.single_box)
            if m == 'timeseries':
                self.ts_box = self._build_timeseries()
                c.addWidget(self.ts_box)
        lay.addWidget(card)

        # ---- advanced settings ------------------------------------------------------------------------------
        lay.addWidget(self._build_advanced())

        self.status = _label('')
        lay.addWidget(self.status)
        self.btn_next = QPushButton('Next: Run →')
        self.btn_next.setObjectName('primary')
        lay.addWidget(self.btn_next)

        # restore + signals
        self._set_combo(self.stat, settings.get('stat', 'median'))
        self._set_combo(self.pixel, settings.get('pixel', 'native'))
        self._set_combo(self.precision, settings.get('precision', 'int16'))
        self.count_band.setChecked(str(settings.get('count_band', 'false')).lower() == 'true')
        mode = settings.get('mode', 'period')
        (self.rb.get(mode) or self.rb['period']).setChecked(True)
        self._set_combo(self.stat_season, self.stat.currentData())

        self.btn_adv.toggled.connect(self._toggle_adv)
        self.start.dateChanged.connect(self._period_changed)
        self.end.dateChanged.connect(self._period_changed)
        self.mode_group.idClicked.connect(lambda _i: self._mode_changed())
        self.btn_find.clicked.connect(self._find)
        self.dates_table.itemChanged.connect(self._ticked)
        self.dates_table.itemClicked.connect(self._row_clicked)
        self.btn_untick.clicked.connect(self._untick_all)
        self.btn_zoom_area.clicked.connect(self.zoomRequested)
        self.show_map.toggled.connect(self._show_map_toggled)
        self.only_usable.toggled.connect(lambda _b: self._fill_table())
        for w in (self.stat, self.pixel, self.precision):
            w.currentIndexChanged.connect(lambda _i: self._update())
        self.stat.currentIndexChanged.connect(lambda _i: self._sync_stat(self.stat, self.stat_season))
        self.stat_season.currentIndexChanged.connect(lambda _i: self._sync_stat(self.stat_season, self.stat))
        for b in self.month_buttons.values():
            b.toggled.connect(lambda _on: self._update())
        self.per_year.toggled.connect(lambda _on: self._update())
        self.skip_partial.toggled.connect(lambda _on: self._update())
        self.cloud.valueChanged.connect(self._mask_changed)
        self.scl_on.toggled.connect(self._mask_changed)
        for cb in self.scl_boxes.values():
            cb.toggled.connect(self._mask_changed)
        self.max_cloud.valueChanged.connect(self._max_cloud_changed)
        self.count_band.toggled.connect(lambda _b: self._update())
        self.ts_month.toggled.connect(lambda _on: self._update())
        self.min_clear.valueChanged.connect(lambda _v: self._update())
        self.btn_next.clicked.connect(self.nextRequested)
        self._scl_enable()
        self._mode_changed()
        self._period_changed()

    # ---- building blocks -------------------------------------------------------------------------------------
    def _build_seasonal(self):
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        chosen = _ints(settings.get('season_months', '6,7,8'), [6, 7, 8])
        self.month_buttons = {}
        for i, name in enumerate(ss.MONTHS):
            b = QPushButton(name)
            b.setObjectName('month')
            b.setCheckable(True)
            b.setChecked(i + 1 in chosen)
            b.setToolTip(f'Include {name} in the season')
            self.month_buttons[i + 1] = b
            grid.addWidget(b, i // 6, i % 6)
        months = QWidget()
        months.setLayout(grid)
        presets = QWidget()
        ph = QHBoxLayout(presets)
        ph.setContentsMargins(0, 0, 0, 0)
        ph.setSpacing(2)
        ph.addWidget(_label('Presets:'))
        tips = {'DJF': 'December–February', 'MAM': 'March–May', 'JJA': 'June–August', 'SON': 'September–November'}
        for name, ms in ss.PRESETS.items():
            b = QPushButton(name)
            b.setObjectName('link')
            b.setToolTip(tips[name])
            b.clicked.connect(lambda _c=False, ms=ms: self._set_months(ms))
            ph.addWidget(b)
        clear = QPushButton('Clear')
        clear.setObjectName('link')
        clear.clicked.connect(lambda: self._set_months([]))
        ph.addWidget(clear)
        ph.addStretch(1)
        self.per_year = QRadioButton('One map per year')
        self.pooled = QRadioButton('One map pooled over all the years')
        grp = QButtonGroup(self)
        grp.addButton(self.per_year)
        grp.addButton(self.pooled)
        (self.per_year if str(settings.get('season_per_year', 'true')).lower() == 'true'
         else self.pooled).setChecked(True)
        self.stat_season = QComboBox()
        for k, v in composite.STATISTICS.items():
            self.stat_season.addItem(v, k)
        self.skip_partial = QCheckBox('Skip seasons cut off by the start or end of the period')
        self.skip_partial.setChecked(str(settings.get('season_skip_partial', 'true')).lower() == 'true')
        self.skip_partial.setToolTip('A season is incomplete when the period does not contain all its months '
                                     '(e.g. DJF in a January–December period). Untick to use the months that are '
                                     'inside the period anyway.')
        self.season_preview = _label('')
        self.season_preview.setTextFormat(Qt.TextFormat.RichText)
        rule = _label('A season that crosses New Year belongs to the year in which it starts '
                      '(Dec 2023 – Feb 2024 = season 2023).')
        return self._indent(_label('Months', 'subTitle'), months, presets,
                            self._row(self.per_year, self.pooled), self._row(_label('Statistic'), self.stat_season),
                            self.skip_partial, self.season_preview, rule)

    def _build_timeseries(self):
        self.ts_date = QRadioButton('Every usable date')
        self.ts_month = QRadioButton('Monthly (median of the month\'s usable dates)')
        grp = QButtonGroup(self)
        grp.addButton(self.ts_date)
        grp.addButton(self.ts_month)
        (self.ts_month if settings.get('ts_step', 'date') == 'month' else self.ts_date).setChecked(True)
        self.min_clear = QSpinBox()
        self.min_clear.setRange(10, 100)
        self.min_clear.setSingleStep(5)
        self.min_clear.setSuffix(' %')
        self.min_clear.setValue(int(float(settings.get('ts_min_clear', tsc.DEFAULT_MIN_CLEAR))))
        self.min_clear.setToolTip('A date is used only when at least this share of YOUR AREA has a clear '
                                  'observation (covered by the image and not cloudy). Dates below it are kept in '
                                  'the table, marked as skipped, so you can see the gaps.')
        note = _label('For every point: mean, median, standard deviation, 10th and 90th percentile of the area\'s '
                      'pixels. Saved as Excel and CSV in the area folder (tables/) and in its GeoPackage. '
                      'No maps are made.')
        return self._indent(_label('One point per', 'subTitle'), self.ts_date, self.ts_month,
                            self._row(QLabel('Use a date when at least'), self.min_clear,
                                      QLabel('of the area is usable')), note)

    def _set_months(self, months):
        for m, b in self.month_buttons.items():
            b.blockSignals(True)
            b.setChecked(m in months)
            b.blockSignals(False)
        self._update()

    def season_months(self):
        return [m for m, b in self.month_buttons.items() if b.isChecked()]

    def _sync_stat(self, src, dst):
        dst.blockSignals(True)
        self._set_combo(dst, src.currentData())
        dst.blockSignals(False)
        self._update()

    def _season_windows(self):
        ms = self.season_months()
        if not ms:
            return [], []
        ws = ss.seasons(_pydate(self.start.date()), _pydate(self.end.date()), ms)
        used = [w for w in ws if w['complete'] or not self.skip_partial.isChecked()]
        return ws, used

    def _season_preview(self):
        ms = self.season_months()
        if not ms:
            self.season_preview.setText('Tick at least one month.')
            return
        ws, used = self._season_windows()
        lab = ss.label(ms)
        lines = []
        for w in ws:
            ok = w in used
            mark = '\u2714' if w['complete'] else ('\u25d0' if ok else '\u2716')
            colour = style.GREEN if w['complete'] else (style.ORANGE_TEXT if ok else style.MUTED)
            note = '' if w['complete'] else (' (incomplete, used)' if ok else ' (incomplete, skipped)')
            lines.append(f'<span style="color:{colour}">{mark} {w["year"]}: {ss.window_text(w)}{note}</span>')
        if not used:
            head = f'<b>No complete {lab} season inside the period.</b> Extend the period, or untick "Skip…".'
        elif self.per_year.isChecked():
            n = len(used)
            head = f'<b>{n} map{"s" if n > 1 else ""} per index</b> (season {lab}, one per year):'
        else:
            yrs = [w['year'] for w in used]
            span = str(yrs[0]) if len(yrs) == 1 else f'{yrs[0]}–{yrs[-1]}'
            head = f'<b>1 map per index</b>: season {lab} pooled over {span} ({len(used)} season-years):'
        extra = ('<br><span style="color:#8A4B00">Many maps: each takes about 5–10 s per index.</span>'
                 if self.per_year.isChecked() and len(used) > 10 else '')
        self.season_preview.setText(head + '<br>' + '<br>'.join(lines) + extra)

    def _build_single(self):
        self.btn_find = QPushButton('Find dates')
        self.btn_find.setObjectName('secondary')
        self.btn_find.setToolTip('Lists every Sentinel-2 date in the period with its cover and cloud over your area')
        self.dates_hint = _label('Click "Find dates", then pick one date.')
        self.dates_hint.setTextFormat(Qt.TextFormat.RichText)
        self.only_usable = QCheckBox('Show only dates under the max cloud cover')
        self.only_usable.setChecked(str(settings.get('only_usable', 'false')).lower() == 'true')
        t = QTreeWidget()
        t.setObjectName('table')
        t.setColumnCount(len(COLS))
        t.setHeaderLabels(COLS)
        t.setRootIsDecorated(False)
        t.setUniformRowHeights(True)
        t.setAlternatingRowColors(True)
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setSortingEnabled(True)
        t.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        h = t.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)   # date
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)   # image ID
        for i in range(2, len(COLS)):                                         # numbers share the rest evenly
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            t.headerItem().setTextAlignment(i, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tips = ('Acquisition date (UTC). ★ = at most the max cloud cover and the whole area covered.',
                'Last 4 characters of the Earth Engine image ID (one per tile that day); hover for the full ID.',
                'Share of your area inside the satellite image that day.',
                'Share of the covered part that is cloud, cloud shadow or otherwise masked.',
                'Share of your whole area that is clear and usable.')
        for i, tip in enumerate(tips):
            t.headerItem().setToolTip(i, tip)
        self.dates_table = t
        self._mono = QFont('Consolas')
        self._mono.setStyleHint(QFont.StyleHint.Monospace)
        self.legend = _label(f'Tick one date. If it does not cover the whole area, tick a second (up to '
                             f'{MAX_MERGE}) to merge them. \u2605 cloud under the limit and full cover \u00b7 grey: '
                             'more cloud than the limit \u00b7 click a column title to sort.')
        self.merge_info = _label('')
        self.merge_info.setTextFormat(Qt.TextFormat.RichText)
        self.coverage_info = _label('')
        self.coverage_info.setTextFormat(Qt.TextFormat.RichText)
        self.btn_untick = QPushButton('Untick all')
        self.btn_untick.setObjectName('link')
        self.show_map = QCheckBox('Show on the map which part of the area each ticked date covers')
        self.show_map.setChecked(str(settings.get('show_coverage', 'true')).lower() == 'true')
        self.btn_zoom_area = QPushButton('Zoom to area')
        self.btn_zoom_area.setObjectName('link')
        links = QWidget()
        lh = QHBoxLayout(links)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.addWidget(self.btn_untick)
        lh.addWidget(self.btn_zoom_area)
        lh.addStretch(1)
        self.links = links
        box = self._indent(self.btn_find, self.dates_hint, self.only_usable, self.dates_table, self.links,
                           self.show_map, self.coverage_info, self.merge_info, self.legend)
        return box

    def _build_advanced(self):
        card, c = _card()
        self.btn_adv = QPushButton('▸ Advanced settings')
        self.btn_adv.setObjectName('link')
        self.btn_adv.setCheckable(True)
        c.addWidget(self.btn_adv)
        self.adv = QWidget()
        v = QVBoxLayout(self.adv)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        # clouds
        v.addWidget(_label('Clouds', 'subTitle'))
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        self.max_cloud = QSpinBox()
        self.max_cloud.setRange(0, 100)
        self.max_cloud.setSingleStep(5)
        self.max_cloud.setSuffix(' %')
        self.max_cloud.setValue(int(float(settings.get('max_cloud', DEFAULT_MAX_CLOUD))))
        self.max_cloud.setToolTip('Cloud cover over YOUR AREA (not the whole satellite tile). Period composite: '
                                  'days with more cloud are skipped. Single acquisition: such dates are greyed.')
        self.cloud = QDoubleSpinBox()
        self.cloud.setRange(0.30, 0.95)
        self.cloud.setSingleStep(0.05)
        self.cloud.setDecimals(2)
        self.cloud.setValue(float(settings.get('cloud_thr', DEFAULT_CLOUD_THR)))
        self.cloud.setToolTip('Per pixel: a pixel is used when its Cloud Score+ clear score is at least this. '
                              'Higher = stricter (fewer clouds, fewer pixels). 0.60 is the usual choice.')
        g.addWidget(_label('Max cloud cover over the area'), 0, 0)
        g.addWidget(self.max_cloud, 0, 1)
        g.addWidget(_label('Pixel clear score (Cloud Score+) ≥'), 1, 0)
        g.addWidget(self.cloud, 1, 1)
        g.setColumnStretch(0, 1)
        v.addLayout(g)

        self.scl_on = QCheckBox('Also mask with the Scene Classification (SCL)')
        self.scl_on.setChecked(str(settings.get('scl_on', 'true')).lower() == 'true')
        self.scl_on.setToolTip('The Sentinel-2 L2A scene classification removes the classes ticked below as well. '
                               'Vegetation, bare soil and water are never masked.')
        v.addWidget(self.scl_on)
        chosen = _ints(settings.get('scl_classes', ','.join(map(str, DEFAULT_SCL))), DEFAULT_SCL)
        self.scl_box = QWidget()
        sg = QGridLayout(self.scl_box)
        sg.setContentsMargins(24, 0, 0, 0)
        sg.setHorizontalSpacing(12)
        sg.setVerticalSpacing(2)
        self.scl_boxes = {}
        for i, (code, name) in enumerate(SCL_CLASSES.items()):
            cb = QCheckBox(f'{code}  {name}')
            cb.setObjectName('small')
            cb.setChecked(code in chosen)
            self.scl_boxes[code] = cb
            sg.addWidget(cb, i // 2, i % 2)
        v.addWidget(self.scl_box)
        self.scl_default = QPushButton('Standard classes (1, 3, 8, 9, 10)')
        self.scl_default.setObjectName('link')
        self.scl_default.clicked.connect(self._scl_standard)
        v.addWidget(self._indent(self.scl_default))

        # output
        v.addWidget(_label('Output', 'subTitle'))
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        self.pixel = QComboBox()
        self.pixel.addItem('Native (10 m or 20 m per index)', 'native')
        for m in (10, 20, 30, 60):
            self.pixel.addItem(f'{m} m', m)
        self.precision = QComboBox()
        for k, val in indices.PRECISIONS.items():
            self.precision.addItem(val['label'], k)
        self.precision.setToolTip('Compact Int16 keeps 4 decimals at about half the size of Float32 (recommended).')
        g.addWidget(_label('Pixel size'), 0, 0)
        g.addWidget(self.pixel, 0, 1)
        g.addWidget(_label('Output precision'), 1, 0)
        g.addWidget(self.precision, 1, 1)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        self.count_band = QCheckBox('Also save the number of clear days per pixel (composites)')
        v.addWidget(self.count_band)
        self.adv.hide()
        c.addWidget(self.adv)
        return card

    # ---- small helpers ---------------------------------------------------------------------------------------
    @staticmethod
    def _date_edit(d):
        e = QDateEdit(_qdate(d))
        e.setCalendarPopup(True)
        e.setDisplayFormat('yyyy-MM-dd')
        e.setMinimumDate(_qdate(FIRST_DATE))
        e.setMaximumDate(_qdate(dt.date.today()))
        return e

    @staticmethod
    def _row(*widgets):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        for x in widgets:
            h.addWidget(x)
        h.addStretch(1)
        return w

    @staticmethod
    def _indent(*widgets):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 0, 0, 4)
        v.setSpacing(4)
        for x in widgets:
            v.addWidget(x)
        return w

    @staticmethod
    def _set_combo(combo, value):
        for i in range(combo.count()):
            if str(combo.itemData(i)) == str(value):
                combo.setCurrentIndex(i)
                return

    def _toggle_adv(self, on):
        self.adv.setVisible(on)
        self.btn_adv.setText(('▾' if on else '▸') + ' Advanced settings')

    def mode(self):
        for m, rb in self.rb.items():
            if rb.isChecked():
                return m
        return 'period'

    def scl_classes(self):
        if not self.scl_on.isChecked():
            return []
        return [code for code, cb in self.scl_boxes.items() if cb.isChecked()]

    def _scl_standard(self):
        for code, cb in self.scl_boxes.items():
            cb.blockSignals(True)
            cb.setChecked(code in DEFAULT_SCL)
            cb.blockSignals(False)
        self.scl_on.setChecked(True)
        self._mask_changed()

    def _scl_enable(self):
        self.scl_box.setEnabled(self.scl_on.isChecked())
        self.scl_default.setEnabled(self.scl_on.isChecked())

    # ---- reactions -------------------------------------------------------------------------------------------
    def _period_changed(self, *_):
        self._period_hint_only()
        self._clear_dates()
        self._update()

    def _period_hint_only(self):
        """The hint under the dates (also refreshed on a mode switch, without clearing the found dates)."""
        d0, d1 = _pydate(self.start.date()), _pydate(self.end.date())
        days = (d1 - d0).days + 1
        if days <= 0:
            self.period_hint.setText('The end date must be after the start date.')
        elif self.mode() == 'timeseries' and days > 3 * 366:
            self.period_hint.setText(f'{days} days: a long time series takes a few minutes (about 15 s per '
                                     'year of dates for a small area).')
        elif self.mode() == 'seasonal':
            self.period_hint.setText(f'{days} days. Only the ticked months inside it are used (one season per '
                                     'year).')
        elif days > 366:
            self.period_hint.setText(f'{days} days: a long period takes longer to process. '
                                     'Short windows (2–3 months) are the quickest.')
        else:
            self.period_hint.setText(f'{days} days. Sentinel-2 data are available from {FIRST_DATE.isoformat()}.')

    def _mask_changed(self, *_):
        """Cloud Score+ or SCL changed: the measured dates are no longer valid."""
        self._scl_enable()
        self._clear_dates()
        self._update()

    def _max_cloud_changed(self, *_):
        """Only the limit changed: the measured dates stay valid, just re-mark them."""
        self._fill_table(keep=self.selected_dates())
        self._update()

    def _mode_changed(self):
        m = self.mode()
        self.stat_box.setVisible(m == 'period')
        self.season_box.setVisible(m == 'seasonal')
        self.single_box.setVisible(m == 'single')          # only the chosen mode's options take space
        self.ts_box.setVisible(m == 'timeseries')
        self.btn_find.setEnabled(m == 'single')
        self.count_band.setEnabled(m in ('period', 'seasonal'))
        for w in (self.pixel, self.precision):              # no maps in a time series
            w.setEnabled(m != 'timeseries')
        self.max_cloud.setEnabled(m != 'timeseries')        # the time series uses "minimum usable share"

        self._show_table(bool(self._dates))
        self._request_coverage()
        self._period_hint_only()
        self._update()

    def _show_table(self, on):
        for w in (self.dates_table, self.legend, self.only_usable, self.merge_info, self.links, self.show_map,
                  self.coverage_info):
            w.setVisible(on)

    def _show_map_toggled(self, on):
        settings.set('show_coverage', 'true' if on else 'false')
        self._request_coverage()

    def _request_coverage(self):
        on = self.mode() == 'single' and bool(self._dates)
        self.coverageRequested.emit(self.selected_dates() if on else [])

    def set_coverage_html(self, html):
        self.coverage_info.setText(html)
        self.coverage_info.setVisible(bool(html))

    def _clear_dates(self):
        self._dates = []
        self.coverage_info.setText('')
        self.coverageRequested.emit([])
        self.dates_table.clear()
        self._show_table(False)
        self.dates_hint.setText('Click "Find dates", then pick one date.')

    def _find(self):
        self._clear_dates()
        days = (_pydate(self.end.date()) - _pydate(self.start.date())).days + 1
        chunks = max(1, -(-days // CHUNK_DAYS))
        slow = (f' A {days}-day period is measured in {chunks} parts to stay within Earth Engine\'s limits '
                f'(about {chunks * 7} s).' if chunks > 2 else '')
        self.dates_hint.setText('Measuring cover and cloud of every Sentinel-2 date over your area…' + slow)
        self.btn_find.setEnabled(False)
        self.findDatesRequested.emit(self.config())

    def set_dates(self, rows, error=None):
        """Called with the result of Find dates (GUI thread)."""
        self.btn_find.setEnabled(self.mode() == 'single')
        self._dates = rows if not error else []
        if error:
            self.dates_table.clear()
            self._show_table(False)
            self.dates_hint.setText(error)
            return
        self._fill_table()

    @staticmethod
    def _good(r, limit):
        return r['cloud_pct'] <= limit and r['data_pct'] >= FULL_COVER

    def _fill_table(self, keep=None):
        keep = keep if keep is not None else self.selected_dates()
        rows = self._dates
        t = self.dates_table
        t.blockSignals(True)
        t.setSortingEnabled(False)
        t.clear()
        if not rows:
            t.blockSignals(False)
            self._show_table(False)
            if self.mode() == 'single' and self.dates_hint.text().startswith('Measuring'):
                self.dates_hint.setText('No Sentinel-2 acquisitions over the area in this period.')
            self._update()
            return
        limit = self.max_cloud.value()
        under = [r for r in rows if r['cloud_pct'] <= limit and r['data_pct'] > 0]
        shown = under if self.only_usable.isChecked() else rows
        full = [r for r in rows if r['data_pct'] >= FULL_COVER]
        part = [r for r in rows if 0 < r['data_pct'] < FULL_COVER]
        if not full:
            cover = ('<br><b style="color:#8A4B00">No single date covers your whole area</b> (it lies across '
                     'the edge of the satellite passes): tick 2 or 3 dates to merge them.')
        elif part:
            cover = (f'<br>{len(full)} dates cover the whole area; {len(part)} cover only part of it (orange '
                     '"Covers"): for those, tick a second date to fill the gap.')
        else:
            cover = '<br>Every date covers your whole area: one date is enough.'
        self.dates_hint.setText(f'{len(rows)} dates; {len(under)} with at most {limit} % cloud over the area. '
                                f'{cover}<br>Tick a date:')
        muted, green, orange, red = (QColor(style.MUTED), QColor(style.GREEN), QColor(style.ORANGE_TEXT),
                                     QColor(style.RED))
        bold = QFont()
        bold.setBold(True)
        best = None
        for r in shown:
            over = r['cloud_pct'] > limit
            star = '★ ' if self._good(r, limit) else '    '
            it = _DateRow([f"{star}{r['date']}", r.get('short_id', ''), f"{r['data_pct']:.0f} %",
                           f"{r['cloud_pct']:.0f} %", f"{r['clear_pct']:.0f} %"])
            for col, val in enumerate((r['date'], r.get('short_id', ''), r['data_pct'], r['cloud_pct'],
                                       r['clear_pct'])):
                it.setData(col, SORT_ROLE, val)
                if col > 1:
                    it.setTextAlignment(col, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it.setData(0, Qt.ItemDataRole.UserRole, r['date'])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if r['date'] in keep else Qt.CheckState.Unchecked)
            tile = f"; whole-tile cloud {r['tile_cloud']:.0f} %" if r.get('tile_cloud') is not None else ''
            ids = '\n'.join(r.get('ids') or [])
            tip = (f"{r['date']}: {r['n_tiles']} Sentinel-2 tile(s)\n{ids}\nCovers {r['data_pct']:.0f} % of the area; "
                   f"cloud {r['cloud_pct']:.0f} % of the covered part{tile}; usable {r['clear_pct']:.0f} %.")
            it.setFont(1, self._mono)
            for col in range(len(COLS)):
                it.setToolTip(col, tip)
            if over:
                for col in range(len(COLS)):
                    it.setForeground(col, muted)
            else:
                it.setForeground(3, green)
                if r['data_pct'] < FULL_COVER:
                    it.setForeground(2, orange)
            if r['cloud_pct'] > 50:
                it.setForeground(3, red)
            if self._good(r, limit):
                it.setFont(0, bold)
            t.addTopLevelItem(it)
            score = (not over, r['clear_pct'], -r['cloud_pct'])
            if best is None or score > best[0]:
                best = (score, it)
        t.setSortingEnabled(True)
        self._show_table(True)
        self._fit_rows()
        if not shown:
            self.dates_hint.setText(f'No date has {limit} % cloud or less. Untick "Show only…" or raise the limit.')
        if not self.selected_dates() and best is not None:     # nothing kept: tick the best date
            best[1].setCheckState(0, Qt.CheckState.Checked)
        t.blockSignals(False)
        first = next((t.topLevelItem(i) for i in range(t.topLevelItemCount())
                      if t.topLevelItem(i).checkState(0) == Qt.CheckState.Checked), None)
        if first is not None:
            t.scrollToItem(first)
        self._ticked()

    def _row_clicked(self, item, col):
        """A click anywhere on the row (not only on the box) ticks or unticks it."""
        if col != 0:
            on = item.checkState(0) == Qt.CheckState.Checked
            item.setCheckState(0, Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)

    def _untick_all(self):
        t = self.dates_table
        t.blockSignals(True)
        for i in range(t.topLevelItemCount()):
            t.topLevelItem(i).setCheckState(0, Qt.CheckState.Unchecked)
        t.blockSignals(False)
        self._ticked()

    def _ticked(self, item=None, col=0):
        if item is not None and col != 0:
            return
        if item is not None and item.checkState(0) == Qt.CheckState.Checked and \
                len(self._ticked_items()) > MAX_MERGE:
            self.dates_table.blockSignals(True)
            item.setCheckState(0, Qt.CheckState.Unchecked)
            self.dates_table.blockSignals(False)
            self.merge_info.setText(f'<span style="color:{style.ORANGE_TEXT}">At most {MAX_MERGE} dates can be '
                                    'merged. Untick one first.</span>')
            return
        self._merge_text()
        self._request_coverage()
        self._update()

    def _ticked_items(self):
        t = self.dates_table
        return [t.topLevelItem(i) for i in range(t.topLevelItemCount())
                if t.topLevelItem(i).checkState(0) == Qt.CheckState.Checked]

    def _merge_text(self):
        rows = self.selected_rows()
        if not rows:
            self.merge_info.setText('')
            return
        if len(rows) == 1:
            r = rows[0]
            if self.show_map.isChecked():
                self.merge_info.setText('')
            elif r['data_pct'] < FULL_COVER:
                self.merge_info.setText(f'<span style="color:{style.ORANGE_TEXT}">{r["date"]} covers '
                                        f'{r["data_pct"]:.0f} % of the area. Tick another date to fill the gap '
                                        '(optional).</span>')
            else:
                self.merge_info.setText(f'Selected: <b>{r["date"]}</b> (cloud {r["cloud_pct"]:.0f} %).')
            return
        d = [dt.date.fromisoformat(r['date']) for r in rows]
        span = (max(d) - min(d)).days
        parts = ' + '.join(f'<b>{r["date"]}</b> ({r["clear_pct"]:.0f} % usable)' for r in rows)
        warn = (f'<span style="color:{style.ORANGE_TEXT}">The dates are {span} days apart: water and crops '
                'may have changed between them.</span>' if span > 15 else '')
        if self.show_map.isChecked():
            self.merge_info.setText('The first date is used first; the others only fill its gaps and clouds. '
                                    + warn)
        else:
            self.merge_info.setText(f'Merge: {parts}. The first date is used first; the others only fill its '
                                    f'gaps and clouds. {warn}')

    def _fit_rows(self):
        """Table height = up to VISIBLE_ROWS dates (a 1-year period has ~70–140 dates: it scrolls)."""
        t = self.dates_table
        n = min(max(t.topLevelItemCount(), 3), VISIBLE_ROWS)
        row = t.sizeHintForRow(0) if t.topLevelItemCount() else 22
        t.setFixedHeight(t.header().sizeHint().height() + n * row + 2 * t.frameWidth() + 2)

    def _update(self):
        settings.set('last_start', _pydate(self.start.date()).isoformat())
        settings.set('last_end', _pydate(self.end.date()).isoformat())
        settings.set('mode', self.mode())
        settings.set('stat', self.stat.currentData())
        settings.set('pixel', self.pixel.currentData())
        settings.set('precision', self.precision.currentData())
        settings.set('cloud_thr', round(self.cloud.value(), 2))
        settings.set('max_cloud', self.max_cloud.value())
        settings.set('scl_on', 'true' if self.scl_on.isChecked() else 'false')
        settings.set('scl_classes', ','.join(str(c) for c, cb in self.scl_boxes.items() if cb.isChecked()))
        settings.set('only_usable', 'true' if self.only_usable.isChecked() else 'false')
        settings.set('count_band', 'true' if self.count_band.isChecked() else 'false')
        settings.set('season_months', ','.join(map(str, self.season_months())))
        settings.set('season_per_year', 'true' if self.per_year.isChecked() else 'false')
        settings.set('season_skip_partial', 'true' if self.skip_partial.isChecked() else 'false')
        settings.set('ts_step', 'month' if self.ts_month.isChecked() else 'date')
        settings.set('ts_min_clear', self.min_clear.value())
        self._season_preview()
        self.period_note.setText(f'Days with more than {self.max_cloud.value()} % cloud over the area are skipped '
                                 '(Advanced settings).')
        err = self.validate()
        self.status.setText(err or '')
        self.btn_next.setEnabled(err is None)
        self.changed.emit()

    # ---- result ----------------------------------------------------------------------------------------------
    def selected_rows(self):
        """Ticked dates, best first (most usable area, then least cloud): the merge priority."""
        ticked = {it.data(0, Qt.ItemDataRole.UserRole) for it in self._ticked_items()}
        rows = [r for r in self._dates if r['date'] in ticked]
        return sorted(rows, key=lambda r: (-r['clear_pct'], r['cloud_pct'], r['date']))

    def selected_dates(self):
        return [r['date'] for r in self.selected_rows()]

    def selected_date(self):
        d = self.selected_dates()
        return d[0] if d else None

    def selected_row(self):
        r = self.selected_rows()
        return r[0] if r else None

    def validate(self):
        d0, d1 = _pydate(self.start.date()), _pydate(self.end.date())
        if d1 < d0:
            return 'The end date must be after the start date.'
        if self.mode() == 'single' and not self.selected_date():
            return 'Single acquisition: click "Find dates" and tick a date.'
        if self.mode() == 'seasonal':
            if not self.season_months():
                return 'Seasonal composite: tick at least one month.'
            if not self._season_windows()[1]:
                return 'Seasonal composite: no complete season inside the period.'
        return None

    def config(self):
        m = self.mode()
        return {
            'mode': m,
            'start': _pydate(self.start.date()).isoformat(),
            'end': _pydate(self.end.date()).isoformat(),
            'stat': self.stat.currentData() if m in ('period', 'seasonal') else None,
            'months': self.season_months() if m == 'seasonal' else None,
            'per_year': self.per_year.isChecked() if m == 'seasonal' else None,
            'skip_partial': self.skip_partial.isChecked() if m == 'seasonal' else None,
            'date': self.selected_date() if m == 'single' else None,
            'dates': self.selected_dates() if m == 'single' else None,
            'cloud_thr': round(self.cloud.value(), 2),
            'scl': self.scl_classes(),
            'max_cloud': self.max_cloud.value(),
            'pixel': self.pixel.currentData(),
            'precision': self.precision.currentData(),
            'count_band': self.count_band.isChecked() and m in ('period', 'seasonal'),
            'ts_step': ('month' if self.ts_month.isChecked() else 'date') if m == 'timeseries' else None,
            'min_clear': self.min_clear.value() if m == 'timeseries' else None,
        }

    def summary(self):
        c = self.config()
        if c['mode'] == 'single':
            rows = self.selected_rows()
            if len(rows) > 1:
                what = 'merged acquisitions ' + ' + '.join(r['date'] for r in rows)
            elif rows:
                r = rows[0]
                what = (f"single acquisition {r['date']} (cloud {r['cloud_pct']:.0f} %, "
                        f"covers {r['data_pct']:.0f} %)")
            else:
                what = 'single acquisition (no date yet)'
        elif c['mode'] == 'seasonal':
            _ws, used = self._season_windows()
            yrs = [w['year'] for w in used]
            span = (str(yrs[0]) if len(yrs) == 1 else f'{yrs[0]}–{yrs[-1]}') if yrs else '–'
            how = f'{len(yrs)} map(s) per index, {span}' if c['per_year'] else f'pooled {span}'
            what = (f"{composite.STATISTICS[c['stat']].lower()} seasonal composite {ss.label(c['months'])} "
                    f"({ss.long_label(c['months'])}), {how}, days ≤ {c['max_cloud']} % cloud")
        elif c['mode'] == 'timeseries':
            step = 'monthly medians' if c['ts_step'] == 'month' else 'every usable date'
            what = (f"time series {c['start']} to {c['end']}, {step}, dates with ≥ {c['min_clear']} % of the "
                    'area usable')
        else:
            what = (f"{composite.STATISTICS[c['stat']].lower()} composite {c['start']} to {c['end']}, "
                    f"days ≤ {c['max_cloud']} % cloud")
        px = 'native pixel' if c['pixel'] == 'native' else f"{c['pixel']} m"
        scl = f" + SCL {','.join(map(str, c['scl']))}" if c['scl'] else ''
        if c['mode'] == 'timeseries':
            return f"{what} · mask CS+ ≥ {c['cloud_thr']:.2f}{scl} · Excel + CSV table and chart"
        return (f"{what} · mask CS+ ≥ {c['cloud_thr']:.2f}{scl} · {px} · "
                f"{indices.PRECISIONS[c['precision']]['label']}")
