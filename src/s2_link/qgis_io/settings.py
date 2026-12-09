"""The plugin's settings in QgsSettings (under ``s2_link/``). Nothing secret is stored in code."""

import os

from qgis.core import QgsApplication, QgsSettings

PREFIX = 's2_link/'


def get(key, default=''):
    v = QgsSettings().value(PREFIX + key, default)
    return default if v is None else v


def set(key, value):  # noqa: A001 (module-level helper)
    QgsSettings().setValue(PREFIX + key, value)


def ee_project():
    return str(get('ee_project', '') or '').strip()


def set_ee_project(project):
    set('ee_project', (project or '').strip())


def remember_project():
    v = get('remember_project', True)
    return v in (True, 'true', '1', 1)


def set_remember_project(on):
    set('remember_project', bool(on))


def default_output_root():
    docs = os.path.join(os.path.expanduser('~'), 'Documents')
    if not os.path.isdir(docs):
        docs = os.path.expanduser('~')
    return os.path.join(docs, 'S2_Link')


def output_root():
    return str(get('output_root', '') or '') or default_output_root()


def set_output_root(path):
    set('output_root', path)


def ee_extlibs_candidates():
    """Where the official 'Google Earth Engine' plugin keeps its bundled libraries."""
    base = os.path.join(QgsApplication.qgisSettingsDirPath(), 'python', 'plugins', 'ee_plugin', 'extlibs')
    return [base]
