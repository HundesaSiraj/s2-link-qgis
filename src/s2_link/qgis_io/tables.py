"""Excel copy of a table (no extra Python packages: QGIS writes XLSX through OGR)."""

import os

from qgis.core import QgsFeature, QgsField, QgsFields, QgsVectorFileWriter, QgsVectorLayer, QgsProject
from qgis.core import Qgis

if Qgis.QGIS_VERSION_INT >= 33800:          # QgsField takes QMetaType from 3.38 (and only that in QGIS 4 / Qt6)
    from qgis.PyQt.QtCore import QMetaType
    _TYPES = {int: QMetaType.Type.Int, float: QMetaType.Type.Double, str: QMetaType.Type.QString}
else:
    from qgis.PyQt.QtCore import QVariant
    _TYPES = {int: QVariant.Int, float: QVariant.Double, str: QVariant.String}


def write_xlsx(path, rows, columns, kinds, sheet='timeseries'):
    """rows: list of dicts; columns: names in order; kinds: {name: int | float | str}. Returns path or raises."""
    fields = QgsFields()
    for c in columns:
        fields.append(QgsField(c, _TYPES[kinds.get(c, str)]))
    lyr = QgsVectorLayer('None', sheet, 'memory')
    lyr.dataProvider().addAttributes(fields.toList())
    lyr.updateFields()
    feats = []
    for r in rows:
        f = QgsFeature(lyr.fields())
        f.setAttributes([r.get(c) for c in columns])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = 'XLSX'
    opts.layerName = sheet
    ctx = QgsProject.instance().transformContext()
    err, msg, _new, _lyr = QgsVectorFileWriter.writeAsVectorFormatV3(lyr, path, ctx, opts)
    if err != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(f'Could not write {os.path.basename(path)}: {msg}')
    return path
