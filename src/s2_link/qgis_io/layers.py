"""The plugin's OWN layer group. Layers are found, replaced and removed only by their role tag.

Group: 'S2 Link · <Area>' at the top of the layer tree, visible. Layers carry the custom properties
's2_link_role' and 's2_link_area'. Nothing else in the user's project is ever touched.
"""

import os

from qgis.core import (
    QgsColorRampShader, QgsCoordinateTransform, QgsFillSymbol, QgsMapThemeCollection, QgsProject, QgsRasterLayer,
    QgsRasterShader, QgsRectangle, QgsSingleBandPseudoColorRenderer, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtGui import QColor

from ..ui import style
from . import task
from .aoi import WGS84

ROLE = 's2_link_role'
AREA = 's2_link_area'
GROUP_TAG = 's2_link_group'


def group_name(area_name):
    return f'{style.BRAND_NAME} · {area_name}'


def find_group(area_name):
    root = QgsProject.instance().layerTreeRoot()
    for g in root.findGroups(True):
        if g.customProperty(GROUP_TAG) == area_name:
            return g
    return None


def ensure_group(area_name):
    g = find_group(area_name)
    if g is None:
        g = QgsProject.instance().layerTreeRoot().insertGroup(0, group_name(area_name))
        g.setCustomProperty(GROUP_TAG, area_name)
    g.setItemVisibilityChecked(True)
    return g


def own_layers(area_name=None, role=None):
    out = []
    for lyr in QgsProject.instance().mapLayers().values():
        r = lyr.customProperty(ROLE)
        if not r:
            continue
        if area_name is not None and lyr.customProperty(AREA) != area_name:
            continue
        if role is not None and r != role:
            continue
        out.append(lyr)
    return out


def remove_own_layers(area_name=None, role=None):
    """Remove our tagged layers, then let deferred deletes run (Windows file locks)."""
    ids = [lyr.id() for lyr in own_layers(area_name, role)]
    if ids:
        QgsProject.instance().removeMapLayers(ids)
        QCoreApplication.processEvents()
    return len(ids)


def add_own_layer(lyr, area_name, role, top=True, below_outline=False):
    lyr.setCustomProperty(ROLE, role)
    lyr.setCustomProperty(AREA, area_name)
    QgsProject.instance().addMapLayer(lyr, False)
    grp = ensure_group(area_name)
    if below_outline:                                 # maps go under the area outline, so it stays visible
        grp.insertLayer(0, lyr)
        for node in [n for n in grp.findLayers() if n.layer() and n.layer().customProperty(ROLE) == 'aoi']:
            if grp.children().index(node) != 0:
                clone = node.clone()
                grp.insertChildNode(0, clone)
                grp.removeChildNode(node)
    elif top:
        grp.insertLayer(0, lyr)
    else:
        grp.addLayer(lyr)
    return lyr


def add_aoi_layer(gpkg, area_name):
    """(Re)load the area outline from the area's GeoPackage: orange outline, no fill."""
    remove_own_layers(area_name, 'aoi')
    lyr = QgsVectorLayer(f'{gpkg}|layername=aoi', 'Area outline', 'ogr')
    if not lyr.isValid():
        raise RuntimeError(f'Could not load the area outline from {gpkg}')
    sym = QgsFillSymbol.createSimple({
        'color': '0,0,0,0', 'style': 'no',
        'outline_color': style.ORANGE, 'outline_width': '0.8', 'outline_width_unit': 'MM',
        'joinstyle': 'round',
    })
    lyr.renderer().setSymbol(sym)
    add_own_layer(lyr, area_name, 'aoi', top=False)
    lyr.triggerRepaint()
    return lyr


def zoom_to(canvas, geom4326, margin=0.15):
    ext = QgsRectangle(geom4326.boundingBox())
    tr = QgsCoordinateTransform(WGS84, canvas.mapSettings().destinationCrs(), QgsProject.instance())
    ext = tr.transformBoundingBox(ext)
    ext.scale(1.0 + 2 * margin)
    canvas.setExtent(ext)
    canvas.refresh()


PATH = 's2_link_path'


def remove_layers_on_paths(paths):
    """Remove OUR layers that read one of these files (before they are overwritten; Windows locks open files)."""
    norm = {os.path.normcase(os.path.abspath(p)) for p in paths}
    ids = [lyr.id() for lyr in own_layers() if lyr.customProperty(PATH)
           and os.path.normcase(os.path.abspath(lyr.customProperty(PATH))) in norm]
    if ids:
        QgsProject.instance().removeMapLayers(ids)
        QCoreApplication.processEvents()
    return len(ids)


def index_renderer(lyr, idx):
    """Pseudocolour from the index palette, in REAL index values (QGIS applies GDAL scale/offset)."""
    vmin, vmax = idx.vis
    pal = list(idx.palette)
    n = len(pal)
    items = []
    for i, c in enumerate(pal):
        v = vmin + (vmax - vmin) * i / (n - 1)
        if i == 0:
            label = f'{v:.2f}  {idx.low_word}'
        elif i == n - 1:
            label = f'{v:.2f}  {idx.high_word}'
        else:
            label = f'{v:.2f}'
        items.append(QgsColorRampShader.ColorRampItem(v, QColor(c), label))
    ramp = QgsColorRampShader(vmin, vmax)
    ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
    ramp.setClip(False)
    ramp.setColorRampItemList(items)
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(ramp)
    r = QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, shader)
    r.setClassificationMin(vmin)
    r.setClassificationMax(vmax)
    lyr.setRenderer(r)


def count_renderer(lyr, vmax):
    vmax = max(1.0, float(vmax))
    pal = ['#fde725', '#5ec962', '#21918c', '#3b528b', '#440154']
    items = [QgsColorRampShader.ColorRampItem(vmax * i / (len(pal) - 1), QColor(c),
                                              f'{vmax * i / (len(pal) - 1):.0f}') for i, c in enumerate(pal)]
    ramp = QgsColorRampShader(0, vmax)
    ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
    ramp.setColorRampItemList(items)
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(ramp)
    lyr.setRenderer(QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, shader))


def save_style(lyr, path):
    """<map>.qml next to the GeoTIFF: QGIS loads it automatically when the file is opened by hand or shared."""
    qml = os.path.splitext(path)[0] + '.qml'
    try:
        lyr.saveNamedStyle(qml)
    except Exception as e:  # noqa: BLE001 (the map itself is fine without it)
        task.log(f'Could not save the style file {os.path.basename(qml)}: {e}')


def add_raster(path, area_name, name, idx=None, count_max=None, visible=True):
    lyr = QgsRasterLayer(path, name, 'gdal')
    if not lyr.isValid():
        raise RuntimeError(f'Could not load {path}')
    if idx is not None:
        index_renderer(lyr, idx)
    else:
        count_renderer(lyr, count_max or 1)
    save_style(lyr, path)
    lyr.setCustomProperty(PATH, path)
    add_own_layer(lyr, area_name, 'raster', below_outline=True)
    node = QgsProject.instance().layerTreeRoot().findLayer(lyr.id())
    if node is not None:
        node.setItemVisibilityChecked(visible)
        node.setExpanded(False)
    lyr.triggerRepaint()
    return lyr


def update_map_theme(area_name, iface):
    """Map theme named like the group (print layouts can follow it). Only OUR theme is created/updated."""
    name = group_name(area_name)
    model = iface.layerTreeView().layerTreeModel() if iface is not None else None
    if model is None:
        return None
    rec = QgsMapThemeCollection.createThemeFromCurrentState(QgsProject.instance().layerTreeRoot(), model)
    themes = QgsProject.instance().mapThemeCollection()
    if themes.hasMapTheme(name):
        themes.update(name, rec)
    else:
        themes.insert(name, rec)
    return name
