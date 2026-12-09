"""Brand tokens and the ONE stylesheet of the plugin (docs/BRAND.md).

The colours are the user's DSS Link family colours (decision D-02), on a light, airy base.
Every colour and every font size of the UI is defined here and nowhere else. Widgets get an object name
(``header``, ``card``, ``primary`` ...) or a dynamic property (``state``), and this stylesheet styles them.
"""

BRAND_NAME = 'S2 Link'                       # decision D-01 (family name with DSS Link)
BRAND_SUBTITLE = 'Sentinel-2 spectral indices · Google Earth Engine'

# DSS Link family colours (exact values from DSS Link)
BLUE = '#1565C0'          # brand blue: titles, primary buttons, active step (white text on it: 5.75:1)
SKY = '#90CAF9'           # light blue: decoration only (never text)
ORANGE = '#F7941D'        # warm accent: header line, drawn area outline, highlights (never text on white)
TEAL = '#00796B'          # key numbers, links, main chart series
GREEN = '#2E7D32'         # success / connected
RED = '#B3261E'           # errors
NOTE = '#FFFDE7'          # tooltip / note background

# Derived tints and neutrals (light base)
BLUE_DARK = '#0F4FA0'     # hover of BLUE
SKY_LIGHT = '#E3F2FD'     # header background, selected rows
SKY_SOFT = '#F0F7FE'      # hover of light surfaces
ORANGE_SOFT = '#FFF3E0'   # warning chip background
ORANGE_TEXT = '#8A4B00'   # warning text (on ORANGE_SOFT: 6.9:1)
GREEN_SOFT = '#E8F5E9'
RED_SOFT = '#FBE9E7'
INK = '#1F2A37'           # body text
MUTED = '#5A6675'         # hints, secondary text
LINE = '#DCE4EE'          # borders
PAGE = '#F7F9FC'          # dock background
WHITE = '#FFFFFF'

# Font sizes: one base, everything else relative to it.
BASE_PT = 10


def pt(factor=1.0):
    """Font size in points, relative to BASE_PT."""
    return round(BASE_PT * factor, 1)


def stylesheet():
    """The plugin stylesheet. Applied once, on the dock's root widget."""
    return f"""
QWidget#s2root {{
    background: {PAGE};
    color: {INK};
    font-size: {pt()}pt;
}}

/* Every control at the same base size (testers always notice mixed sizes) */
QRadioButton, QCheckBox, QLineEdit, QComboBox, QPushButton, QToolButton, QSpinBox, QDoubleSpinBox, QDateEdit,
QListWidget,
QTreeWidget, QTableWidget, QTabBar::tab {{
    font-size: {pt()}pt;
}}

/* Header: light blue bar, blue title, orange accent line (like the DSS Link pin) */
QFrame#header {{
    background: {SKY_LIGHT};
    border: none;
    border-bottom: 3px solid {ORANGE};
}}
QLabel#brandTitle {{
    color: {BLUE};
    font-size: {pt(1.45)}pt;
    font-weight: 700;
    background: transparent;
}}
QLabel#brandSubtitle {{
    color: {MUTED};
    font-size: {pt(0.9)}pt;
    background: transparent;
}}
QToolButton#headerButton {{
    color: {BLUE};
    background: {WHITE};
    border: 1px solid {SKY};
    border-radius: 6px;
    font-size: {pt(1.1)}pt;
    font-weight: 700;
    min-width: 26px;
    min-height: 26px;
}}
QToolButton#headerButton:hover {{
    border-color: {BLUE};
    background: {SKY_SOFT};
}}

/* Earth Engine badge in the header (right) */
QToolButton#eeBadge {{
    border-radius: 12px;
    padding: 3px 10px;
    font-size: {pt(0.92)}pt;
    font-weight: 700;
    background: {WHITE};
    color: {MUTED};
    border: 1px solid {LINE};
    min-height: 20px;
}}
QToolButton#eeBadge[state="ok"] {{
    background: {GREEN_SOFT};
    color: {GREEN};
    border: 1px solid {GREEN};
}}
QToolButton#eeBadge[state="busy"] {{
    background: {ORANGE_SOFT};
    color: {ORANGE_TEXT};
    border: 1px solid {ORANGE};
}}
QToolButton#eeBadge[state="bad"] {{
    background: {RED_SOFT};
    color: {RED};
    border: 1px solid {RED};
}}

/* Connection panel, just below the orange header line */
QFrame#connectPanel {{
    background: {WHITE};
    border: none;
    border-bottom: 1px solid {LINE};
}}
QLabel#connectedText {{
    color: {GREEN};
    font-weight: 700;
    background: transparent;
}}
QPushButton#link {{
    background: transparent;
    border: none;
    color: {BLUE};
    text-decoration: underline;
    padding: 2px 4px;
    text-align: left;
}}
QPushButton#link:disabled {{
    color: {MUTED};
}}
QProgressBar {{
    border: 1px solid {LINE};
    border-radius: 6px;
    background: {WHITE};
    text-align: center;
    min-height: 18px;
    font-size: {pt(0.9)}pt;
}}
QProgressBar::chunk {{
    background: {BLUE};
    border-radius: 5px;
}}
QPlainTextEdit#log {{
    background: {WHITE};
    border: 1px solid {LINE};
    border-radius: 6px;
    color: {INK};
    font-size: {pt(0.88)}pt;
}}

/* Tables (date list, maps list): light header, zebra rows, blue selection */
QTreeWidget#table {{
    background: {WHITE};
    alternate-background-color: {PAGE};
    border: 1px solid {LINE};
    border-radius: 6px;
    color: {INK};
    outline: 0;
}}
QTreeWidget#table::item {{
    padding: 3px 4px;
    border: none;
}}
QTreeWidget#table::item:selected {{
    background: {SKY_LIGHT};
    color: {BLUE_DARK};
}}
QTreeWidget#table QHeaderView::section {{
    background: {SKY_LIGHT};
    color: {BLUE_DARK};
    font-weight: 600;
    font-size: {pt(0.9)}pt;
    border: none;
    border-bottom: 1px solid {LINE};
    padding: 4px 6px;
}}
QPushButton#month {{
    background: {WHITE};
    border: 1px solid {LINE};
    border-radius: 6px;
    color: {INK};
    padding: 4px 0;
    min-width: 34px;
}}
QPushButton#month:hover {{
    border-color: {SKY};
}}
QPushButton#month:checked {{
    background: {BLUE};
    border-color: {BLUE};
    color: {WHITE};
    font-weight: 600;
}}
QPushButton#month:disabled {{
    color: {MUTED};
}}
QLabel#subTitle {{
    color: {BLUE};
    font-weight: 600;
    padding-top: 4px;
}}
QCheckBox#small {{
    font-size: {pt(0.92)}pt;
    color: {INK};
}}

/* Locked steps (before the connection) */
QPushButton#step:disabled {{
    color: #A7B1BC;
}}

/* Step bar */
QFrame#stepBar {{
    background: {WHITE};
    border-bottom: 1px solid {LINE};
}}
QPushButton#step {{
    background: transparent;
    color: {MUTED};
    border: none;
    border-bottom: 3px solid transparent;
    padding: 8px 4px 6px 4px;
    font-size: {pt(0.95)}pt;
}}
QPushButton#step:hover {{
    color: {BLUE};
}}
QPushButton#step[state="active"] {{
    color: {BLUE};
    font-weight: 700;
    border-bottom: 3px solid {BLUE};
}}
QPushButton#step[state="done"] {{
    color: {TEAL};
}}

/* Pages and cards */
QScrollArea#dockScroll, QScrollArea#dockScroll > QWidget > QWidget#s2root, QWidget#page {{
    background: {PAGE};
    border: none;
}}
QFrame#card {{
    background: {WHITE};
    border: 1px solid {LINE};
    border-radius: 8px;
}}
QLabel#pageTitle {{
    color: {BLUE};
    font-size: {pt(1.25)}pt;
    font-weight: 700;
    background: transparent;
}}
QLabel#cardTitle {{
    color: {INK};
    font-size: {pt(1.05)}pt;
    font-weight: 700;
    background: transparent;
}}
QLabel#hint {{
    color: {MUTED};
    font-size: {pt(0.92)}pt;
    background: transparent;
}}
QLabel#keyNumber {{
    color: {TEAL};
    font-size: {pt(1.3)}pt;
    font-weight: 700;
    background: transparent;
}}
QToolTip {{
    background: {NOTE};
    color: {INK};
    border: 1px solid {TEAL};
}}

/* Buttons */
QPushButton#primary {{
    background: {BLUE};
    color: {WHITE};
    border: 1px solid {BLUE};
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 700;
}}
QPushButton#primary:hover {{
    background: {BLUE_DARK};
    border-color: {BLUE_DARK};
}}
QPushButton#primary:disabled {{
    background: {LINE};
    border-color: {LINE};
    color: {MUTED};
}}
QPushButton#secondary {{
    background: {WHITE};
    color: {BLUE};
    border: 1px solid {BLUE};
    border-radius: 6px;
    padding: 6px 14px;
}}
QPushButton#secondary:hover {{
    background: {SKY_SOFT};
}}
QPushButton#secondary:disabled {{
    color: {MUTED};
    border-color: {LINE};
}}
QPushButton#toggle:checked {{
    background: {GREEN};
    color: {WHITE};
    font-weight: 700;
}}

/* Footer and status chip */
QFrame#footer {{
    background: {WHITE};
    border-top: 1px solid {LINE};
}}
QLabel#chip {{
    border-radius: 9px;
    padding: 2px 10px;
    font-size: {pt(0.9)}pt;
    background: {GREEN_SOFT};
    color: {GREEN};
}}
QLabel#chip[state="off"] {{
    background: {PAGE};
    color: {MUTED};
    border: 1px solid {LINE};
}}
QLabel#chip[state="warn"] {{
    background: {ORANGE_SOFT};
    color: {ORANGE_TEXT};
}}
QLabel#chip[state="bad"] {{
    background: {RED_SOFT};
    color: {RED};
}}
QLabel#version {{
    color: {MUTED};
    font-size: {pt(0.85)}pt;
    background: transparent;
}}
"""


def wrap_path(path):
    """A path that can wrap at its separators (zero-width spaces), so long folders never widen the dock."""
    return str(path).replace('\\', '\\\u200b').replace('/', '/\u200b')


def set_state(widget, state):
    """Set the dynamic ``state`` property and re-polish, so the stylesheet picks it up."""
    widget.setProperty('state', state)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
