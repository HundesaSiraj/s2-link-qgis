"""S2 Link: Sentinel-2 spectral indices from Google Earth Engine for QGIS."""


def classFactory(iface):  # noqa: N802 (QGIS API name)
    from .plugin import Plugin
    return Plugin(iface)
