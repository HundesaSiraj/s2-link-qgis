"""Plugin entry: toolbar button + menu entry that open the dock (always docked)."""

import configparser
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon

try:  # Qt6 (QGIS 4)
    from qgis.PyQt.QtGui import QAction
except ImportError:  # Qt5
    from qgis.PyQt.QtWidgets import QAction

from .qgis_io import task
from .ui import style

PLUGIN_DIR = os.path.dirname(__file__)
MENU = '&' + style.BRAND_NAME


def plugin_version():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(os.path.join(PLUGIN_DIR, 'metadata.txt'), encoding='utf-8')
    return cp.get('general', 'version', fallback='?')


class Plugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dock = None

    # ---- QGIS hooks ------------------------------------------------------------------------------------------
    def initGui(self):  # noqa: N802
        icon = QIcon(os.path.join(PLUGIN_DIR, 'icon.svg'))
        self.action = QAction(icon, style.BRAND_NAME, self.iface.mainWindow())
        self.action.setToolTip(style.BRAND_NAME + ': Sentinel-2 indices from Earth Engine')
        self.action.setCheckable(True)
        self.action.triggered.connect(self.toggle_dock)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToRasterMenu(MENU, self.action)

    def unload(self):
        task.cancel_all()
        if self.dock is not None:
            self.dock.cleanup()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
            self._started = False
        if self.action is not None:
            self.iface.removePluginRasterMenu(MENU, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None

    # ---- dock ------------------------------------------------------------------------------------------------
    def toggle_dock(self, checked=True):
        if self.dock is None:
            from .ui.dock import Dock
            self.dock = Dock(self.iface, plugin_version(), self.iface.mainWindow())
            self.dock.aboutRequested.connect(self.show_about)
            self.dock.visibilityChanged.connect(self.action.setChecked)
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        if checked:
            if self.dock.isFloating():
                self.dock.setFloating(False)
            self.dock.show()
            self.dock.raise_()
            if not getattr(self, '_started', False):
                self._started = True
                self.dock.start()          # connect to Earth Engine (background) if a project ID is saved
        else:
            self.dock.hide()

    def show_about(self):
        from .ui.about import AboutDialog
        AboutDialog(self.iface.mainWindow()).exec()
