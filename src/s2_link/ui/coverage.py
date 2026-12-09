"""Shows on the map which part of the area each ticked date covers (single acquisition / merge).

Canvas rubber bands only (no layers, nothing saved in the project). Each date has a colour; the part a date
CONTRIBUTES to the merge is filled (the first date first, the next ones only where the earlier ones are not
clear), its covered part is outlined, and what is still missing is red.
"""

import json

from osgeo import ogr
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject, QgsWkbTypes
from qgis.gui import QgsRubberBand
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

from . import style

DATE_COLOURS = (style.BLUE, style.ORANGE, style.TEAL)
WGS84 = QgsCoordinateReferenceSystem('EPSG:4326')


def geom_from_geojson(g):
    if not g:
        return QgsGeometry()
    return QgsGeometry.fromWkt(ogr.CreateGeometryFromJson(json.dumps(g)).ExportToWkt())


def direction(part, whole):
    """Plain words for where ``part`` lies inside ``whole`` (both in the same projected CRS).

    Tiny pieces (cloud specks) are ignored: the description follows the pieces that make up most of ``part``.
    For long thin areas only the long axis is used (a strip has a west and an east, not a north-west).
    """
    if part.isEmpty():
        return ''
    pieces = sorted(part.asGeometryCollection(), key=lambda g: g.area(), reverse=True)
    total = sum(g.area() for g in pieces) or 1e-9
    main, acc = [], 0.0
    for g in pieces:
        main.append(g)
        acc += g.area()
        if acc >= 0.8 * total:
            break
    if len(main) > 3:
        return 'in several patches'
    core = QgsGeometry.unaryUnion(main)
    bb = whole.boundingBox()
    c = core.centroid().asPoint()
    rx = (c.x() - bb.xMinimum()) / max(bb.width(), 1e-9)
    ry = (c.y() - bb.yMinimum()) / max(bb.height(), 1e-9)
    use_ns = bb.height() >= 0.25 * bb.width()
    use_ew = bb.width() >= 0.25 * bb.height()
    ns = ('north' if ry > 0.62 else ('south' if ry < 0.38 else '')) if use_ns else ''
    ew = ('east' if rx > 0.62 else ('west' if rx < 0.38 else '')) if use_ew else ''
    if ns and ew:
        return f'in the {ns}-{ew}'
    if ns or ew:
        return f'in the {ns or ew}'
    return 'in the middle'


class CoverageView:
    def __init__(self, canvas):
        self.canvas = canvas
        self.bands = []
        self.area = None          # QgsGeometry, EPSG:4326
        self.epsg = None
        self.cache = {}           # (date, mask key) -> {'covered': QgsGeometry 4326, 'clear': QgsGeometry 4326}

    def set_area(self, geom4326, epsg):
        self.clear()
        self.cache = {}
        self.area = QgsGeometry(geom4326) if geom4326 is not None else None
        self.epsg = epsg

    def store(self, key, geojson_pair):
        self.cache[key] = {k: geom_from_geojson(v) for k, v in geojson_pair.items()}

    def has(self, key):
        return key in self.cache

    # ---- drawing ---------------------------------------------------------------------------------------------
    def clear(self):
        for b in self.bands:
            b.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
            self.canvas.scene().removeItem(b)
        self.bands = []
        self.canvas.refresh()

    def _band(self, geom, fill, line, width=2, dashed=False):
        if geom.isEmpty():
            return
        b = QgsRubberBand(self.canvas, QgsWkbTypes.GeometryType.PolygonGeometry)
        b.setToGeometry(geom, WGS84)
        b.setFillColor(fill)
        b.setStrokeColor(line)
        b.setWidth(width)
        if dashed:
            b.setLineStyle(Qt.PenStyle.DashLine)
        self.bands.append(b)

    def show(self, dates, mask_key, draw=True):
        """Draw the ticked dates (merge order) and return (html, together_pct) for the panel."""
        self.clear()
        if self.area is None or not dates:
            return '', None
        tr = QgsCoordinateTransform(WGS84, QgsCoordinateReferenceSystem(f'EPSG:{self.epsg}'), QgsProject.instance())
        area_u = QgsGeometry(self.area)
        area_u.transform(tr)
        total = max(area_u.area(), 1e-9)

        def utm(g):
            g = QgsGeometry(g)
            if not g.isEmpty():
                g.transform(tr)
                g = g.intersection(area_u)
            return g

        used = QgsGeometry()                      # clear part already given by earlier dates (UTM)
        used_4326 = QgsGeometry()
        parts = []
        for i, d in enumerate(dates):
            c = self.cache.get((d, mask_key))
            colour = DATE_COLOURS[i % len(DATE_COLOURS)]
            if c is None:
                parts.append(f'<span style="color:{colour}">■</span> {d}: measuring…')
                continue
            clear_u = utm(c['clear'])
            covered_u = utm(c['covered'])
            gives_u = clear_u if used.isEmpty() else clear_u.difference(used)
            gives_4326 = c['clear'] if used_4326.isEmpty() else c['clear'].difference(used_4326)
            gives_4326 = gives_4326.intersection(self.area) if not gives_4326.isEmpty() else gives_4326
            if draw:
                fill = QColor(colour)
                fill.setAlpha(95)
                self._band(gives_4326, fill, QColor(0, 0, 0, 0), 0)
                self._band(c['covered'].intersection(self.area) if not c['covered'].isEmpty() else c['covered'],
                           QColor(0, 0, 0, 0), QColor(colour), 2, dashed=i > 0)
            cov = 100 * covered_u.area() / total if not covered_u.isEmpty() else 0.0
            gives = 100 * gives_u.area() / total if not gives_u.isEmpty() else 0.0
            if i == 0:
                miss = area_u.difference(covered_u) if not covered_u.isEmpty() else area_u
                where = direction(miss, area_u) if 100 - cov >= 0.5 else ''
                txt = (f'covers {cov:.0f} %, usable {gives:.0f} %'
                       + (f' (no image {where})' if where else ''))
            else:
                where = direction(gives_u, area_u) if gives >= 0.5 else ''
                txt = (f'fills {gives:.0f} %' + (f' {where}' if where else '')
                       if gives >= 0.5 else 'adds nothing new (its clear part is already covered)')
            parts.append(f'<span style="color:{colour}; font-size:14pt">■</span> <b>{d}</b> {txt}')
            used = clear_u if used.isEmpty() else used.combine(clear_u)
            used_4326 = c['clear'] if used_4326.isEmpty() else used_4326.combine(c['clear'])

        together = 100 * used.area() / total if not used.isEmpty() else 0.0
        gap_u = area_u.difference(used) if not used.isEmpty() else area_u
        gap_4326 = QgsGeometry(self.area).difference(used_4326) if not used_4326.isEmpty() else QgsGeometry(self.area)
        if draw and 100 - together >= 0.5:
            fill = QColor(style.RED)
            fill.setAlpha(70)
            self._band(gap_4326, fill, QColor(style.RED), 1, dashed=True)
        if len(dates) > 1 or together < 99.5:
            if together >= 99.5:
                parts.append(f'<span style="color:{style.GREEN}">✔ Together they cover the whole area.</span>')
            elif 100 - together < 2:
                parts.append(f'<span style="color:{style.GREEN}">✔ Together they cover {together:.0f} % of '
                             'the area; only small gaps are left (cloud specks), usually fine.</span>')
            else:
                gap = 100 - together
                parts.append(f'<span style="color:{style.RED}">■</span> Still missing {gap:.0f} % '
                             f'{direction(gap_u, area_u)} (cloud or no image)'
                             + (': tick another date that covers it.' if len(dates) < 3 else '.'))
        if draw:
            self.canvas.refresh()
        legend = ('<br><span style="color:#5A6675">On the map: filled = the part each date gives, outline = where '
                  'its image is, red = still missing.</span>' if draw else '')
        return '<br>'.join(parts) + legend, together
