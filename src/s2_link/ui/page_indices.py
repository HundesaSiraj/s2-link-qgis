"""Step 2, Indices: grouped check list with descriptions; formula + reference on hover; presets."""

from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core import indices
from ..qgis_io import settings


def _label(text, name='hint'):
    lbl = QLabel(text)
    lbl.setObjectName(name)
    lbl.setWordWrap(True)
    return lbl


class IndicesPage(QWidget):
    changed = pyqtSignal(list)
    nextRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('page')
        self.boxes = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addWidget(_label('Indices', 'pageTitle'))

        presets = QHBoxLayout()
        presets.addWidget(_label('Presets:'))
        for name in indices.PRESETS:
            b = QPushButton(name)
            b.setObjectName('secondary')
            b.clicked.connect(lambda _c=False, n=name: self.apply_preset(n))
            presets.addWidget(b)
        clear = QPushButton('Clear')
        clear.setObjectName('link')
        clear.clicked.connect(lambda: self.set_selected([]))
        presets.addWidget(clear)
        presets.addStretch(1)
        lay.addLayout(presets)

        for group in indices.GROUPS:
            card = QFrame()
            card.setObjectName('card')
            c = QVBoxLayout(card)
            c.setContentsMargins(14, 10, 14, 10)
            c.setSpacing(4)
            c.addWidget(_label(group, 'cardTitle'))
            for idx in [i for i in indices.CATALOGUE if i.group == group]:
                cb = QCheckBox(idx.label)
                tip = (f'<b>{idx.label}</b><br>{idx.formula}<br><i>{idx.reference}</i><br>'
                       f'Low = {idx.low_word}, high = {idx.high_word}. Native pixel {idx.native_px} m.')
                cb.setToolTip(tip)
                desc = _label(idx.description)
                desc.setToolTip(tip)
                desc.setContentsMargins(24, 0, 0, 4)
                cb.toggled.connect(self._emit)
                c.addWidget(cb)
                c.addWidget(desc)
                self.boxes[idx.key] = cb
            lay.addWidget(card)

        self.summary = _label('')
        lay.addWidget(self.summary)
        self.btn_next = QPushButton('Next: Mode and period →')
        self.btn_next.setObjectName('primary')
        self.btn_next.clicked.connect(self.nextRequested)
        lay.addWidget(self.btn_next)

        last = [k for k in str(settings.get('last_indices', 'NDVI,MNDWI')).split(',') if k in self.boxes]
        self.set_selected(last)

    def selected(self):
        return [i.key for i in indices.CATALOGUE if self.boxes[i.key].isChecked()]

    def set_selected(self, keys):
        for k, cb in self.boxes.items():
            cb.blockSignals(True)
            cb.setChecked(k in keys)
            cb.blockSignals(False)
        self._emit()

    def apply_preset(self, name):
        self.set_selected(indices.PRESETS[name])

    def _emit(self, *_):
        sel = self.selected()
        settings.set('last_indices', ','.join(sel))
        self.summary.setText(f'{len(sel)} selected: ' + ', '.join(sel) if sel else 'Select at least one index.')
        self.btn_next.setEnabled(bool(sel))
        self.changed.emit(sel)
