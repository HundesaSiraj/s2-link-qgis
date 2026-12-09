"""Draw an area on the map: left click = vertex, right or double click = finish, Backspace = undo, Esc = cancel."""

from qgis.core import QgsPointXY, QgsWkbTypes
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor

from . import style


def _polygon_band(canvas):
    try:
        band = QgsRubberBand(canvas, QgsWkbTypes.GeometryType.PolygonGeometry)
    except (AttributeError, TypeError):
        from qgis.core import Qgis
        band = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
    band.setStrokeColor(QColor(style.ORANGE))
    fill = QColor(style.ORANGE)
    fill.setAlpha(45)
    band.setFillColor(fill)
    band.setWidth(2)
    return band


class DrawAreaTool(QgsMapTool):
    finished = pyqtSignal(list)       # list of QgsPointXY in the canvas CRS
    cancelled = pyqtSignal()

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.points = []
        self.band = _polygon_band(canvas)
        self._done = False
        self.setCursor(Qt.CursorShape.CrossCursor)

    # ---- rubber band -----------------------------------------------------------------------------------------
    def _redraw(self, hover=None):
        self.band.reset(self._polygon_type())
        pts = list(self.points) + ([hover] if hover is not None else [])
        for i, p in enumerate(pts):
            self.band.addPoint(p, i == len(pts) - 1)

    @staticmethod
    def _polygon_type():
        try:
            return QgsWkbTypes.GeometryType.PolygonGeometry
        except AttributeError:
            from qgis.core import Qgis
            return Qgis.GeometryType.Polygon

    # ---- events ----------------------------------------------------------------------------------------------
    def canvasMoveEvent(self, e):  # noqa: N802
        if self.points:
            self._redraw(self.toMapCoordinates(e.pos()))

    def canvasReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            p = QgsPointXY(self.toMapCoordinates(e.pos()))
            if not self.points or p != self.points[-1]:
                self.points.append(p)
            self._redraw()
        elif e.button() == Qt.MouseButton.RightButton:
            self._finish()

    def canvasDoubleClickEvent(self, e):  # noqa: N802
        self._finish()

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key.Key_Backspace and self.points:
            self.points.pop()
            self._redraw()
            e.accept()
        elif e.key() == Qt.Key.Key_Escape:
            self.points = []
            self.band.reset(self._polygon_type())
            self._done = True
            self.cancelled.emit()
            e.accept()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish()
            e.accept()

    def _finish(self):
        if len(self.points) < 3:
            return                      # keep drawing; the hint says at least 3 points
        self._done = True
        self._redraw()
        self.finished.emit(list(self.points))

    def deactivate(self):
        if not self._done:
            self.band.reset(self._polygon_type())
            self.cancelled.emit()
        super().deactivate()

    def clear(self):
        self.band.reset(self._polygon_type())

    def remove(self):
        self.canvas.scene().removeItem(self.band)
