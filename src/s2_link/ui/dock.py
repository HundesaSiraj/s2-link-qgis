"""The plugin dock: header, step bar (1 Area · 2 Indices · 3 Mode · 4 Run & results), pages, footer."""

from qgis.PyQt.QtCore import Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QDockWidget, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from . import style
from .connect_panel import ConnectPanel
from .controller import Controller
from .page_area import AreaPage
from .page_indices import IndicesPage
from .page_mode import ModePage
from .page_run import RunPage

STEPS = ('1 Area', '2 Indices', '3 Mode', '4 Run & results')


class PageStack(QWidget):
    """Like QStackedWidget, but hidden pages take NO space: QStackedLayout's heightForWidth counts every page
    (word-wrapped labels), so a short step would still scroll as far as the longest one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._pages = []
        self._current = -1

    def addWidget(self, w):  # noqa: N802 (Qt-style name)
        self._pages.append(w)
        self._lay.addWidget(w)
        w.setVisible(len(self._pages) - 1 == self._current)

    def count(self):
        return len(self._pages)

    def widget(self, i):
        return self._pages[i]

    def currentIndex(self):  # noqa: N802
        return self._current

    def setCurrentIndex(self, idx):  # noqa: N802
        self._current = idx
        for i, w in enumerate(self._pages):
            w.setVisible(i == idx)


class Dock(QDockWidget):
    """The plugin's dock widget. No Earth Engine calls here."""

    aboutRequested = pyqtSignal()

    def __init__(self, iface, version, parent=None):
        super().__init__(style.BRAND_NAME, parent)
        self.iface = iface
        self.area = None            # result of step 1: {'area', 'gpkg', 'folder', 'opened_existing'}
        self.setObjectName('S2LinkDock')
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)

        # ONE scroll area for the whole panel (header, connection, steps, page, footer): QGIS docks get squeezed
        # by other panels (Processing Toolbox, Layer Styling…), and the user must always reach the last button.
        self.scroll = QScrollArea()
        self.scroll.setObjectName('dockScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # up/down only
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setStyleSheet(style.stylesheet())
        root = QWidget()
        root.setObjectName('s2root')
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_header())
        self.connect_panel = ConnectPanel()
        self.connect_panel.stateChanged.connect(self._ee_state)
        outer.addWidget(self.connect_panel)
        outer.addWidget(self._build_step_bar())

        self.pages = PageStack()
        self.page_area = AreaPage(iface, version)
        self.page_area.areaReady.connect(self._area_ready)
        self.page_area.nextRequested.connect(lambda: self.go_to_step(1))
        self.pages.addWidget(self.page_area)
        self.page_indices = IndicesPage()
        self.page_mode = ModePage()
        self.page_run = RunPage()
        for pg in (self.page_indices, self.page_mode, self.page_run):
            self.pages.addWidget(pg)
        self.controller = Controller(self, iface, version)
        c = self.controller
        self.page_indices.nextRequested.connect(lambda: self.go_to_step(2))
        self.page_indices.changed.connect(lambda _k: c.refresh_summary())
        self.page_mode.nextRequested.connect(lambda: self.go_to_step(3))
        self.page_mode.changed.connect(c.refresh_summary)
        self.page_mode.findDatesRequested.connect(c.find_dates)
        self.page_mode.coverageRequested.connect(c.coverage)
        self.page_mode.zoomRequested.connect(c.zoom)
        self.page_run.runRequested.connect(c.run)
        self.page_run.cancelRequested.connect(c.cancel)
        self.page_run.zoomRequested.connect(c.zoom)
        self.visibilityChanged.connect(                    # closing the panel stops a playing animation
            lambda vis: vis or self.page_run.animator is None or self.page_run.animator.pause())
        self.page_run.layerToggled.connect(c.toggle_layer)
        outer.addWidget(self.pages)
        outer.addStretch(1)

        outer.addWidget(self._build_footer(version))
        self.scroll.setWidget(root)
        self.setWidget(self.scroll)
        self.setMinimumWidth(340)
        self.setMinimumHeight(80)          # may be squeezed small: the scroll bar takes over
        self.go_to_step(0)
        self._ee_state('off', 'Not connected')

    # ---- building blocks -------------------------------------------------------------------------------------
    def _build_header(self):
        header = QFrame()
        header.setObjectName('header')
        lay = QHBoxLayout(header)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(8)

        texts = QVBoxLayout()
        texts.setSpacing(0)
        title = QLabel(style.BRAND_NAME)
        title.setObjectName('brandTitle')
        subtitle = QLabel(style.BRAND_SUBTITLE)
        subtitle.setObjectName('brandSubtitle')
        subtitle.setWordWrap(True)
        texts.addWidget(title)
        texts.addWidget(subtitle)
        lay.addLayout(texts, 1)

        self.ee_badge = QToolButton()
        self.ee_badge.setObjectName('eeBadge')
        self.ee_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ee_badge.clicked.connect(lambda: self.connect_panel.toggle())
        self.btn_about = QToolButton()
        self.btn_about.setObjectName('headerButton')
        self.btn_about.setText('?')
        self.btn_about.setToolTip('About and limitations')
        self.btn_about.clicked.connect(self.aboutRequested)
        lay.addWidget(self.ee_badge, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.btn_about, 0, Qt.AlignmentFlag.AlignTop)
        return header

    def _build_step_bar(self):
        bar = QFrame()
        bar.setObjectName('stepBar')
        self.step_bar = bar
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(2)
        self.step_buttons = []
        for i, label in enumerate(STEPS):
            b = QPushButton(label.replace('&', '&&'))   # '&' would become a shortcut underline
            b.setObjectName('step')
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _checked=False, idx=i: self.go_to_step(idx))
            lay.addWidget(b)
            self.step_buttons.append(b)
        return bar

    def _build_footer(self, version):
        footer = QFrame()
        footer.setObjectName('footer')
        lay = QHBoxLayout(footer)
        lay.setContentsMargins(12, 6, 12, 6)
        ver = QLabel('v' + version)
        ver.setObjectName('version')
        lay.addStretch(1)
        lay.addWidget(ver)
        return footer

    # ---- behaviour -------------------------------------------------------------------------------------------
    def go_to_step(self, idx):
        if idx == 3:
            self.controller.refresh_summary()
        self.pages.setCurrentIndex(idx)
        if idx == 2:                                  # coverage drawings belong to step 3 only
            self.page_mode._request_coverage()
        else:
            self.controller.leave_mode_page()              # only the current page takes space (PageStack)
        self.scroll.verticalScrollBar().setValue(0)
        for i, b in enumerate(self.step_buttons):
            style.set_state(b, 'active' if i == idx else ('done' if i < idx else ''))

    def _area_ready(self, result):
        self.area = result
        self.controller.area_changed()
        self.controller.refresh_summary()
        # bring the "Area ready" card into view (after the layout has grown)
        QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.page_area.ready_card, 0, 20))

    def cleanup(self):
        self.controller.shutdown()
        self.page_area.cleanup()

    def start(self):
        """Called once the dock is shown: connect by itself if a project ID is saved."""
        self.connect_panel.start()

    def _ee_state(self, state, text):
        """Header badge + lock: the steps open only when Earth Engine is connected."""
        dot = '\u25cf '
        self.ee_badge.setText(dot + text)
        tips = {'ok': f'Connected to Earth Engine ({self.connect_panel.project_id}). Click to change.',
                'busy': 'Connecting to Earth Engine…',
                'bad': 'Not connected: see the message below the header.',
                'off': 'Not connected: enter your Cloud project ID below the header.'}
        self.ee_badge.setToolTip(tips.get(state, text))
        style.set_state(self.ee_badge, state)
        self._set_locked(state != 'ok')
        if hasattr(self, 'controller'):
            self.controller.refresh_summary()

    def _set_locked(self, locked):
        self.step_bar.setEnabled(not locked)
        self.pages.setEnabled(not locked)
        self.pages.setToolTip('Connect your Earth Engine account first (top of the panel).' if locked else '')
