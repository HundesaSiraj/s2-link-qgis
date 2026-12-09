"""Area of interest: from a layer, a file or a drawing.

Every area is cleaned (2-D, valid, polygon parts only, one union), stored in EPSG:4326, measured in the UTM zone
of its centroid, and prepared for Earth Engine (simplified in UTM metres if it has too many vertices).
Nothing here adds layers to the project or edits the user's layers.
"""

import json
import math
from dataclasses import dataclass, field

from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeatureRequest, QgsGeometry, QgsProject,
    QgsProviderRegistry, QgsVectorLayer, QgsWkbTypes,
)

WGS84 = QgsCoordinateReferenceSystem('EPSG:4326')
EE_MAX_VERTICES = 4000
PREVIEW_MAX_FEATURES = 5000


class AreaError(Exception):
    """A problem with the chosen area, in plain words."""


@dataclass
class Area:
    name: str
    source: str                   # 'layer: <name>', 'file: <path>' or 'drawn'
    geom: QgsGeometry             # EPSG:4326, cleaned, single (multi)polygon
    area_km2: float
    utm_epsg: int
    ee_geojson: dict = field(default=None, repr=False)
    simplify_m: float = 0.0       # tolerance used for the Earth Engine outline (0 = not simplified)
    n_vertices: int = 0


# ---- units -------------------------------------------------------------------------------------------------------
def utm_epsg_for(lon, lat):
    zone = int(math.floor((lon + 180.0) / 6.0)) + 1
    zone = min(max(zone, 1), 60)
    return (32600 if lat >= 0 else 32700) + zone


def utm_label(epsg):
    zone = epsg % 100
    return f'UTM {zone}{"N" if epsg < 32700 else "S"} (EPSG:{epsg})'


def format_area(km2):
    """km², or hectares below 1 km² (project rule)."""
    if km2 < 1.0:
        return f'{km2 * 100.0:,.2f} ha'
    if km2 < 100:
        return f'{km2:,.2f} km²'
    return f'{km2:,.1f} km²'


# ---- geometry helpers --------------------------------------------------------------------------------------------
def _is_polygon(g):
    return QgsWkbTypes.geometryType(g.wkbType()) == Qgis.GeometryType.Polygon


def clean_geometry(geom):
    """2-D, valid, polygon parts only. Raises AreaError if nothing usable is left."""
    if geom is None or geom.isNull() or geom.isEmpty():
        raise AreaError('The area is empty.')
    g = QgsGeometry(geom)
    ab = g.get()
    ab.dropZValue()
    ab.dropMValue()
    if not g.isGeosValid():
        g = g.makeValid()
    if not _is_polygon(g):
        parts = [p for p in g.asGeometryCollection() if _is_polygon(p) and not p.isEmpty()]
        if not parts:
            raise AreaError('The area has no polygon parts (points or lines cannot be used).')
        g = QgsGeometry.unaryUnion(parts)
    if g is None or g.isNull() or g.isEmpty() or g.area() <= 0:
        raise AreaError('The area is empty after cleaning the geometry.')
    return g


def _to_wgs84(geom, src_crs):
    g = QgsGeometry(geom)
    if src_crs.isValid() and src_crs != WGS84:
        g.transform(QgsCoordinateTransform(src_crs, WGS84, QgsProject.instance()))
    return g


def _utm_transform(epsg, reverse=False):
    utm = QgsCoordinateReferenceSystem(f'EPSG:{epsg}')
    if reverse:
        return QgsCoordinateTransform(utm, WGS84, QgsProject.instance())
    return QgsCoordinateTransform(WGS84, utm, QgsProject.instance())


def vertex_count(geom):
    return geom.constGet().nCoordinates() if geom and not geom.isNull() else 0


def measure(geom4326):
    """(area_km2, utm_epsg) of a cleaned EPSG:4326 geometry."""
    c = geom4326.centroid().asPoint()
    epsg = utm_epsg_for(c.x(), c.y())
    g = QgsGeometry(geom4326)
    g.transform(_utm_transform(epsg))
    return g.area() / 1e6, epsg


def ee_outline(geom4326, epsg):
    """GeoJSON for Earth Engine; simplified in UTM metres (5 m, doubled) above EE_MAX_VERTICES vertices."""
    n = vertex_count(geom4326)
    tol = 0.0
    g = geom4326
    if n > EE_MAX_VERTICES:
        utm = QgsGeometry(geom4326)
        utm.transform(_utm_transform(epsg))
        tol = 5.0
        while True:
            s = utm.simplify(tol)
            if s and not s.isEmpty() and (vertex_count(s) <= EE_MAX_VERTICES or tol > 5000):
                break
            tol *= 2
        s.transform(_utm_transform(epsg, reverse=True))
        g = clean_geometry(s)
    return json.loads(g.asJson(6)), tol


def build_area(name, source, geom4326):
    g = clean_geometry(geom4326)
    km2, epsg = measure(g)
    gj, tol = ee_outline(g, epsg)
    return Area(name=name, source=source, geom=g, area_km2=km2, utm_epsg=epsg, ee_geojson=gj,
                simplify_m=tol, n_vertices=vertex_count(g))


# ---- sources -----------------------------------------------------------------------------------------------------
def geometry_from_layer(layer, selected_only=False, max_features=None):
    """Union of the layer's (selected) polygons in EPSG:4326. Reads only; never edits the layer."""
    if layer is None or not layer.isValid():
        raise AreaError('Choose a valid polygon layer.')
    if layer.geometryType() != Qgis.GeometryType.Polygon:
        raise AreaError(f'"{layer.name()}" is not a polygon layer.')
    if selected_only:
        if layer.selectedFeatureCount() == 0:
            raise AreaError(f'No features are selected in "{layer.name()}".')
        if max_features and layer.selectedFeatureCount() > max_features:
            return None
        feats = layer.getSelectedFeatures(QgsFeatureRequest().setNoAttributes())
    else:
        if layer.featureCount() == 0:
            raise AreaError(f'"{layer.name()}" has no features.')
        if max_features and layer.featureCount() > max_features:
            return None
        feats = layer.getFeatures(QgsFeatureRequest().setNoAttributes())
    geoms = [f.geometry() for f in feats if f.hasGeometry()]
    if not geoms:
        raise AreaError(f'"{layer.name()}" has no polygon geometries.')
    union = QgsGeometry.unaryUnion(geoms)
    return _to_wgs84(clean_geometry(union), layer.crs())


def polygon_sublayers(path):
    """[(uri, label)] of the polygon layers in a vector file (a GeoPackage can hold several)."""
    out = []
    try:
        details = QgsProviderRegistry.instance().querySublayers(path)
    except AttributeError:      # very old QGIS: fall back to opening the file directly
        details = []
    for d in details:
        if d.providerKey() != 'ogr' or d.type() != Qgis.LayerType.Vector:
            continue
        if d.wkbType() != Qgis.WkbType.Unknown and \
                QgsWkbTypes.geometryType(d.wkbType()) != Qgis.GeometryType.Polygon:
            continue
        out.append((d.uri(), d.name() or path))
    if not out:
        lyr = QgsVectorLayer(path, 'tmp', 'ogr')
        if lyr.isValid() and lyr.geometryType() == Qgis.GeometryType.Polygon:
            out.append((path, lyr.name()))
    return out


def open_file_layer(uri):
    lyr = QgsVectorLayer(uri, 'area_file', 'ogr')
    if not lyr.isValid():
        raise AreaError('The file could not be opened as a vector layer.')
    if lyr.geometryType() != Qgis.GeometryType.Polygon:
        raise AreaError('The file has no polygon layer.')
    return lyr


def geometry_from_points(points, crs):
    """A drawn polygon (list of QgsPointXY in the canvas CRS) in EPSG:4326."""
    pts = []
    for p in points:
        if not pts or p != pts[-1]:
            pts.append(p)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 3:
        raise AreaError('Draw at least 3 points.')
    return _to_wgs84(clean_geometry(QgsGeometry.fromPolygonXY([pts])), crs)
