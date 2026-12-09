"""Interactive time-series chart (matplotlib inside Qt).

Hover = values of the nearest date; drag = pan; double click = reset; wheel = zoom on time (in the dock only with
Ctrl, so the plain wheel keeps scrolling the panel). One y axis: all indices share index units.
Series colours: brand blue and orange first, then a colour-blind-checked order (validated with the dataviz
palette validator: CVD separation and normal-vision floor pass). A colour belongs to an index for the whole run.
"""

import datetime as dt
import os

import matplotlib.dates as mdates
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from . import style

SERIES = ('#1565C0', '#F7941D', '#00B894', '#F2A600', '#EE7FAC', '#008A17', '#6A4CE2', '#EC4647')
ALL = '__all__'
FONT = 'Segoe UI'


def _date(s):
    return dt.date.fromisoformat(s)


def _fmt(v, nd=3):
    return '–' if v is None else f'{v:.{nd}f}'


class _Canvas(FigureCanvasQTAgg):
    """In the dock, the wheel scrolls the panel unless Ctrl is held."""

    def __init__(self, fig, wheel_needs_ctrl):
        super().__init__(fig)
        self.wheel_needs_ctrl = wheel_needs_ctrl

    def wheelEvent(self, event):
        if self.wheel_needs_ctrl and not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            event.ignore()                     # let the scroll area have it
            return
        super().wheelEvent(event)


class TimeSeriesChart(QWidget):
    dateClicked = pyqtSignal(str)          # a click (not a drag) near a point: show that date on the map

    def __init__(self, parent=None, large=False):
        super().__init__(parent)
        self.large = large
        self.rows, self.keys, self.title, self.png_name, self.folder = [], [], '', 'timeseries.png', None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        row = QHBoxLayout()
        row.addWidget(QLabel('Show'))
        self.pick = QComboBox()
        self.pick.setToolTip('Which index to draw. One index alone also shows the spread over the area.')
        row.addWidget(self.pick, 1)
        self.band = QCheckBox('p10–p90 spread')
        self.band.setObjectName('small')
        self.band.setChecked(True)
        self.band.setToolTip('Shaded: 80 % of the area\'s pixels lie between the 10th and the 90th percentile.')
        row.addWidget(self.band)
        lay.addLayout(row)

        self.fig = Figure(figsize=(5, 3.4 if large else 2.6), dpi=100, facecolor=style.WHITE)
        if hasattr(self.fig, 'set_layout_engine'):         # matplotlib 3.6+
            self.fig.set_layout_engine('constrained')
        else:                                              # matplotlib 3.5 (QGIS 3.34 on Windows)
            self.fig.set_constrained_layout(True)
        self.canvas = _Canvas(self.fig, wheel_needs_ctrl=not large)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.canvas.setMinimumHeight(420 if large else 250)
        self.canvas.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        lay.addWidget(self.canvas, 1)
        self.ax = self.fig.add_subplot(111)

        tip = QLabel(('Wheel' if large else 'Ctrl + wheel') + ' = zoom in time · drag = pan · double-click = '
                     'reset · point at a date for its values')
        tip.setObjectName('hint')
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.pick.currentIndexChanged.connect(lambda _i: self.draw())
        self.band.toggled.connect(lambda _b: self.draw())
        self.canvas.mpl_connect('motion_notify_event', self._hover)
        self.canvas.mpl_connect('scroll_event', self._wheel)
        self.canvas.mpl_connect('button_press_event', self._press)
        self.canvas.mpl_connect('button_release_event', self._release)
        self.canvas.mpl_connect('figure_leave_event', lambda _e: self._hide_tip())
        self.canvas.mpl_connect('resize_event', self._fit_legend)
        self._n_legend, self._ybase = 0, None
        self._drag = None
        self._points = []          # (x_num, y, row, key) of the drawn points, for hover
        self._full_xlim = None
        self._cursor_date = None   # the date shown on the map (animation)
        self._tip = self._cursor = None

    # ---- data ------------------------------------------------------------------------------------------------
    def set_data(self, rows, keys, title='', png_name='timeseries.png', folder=None, show=None):
        self.rows, self.keys, self.title, self.png_name, self.folder = list(rows), list(keys), title, png_name, folder
        self.colors = {k: SERIES[i % len(SERIES)] for i, k in enumerate(self.keys)}
        self.pick.blockSignals(True)
        self.pick.clear()
        if 1 < len(self.keys) <= len(SERIES):
            self.pick.addItem('All indices', ALL)
        for k in self.keys:
            self.pick.addItem(k, k)
        if show is not None:
            i = self.pick.findData(show)
            if i >= 0:
                self.pick.setCurrentIndex(i)
        self.pick.blockSignals(False)
        self.pick.setVisible(len(self.keys) > 1)
        self.draw()

    def shown(self):
        return self.pick.currentData() or (self.keys[0] if self.keys else None)

    def _visible_keys(self):
        s = self.shown()
        return list(self.keys) if s == ALL else ([s] if s else [])

    # ---- drawing ---------------------------------------------------------------------------------------------
    def draw(self, keep_xlim=False):
        ax = self.ax
        xlim = ax.get_xlim() if keep_xlim else None
        ax.clear()
        self._n_legend, self._ybase = 0, None
        self._points = []
        self._cursor = self._tip = None
        vis = self._visible_keys()
        single = len(vis) == 1
        self.band.setVisible(single)               # the spread is drawn for one index alone
        for sp in ('top', 'right'):
            ax.spines[sp].set_visible(False)
        for sp in ('left', 'bottom'):
            ax.spines[sp].set_color(style.LINE)
        ax.tick_params(colors=style.MUTED, labelsize=8, length=3)
        ax.grid(axis='y', color=style.LINE, linewidth=0.8)
        ax.set_axisbelow(True)

        xs_all = []
        for k in vis:
            pts = [r for r in self.rows if r['index'] == k and r['used'] and r.get('mean') is not None]
            if not pts:
                continue
            x = [_date(r['date']) for r in pts]
            y = [r['mean'] for r in pts]
            xs_all += x
            c = self.colors[k]
            if single and self.band.isChecked():
                lo = [r['p10'] if r['p10'] is not None else r['mean'] for r in pts]
                hi = [r['p90'] if r['p90'] is not None else r['mean'] for r in pts]
                ax.fill_between(x, lo, hi, color=c, alpha=0.16, linewidth=0, label='p10–p90 of the area')
            ax.plot(x, y, color=c, linewidth=1.8, marker='o', markersize=4.6, markeredgecolor=style.WHITE,
                    markeredgewidth=0.9, label=k + (' (area mean)' if single else ''), zorder=3)
            for r, xi in zip(pts, x):
                self._points.append((mdates.date2num(xi), r['mean'], r, k))
            if self.large and len(vis) <= 4:             # direct label at the end of each line
                ax.annotate(k, (x[-1], y[-1]), xytext=(5, 0), textcoords='offset points', va='center',
                            fontsize=8, color=style.INK, fontfamily=FONT)
        skipped = sorted({r['date'] for r in self.rows if not r['used']})
        if skipped:
            sx = [_date(d) for d in skipped]
            xs_all += sx
            ax.plot(sx, [0.03] * len(sx), linestyle='none', marker='|', markersize=7, color=style.MUTED, alpha=0.7,
                    transform=ax.get_xaxis_transform(), label='date skipped (too little usable)', zorder=2)
        if not xs_all:
            ax.text(0.5, 0.5, 'No values to draw', ha='center', va='center', color=style.MUTED,
                    transform=ax.transAxes)
            self.canvas.draw_idle()
            return
        monthly = any(r.get('step') == 'month' for r in self.rows)
        if monthly:                                       # one point per month, drawn mid-month: label the months
            n_months = len({r['date'][:7] for r in self.rows})
            step = max(1, -(-n_months // (8 if self.large else 5)))
            ax.xaxis.set_major_locator(mdates.MonthLocator(bymonthday=15, interval=step))
            ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %Y'))
        else:
            loc = mdates.AutoDateLocator(minticks=3, maxticks=7 if self.large else 5)
            ax.xaxis.set_major_locator(loc)
            year_only = ['', '%Y', '%Y', '%Y', '%Y', '%Y']        # the offset label: never a misleading month
            ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc, offset_formats=year_only))
        ax.set_ylabel((f'{vis[0]}, area mean' if single else 'Index value, area mean'), fontsize=8,
                      color=style.MUTED)
        n_series = len(vis) + (1 if single and self.band.isChecked() else 0) + (1 if skipped else 0)
        self._n_legend = n_series if (len(vis) > 1 or n_series > 1) else 0
        if self.title and self.large:
            ax.set_title(self.title, fontsize=10, color=style.INK, loc='left', fontfamily=FONT, pad=8)
        pad = dt.timedelta(days=4)
        self._full_xlim = (mdates.date2num(min(xs_all) - pad), mdates.date2num(max(xs_all) + pad))
        ax.set_xlim(xlim if xlim else self._full_xlim)
        self._ybase = ax.get_ylim()
        self._fit_legend()
        self._vline = ax.axvline(self._full_xlim[0], color=style.MUTED, linewidth=0.8, linestyle='--', visible=False)
        self._cursor = ax.axvline(self._full_xlim[0], color=style.INK, linewidth=1.3, alpha=0.55, visible=False,
                                  zorder=4)
        if self._cursor_date:
            self._place_cursor()
        self._tip = ax.annotate('', (0, 0), xytext=(10, 10), textcoords='offset points', fontsize=8, color=style.INK,
                                bbox={'boxstyle': 'round,pad=0.4', 'fc': style.NOTE, 'ec': style.LINE}, zorder=10,
                                visible=False, multialignment='left')
        self.canvas.draw_idle()

    def _fit_legend(self, _event=None):
        """Legend in as few rows as fit the plot's width (a narrow dock wraps it). It is kept out of the layout
        engine: a legend wider than the free space would otherwise collapse the plot to nothing."""
        ax = self.ax
        n = getattr(self, '_n_legend', 0)
        if not n or not getattr(self, '_ybase', None):
            return
        renderer = self.canvas.get_renderer()
        avail = ax.get_window_extent(renderer).width
        if avail < 50:                                     # first draw / collapsed: estimate from the figure
            avail = self.fig.bbox.width * 0.82
        ncol = min(4, n)
        while True:
            leg = ax.legend(loc='upper left', fontsize=7.5, frameon=False, ncol=ncol, handlelength=1.4,
                            columnspacing=1.0, borderaxespad=0)
            leg.set_in_layout(False)
            if ncol == 1 or leg.get_window_extent(renderer).width <= avail:
                break
            ncol -= 1
        rows = -(-n // ncol)
        ymin, ymax = self._ybase                           # headroom for the legend rows
        ax.set_ylim(ymin, ymax + (0.18 + 0.14 * (rows - 1)) * (ymax - ymin))
        if _event is not None:
            self.canvas.draw_idle()

    # ---- interaction -----------------------------------------------------------------------------------------
    def _hide_tip(self):
        if getattr(self, '_tip', None) is not None and self._tip.get_visible():
            self._tip.set_visible(False)
            self._vline.set_visible(False)
            self.canvas.draw_idle()

    def _hover(self, ev):
        if self._tip is None:
            return
        if self._drag is not None and ev.x is not None:
            x0, lim = self._drag
            dx = (ev.x - x0) / max(1.0, self.ax.bbox.width) * (lim[1] - lim[0])
            self.ax.set_xlim(lim[0] - dx, lim[1] - dx)
            self.canvas.draw_idle()
            return
        if ev.inaxes is not self.ax or not self._points:
            self._hide_tip()
            return
        to_px = self.ax.transData.transform
        best, bd = None, 18.0 ** 2                        # hit radius 18 px (bigger than the marker)
        for p in self._points:
            px, py = to_px((p[0], p[1]))
            d = (px - ev.x) ** 2 + (py - ev.y) ** 2 * 0.25   # x matters more: dates
            if d < bd:
                best, bd = p, d
        if best is None:
            self._hide_tip()
            return
        xn, y, r, k = best
        lines = [f"{r['date']}" + (f" (median of {r['n_days']} dates)" if r.get('n_days', 1) > 1 else ''),
                 f"{k} mean {_fmt(r['mean'])}  ·  median {_fmt(r.get('median'))}",
                 f"p10 … p90  {_fmt(r.get('p10'))} … {_fmt(r.get('p90'))}",
                 f"usable {r['clear_pct']:.0f} % of the area" if r.get('clear_pct') is not None else '']
        self._tip.set_text('\n'.join(x for x in lines if x))
        self._tip.xy = (xn, y)
        left = to_px((xn, y))[0] > self.ax.bbox.x0 + self.ax.bbox.width * 0.55
        self._tip.set_position((-10, 10) if left else (10, 10))
        self._tip.set_horizontalalignment('right' if left else 'left')
        self._tip.set_visible(True)
        self._vline.set_xdata([xn, xn])
        self._vline.set_visible(True)
        self.canvas.draw_idle()

    def _wheel(self, ev):
        if ev.inaxes is not self.ax or ev.xdata is None:
            return
        f = 1 / 1.25 if ev.button == 'up' else 1.25
        a, b = self.ax.get_xlim()
        x = ev.xdata
        self.ax.set_xlim(x - (x - a) * f, x + (b - x) * f)
        self.canvas.draw_idle()

    def _press(self, ev):
        if ev.dblclick:
            if self._full_xlim:
                self.ax.set_xlim(self._full_xlim)
                self.canvas.draw_idle()
            return
        if ev.button == 1 and ev.inaxes is self.ax:
            self._drag = (ev.x, self.ax.get_xlim())

    def _release(self, ev):
        drag, self._drag = self._drag, None
        if drag is None or ev.x is None or abs(ev.x - drag[0]) > 4 or not self._points:
            return                                            # a drag (pan), not a click
        to_px = self.ax.transData.transform
        best = min(self._points, key=lambda p: abs(to_px((p[0], p[1]))[0] - ev.x))
        if abs(to_px((best[0], best[1]))[0] - ev.x) <= 24:
            self.dateClicked.emit(best[2]['date'])

    def set_cursor(self, date):
        """Mark the date shown on the map (None = no mark)."""
        self._cursor_date = date
        if getattr(self, '_cursor', None) is not None:
            self._place_cursor()
            self.canvas.draw_idle()

    def _place_cursor(self):
        if self._cursor_date:
            x = mdates.date2num(_date(self._cursor_date))
            self._cursor.set_xdata([x, x])
            self._cursor.set_visible(True)
        else:
            self._cursor.set_visible(False)

    # ---- output ----------------------------------------------------------------------------------------------
    def save_png(self, path=None):
        if path is None:
            start = os.path.join(self.folder or os.path.expanduser('~'), self.png_name)
            path, _f = QFileDialog.getSaveFileName(self, 'Save the chart as PNG', start, 'PNG image (*.png)')
            if not path:
                return None
        self._hide_tip()
        self.fig.savefig(path, dpi=200, facecolor=style.WHITE)
        return path


class ChartDialog(QDialog):
    """The same chart, large (title, end labels, plain-wheel zoom)."""

    def __init__(self, parent, rows, keys, title, png_name, folder, show=None):
        super().__init__(parent)
        self.setWindowTitle('S2 Link · time series')
        self.resize(900, 560)
        lay = QVBoxLayout(self)
        self.chart = TimeSeriesChart(self, large=True)
        lay.addWidget(self.chart, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        save = QPushButton('Save PNG…')
        save.setObjectName('secondary')
        close = QPushButton('Close')
        close.setObjectName('secondary')
        row.addWidget(save)
        row.addWidget(close)
        lay.addLayout(row)
        save.clicked.connect(lambda: self.chart.save_png())
        close.clicked.connect(self.accept)
        self.setObjectName('page')
        self.setStyleSheet(style.stylesheet())
        self.chart.set_data(rows, keys, title, png_name, folder, show)
