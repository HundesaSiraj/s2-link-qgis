"""The area folder and its GeoPackage (DESIGN §5).

<root>/<Area>/<Area>.gpkg   layer 'aoi' (EPSG:4326): name, source, area_km2, utm_epsg, simplify_m, created, plugin
Later phases add the tables runs / rasters / dates / timeseries and the folders rasters/ frames/ tables/.
Existing folders are never overwritten: the user opens them (keeps earlier results) or picks a new name.
"""

import datetime as dt
import os
import re

from qgis.core import (
    Qgis, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)

from .aoi import Area, AreaError, build_area

MAX_NAME = 60
SUFFIX = '_S2_Indices'


def sanitize(name):
    """Keep A–Z a–z 0–9 _ - ; everything else -> '_'; at most 60 characters."""
    s = re.sub(r'[^A-Za-z0-9_-]+', '_', (name or '').strip())
    s = re.sub(r'_+', '_', s).strip('_-')
    return (s or 'Area')[:MAX_NAME].rstrip('_-') or 'Area'


def default_name(base):
    """'<base>_S2_Indices', sanitised, within the length limit."""
    b = sanitize(base)
    if b.endswith(SUFFIX):
        return b
    return sanitize(b[:MAX_NAME - len(SUFFIX)]) + SUFFIX


def default_drawn_name(now=None):
    now = now or dt.datetime.now()
    return f'Drawn_area_{now:%Y%m%d_%H%M}{SUFFIX}'


def area_dir(root, name):
    return os.path.join(root, name)


def gpkg_path(root, name):
    return os.path.join(area_dir(root, name), name + '.gpkg')


def exists(root, name):
    return os.path.exists(area_dir(root, name))


def next_free_name(root, name):
    """name_2, name_3 ... (the first that does not exist)."""
    base = name[:MAX_NAME - 4]
    i = 2
    while exists(root, f'{base}_{i}'):
        i += 1
    return f'{base}_{i}'


def make_field(name, kind):
    """QgsField for 'str' | 'int' | 'float': QMetaType on QGIS >= 3.38 (and Qt6), QVariant before."""
    if Qgis.versionInt() >= 33800:
        from qgis.PyQt.QtCore import QMetaType
        t = {'str': QMetaType.Type.QString, 'int': QMetaType.Type.Int, 'float': QMetaType.Type.Double}[kind]
    else:
        from qgis.PyQt.QtCore import QVariant
        t = {'str': QVariant.String, 'int': QVariant.Int, 'float': QVariant.Double}[kind]
    return QgsField(name, t)


def _aoi_fields():
    f = QgsFields()
    for name, kind in (('name', 'str'), ('source', 'str'), ('area_km2', 'float'), ('utm_epsg', 'int'),
                       ('simplify_m', 'float'), ('created', 'str'), ('plugin', 'str')):
        f.append(make_field(name, kind))
    return f


def create(area, root, plugin_version=''):
    """Make <root>/<name>/ and write <name>.gpkg with the 'aoi' layer. Refuses an existing folder."""
    folder = area_dir(root, area.name)
    if os.path.exists(folder):
        raise AreaError(f'The folder already exists: {folder}')
    os.makedirs(folder)
    path = gpkg_path(root, area.name)

    mem = QgsVectorLayer('MultiPolygon?crs=EPSG:4326', 'aoi', 'memory')
    pr = mem.dataProvider()
    pr.addAttributes(_aoi_fields().toList())
    mem.updateFields()
    feat = QgsFeature(mem.fields())
    g = area.geom
    if not g.isMultipart():
        g = QgsGeometry(g)
        g.convertToMultiType()
    feat.setGeometry(g)
    feat.setAttributes([area.name, area.source, round(area.area_km2, 6), area.utm_epsg, area.simplify_m,
                        dt.datetime.now().isoformat(timespec='seconds'), f'S2 Link {plugin_version}'.strip()])
    pr.addFeatures([feat])

    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = 'GPKG'
    opts.layerName = 'aoi'
    opts.fileEncoding = 'UTF-8'
    err = QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsProject.instance().transformContext(), opts)
    if err[0] != QgsVectorFileWriter.WriterError.NoError:
        raise AreaError(f'Could not write the GeoPackage: {err[1]}')
    return path


def open_existing(root, name):
    """Read the saved area of an existing folder. Returns (Area, gpkg path)."""
    path = gpkg_path(root, name)
    lyr = QgsVectorLayer(f'{path}|layername=aoi', 'aoi', 'ogr')
    if not lyr.isValid() or lyr.featureCount() == 0:
        raise AreaError(f'No saved area found in {path}.')
    feat = next(lyr.getFeatures())
    src = feat['source'] if 'source' in lyr.fields().names() else 'saved'
    area = build_area(name, str(src), feat.geometry())
    return area, path


__all__ = ['Area', 'sanitize', 'default_name', 'default_drawn_name', 'area_dir', 'gpkg_path', 'exists',
           'next_free_name', 'create', 'open_existing']
