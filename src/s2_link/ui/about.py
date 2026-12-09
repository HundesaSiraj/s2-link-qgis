"""About & limitations dialog."""

import configparser
import os

from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from . import style
from ..core.ee_env import ACCESS_URL
from ..core.sentinel2 import FIRST_DATE

PLUGIN_DIR = os.path.dirname(os.path.dirname(__file__))
EE_TERMS = 'https://earthengine.google.com/terms/'


def metadata():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(os.path.join(PLUGIN_DIR, 'metadata.txt'), encoding='utf-8')
    return dict(cp['general']) if cp.has_section('general') else {}


def _html(md):
    home = md.get('homepage', '')
    guide = home.rstrip('/') + '/blob/main/docs/USER_GUIDE.md' if home else ''
    a = f'style="color:{style.BLUE}"'
    return f'''
<h3 style="color:{style.BLUE}; margin-bottom:2px">{style.BRAND_NAME} {md.get('version', '')}</h3>
<p style="color:{style.MUTED}; margin-top:0">{style.BRAND_SUBTITLE}</p>

<p>Pick an area, a period and one or more spectral indices; {style.BRAND_NAME} computes them from Sentinel-2 in
Google Earth Engine and brings the results into QGIS: period and seasonal composites, single acquisitions (merged
when one does not cover the area), and area time series with an interactive chart, a map animation and Excel/CSV
tables. Maps are light Cloud-Optimised GeoTIFFs, catalogued in a GeoPackage per area.</p>

<h4>Requirements</h4>
<ul>
<li>A Google account with Earth Engine access and your own Google Cloud project
(<a {a} href="{ACCESS_URL}">how to get access</a>; free for non-commercial use).</li>
<li>The official <b>Google Earth Engine</b> QGIS plugin (it provides the Earth Engine Python library).</li>
<li>Internet access while processing (and for the live animation).</li>
</ul>

<h4>Privacy</h4>
<p>You type your own Cloud project ID; it is kept only if you tick "Remember on this computer" (QGIS settings).
It is never written to the output files, run files or tables, and the animation's Earth Engine address (which
contains it) is blanked when you save a QGIS project. Processing runs under your own Google account and quota.</p>

<h4>Limitations</h4>
<ul>
<li>Sentinel-2 Level-2A surface reflectance (harmonized collection) from {FIRST_DATE.isoformat()} onwards.</li>
<li>Cloud masking (Cloud Score+, with the Scene Classification as fallback and optional SCL classes) is good but not
perfect: haze, thin cloud, shadows, snow and sun glint over water may remain or be masked. Check the maps.</li>
<li>Water-quality indices (NDTI, NDCI) are relative indicators, computed over water only, not concentrations.</li>
<li>Time series are statistics over the clear pixels of the area. Dates below the minimum usable share are
skipped (and listed). A per-date series can alternate between the two satellite orbits (different view
angle and glint), especially over water; the monthly option smooths this.</li>
<li>Earth Engine limits the work per request: long periods, very large areas or fine pixels can time out.
Prefer short windows and small areas, or a coarser pixel. Exports are split into tiles automatically.</li>
<li>The live animation tiles expire after some hours (they are fetched again); saved frames work offline.</li>
</ul>

<h4>Terms and data</h4>
<p>Earth Engine is free for non-commercial use (research, education, non-profit) only, unless your Cloud
project is registered for commercial use (<a {a} href="{EE_TERMS}">Earth Engine terms</a>).<br>
Data credit, also written into every output: <i>Contains modified Copernicus Sentinel data [year], processed in
Google Earth Engine</i> (Copernicus Sentinel data are free and open).
Cloud masks: Google Cloud Score+.</p>

<h4>Credits</h4>
<p>{md.get('author', '')} · Licence GPL-2.0-or-later · a companion of the DSS Link plugin.<br>
{f'<a {a} href="{home}">Source code</a> · ' if home else ''}{f'<a {a} href="{guide}">User guide</a> · ' if guide else ''}
{f'<a {a} href="{md.get("tracker", "")}">Report an issue</a>' if md.get('tracker') else ''}</p>
'''


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        md = metadata()
        self.setWindowTitle(f'About {style.BRAND_NAME}')
        self.setObjectName('page')
        self.setStyleSheet(style.stylesheet())
        self.resize(560, 640)
        lay = QVBoxLayout(self)
        text = QTextBrowser()
        text.setOpenExternalLinks(True)
        text.setHtml(_html(md))
        lay.addWidget(text, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel(''), 1)
        home = md.get('homepage', '')
        if home:
            guide = QPushButton('User guide')
            guide.setObjectName('secondary')
            guide.clicked.connect(lambda: QDesktopServices.openUrl(
                QUrl(home.rstrip('/') + '/blob/main/docs/USER_GUIDE.md')))
            row.addWidget(guide)
        if md.get('tracker'):
            issue = QPushButton('Report an issue')
            issue.setObjectName('secondary')
            issue.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(md['tracker'])))
            row.addWidget(issue)
        close = QPushButton('Close')
        close.setObjectName('primary')
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
